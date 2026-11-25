from agents.researcher import Researcher
from agents.fact_checker import FactChecker


def test_source_id_is_stable_for_same_doi():
    source = {
        "doi": "https://doi.org/10.1234/Example",
        "title": "Example paper",
        "provider": "OpenAlex",
    }

    assert Researcher._source_id(source) == "doi:10.1234/example"
    assert Researcher._source_id(source) == Researcher._source_id(source)


def test_prepare_sources_deduplicates_doi():
    result = Researcher._prepare_sources({
        "openalex": [{
            "provider": "OpenAlex",
            "doi": "https://doi.org/10.1234/test",
            "title": "Test paper",
            "abstract": "A scientific abstract.",
        }],
        "crossref": [{
            "provider": "Crossref",
            "doi": "10.1234/test",
            "title": "Test paper duplicate",
            "abstract": "Another abstract.",
        }],
    })

    assert len(result) == 1
    assert result[0]["source_id"] == "doi:10.1234/test"
    assert result[0]["evidence_status"] == "NOT_YET_CHECKED"


def test_evidence_map_only_uses_sources_with_abstracts():
    claims = [
        {"claim": "Earthquake waves travel through solid rock"}
    ]
    sources = [
        {
            "source_id": "paper:one",
            "title": "Seismic waves",
            "abstract": (
                "Seismic waves propagate through solid rock "
                "and geological materials."
            ),
        },
        {
            "source_id": "paper:two",
            "title": "Earthquake research",
            "abstract": None,
        },
    ]

    result = Researcher._build_evidence_map(claims, sources)

    assert len(result) == 1
    assert result[0]["mapping_status"] == "CANDIDATES_FOUND"
    assert result[0]["candidate_sources"][0]["source_id"] == "paper:one"
    assert all(
        item["source_id"] != "paper:two"
        for item in result[0]["candidate_sources"]
    )


def test_evidence_map_marks_no_candidate():
    result = Researcher._build_evidence_map(
        [{"claim": "Ancient Roman trade routes"}],
        [{
            "source_id": "paper:one",
            "title": "Ocean chemistry",
            "abstract": "Chemical composition of ocean water.",
        }],
    )

    assert result[0]["mapping_status"] == "NO_CANDIDATE_ABSTRACT_MATCH"
    assert result[0]["candidate_sources"] == []


def test_fact_checker_preserves_source_identity():
    research = {
        "scholarly_sources": [{
            "source_id": "doi:10.1234/test",
            "provider": "OpenAlex",
            "title": "Test paper",
            "doi": "10.1234/test",
            "publication_year": 2024,
            "journal": "Test Journal",
            "source_url": "https://doi.org/10.1234/test",
            "abstract": "A test abstract.",
            "abstract_status": "AVAILABLE",
        }]
    }

    sources = FactChecker._clean_sources(research)

    assert sources[0]["source_id"] == "doi:10.1234/test"
    assert sources[0]["provider"] == "OpenAlex"
    assert sources[0]["publication_year"] == 2024
    assert sources[0]["source_url"] == "https://doi.org/10.1234/test"


def test_evidence_normalization_preserves_source_id():
    checker = FactChecker(llm=None, demo=False)

    result = checker._normalize_evidence(
        [{
            "claim": "Test claim",
            "source_id": "doi:10.1234/test",
            "source_title": "Test paper",
            "source_doi": "10.1234/test",
            "classification": "SUPPORTS",
            "reason": "Abstract supports a qualified claim.",
        }],
        allowed_pairs={
            ("Test claim", "doi:10.1234/test")
        }
    )

    assert result[0]["source_id"] == "doi:10.1234/test"
    assert result[0]["classification"] == "SUPPORTS"


def test_demo_researcher_does_not_claim_sources_verified():
    researcher = Researcher(demo=True)

    result = researcher.execute({
        "idea": {"topic": "Why do earthquakes happen?"}
    })

    assert result["source_status"] == "candidate_not_checked"
    assert result["scholarly_sources"] == []
    assert result["evidence_map"] == []


def test_semantic_assessment_without_llm_is_not_assessed():
    researcher = Researcher(llm=None, demo=False)

    sources = [{
        "source_id": "doi:10.1234/test",
        "title": "Earthquake mechanisms",
        "abstract": "This paper studies earthquake rupture mechanisms."
    }]

    evidence_map = [{
        "claim": "Earthquake rupture mechanisms",
        "candidate_sources": [{
            "source_id": "doi:10.1234/test"
        }]
    }]

    assessments, coverage, status = researcher._assess_candidate_relevance(
        [{"claim": "Earthquake rupture mechanisms"}],
        sources,
        evidence_map
    )

    assert status == "NOT_ASSESSED"
    assert coverage[0]["candidate_coverage_status"] == "NOT_ASSESSED"


def test_factchecker_rejects_unapproved_source_pair():
    checker = FactChecker(llm=None, demo=False)

    result = checker._normalize_evidence(
        [{
            "claim": "Earthquakes release energy",
            "source_id": "doi:10.9999/fake",
            "classification": "SUPPORTS"
        }],
        allowed_pairs={
            ("Earthquakes release energy", "doi:10.1234/real")
        }
    )

    assert result == []


def test_factchecker_requires_coverage_for_every_claim():
    checker = FactChecker(llm=None, demo=False)

    verdict, review, issues = checker._control_verdict(
        claim_results=[
            {"claim": "Claim A", "assessment": "ACCURATE"},
            {"claim": "Claim B", "assessment": "ACCURATE"}
        ],
        evidence_results=[
            {
                "claim": "Claim A",
                "source_id": "doi:10.1234/a",
                "classification": "SUPPORTS"
            },
            {
                "claim": "Claim B",
                "source_id": "doi:10.1234/b",
                "classification": "SUPPORTS"
            }
        ],
        sources=[{"source_id": "doi:10.1234/a"}],
        source_status="verified",
        candidate_coverage=[{
            "claim": "Claim A",
            "candidate_coverage_status": "COVERED"
        }]
    )

    assert verdict == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert review is True


def test_factchecker_rejects_medium_only_coverage():
    checker = FactChecker(llm=None, demo=False)

    verdict, review, issues = checker._control_verdict(
        claim_results=[
            {"claim": "Claim A", "assessment": "ACCURATE"}
        ],
        evidence_results=[
            {
                "claim": "Claim A",
                "source_id": "doi:10.1234/a",
                "classification": "SUPPORTS"
            }
        ],
        sources=[{"source_id": "doi:10.1234/a"}],
        source_status="verified",
        candidate_coverage=[{
            "claim": "Claim A",
            "candidate_coverage_status": "PARTIALLY_COVERED"
        }]
    )

    assert verdict == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert review is True


def test_factchecker_rejects_claim_without_linked_evidence():
    checker = FactChecker(llm=None, demo=False)

    verdict, review, issues = checker._control_verdict(
        claim_results=[
            {"claim": "Claim A", "assessment": "ACCURATE"},
            {"claim": "Claim B", "assessment": "ACCURATE"}
        ],
        evidence_results=[
            {
                "claim": "Claim A",
                "source_id": "doi:10.1234/a",
                "classification": "SUPPORTS"
            }
        ],
        sources=[{"source_id": "doi:10.1234/a"}],
        source_status="verified",
        candidate_coverage=[
            {"claim": "Claim A", "candidate_coverage_status": "COVERED"},
            {"claim": "Claim B", "candidate_coverage_status": "COVERED"}
        ]
    )

    assert verdict == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert review is True



def _identity_gate_inputs():
    return {
        "claim_results": [
            {"claim": "Earthquakes release energy", "assessment": "ACCURATE"}
        ],
        "evidence_results": [
            {
                "claim": "Earthquakes release energy",
                "source_id": "doi:10.1234/test",
                "classification": "SUPPORTS",
            }
        ],
        "sources": [{"source_id": "doi:10.1234/test"}],
        "source_status": "verified",
        "candidate_coverage": [{
            "claim": "Earthquakes release energy",
            "candidate_coverage_status": "COVERED",
            "relevant_source_ids": ["doi:10.1234/test"],
        }],
    }


def test_factchecker_requires_identity_report_for_pass():
    checker = FactChecker(llm=None, demo=False)
    inputs = _identity_gate_inputs()

    verdict, review, issues = checker._control_verdict(
        **inputs,
        source_verification_reports=[],
    )

    assert verdict == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert review is True
    assert "publication identity" in issues[0].lower()


def test_factchecker_rejects_identity_mismatch():
    checker = FactChecker(llm=None, demo=False)
    inputs = _identity_gate_inputs()

    verdict, review, issues = checker._control_verdict(
        **inputs,
        source_verification_reports=[{
            "source_id": "doi:10.1234/test",
            "identity_verification": {"status": "IDENTITY_MISMATCH"},
        }],
    )

    assert verdict == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert review is True


def test_factchecker_requires_human_review_for_partial_identity():
    checker = FactChecker(llm=None, demo=False)
    inputs = _identity_gate_inputs()

    verdict, review, issues = checker._control_verdict(
        **inputs,
        source_verification_reports=[{
            "source_id": "doi:10.1234/test",
            "identity_verification": {"status": "IDENTITY_PARTIAL"},
        }],
    )

    assert verdict == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert review is True


def test_factchecker_accepts_identity_verified_at_identity_gate():
    checker = FactChecker(llm=None, demo=False)
    inputs = _identity_gate_inputs()

    verdict, review, issues = checker._control_verdict(
        **inputs,
        source_verification_reports=[{
            "source_id": "doi:10.1234/test",
            "identity_verification": {"status": "IDENTITY_VERIFIED"},
        }],
    )

    assert verdict == "PASS_WITH_SOURCES"
    assert review is False
