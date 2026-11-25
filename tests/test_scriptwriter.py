import json

import pytest

from agents.scriptwriter import Scriptwriter
from core.utils import word_count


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
        return json.dumps(self.responses.pop(0))


def make_script(words):
    narration = " ".join(["earthquake"] * words)
    return {
        "title": "Test narration",
        "hook": "Why does this happen?",
        "narration": narration,
        "closing_line": "Now you know.",
        "pronunciation_notes": [],
    }


def test_scriptwriter_accepts_production_word_range():
    llm = FakeLLM([make_script(250)])
    agent = Scriptwriter(llm=llm)

    result = agent.execute({
        "target_words": {"min": 240, "max": 290}
    })

    assert result["measured_word_count"] == 250
    assert result["word_count_in_range"] is True
    assert len(llm.calls) == 1


def test_scriptwriter_preserves_legacy_word_range():
    llm = FakeLLM([make_script(150)])
    agent = Scriptwriter(llm=llm)

    result = agent.execute({
        "target_words": {"min": 105, "max": 250}
    })

    assert result["measured_word_count"] == 150
    assert result["word_count_in_range"] is True
    assert len(llm.calls) == 1


def test_scriptwriter_accepts_shorter_narration_without_revision():
    llm = FakeLLM([
        make_script(180),
        make_script(250),
    ])
    agent = Scriptwriter(llm=llm)

    result = agent.execute({
        "target_words": {"min": 240, "max": 290}
    })

    assert result["measured_word_count"] == 180
    assert result["word_count_in_range"] is False
    assert result["word_count_is_gate"] is False
    assert len(llm.calls) == 1

def test_scriptwriter_accepts_narration_outside_advisory_word_range():
    llm = FakeLLM([
        make_script(180),
        make_script(200),
    ])
    agent = Scriptwriter(llm=llm)

    result = agent.execute({
        "target_words": {"min": 240, "max": 290}
    })

    assert result["measured_word_count"] == 180
    assert result["word_count_in_range"] is False
    assert result["word_count_is_gate"] is False
    assert len(llm.calls) == 1

def test_demo_word_count_is_measured_against_requested_range():
    agent = Scriptwriter(llm=None, demo=True)

    result = agent.demo_response({
        "idea": {"topic": "Why earthquakes happen"},
        "research": {},
        "fact_check": {},
        "target_words": {"min": 240, "max": 290},
    })

    actual_count = word_count(result["narration"])

    assert result["word_count"] == actual_count
    assert result["measured_word_count"] == actual_count
    assert result["word_count_in_range"] == (
        240 <= actual_count <= 290
    )
    assert result["publication_ready"] is False


def test_scriptwriter_validation_revision_repairs_missing_title():
    invalid_script = make_script(250)
    invalid_script.pop("title")

    llm = FakeLLM([
        invalid_script,
        make_script(250),
    ])
    agent = Scriptwriter(llm=llm)

    first_result = agent.execute({
        "topic": "Why languages differ",
        "target_words": {"min": 240, "max": 290},
    })

    assert "title" not in first_result

    revision_payload = {
        "topic": "Why languages differ",
        "target_words": {"min": 240, "max": 290},
        "validation_feedback": (
            "Please revise your script output. Script title is missing."
        ),
        "previous_output": first_result,
        "revision_attempt": 1,
    }

    revised_result = agent.execute(revision_payload)

    assert revised_result["title"] == "Test narration"
    assert revised_result["word_count_in_range"] is True
    assert len(llm.calls) == 2
    assert "VALIDATION REVISION MODE" in llm.calls[1]["system_prompt"]
    assert "Script title is missing" in (
        llm.calls[1]["payload"]["revision_requirements"]["validation_feedback"]
    )
    assert "title" in (
        llm.calls[1]["payload"]["revision_requirements"]["required_fields"]
    )


def test_scriptwriter_validation_revision_repairs_schema_without_word_gate():
    invalid_script = make_script(250)
    invalid_script.pop("title")

    llm = FakeLLM([
        invalid_script,
        make_script(200),
        make_script(200),
    ])
    agent = Scriptwriter(llm=llm)

    first_result = agent.execute({
        "topic": "Why languages differ",
        "target_words": {"min": 240, "max": 290},
    })
    assert "title" not in first_result

    revised_result = agent.execute({
        "topic": "Why languages differ",
        "target_words": {"min": 240, "max": 290},
        "validation_feedback": "Script title is missing.",
        "previous_output": first_result,
        "revision_attempt": 1,
    })

    assert revised_result["title"] == "Test narration"
    assert revised_result["measured_word_count"] == 200
    assert revised_result["word_count_in_range"] is False
    assert len(llm.calls) == 2
    assert "VALIDATION REVISION MODE" in llm.calls[1]["system_prompt"]

def test_scriptwriter_compacts_payload_without_losing_evidence_limits():
    payload = {
        "topic": "Why languages differ",
        "target_words": {"min": 240, "max": 290},
        "idea": {
            "topic": "Why languages differ",
            "working_title": "Language Evolution",
            "content_angle": "Geography and migration",
            "opening_hook": "Why do languages sound different?",
            "unused_metadata": "should not be included",
        },
        "research": {
            "source_status": "candidate_not_checked",
            "key_claims": [
                {
                    "claim": "Migration influenced language development.",
                    "verification_needed": "Yes",
                    "source_url": "https://example.invalid",
                }
            ],
            "uncertainty_notes": [
                "Candidate mapping does not establish scientific support."
            ],
            "evidence_map": [
                {
                    "claim": "Migration influenced language development.",
                    "mapping_status": "CANDIDATES_FOUND",
                    "candidate_sources": [
                        {"source_id": "doi:example-1"},
                        {"source_id": "doi:example-2"},
                    ],
                }
            ],
            "source_verification_reports": [
                {"large_metadata": "x" * 20000}
            ],
        },
        "fact_check": {
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "claim_assessments": [
                {
                    "claim": "Migration influenced language development.",
                    "assessment": "ACCURATE",
                    "reason": "Migration can influence language development.",
                }
            ],
            "issues": ["Sources have not been independently verified."],
            "source_review_required": True,
            "source_status_at_decision": "candidate_not_checked",
            "eligible_source_count": 0,
            "approved_pair_count": 0,
            "claims_that_must_not_be_used": ["An unsupported claim."],
            "source_verification_reports": [
                {"large_metadata": "y" * 20000}
            ],
        },
    }

    compact = Scriptwriter._compact_payload(payload)

    assert compact["idea"]["working_title"] == "Language Evolution"
    assert "unused_metadata" not in compact["idea"]

    assert compact["research"]["source_status"] == "candidate_not_checked"
    assert compact["research"]["key_claims"][0]["claim"].startswith("Migration")
    assert compact["research"]["uncertainty_notes"]
    assert compact["research"]["evidence_map"][0]["candidate_source_count"] == 2
    assert "source_verification_reports" not in compact["research"]

    assert compact["fact_check"]["verdict"] == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert compact["fact_check"]["source_review_required"] is True
    assert compact["fact_check"]["eligible_source_count"] == 0
    assert compact["fact_check"]["approved_pair_count"] == 0
    assert compact["must_avoid"] == ["An unsupported claim."]

    original_size = len(json.dumps(payload))
    compact_size = len(json.dumps(compact))

    assert compact_size < original_size / 2


def test_scriptwriter_does_not_revise_only_for_word_count():
    llm = FakeLLM([
        make_script(180),
        make_script(250),
    ])
    agent = Scriptwriter(llm=llm)

    payload = {
        "topic": "Why languages differ",
        "target_words": {"min": 240, "max": 290},
        "research": {
            "source_status": "candidate_not_checked",
            "key_claims": [{"claim": "Migration influences languages."}],
            "source_verification_reports": [
                {"metadata": "x" * 20000}
            ],
        },
        "fact_check": {
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "issues": ["Sources need human review."],
            "eligible_source_count": 0,
            "approved_pair_count": 0,
        },
    }

    result = agent.execute(payload)

    assert result["measured_word_count"] == 180
    assert result["word_count_in_range"] is False
    assert len(llm.calls) == 1

    sent = llm.calls[0]["payload"]
    assert sent["research"]["source_status"] == "candidate_not_checked"
    assert "source_verification_reports" not in sent["research"]
    assert sent["fact_check"]["approved_pair_count"] == 0

def test_validation_revision_uses_compact_payload_and_preserves_source_limits():
    llm = FakeLLM([make_script(250)])
    agent = Scriptwriter(llm=llm)

    payload = {
        "topic": "Why languages differ",
        "target_words": {"min": 240, "max": 290},
        "research": {
            "source_status": "candidate_not_checked",
            "key_claims": [
                {"claim": "Migration influenced language development."}
            ],
            "uncertainty_notes": [
                "Candidate sources are not verified evidence."
            ],
            "source_verification_reports": [
                {"large_metadata": "x" * 20000}
            ],
            "scholarly_sources": [{"abstract": "y" * 20000}],
        },
        "fact_check": {
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "source_review_required": True,
            "source_status_at_decision": "candidate_not_checked",
            "eligible_source_count": 0,
            "approved_pair_count": 0,
            "issues": ["Sources require human review."],
        },
        "validation_feedback": "Script title is missing.",
        "previous_output": {"narration": "A previous draft."},
        "revision_attempt": 1,
    }

    result = agent.execute(payload)

    assert result["word_count_in_range"] is True
    assert len(llm.calls) == 1

    sent = llm.calls[0]["payload"]
    assert "source_verification_reports" not in sent["research"]
    assert "scholarly_sources" not in sent["research"]
    assert sent["research"]["source_status"] == "candidate_not_checked"
    assert sent["fact_check"]["verdict"] == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert sent["fact_check"]["approved_pair_count"] == 0
    assert sent["revision_requirements"]["validation_feedback"] == (
        "Script title is missing."
    )

    prompt = llm.calls[0]["system_prompt"]
    assert "Treat candidate sources" in prompt
    assert "NEEDS_HUMAN_SOURCE_REVIEW" in prompt
