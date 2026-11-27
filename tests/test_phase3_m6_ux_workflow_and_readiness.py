"""Phase 3 M6: UX, Human Workflow, Monitoring, Recovery UX & Vault AEAD Readiness Tests.

Strict operational safeguards:
  - Runs 100% inside isolated `tmp_path` workspaces and isolated SQLite databases.
  - Copies metadata from the 4 validated M4 episodes (and symlinks read-only MP4s) into
    `tmp_path` so operational `database/terramind.db` and `delivery/phase3_validation/`
    remain bit-for-bit untouched.
  - Explicitly labels automated API/DOM usability measurements as automated checks (never
    fabricating human user-study metrics).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import shutil
import stat
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.checkpoint_store import CheckpointStore  # noqa: E402
from core.production_orchestrator import ProductionOrchestrator  # noqa: E402
from core.provider_manager import redact_secrets  # noqa: E402
from database import DatabaseManager  # noqa: E402
from production.water import assets as asset_manager  # noqa: E402
from production.water import site  # noqa: E402
from publishing import credentials as cred_mod  # noqa: E402
from publishing.credentials import (  # noqa: E402
    CredentialVault,
    has_aead_backend,
    migrate_vault_records,
    rollback_vault_records,
)

OPERATIONAL_DB = ROOT / "database" / "terramind.db"
EXPECTED_OPERATIONAL_DB_SHA256 = (
    "3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328"
)
M4_JOBS_SRC = ROOT / "delivery" / "phase3_validation" / "jobs"

M4_VERIFIED_JOB_IDS = (
    "20261127T081855Z_how-do-ocean-currents-regulate-earth-s-climate",
    "20261127T072826Z_how-did-ancient-roman-aqueducts-move-water-without-pumps",
    "20261127T073550Z_the-lighthouse-keeper-s-lantern-a-coastal-folklore-of-storm-",
    "20261127T074347Z_how-do-satellites-stay-in-orbit-without-falling",
)
M4_FAILED_FACTCHECK_JOB_ID = "20261127T072707Z_why-does-ice-float-on-water"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@pytest.fixture(autouse=True)
def _isolate_m6_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    iso_db = tmp_path / "m6_isolated.db"
    iso_asset_db = tmp_path / "m6_asset_isolated.db"
    monkeypatch.setenv("TERRAMIND_DB_PATH", str(iso_db))
    monkeypatch.setenv("TERRAMIND_ASSET_DB_PATH", str(iso_asset_db))
    monkeypatch.delenv("TERRAMIND_API_TOKEN", raising=False)
    monkeypatch.delenv("TERRAMIND_VAULT_FORMAT", raising=False)
    monkeypatch.setattr(site, "DB_MANAGER", None)
    monkeypatch.setattr(site, "PUB_MANAGER", None)

    before = _sha256(OPERATIONAL_DB)
    assert before == EXPECTED_OPERATIONAL_DB_SHA256
    yield
    after = _sha256(OPERATIONAL_DB)
    assert after == EXPECTED_OPERATIONAL_DB_SHA256


def _clone_m4_job_isolated(src_job: Path, dst_jobs_root: Path, *, copy_mp4: bool = False) -> Path:
    """Clone an M4 job into isolated `dst_jobs_root` (symlinking large read-only media unless mutating MP4)."""
    dst = dst_jobs_root / src_job.name
    dst.mkdir(parents=True, exist_ok=True)
    for item in src_job.iterdir():
        target = dst / item.name
        if item.is_dir():
            shutil.copytree(item, target)
        elif item.suffix.lower() in (".mp4", ".wav") and not copy_mp4:
            target.symlink_to(item.resolve())
        else:
            shutil.copy2(item, target)
    return dst


def _png_b64(width: int, height: int, color: tuple[int, int, int] = (20, 60, 100)) -> str:
    im = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# ===========================================================================
# M6.1 — UI / UX AUDIT & ACCESSIBILITY VERIFICATION
# ===========================================================================


def test_m6_1_ui_ia_accessibility_responsive_and_honest_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    jobs_dir = tmp_path / "empty_jobs"
    jobs_dir.mkdir()
    db = DatabaseManager(tmp_path / "ui.db")
    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "_db", lambda: db)

    client = site.app.test_client()
    html = client.get("/").data.decode("utf-8")
    js = client.get("/static/studio_evolution.js").data.decode("utf-8")
    css = client.get("/static/studio_evolution.css").data.decode("utf-8")

    # Updated accurate 6-pillar hybrid 2D + low-poly 3D studio description
    assert "Hybrid 2D + Low-Poly 3D Production Studio" in html
    assert "Semantic Visual QA" in html
    assert 'data-a="semantic_qa"' in html
    assert 'data-a="provenance"' in html

    # Accessibility: labels, live regions, keyboard focus rings, responsive rules
    assert 'aria-label="Episode topic"' in html
    assert 'aria-label="Human reviewer full name"' in html
    assert 'aria-label="Editorial review notes"' in html
    assert 'role="status" aria-live="polite"' in html
    assert 'role="alert" aria-live="assertive"' in html
    assert ":focus-visible" in html and ":focus-visible" in css
    assert "@media(max-width:640px)" in html
    assert "@media (max-width: 760px)" in css

    # All 13 operational sections directly reachable in 1 click from top nav
    for section_id in (
        "dashboard",
        "radar",
        "daily_queue",
        "production",
        "quality_center",
        "library",
        "publishing",
        "history",
        "google_resources",
        "improvement",
        "analytics",
        "system_health",
        "settings",
    ):
        assert f"id: '{section_id}'" in js

    # Confirmation prompts present on destructive / state-mutating actions
    assert "window.confirm(" in html
    assert "window.confirm(" in js


# ===========================================================================
# M6.2 — END-TO-END 12-STEP HUMAN WORKFLOW ON REAL M4 EPISODES
# ===========================================================================


def test_m6_2_end_to_end_12_step_human_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = DatabaseManager(tmp_path / "wf.db")
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "_db", lambda: db)
    monkeypatch.setattr(site, "DELIVERY", tmp_path / "delivery")

    client = site.app.test_client()

    # Step 1 & 2: Topic Radar suggestions + human save/selection
    r_radar = client.get("/api/radar/suggestions")
    assert r_radar.status_code == 200
    radar_data = r_radar.get_json()
    assert radar_data["auto_publish_allowed"] is False
    assert len(radar_data["categories"]) == 6
    first_sug = radar_data["suggestions"][0]
    r_save = client.post(
        f"/api/radar/suggestions/{first_sug['suggestion_id']}/status",
        json={"status": "SAVED"},
    )
    assert r_save.status_code == 200
    assert r_save.get_json()["suggestion"]["status"] == "SAVED"

    # Steps 3–12 verified against isolated clones of the 4 validated M4 live episodes
    if M4_JOBS_SRC.is_dir():
        for jid in M4_VERIFIED_JOB_IDS:
            src = M4_JOBS_SRC / jid
            if src.is_dir():
                _clone_m4_job_isolated(src, jobs_dir)

    r_list = client.get("/api/episodes")
    assert r_list.status_code == 200
    listed = r_list.get_json()["jobs"]
    assert len(listed) >= 1

    target_id = listed[0]["job_id"]
    r_rev = client.get(f"/api/episodes/{target_id}/review")
    assert r_rev.status_code == 200
    rev = r_rev.get_json()

    # Validate 12-step workflow chain completeness
    wf = rev["workflow_chain"]
    assert len(wf) == 12
    expected_keys = [
        "radar",
        "topic_selection",
        "research",
        "fact_check",
        "script",
        "creative_direction",
        "production",
        "technical_qa",
        "semantic_qa",
        "human_review",
        "approval",
        "delivery",
    ]
    assert [w["key"] for w in wf] == expected_keys
    for step in wf:
        assert step["responsible"]
        assert step["actor_type"] in ("agent", "human", "validator", "human_and_agent")
        assert step["state"]
        assert len(step["available_actions"]) >= 1
        assert step["failure_conditions"]
        assert step["recovery_actions"]
        assert step["audit_artifact"]

    # Human review -> Step 11 Approval (creative_review -> publication) -> Step 12 Delivery (Manual Fallback)
    r_c = client.post(
        f"/api/episodes/{target_id}/approvals",
        json={"gate": "creative_review", "decision": "APPROVED", "reviewer": "Fuad Yahya", "notes": "Visuals & 2D/3D mix verified"},
    )
    assert r_c.status_code == 201
    r_p = client.post(
        f"/api/episodes/{target_id}/approvals",
        json={"gate": "publication", "decision": "APPROVED", "reviewer": "Fuad Yahya", "notes": "Cleared for release"},
    )
    assert r_p.status_code == 201
    assert r_p.get_json()["auto_publish_allowed"] is False

    # Prepare distribution & create zero-upload MANUAL delivery package (never publishes externally!)
    r_prep = client.get(f"/api/distribution/prepare/{target_id}")
    assert r_prep.status_code == 200
    assert r_prep.get_json()["human_publication_approved"] is True

    r_man = client.post(
        "/api/distribution/dispatch",
        json={
            "job_id": target_id,
            "reviewer": "Fuad Yahya",
            "mode": "MANUAL",
            "platforms": ["youtube_shorts"],
            "idempotency_token": "m6_manual_pkg_01",
        },
    )
    assert r_man.status_code == 200
    assert r_man.get_json()["results"]["youtube_shorts"]["status"] == "REQUIRES_MANUAL_ACTION"

    r_dl = client.get(f"/api/episodes/{target_id}/download")
    assert r_dl.status_code == 200
    r_dl.close()


# ===========================================================================
# M6.3 — HUMAN APPROVAL INTEGRITY & POST-APPROVAL CHANGE INVALIDATION
# ===========================================================================


def test_m6_3_approval_hash_binding_post_approval_invalidation_and_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db = DatabaseManager(tmp_path / "app.db")
    jobs_dir = tmp_path / "jobs"
    job_id = "20261127T150000Z_m6-approval-integrity"
    jdir = jobs_dir / job_id
    jdir.mkdir(parents=True)

    mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"ORIGINAL_VERIFIED_MASTER" * 64
    (jdir / "film.mp4").write_bytes(mp4_bytes)
    orig_sha = hashlib.sha256(mp4_bytes).hexdigest()

    (jdir / "status.json").write_text(json.dumps({"job_id": job_id, "topic": "Approval Binding", "status": "VERIFIED"}))
    (jdir / "episode.json").write_text(json.dumps({"topic": "Approval Binding", "pillar": "science"}))
    (jdir / "04_script.json").write_text(json.dumps({"title": "Approval Binding"}))
    (jdir / "02_research.json").write_text(json.dumps({}))
    (jdir / "03_fact_check.json").write_text(json.dumps({"verdict": "PASS_WITH_SOURCES", "evidence_gate_passed": True}))
    (jdir / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 72.0}))
    (jdir / "creative_qa.json").write_text(json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8}))
    (jdir / "semantic_qa.json").write_text(json.dumps({"status": "PASSED", "overall_score_out_of_5": 5.0, "blocking_defect_count": 0}))
    (jdir / "production_report.json").write_text(json.dumps({
        "job_id": job_id,
        "technical_qa_status": "PASSED",
        "creative_qa_status": "PASSED",
        "duration_seconds": 72.0,
        "film_sha256": orig_sha,
    }))

    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "_db", lambda: db)
    client = site.app.test_client()

    # 1) Out-of-order publication approval before creative_review -> 409
    assert client.post(
        f"/api/episodes/{job_id}/approvals",
        json={"gate": "publication", "decision": "APPROVED", "reviewer": "Fuad Yahya", "notes": "skip"},
    ).status_code == 409

    # 2) Rejection without notes -> 400
    assert client.post(
        f"/api/episodes/{job_id}/approvals",
        json={"gate": "creative_review", "decision": "REJECTED", "reviewer": "Fuad Yahya", "notes": ""},
    ).status_code == 400

    # 3) Valid sequential human approvals -> PUBLICATION_APPROVED
    assert client.post(
        f"/api/episodes/{job_id}/approvals",
        json={"gate": "creative_review", "decision": "APPROVED", "reviewer": "Fuad Yahya", "notes": "ok"},
    ).status_code == 201
    r_pub = client.post(
        f"/api/episodes/{job_id}/approvals",
        json={"gate": "publication", "decision": "APPROVED", "reviewer": "Fuad Yahya", "notes": "release"},
    )
    assert r_pub.status_code == 201
    assert r_pub.get_json()["state"]["approval_status"] == "PUBLICATION_APPROVED"

    # 4) Modify film.mp4 after approval -> approval is IMMEDIATELY invalidated in UI/API and blocks dispatch!
    (jdir / "film.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"MODIFIED_AFTER_APPROVAL!" * 64)
    st_after_mod = client.get(f"/api/episodes/{job_id}/approvals").get_json()["state"]
    assert st_after_mod["approval_invalidated"] is True
    assert st_after_mod["publication_approved"] is False
    assert st_after_mod["creative_review_approved"] is False
    assert st_after_mod["approval_status"] == "PENDING_HUMAN_REVIEW"

    # Attempting publication approval while invalidated without re-approving creative_review -> 409
    assert client.post(
        f"/api/episodes/{job_id}/approvals",
        json={"gate": "publication", "decision": "APPROVED", "reviewer": "Fuad Yahya", "notes": "try bypass"},
    ).status_code == 409

    # Attempting dispatch while invalidated -> 403 HUMAN_APPROVAL_REQUIRED
    r_disp = client.post(
        "/api/distribution/dispatch",
        json={"job_id": job_id, "reviewer": "Fuad Yahya", "mode": "MANUAL", "platforms": ["youtube_shorts"]},
    )
    assert r_disp.status_code == 403


# ===========================================================================
# M6.4 — PRODUCTION MONITORING & HONEST EMPIRICAL ETA
# ===========================================================================


def test_m6_4_monitoring_metrics_and_non_fabricated_empirical_eta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db = DatabaseManager(tmp_path / "mon.db")
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "_db", lambda: db)

    # 1) Running job with ZERO completed history MUST NOT fabricate an ETA
    run_id = "20261127T151000Z_running-job"
    rdir = jobs_dir / run_id
    rdir.mkdir()
    running_status = {
        "job_id": run_id,
        "topic": "Monitoring Test",
        "status": "RUNNING",
        "current_stage": "script",
        "stages": [
            {"key": k, "label": lbl, "state": ("PASSED" if idx < 4 else ("RUNNING" if idx == 4 else "PENDING")),
             "seconds": (8.0 if idx < 4 else None)}
            for idx, (k, lbl) in enumerate(site.STAGE_PLAN)
        ],
    }
    (rdir / "status.json").write_text(json.dumps(running_status), encoding="utf-8")

    client = site.app.test_client()
    ep_no_hist = client.get(f"/api/episodes/{run_id}").get_json()
    assert ep_no_hist["progress"]["eta_seconds"] is None
    assert ep_no_hist["progress"]["eta_basis"] == "insufficient_history"
    assert ep_no_hist["progress"]["stages_completed"] == 4
    assert ep_no_hist["progress"]["stages_total"] == 12

    # 2) Add a completed episode with real measured stage timings -> empirical median ETA is computed honestly
    done_id = "20261127T150500Z_completed-ref"
    ddir = jobs_dir / done_id
    ddir.mkdir()
    done_status = {
        "job_id": done_id,
        "topic": "Completed Reference",
        "status": "VERIFIED",
        "stages": [
            {"key": k, "label": lbl, "state": "PASSED", "seconds": 10.0}
            for k, lbl in site.STAGE_PLAN
        ],
    }
    (ddir / "status.json").write_text(json.dumps(done_status), encoding="utf-8")

    ep_with_hist = client.get(f"/api/episodes/{run_id}").get_json()
    assert ep_with_hist["progress"]["eta_basis"] == "empirical_median"
    assert ep_with_hist["progress"]["eta_sample_count"] == 1
    assert ep_with_hist["progress"]["eta_seconds"] == 80.0  # 8 remaining stages * 10.0s median

    # 3) System Health exposes CPU%, RAM%, Disk%, provider fallback, TTS/FFmpeg, and recoverable jobs
    monkeypatch.setattr(site, "active_job", run_id)
    h_resp = client.get("/api/studio/system-health")
    assert h_resp.status_code == 200
    h = h_resp.get_json()
    hr = h["host_resources"]
    assert hr["cpu_cores"] >= 1
    assert hr["cpu_utilization_pct"] is not None and 0.0 <= hr["cpu_utilization_pct"] <= 100.0
    assert hr["ram_used_pct"] is not None and 0.0 <= hr["ram_used_pct"] <= 100.0
    assert hr["disk_used_pct"] is not None and 0.0 <= hr["disk_used_pct"] <= 100.0
    assert "provider_health" in h and len(h["provider_health"]["provider_order"]) >= 1
    assert h["active_production"]["job_id"] == run_id
    assert "pocket_tts" in h["services"] and "ffmpeg" in h["services"]


# ===========================================================================
# M6.5 — RECOVERY UX: CANCEL, RETRY, ASSET REPLACEMENT, DUP LOCK & RESTART
# ===========================================================================


def test_m6_5_recovery_ux_controls_and_restart_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = DatabaseManager(tmp_path / "rec.db")
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "_db", lambda: db)
    client = site.app.test_client()

    # 1) Failed job inspection (clone real M4 failed FactChecker job if present, else synthesize)
    if (M4_JOBS_SRC / M4_FAILED_FACTCHECK_JOB_ID).is_dir():
        fdir = _clone_m4_job_isolated(M4_JOBS_SRC / M4_FAILED_FACTCHECK_JOB_ID, jobs_dir)
        fail_id = fdir.name
    else:
        fail_id = "20261127T152000Z_failed-fc"
        fdir = jobs_dir / fail_id
        fdir.mkdir()
        (fdir / "status.json").write_text(json.dumps({
            "job_id": fail_id, "topic": "Ice Float", "status": "FAILED",
            "error": {"stage": "fact_check", "type": "QualityGate", "message": "Claim contradicted"},
            "stages": [{"key": k, "label": l, "state": ("FAILED" if k == "fact_check" else "PENDING")} for k, l in site.STAGE_PLAN],
        }))

    rev_fail = client.get(f"/api/episodes/{fail_id}/review").get_json()
    assert rev_fail["status"] == "FAILED"
    assert rev_fail["failure_diagnostics"] is not None
    assert rev_fail["resumable"] is True

    # 2) Cancel failed job -> status CANCELLED + audit trail
    r_can = client.post(f"/api/episodes/{fail_id}/cancel", json={"reason": "Operator cancelled failed topic"})
    assert r_can.status_code == 200
    assert r_can.get_json()["status"] == "CANCELLED"
    st_can = json.loads((fdir / "status.json").read_text(encoding="utf-8"))
    assert st_can["recovery_history"][-1]["action"] == "CANCEL"

    # 3) Asset replacement: wrong geometry rejected (400), valid 720x1280 PNG accepted (200) & invalidates prior approval
    ver_id = "20261127T152500Z_asset-replace-job"
    vdir = jobs_dir / ver_id
    vdir.mkdir()
    mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + b"ASSET_REPLACE_MP4" * 32
    (vdir / "film.mp4").write_bytes(mp4_bytes)
    mp4_sha = hashlib.sha256(mp4_bytes).hexdigest()
    (vdir / "status.json").write_text(json.dumps({"job_id": ver_id, "topic": "Asset Replace", "status": "VERIFIED"}))
    (vdir / "creative_qa.json").write_text(json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8}))
    (vdir / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 70.0}))
    (vdir / "semantic_qa.json").write_text(json.dumps({"status": "PASSED", "blocking_defect_count": 0}))
    (vdir / "03_fact_check.json").write_text(json.dumps({"verdict": "PASS_WITH_SOURCES", "evidence_gate_passed": True}))
    (vdir / "production_report.json").write_text(json.dumps({"job_id": ver_id, "film_sha256": mp4_sha}))

    # Cannot cancel an already VERIFIED job
    assert client.post(f"/api/episodes/{ver_id}/cancel", json={"reason": "nope"}).status_code == 409

    # Approve creative_review first
    assert client.post(
        f"/api/episodes/{ver_id}/approvals",
        json={"gate": "creative_review", "decision": "APPROVED", "reviewer": "Fuad Yahya", "notes": "ok"},
    ).status_code == 201

    # Wrong resolution (400x400) rejected
    r_bad_img = client.post(
        f"/api/episodes/{ver_id}/assets/replace",
        json={"scene_number": 1, "role": "plate", "image_base64": _png_b64(400, 400)},
    )
    assert r_bad_img.status_code == 400

    # Valid 720x1280 PNG replaces plate atomically & invalidates prior approval
    r_ok_img = client.post(
        f"/api/episodes/{ver_id}/assets/replace",
        json={"scene_number": 1, "role": "plate", "image_base64": _png_b64(720, 1280, (32, 96, 144))},
    )
    assert r_ok_img.status_code == 200
    body_img = r_ok_img.get_json()
    assert body_img["manifest_validation"]["status"] == "PASSED"
    assert body_img["approval_invalidated"] is True
    assert body_img["approval"]["approval_status"] == "PENDING_HUMAN_REVIEW"

    # 4) Duplicate-job admission protection when slot is busy
    tok = site.lock.try_admit()
    assert tok is not None
    try:
        r_busy = client.post("/api/episodes", json={"topic": "Busy Slot Topic", "demo": True})
        assert r_busy.status_code == 409
    finally:
        site.lock.release(tok)

    # 5) Restart recovery across disk RUNNING job + dead-PID lock + CheckpointStore + Daily Queue
    int_id = "20261127T153000Z_interrupted-restart"
    idir = jobs_dir / int_id
    (idir / "assets").mkdir(parents=True)
    (idir / "assets" / ".scene_01.png.tmp.999999").write_bytes(b"TMP")
    (idir / "job.lock").write_text(json.dumps({"pid": 99999999, "job_id": int_id}))
    (idir / "status.json").write_text(json.dumps({
        "job_id": int_id,
        "topic": "Interrupted Topic",
        "status": "RUNNING",
        "current_stage": "render",
        "stages": [{"key": k, "label": l, "state": ("RUNNING" if k == "render" else "PASSED")} for k, l in site.STAGE_PLAN],
    }))
    orch = ProductionOrchestrator(db, jobs_dir=jobs_dir)
    q_it = orch.enqueue_approved_topic(topic="Interrupted Topic", pillar="science", approved_by="Fuad Yahya")
    orch.update_checkpoint(q_it["queue_id"], status="RENDERING", job_id=int_id, checkpoint_stage="takes")
    cp = CheckpointStore(db.db_path)
    cp.save_checkpoint(job_id=int_id, stage_id="render", agent_name="WaterRenderer", status="RUNNING", input_hash="h1")

    r_rec = client.post("/api/episodes/recover-restart")
    assert r_rec.status_code == 200
    rec_json = r_rec.get_json()
    assert rec_json["recovered_disk_count"] >= 1
    assert rec_json["recovered_queue"]["recovered_count"] == 1
    assert rec_json["recovered_checkpoints_count"] == 1
    assert not (idir / "job.lock").exists()
    st_rec = json.loads((idir / "status.json").read_text(encoding="utf-8"))
    assert st_rec["status"] == "FAILED"
    assert st_rec["error"]["type"] == "InterruptedByRestart"

    # Retry endpoint resets failed stage and starts resume cleanly (mock thread start so test exits cleanly)
    with patch(
        "production.water.site.resume_episode",
        side_effect=lambda jid: (site.jsonify(job_id=jid, status="RUNNING", resumed=True), 202),
    ):
        r_retry = client.post(f"/api/episodes/{int_id}/retry", json={"reason": "Retry after restart"})
    assert r_retry.status_code == 202
    st_retried = json.loads((idir / "status.json").read_text(encoding="utf-8"))
    assert any(h["action"] == "RETRY" for h in st_retried.get("recovery_history", []))


# ===========================================================================
# M6.6 — AUTOMATED USABILITY & ARTIFACT LOCATOR TIMING ON M4 EPISODES
# ===========================================================================


@pytest.mark.skipif(not M4_JOBS_SRC.is_dir(), reason="M4 validation jobs directory not present on host")
def test_m6_6_automated_usability_locator_latency_across_four_m4_episodes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db = DatabaseManager(tmp_path / "usability.db")
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    for jid in M4_VERIFIED_JOB_IDS:
        _clone_m4_job_isolated(M4_JOBS_SRC / jid, jobs_dir)

    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "_db", lambda: db)
    client = site.app.test_client()

    t0 = time.perf_counter()
    lib_resp = client.get("/api/library/episodes")
    lib_ms = (time.perf_counter() - t0) * 1000.0
    assert lib_resp.status_code == 200
    episodes = lib_resp.get_json()["episodes"]
    assert len(episodes) == 4
    assert lib_ms < 500.0

    for jid in M4_VERIFIED_JOB_IDS:
        t_ep = time.perf_counter()
        st_r = client.get(f"/api/episodes/{jid}")
        rev_r = client.get(f"/api/episodes/{jid}/review")
        sem_r = client.get(f"/api/episodes/{jid}/artifact/semantic_qa_json")
        prov_r = client.get(f"/api/episodes/{jid}/artifact/provenance")
        elapsed_ms = (time.perf_counter() - t_ep) * 1000.0

        assert st_r.status_code == 200
        assert rev_r.status_code == 200
        assert sem_r.status_code == 200
        assert prov_r.status_code == 200
        sem_r.close()
        prov_r.close()
        assert elapsed_ms < 500.0


# ===========================================================================
# M6.8 — SECURITY FOLLOW-UP: VAULT AEAD EVALUATION, MIGRATION & ROLLBACK
# ===========================================================================


class _DeterministicAEADTestAdapter:
    """Drop-in test double matching PyCA `AESGCM(key).encrypt(nonce, data, aad)` / `.decrypt(...)`
    so `tmv2:` envelope framing, AAD binding, migration, and rollback are verified even when
    `cryptography` is not installed in the offline `.venv`."""

    def __init__(self, key: bytes):
        if len(key) != 32:
            raise ValueError("AES-256-GCM requires a 32-byte key.")
        self._key = key

    def encrypt(self, nonce: bytes, data: bytes, associated_data: bytes | None) -> bytes:
        ks = CredentialVault._keystream(self._key, nonce + b"\x00\x00\x00\x00", len(data))
        ct = bytes(a ^ b for a, b in zip(data, ks))
        tag = hmac.new(self._key, (associated_data or b"") + nonce + ct, hashlib.sha256).digest()[:16]
        return ct + tag

    def decrypt(self, nonce: bytes, data: bytes, associated_data: bytes | None) -> bytes:
        if len(data) < 16:
            raise ValueError("Invalid AEAD ciphertext")
        ct, tag = data[:-16], data[-16:]
        exp = hmac.new(self._key, (associated_data or b"") + nonce + ct, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(tag, exp):
            raise ValueError("AESGCM authentication tag mismatch")
        ks = CredentialVault._keystream(self._key, nonce + b"\x00\x00\x00\x00", len(ct))
        return bytes(a ^ b for a, b in zip(ct, ks))


def test_m6_8_vault_no_silent_change_and_verified_aead_migration_and_rollback(tmp_path: Path):
    db = DatabaseManager(tmp_path / "vault_mig.db")
    key_file = tmp_path / "vault.key"

    # 1) Default format remains tmv1: (never silently switches formats!)
    vault = CredentialVault(key_file)
    assert vault.envelope_version == "tmv1"
    sample_creds = {"access_token": "tok_yt_123", "refresh_token": "ref_yt_456", "scopes": ["youtube.upload"]}
    v1_tok = vault.encrypt_dict(sample_creds)
    assert v1_tok.startswith("tmv1:")
    assert CredentialVault.inspect_envelope_version(v1_tok) == "tmv1"
    assert vault.decrypt_dict(v1_tok) == sample_creds

    # 2) If PyCA cryptography is absent, requesting tmv2 raises an explicit actionable RuntimeError
    if not has_aead_backend():
        with pytest.raises(RuntimeError, match="cryptography"):
            CredentialVault(key_file, envelope_version="tmv2")

    # 3) Verify complete tmv1 -> tmv2 migration, dual-read backward compatibility, tamper failure, and rollback
    db.upsert_platform_account(
        "youtube_shorts",
        display_name="YouTube Shorts",
        connection_status="CONNECTED",
        encrypted_credentials=v1_tok,
    )
    db.upsert_platform_account(
        "tiktok",
        display_name="TikTok",
        connection_status="DISCONNECTED",
        encrypted_credentials=None,
    )

    aead_patch = patch.object(cred_mod, "_load_aead_aesgcm", return_value=_DeterministicAEADTestAdapter)
    with aead_patch:
        bkp_path = tmp_path / "vault_pre_tmv2_backup.json"
        mig_res = migrate_vault_records(db, vault, target_version="tmv2", backup_path=bkp_path)
        assert mig_res["migrated_count"] == 1
        assert mig_res["skipped_empty_count"] == 4
        assert stat.S_IMODE(bkp_path.stat().st_mode) == 0o600

        yt_after = db.get_platform_account("youtube_shorts", include_secrets=True)
        v2_tok = yt_after["encrypted_credentials"]
        assert v2_tok.startswith("tmv2:")
        assert CredentialVault.inspect_envelope_version(v2_tok) == "tmv2"
        assert vault.decrypt_dict(v2_tok) == sample_creds
        # Dual-read backward compatibility: old tmv1 token still decrypts cleanly!
        assert vault.decrypt_dict(v1_tok) == sample_creds
        # Both tmv1: and tmv2: tokens are scrubbed by redact_secrets()
        assert v2_tok not in redact_secrets(f"leaked {v2_tok}")

        # 1-bit tamper on tmv2 ciphertext/tag fails closed
        raw = bytearray(base64.urlsafe_b64decode(v2_tok[5:].encode("ascii")))
        raw[-1] ^= 0x01
        bad_v2 = "tmv2:" + base64.urlsafe_b64encode(bytes(raw)).decode("ascii")
        with pytest.raises(ValueError, match="AES-GCM tag mismatch"):
            vault.decrypt_dict(bad_v2)

        # Rollback restores exact pre-migration tmv1 envelope
        rb_res = rollback_vault_records(db, vault, backup_path=bkp_path)
        assert rb_res["restored_count"] >= 2

    yt_rolled_back = db.get_platform_account("youtube_shorts", include_secrets=True)
    assert yt_rolled_back["encrypted_credentials"] == v1_tok
    assert vault.decrypt_dict(yt_rolled_back["encrypted_credentials"]) == sample_creds
