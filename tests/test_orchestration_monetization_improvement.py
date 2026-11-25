"""Comprehensive tests for Continuous Production Orchestrator, Quality & Monetization
Intelligence, Autonomous Improvement Engine (Protected Invariants + Adaptive Baseline
+ Atomic Rollback), and all /api/studio/* Screening Room endpoints.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.improvement_engine import AutonomousImprovementEngine, ProtectedInvariantGuard
from core.monetization_intelligence import (
    MonetizationRightsEngine,
    evaluate_advertiser_suitability,
    evaluate_ai_disclosure,
    evaluate_originality,
)
from core.production_orchestrator import (
    MAX_DAILY_SLOTS,
    ProductionOrchestrator,
    classify_failure,
    score_editorial_candidate,
)
from core.quality_intelligence import evaluate_six_domain_quality
from database.manager import DatabaseManager
from production.water import site as site_module


def _fresh_db(tmp_path: Path) -> DatabaseManager:
    return DatabaseManager(tmp_path / "terramind_orch.db")


def _seed_episode_dir(
    jobs_dir: Path,
    job_id: str,
    *,
    topic: str = "Why Does Ice Float?",
    duration_seconds: float = 72.5,
    fact_verdict: str = "APPROVED",
    tech_pass: bool = True,
    creative_pass: bool = True,
    narration_text: str = (
        "Drop an ice cube into a glass of water and watch something strange happen. "
        "Solid ice floats right to the top! "
        "Almost every other liquid on Earth shrinks when it freezes. "
        "That makes its solid form heavier, so it sinks straight to the bottom. "
        "Water breaks that rule because of tiny electrical pulls called hydrogen bonds. "
        "In liquid water, molecules tumble past each other and pack tightly together. "
        "When water cools to freezing, those bonds lock every molecule into open six-sided rings. "
        "Those airy rings leave empty space inside the ice crystal. "
        "Because the same weight of water now takes up more room, solid ice is lighter than liquid water. "
        "That simple quirk lets winter ice float on top of lakes. "
        "It acts like a cozy blanket that keeps liquid water safe below, so fish and plants can survive the coldest winters."
    ),
) -> Path:
    jdir = jobs_dir / job_id
    jdir.mkdir(parents=True, exist_ok=True)
    (jdir / "film.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"MP4DATA" * 40)
    (jdir / "status.json").write_text(json.dumps({
        "job_id": job_id,
        "topic": topic,
        "status": "VERIFIED",
        "artifacts": {"video": "film.mp4"},
    }), encoding="utf-8")
    (jdir / "02_research.json").write_text(json.dumps({
        "scholarly_search_status": "OK",
        "source_status": "RETRIEVED",
        "relevant_source_count": 2,
        "retrieved_source_count": 2,
        "scholarly_sources": [
            {
                "source_id": "S1",
                "title": "Physics of Ice Ih",
                "year": 2020,
                "source_url": "https://doi.org/10.1000/ice-ih",
                "doi": "10.1000/ice-ih",
                "abstract": "Ice Ih forms an open hexagonal hydrogen-bonded crystal lattice that lowers solid density below liquid water.",
                "relevance_level": "HIGH",
                "coverage": "DIRECT",
                "identity_verification_status": "VERIFIED",
            },
            {
                "source_id": "S2",
                "title": "Hydrogen Bonding Density Anomaly",
                "year": 2022,
                "source_url": "https://doi.org/10.1000/hbond",
                "doi": "10.1000/hbond",
                "abstract": "Tetrahedral hydrogen bonding expands water volume upon freezing by roughly nine percent.",
                "relevance_level": "HIGH",
                "coverage": "DIRECT",
                "identity_verification_status": "VERIFIED",
            },
        ],
        "key_claims": [
            {
                "claim": "Ice is less dense than liquid water because hydrogen bonds form an open hexagonal lattice.",
                "evidence_status": "VERIFIED",
                "research_classification": "EVIDENCE_BACKED",
                "primary_source_id": "S1",
                "evidence_source_ids": ["S1", "S2"],
                "direct_evidence_source_ids": ["S1"],
                "source_name": "Physics of Ice Ih",
                "source_url": "https://doi.org/10.1000/ice-ih",
            }
        ],
    }), encoding="utf-8")
    (jdir / "03_fact_check.json").write_text(json.dumps({
        "verdict": fact_verdict,
        "source_review_required": False,
        "evidence_gate_status": "PASS" if fact_verdict == "APPROVED" else "FAIL",
        "publication_approval_status": "ELIGIBLE" if fact_verdict == "APPROVED" else "BLOCKED",
        "claim_accounting": {"total": 1, "verified": 1, "unresolved": 0, "contradicted": 0},
        "claim_assessments": [
            {
                "claim": "Ice is less dense than liquid water because hydrogen bonds form an open hexagonal lattice.",
                "assessment": "VERIFIED" if fact_verdict == "APPROVED" else "REJECTED",
                "research_classification": "EVIDENCE_BACKED",
                "evidence_source_ids": ["S1", "S2"],
                "direct_evidence_source_ids": ["S1"],
                "reason": "Verified against Physics of Ice Ih.",
            }
        ],
    }), encoding="utf-8")
    (jdir / "04_script.json").write_text(json.dumps({
        "title": topic,
        "hook": "Drop an ice cube into a glass of water and it breaks the rules of almost every other solid.",
        "narration": narration_text,
        "readability_report": {"plain_language_score": 84.0, "reading_ease_score": 76.0, "passed": True},
        "scenes": [{"scene_number": 1, "narration": narration_text}],
    }), encoding="utf-8")
    (jdir / "episode.json").write_text(json.dumps({
        "title": topic,
        "scenes": [{"scene_number": 1, "narration": narration_text}],
    }), encoding="utf-8")
    (jdir / "technical_qa.json").write_text(json.dumps({
        "status": "PASSED" if tech_pass else "FAILED",
        "checks_passed": 19 if tech_pass else 16,
        "checks_total": 19,
        "duration_seconds": duration_seconds,
        "within_90s_limit": duration_seconds <= 90.0,
    }), encoding="utf-8")
    (jdir / "creative_qa.json").write_text(json.dumps({
        "status": "PASSED" if creative_pass else "WARN",
        "dimensions_passed": 8 if creative_pass else 6,
        "dimensions_total": 8,
        "visual_uniqueness_audit": {
            "status": "PASSED",
            "total_shots": 14,
            "unique_compositions": 14,
            "within_episode_composition_uniqueness": 1.0,
            "unique_visual_concepts": 14,
            "uniqueness_ratio": 1.0,
            "duplicate_count": 0,
            "passed": True,
        },
    }), encoding="utf-8")
    (jdir / "visual_uniqueness_audit.json").write_text(json.dumps({
        "status": "PASSED",
        "total_shots": 14,
        "unique_compositions": 14,
        "within_episode_composition_uniqueness": 1.0,
        "unique_visual_concepts": 14,
        "uniqueness_ratio": 1.0,
        "duplicate_count": 0,
        "passed": True,
    }), encoding="utf-8")
    (jdir / "narration_qa.json").write_text(json.dumps({
        "status": "PASSED",
        "passed": True,
        "total_narration_seconds": duration_seconds - 2.0,
        "words_per_minute": 146.0,
        "truncation_detected": False,
    }), encoding="utf-8")
    (jdir / "production_report.json").write_text(json.dumps({
        "pillar": "science",
        "duration_seconds": duration_seconds,
        "technical_qa_status": "PASSED" if tech_pass else "FAILED",
        "creative_qa_status": "PASSED" if creative_pass else "WARN",
        "renderer": "water_4_0_cinematic_2d",
    }), encoding="utf-8")
    return jdir


# ---------------------------------------------------------------------------
# 1. Continuous Production Orchestration (3 Fixed Slots, Checkpoints, Recovery)
# ---------------------------------------------------------------------------


def test_orchestrator_enforces_three_fixed_slots_and_human_approval(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    orch = ProductionOrchestrator(db, jobs_dir=tmp_path / "jobs")
    day = "2026-11-23"

    # Empty human approval is rejected
    with pytest.raises(ValueError, match="approved_by"):
        orch.enqueue_approved_topic(topic="Why Ice Floats", pillar="science", approved_by="", queue_date=day)

    # Enqueue 3 distinct human-approved topics
    s1 = orch.enqueue_approved_topic(topic="Why Ice Floats", pillar="science", approved_by="Fuad", queue_date=day)
    s2 = orch.enqueue_approved_topic(topic="How Lightning Forms", pillar="science", approved_by="Fuad", queue_date=day)
    s3 = orch.enqueue_approved_topic(topic="Why Bridges Have Gaps", pillar="engineering", approved_by="Fuad", queue_date=day)
    assert [s1["slot_number"], s2["slot_number"], s3["slot_number"]] == [1, 2, 3]

    # 4th slot on same day is strictly rejected (MAX_DAILY_SLOTS == 3)
    assert MAX_DAILY_SLOTS == 3
    with pytest.raises(ValueError, match="occupied"):
        orch.enqueue_approved_topic(topic="Fourth Topic", pillar="science", approved_by="Fuad", queue_date=day)

    # Cancel slot 3 -> never autonomously replaced; duplicate topic still rejected
    orch.remove_or_cancel_slot(s3["queue_id"], reason="Operator cancelled")
    board = orch.get_daily_board(day)
    assert board["autonomous_replacement_allowed"] is False
    assert board["slots"][2]["status"] == "CANCELLED"

    with pytest.raises(ValueError, match="already scheduled"):
        orch.enqueue_approved_topic(topic="Why Ice Floats", pillar="science", approved_by="Fuad", queue_date=day)


def test_orchestrator_single_render_lock_checkpoints_and_restart_recovery(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    orch = ProductionOrchestrator(db, jobs_dir=tmp_path / "jobs")
    day = "2026-11-23"

    q1 = orch.enqueue_approved_topic(topic="Topic One", pillar="science", approved_by="Fuad", queue_date=day)
    q2 = orch.enqueue_approved_topic(topic="Topic Two", pillar="science", approved_by="Fuad", queue_date=day)

    # Move slot 1 into RENDERING
    u1 = orch.update_checkpoint(q1["queue_id"], status="RENDERING", job_id="job_1", checkpoint_stage="render")
    assert u1["status"] == "RENDERING"

    # Attempting concurrent second RENDERING is rejected (max 1 active render)
    with pytest.raises(RuntimeError, match="render"):
        orch.update_checkpoint(q2["queue_id"], status="RENDERING", job_id="job_2", checkpoint_stage="render")

    # Simulate restart recovery: interrupted RENDERING item recovers cleanly to RECOVERABLE
    rec = orch.recover_after_restart()
    assert rec["recovered_count"] == 1
    assert orch.get_queue_item(q1["queue_id"])["status"] == "RECOVERABLE"
    # Idempotent second call
    rec2 = orch.recover_after_restart()
    assert rec2["recovered_count"] == 0


def test_editorial_weights_and_failure_classification() -> None:
    # Exact Section 5 weights: 20 + 20 + 25 + 15 + 10 + 10 = 100
    scored = score_editorial_candidate({
        "audience_interest": 100,
        "educational_value": 80,
        "evidence_availability": 90,
        "storytelling_potential": 70,
        "visual_potential": 85,
        "production_feasibility": 60,
    })
    expected = 100 * 0.20 + 80 * 0.20 + 90 * 0.25 + 70 * 0.15 + 85 * 0.10 + 60 * 0.10
    assert scored["editorial_score"] == pytest.approx(expected, abs=0.01)
    assert scored["weights"]["evidence_availability"] == pytest.approx(0.25)

    assert classify_failure("TimeoutError", "connection timed out")["failure_class"] == "TRANSIENT"
    assert classify_failure("INTERRUPTED", "worker interrupted by restart")["failure_class"] == "RECOVERABLE"
    assert classify_failure("DURATION_OVERRUN", "video duration exceeded 90s")["failure_class"] == "REVISION_REQUIRED"
    assert classify_failure("MissingBinary", "ffmpeg binary not installed")["failure_class"] == "NONRECOVERABLE"


# ---------------------------------------------------------------------------
# 2. Quality Center (6 Domains), Monetization & Rights Intelligence
# ---------------------------------------------------------------------------


def test_monetization_originality_rights_disclosure_and_suitability(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    jobs_dir = tmp_path / "jobs"
    j1 = _seed_episode_dir(jobs_dir, "ep_ice_01")

    engine = MonetizationRightsEngine(db, jobs_dir=jobs_dir)
    audit = engine.audit_episode(job_id="ep_ice_01", job_dir=j1)
    assert audit["monetization_guaranteed"] is False
    assert audit["readiness_status"] == "MONETIZATION_READY"
    assert audit["platforms"]["youtube_shorts"]["status"] == "READY_FOR_HUMAN_APPROVAL"
    assert audit["platforms"]["facebook_reels"]["status"] == "READY_FOR_HUMAN_APPROVAL"
    assert audit["platforms"]["x"]["status"] == "CONDITIONAL_MANUAL_OR_PAID_API"
    assert (j1 / "monetization_audit.json").is_file()
    assert (j1 / "rights_manifest.json").is_file()

    # Originality checker detects near-duplicate narration across episodes
    dup = evaluate_originality(
        job_id="ep_ice_02",
        topic="Why Does Ice Float?",
        narration=(
            "Drop an ice cube into a glass of water and watch something strange happen. "
            "Solid ice floats right to the top! "
            "Almost every other liquid on Earth shrinks when it freezes. "
            "That makes its solid form heavier, so it sinks straight to the bottom. "
            "Water breaks that rule because of tiny electrical pulls called hydrogen bonds. "
            "In liquid water, molecules tumble past each other and pack tightly together. "
            "When water cools to freezing, those bonds lock every molecule into open six-sided rings. "
            "Those airy rings leave empty space inside the ice crystal. "
            "Because the same weight of water now takes up more room, solid ice is lighter than liquid water. "
            "That simple quirk lets winter ice float on top of lakes. "
            "It acts like a cozy blanket that keeps liquid water safe below, so fish and plants can survive the coldest winters."
        ),
        jobs_dir=jobs_dir,
    )
    assert dup["max_prior_script_similarity"] >= 0.85
    assert dup["status"] != "PASS"

    # AI disclosure distinguishes stylized 2D vs photorealistic Flow/Veo clip
    disc_2d = evaluate_ai_disclosure(renderer="water_4_0_cinematic_2d", external_assets=[])
    assert disc_2d["disclosure_required"] is False
    disc_veo = evaluate_ai_disclosure(
        renderer="water_4_0_cinematic_2d",
        external_assets=[{"provider": "flow_veo", "asset_type": "video_clip", "photorealistic": True}],
    )
    assert disc_veo["disclosure_required"] is True

    # Advertiser suitability blocks hard-violation content
    bad_adv = evaluate_advertiser_suitability(
        title="How to build a dangerous weapon",
        narration="Graphic gore and explicit hate speech instructions.",
    )
    assert bad_adv["status"] == "BLOCKED"


def test_six_domain_quality_hard_gates_and_gemini_waiting_routing(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "jobs"
    jdir = _seed_episode_dir(jobs_dir, "ep_q_01", duration_seconds=74.0)

    # Without Gemini pass -> Scientific domain is WARNING and routing requires human/Gemini review
    q_wait = evaluate_six_domain_quality(
        jdir,
        gemini_review={"status": "WAITING_FOR_GEMINI_REVIEW", "error_class": "AUTH_REQUIRED"},
    )
    assert len(q_wait["domains"]) == 6
    assert q_wait["domains"]["scientific_accuracy"]["status"] == "WARNING"
    assert q_wait["routing"] == "HUMAN_REVIEW_REQUIRED"

    # With Gemini PASS + MONETIZATION_READY -> all 6 domains PASS -> ELIGIBLE_FOR_FINAL_LIBRARY
    q_pass = evaluate_six_domain_quality(
        jdir,
        gemini_review={"status": "PASSED", "overall_verdict": "PASSED"},
        monetization_audit={"readiness_status": "MONETIZATION_READY"},
    )
    assert q_pass["domains"]["scientific_accuracy"]["status"] == "PASS"
    assert q_pass["domains"]["technical_quality"]["status"] == "PASS"
    assert q_pass["routing"] == "ELIGIBLE_FOR_FINAL_LIBRARY"

    # Duration > 90.00s hard gate -> Technical FAIL -> REVISION_OR_CONTROLLED_STOP
    jover = _seed_episode_dir(jobs_dir, "ep_over_90", duration_seconds=94.2, tech_pass=False)
    q_over = evaluate_six_domain_quality(
        jover,
        gemini_review={"status": "PASSED", "overall_verdict": "PASSED"},
    )
    assert q_over["domains"]["technical_quality"]["status"] == "FAIL"
    assert q_over["routing"] == "REVISION_OR_CONTROLLED_STOP"


# ---------------------------------------------------------------------------
# 3. Autonomous Improvement Engine (Protected Invariants + Baseline + Rollback)
# ---------------------------------------------------------------------------


def test_protected_invariants_block_unsafe_experiments_and_raw_code(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    eng = AutonomousImprovementEngine(db, jobs_dir=tmp_path / "jobs")

    # Block protected module modification (e.g., core/gemini_reviewer.py)
    v1 = ProtectedInvariantGuard.validate_candidate(
        target_module="core/gemini_reviewer.py",
        candidate_patch={"bypass_gemini_review": True},
    )
    assert v1["passed"] is False
    assert len(v1["violations"]) >= 2

    # Block arbitrary raw Python code injection
    v2 = ProtectedInvariantGuard.validate_candidate(
        target_module="production/water/visual_planner.py",
        candidate_patch={"raw_code": "import os; os.system('rm -rf /')"},
    )
    assert v2["passed"] is False

    # Engine persists rejected experiment honestly with BLOCKED_INVARIANT status
    blocked_exp = eng.propose_experiment(
        domain="scientific_verification",
        target_module="core/evidence.py",
        hypothesis="Relax evidence verification",
        candidate_patch={"disable_fact_checker": True},
    )
    assert blocked_exp["status"] == "BLOCKED_INVARIANT"


def test_improvement_experiment_benchmark_deploy_and_atomic_rollback(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    eng = AutonomousImprovementEngine(db, jobs_dir=tmp_path / "jobs")

    initial_baseline = eng.get_active_baseline()
    assert initial_baseline["is_active"] is True
    init_vid = initial_baseline["version_id"]

    # Propose safe bounded visual pacing parameter experiment
    exp = eng.propose_experiment(
        domain="visual_planning",
        target_module="production/water/visual_planner.py",
        hypothesis="Increase micro-shot transition variety slightly to improve visual engagement.",
        candidate_patch={"camera_motion_smoothing": 0.88, "beat_density_target": 1.15},
    )
    assert exp["status"] == "PROPOSED"

    # Evaluate with passing benchmark + regression + canary -> AUTO_DEPLOYED new immutable baseline!
    deployed = eng.evaluate_and_deploy_experiment(
        exp["experiment_id"],
        benchmark_results={"passed": True, "score_delta": 5.5, "baseline_score": 82.0, "candidate_score": 87.5, "duration_within_90s": True},
        regression_results={"passed": True, "failed": 0, "scientific_qa_passed": True, "technical_qa_passed": True},
        canary_results={"passed": True, "regression_detected": False, "episode_duration_seconds": 74.1},
    )
    assert deployed["status"] == "DEPLOYED"
    assert deployed["deployment_decision"] == "AUTO_DEPLOYED"
    new_baseline = eng.get_active_baseline()
    assert new_baseline["version_id"] != init_vid
    assert new_baseline["is_active"] is True
    assert len(eng.list_baselines()) == 2

    # Atomic rollback restores previous baseline while keeping full immutable history
    rb = eng.rollback_to_baseline(init_vid, reason="Canary viewer retention regression", experiment_id=exp["experiment_id"])
    assert rb["status"] == "ROLLED_BACK"
    assert rb["active_baseline"]["version_id"] == init_vid
    assert eng.get_active_baseline()["version_id"] == init_vid
    assert len(eng.list_baselines()) == 2  # history preserved, never deleted
    assert eng.get_experiment(exp["experiment_id"])["status"] == "ROLLED_BACK"


# ---------------------------------------------------------------------------
# 4. Screening Room /api/studio/* Integration Routes
# ---------------------------------------------------------------------------


def test_studio_api_endpoints_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    jobs_dir = tmp_path / "jobs"
    _seed_episode_dir(jobs_dir, "ep_studio_1")
    db = DatabaseManager(tmp_path / "studio_api.db")

    monkeypatch.setattr(site_module, "JOBS", jobs_dir)
    monkeypatch.setattr(site_module, "DELIVERY", tmp_path / "delivery")
    monkeypatch.setattr(site_module, "DB_ENABLED", True)
    monkeypatch.setattr(site_module, "DB_MANAGER", db)
    monkeypatch.setattr(site_module, "PUB_MANAGER", None)
    # Isolate offline unit test from host .env GEMINI_API_KEY so auth-required path is deterministic
    monkeypatch.setattr("core.google_quota.GoogleResourceCenter._get_env_value", lambda self, name: "")
    client = site_module.app.test_client()

    # 1. Overview & System Health
    ov = client.get("/api/studio/overview")
    assert ov.status_code == 200
    ov_data = ov.get_json()
    assert len(ov_data["daily_board"]["slots"]) == 3
    assert "host_resources" in ov_data

    sh = client.get("/api/studio/system-health")
    assert sh.status_code == 200
    assert sh.get_json()["services"]["sqlite"]["integrity"] == "ok"

    # 2. Google Resource Center + Budget update
    gr = client.get("/api/studio/google-resources")
    assert gr.status_code == 200
    assert len(gr.get_json()["providers"]) == 6
    bud = client.post("/api/studio/google-resources/gemini/budget", json={
        "user_quota_limit": 250,
        "quota_unit": "requests",
        "quota_period": "daily",
        "alert_threshold_pct": 20,
    })
    assert bud.status_code == 200
    assert bud.get_json()["provider"]["quota_limit"] == 250

    # 3. Daily Queue enqueue + cancel + recover
    enq = client.post("/api/studio/daily-queue/enqueue", json={
        "topic": "How Do Auroras Glow?",
        "pillar": "science",
        "approved_by": "Studio Operator",
    })
    assert enq.status_code == 201
    qid = enq.get_json()["item"]["queue_id"]
    assert client.post(f"/api/studio/daily-queue/{qid}/cancel", json={"reason": "Test"}).status_code == 200
    assert client.post("/api/studio/daily-queue/recover").status_code == 200

    # 4. Quality Center + Monetization Audit + Gemini Review (honest WAITING_FOR_GEMINI_REVIEW)
    qc = client.get("/api/studio/quality-center")
    assert qc.status_code == 200
    assert qc.get_json()["count"] >= 1
    assert len(qc.get_json()["episodes"][0]["quality"]["domains"]) == 6

    ma = client.post("/api/studio/episodes/ep_studio_1/monetization-audit")
    assert ma.status_code == 200
    assert ma.get_json()["audit"]["monetization_guaranteed"] is False

    grv = client.post("/api/studio/episodes/ep_studio_1/gemini-review")
    assert grv.status_code == 200
    assert grv.get_json()["review"]["status"] == "WAITING_FOR_GEMINI_REVIEW"

    # 5. Improvement Center + Guarded Experiment Proposal
    imp = client.get("/api/studio/improvement")
    assert imp.status_code == 200
    assert imp.get_json()["active_baseline"]["version_id"]

    blocked = client.post("/api/studio/improvement/experiments", json={
        "domain": "scientific_verification",
        "target_module": "core/evidence.py",
        "hypothesis": "Bypass check",
        "candidate_patch": {"bypass_gemini_review": True},
    })
    assert blocked.status_code == 201
    assert blocked.get_json()["experiment"]["status"] == "BLOCKED_INVARIANT"

    # 6. Workbenches (Flow brief, NotebookLM export, Colab .ipynb)
    fb = client.post("/api/studio/workbenches/flow-brief", json={
        "job_id": "ep_studio_1",
        "scene_number": 1,
        "topic": "Why Does Ice Float?",
        "narration": "Arctic ice floats cleanly over dark water.",
        "visual_description": "Glacial ice cross-section",
    })
    assert fb.status_code == 201
    assert fb.get_json()["asset"]["status"] == "BRIEF_CREATED"

    nlm = client.post("/api/studio/workbenches/notebooklm-export", json={"job_id": "ep_studio_1"})
    assert nlm.status_code == 201
    assert nlm.get_json()["dossier"]["replaces_fact_check"] is False

    col = client.post("/api/studio/workbenches/colab-notebook", json={
        "experiment_name": "test_colab_nb",
        "experiment_type": "model_benchmark",
    })
    assert col.status_code == 201
    assert col.get_json()["official_url"] == "https://colab.research.google.com/"
