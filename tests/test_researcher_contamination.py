"""Researcher topic-contamination and evidence-mapping regressions.

Production job 20261117T055800Z ("Why Do Languages Around the World
Differ?"): the Researcher attached off-topic and fused claims
(management-forecast/FTR studies, urban bird tolerance, relational IR)
to the research question. Candidate relevance was granted HIGH from
lexical overlap alone, and candidate coverage reached COVERED without
valid support. Fixtures below are faithful reconstructions built from
the failure report (the production artifacts themselves live on the
WSL host); every contamination class named in the post-mortem is pinned.
"""

import json

import pytest

from agents.researcher import Researcher
from agents.fact_checker import FactChecker

TOPIC = "Why Do Languages Around the World Differ?"
FTR_ID = "doi:10.1111/j.imfr.2187"
BOOK_ID = "doi:10.1037/edu0000500"
BIRDS_ID = "doi:10.1111/1365-2494.12477"
IR_ID = "doi:10.1177/135406882110001"
IMF_ID = "doi:10.5089/9798400269900.003"

FTR_ABSTRACT = (
    "We examine how the future time reference (FTR) properties of "
    "languages affect investor demand for management forecasts across "
    "60 countries and 9,000 firms, using mandatory disclosure reforms "
    "as identification."
)
BOOK_ABSTRACT = (
    "We investigate how shared book reading promotes vocabulary and "
    "language development in early childhood, following 214 children "
    "over three years."
)
BIRDS_ABSTRACT = (
    "Urban tolerance traits vary across species and cities. We compare "
    "noise tolerance and boldness in 48 bird species sampled across "
    "12 cities."
)
IR_ABSTRACT = (
    "This article develops relational perspectives across cultures in "
    "international relations, contrasting Western and East Asian "
    "scholarship."
)
IMF_ABSTRACT = (
    "Central bank boards and monetary policy decisions: board size, "
    "tenure and composition around the world."
)

CLAIM_CULTURAL = (
    "Language diversity is influenced by cultural preoccupations in "
    "different societies."
)
CLAIM_FUSED = (
    "Book reading fosters language development and influences management "
    "forecasts globally."
)
CLAIM_FTR = (
    "Future time reference properties of languages influence investor "
    "demand for management forecasts."
)
CLAIM_AFRICA = (
    "Language diversity is highest near the equator, such as across "
    "Africa."
)
CLAIM_BIRDS = (
    "Urban tolerance traits vary across species and differ between "
    "cities."
)
CLAIM_IR = (
    "Relational perspectives across cultures reframe how states pursue "
    "interests in international relations."
)


def make_candidates():
    """Contaminated retrieval pool exactly as the engine would return it."""
    raw = [
        (FTR_ID, "Language and Management Forecasts Around the World",
         FTR_ABSTRACT),
        (BOOK_ID, "Shared Book Reading and Language Development in "
                  "Early Childhood", BOOK_ABSTRACT),
        (BIRDS_ID, "Urban tolerance traits vary across species and "
                   "cities", BIRDS_ABSTRACT),
        (IR_ID, "Relational perspectives across cultures in "
                 "international relations", IR_ABSTRACT),
        (IMF_ID, "Central Bank Boards and Monetary Policy",
         IMF_ABSTRACT),
    ]
    sources = []
    for source_id, title, abstract in raw:
        sources.append({
            "provider": "OpenAlex",
            "title": title,
            "doi": source_id[len("doi:"):],
            "publication_year": 2023,
            "journal": "Test Journal",
            "landing_page": "https://example.org/" + source_id,
            "abstract": abstract,
            "abstract_status": "AVAILABLE",
            "retrieval_status": "SUCCESS",
        })
    return {"openalex": sources, "crossref": []}


class FakeResearchEngine:
    def __init__(self, pool=None):
        self.pool = pool if pool is not None else make_candidates()
        self.queries = []

    def search(self, query, limit=5):
        self.queries.append(query)
        return self.pool


class FakeLLM:
    """Two-role fake: claim generation, then semantic relevance."""

    def __init__(self, claims, assessments):
        self.claims = claims
        self.assessments = assessments
        self.calls = []

    def set_agent_context(self, role):
        self.role = role

    def chat_json(self, prompt, payload):
        self.calls.append((prompt, payload))
        if "relevance assessor" in prompt:
            return json.dumps({"assessments": self.assessments(payload)})
        return json.dumps({
            "research_question": TOPIC,
            "key_claims": self.claims,
            "uncertainty_notes": [],
        })


def contaminated_claims():
    return [
        {
            "claim": CLAIM_CULTURAL,
            "source_name": "10.5089/9798400269900.003 (IMF Central Bank "
                           "Boards)",  # production bug D: IMF DOI as name
            "source_url": None,
            "evidence_source_ids": [FTR_ID],
            "evidence_basis": "Model attached the wrong DOI.",
        },
        {
            "claim": CLAIM_FUSED,
            "source_name": "Language and Management Forecasts Around the "
                           "World",
            "evidence_source_ids": [FTR_ID],
        },
        {
            "claim": CLAIM_FTR,
            "source_name": "Language and Management Forecasts Around the "
                           "World",
            "evidence_source_ids": [FTR_ID],
        },
        {
            "claim": CLAIM_AFRICA,
            "source_name": "unknown",
            "evidence_source_ids": [],
        },
        {
            "claim": CLAIM_BIRDS,
            "source_name": "urban birds",
            "evidence_source_ids": [],
        },
        {
            "claim": CLAIM_IR,
            "source_name": "IR perspectives",
            "evidence_source_ids": [],
        },
    ]


def production_bug_assessments(payload):
    """Model rates the fused claim HIGH with an FTR-only reason."""
    assessments = []
    level_by_claim = {
        CLAIM_CULTURAL: "HIGH",
        CLAIM_FUSED: "HIGH",
        CLAIM_FTR: "HIGH",
        CLAIM_AFRICA: "MEDIUM",
    }
    for pair in payload["candidate_pairs"]:
        level = level_by_claim.get(pair["claim"], "LOW")
        assessments.append({
            "claim_id": pair["claim_id"],
            "source_id": pair["source_id"],
            "relevance_level": level,
            "relevance_score": 90,
            "relevance_reason": (
                "The paper explores the relationship between future "
                "time reference and investor demand for management "
                "forecasts."  # the other claim's reason, verbatim
            ),
            "abstract_quality": "ADEQUATE",
            "evidence_scope": "DIRECT",
            "limitations": [],
        })
    return assessments


class FakeVerifier:
    def __init__(self):
        self.calls = []

    def verify_source(self, source):
        self.calls.append(source["source_id"])
        return {
            "source_id": source["source_id"],
            "doi_verification": {"status": "DOI_REGISTERED"},
            "identity_verification": {"status": "IDENTITY_UNVERIFIED"},
            "landing_page_check": {"status": "UNKNOWN"},
            "limitations": [],
        }


class FakeRetriever:
    def retrieve(self, source):
        return {
            "retrieval_status": "FULL_TEXT_UNAVAILABLE",
            "download_status": "NOT_ATTEMPTED",
            "text_extraction_status": "NOT_ATTEMPTED",
            "full_text": None,
            "full_text_length": 0,
            "retrieved_url": None,
        }


def run_pipeline(claims=None, assessments=None, pool=None):
    llm = FakeLLM(
        claims if claims is not None else contaminated_claims(),
        assessments if assessments is not None else production_bug_assessments,
    )
    researcher = Researcher(
        llm=llm,
        demo=False,
        research_engine=FakeResearchEngine(pool),
        source_verifier=FakeVerifier(),
        full_text_retriever=FakeRetriever(),
    )
    result = researcher.execute({"topic": TOPIC, "idea": {"topic": TOPIC}})
    return result, llm


def claim_texts(result):
    return [c["claim"] for c in result["key_claims"]]


# ------------------------------------------------------------- topic gate

def test_off_topic_claims_are_excluded_and_recorded():
    result, _ = run_pipeline()

    texts = claim_texts(result)
    assert CLAIM_BIRDS not in texts
    assert CLAIM_IR not in texts

    dropped = {item["claim"] for item in result["dropped_claims"]}
    assert CLAIM_BIRDS in dropped
    assert CLAIM_IR in dropped
    assert all(item["reason"] for item in result["dropped_claims"])


def test_off_topic_candidates_are_excluded_before_generation():
    result, _ = run_pipeline()

    kept_ids = {s["source_id"] for s in result["scholarly_sources"]}
    # The IMF boards paper and the urban bird paper never reach the model.
    assert IMF_ID not in kept_ids
    assert BIRDS_ID not in kept_ids
    assert IR_ID not in kept_ids
    # Genuinely language-adjacent candidates survive.
    assert FTR_ID in kept_ids
    assert BOOK_ID in kept_ids

    dropped_ids = {d["source_id"] for d in result["dropped_candidates"]}
    assert IMF_ID in dropped_ids


def test_generation_prompt_never_sees_contaminated_candidates():
    _, llm = run_pipeline()

    generation_prompt, generation_payload = llm.calls[0]
    titles = [
        source["title"]
        for source in generation_payload[
            "research_sources_for_claim_generation"
        ]
    ]
    assert titles == [
        "Language and Management Forecasts Around the World",
        "Shared Book Reading and Language Development in Early Childhood",
    ]


# ------------------------------------------- fusion and relevance grading

def test_fused_claim_is_not_evidence_backed():
    result, _ = run_pipeline()

    fused = next(
        c for c in result["key_claims"] if c["claim"] == CLAIM_FUSED
    )
    assert fused["research_classification"] != "EVIDENCE_BACKED"
    assert fused["direct_evidence_source_ids"] == []


def test_relevance_high_is_capped_when_abstract_covers_partial_claim():
    """vs the FTR paper the fused claim grounds <40% of its terms."""
    result, _ = run_pipeline()

    fused_id = next(
        item["claim_id"]
        for item in result["candidate_coverage"]
        if item["claim"] == CLAIM_FUSED
    )
    by_source = {
        a["source_id"]: a
        for a in result["semantic_relevance_assessments"]
        if a["claim_id"] == fused_id
    }
    ftr_assessment = by_source[FTR_ID]
    assert ftr_assessment["raw_relevance_level"] == "HIGH"
    assert ftr_assessment["relevance_level"] == "MEDIUM"
    assert any(
        "Capped from HIGH" in lim
        for lim in ftr_assessment["limitations"]
    )


def test_compound_claim_never_reaches_covered_or_backed():
    """The half-covered book paper does NOT rescue the fused claim."""
    result, _ = run_pipeline()

    book_pair = next(
        a for a in result["semantic_relevance_assessments"]
        if a["claim_id"] == next(
            item["claim_id"]
            for item in result["candidate_coverage"]
            if item["claim"] == CLAIM_FUSED
        )
        and a["source_id"] == BOOK_ID
    )
    # The book paper really does cover the first half of the sentence —
    # which is precisely why the fused claim must be flagged, not passed.
    assert book_pair["relevance_level"] == "HIGH"

    fused = next(
        c for c in result["key_claims"] if c["claim"] == CLAIM_FUSED
    )
    assert fused.get("compound_claim") is True
    assert fused["research_classification"] != "EVIDENCE_BACKED"
    assert fused["direct_evidence_source_ids"] == []

    coverage = next(
        item for item in result["candidate_coverage"]
        if item["claim"] == CLAIM_FUSED
    )
    assert coverage["compound_claim"] is True
    assert coverage["candidate_coverage_status"] == "PARTIALLY_COVERED"
    assert coverage["candidate_coverage_status"] != "COVERED"


def test_ftr_reason_cannot_validate_a_different_claim():
    """Problem B: a HIGH rating justified by the other claim's reason
    must not survive when the abstract grounds <40% of the claim."""
    result, _ = run_pipeline()

    cultural = next(
        c for c in result["key_claims"] if c["claim"] == CLAIM_CULTURAL
    )
    assert cultural["research_classification"] != "EVIDENCE_BACKED"
    assert cultural["direct_evidence_source_ids"] == []


def test_fully_supported_on_topic_claim_can_reach_covered():
    """A genuinely matching abstract is NOT penalized by the floor."""
    result, _ = run_pipeline()

    ftr = next(
        c for c in result["key_claims"] if c["claim"] == CLAIM_FTR
    )
    assert ftr["research_classification"] == "EVIDENCE_BACKED"
    assert ftr["evidence_source_ids"] == [FTR_ID]

    coverage = next(
        item for item in result["candidate_coverage"]
        if item["claim"] == CLAIM_FTR
    )
    assert coverage["candidate_coverage_status"] == "COVERED"
    assert coverage["relevant_source_ids"] == [FTR_ID]


# ------------------------------------------------- coverage not gamed

def test_candidate_found_is_not_candidate_covered():
    def low_assessments(payload):
        return [
            {
                "claim_id": pair["claim_id"],
                "source_id": pair["source_id"],
                "relevance_level": "LOW",
                "relevance_score": 10,
                "relevance_reason": "Only a shared keyword.",
                "abstract_quality": "POOR",
                "evidence_scope": "NOT_CLEAR",
                "limitations": [],
            }
            for pair in payload["candidate_pairs"]
        ]

    result, _ = run_pipeline(assessments=low_assessments)

    assert result["evidence_map"], "candidates were mapped"
    for item in result["candidate_coverage"]:
        assert item["candidate_coverage_status"] != "COVERED"


def test_high_without_direct_scope_is_not_covered():
    def high_contextual(payload):
        out = production_bug_assessments(payload)
        for assessment in out:
            assessment["evidence_scope"] = "CONTEXTUAL"
        return out

    result, _ = run_pipeline(assessments=high_contextual)

    for item in result["candidate_coverage"]:
        assert item["candidate_coverage_status"] != "COVERED"


def test_high_capped_claim_cannot_reach_covered():
    result, _ = run_pipeline()

    coverage = {
        item["claim"]: item["candidate_coverage_status"]
        for item in result["candidate_coverage"]
    }
    assert coverage[CLAIM_CULTURAL] == "PARTIALLY_COVERED"
    assert coverage[CLAIM_FUSED] == "PARTIALLY_COVERED"


# ------------------------------------------------- referential integrity

def test_source_name_never_reuses_a_different_source_doi():
    result, _ = run_pipeline()

    cultural = next(
        c for c in result["key_claims"] if c["claim"] == CLAIM_CULTURAL
    )
    # The model wrote the IMF DOI as the source name; the deterministic
    # repair rewrites it to the actually mapped source (or no source).
    assert "5089" not in (cultural["source_name"] or "")
    assert cultural.get("primary_source_id") in {
        FTR_ID, BOOK_ID, None,
    }


def test_evidence_source_ids_are_referentially_valid():
    result, _ = run_pipeline()

    valid_ids = {s["source_id"] for s in result["scholarly_sources"]}
    for claim in result["key_claims"]:
        assert set(claim["evidence_source_ids"]) <= valid_ids
        assert set(claim.get("direct_evidence_source_ids", [])) <= valid_ids
        assert set(claim.get("contextual_evidence_source_ids", [])) <= valid_ids
        if claim.get("primary_source_id"):
            assert claim["primary_source_id"] in valid_ids


def test_repair_source_references_drops_hallucinated_ids():
    sources = [{
        "source_id": FTR_ID,
        "title": "Language and Management Forecasts Around the World",
        "doi": "10.1111/j.imfr.2187",
        "source_url": "https://doi.org/10.1111/j.imfr.2187",
    }]
    claims = [{
        "claim": CLAIM_CULTURAL,
        "evidence_source_ids": [IMF_ID, FTR_ID],
        "direct_evidence_source_ids": [FTR_ID],
        "contextual_evidence_source_ids": [],
        "source_name": "10.5089/9798400269900.003",
    }]

    repaired = Researcher._repair_source_references(claims, sources)

    assert repaired[0]["evidence_source_ids"] == [FTR_ID]
    assert repaired[0]["primary_source_id"] == FTR_ID
    assert repaired[0]["source_name"] == (
        "Language and Management Forecasts Around the World"
    )
    assert "5089" not in (repaired[0]["source_url"] or "")


def test_repair_source_references_without_valid_source_is_explicit():
    claims = [{
        "claim": CLAIM_AFRICA,
        "evidence_source_ids": [IMF_ID],
        "direct_evidence_source_ids": [],
        "contextual_evidence_source_ids": [],
        "source_name": "IMF report",
        "source_url": "https://www.imf.org/example",
    }]

    repaired = Researcher._repair_source_references(claims, [])

    assert repaired[0]["evidence_source_ids"] == []
    assert repaired[0]["primary_source_id"] is None
    assert repaired[0]["source_url"] is None
    assert "insufficient evidence" in repaired[0]["source_name"]


# --------------------------------------- insufficient evidence stays honest

def test_insufficient_evidence_stays_unresolved():
    def empty_pool():
        return {"openalex": [], "crossref": []}

    result, _ = run_pipeline(
        pool=empty_pool(),
        claims=[{"claim": CLAIM_AFRICA}],
        assessments=lambda payload: [],
    )

    assert result["scholarly_sources"] == []
    for claim in result["key_claims"]:
        assert claim["research_classification"] == "UNRESOLVED"
        assert claim["evidence_source_ids"] == []
        assert claim["primary_source_id"] is None
    assert result["unresolved_research_questions"], (
        "unresolved questions must be preserved"
    )


def test_pipeline_works_with_only_one_relevant_source():
    pool = {
        "openalex": [{
            "provider": "OpenAlex",
            "title": "Language and Management Forecasts Around the World",
            "doi": "10.1111/j.imfr.2187",
            "landing_page": "https://example.org/ftr",
            "abstract": FTR_ABSTRACT,
        }],
        "crossref": [{
            "provider": "Crossref",
            "title": "Urban tolerance traits vary across species and cities",
            "doi": "10.1111/birds",
            "landing_page": "https://example.org/birds",
            "abstract": BIRDS_ABSTRACT,
        }],
    }

    result, _ = run_pipeline(
        pool=pool,
        claims=[{"claim": CLAIM_FTR}],
        assessments=production_bug_assessments,
    )

    assert result["scholarly_search_status"] == "COMPLETED"
    assert [s["source_id"] for s in result["scholarly_sources"]] == [FTR_ID]
    ftr = result["key_claims"][0]
    assert ftr["research_classification"] == "EVIDENCE_BACKED"


def test_low_evidence_does_not_block_on_crash_and_marks_unresolved():
    def failing_assessments(payload):
        raise RuntimeError("semantic assessor unavailable")

    result, _ = run_pipeline(assessments=failing_assessments)

    assert result["semantic_assessment_status"] == "FAILED"
    for claim in result["key_claims"]:
        assert claim["research_classification"] == "UNRESOLVED"
        assert claim["evidence_source_ids"] == []


# ---------------------------------------------------- FACT CHECKER parity

def test_fact_checker_consumes_research_output():
    result, _ = run_pipeline()

    claims = FactChecker._extract_claims(result)
    sources = FactChecker._clean_sources(result)

    assert isinstance(claims, list) and isinstance(sources, list)
    assert {c["claim"] for c in claims} <= set(claim_texts(result))
    # UNRESOLVED claims are excluded from the factual gate's claims.
    assert all(
        c["research_classification"] != "UNRESOLVED" for c in claims
    )

    for coverage in result["candidate_coverage"]:
        assert "candidate_coverage_status" in coverage
        assert "relevant_source_ids" in coverage


def test_fact_checker_flags_claims_lacking_coverage():
    """The fused claim must not satisfy FactChecker coverage."""
    result, _ = run_pipeline()

    coverage = {
        item["claim"]: item for item in result["candidate_coverage"]
    }
    assert coverage[CLAIM_FUSED]["candidate_coverage_status"] != "COVERED"
    assert coverage[CLAIM_CULTURAL]["candidate_coverage_status"] != "COVERED"


def test_no_claims_when_all_contaminated_is_fail_closed():
    result, _ = run_pipeline(claims=[
        {"claim": CLAIM_BIRDS},
        {"claim": CLAIM_IR},
    ])

    assert result["key_claims"] == []
    assert len(result["dropped_claims"]) == 2
    claims = FactChecker._extract_claims(result)
    assert claims == []
