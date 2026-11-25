"""P2/P3 Tests: Asset Provenance, Openverse Client, Motion Primitives, Audio Analysis, Visual Adapters."""
from __future__ import annotations

import json
import math
import shutil
import struct
import tempfile
import wave
from pathlib import Path

import pytest

from core.asset_provenance import (
    RIGHTS_BLOCKED_UNLICENSED,
    RIGHTS_CLEARED,
    RIGHTS_CLEARED_WITH_ATTRIBUTION,
    RIGHTS_REVIEW_MISSING_ATTRIBUTION,
    RIGHTS_REVIEW_NO_DERIVATIVES,
    RIGHTS_REVIEW_NONCOMMERCIAL,
    build_asset_provenance,
    evaluate_asset_license,
    validate_asset_provenance_list,
)
from core.google_quota import GoogleResourceCenter
from core.monetization_intelligence import MonetizationRightsEngine
from database import DatabaseManager
from integrations.audio_analysis import UnavailableWhisperXAdapter, analyze_narration_audio
from integrations.google_workflows import (
    FlowAssetWorkbench,
    ManualFlowWorkbenchAdapter,
    OpenverseLicensedAdapter,
    VeoOfficialApiAdapter,
    Water40Adapter,
)
from integrations.openverse_client import OpenverseClient
from production.water.motion_primitives import (
    EASING_CURVES,
    anticipate_and_settle,
    ease_in_out_quart,
    ease_out_cubic,
    ease_out_expo,
    evaluate_motion_craft,
    select_motion_style,
    spring_overshoot,
    stagger_progress,
)


def _write_test_wav(path: Path, samples: list[float], sample_rate: int = 24000) -> None:
    buf = bytearray()
    for s in samples:
        clamped = max(-1.0, min(1.0, s))
        buf += struct.pack("<h", int(clamped * 32767))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(buf))


# ---------------------------------------------------------------------------
# 1. Copyright & Asset Provenance (Section 12)
# ---------------------------------------------------------------------------


def test_asset_license_evaluation_matrix():
    assert evaluate_asset_license("CC0 1.0")["rights_status"] == RIGHTS_CLEARED
    assert evaluate_asset_license("PDM")["rights_status"] == RIGHTS_CLEARED

    cc_by = evaluate_asset_license("CC BY 4.0", attribution_text='"Mirage" by Jane Doe (CC BY 4.0)')
    assert cc_by["rights_status"] == RIGHTS_CLEARED_WITH_ATTRIBUTION
    assert cc_by["safe_for_production"] is True

    cc_by_no_attr = evaluate_asset_license("CC BY 4.0", attribution_text="")
    assert cc_by_no_attr["rights_status"] == RIGHTS_REVIEW_MISSING_ATTRIBUTION
    assert cc_by_no_attr["safe_for_production"] is False

    nc = evaluate_asset_license("CC BY-NC 4.0", attribution_text="Credit", commercial_release=True)
    assert nc["rights_status"] == RIGHTS_REVIEW_NONCOMMERCIAL
    assert nc["safe_for_production"] is False

    nd = evaluate_asset_license("CC BY-ND 4.0", attribution_text="Credit", commercial_release=True)
    assert nd["rights_status"] == RIGHTS_REVIEW_NO_DERIVATIVES
    assert nd["safe_for_production"] is False

    unknown = evaluate_asset_license("", attribution_text="")
    assert unknown["rights_status"] == RIGHTS_BLOCKED_UNLICENSED
    assert unknown["safe_for_production"] is False


def test_provenance_checksum_and_monetization_rights_manifest_integration(tmp_path: Path):
    img = tmp_path / "archival_photo.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nFAKE_ARCHIVAL_BYTES")
    rec = build_asset_provenance(
        asset_id="ov_001",
        source_provider="openverse:wikimedia",
        source_url="https://commons.wikimedia.org/wiki/File:Mirage.jpg",
        license_code="by",
        license_version="4.0",
        title="Desert Inferior Mirage",
        creator="A. Photographer",
        local_path=img,
    )
    assert rec["rights_status"] == RIGHTS_CLEARED_WITH_ATTRIBUTION
    assert len(rec["checksum_sha256"]) == 64
    assert "A. Photographer" in rec["attribution_text"]

    # Validate list catches NC asset as BLOCKED for commercial release
    v_block = validate_asset_provenance_list(
        [rec, {"asset_id": "bad_nc", "source_provider": "openverse", "source_url": "https://x", "license": "by-nc"}],
        commercial_release=True,
    )
    assert v_block["overall_status"] == "BLOCKED"
    assert "bad_nc" in v_block["blocked_assets"]

    # Wire into MonetizationRightsEngine.build_rights_manifest via provenance_assets.json
    db = DatabaseManager(tmp_path / "tm.db")
    jobs_dir = tmp_path / "jobs"
    job_id = "20261124T010000Z_prov_test"
    jdir = jobs_dir / job_id
    jdir.mkdir(parents=True)
    (jdir / "provenance_assets.json").write_text(json.dumps({"assets": [rec]}), encoding="utf-8")
    eng = MonetizationRightsEngine(db, jobs_dir=jobs_dir)
    manifest_ok = eng.build_rights_manifest(job_id)
    assert manifest_ok["overall_rights_status"] == "CLEARED_WITH_ATTRIBUTION"
    assert any(a["asset_id"] == "ov_001" for a in manifest_ok["assets"])

    # Add an NC asset -> manifest MUST become BLOCKED
    (jdir / "provenance_assets.json").write_text(
        json.dumps({"assets": [rec, {"asset_id": "bad_nc", "source_provider": "openverse", "license": "by-nc"}]}),
        encoding="utf-8",
    )
    manifest_blocked = eng.build_rights_manifest(job_id)
    assert manifest_blocked["overall_rights_status"] == "BLOCKED"
    assert "bad_nc" in manifest_blocked["blocked_assets"]


# ---------------------------------------------------------------------------
# 2. Openverse API v1 Client (Caching, Filtering, Graceful 504/Timeout Fallback)
# ---------------------------------------------------------------------------


def test_openverse_client_filters_nc_caches_and_handles_504_gracefully(tmp_path: Path):
    calls: list[str] = []

    def fake_get_ok(url: str, headers: dict, timeout: float):
        calls.append(url)
        body = json.dumps({
            "results": [
                {
                    "id": "img-cc-by",
                    "title": "Volcano Eruption Plume",
                    "creator": "USGS",
                    "source": "wikimedia",
                    "url": "https://upload.example/volcano.jpg",
                    "foreign_landing_url": "https://commons.wikimedia.org/wiki/File:Volcano.jpg",
                    "license": "by",
                    "license_version": "4.0",
                },
                {
                    "id": "img-nc-reject",
                    "title": "Restricted Photo",
                    "creator": "Someone",
                    "source": "flickr",
                    "url": "https://flickr.example/nc.jpg",
                    "foreign_landing_url": "https://flickr.com/photos/1",
                    "license": "by-nc",
                    "license_version": "2.0",
                },
            ]
        }).encode("utf-8")
        return 200, body

    client = OpenverseClient(cache_dir=tmp_path / "ov_cache", http_get=fake_get_ok)
    r1 = client.search_images("volcano eruption", commercial_only=True)
    assert r1["status"] == "OK"
    assert r1["cached"] is False
    assert r1["result_count"] == 1
    assert r1["skipped_unlicensed_count"] == 1
    assert r1["results"][0]["provenance"]["rights_status"] == RIGHTS_CLEARED_WITH_ATTRIBUTION

    # Second identical call hits disk cache (zero additional HTTP requests)
    r2 = client.search_images("volcano eruption", commercial_only=True)
    assert r2["status"] == "OK"
    assert r2["cached"] is True
    assert len(calls) == 1

    # Simulated live HTTP 504 Gateway Timeout degrades cleanly without raising
    client_504 = OpenverseClient(http_get=lambda u, h, t: (504, b"Gateway Timeout"))
    r_504 = client_504.search_images("desert mirage", use_cache=False)
    assert r_504["status"] == "UNAVAILABLE"
    assert r_504["http_status"] == 504
    assert r_504["results"] == []

    # Simulated network TimeoutError degrades cleanly without raising
    def raise_timeout(u, h, t):
        raise TimeoutError("timed out")

    client_to = OpenverseClient(http_get=raise_timeout)
    r_to = client_to.search_images("lightning", use_cache=False)
    assert r_to["status"] == "UNAVAILABLE"
    assert "TimeoutError" in r_to["error"]


# ---------------------------------------------------------------------------
# 3. Motion Design Primitives & Craft Auditor
# ---------------------------------------------------------------------------


def test_motion_primitives_curves_presets_and_craft_audit():
    for name, fn in EASING_CURVES.items():
        assert abs(fn(0.0)) < 1e-6, name
        assert abs(fn(1.0) - 1.0) < 1e-6, name

    assert spring_overshoot(0.45) > 0.5
    assert anticipate_and_settle(0.09) < 0.0  # brief anticipation dip
    assert ease_out_cubic(0.5) > 0.5
    assert ease_in_out_quart(0.5) == pytest.approx(0.5, abs=1e-6)
    assert ease_out_expo(0.5) > 0.9

    # Stagger ordering: earlier elements lead later elements
    assert stagger_progress(0.35, 0, 4) > stagger_progress(0.35, 3, 4)

    # Pillar style selection
    assert select_motion_style("psychology")["name"] == "psychology_mind"
    assert select_motion_style("technology")["name"] == "kinetic_tech"
    assert select_motion_style("unknown_pillar")["name"] == "editorial_science"

    # Craft audit passes dynamic scenes and flags linear/static holds
    good_audit = evaluate_motion_craft([
        {"duration_seconds": 3.5, "easing": "ease_out_cubic", "motion": "light rays bend upward", "camera": "slow push-in"},
        {"duration_seconds": 4.2, "easing": "spring_overshoot", "motion": "air molecules expand", "camera": "gentle pan"},
    ])
    assert good_audit["status"] == "PASS"
    assert good_audit["craft_score"] >= 90.0

    weak_audit = evaluate_motion_craft([
        {"duration_seconds": 6.0, "easing": "linear", "motion": "static slide", "camera": "locked"},
        {"duration_seconds": 0.5, "easing": "linear", "motion": "still", "camera": "locked"},
    ])
    assert weak_audit["status"] != "PASS"
    assert weak_audit["linear_curve_scenes"] == 2
    assert weak_audit["static_hold_scenes"] == 1
    assert weak_audit["abrupt_cut_scenes"] == 1


# ---------------------------------------------------------------------------
# 4. Audio Prosody, Expressiveness, Clipping & <=90s Analyzer
# ---------------------------------------------------------------------------


def test_audio_analyzer_expressive_vs_flat_clipped_and_over_90s(tmp_path: Path):
    sr = 8000

    # Expressive speech-like modulated envelope with natural pauses (3.0s)
    expr_samples: list[float] = []
    for i in range(sr * 3):
        t = i / sr
        if 1.0 <= t <= 1.35:
            amp = 0.0  # natural 0.35s breath pause
        else:
            # Varied vocal energy envelope (0.08 -> 0.55)
            amp = 0.08 + 0.45 * (0.5 + 0.5 * math.sin(2 * math.pi * 1.3 * t)) ** 2
        expr_samples.append(amp * math.sin(2 * math.pi * 220.0 * t))
    expr_wav = tmp_path / "expressive.wav"
    _write_test_wav(expr_wav, expr_samples, sample_rate=sr)
    res_expr = analyze_narration_audio(expr_wav)
    assert res_expr["status"] == "PASSED"
    assert res_expr["within_duration_limit"] is True
    assert res_expr["expressiveness_grade"] == "EXPRESSIVE"
    assert res_expr["pause_count"] >= 1
    assert res_expr["has_clipping"] is False

    # Flat robotic constant sine (2.0s) -> flagged FLAT_MONOTONOUS advisory
    flat_samples = [0.25 * math.sin(2 * math.pi * 220.0 * (i / sr)) for i in range(sr * 2)]
    flat_wav = tmp_path / "flat.wav"
    _write_test_wav(flat_wav, flat_samples, sample_rate=sr)
    res_flat = analyze_narration_audio(flat_wav)
    assert res_flat["status"] == "PASSED"
    assert res_flat["expressiveness_grade"] == "FLAT_MONOTONOUS"
    assert res_flat["advisories"]

    # Hard-clipped WAV -> FAILED
    clip_samples = [1.0 if math.sin(2 * math.pi * 220.0 * (i / sr)) >= 0 else -1.0 for i in range(sr)]
    clip_wav = tmp_path / "clipped.wav"
    _write_test_wav(clip_wav, clip_samples, sample_rate=sr)
    res_clip = analyze_narration_audio(clip_wav)
    assert res_clip["status"] == "FAILED"
    assert res_clip["has_clipping"] is True

    # Duration > 90.0s -> FAILED under centralized 90s ceiling
    res_over = analyze_narration_audio(flat_wav, hard_limit_seconds=1.5)
    assert res_over["status"] == "FAILED"
    assert res_over["within_duration_limit"] is False

    # Missing file -> FAILED cleanly
    res_missing = analyze_narration_audio(tmp_path / "does_not_exist.wav")
    assert res_missing["status"] == "FAILED"

    # WhisperX adapter honestly reports UNAVAILABLE on CPU-only WSL2
    wx = UnavailableWhisperXAdapter()
    assert wx.is_available() is False
    al = wx.align(expr_wav, "Hello world")
    assert al["status"] == "UNAVAILABLE"


# ---------------------------------------------------------------------------
# 5. Modular Visual Generation Adapters (Water 4.0, Openverse, Flow UI, Veo API)
# ---------------------------------------------------------------------------


def test_modular_visual_adapters_and_veo_billing_guard(tmp_path: Path, monkeypatch):
    scene = {"scene_number": 1, "title": "Desert Heat", "visual_description": "Scorching desert sand", "duration_seconds": 6.0}

    # 1. Water 4.0 local adapter
    w = Water40Adapter()
    rw = w.prepare_scene(scene)
    assert rw["status"] == "READY_LOCAL"
    assert rw["estimated_cost_usd"] == 0.0

    # 2. Openverse adapter (using mocked offline client)
    ov_client = OpenverseClient(http_get=lambda u, h, t: (504, b"timeout"))
    ov_ad = OpenverseLicensedAdapter(client=ov_client)
    rov = ov_ad.prepare_scene(scene)
    assert rov["status"] == "UNAVAILABLE"
    assert rov["fallback_adapter"] == "water_4_0"

    # 3. Manual Google Flow UI adapter (honestly states no public REST API)
    db = DatabaseManager(tmp_path / "tm.db")
    wb = FlowAssetWorkbench(db, assets_dir=tmp_path / "assets")
    flow_ad = ManualFlowWorkbenchAdapter(wb)
    rflow = flow_ad.prepare_scene(scene, context={"job_id": "job_1", "topic": "Desert Mirages"})
    assert rflow["status"] == "MANUAL_WORKFLOW_REQUIRED"
    assert rflow["public_api_available"] is False
    assert rflow["brief"]["asset_id"].startswith("flow_")

    # 4. Veo Official API adapter: missing key -> AUTH_REQUIRED; key without paid auth -> BILLING_AUTHORIZATION_REQUIRED
    rc = GoogleResourceCenter(db)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(rc, "_get_env_value", lambda name: "")
    veo_no_key = VeoOfficialApiAdapter(rc)
    assert veo_no_key.prepare_scene(scene)["status"] == "AUTH_REQUIRED"

    monkeypatch.setattr(rc, "_get_env_value", lambda name: "fake-gemini-key" if name == "GEMINI_API_KEY" else "")
    veo_no_billing = VeoOfficialApiAdapter(rc)
    res_bill = veo_no_billing.prepare_scene(scene)
    assert res_bill["status"] == "BILLING_AUTHORIZATION_REQUIRED"
    assert res_bill["fallback_adapter"] == "water_4_0"
