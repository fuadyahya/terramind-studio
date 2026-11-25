import json

import pytest

from agents.researcher import Researcher
from agents.fact_checker import FactChecker


CLAIM = "Earthquake rupture mechanisms"
DOI = "10.1234/earthquake-test"
SOURCE_ID = "doi:" + DOI


class FakeResearchEngine:
    def __init__(self):
        self.queries = []

    def search(self, query, limit=5):
        self.queries.append(query)
        return {
            "openalex": [{
                "provider": "OpenAlex",
                "title": "Earthquake rupture mechanisms",
                "doi": DOI,
                "publication_year": 2024,
                "authors": ["Test Author"],
                "journal": "Test Journal",
                "landing_page": "https://example.org/paper",
                "abstract": (
                    "This study investigates earthquake rupture "
                    "mechanisms and seismic fault processes."
                ),
                "abstract_status": "AVAILABLE",
                "retrieval_status": "SUCCESS",
                "evidence_status": "NOT_YET_CHECKED",
            }],
            "crossref": [],
        }


class FakeResearchLLM:
    def __init__(self, research_question=CLAIM):
        self.research_question = research_question

    def chat_json(self, prompt, payload):
        return json.dumps({
            "research_question": self.research_question,
            "key_claims": [{"claim": CLAIM}],
            "uncertainty_notes": [],
        })


class FakeFullTextRetriever:
    def __init__(self):
        self.calls = []

    def retrieve(self, source):
        self.calls.append(source["source_id"])
        return {
            "retrieval_status": "FULL_TEXT_AVAILABLE",
            "download_status": "PDF_DOWNLOADED",
            "text_extraction_status": "TEXT_EXTRACTED",
            "full_text": (
                "Full paper text: earthquake rupture mechanisms "
                "and seismic fault processes."
            ),
            "full_text_length": 88,
            "retrieved_url": "https://example.org/paper.pdf",
        }


class FakeSourceVerifier:
    def __init__(self, status):
        self.status = status
        self.calls = []

    def verify_source(self, source):
        self.calls.append(source["source_id"])

        if self.status == "API_ERROR":
            raise RuntimeError("Mock Crossref API unavailable")

        return {
            "source_id": source["source_id"],
            "doi_verification": {
                "doi": source.get("doi"),
                "status": "DOI_REGISTERED",
            },
            "identity_verification": {
                "status": self.status,
                "metadata_comparison": {
                    "status": "MATCH" if self.status == "IDENTITY_VERIFIED"
                    else "MISMATCH"
                },
            },
            "landing_page_check": {
                "status": "ACCESSIBLE",
                "http_status": 200,
            },
            "evidence_status": "NOT_YET_CHECKED",
            "source_status": "candidate_not_checked",
            "limitations": [],
        }


class FakeFactCheckerLLM:
    def __init__(self):
        self.calls = []

    def chat_json(self, prompt, payload):
        self.calls.append((prompt, payload))

        if prompt == FactChecker.CLAIM_PROMPT:
            return json.dumps({
                "claim_assessments": [{
                    "claim": CLAIM,
                    "assessment": "ACCURATE",
                    "reason": "Mock assessment.",
                    "safe_wording": "",
                }],
                "issues": [],
                "claims_that_must_not_be_used": [],
                "safe_wording": [],
            })

        if prompt == FactChecker.EVIDENCE_PROMPT:
            pairs = payload.get("approved_claim_source_pairs", [])
            return json.dumps({
                "evidence_assessments": [{
                    "claim": pair["claim"],
                    "source_id": pair["source_id"],
                    "source_title": "Earthquake rupture mechanisms",
                    "source_doi": DOI,
                    "classification": "SUPPORTS",
                    "reason": "Mock evidence assessment.",
                } for pair in pairs]
            })

        raise AssertionError("Unexpected evaluator prompt")


def run_pipeline(identity_status, research_question=CLAIM):
    verifier = FakeSourceVerifier(identity_status)
    retriever = FakeFullTextRetriever()
    research_engine = FakeResearchEngine()

    researcher = Researcher(
        llm=FakeResearchLLM(research_question),
        demo=False,
        research_engine=research_engine,
        source_verifier=verifier,
        full_text_retriever=retriever,
    )

    # Keep semantic relevance deterministic; no external LLM call.
    # topic_profile is accepted (and ignored) to match the production
    # signature, which carries the deterministic concept vocabulary.
    def fake_relevance(claims, sources, evidence_map, topic_profile=None):
        coverage = [{
            "claim_id": "claim_001",
            "claim": CLAIM,
            "candidate_coverage_status": "COVERED",
            "relevant_source_ids": [SOURCE_ID],
        }]
        assessments = [{
            "claim_id": "claim_001",
            "claim": CLAIM,
            "source_id": SOURCE_ID,
            "relevance_level": "HIGH",
            "relevance_score": 95,
            "abstract_quality": "ADEQUATE",
            "evidence_scope": "DIRECT",
            "assessment_status": "ASSESSED",
        }]
        return assessments, coverage, "COMPLETED"

    researcher._assess_candidate_relevance = fake_relevance

    research_result = researcher.execute({
        "topic": CLAIM,
        "idea": {"topic": CLAIM}
    })

    fact_llm = FakeFactCheckerLLM()
    fact_checker = FactChecker(llm=fact_llm, demo=False)

    fact_result = fact_checker.execute({
        "idea": {"topic": CLAIM},
        "research": research_result,
    })

    return (
        research_result, fact_result, verifier, fact_llm,
        retriever, research_engine
    )


@pytest.mark.parametrize(
    "identity_status",
    [
        "IDENTITY_VERIFIED",
        "IDENTITY_MISMATCH",
        "API_ERROR",
    ],
)
def test_researcher_to_factchecker_identity_pipeline(identity_status):
    research, fact, verifier, fact_llm, retriever, _ = run_pipeline(
        identity_status
    )

    assert len(verifier.calls) == 1
    assert verifier.calls[0] == SOURCE_ID

    assert retriever.calls == [SOURCE_ID]
    source = research["scholarly_sources"][0]
    assert source["retrieval_status"] == "SUCCESS"
    assert source["full_text_retrieval_status"] == "FULL_TEXT_AVAILABLE"
    assert source["text_extraction_status"] == "TEXT_EXTRACTED"
    assert "Full paper text" in source["full_text"]

    assert len(research["source_verification_reports"]) == 1
    assert research["source_status"] == "candidate_not_checked"

    report = research["source_verification_reports"][0]

    if identity_status == "API_ERROR":
        assert report["doi_verification"]["status"] == "VERIFICATION_ERROR"
        assert report["identity_verification"]["status"] == (
            "IDENTITY_UNVERIFIED"
        )
        assert report["landing_page_check"]["status"] == "UNKNOWN"

        assert fact["eligible_source_count"] == 1
        assert fact["approved_pair_count"] == 1

    elif identity_status == "IDENTITY_MISMATCH":
        assert report["identity_verification"]["status"] == (
            "IDENTITY_MISMATCH"
        )

        assert fact["eligible_source_count"] == 0
        assert fact["approved_pair_count"] == 0

        evidence_calls = [
            call for call in fact_llm.calls
            if call[0] == FactChecker.EVIDENCE_PROMPT
        ]
        assert evidence_calls == []

    else:
        assert report["identity_verification"]["status"] == (
            "IDENTITY_VERIFIED"
        )

        assert fact["eligible_source_count"] == 1
        assert fact["approved_pair_count"] == 1

        evidence_calls = [
            call for call in fact_llm.calls
            if call[0] == FactChecker.EVIDENCE_PROMPT
        ]
        assert len(evidence_calls) == 1
        evidence_payload = evidence_calls[0][1]
        passed_source = evidence_payload["scholarly_sources"][0]
        assert "Full paper text" in passed_source["full_text"]
        assert passed_source["abstract"]
        assert evidence_payload["source_material_guidance"]

    # Identity verification never upgrades the research source status.
    assert research["source_status"] == "candidate_not_checked"

    # No scenario may bypass the independent source-status publication gate.
    assert fact["verdict"] == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert fact["source_review_required"] is True


def test_researcher_ignores_off_topic_generated_research_question():
    (
        research, fact, verifier, fact_llm,
        retriever, research_engine
    ) = run_pipeline(
        "IDENTITY_VERIFIED",
        research_question="The cosmic language connection",
    )

    assert research_engine.queries == [CLAIM]
    assert research["research_question"] == CLAIM
    assert research["scholarly_search_status"] == "COMPLETED"
