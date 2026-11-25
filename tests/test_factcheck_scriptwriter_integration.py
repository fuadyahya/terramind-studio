from core.handoff_validator import HandoffValidator


TOPIC = "Why do earthquakes happen?"


def validate_script(fact_check, narration):
    validator = HandoffValidator()

    source = {
        "research": {
            "key_claims": [
                {"claim": "Earthquakes happen when geological stress is released."}
            ]
        },
        "fact_check": fact_check,
    }

    output = {
        "title": TOPIC,
        "narration": narration,
    }

    return validator.validate(
        stage="script",
        topic=TOPIC,
        source=source,
        output=output,
    )


def test_inaccurate_claim_must_be_blocked():
    forbidden_claim = (
        "Earthquakes happen because the Moon pulls tectonic plates apart."
    )

    fact_check = {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "claim_assessments": [
            {
                "claim": forbidden_claim,
                "assessment": "INACCURATE",
                "safe_wording": "",
            }
        ],
        "safe_wording": [],
        "claims_that_must_not_be_used": [forbidden_claim],
        "source_review_required": True,
    }

    report = validate_script(
        fact_check,
        f"{TOPIC} {forbidden_claim}",
    )

    assert report["status"] == "BLOCKED"
    assert any(
        "inaccurate" in issue.lower()
        or "must not be used" in issue.lower()
        for issue in report["issues"]
    )


def test_unqualified_claim_must_be_corrected():
    original_claim = "Water boils at 100 degrees Celsius."
    safe_wording = (
        "At sea level and standard atmospheric pressure, "
        "pure water boils at about 100 degrees Celsius."
    )

    fact_check = {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "claim_assessments": [
            {
                "claim": original_claim,
                "assessment": "NEEDS_QUALIFICATION",
                "safe_wording": safe_wording,
            }
        ],
        "safe_wording": [safe_wording],
        "claims_that_must_not_be_used": [],
        "source_review_required": True,
    }

    report = validate_script(
        fact_check,
        f"{TOPIC} {original_claim}",
    )

    assert report["status"] == "BLOCKED"
    assert any(
        "qualification" in issue.lower()
        or "safe wording" in issue.lower()
        for issue in report["issues"]
    )


def test_corrected_wording_is_allowed():
    original_claim = "Water boils at 100 degrees Celsius."
    safe_wording = (
        "At sea level and standard atmospheric pressure, "
        "pure water boils at about 100 degrees Celsius."
    )

    fact_check = {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "claim_assessments": [
            {
                "claim": original_claim,
                "assessment": "NEEDS_QUALIFICATION",
                "safe_wording": safe_wording,
            }
        ],
        "safe_wording": [safe_wording],
        "claims_that_must_not_be_used": [],
        "source_review_required": True,
    }

    report = validate_script(
        fact_check,
        f"{TOPIC} {safe_wording}",
    )

    assert report["status"] == "PASS"


def test_human_review_status_must_remain_visible():
    fact_check = {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "claim_assessments": [],
        "safe_wording": [],
        "claims_that_must_not_be_used": [],
        "source_review_required": True,
    }

    report = validate_script(
        fact_check,
        f"{TOPIC} We need more evidence before reaching a conclusion.",
    )

    assert report["status"] == "PASS"
    assert fact_check["source_review_required"] is True
    assert fact_check["verdict"] == "NEEDS_HUMAN_SOURCE_REVIEW"


def test_inaccurate_claim_cannot_escape_by_changing_punctuation():
    forbidden_claim = (
        "Earthquakes happen because the Moon pulls tectonic plates apart."
    )

    fact_check = {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "claim_assessments": [
            {
                "claim": forbidden_claim,
                "assessment": "INACCURATE",
                "safe_wording": "",
            }
        ],
        "safe_wording": [],
        "claims_that_must_not_be_used": [forbidden_claim],
        "source_review_required": True,
    }

    narration = (
        "WHY DO EARTHQUAKES HAPPEN? "
        "Earthquakes happen because the Moon pulls tectonic plates apart"
    )

    report = validate_script(fact_check, narration)

    assert report["status"] == "BLOCKED"
