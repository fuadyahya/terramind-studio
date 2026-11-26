"""Phase 1 Exhaustive Publication Security & Approval Integrity Tests (Workstream 2).

Covers all 14 negative, edge, replay, tampering, revocation, and concurrency cases
in strict isolation (tmp_path DB & jobs dir; zero mutation to live database/terramind.db).
"""
from __future__ import annotations

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.approval_integrity import (  # noqa: E402
    build_approval_entry,
    validate_publication_eligibility,
    write_canonical_approvals,
)
from database import DatabaseManager  # noqa: E402
from production.water import site  # noqa: E402
from publishing.base import HttpResponse  # noqa: E402
from publishing.credentials import CredentialVault  # noqa: E402
from publishing.manager import ApprovalRequiredError, PublishingManager  # noqa: E402


def _mock_router(method, url, headers=None, body=None, timeout=30.0):
    if "upload/youtube/v3/videos" in url:
        return HttpResponse(200, {"location": "https://upload.example/yt_sec"}, b"")
    if "upload.example/yt_sec" in url:
        return HttpResponse(200, {}, json.dumps({"id": "yt_sec_123"}).encode())
    return HttpResponse(200, {}, b"{}")


def _setup_verified_job(tmp_path: Path, job_id: str = "20261126T120000Z_security-test", *, approve: bool = True):
    db = DatabaseManager(tmp_path / "test.db")
    vault = CredentialVault(tmp_path / "vault.key")
    jobs_dir = tmp_path / "jobs"
    jdir = jobs_dir / job_id
    jdir.mkdir(parents=True)

    mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"PHASE1_SECURITY_MP4" * 64
    mp4 = jdir / "film.mp4"
    mp4.write_bytes(mp4_bytes)
    mp4_sha = hashlib.sha256(mp4_bytes).hexdigest()

    (jdir / "status.json").write_text(json.dumps({"job_id": job_id, "topic": "Security Test", "status": "VERIFIED"}))
    (jdir / "episode.json").write_text(json.dumps({"topic": "Security Test", "pillar": "science"}))
    (jdir / "04_script.json").write_text(json.dumps({"title": "Security Test"}))
    (jdir / "02_research.json").write_text(json.dumps({}))
    (jdir / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 80.0}))
    (jdir / "creative_qa.json").write_text(json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8}))
    (jdir / "semantic_qa.json").write_text(json.dumps({"status": "PASSED", "blocking_defect_count": 0}))
    (jdir / "03_fact_check.json").write_text(json.dumps({
        "verdict": "PASS_WITH_SOURCES",
        "evidence_gate_status": "PASSED_VERIFIED",
        "evidence_gate_passed": True,
    }))
    (jdir / "production_report.json").write_text(json.dumps({
        "job_id": job_id,
        "technical_qa_status": "PASSED",
        "creative_qa_status": "PASSED",
        "duration_seconds": 80.0,
        "film_sha256": mp4_sha,
    }))
    db.start_job(job_id=job_id, topic="Security Test", pillar="science", run_mode="live", job_directory=str(jdir))

    pm = PublishingManager(db=db, jobs_dir=jobs_dir, vault=vault, http_client=_mock_router)
    pm.store_connected_credentials("youtube_shorts", {"access_token": "tok", "refresh_token": "ref", "scopes": ["youtube.upload"]})

    if approve:
        e1 = build_approval_entry(
            job_id=job_id, gate="creative_review", decision="APPROVED", reviewer="Fuad",
            notes="Creative OK", job_dir=jdir, job_status="VERIFIED",
            creative_report={"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8},
        )
        e2 = build_approval_entry(
            job_id=job_id, gate="publication", decision="APPROVED", reviewer="Fuad",
            notes="Release OK", job_dir=jdir, job_status="VERIFIED",
            creative_report={"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8},
        )
        db.record_approval(job_id, "creative_review", "APPROVED", "Fuad", "Creative OK", evidence={"approval_id": e1["approval_id"]})
        db.record_approval(
            job_id, "publication", "APPROVED", "Fuad", "Release OK",
            evidence={
                "approval_id": e2["approval_id"],
                "film_sha256": e2["film_sha256"],
                "production_report_sha256": e2["production_report_sha256"],
            },
        )
        write_canonical_approvals(jdir, job_id, [e1, e2])

    return db, pm, jdir, job_id


def test_01_no_approval_blocked(tmp_path: Path):
    _, pm, _, job_id = _setup_verified_job(tmp_path, approve=False)
    with pytest.raises(ApprovalRequiredError):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])


def test_02_invalid_malformed_approvals_json_blocked(tmp_path: Path):
    _, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=True)
    (jdir / "approvals.json").write_text("{corrupt-json", encoding="utf-8")
    with pytest.raises(ApprovalRequiredError, match="Malformed"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])


def test_03_wrong_job_id_in_approvals_json_blocked(tmp_path: Path):
    _, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=True)
    data = json.loads((jdir / "approvals.json").read_text(encoding="utf-8"))
    data["job_id"] = "20261126T000000Z_other-job"
    (jdir / "approvals.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ApprovalRequiredError, match="identity mismatch"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])


def test_04_wrong_film_sha256_in_approvals_json_blocked(tmp_path: Path):
    _, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=True)
    data = json.loads((jdir / "approvals.json").read_text(encoding="utf-8"))
    data["approvals"][-1]["film_sha256"] = "f" * 64
    (jdir / "approvals.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ApprovalRequiredError, match="fingerprint mismatch"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])


def test_05_modified_film_after_approval_blocked(tmp_path: Path):
    _, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=True)
    (jdir / "film.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"RERENDERED_MODIFIED_MP4" * 64)
    with pytest.raises(ApprovalRequiredError, match="fingerprint mismatch"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])


def test_06_modified_production_report_after_approval_blocked(tmp_path: Path):
    _, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=True)
    rep = json.loads((jdir / "production_report.json").read_text(encoding="utf-8"))
    rep["notes"] = "post-approval-edit"
    (jdir / "production_report.json").write_text(json.dumps(rep), encoding="utf-8")
    with pytest.raises(ApprovalRequiredError, match="production_report.json"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])


def _grant_human_approval(db: DatabaseManager, jdir: Path, job_id: str, reviewer: str = "Fuad") -> None:
    e1 = build_approval_entry(
        job_id=job_id, gate="creative_review", decision="APPROVED", reviewer=reviewer,
        notes="Creative OK", job_dir=jdir, job_status="VERIFIED",
        creative_report={"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8},
    )
    e2 = build_approval_entry(
        job_id=job_id, gate="publication", decision="APPROVED", reviewer=reviewer,
        notes="Release OK", job_dir=jdir, job_status="VERIFIED",
        creative_report={"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8},
    )
    db.record_approval(job_id, "creative_review", "APPROVED", reviewer, "Creative OK", evidence={"approval_id": e1["approval_id"]})
    db.record_approval(
        job_id, "publication", "APPROVED", reviewer, "Release OK",
        evidence={
            "approval_id": e2["approval_id"],
            "film_sha256": e2["film_sha256"],
            "production_report_sha256": e2["production_report_sha256"],
        },
    )
    write_canonical_approvals(jdir, job_id, [e1, e2])


def test_07_and_08_missing_or_failed_technical_qa_blocked(tmp_path: Path):
    db, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=False)
    (jdir / "technical_qa.json").unlink()
    _grant_human_approval(db, jdir, job_id)
    with pytest.raises(ApprovalRequiredError, match="Technical Media QA"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])

    (jdir / "technical_qa.json").write_text(json.dumps({"status": "FAILED", "failed_checks": ["video_codec"]}))
    _grant_human_approval(db, jdir, job_id)
    with pytest.raises(ApprovalRequiredError, match="Technical Media QA"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])


def test_09_failed_fact_check_blocked(tmp_path: Path):
    db, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=False)
    (jdir / "03_fact_check.json").write_text(json.dumps({
        "verdict": "NEEDS_REVISION",
        "evidence_gate_status": "INSUFFICIENT_EVIDENCE",
        "evidence_gate_passed": False,
    }))
    _grant_human_approval(db, jdir, job_id)
    with pytest.raises(ApprovalRequiredError, match="fact-check/evidence"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])


def test_10_missing_or_blocking_semantic_qa_blocked(tmp_path: Path):
    db, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=False)
    (jdir / "semantic_qa.json").unlink()
    _grant_human_approval(db, jdir, job_id)
    with pytest.raises(ApprovalRequiredError, match="Semantic QA"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])

    (jdir / "semantic_qa.json").write_text(json.dumps({"status": "FAILED", "blocking_defect_count": 2}))
    _grant_human_approval(db, jdir, job_id)
    with pytest.raises(ApprovalRequiredError, match="Semantic QA"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])


def test_11_creative_rejection_after_earlier_approval_blocks_api_and_dispatch(tmp_path: Path, monkeypatch):
    db, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=True)
    # Newer creative_review REJECTED overrides earlier APPROVED at DB + dispatch level!
    db.record_approval(job_id, "creative_review", "REJECTED", "Fuad", "Scene 6 drifted")
    with pytest.raises(ApprovalRequiredError):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])

    # Also test Screening Room /api/episodes/<id>/approvals endpoint (Defect B: no any() bypass!)
    job2 = "20261126T120500Z_revocation-api"
    jobs_dir = jdir.parent
    j2 = jobs_dir / job2
    j2.mkdir()
    (j2 / "status.json").write_text(json.dumps({"job_id": job2, "topic": "Revoke", "status": "VERIFIED"}))
    (j2 / "creative_qa.json").write_text(json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8}))
    (j2 / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 75.0}))
    (j2 / "semantic_qa.json").write_text(json.dumps({"status": "PASSED", "blocking_defect_count": 0}))
    (j2 / "03_fact_check.json").write_text(json.dumps({"verdict": "PASS_WITH_SOURCES", "evidence_gate_passed": True}))
    (j2 / "production_report.json").write_text(json.dumps({"job_id": job2, "film_sha256": "b" * 64}))

    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "_db", lambda: db)
    client = site.app.test_client()
    assert client.post(f"/api/episodes/{job2}/approvals", json={"gate": "creative_review", "decision": "APPROVED", "reviewer": "Fuad", "notes": "ok"}).status_code == 201
    assert client.post(f"/api/episodes/{job2}/approvals", json={"gate": "creative_review", "decision": "REJECTED", "reviewer": "Fuad", "notes": "Wait, bug found"}).status_code == 201
    # Automated reviewer rejected at API boundary too
    assert client.post(f"/api/episodes/{job2}/approvals", json={"gate": "creative_review", "decision": "APPROVED", "reviewer": "bot", "notes": "auto"}).status_code == 400
    # Attempting publication approval after creative_review REJECTED MUST be refused (409)!
    pub_resp = client.post(f"/api/episodes/{job2}/approvals", json={"gate": "publication", "decision": "APPROVED", "reviewer": "Fuad", "notes": "ship"})
    assert pub_resp.status_code == 409
    assert any("REJECTED" in b for b in pub_resp.get_json()["blockers"])


def test_12_expired_approval_and_automated_reviewer_blocked(tmp_path: Path):
    db, pm, jdir, job_id = _setup_verified_job(tmp_path, approve=True)
    data = json.loads((jdir / "approvals.json").read_text(encoding="utf-8"))
    data["approvals"][-1]["expires_at"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    (jdir / "approvals.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ApprovalRequiredError, match="expired"):
        pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])

    for bad_rev in ("bot", "agent", "system", "auto"):
        with pytest.raises(ApprovalRequiredError):
            pm.dispatch_publications(job_id=job_id, reviewer=bad_rev, mode="NOW", platforms=["youtube_shorts"])


def test_13_and_14_repeated_and_concurrent_dispatch_deduplicated(tmp_path: Path):
    db, pm, _, job_id = _setup_verified_job(tmp_path, approve=True)

    # Repeated dispatch
    r1 = pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])["results"]["youtube_shorts"]
    r2 = pm.dispatch_publications(job_id=job_id, reviewer="Fuad", mode="NOW", platforms=["youtube_shorts"])["results"]["youtube_shorts"]
    assert r1["pub_job_id"] == r2["pub_job_id"]
    assert len(db.list_publication_jobs(job_id=job_id, platform="youtube_shorts")) == 1

    # Concurrent 4-thread dispatch on facebook_reels with explicit mock connector
    pm.store_connected_credentials("facebook_reels", {"access_token": "fb_tok", "page_id": "PG1", "scopes": ["pages_manage_posts"]})
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [
            pool.submit(
                pm.dispatch_publications,
                job_id=job_id,
                reviewer="Fuad",
                mode="MANUAL",
                platforms=["facebook_reels"],
                request_idempotency_token="concurrent-tok-1",
            )
            for _ in range(4)
        ]
        ids = {f.result()["results"]["facebook_reels"]["pub_job_id"] for f in futs}
    assert len(ids) == 1
    assert len(db.list_publication_jobs(job_id=job_id, platform="facebook_reels")) == 1
