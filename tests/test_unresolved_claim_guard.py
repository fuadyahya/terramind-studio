"""UNRESOLVED-claim leakage guard — production failure 20261117T064104Z.

The Researcher emitted two unsupported claims for the language-diversity
question (genetic competencies of infants; genetic factors and complex
sentences). Both were UNRESOLVED with no verified evidence. The Fact
Checker returned NEEDS_HUMAN_SOURCE_REVIEW and listed both as open
questions, yet the Scriptwriter asserted one as fact; the handoff gate
blocked it, including after one revision.

Fixtures below are faithful reconstructions from the failure report
(production artifacts live on the WSL host). These tests pin the guard:
unresolved claims are never facts, insufficient verified evidence fails
closed before any LLM call, and revisions receive the exact finding
plus the claim classification.
"""

import json
import logging

import pytest

from agents.scriptwriter import Scriptwriter, ScriptSchemaError
from core.director import StudioDirector
from core.handoff_validator import HandoffValidator

TOPIC = "Why Do Languages Around the World Differ?"
CLAIM_INFANTS = (
    "The genetic competencies of infants contribute to the diversity "
    "of languages around the world."
)
CLAIM_SENTENCES = (
    "The ability to form complex sentences is influenced by genetic "
    "factors across different languages."
)
QUESTION_SENTENCES = (
    "What reliable evidence, if any, supports or explains: "
    "the ability to form complex sentences is influenced by genetic "
    "factors across different languages?"
)
QUESTION_INFANTS = (
    "What reliable evidence, if any, supports or explains: "
    "the genetic competencies of infants contribute to the diversity "
    "of languages around the world?"
)


def unresolved_research():
    return {
        "research_question": TOPIC,
        "source_status": "candidate_not_checked",
        "scholarly_search_status": "COMPLETED",
        "key_claims": [
            {
                "claim": CLAIM_INFANTS,
                "research_classification": "UNRESOLVED",
                "evidence_source_ids": [],
                "direct_evidence_source_ids": [],
                "contextual_evidence_source_ids": [],
                "evidence_basis": "No adequate direct or contextual candidate evidence assessed.",
                "evidence_status": "PROVISIONAL_NOT_VERIFIED",
            },
            {
                "claim": CLAIM_SENTENCES,
                "research_classification": "UNRESOLVED",
                "evidence_source_ids": [],
                "direct_evidence_source_ids": [],
                "contextual_evidence_source_ids": [],
                "evidence_basis": "No adequate direct or contextual candidate evidence assessed.",
                "evidence_status": "PROVISIONAL_NOT_VERIFIED",
            },
        ],
        "unresolved_research_questions": [
            QUESTION_INFANTS,
            QUESTION_SENTENCES,
        ],
        "uncertainty_notes": [
            "Retrieved publication metadata and abstracts are candidate "
            "material only."
        ],
        "evidence_map": [],
    }


def make_payload(**overrides):
    payload = {
        "topic": TOPIC,
        "target_words": {"min": 270, "max": 350},
        "target_duration_seconds": 115,
        "idea": {"topic": TOPIC},
        "research": unresolved_research(),
        "fact_check": {
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "claim_assessments": [],
            "safe_wording": [],
            "claims_that_must_not_be_used": [],
            "issues": ["Sources have not been verified."],
            "source_review_required": True,
            "eligible_source_count": 0,
            "approved_pair_count": 0,
        },
    }
    payload.update(overrides)
    return payload


def script_with_narration(narration):
    return {
        "title": "Why Languages Differ",
        "hook": "Why does the world sound different?",
        "narration": narration,
        "closing_line": "Every language carries a history.",
        "word_count": len(narration.split()),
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


def validate_script(narration, research=None):
    research = research if research is not None else unresolved_research()
    return HandoffValidator().validate(
        stage="script",
        topic=TOPIC,
        source={
            "research": research,
            "fact_check": {
                "claim_assessments": [],
                "claims_that_must_not_be_used": [],
            },
        },
        output={"title": "Why Languages Differ", "narration": narration},
    )


# -------------------------------------------------- structural separation

def test_unresolved_claims_never_reach_factual_claim_list():
    compact = Scriptwriter._compact_payload(make_payload())

    assert compact["research"]["key_claims"] == []
    assert compact["research"]["verified_claim_count"] == 0
    assert compact["research"]["contextual_claim_count"] == 0

    unresolved = compact["research"]["unresolved_claims"]
    assert [item["claim"] for item in unresolved] == [
        CLAIM_INFANTS,
        CLAIM_SENTENCES,
    ]
    assert all(
        item["research_classification"] == "UNRESOLVED"
        for item in unresolved
    )


def test_open_questions_are_labeled_and_separate():
    compact = Scriptwriter._compact_payload(make_payload())

    assert compact["research"]["open_questions"] == [
        QUESTION_INFANTS[:300],
        QUESTION_SENTENCES[:300],
    ]
    # Open questions carry no answer; the payload does not leak the
    # unsupported claims as facts anywhere else.
    flat = json.dumps(compact["research"])
    assert '"key_claims": []' in flat


# -------------------------------------------------------- fail-closed gate

def test_execute_fails_closed_when_every_claim_is_unresolved():
    llm = FakeLLM([script_with_narration("irrelevant")])

    with pytest.raises(ScriptSchemaError) as excinfo:
        Scriptwriter(llm=llm).execute(make_payload())

    message = str(excinfo.value)
    assert "UNRESOLVED" in message or "insufficient" in message.lower()
    assert llm.calls == []  # fail-closed BEFORE any LLM tokens


def test_execute_fails_closed_on_empty_research():
    llm = FakeLLM([script_with_narration("irrelevant")])

    payload = make_payload(research=unresolved_research())
    payload["research"] = {**payload["research"], "key_claims": []}

    with pytest.raises(ScriptSchemaError):
        Scriptwriter(llm=llm).execute(payload)

    assert llm.calls == []


def test_director_reports_script_stage_failed_safely():
    """The pipeline must stop cleanly, not crash and not emit a script."""
    agent = Scriptwriter(llm=FakeLLM([script_with_narration("irrelevant")]))

    director = StudioDirector.__new__(StudioDirector)

    with pytest.raises(Exception) as excinfo:
        director._execute_validated_agent(
            stage="script",
            agent_obj=agent,
            payload=make_payload(),
            topic=TOPIC,
            demo=False,
            validator=HandoffValidator(),
            logger=logging.getLogger("unresolved-guard-test"),
        )

    exc = excinfo.value
    report = getattr(exc, "report", None)
    assert report is not None, exc
    assert report["status"] == "FAILED"
    assert "insufficient" in report["error_message"].lower() \
        or "UNRESOLVED" in report["error_message"]


# ------------------------------------------- open question usage allowed

def test_unresolved_question_passes_validator_as_open_question():
    narration = (
        TOPIC + " " + QUESTION_SENTENCES + " What does the evidence "
        "actually show? Researchers are still investigating these "
        "questions, and the answers remain open."
    )
    report = validate_script(narration)

    assert not any(
        "UNRESOLVED" in issue for issue in report["issues"]
    ), report["issues"]


def test_unresolved_claim_as_assertion_is_blocked():
    narration = (
        TOPIC + ". " + CLAIM_SENTENCES +
        " That is what science tells us."
    )
    report = validate_script(narration)

    assert report["status"] == "BLOCKED"
    unresolved_issues = [
        issue for issue in report["issues"] if "UNRESOLVED" in issue
    ]
    assert unresolved_issues, report["issues"]
    assert any(
        "UNRESOLVED" in issue
        and CLAIM_SENTENCES in issue
        for issue in unresolved_issues
    )


def test_validator_message_forbids_paraphrase_as_fix():
    narration = TOPIC + ". " + CLAIM_INFANTS
    report = validate_script(narration)

    issue = next(
        issue for issue in report["issues"] if "UNRESOLVED" in issue
    )
    assert "UNRESOLVED" in issue
    assert "paraphrase" in issue.lower()
    assert "open question" in issue.lower()


# ---------------------------------------------------------- revision flow

def test_revision_of_unresolved_only_payload_fails_closed():
    """Even in revision mode, an all-UNRESOLVED payload cannot be repaired.

    Without usable research there is nothing a script may legitimately
    say; asking for a "repair" would only invite new fabrications.
    """
    research = unresolved_research()
    payload = make_payload(
        validation_feedback=(
            "Please revise your script output. Resolve these findings: "
            "Script presents an UNRESOLVED research claim as an assertion "
            "(classification: UNRESOLVED, no verified supporting evidence): "
            + CLAIM_SENTENCES
            + " | Remove the assertion entirely, or reframe it as an "
            "explicit open question (ending with a question mark). Do "
            "not paraphrase it into another factual statement."
        ),
        previous_output=script_with_narration(TOPIC + ". " + CLAIM_SENTENCES),
        revision_attempt=1,
    )

    llm = FakeLLM([script_with_narration(
        TOPIC + ". " + QUESTION_SENTENCES + " Open questions remain."
    )])

    with pytest.raises(ScriptSchemaError):
        Scriptwriter(llm=llm).execute(payload)
    assert llm.calls == []


def test_revision_requirements_include_unresolved_claims():
    """Revision requirements pair each unresolved claim with its ban."""
    research = unresolved_research()
    research["key_claims"].append({
        "claim": "Migration and contact shaped vocabulary borrowing.",
        "research_classification": "CONTEXTUAL",
        "evidence_source_ids": ["doi:10.0000/example"],
        "evidence_basis": "Related scholarship.",
    })
    payload = make_payload(
        research=research,
        validation_feedback=(
            "Script presents an UNRESOLVED research claim as an assertion "
            "(classification: UNRESOLVED): " + CLAIM_SENTENCES
        ),
        previous_output=script_with_narration("draft"),
        revision_attempt=1,
    )

    llm = FakeLLM([script_with_narration(
        TOPIC + ". Migration shapes vocabulary "
        + QUESTION_SENTENCES
    )])
    Scriptwriter(llm=llm).execute(payload)

    requirements = llm.calls[0]["payload"]["revision_requirements"]
    mandatory = requirements["mandatory_unresolved_claims"]
    claims = [item["claim"] for item in mandatory]
    assert CLAIM_INFANTS in claims
    assert CLAIM_SENTENCES in claims
    assert "Migration" not in " ".join(claims)
    for item in mandatory:
        assert "paraphras" in item["instruction"].lower()
        assert "open question" in item["instruction"].lower()
        assert item["research_classification"] == "UNRESOLVED"


def test_evidence_backed_claim_without_ids_is_not_promoted():
    """A claim labeled EVIDENCE_BACKED with no traceable source ids is
    treated as unusable rather than promoted into factual narration."""
    research = unresolved_research()
    research["key_claims"][0]["research_classification"] = "EVIDENCE_BACKED"
    research["key_claims"][0]["evidence_source_ids"] = []
    research["key_claims"][0]["direct_evidence_source_ids"] = []

    compact = Scriptwriter._compact_payload(make_payload(research=research))

    assert compact["research"]["key_claims"] == []
    banned = [
        item["claim"] for item in compact["research"]["unresolved_claims"]
    ]
    assert CLAIM_INFANTS in banned

    # And the generation path fails closed before any LLM call.
    llm = FakeLLM([script_with_narration("irrelevant")])

    with pytest.raises(ScriptSchemaError):
        Scriptwriter(llm=llm).execute(make_payload(research=research))

    assert llm.calls == []


# ----------------------------------------- usable claims stay available

def test_verified_claim_flows_into_factual_list():
    research = unresolved_research()
    research["key_claims"][0]["research_classification"] = "EVIDENCE_BACKED"
    research["key_claims"][0]["evidence_source_ids"] = ["doi:10.0000/a"]

    compact = Scriptwriter._compact_payload(make_payload(research=research))

    assert [
        item["claim"] for item in compact["research"]["key_claims"]
    ] == [CLAIM_INFANTS]
    assert compact["research"]["verified_claim_count"] == 1


def test_contextual_claim_flows_into_factual_list_qualified():
    research = unresolved_research()
    research["key_claims"][1]["research_classification"] = "CONTEXTUAL"

    compact = Scriptwriter._compact_payload(make_payload(research=research))

    claims = compact["research"]["key_claims"]
    assert [item["claim"] for item in claims] == [CLAIM_SENTENCES]
    assert claims[0]["research_classification"] == "CONTEXTUAL"


def test_mixed_payload_executes_with_usable_claim():
    research = unresolved_research()
    research["key_claims"][0]["research_classification"] = "CONTEXTUAL"

    narration = (
        TOPIC + ". "
        "Migration and contact shape how languages change over time."
    )
    llm = FakeLLM([script_with_narration(narration)])

    result = Scriptwriter(llm=llm).execute(make_payload(research=research))

    assert result["title"] == "Why Languages Differ"
    assert len(llm.calls) == 1


# ------------------------------------------- safe-wording path preserved

def test_safe_wording_contract_still_applies_alongside_guard():
    safe_wording = (
        "Cultural factors shape how languages evolve, but language "
        "diversity also reflects migration, geography, and contact."
    )
    claim = "Language diversity is influenced by cultural preoccupations."
    research = unresolved_research()
    research["key_claims"] = [{
        "claim": claim,
        "research_classification": "CONTEXTUAL",
        "evidence_source_ids": [],
        "evidence_status": "PROVISIONAL_NOT_VERIFIED",
    }]
    payload = make_payload(
        research=research,
        fact_check={
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "claim_assessments": [{
                "claim": claim,
                "assessment": "NEEDS_QUALIFICATION",
                "reason": "Overstated.",
                "safe_wording": safe_wording,
            }],
            "safe_wording": [safe_wording],
            "claims_that_must_not_be_used": [],
            "source_review_required": True,
            "eligible_source_count": 0,
            "approved_pair_count": 0,
        },
        validation_feedback="revise",
        previous_output=script_with_narration("draft"),
        revision_attempt=1,
    )
    llm = FakeLLM([script_with_narration(TOPIC + ". " + safe_wording)])

    Scriptwriter(llm=llm).execute(payload)

    requirements = llm.calls[0]["payload"]["revision_requirements"]
    assert requirements["mandatory_verbatim_phrases"] == [safe_wording]
    # Both contracts coexist: safe wording AND unresolved guard.
    assert requirements["mandatory_unresolved_claims"] == []
