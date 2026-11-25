"""Comprehensive tests for Google AI Ecosystem, Quota & Reset Monitor, and Gemini Scientific Review.

Covers all 12 required Google quota / reset / auth / billing scenarios from Section 12,
notification persistence across service restart, capability-aware fallback, independent
Gemini scientific review fail-closed invariants, and all 5 Google workbenches
(AI Studio Model Evaluation Lab, Visual Provider Router & Flow Workbench, NotebookLM
Workbench, Jules REST Client guardrails, and Colab Workbench).
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from core.gemini_reviewer import GeminiScientificReviewer, compute_claims_hash
from core.google_quota import (
    GOOGLE_PROVIDER_CATALOG,
    GoogleResourceCenter,
    format_reset_display,
    read_local_host_resources,
)
from database.manager import DatabaseManager
from integrations.google_workflows import (
    ColabWorkbench,
    FlowAssetWorkbench,
    JulesClient,
    ModelEvaluationLab,
    NotebookLMWorkbench,
    VisualProviderRouter,
)


def _fresh_db(tmp_path: Path) -> DatabaseManager:
    return DatabaseManager(tmp_path / "terramind_test.db")


class _StubGeminiClient:
    """Deterministic test double implementing GeminiClient's public interface."""

    def __init__(self, responses: list[Any], *, model: str = "gemini-2.5-flash", configured: bool = True) -> None:
        self._responses = list(responses)
        self.model = model
        self._configured = configured
        self.last_tokens_used = 120
        self.calls: list[dict[str, Any]] = []

    def is_configured(self) -> bool:
        return self._configured

    def chat_json(self, system_prompt: str, payload: dict[str, Any]) -> str:
        self.calls.append({"system_prompt": system_prompt, "payload": payload})
        if not self._responses:
            raise RuntimeError("No more stub responses configured")
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


# ---------------------------------------------------------------------------
# 1. Google Resource Center & All 12 Quota / Reset / Auth / Billing Scenarios
# ---------------------------------------------------------------------------


def test_google_registry_lists_all_six_providers_honestly(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    rc = GoogleResourceCenter(db)
    providers = rc.list_providers()
    ids = {p["provider_id"] for p in providers}
    assert ids == {"gemini", "ai_studio", "flow_veo", "notebooklm", "jules", "colab"}
    assert len(GOOGLE_PROVIDER_CATALOG) == 6
    # Never fabricates credits or reset timestamps when unknown
    for p in providers:
        assert p["reset"]["reset_known"] is False
        assert p["reset"]["reset_at_local"] == "Reset time unavailable from provider."
        assert p["remaining_quota"] is None


def test_quota_scenario_01_available_and_02_nearly_exhausted_and_03_exhausted(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    rc = GoogleResourceCenter(db)
    future_reset = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()

    # Scenario 1: Provider available (50/100 used -> 50% remaining > 20% alert threshold)
    rc.configure_budget(
        "gemini",
        user_quota_limit=100,
        quota_unit="requests",
        quota_period="daily",
        reset_at_utc=future_reset,
        reset_is_estimate=False,
        alert_threshold_pct=20.0,
    )
    p1 = rc.record_usage("gemini", requests_delta=50)
    assert p1["quota_state"] == "AVAILABLE"
    assert p1["remaining_quota"] == pytest.approx(50.0)
    assert p1["reset"]["seconds_until_reset"] is not None
    assert p1["reset"]["seconds_until_reset"] > 0

    # Scenario 2: Quota nearly exhausted (85/100 used -> 15% remaining <= 20% -> LIMITED + QUOTA_LOW)
    p2 = rc.record_usage("gemini", requests_delta=35, affected_jobs=["job_low_1"])
    assert p2["quota_state"] == "LIMITED"
    assert p2["remaining_quota"] == pytest.approx(15.0)
    notifs = rc.list_notifications(provider_id="gemini")
    assert any(n["notification_type"] == "QUOTA_LOW" for n in notifs)

    # Scenario 3: Quota exhausted (100/100 used -> 0% remaining -> EXHAUSTED + QUOTA_EXHAUSTED)
    p3 = rc.record_usage("gemini", requests_delta=15, affected_jobs=["job_ex_1"])
    assert p3["quota_state"] == "EXHAUSTED"
    assert p3["remaining_quota"] == pytest.approx(0.0)
    notifs_ex = rc.list_notifications(provider_id="gemini")
    assert any(n["notification_type"] == "QUOTA_EXHAUSTED" for n in notifs_ex)


def test_quota_scenarios_04_05_06_reset_known_unknown_and_expired(tmp_path: Path) -> None:
    now = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)

    # Scenario 4: Reset timestamp known -> formatted in Asia/Jakarta with monotonic countdown
    future_iso = (now + timedelta(hours=2, minutes=15)).isoformat()
    disp_known = format_reset_display(future_iso, tz_name="Asia/Jakarta", reset_is_estimate=False, now_utc=now)
    assert disp_known["reset_known"] is True
    assert disp_known["reset_expired"] is False
    assert disp_known["seconds_until_reset"] == 2 * 3600 + 15 * 60
    assert "WIB" in disp_known["reset_at_local"] or "+07" in disp_known["reset_at_local"] or "19:15" in disp_known["reset_at_local"]
    assert "2h 15m" in disp_known["human_countdown"]

    # Scenario 5: Reset timestamp unknown -> exact honest text, never fabricated
    disp_unknown = format_reset_display(None, tz_name="Asia/Jakarta", now_utc=now)
    assert disp_unknown["reset_known"] is False
    assert disp_unknown["reset_at_local"] == "Reset time unavailable from provider."
    assert disp_unknown["seconds_until_reset"] is None

    # Scenario 6: Reset timestamp expired while provider was EXHAUSTED -> RESET_PENDING
    db = _fresh_db(tmp_path)
    rc = GoogleResourceCenter(db)
    past_iso = (now - timedelta(minutes=5)).isoformat()
    rc.configure_budget("gemini", user_quota_limit=10, reset_at_utc=past_iso, reset_is_estimate=False)
    rc.record_usage("gemini", requests_delta=10)
    p_expired = rc.get_provider("gemini", now_utc=now)
    assert p_expired["quota_state"] == "RESET_PENDING"
    assert p_expired["reset"]["reset_expired"] is True


def test_quota_scenario_07_restored_and_persistence_across_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "persist.db"
    db1 = DatabaseManager(db_path)
    rc1 = GoogleResourceCenter(db1)
    rc1.configure_budget("gemini", user_quota_limit=5)
    rc1.record_usage("gemini", requests_delta=5, affected_jobs=["job_a"])
    assert rc1.get_provider("gemini")["quota_state"] == "EXHAUSTED"

    # Simulate process restart: new DatabaseManager & GoogleResourceCenter pointing at same SQLite file
    db2 = DatabaseManager(db_path)
    rc2 = GoogleResourceCenter(db2)
    persisted = rc2.list_notifications(provider_id="gemini")
    assert any(n["notification_type"] == "QUOTA_EXHAUSTED" for n in persisted)

    # Restore via provider-reported remaining > 0 -> resolves exhaustion and emits QUOTA_RESTORED
    restored = rc2.record_usage(
        "gemini",
        requests_delta=0,
        provider_reported_remaining=100,
        provider_reported_limit=100,
        quota_source="OFFICIAL_RATE_LIMIT_HEADERS",
    )
    assert restored["quota_state"] == "AVAILABLE"
    after = rc2.list_notifications(provider_id="gemini", include_resolved=False)
    assert any(n["notification_type"] == "QUOTA_RESTORED" for n in after)
    assert not any(n["notification_type"] == "QUOTA_EXHAUSTED" for n in after)


def test_quota_scenarios_08_09_10_11_12_http_errors_and_provider_override(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    rc = GoogleResourceCenter(db)

    # Scenario 8: API rate-limited (HTTP 429) -> EXHAUSTED + Retry-After reset timestamp
    p429 = rc.record_error_status("gemini", http_code=429, error_message="RESOURCE_EXHAUSTED", retry_after_seconds=90)
    assert p429["quota_state"] == "EXHAUSTED"
    assert p429["reset"]["reset_known"] is True
    assert p429["reset"]["seconds_until_reset"] is not None

    # Scenario 9: Authentication expired (HTTP 401/403) -> AUTH_REQUIRED, NEVER EXHAUSTED!
    p401 = rc.record_error_status("gemini", http_code=401, error_message="API key invalid")
    assert p401["quota_state"] == "AUTH_REQUIRED"
    assert p401["quota_state"] != "EXHAUSTED"
    notifs401 = rc.list_notifications(provider_id="gemini")
    assert any(n["notification_type"] == "AUTH_EXPIRED" for n in notifs401)

    # Scenario 10: Billing unavailable (HTTP 402) -> BILLING_REQUIRED, never auto-activates paid billing
    p402 = rc.record_error_status("flow_veo", http_code=402, error_message="Billing required for Veo API")
    assert p402["quota_state"] == "BILLING_REQUIRED"
    assert p402["budget_config"]["paid_api_authorized"] is False

    # Scenario 11: Provider service unavailable (HTTP 503) -> DEGRADED
    p503 = rc.record_error_status("jules", http_code=503, error_message="Service Unavailable")
    assert p503["quota_state"] == "DEGRADED"

    # Scenario 12: Locally estimated usage differs from provider-reported remaining -> provider wins cleanly
    rc.configure_budget("ai_studio", user_quota_limit=100)
    rc.record_usage("ai_studio", requests_delta=90)  # local says 10 remaining (LIMITED)
    assert rc.get_provider("ai_studio")["quota_state"] == "LIMITED"
    p_override = rc.record_usage(
        "ai_studio",
        requests_delta=1,
        provider_reported_remaining=75,
        provider_reported_limit=100,
        quota_source="OFFICIAL_RATE_LIMIT_HEADERS",
    )
    assert p_override["quota_state"] == "AVAILABLE"
    assert p_override["remaining_quota"] == pytest.approx(75.0)
    assert p_override["quota_source"] == "OFFICIAL_RATE_LIMIT_HEADERS"


def test_capability_aware_fallback_and_host_resources(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    rc = GoogleResourceCenter(db)

    # Gemini scientific review NEVER allows silent bypass
    fb_gemini = rc.evaluate_fallback("gemini")
    assert fb_gemini["action"] == "PAUSE_WAITING_FOR_GEMINI_REVIEW"
    assert fb_gemini["bypass_allowed"] is False

    # Non-critical providers fall back cleanly to local capabilities
    assert rc.evaluate_fallback("flow_veo")["action"] == "FALLBACK_WATER_4_0"
    assert rc.evaluate_fallback("notebooklm")["action"] == "FALLBACK_LOCAL_RESEARCHER"
    assert rc.evaluate_fallback("jules")["action"] == "FALLBACK_LOCAL_TESTS"
    assert rc.evaluate_fallback("colab")["action"] == "DEFER_OR_LOCAL_CPU"

    host = read_local_host_resources(tmp_path)
    assert host["cpu_cores"] >= 1
    assert host["disk_free_gb"] > 0


# ---------------------------------------------------------------------------
# 2. Independent Gemini Scientific Review Gate
# ---------------------------------------------------------------------------


def _sample_research(claim_status: str = "VERIFIED") -> dict[str, Any]:
    return {
        "scholarly_sources": [
            {
                "source_id": "S1",
                "title": "Thermal Properties of Ice Ih",
                "year": 2021,
                "source_url": "https://doi.org/10.1000/ice-ih",
                "doi": "10.1000/ice-ih",
                "abstract": "Ice Ih forms an open hexagonal hydrogen-bonded lattice with lower density than liquid water.",
            }
        ],
        "key_claims": [
            {
                "claim_id": "clm_01",
                "claim": "Ice is less dense than liquid water due to its open hexagonal hydrogen-bonded crystal lattice.",
                "evidence_status": claim_status,
                "primary_source_id": "S1",
                "source_name": "Thermal Properties of Ice Ih",
                "source_url": "https://doi.org/10.1000/ice-ih",
            }
        ],
    }


def test_gemini_review_fails_closed_when_unauthenticated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    db = _fresh_db(tmp_path)
    reviewer = GeminiScientificReviewer(db)
    job_dir = tmp_path / "job_no_key"
    job_dir.mkdir()

    res = reviewer.review_job(
        job_id="job_no_key",
        topic="Why Does Ice Float?",
        research=_sample_research(),
        narration="Ice floats because its crystal lattice takes up more space than liquid water.",
        job_dir=job_dir,
    )
    assert res["status"] == "WAITING_FOR_GEMINI_REVIEW"
    assert res["error_class"] == "AUTH_REQUIRED"
    assert (job_dir / "gemini_scientific_review.json").is_file()


def test_gemini_review_passes_and_caches_until_claims_change(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    payload = json.dumps({
        "overall_verdict": "PASSED",
        "summary": "Claim accurately matches ice Ih crystal thermodynamics.",
        "claims_reviewed": [
            {
                "claim_id": "clm_01",
                "claim_text": "Ice is less dense than liquid water due to its open hexagonal hydrogen-bonded crystal lattice.",
                "verdict": "SUPPORTED",
                "rationale": "Matches supplied source S1 and physical chemistry.",
                "evidence_refs": ["S1"],
                "recommended_fix": "",
            }
        ],
    })
    stub = _StubGeminiClient([payload, payload])
    reviewer = GeminiScientificReviewer(db, gemini_client=stub)

    r1 = reviewer.review_job(
        job_id="job_pass",
        topic="Why Does Ice Float?",
        research=_sample_research("VERIFIED"),
        narration="Ice floats because hydrogen bonds form an open lattice.",
    )
    assert r1["status"] == "PASSED"
    assert len(stub.calls) == 1

    # Identical claims/narration -> reuses verified review without extra API call
    r2 = reviewer.review_job(
        job_id="job_pass",
        topic="Why Does Ice Float?",
        research=_sample_research("VERIFIED"),
        narration="Ice floats because hydrogen bonds form an open lattice.",
    )
    assert r2["review_id"] == r1["review_id"]
    assert len(stub.calls) == 1

    # Materially changed narration -> claims_hash changes -> triggers mandatory re-review!
    r3 = reviewer.review_job(
        job_id="job_pass",
        topic="Why Does Ice Float?",
        research=_sample_research("VERIFIED"),
        narration="Ice floats because trapped air bubbles lift every ice cube.",
    )
    assert r3["claims_hash"] != r1["claims_hash"]
    assert len(stub.calls) == 2


def test_gemini_review_blocks_promoting_unresolved_claim_and_fails_contradictions(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)

    # Case A: Gemini tries to mark a locally UNRESOLVED (unsourced) claim as SUPPORTED -> guard MUST block promotion!
    unresolved_research = {
        "scholarly_sources": [],
        "key_claims": [
            {
                "claim_id": "clm_01",
                "claim": "Ice is less dense than liquid water due to its open hexagonal hydrogen-bonded crystal lattice.",
                "evidence_status": "UNRESOLVED",
            }
        ],
    }
    promo_payload = json.dumps({
        "overall_verdict": "PASSED",
        "summary": "Attempting to approve unresolved claim.",
        "claims_reviewed": [
            {
                "claim_id": "clm_01",
                "claim_text": "Ice is less dense than liquid water due to its open hexagonal hydrogen-bonded crystal lattice.",
                "verdict": "SUPPORTED",
                "rationale": "Looks fine.",
                "evidence_refs": [],
                "recommended_fix": "",
            }
        ],
    })
    reviewer_a = GeminiScientificReviewer(db, gemini_client=_StubGeminiClient([promo_payload]))
    res_a = reviewer_a.review_job(
        job_id="job_unresolved",
        topic="Why Does Ice Float?",
        research=unresolved_research,
        narration="Ice floats.",
    )
    assert res_a["status"] != "PASSED"
    assert res_a["claims_reviewed"][0]["verdict"] == "UNSUPPORTED"

    # Case B: Contradicted claim -> FAILED
    contra_payload = json.dumps({
        "overall_verdict": "FAILED",
        "summary": "Inverted density claim.",
        "claims_reviewed": [
            {
                "claim_id": "clm_01",
                "claim_text": "Ice is denser than liquid water.",
                "verdict": "CONTRADICTED",
                "rationale": "Directly contradicts established thermodynamics.",
                "evidence_refs": ["S1"],
                "recommended_fix": "State that ice is less dense than liquid water.",
            }
        ],
    })
    reviewer_b = GeminiScientificReviewer(db, gemini_client=_StubGeminiClient([contra_payload]))
    res_b = reviewer_b.review_job(
        job_id="job_contra",
        topic="Why Does Ice Float?",
        research=_sample_research("VERIFIED"),
        narration="Ice is denser than water.",
    )
    assert res_b["status"] == "FAILED"


def test_gemini_review_handles_quota_429_and_transient_retry(tmp_path: Path) -> None:
    db = _fresh_db(tmp_path)
    rc = GoogleResourceCenter(db)

    # HTTP 429 -> WAITING_FOR_GEMINI_REVIEW + Resource Center marked EXHAUSTED
    stub_429 = _StubGeminiClient([RuntimeError("HTTP 429 RESOURCE_EXHAUSTED quota limit")])
    reviewer_429 = GeminiScientificReviewer(db, resource_center=rc, gemini_client=stub_429)
    res_429 = reviewer_429.review_job(
        job_id="job_429",
        topic="Why Does Ice Float?",
        research=_sample_research("VERIFIED"),
        narration="Ice floats.",
    )
    assert res_429["status"] == "WAITING_FOR_GEMINI_REVIEW"
    assert res_429["error_class"] == "QUOTA_EXHAUSTED"
    assert rc.get_provider("gemini")["quota_state"] == "EXHAUSTED"

    # Transient timeout followed by valid JSON -> bounded retry succeeds
    pass_json = json.dumps({
        "overall_verdict": "PASSED",
        "summary": "Verified after retry.",
        "claims_reviewed": [
            {
                "claim_id": "clm_01",
                "claim_text": "Ice is less dense than liquid water due to its open hexagonal hydrogen-bonded crystal lattice.",
                "verdict": "SUPPORTED",
                "rationale": "Supported by S1.",
                "evidence_refs": ["S1"],
                "recommended_fix": "",
            }
        ],
    })
    stub_retry = _StubGeminiClient([TimeoutError("network timeout"), pass_json])
    reviewer_retry = GeminiScientificReviewer(db, resource_center=rc, gemini_client=stub_retry, max_transient_retries=2)
    res_retry = reviewer_retry.review_job(
        job_id="job_retry",
        topic="Why Does Ice Float?",
        research=_sample_research("VERIFIED"),
        narration="Ice floats.",
    )
    assert res_retry["status"] == "PASSED"
    assert len(stub_retry.calls) == 2


# ---------------------------------------------------------------------------
# 3. Google Workbenches (AI Studio, Flow/Veo, NotebookLM, Jules, Colab)
# ---------------------------------------------------------------------------


def test_model_evaluation_lab_and_paid_billing_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    db = _fresh_db(tmp_path)
    lab = ModelEvaluationLab(db)

    # Without key, Gemini eval honestly returns AUTH_REQUIRED
    blocked = lab.run_evaluation(provider="gemini", model="gemini-2.5-flash")
    assert blocked["status"] == "AUTH_REQUIRED"

    # With stub client implementing chat_json, evaluation completes and persists to DB
    class _StubEvalLLM:
        last_tokens_used = 42

        def chat_json(self, system_prompt: str, payload: dict[str, Any]) -> str:
            t = str(payload.get("task") or "").lower()
            if "mirage" in t or "downward" in t or "refract" in t or "direction" in t:
                return json.dumps({"verdict": "CONTRADICTED", "bend_direction": "upward", "valid": True})
            return json.dumps({"verdict": "SUPPORTED", "valid": True, "score": 90})

    ok = lab.run_evaluation(provider="ollama", model="qwen2.5:3b", llm_client=_StubEvalLLM())
    assert ok["status"] == "COMPLETED"
    assert ok["structured_reliability"] == pytest.approx(100.0)
    assert len(lab.list_runs()) >= 1


def test_visual_provider_router_and_flow_workbench_ffprobe_import(tmp_path: Path) -> None:
    # Router prioritizes scientific clarity over spectacle
    r_diag = VisualProviderRouter.route_scene(
        {"scene_number": 2, "title": "Cross-section diagram", "visual_description": "Cutaway labeled diagram showing light ray angle"}
    )
    assert r_diag["selected_provider"] == "water_4_0"

    r_cin_free = VisualProviderRouter.route_scene(
        {"scene_number": 1, "title": "Atmospheric establishing", "visual_description": "Cinematic aerial sweep across Arctic ocean horizon"},
        flow_available=False,
    )
    assert r_cin_free["selected_provider"] == "water_4_0"
    assert r_cin_free["optional_upgrade"] == "flow_veo_workbench"

    r_cin_flow = VisualProviderRouter.route_scene(
        {"scene_number": 1, "title": "Atmospheric establishing", "visual_description": "Cinematic aerial sweep across Arctic ocean horizon"},
        flow_available=True,
    )
    assert r_cin_flow["selected_provider"] == "flow_veo_workbench"
    assert r_cin_flow["fallback_provider"] == "water_4_0"

    # Flow Workbench: create brief + import real FFmpeg-generated vertical MP4 + verify FFprobe metadata
    db = _fresh_db(tmp_path)
    wb = FlowAssetWorkbench(db, assets_dir=tmp_path / "ext_assets")
    brief = wb.create_scene_brief(
        episode_job_id="ep_ice_01",
        scene_number=1,
        topic="Why Does Ice Float?",
        narration="Sunlight glints across arctic sea ice floating on deep ocean water.",
        visual_description="Slow orbital camera above floating glacial ice sheets",
        duration_seconds=3.0,
    )
    assert brief["status"] == "BRIEF_CREATED"

    clip_path = tmp_path / "flow_sample.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=#1e3a5f:s=1080x1920:d=2:r=30",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    imported = wb.import_exported_clip(
        asset_id=brief["asset_id"],
        source_file=clip_path,
        license_reference="Google Flow Commercial Terms Verified",
        commercial_use_status="CLEARED",
        approve_rights=True,
    )
    assert imported["status"] == "APPROVED_FOR_TIMELINE"
    assert imported["rights_review_status"] == "APPROVED"
    assert imported["media_probe"]["width"] == 1080
    assert imported["media_probe"]["height"] == 1920
    assert imported["media_probe"]["duration_seconds"] >= 1.5
    assert imported["media_probe"]["valid"] is True


def test_notebooklm_workbench_jules_guardrail_and_colab_notebook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JULES_API_KEY", raising=False)
    db = _fresh_db(tmp_path)

    # NotebookLM: export source pack + enforce primary scholarly sources on import
    nb = NotebookLMWorkbench(db, dossiers_dir=tmp_path / "dossiers")
    exp = nb.export_source_pack(
        topic="Why Does Ice Float?",
        pillar="science",
        research=_sample_research("VERIFIED"),
        job_id="ep_ice_01",
    )
    assert Path(exp["file_path"]).is_file()
    assert exp["replaces_fact_check"] is False

    with pytest.raises(ValueError, match="primary source"):
        nb.import_dossier(
            topic="Why Does Ice Float?",
            pillar="science",
            summary_text="Summary with no sources.",
            primary_sources=[],
        )

    imp = nb.import_dossier(
        topic="Why Does Ice Float?",
        pillar="science",
        summary_text="Hydrogen bonding forms a spacious hexagonal lattice in ice Ih.",
        primary_sources=[{"title": "Thermal Properties of Ice Ih", "url": "https://doi.org/10.1000/ice-ih"}],
    )
    assert imp["replaces_fact_check"] is False
    assert imp["direction"] == "IMPORT"

    # Jules: refuses unsafe prompts (git push / bypass review) and returns AUTH_REQUIRED when unconfigured
    jules = JulesClient(api_key=None)
    assert jules.is_configured() is False
    with pytest.raises(PermissionError, match="guardrail"):
        jules.create_review_session(
            source_repo="sources/github/org/terramind",
            title="Unsafe",
            prompt="Please git push directly to main and bypass gemini review.",
        )
    no_auth = jules.create_review_session(
        source_repo="sources/github/org/terramind",
        title="Code review",
        prompt="Review core/google_quota.py for edge cases in countdown math.",
    )
    assert no_auth["status"] == "AUTH_REQUIRED"

    # Colab: generates valid nbformat 4.5 .ipynb and imports experiment JSON artifact
    colab = ColabWorkbench(work_dir=tmp_path / "colab")
    gen = colab.generate_experiment_notebook(
        experiment_name="hook_pacing_eval",
        experiment_type="prompt_benchmark",
        dataset=[{"topic": "Why Does Ice Float?", "score": 90}],
    )
    nb_path = Path(gen["notebook_path"])
    assert nb_path.is_file()
    nb_json = json.loads(nb_path.read_text(encoding="utf-8"))
    assert nb_json["nbformat"] == 4
    assert nb_json["nbformat_minor"] == 5
    assert gen["official_url"] == "https://colab.research.google.com/"
    assert "ephemeral" in gen["ephemeral_runtime_warning"].lower()

    result_file = tmp_path / "colab_result.json"
    result_file.write_text(json.dumps({"experiment_name": "hook_pacing_eval", "metrics": {"delta": "+4.2"}}), encoding="utf-8")
    imported_res = colab.import_result_artifact(result_file)
    assert imported_res["status"] == "IMPORTED"
    assert imported_res["result"]["metrics"]["delta"] == "+4.2"


def test_gemini_reviewer_routes_to_argon_reasoning_tier_without_silent_fallback(tmp_path: Path) -> None:
    from core.llm import GeminiClient, GeminiError

    db = _fresh_db(tmp_path)
    settings = {
        "llm": {
            "gemini": {
                "api_key": "test_key_never_logged",
                "model": "gemini-3.8-flash",
                "lite_model": "gemini-3.5-flash-lite",
                "reasoning_model": "gemini-4-argon",
            },
            "model_routing": {
                "Gemini Scientific Reviewer": "reasoning",
                "Fact Checker": "standard",
            },
        }
    }
    reviewer = GeminiScientificReviewer(db, settings=settings, max_transient_retries=0)
    client = reviewer._build_client()
    assert isinstance(client, GeminiClient)
    assert client.agent_role == "Gemini Scientific Reviewer"
    model_name, tier = reviewer._resolve_reviewer_model(client)
    assert model_name == "gemini-4-argon"
    assert tier == "reasoning"

    # Verify review_job passes model="gemini-4-argon" and never silently falls back on error
    called_models: list[str | None] = []

    def fake_argon_429(system_prompt: str, user_payload: dict[str, Any], model: str | None = None) -> str:
        called_models.append(model)
        raise GeminiError(
            "Gemini API HTTP 429 for model gemini-4-argon: limit: 0 on Free Tier",
            category="rate_limit",
            retryable=True,
            status_code=429,
        )

    client.chat_json = fake_argon_429  # type: ignore[method-assign]
    reviewer_with_client = GeminiScientificReviewer(db, settings=settings, gemini_client=client, max_transient_retries=0)
    res = reviewer_with_client.review_job(
        job_id="job_argon_429",
        topic="Why Does Ice Float?",
        research=_sample_research("VERIFIED"),
        narration="Ice floats because its open hexagonal crystal lattice is less dense than liquid water.",
    )
    assert called_models == ["gemini-4-argon"]
    assert res["status"] == "WAITING_FOR_GEMINI_REVIEW"
    assert res["reviewer_model"] == "gemini-4-argon"
    assert res["error_class"] == "QUOTA_EXHAUSTED"

