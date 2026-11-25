import json

from agents.fact_checker import FactChecker


CLAIM = (
    "Languages differ in how they encode sensory experiences, "
    "partly influenced by cultural preoccupations."
)
SOURCE_ID = "doi:10.1073/pnas.1720419115"


class FakeEvaluator:
    def __init__(self):
        self.calls = []

    def chat_json(self, prompt, payload):
        self.calls.append((prompt, payload))

        if prompt == FactChecker.CLAIM_PROMPT:
            return json.dumps({
                "claim_assessments": [{
                    "claim": CLAIM,
                    "assessment": "NEEDS_QUALIFICATION",
                    "reason": "The causal wording needs qualification.",
                    "safe_wording": (
                        "Languages differ in how they encode sensory "
                        "experiences, and cultural preoccupations partly "
                        "influence which sensory domains receive more "
                        "detailed linguistic expression."
                    ),
                }]
            })

        if prompt == FactChecker.EVIDENCE_PROMPT:
            pairs = payload["approved_claim_source_pairs"]
            return json.dumps({
                "evidence_assessments": [{
                    "claim": pair["claim"],
                    "source_id": pair["source_id"],
                    "source_title": "Differential coding of perception",
                    "source_doi": "10.1073/pnas.1720419115",
                    "classification": "SUPPORTS",
                    "evidence_scope": "DIRECT",
                    "reason": "The abstract discusses sensory coding "
                              "and cultural preoccupations.",
                } for pair in pairs]
            })

        raise AssertionError("Unexpected evaluator prompt")


def make_research():
    return {
        "research_question": "Language diversity",
        "source_status": "candidate_not_checked",
        "key_claims": [{
            "claim": CLAIM,
            "research_classification": "EVIDENCE_BACKED",
            "evidence_source_ids": [SOURCE_ID],
            "direct_evidence_source_ids": [SOURCE_ID],
            "contextual_evidence_source_ids": [],
        }],
        "candidate_coverage": [{
            "claim": CLAIM,
            "candidate_coverage_status": "COVERED",
            "relevant_source_ids": [SOURCE_ID],
            "direct_evidence_source_ids": [SOURCE_ID],
        }],
        "scholarly_sources": [{
            "source_id": SOURCE_ID,
            "title": "Differential coding of perception",
            "doi": "10.1073/pnas.1720419115",
            "abstract": (
                "Languages differ in how they encode sensory domains. "
                "Cultural preoccupations partly explain this variation."
            ),
            "full_text": "",
        }],
        "source_verification_reports": [{
            "source_id": SOURCE_ID,
            "identity_verification": {
                "status": "IDENTITY_VERIFIED"
            },
        }],
        "unresolved_research_questions": [],
    }


def test_evidence_prompt_requires_exact_source_id():
    assert '"source_id": "exact approved source_id"' in (
        FactChecker.EVIDENCE_PROMPT
    )
    assert '"evidence_scope": "DIRECT | CONTEXTUAL | NOT_CLEAR"' in (
        FactChecker.EVIDENCE_PROMPT
    )


def test_evidence_normalizer_rejects_missing_source_id():
    checker = FactChecker(llm=None, demo=False)

    result = checker._normalize_evidence(
        [{
            "claim": CLAIM,
            "source_title": "Differential coding of perception",
            "classification": "SUPPORTS",
        }],
        allowed_pairs={(CLAIM, SOURCE_ID)},
    )

    assert result == []


def test_claim_evaluator_receives_only_claim_text():
    fake_llm = FakeEvaluator()
    checker = FactChecker(llm=fake_llm, demo=False)

    result = checker.execute({"research": make_research()})

    claim_calls = [
        payload for prompt, payload in fake_llm.calls
        if prompt == FactChecker.CLAIM_PROMPT
    ]
    assert len(claim_calls) == 1
    assert claim_calls[0] == {"claims": [{"claim": CLAIM}]}


def test_evidence_source_id_survives_full_fact_check_flow():
    fake_llm = FakeEvaluator()
    checker = FactChecker(llm=fake_llm, demo=False)

    result = checker.execute({"research": make_research()})

    assert len(result["evidence_assessments"]) == 1
    assert result["evidence_assessments"][0]["source_id"] == SOURCE_ID
    assert result["evidence_assessments"][0]["classification"] == "SUPPORTS"


def test_unverified_source_still_requires_human_review():
    fake_llm = FakeEvaluator()
    checker = FactChecker(llm=fake_llm, demo=False)

    result = checker.execute({"research": make_research()})

    assert result["verdict"] == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert result["source_review_required"] is True
    assert result["source_status_at_decision"] == "candidate_not_checked"
