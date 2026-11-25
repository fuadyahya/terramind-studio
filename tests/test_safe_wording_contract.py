"""Safe-wording payload contract regression tests.

Job 20261116T192425Z: Scriptwriter was BLOCKED after one revision with
"Script does not use the required safe wording for a claim requiring
qualification: Language diversity is influenced by cultural preoccupations
in different societies." Verified during this fix: the approved safe
wording survives compaction and reaches the model, but the revision
feedback never named the replacement sentence, the mandatory list was
unpaired with claims, and nothing failed fast when no safe wording
existed. These tests pin the corrected contract.
"""

import json
import logging

import pytest

from agents.scriptwriter import Scriptwriter, ScriptSchemaError
from core.director import StudioDirector
from core.handoff_validator import HandoffValidator


TOPIC = "Why Do Languages Around the World Differ?"
CLAIM = (
    "Language diversity is influenced by cultural preoccupations "
    "in different societies."
)
SAFE_WORDING = (
    "Cultural factors play a role in how languages evolve, but language "
    "diversity also reflects migration, geography, and historical contact "
    "between speech communities."
)


def make_fact_check(safe_wording=SAFE_WORDING, assessment="NEEDS_QUALIFICATION"):
    return {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "claim_assessments": [
            {
                "claim": CLAIM,
                "assessment": assessment,
                "reason": "Overstated; evidence supports cautious framing.",
                "safe_wording": safe_wording,
            }
        ],
        "safe_wording": [safe_wording] if safe_wording else [],
        "claims_that_must_not_be_used": [],
        "source_review_required": True,
        "source_status_at_decision": "candidate_not_checked",
        "eligible_source_count": 0,
        "approved_pair_count": 0,
    }


def make_payload(**overrides):
    payload = {
        "topic": TOPIC,
        "target_words": {"min": 240, "max": 290},
        "target_duration_seconds": 115,
        "idea": {"topic": TOPIC},
        "research": {
            "research_question": TOPIC,
            "source_status": "candidate_not_checked",
            "scholarly_search_status": "FAILED",
            "key_claims": [{"claim": CLAIM}],
            "unresolved_research_questions": ["What drives divergence?"],
            "uncertainty_notes": [],
        },
        "fact_check": make_fact_check(),
    }
    payload.update(overrides)
    return payload


def script_with_narration(narration):
    return {
        "title": "Why Languages Differ",
        "hook": "Why do languages differ?",
        "narration": narration,
        "closing_line": "Languages carry history.",
        "pronunciation_notes": [],
    }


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


def validate_script(fact_check, narration, topic=TOPIC):
    return HandoffValidator().validate(
        stage="script",
        topic=topic,
        source={
            "research": {"key_claims": [{"claim": CLAIM}]},
            "fact_check": fact_check,
        },
        output={
            "title": "Why Languages Differ",
            "narration": narration,
        },
    )


# 1. Safe wording survives compaction unchanged.
def test_safe_wording_survives_compaction_verbatim():
    tricky = (
        "Cultural factors matter, but \"no single cause\" explains it; "
        "migration, geography & contact all contribute — unevenly."
    )
    payload = make_payload(
        fact_check=make_fact_check(safe_wording=tricky)
    )

    compact = Scriptwriter._compact_payload(payload)

    item = compact["fact_check"]["claim_assessments"][0]
    assert item["safe_wording"] == tricky
    assert item["claim"] == CLAIM
    assert item["assessment"] == "NEEDS_QUALIFICATION"
    assert compact["safe_wording"] == [tricky]
    assert compact["fact_check"]["claims_that_must_not_be_used"] == []


# 1b. Source-review status and verdict survive compaction.
def test_source_review_status_preserved_through_compaction():
    payload = make_payload()

    compact = Scriptwriter._compact_payload(payload)

    assert compact["fact_check"]["verdict"] == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert compact["fact_check"]["source_review_required"] is True
    assert compact["fact_check"]["source_status_at_decision"] == (
        "candidate_not_checked"
    )
    assert compact["fact_check"]["eligible_source_count"] == 0
    assert compact["fact_check"]["approved_pair_count"] == 0


# 2. mandatory_verbatim_phrases contains the exact sentence.
def test_mandatory_verbatim_phrases_contains_exact_sentence():
    llm = FakeLLM([script_with_narration(f"{TOPIC} {SAFE_WORDING}")])
    payload = make_payload(
        validation_feedback=(
            "Please revise your script output. Script does not use the "
            "required safe wording for a claim requiring qualification: "
            + CLAIM
        ),
        previous_output=script_with_narration("unused"),
        revision_attempt=1,
    )

    Scriptwriter(llm=llm).execute(payload)

    requirements = llm.calls[0]["payload"]["revision_requirements"]
    assert SAFE_WORDING in requirements["mandatory_verbatim_phrases"]


# 3. The revision prompt passes the approved phrase and claim pairing.
def test_revision_prompt_passes_approved_phrase_and_pairing():
    llm = FakeLLM([script_with_narration(f"{TOPIC} {SAFE_WORDING}")])
    payload = make_payload(
        validation_feedback=(
            "Script does not use the required safe wording for a claim "
            "requiring qualification: " + CLAIM
        ),
        previous_output=script_with_narration("draft"),
        revision_attempt=1,
    )

    Scriptwriter(llm=llm).execute(payload)

    requirements = llm.calls[0]["payload"]["revision_requirements"]
    pairs = requirements["mandatory_safe_wording"]
    assert len(pairs) == 1
    assert pairs[0]["claim"] == CLAIM
    assert pairs[0]["required_verbatim_sentence"] == SAFE_WORDING
    assert "character for character" in pairs[0]["instruction"]
    # The instruction tells the model to remove the unqualified claim.
    assert "remove" in pairs[0]["instruction"].lower()
    assert "character for character" in requirements["instruction"].lower() \
        or "mandatory_safe_wording" in requirements["instruction"]


def test_mandatory_phrases_built_from_original_payload_not_compact():
    """Even if the compact copy lost the wording, the contract holds."""
    llm = FakeLLM([script_with_narration(f"{TOPIC} {SAFE_WORDING}")])
    payload = make_payload(
        validation_feedback="revise",
        previous_output=script_with_narration("draft"),
        revision_attempt=1,
    )

    original_compact = Scriptwriter._compact_payload

    def lossy_compact(p):
        compact = original_compact(p)
        compact = json.loads(json.dumps(compact))  # deepcopy
        for item in compact.get("fact_check", {}).get("claim_assessments", []):
            item["safe_wording"] = "CORRUPTED BY COMPACTION"
        return compact

    Scriptwriter._compact_payload = staticmethod(lossy_compact)
    try:
        Scriptwriter(llm=llm).execute(payload)
    finally:
        Scriptwriter._compact_payload = staticmethod(original_compact)

    phrases = llm.calls[0]["payload"]["revision_requirements"][
        "mandatory_verbatim_phrases"
    ]
    assert phrases == [SAFE_WORDING]


# 4. Missing safe wording fails clearly BEFORE any LLM call.
def test_missing_safe_wording_fails_clearly_before_llm():
    llm = FakeLLM([script_with_narration("anything")])
    payload = make_payload(
        fact_check=make_fact_check(safe_wording=""),
    )

    with pytest.raises(ScriptSchemaError) as excinfo:
        Scriptwriter(llm=llm).execute(payload)

    message = str(excinfo.value)
    assert "safe wording" in message.lower()
    assert CLAIM in message
    assert llm.calls == []  # no LLM call was made


def test_missing_safe_wording_in_revision_also_fails_clearly():
    llm = FakeLLM([script_with_narration("anything")])
    payload = make_payload(
        fact_check=make_fact_check(safe_wording="   "),
        validation_feedback="revise",
        previous_output=script_with_narration("draft"),
        revision_attempt=1,
    )

    with pytest.raises(ScriptSchemaError):
        Scriptwriter(llm=llm).execute(payload)

    assert llm.calls == []


# 5. The original unqualified claim is still blocked.
def test_unqualified_claim_still_blocked():
    fact_check = make_fact_check()

    report = validate_script(
        fact_check,
        f"{TOPIC}. {CLAIM}",  # claim verbatim, safe wording absent
    )

    assert report["status"] == "BLOCKED"
    assert any(
        "safe wording" in issue.lower()
        or "qualification" in issue.lower()
        for issue in report["issues"]
    )


def test_safe_wording_with_repeated_claim_is_blocked():
    fact_check = make_fact_check()

    report = validate_script(
        fact_check,
        f"{TOPIC}. {SAFE_WORDING} But to be clear: {CLAIM}",
    )

    assert report["status"] == "BLOCKED"
    assert any(
        "unqualified claim" in issue.lower() for issue in report["issues"]
    )


# 6. Correct safe wording passes.
def test_correct_safe_wording_passes():
    fact_check = make_fact_check()

    report = validate_script(
        fact_check,
        f"{TOPIC}. {SAFE_WORDING}",
    )

    assert report["status"] == "PASS"


def test_revision_feedback_contains_exact_required_sentence():
    fact_check = make_fact_check()

    report = validate_script(
        fact_check,
        f"{TOPIC}. {CLAIM}",
    )

    feedback = HandoffValidator.revision_feedback(report)
    assert SAFE_WORDING in feedback
    assert CLAIM in feedback


# 9. No unbounded retries: exactly one initial attempt + one revision.
def test_failed_revision_blocks_after_exactly_two_executions():
    bad = script_with_narration(f"{TOPIC}. {CLAIM}")  # never contains sw

    class StaticAgent:
        def __init__(self):
            self.calls = 0

        def execute(self, payload):
            self.calls += 1
            return dict(bad)

    director = StudioDirector.__new__(StudioDirector)
    agent = StaticAgent()

    output, report = director._execute_validated_agent(
        stage="script",
        agent_obj=agent,
        payload=make_payload(),
        topic=TOPIC,
        demo=False,
        validator=HandoffValidator(),
        logger=logging.getLogger("safe-wording-test"),
    )

    # One attempt + exactly one bounded revision; no third call.
    assert agent.calls == 2
    assert report["status"] == "BLOCKED"
    assert report["revision_attempts"] == 1
