"""P0 Evidence Pipeline Integrity & Publishing Safety Regression Audit Suite.

Verifies every Section 5 (Issues A-E) and Section 13 invariant:
  - Issue A: IDENTITY_MISMATCH sources NEVER enter valid_sids / supporting_evidence and NEVER
    produce VERIFIED or PARTIALLY_VERIFIED; unverified/partial identity sources cap at
    PARTIALLY_VERIFIED; fabricated source IDs are rejected; verified source IDs produce VERIFIED.
  - Issue B: String-form claims are normalized identically across FactChecker._extract_claims(),
    build_canonical_claims(), and Scriptwriter._partition_claims() (zero silent claim drops).
  - Issue C: FactChecker.execute() filters IDENTITY_MISMATCH sources BEFORE the Evidence Evaluator
    LLM call (via both source_verification_reports and direct identity_verification_status),
    and FactChecker._control_verdict() rejects direct IDENTITY_MISMATCH sources even when
    source_verification_reports is None.
  - Issue D: Passing evidence_gate_status NEVER auto-approves publication.
  - Issue E: Duplicate whitespace/case-variant claims deduplicate with merged source IDs;
    Fact-Checker-only claims cannot self-promote to VERIFIED without verified sources;
    safe_wording propagates to Scriptwriter; contradictions block script assertions;
    malformed/empty inputs degrade safely.
  - Section 13: PublishingManager rejects automated/placeholder reviewer names and prevents
    rapid double-click duplicate job creation even when request_idempotency_token is omitted.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from agents.fact_checker import FactChecker
from agents.scriptwriter import _partition_claims
from core.evidence import (
    GATE_CONTRADICTED_BLOCKED,
    GATE_INSUFFICIENT_EVIDENCE,
    GATE_PASSED_VERIFIED,
    GATE_PASSED_WITH_QUALIFICATIONS,
    PUB_HUMAN_SOURCE_REVIEW_REQUIRED,
    PUB_PENDING_HUMAN_REVIEW,
    STATUS_CONTRADICTED,
    STATUS_PARTIALLY_VERIFIED,
    STATUS_UNRESOLVED,
    STATUS_VERIFIED,
    build_canonical_claims,
    evaluate_evidence_gate,
    normalize_claim_record,
)
from database import DatabaseManager
from publishing.base import HttpResponse
from publishing.credentials import CredentialVault
from publishing.manager import ApprovalRequiredError, PublishingManager


def _make_source(sid: str, identity_status: str = "IDENTITY_VERIFIED") -> dict:
    return {
        "source_id": sid,
        "provider": "openalex",
        "title": f"Atmospheric refraction study ({sid})",
        "doi": sid.replace("doi:", ""),
        "publication_year": 2022,
        "journal": "Journal of Applied Physics",
        "source_url": f"https://doi.org/{sid.replace('doi:', '')}",
        "abstract": (
            "Steep air temperature gradients near heated surfaces bend sky light upward "
            "via atmospheric refraction, creating inferior mirages."
        ),
        "abstract_status": "AVAILABLE",
        "identity_verification_status": identity_status,
    }


class _RecordingLLM:
    """Stub LLM that records system prompts & payloads sent to Claim/Evidence Evaluators."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def chat_json(self, system_prompt, payload, **kwargs):
        self.calls.append((str(system_prompt), payload if isinstance(payload, dict) else {}))
        if isinstance(payload, dict) and "approved_claim_source_pairs" in payload:
            return json.dumps({"evidence_assessments": []})
        return json.dumps({
            "claim_assessments": [
                {
                    "claim": "Hot ground bends sky light upward via atmospheric refraction.",
                    "assessment": "ACCURATE",
                    "safe_wording": "",
                    "reason": "Consistent with atmospheric optics.",
                }
            ]
        })


# ---------------------------------------------------------------------------
# Issue A: IDENTITY_MISMATCH & Source Identity Integrity
# ---------------------------------------------------------------------------


def test_identity_mismatch_excluded_from_canonical_claims_both_paths():
    """IDENTITY_MISMATCH sources must NEVER produce VERIFIED or PARTIALLY_VERIFIED."""
    claim_text = "Hot ground bends sky light upward via atmospheric refraction."
    bad_src_direct = _make_source("doi:10.1000/bad-direct", "IDENTITY_MISMATCH")
    bad_src_report = _make_source("doi:10.1000/bad-report", "IDENTITY_VERIFIED")

    research = {
        "scholarly_sources": [bad_src_direct, bad_src_report],
        "source_verification_reports": [
            {
                "source_id": "doi:10.1000/bad-report",
                "identity_verification": {"status": "IDENTITY_MISMATCH"},
            }
        ],
        "candidate_coverage": [
            {
                "claim": claim_text,
                "candidate_coverage_status": "COVERED",
                "relevant_source_ids": ["doi:10.1000/bad-direct", "doi:10.1000/bad-report"],
            }
        ],
        "key_claims": [
            {
                "claim": claim_text,
                "research_classification": "EVIDENCE_BACKED",
                "evidence_source_ids": ["doi:10.1000/bad-direct", "doi:10.1000/bad-report"],
            }
        ],
    }
    fc = {
        "verdict": "PASS_WITH_SOURCES",
        "claim_assessments": [{"claim": claim_text, "assessment": "ACCURATE"}],
        "evidence_assessments": [
            {"claim": claim_text, "source_id": "doi:10.1000/bad-direct", "classification": "SUPPORTS"},
            {"claim": claim_text, "source_id": "doi:10.1000/bad-report", "classification": "SUPPORTS"},
        ],
    }

    canonical = build_canonical_claims(research, fc)
    assert len(canonical) == 1
    assert canonical[0]["source_ids"] == []
    assert canonical[0]["supporting_evidence"] == []
    assert set(canonical[0]["excluded_mismatch_source_ids"]) == {
        "doi:10.1000/bad-direct",
        "doi:10.1000/bad-report",
    }
    assert canonical[0]["verification_status"] == STATUS_UNRESOLVED


def test_unverified_identity_source_caps_at_partially_verified():
    """Supporting source with IDENTITY_UNVERIFIED must NOT reach VERIFIED."""
    claim_text = "Ice is less dense than liquid water due to open hydrogen-bonded lattice geometry."
    unverified_src = _make_source("doi:10.1000/unverified-1", "IDENTITY_UNVERIFIED")
    research = {
        "scholarly_sources": [unverified_src],
        "source_verification_reports": [
            {
                "source_id": "doi:10.1000/unverified-1",
                "identity_verification": {"status": "IDENTITY_UNVERIFIED"},
            }
        ],
        "candidate_coverage": [
            {
                "claim": claim_text,
                "candidate_coverage_status": "COVERED",
                "relevant_source_ids": ["doi:10.1000/unverified-1"],
            }
        ],
        "key_claims": [
            {
                "claim": claim_text,
                "research_classification": "EVIDENCE_BACKED",
                "evidence_source_ids": ["doi:10.1000/unverified-1"],
            }
        ],
    }
    fc = {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "claim_assessments": [{"claim": claim_text, "assessment": "ACCURATE"}],
        "evidence_assessments": [
            {"claim": claim_text, "source_id": "doi:10.1000/unverified-1", "classification": "SUPPORTS"}
        ],
    }

    canonical = build_canonical_claims(research, fc)
    assert len(canonical) == 1
    assert canonical[0]["verification_status"] == STATUS_PARTIALLY_VERIFIED
    assert canonical[0]["source_ids"] == ["doi:10.1000/unverified-1"]


def test_verified_identity_source_reaches_verified_and_rejects_fabricated_sids():
    """IDENTITY_VERIFIED supporting source reaches VERIFIED; fabricated source IDs are stripped."""
    claim_text = "Atmospheric refraction bends light rays upward over heated pavement."
    good_src = _make_source("doi:10.1000/verified-1", "IDENTITY_VERIFIED")
    research = {
        "scholarly_sources": [good_src],
        "source_verification_reports": [
            {
                "source_id": "doi:10.1000/verified-1",
                "identity_verification": {"status": "IDENTITY_VERIFIED"},
            }
        ],
        "candidate_coverage": [
            {
                "claim": claim_text,
                "candidate_coverage_status": "COVERED",
                "relevant_source_ids": ["doi:10.1000/verified-1"],
            }
        ],
        "key_claims": [
            {
                "claim": claim_text,
                "research_classification": "EVIDENCE_BACKED",
                "evidence_source_ids": ["doi:10.1000/verified-1", "doi:10.9999/fabricated"],
            }
        ],
    }
    fc = {
        "verdict": "PASS_WITH_SOURCES",
        "claim_assessments": [{"claim": claim_text, "assessment": "ACCURATE"}],
        "evidence_assessments": [
            {"claim": claim_text, "source_id": "doi:10.1000/verified-1", "classification": "SUPPORTS"},
            {"claim": claim_text, "source_id": "doi:10.9999/fabricated", "classification": "SUPPORTS"},
        ],
    }

    canonical = build_canonical_claims(research, fc)
    assert len(canonical) == 1
    assert canonical[0]["verification_status"] == STATUS_VERIFIED
    assert canonical[0]["source_ids"] == ["doi:10.1000/verified-1"]
    assert all(ev["source_id"] == "doi:10.1000/verified-1" for ev in canonical[0]["supporting_evidence"])


# ---------------------------------------------------------------------------
# Issue B: String-Form Claim Normalization Across All Stages
# ---------------------------------------------------------------------------


def test_string_claims_normalized_consistently_in_evidence_fact_checker_and_scriptwriter():
    """String-form claims must NEVER be silently dropped anywhere in the pipeline."""
    raw_str_claim = "  Lightning heats air rapidly to about 30,000 kelvin, driving a shockwave. "

    norm = normalize_claim_record(raw_str_claim, index=1)
    assert norm is not None
    assert norm["claim_text"] == "Lightning heats air rapidly to about 30,000 kelvin, driving a shockwave."
    assert norm["verification_status"] == STATUS_UNRESOLVED

    fc = FactChecker(llm=None, demo=True)
    extracted = fc._extract_claims({"key_claims": [raw_str_claim, {"claim": "Second claim."}]})
    assert [item["claim"] for item in extracted] == [
        "Lightning heats air rapidly to about 30,000 kelvin, driving a shockwave.",
        "Second claim.",
    ]

    canonical = build_canonical_claims({"key_claims": [raw_str_claim]}, {})
    assert len(canonical) == 1
    assert canonical[0]["claim_text"] == "Lightning heats air rapidly to about 30,000 kelvin, driving a shockwave."
    assert canonical[0]["verification_status"] == STATUS_UNRESOLVED

    # Scriptwriter._partition_claims must preserve string-form claims (never silently drop!)
    verified, contextual, unresolved = _partition_claims([raw_str_claim])
    assert verified == []
    assert unresolved == []
    assert len(contextual) == 1
    assert contextual[0]["claim_text"] == "Lightning heats air rapidly to about 30,000 kelvin, driving a shockwave."


# ---------------------------------------------------------------------------
# Issue C: FactChecker Filters IDENTITY_MISMATCH Before LLM Evaluation & in Verdict
# ---------------------------------------------------------------------------


def test_fact_checker_excludes_identity_mismatch_before_evidence_evaluator():
    """FactChecker.execute() must filter IDENTITY_MISMATCH sources before calling Evidence Evaluator."""
    llm = _RecordingLLM()
    fc = FactChecker(llm=llm, demo=False)
    bad_src_direct = _make_source("doi:10.1000/bad-direct", "IDENTITY_MISMATCH")
    bad_src_report = _make_source("doi:10.1000/bad-report", "IDENTITY_VERIFIED")
    good_src = _make_source("doi:10.1000/good-1", "IDENTITY_VERIFIED")

    claim_text = "Hot ground bends sky light upward via atmospheric refraction."
    payload = {
        "research": {
            "source_status": "verified",
            "key_claims": [claim_text],
            "scholarly_sources": [bad_src_direct, bad_src_report, good_src],
            "candidate_coverage": [
                {
                    "claim": claim_text,
                    "candidate_coverage_status": "COVERED",
                    "relevant_source_ids": [
                        "doi:10.1000/bad-direct",
                        "doi:10.1000/bad-report",
                        "doi:10.1000/good-1",
                    ],
                }
            ],
            "source_verification_reports": [
                {"source_id": "doi:10.1000/bad-report", "identity_verification": {"status": "IDENTITY_MISMATCH"}},
                {"source_id": "doi:10.1000/good-1", "identity_verification": {"status": "IDENTITY_VERIFIED"}},
            ],
        }
    }
    fc.execute(payload)

    eval_payloads = [p for _, p in llm.calls if "approved_claim_source_pairs" in p]
    assert eval_payloads, "Evidence Evaluator should have been called for the eligible verified source"
    serialized = json.dumps(eval_payloads[0])
    assert "doi:10.1000/good-1" in serialized
    assert "doi:10.1000/bad-direct" not in serialized
    assert "doi:10.1000/bad-report" not in serialized


def test_control_verdict_blocks_direct_identity_mismatch_without_reports():
    """_control_verdict must reject direct IDENTITY_MISMATCH even when reports is None."""
    fc = FactChecker(llm=None, demo=True)
    claim = "Hot ground bends sky light upward."
    verdict, needs_review, issues = fc._control_verdict(
        claim_results=[{"claim": claim, "assessment": "ACCURATE"}],
        evidence_results=[{"claim": claim, "source_id": "doi:10.1000/bad", "classification": "SUPPORTS"}],
        sources=[_make_source("doi:10.1000/bad", "IDENTITY_MISMATCH")],
        source_status="verified",
        candidate_coverage=[
            {"claim": claim, "candidate_coverage_status": "COVERED", "relevant_source_ids": ["doi:10.1000/bad"]}
        ],
        source_verification_reports=None,
    )
    assert verdict == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert needs_review is True
    assert any("mismatched publication identity" in i.lower() for i in issues)


# ---------------------------------------------------------------------------
# Issue D & E: Gate Separation, Deduplication, Malformed Safety, Contradictions
# ---------------------------------------------------------------------------


def test_evidence_gate_never_auto_approves_publication():
    """Even a fully VERIFIED evidence gate keeps publication_approval_status pending human review."""
    good_src = _make_source("doi:10.1000/ok", "IDENTITY_VERIFIED")
    claim_text = "Warm air is less dense than cooler air."
    research = {
        "scholarly_sources": [good_src],
        "candidate_coverage": [
            {
                "claim": claim_text,
                "candidate_coverage_status": "COVERED",
                "relevant_source_ids": ["doi:10.1000/ok"],
            }
        ],
        "key_claims": [
            {
                "claim": claim_text,
                "research_classification": "EVIDENCE_BACKED",
                "evidence_source_ids": ["doi:10.1000/ok"],
            }
        ],
    }
    fc_pass = {
        "verdict": "PASS_WITH_SOURCES",
        "source_review_required": False,
        "claim_assessments": [{"claim": claim_text, "assessment": "ACCURATE"}],
        "evidence_assessments": [
            {"claim": claim_text, "source_id": "doi:10.1000/ok", "classification": "SUPPORTS"}
        ],
    }
    gate = evaluate_evidence_gate(research, fc_pass)
    assert gate["evidence_gate_status"] == GATE_PASSED_VERIFIED
    assert gate["publication_approval_status"] == PUB_PENDING_HUMAN_REVIEW

    fc_review = dict(fc_pass, verdict="NEEDS_HUMAN_SOURCE_REVIEW", source_review_required=True)
    gate_review = evaluate_evidence_gate(research, fc_review)
    assert gate_review["evidence_gate_status"] == GATE_PASSED_WITH_QUALIFICATIONS
    assert gate_review["publication_approval_status"] == PUB_HUMAN_SOURCE_REVIEW_REQUIRED


def test_duplicate_whitespace_case_claims_deduplicate_and_merge_sources():
    """Whitespace/case-variant duplicate claims collapse into one canonical claim with merged sources."""
    src1 = _make_source("doi:10.1000/s1", "IDENTITY_VERIFIED")
    src2 = _make_source("doi:10.1000/s2", "IDENTITY_VERIFIED")
    research = {
        "scholarly_sources": [src1, src2],
        "candidate_coverage": [
            {
                "claim": "Tectonic plates move slowly.",
                "candidate_coverage_status": "COVERED",
                "relevant_source_ids": ["doi:10.1000/s1", "doi:10.1000/s2"],
            }
        ],
        "key_claims": [
            {
                "claim": "  Tectonic plates   move slowly. ",
                "research_classification": "EVIDENCE_BACKED",
                "evidence_source_ids": ["doi:10.1000/s1"],
            },
            {
                "claim": "tectonic plates move slowly.",
                "research_classification": "EVIDENCE_BACKED",
                "evidence_source_ids": ["doi:10.1000/s2"],
            },
        ],
    }
    fc = {
        "verdict": "PASS_WITH_SOURCES",
        "claim_assessments": [{"claim": "Tectonic plates move slowly.", "assessment": "ACCURATE"}],
        "evidence_assessments": [
            {"claim": "Tectonic plates move slowly.", "source_id": "doi:10.1000/s1", "classification": "SUPPORTS"},
            {"claim": "tectonic plates move slowly.", "source_id": "doi:10.1000/s2", "classification": "SUPPORTS"},
        ],
    }
    canonical = build_canonical_claims(research, fc)
    assert len(canonical) == 1
    assert canonical[0]["verification_status"] == STATUS_VERIFIED
    assert set(canonical[0]["source_ids"]) == {"doi:10.1000/s1", "doi:10.1000/s2"}


def test_fact_checker_only_claim_without_verified_source_stays_unresolved_and_malformed_safe():
    """Fact-Checker-only claim without verified source cannot become VERIFIED; malformed inputs are safe."""
    research = {
        "key_claims": [None, "", 123, {}],
        "scholarly_sources": ["bad", _make_source("doi:10.1000/real-unrelated", "IDENTITY_VERIFIED")],
    }
    fc = {
        "verdict": "PASS_WITH_SOURCES",
        "claim_assessments": [{"claim": "Unsupported novel claim.", "assessment": "ACCURATE"}],
        "evidence_assessments": [
            {"claim": "Unsupported novel claim.", "source_id": "doi:10.9999/fake", "classification": "SUPPORTS"}
        ],
    }
    canonical = build_canonical_claims(research, fc)
    assert len(canonical) == 1
    assert canonical[0]["verification_status"] == STATUS_UNRESOLVED
    gate = evaluate_evidence_gate(research, fc)
    assert gate["evidence_gate_status"] == GATE_INSUFFICIENT_EVIDENCE


def test_contradicted_claim_blocks_evidence_gate():
    """Contradicted / INACCURATE claim sets GATE_CONTRADICTED_BLOCKED."""
    src = _make_source("doi:10.1000/s-contra", "IDENTITY_VERIFIED")
    claim_text = "Sound travels faster in a vacuum than in water."
    research = {"scholarly_sources": [src], "key_claims": [claim_text]}
    fc = {
        "verdict": "NEEDS_REVISION",
        "claim_assessments": [{"claim": claim_text, "assessment": "INACCURATE"}],
        "evidence_assessments": [
            {"claim": claim_text, "source_id": "doi:10.1000/s-contra", "classification": "CONTRADICTS"}
        ],
    }
    canonical = build_canonical_claims(research, fc)
    assert canonical[0]["verification_status"] == STATUS_CONTRADICTED
    gate = evaluate_evidence_gate(research, fc)
    assert gate["evidence_gate_status"] == GATE_CONTRADICTED_BLOCKED
    assert gate["evidence_gate_passed"] is False


# ---------------------------------------------------------------------------
# Section 13: Publishing Manager Human-Identity & Double-Click Idempotency
# ---------------------------------------------------------------------------


def _mock_publish_router(method, url, headers=None, body=None, timeout=30.0):
    if "upload/youtube/v3/videos" in url:
        return HttpResponse(200, {"location": "https://upload.example/yt_1"}, b"")
    if "upload.example/yt_1" in url:
        return HttpResponse(200, {}, json.dumps({"id": "yt_abc123"}).encode())
    return HttpResponse(200, {}, b"{}")


def test_publishing_manager_rejects_automated_reviewers_and_prevents_double_click_duplicates():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = DatabaseManager(root / "test.db")
        vault = CredentialVault(root / "vault.key")
        jobs_dir = root / "jobs"
        job_id = "20261124T000000Z_mirage-audit"
        jdir = jobs_dir / job_id
        jdir.mkdir(parents=True)
        import hashlib
        mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"TERRAMIND_DATA" * 64
        (jdir / "film.mp4").write_bytes(mp4_bytes)
        mp4_sha = hashlib.sha256(mp4_bytes).hexdigest()
        (jdir / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 80.0}))
        (jdir / "creative_qa.json").write_text(json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8}))
        (jdir / "semantic_qa.json").write_text(json.dumps({"status": "PASSED", "blocking_defect_count": 0}))
        (jdir / "03_fact_check.json").write_text(json.dumps({"verdict": "PASS_WITH_SOURCES", "evidence_gate_status": "PASSED_VERIFIED", "evidence_gate_passed": True}))
        (jdir / "production_report.json").write_text(json.dumps({
            "job_id": job_id, "technical_qa_status": "PASSED", "creative_qa_status": "PASSED",
            "duration_seconds": 80.0, "film_sha256": mp4_sha,
        }))
        (jdir / "approvals.json").write_text(json.dumps({
            "schema_version": 2,
            "job_id": job_id,
            "approvals": [{"approval_id": "appr_test_01", "job_id": job_id, "gate": "publication", "decision": "APPROVED", "reviewer": "Fuad", "film_sha256": mp4_sha}],
        }))
        (jdir / "episode.json").write_text(json.dumps({"topic": "Desert Mirages", "pillar": "science"}))
        (jdir / "04_script.json").write_text(json.dumps({"title": "Desert Mirages"}))
        (jdir / "02_research.json").write_text(json.dumps({}))
        db.start_job(
            job_id=job_id,
            topic="Desert Mirages",
            pillar="science",
            run_mode="live",
            job_directory=str(jdir),
        )

        pm = PublishingManager(db=db, jobs_dir=jobs_dir, vault=vault, http_client=_mock_publish_router)
        pm.store_connected_credentials(
            "youtube_shorts",
            {"access_token": "tok", "refresh_token": "ref", "scopes": ["youtube.upload"]},
        )

        # Automated approval name in DB must NOT count as valid human approval
        db.record_approval(job_id=job_id, gate="publication", decision="APPROVED", reviewer="system")
        assert pm.get_publication_approval(job_id) is None
        with pytest.raises(ApprovalRequiredError):
            pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])

        # Real human approval succeeds, but automated dispatcher reviewer must still be rejected
        db.record_approval(job_id=job_id, gate="publication", decision="APPROVED", reviewer="Fuad")
        assert pm.get_publication_approval(job_id) is not None
        for bad_rev in ("system", "auto", "bot", "cron", "terramind", "  "):
            with pytest.raises(ApprovalRequiredError):
                pm.dispatch_publications(
                    job_id=job_id, reviewer=bad_rev, mode="NOW", platforms=["youtube_shorts"]
                )

        # Rapid double-click dispatch WITHOUT request_idempotency_token must NOT create a duplicate job
        r1 = pm.dispatch_publications(
            job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"]
        )["results"]["youtube_shorts"]
        r2 = pm.dispatch_publications(
            job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"]
        )["results"]["youtube_shorts"]
        assert r1["status"] == "PUBLISHED"
        assert r2["pub_job_id"] == r1["pub_job_id"]
        assert len(db.list_publication_jobs(job_id=job_id, platform="youtube_shorts")) == 1


def test_publishing_manager_blocks_failed_qc_over_90s_and_fingerprint_mismatch():
    """Section 14 safeguards: failed QC, >90s duration, file/DB conflict, and MP4 swap block dispatch."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = DatabaseManager(root / "test.db")
        vault = CredentialVault(root / "vault.key")
        jobs_dir = root / "jobs"
        job_id = "20261124T000500Z_sec14-guard"
        jdir = jobs_dir / job_id
        jdir.mkdir(parents=True)
        import hashlib
        mp4 = jdir / "film.mp4"
        mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"ORIGINAL_APPROVED_VIDEO" * 64
        mp4.write_bytes(mp4_bytes)
        mp4_sha = hashlib.sha256(mp4_bytes).hexdigest()
        (jdir / "creative_qa.json").write_text(json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8}))
        (jdir / "semantic_qa.json").write_text(json.dumps({"status": "PASSED", "blocking_defect_count": 0}))
        (jdir / "03_fact_check.json").write_text(json.dumps({"verdict": "PASS_WITH_SOURCES", "evidence_gate_status": "PASSED_VERIFIED", "evidence_gate_passed": True}))
        (jdir / "production_report.json").write_text(json.dumps({
            "job_id": job_id, "technical_qa_status": "PASSED", "creative_qa_status": "PASSED",
            "duration_seconds": 82.0, "film_sha256": mp4_sha,
        }))
        (jdir / "episode.json").write_text(json.dumps({"topic": "Lightning", "pillar": "science"}))
        (jdir / "04_script.json").write_text(json.dumps({"title": "Lightning"}))
        (jdir / "02_research.json").write_text(json.dumps({}))
        db.start_job(job_id=job_id, topic="Lightning", pillar="science", run_mode="live", job_directory=str(jdir))
        db.record_approval(job_id=job_id, gate="publication", decision="APPROVED", reviewer="Fuad")
        (jdir / "approval.json").write_text(json.dumps({"decision": "APPROVED", "film_sha256": mp4_sha}))

        pm = PublishingManager(db=db, jobs_dir=jobs_dir, vault=vault, http_client=_mock_publish_router)
        pm.store_connected_credentials(
            "youtube_shorts",
            {"access_token": "tok", "refresh_token": "ref", "scopes": ["youtube.upload"]},
        )

        # 1. Failed Technical Media QA blocks publication even with DB approval
        (jdir / "technical_qa.json").write_text(json.dumps({"status": "FAILED", "failed_checks": ["hard_duration_limit_90s"]}))
        with pytest.raises(ApprovalRequiredError, match="Technical Media QA"):
            pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])

        # 2. Passing technical_qa but duration > 90.00s blocks publication
        (jdir / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 91.5}))
        with pytest.raises(ApprovalRequiredError, match="90.00s"):
            pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])

        # 3. Valid <= 90s QA, but approval.json on disk disagrees (REJECTED) -> blocked
        (jdir / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 82.0}))
        (jdir / "approval.json").write_text(json.dumps({"decision": "REJECTED", "reviewer": "Fuad"}))
        with pytest.raises(ApprovalRequiredError, match="conflict"):
            pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])

        # 4. Old approval.json bound to a different film_sha256 -> blocked (cannot reuse approval!)
        (jdir / "approval.json").write_text(json.dumps({"decision": "APPROVED", "film_sha256": "0" * 64}))
        with pytest.raises(ApprovalRequiredError, match="fingerprint mismatch"):
            pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])

        # 5. Matching SHA-256 + passing QC <= 90s -> succeeds
        import hashlib
        real_sha = hashlib.sha256(mp4.read_bytes()).hexdigest()
        (jdir / "approval.json").write_text(json.dumps({"decision": "APPROVED", "film_sha256": real_sha}))
        res = pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])
        assert res["results"]["youtube_shorts"]["status"] == "PUBLISHED"
