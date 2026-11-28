"""Phase 3 M7 — Final System Audit, Six-Pillar Routing, Security, Backup & Release Validation."""
from __future__ import annotations

import hashlib
import hmac
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from core.approval_integrity import FORBIDDEN_AUTOMATED_REVIEWERS, is_valid_human_reviewer
from core.checkpoint_store import CheckpointStore
from core.provider_manager import redact_secrets
from database import DatabaseManager
from production.water import site
from production.water.semantic.analyzer import analyze_episode_semantics
from production.water.semantic.asset_registry import get_default_registry
from production.water.semantic.planner import plan_segment_scene
from production.water.semantic.semantic_qa import evaluate_segment_semantic_qa
from publishing import credentials as cred_mod
from publishing.credentials import CredentialVault, migrate_vault_records, rollback_vault_records
from publishing.manager import PublishingManager

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_m7_1_architecture_six_pillars_and_startup_loopback_contract():
    settings = json.loads((REPO_ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    assert settings["content_pillars"] == [
        "science",
        "history",
        "space",
        "psychology",
        "phenomena",
        "story",
    ]
    team = json.loads((REPO_ROOT / "config" / "agent_team.json").read_text(encoding="utf-8"))
    assert team["director"]["id"] == "00"
    assert len(team["agents"]) == 11

    start_sh = (REPO_ROOT / "scripts" / "start_screening_room.sh").read_text(encoding="utf-8")
    assert 'HOST="${HOST:-127.0.0.1}"' in start_sh
    assert site.DEFAULT_BIND_HOST == "127.0.0.1"

    reg = get_default_registry()
    assert len(reg.all_assets()) == 24


def test_m7_3_six_pillar_semantic_routing_and_human_review_never_auto_approves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    reg = get_default_registry()
    pillar_samples = {
        "science": (
            "How Do Ocean Currents Regulate Earth's Climate?",
            "Warm surface ocean water evaporates and winds transport thermal moisture across the watershed.",
        ),
        "history": (
            "How Did Ancient Roman Engineers Survey Stone Bridges?",
            "Ancient Roman builders surveyed stone arches across deep river valleys.",
        ),
        "space": (
            "How Do Satellites Stay in Orbit Without Falling?",
            "An orbiting satellite balances forward orbital velocity against Earth's inward gravity.",
        ),
        "psychology": (
            "How Does Working Memory Filter Distractions in the Human Brain?",
            "Prefrontal cortex neural circuits selectively filter sensory distractions to focus working memory.",
        ),
        "phenomena": (
            "How Do Ice Crystals in High Clouds Create Solar Halos?",
            "High-altitude hexagonal ice crystals refract sunlight rays into a glowing atmospheric solar halo.",
        ),
        "story": (
            "The Lighthouse Keeper's Lantern (Folklore)",
            "Coastal villagers remembered how the old lantern glowed through thick harbor fog.",
        ),
    }

    for pillar, (topic, narration) in pillar_samples.items():
        plan = analyze_episode_semantics({
            "topic": topic,
            "pillar": pillar,
            "scenes": [{"scene_number": 1, "narration": narration, "duration_estimate_seconds": 4.0}],
        })
        seg, sg = plan_segment_scene(plan.segments[0], registry=reg)
        res = evaluate_segment_semantic_qa(seg, sg, registry=reg, verify_pixels=True, episode_domain=plan.inferred_domain)
        blocking = [d for d in res.defects if d.severity == "blocking"]
        assert len(blocking) == 0, f"Pillar {pillar} had blocking semantic defects: {blocking}"

    # Verify NEEDS_HUMAN_REVIEW warning never auto-approves an episode
    db = DatabaseManager(tmp_path / "m7_gate.db")
    jobs_dir = tmp_path / "jobs"
    jdir = jobs_dir / "20261128T000000Z_needs-human-review-check"
    jdir.mkdir(parents=True)
    (jdir / "film.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42fake_video_bytes")
    (jdir / "status.json").write_text(
        json.dumps({"job_id": jdir.name, "status": "VERIFIED", "topic": "Test", "pillar": "history", "stages": []}),
        encoding="utf-8",
    )
    (jdir / "creative_qa.json").write_text(
        json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8}),
        encoding="utf-8",
    )
    (jdir / "technical_qa.json").write_text(
        json.dumps({"status": "PASSED", "checks_passed": 23, "checks_total": 23}),
        encoding="utf-8",
    )
    (jdir / "production_report.json").write_text(json.dumps({"status": "PASSED"}), encoding="utf-8")
    (jdir / "semantic_qa.json").write_text(
        json.dumps({
            "status": "NEEDS_HUMAN_REVIEW",
            "overall_score_out_of_5": 4.84,
            "human_review_required": True,
            "blocking_defect_count": 0,
        }),
        encoding="utf-8",
    )

    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "_db", lambda: db)
    client = site.app.test_client()
    rev = client.get(f"/api/episodes/{jdir.name}/review").get_json()
    assert rev["semantic_qa"]["status"] == "NEEDS_HUMAN_REVIEW"
    assert rev["approval"]["creative_review_approved"] is False
    assert rev["approval"]["publication_approved"] is False
    assert rev["approval"]["auto_publish_allowed"] is False


def test_m7_4_security_approval_redaction_auth_containment_and_vault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    assert PublishingManager.AUTO_PUBLISH_ALLOWED is False
    for forbidden in ("Scriptwriter", "FactChecker", "CreativeDirector", "Gemini", "ollama", "bot"):
        assert forbidden.lower() in FORBIDDEN_AUTOMATED_REVIEWERS
        assert is_valid_human_reviewer(forbidden) is False
    assert is_valid_human_reviewer("Fuad Yahya") is True

    leaked = (
        "url=https://api.example/v1?access_token=ya29.secret_tok_123456 "
        "vault1=tmv1:YWJjZGVmZ2hpamtsbW5vcHFyc3R1dnd4 "
        "vault2=tmv2:MTIzNDU2Nzg5MGFiY2RlZmdoaWprbG1u "
        "key=AIzaSyA12345678901234567890123456789012"
    )
    scrubbed = redact_secrets(leaked)
    assert "ya29.secret_tok_123456" not in scrubbed
    assert "tmv1:YWJjZGVm" not in scrubbed
    assert "tmv2:MTIzNDU2" not in scrubbed
    assert "AIzaSyA12345" not in scrubbed

    monkeypatch.setattr(site, "JOBS", tmp_path / "jobs")
    (tmp_path / "jobs").mkdir()
    assert site._safe_job_dir("../etc/passwd") is None
    assert site._safe_job_dir("..\\secret") is None

    monkeypatch.setenv("TERRAMIND_API_TOKEN", "m7_test_token_987654321")
    client = site.app.test_client()
    assert client.post("/api/episodes/recover-restart").status_code == 401
    assert (
        client.post(
            "/api/episodes/recover-restart",
            headers={"Authorization": "Bearer m7_test_token_987654321"},
        ).status_code
        == 200
    )

    db = DatabaseManager(tmp_path / "vault_m7.db")
    key_file = tmp_path / "vault.key"
    vault = CredentialVault(key_file)
    blob1 = vault.encrypt_dict({"access_token": "tok_m7", "refresh_token": "ref_m7"})
    assert blob1.startswith("tmv1:")
    db.upsert_platform_account(
        "youtube_shorts",
        display_name="YouTube Shorts",
        connection_status="CONNECTED",
        encrypted_credentials=blob1,
    )

    class _SimAESGCM:
        def __init__(self, key: bytes):
            self._key = key

        def encrypt(self, nonce: bytes, data: bytes, associated_data: bytes | None) -> bytes:
            ks = CredentialVault._keystream(self._key, nonce + b"\x00\x00\x00\x00", len(data))
            ct = bytes(a ^ b for a, b in zip(data, ks))
            tag = hmac.new(self._key, (associated_data or b"") + nonce + ct, hashlib.sha256).digest()[:16]
            return ct + tag

        def decrypt(self, nonce: bytes, data: bytes, associated_data: bytes | None) -> bytes:
            ct, tag = data[:-16], data[-16:]
            exp = hmac.new(self._key, (associated_data or b"") + nonce + ct, hashlib.sha256).digest()[:16]
            if not hmac.compare_digest(tag, exp):
                raise ValueError("AESGCM tag mismatch")
            ks = CredentialVault._keystream(self._key, nonce + b"\x00\x00\x00\x00", len(ct))
            return bytes(a ^ b for a, b in zip(ct, ks))

    bkp_path = tmp_path / "vault_m7_backup.json"
    with patch.object(cred_mod, "_load_aead_aesgcm", return_value=_SimAESGCM):
        mig = migrate_vault_records(db, vault, target_version="tmv2", backup_path=bkp_path)
        assert mig["migrated_count"] == 1
        acct_v2 = db.get_platform_account("youtube_shorts", include_secrets=True)
        assert acct_v2["encrypted_credentials"].startswith("tmv2:")
        assert vault.decrypt_dict(acct_v2["encrypted_credentials"])["access_token"] == "tok_m7"
        assert vault.decrypt_dict(blob1)["access_token"] == "tok_m7"

        rb = rollback_vault_records(db, vault, backup_path=bkp_path)
        assert rb["restored_count"] >= 1
        acct_rb = db.get_platform_account("youtube_shorts", include_secrets=True)
        assert acct_rb["encrypted_credentials"].startswith("tmv1:")


def test_m7_5_isolated_backup_checkpoint_and_restart_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db_path = tmp_path / "ops.db"
    db = DatabaseManager(db_path)
    bk_path = db.backup(tmp_path / "backups" / "ops_backup.db")
    assert bk_path.is_file()
    assert (bk_path.stat().st_mode & 0o777) == 0o600

    bundle = Path("/home/fuadyahya/terramind_recovery/terramind-phase3-baseline-20261127T053829Z.bundle")
    if bundle.is_file():
        proc = subprocess.run(
            ["git", "bundle", "verify", str(bundle)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0

    jdir = tmp_path / "jobs" / "20261128T010101Z_interrupted-restart"
    jdir.mkdir(parents=True)
    art = jdir / "02_research.json"
    art.write_text(json.dumps({"sources": ["doi:10.1000/test"]}), encoding="utf-8")
    cp = CheckpointStore(db_path)
    cp.save_checkpoint(
        job_id=jdir.name,
        stage_id="research",
        agent_name="Researcher",
        status="PASSED",
        output_artifact_path=str(art),
    )
    art.write_text("{corrupted_json", encoding="utf-8")
    integ = cp.verify_checkpoint_integrity(jdir.name)
    assert integ["integrity_ok"] is False

    (jdir / "job.lock").write_text(json.dumps({"pid": 99999999, "job_id": jdir.name}), encoding="utf-8")
    (jdir / "status.json").write_text(
        json.dumps({
            "job_id": jdir.name,
            "topic": "Interrupted Test",
            "pillar": "science",
            "status": "RUNNING",
            "current_stage": "render",
            "stages": [{"key": k, "label": l, "state": ("RUNNING" if k == "render" else "PASSED")} for k, l in site.STAGE_PLAN],
        }),
        encoding="utf-8",
    )
    monkeypatch.delenv("TERRAMIND_API_TOKEN", raising=False)
    monkeypatch.setattr(site, "JOBS", tmp_path / "jobs")
    monkeypatch.setattr(site, "_db", lambda: db)
    client = site.app.test_client()
    rec = client.post("/api/episodes/recover-restart").get_json()
    assert rec["recovered_disk_count"] >= 1
    assert not (jdir / "job.lock").exists()
    st_after = json.loads((jdir / "status.json").read_text(encoding="utf-8"))
    assert st_after["status"] == "FAILED"
    assert st_after["error"]["type"] == "InterruptedByRestart"
