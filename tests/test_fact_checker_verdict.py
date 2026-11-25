from agents.fact_checker import FactChecker


def make_checker():
    return FactChecker.__new__(FactChecker)


def test_qualified_claim_with_safe_wording_requires_source_review():
    checker = make_checker()

    verdict, review, issues = checker._control_verdict(
        claim_results=[
            {
                "claim": "Historical migrations shaped language diversity.",
                "assessment": "NEEDS_QUALIFICATION",
                "safe_wording": (
                    "Historical migrations have contributed to language "
                    "diversity in many regions over time."
                ),
            }
        ],
        evidence_results=[],
        sources=[],
        source_status="candidate_not_checked",
    )

    assert verdict == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert review is True


def test_qualified_claim_without_safe_wording_requires_revision():
    checker = make_checker()

    verdict, review, issues = checker._control_verdict(
        claim_results=[
            {
                "claim": "Language diversity is shaped by migration.",
                "assessment": "NEEDS_QUALIFICATION",
                "safe_wording": "",
            }
        ],
        evidence_results=[],
        sources=[],
        source_status="candidate_not_checked",
    )

    assert verdict == "NEEDS_REVISION"
    assert review is True
    assert any("safe wording" in issue.lower() for issue in issues)


def test_inaccurate_claim_still_requires_revision():
    checker = make_checker()

    verdict, review, issues = checker._control_verdict(
        claim_results=[
            {
                "claim": "P-waves cannot travel through liquids.",
                "assessment": "INACCURATE",
                "safe_wording": "",
            }
        ],
        evidence_results=[],
        sources=[],
        source_status="candidate_not_checked",
    )

    assert verdict == "NEEDS_REVISION"
    assert review is True
