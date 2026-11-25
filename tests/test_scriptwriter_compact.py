"""Regression tests for the compact Scriptwriter + truncation recovery.

Job 20261116T184201Z failed at the Scriptwriter stage with
LLMTruncatedError (output hit num_predict=2304) after ~560 s. The
scriptwriter prompt was ~4.6k chars of repetitive instructions and never
bounded the model's output budget, so a small CPU-bound Ollama model
generated unbounded JSON until the cap rejected it.
"""

import json

import pytest

from agents.scriptwriter import Scriptwriter
from core.handoff_validator import HandoffValidator
from core.llm import LLMTruncatedError


def make_script(words=250, **overrides):
    narration = " ".join(["languages"] * words)
    script = {
        "title": "Why Languages Differ",
        "hook": "Why do languages differ at all?",
        "narration": narration,
        "closing_line": "Now you know why.",
        "pronunciation_notes": [],
    }
    script.update(overrides)
    return script


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def set_agent_context(self, role):
        self.role = role

    def chat_json(self, system_prompt, payload):
        self.calls.append({
            "system_prompt": system_prompt,
            "payload": payload,
        })
        response = self.responses.pop(0)

        if isinstance(response, Exception):
            raise response

        return json.dumps(response)


def topic_keywords_narration(words=250):
    # Ensures the handoff topic-overlap check passes.
    body = " ".join(["languages", "differ"] * (words // 2))
    return body[:0] + body


def run_scriptwriter(llm, payload=None):
    agent = Scriptwriter(llm=llm)
    base = {
        "topic": "Why Do Languages Around the World Differ?",
        "target_words": {"min": 240, "max": 290},
        "target_duration_seconds": 115,
    }
    base.update(payload or {})
    return agent.execute(base)


def test_system_prompt_is_bounded_and_keeps_safety_invariants():
    prompt = Scriptwriter.system_prompt

    assert len(prompt) < 3200
    # Safety invariants must survive compaction.
    assert "NEEDS_QUALIFICATION" in prompt
    assert "NEEDS_HUMAN_SOURCE_REVIEW" in prompt
    assert "claims_that_must_not_be_used" in prompt
    assert "UNRESOLVED" in prompt
    assert "Treat candidate sources" in prompt
    assert "verbatim" in prompt
    assert "VALIDATION REVISION MODE" in prompt
    # Budget guidance is explicit.
    assert "output tokens" in prompt


def test_compact_valid_script_generation():
    llm = FakeLLM([make_script(250)])

    result = run_scriptwriter(llm)

    assert result["measured_word_count"] == 250
    assert result["word_count_is_gate"] is False
    assert len(llm.calls) == 1
    assert "schema_issues" not in result


def test_exclusively_required_fields_requested():
    prompt = Scriptwriter.system_prompt
    # No sprawling multi-part schema; the model is told exactly what to emit.
    assert '"narration"' in prompt
    assert '"pronunciation_notes"' in prompt
    assert "outline" not in prompt.lower()
    assert "shot list" not in prompt.lower()


def test_truncation_recovers_with_tighter_rewrite():
    truncated = LLMTruncatedError(
        "Ollama stopped at the num_predict=2304 generation limit."
    )
    llm = FakeLLM([truncated, make_script(230)])

    result = run_scriptwriter(llm)

    assert result["truncation_recovery"] is True
    assert result["measured_word_count"] == 230
    assert len(llm.calls) == 2

    recovery = llm.calls[1]
    assert "TRUNCATION RECOVERY" in recovery["system_prompt"]
    # The retry shrinks the context and drops the heavy repair scaffolding.
    assert "previous_output" not in recovery["payload"]
    assert "revision_requirements" not in recovery["payload"]
    assert len(json.dumps(recovery["payload"])) < len(
        json.dumps(llm.calls[0]["payload"])
    )


def test_recovery_is_bounded_to_one_retry():
    first = LLMTruncatedError("hit cap once")
    second = LLMTruncatedError("hit cap twice")
    llm = FakeLLM([first, second, make_script(250)])

    with pytest.raises(LLMTruncatedError):
        run_scriptwriter(llm)

    # Exactly two attempts; the third buffered response is never used.
    assert len(llm.calls) == 2


def test_invalid_json_is_not_retried_and_stays_rejected():
    class GarbageLLM:
        def __init__(self):
            self.calls = 0

        def set_agent_context(self, role):
            self.role = role

        def chat_json(self, system_prompt, payload):
            self.calls += 1
            return '{"narration": "unfinished'

    llm = GarbageLLM()

    with pytest.raises(ValueError):
        run_scriptwriter(llm)

    assert llm.calls == 1


def test_missing_required_field_is_recorded_not_fabricated():
    script = make_script(250)
    del script["title"]
    llm = FakeLLM([script])

    result = run_scriptwriter(llm)

    assert "title" not in result  # never fabricated
    assert any(
        "title" in issue for issue in result["schema_issues"]
    )

    # The handoff gate stays strict: missing title blocks.
    report = HandoffValidator().validate(
        stage="script",
        topic="Why Do Languages Around the World Differ?",
        source={
            "research": {"key_claims": [{"claim": "x"}]},
            "fact_check": {},
        },
        output=result,
    )
    assert report["status"] == "BLOCKED"


def test_empty_narration_is_rejected_and_blocks():
    llm = FakeLLM([make_script(0, narration="")])

    result = run_scriptwriter(llm)

    assert any(
        "narration" in issue for issue in result["schema_issues"]
    )
    report = HandoffValidator().validate(
        stage="script",
        topic="Why Do Languages Around the World Differ?",
        source={"research": {"key_claims": [{"claim": "x"}]}, "fact_check": {}},
        output=result,
    )
    assert report["status"] == "BLOCKED"


def test_non_list_pronunciation_notes_coerced_and_flagged():
    llm = FakeLLM([make_script(250, pronunciation_notes="stress on first syllable")])

    result = run_scriptwriter(llm)

    assert result["pronunciation_notes"] == []
    assert any(
        "pronunciation_notes" in issue for issue in result["schema_issues"]
    )


def test_missing_hook_and_closing_line_warn_but_do_not_block_pipeline():
    script = make_script(250)
    del script["hook"]
    del script["closing_line"]
    # Narration deliberately contains the topic terms so overlap passes.
    script["narration"] = topic_keywords_narration(250)
    llm = FakeLLM([script])

    result = run_scriptwriter(llm)

    assert any("hook" in issue for issue in result["schema_issues"])
    assert any("closing_line" in issue for issue in result["schema_issues"])

    report = HandoffValidator().validate(
        stage="script",
        topic="Why Do Languages Around the World Differ?",
        source={"research": {"key_claims": [{"claim": "x"}]}, "fact_check": {}},
        output=result,
    )
    # Non-critical fields: visible warning, pipeline may proceed.
    assert report["status"] == "WARNING"
    assert report["issues"] == []


def test_downstream_schema_compatibility_preserved():
    llm = FakeLLM([make_script(240, narration=topic_keywords_narration(240))])

    result = run_scriptwriter(llm)

    # Fields consumed by Creative Director / Voice Director / Publisher / QC.
    assert isinstance(result["narration"], str) and result["narration"].strip()
    assert isinstance(result["title"], str) and result["title"].strip()
    assert isinstance(result["pronunciation_notes"], list)
    assert isinstance(result["word_count"], int)

    report = HandoffValidator().validate(
        stage="script",
        topic="Why Do Languages Around the World Differ?",
        source={
            "research": {"key_claims": [{"claim": "x"}]},
            "fact_check": {},
        },
        output=result,
    )
    assert report["status"] == "PASS"


def test_director_identifies_truncated_agent_with_metrics_hint():
    """The failure report must name the agent and carry the error type."""
    import logging

    from core.director import StudioDirector, _AgentExecutionError

    class TruncatingAgent:
        def execute(self, payload):
            raise LLMTruncatedError(
                "Ollama stopped at the num_predict=2304 generation limit."
            )

    director = StudioDirector.__new__(StudioDirector)

    with pytest.raises(_AgentExecutionError) as excinfo:
        director._execute_validated_agent(
            stage="script",
            agent_obj=TruncatingAgent(),
            payload={"topic": "Why Do Languages Around the World Differ?"},
            topic="Why Do Languages Around the World Differ?",
            demo=False,
            validator=HandoffValidator(),
            logger=logging.getLogger("scriptwriter-compact-test"),
        )

    report = excinfo.value.report
    assert report["stage"] == "script"
    assert report["status"] == "FAILED"
    assert report["error_type"] == "LLMTruncatedError"
    assert "num_predict" in report["error_message"]


def test_resource_aware_generation_configuration_unchanged():
    """Generation budgets stay bounded; the model default is preserved."""
    import pathlib

    settings_path = (
        pathlib.Path(__file__).resolve().parent.parent
        / "config" / "settings.json"
    )
    ollama = json.loads(settings_path.read_text(encoding="utf-8"))["llm"]["ollama"]

    assert ollama["model"].startswith("qwen2.5:")
    limits = ollama["generation_limits"]
    # No agent budget was raised to compensate for the prompt problem.
    assert limits["Scriptwriter"]["num_predict"] <= 2304
    assert limits["Scriptwriter"]["num_ctx"] >= 8192
    assert ollama["num_predict"] <= 1600
    assert ollama["num_ctx"] >= 8192
