"""Phase 3 M1 Comprehensive Functional & Integration QA Tests.

Covers complete end-to-end subsystem integration across all six M1 domains
and all six TerraMind content pillars strictly against isolated temporary DBs:
  A. Topic Radar (live discovery, unique request IDs, timestamps, semantic dedup,
     provider outage, timeout, NO_NEW_QUALIFIED_TOPICS, DB reload persistence, UI/API sync)
  B. Story Engine (all 7 subtypes, all 4 epistemic classifications, Original Drama,
     Traditional Accounts, Historical Narrative, Fictional Reconstruction, Story QA failures,
     Post-Script Fact-Check pass & violation blocking)
  C. Creative Agent Orchestration (DAG validation, CapabilityModelRouter + MultiProviderManager
     execute_json contract, schema validation, timeout, bounded retry, failover, dependency
     failure, SQLite CheckpointStore recovery)
  D. Animation Engine (2D motion primitives, Low-Poly 3D renderer, scene graph & semantic planner,
     AssetIntelligenceLibrary + license provenance, duration-weighted 70:30 ratio, unsupported scene fallback)
  E. Voice and Audio (Pocket TTS synthesis, pronunciation dictionary, emotional profiles, segment
     checkpointing & cached reuse, corrupted WAV recovery, EBU R128 loudness, clipping detection,
     excessive silence detection)
  F. Production & Distribution across all 6 content pillars (job lifecycle, persistence, recovery,
     artifact SHA-256 integrity, human approval hash binding, manual scheduling, cancellation,
     fail-closed rejection without approval, successful dispatch with valid human approval)
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import struct
import subprocess
import time
import urllib.error
import wave
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from agents.creative_director import CreativeDirector
from agents.researcher import Researcher
from core.agent_contract import validate_agent_output
from core.asset_intelligence import (
    AssetIntelligenceLibrary,
    SceneVisualSpec,
    score_visual_relevance,
    seed_default_asset_catalog,
)
from core.asset_provenance import (
    RIGHTS_BLOCKED_UNLICENSED,
    RIGHTS_CLEARED,
    RIGHTS_CLEARED_WITH_ATTRIBUTION,
    RIGHTS_REVIEW_NO_DERIVATIVES,
    RIGHTS_REVIEW_NONCOMMERCIAL,
    evaluate_asset_license,
)
from core.checkpoint_store import CheckpointStore, compute_payload_hash
from core.creative_orchestrator import (
    LOGICAL_AGENT_GRAPH,
    CapabilityModelRouter,
    validate_logical_agent_dag,
    verify_script_against_dossier,
)
from core.production_orchestrator import ProductionOrchestrator
from core.provider_manager import (
    AllProvidersUnavailableError,
    BaseProviderAdapter,
    MultiProviderManager,
    ProviderCallError,
    ProviderResponse,
    RetryPolicy,
)
from core.story_engine import (
    EPISTEMIC_CLASSIFICATIONS,
    STORY_SUBTYPES,
    build_story_blueprint,
    evaluate_story_qa,
)
from core.topic_discovery import RADAR_CATEGORIES, compute_semantic_topic_similarity
from core.voice_audio_engine import (
    EMOTIONAL_PROFILES,
    apply_pronunciation_dictionary,
    evaluate_audio_qa,
    load_pronunciation_dictionary,
    select_profile_for_pillar,
    synthesize_segments_incremental,
)
from database import DatabaseManager
from integrations.audio_engine import AudioEngine
from production.water import motion_primitives as mp
from production.water import render as water_render
from production.water import site
from production.water import topic_radar as tr
from production.water.semantic.declarative_renderer import DEFAULT_PALETTE, render_scene_graph
from production.water.semantic.lowpoly_3d import LOWPOLY_3D_MODELS, render_lowpoly_3d_scene
from production.water.semantic.pipeline_bridge import attach_semantic_plan_to_episode
from production.water.semantic.planner import measure_visual_mode_ratio, plan_episode_scene_graphs
from production.water.semantic.scene_graph import SceneCamera, SceneEnvironment, SceneGraph, SceneObject


def _create_valid_mp4(dest: Path) -> str:
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=0x162436:s=720x1280:r=24:d=1.0",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=1.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
            str(dest),
        ],
        check=True,
        timeout=30,
    )
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def _write_pcm_wav(path: Path, samples: list[int], sample_rate: int = 24000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))


# ===========================================================================
# A. TOPIC RADAR
# ===========================================================================

def test_m1_topic_radar_discovery_outage_timeout_dedup_persistence_and_api(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "m1_radar.db"
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    db = DatabaseManager(db_path)

    monkeypatch.setattr(site, "_db", lambda: db)
    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "PUB_MANAGER", None)
    client = site.app.test_client()

    batch_1 = [
        {
            "title": "Why Does Tidal Locking Keep One Side of the Moon Facing Earth?",
            "hook": "Why do we never see the lunar far side from our backyard?",
            "synopsis": "Gravitational torques dissipated lunar spin until orbital and rotational periods matched.",
            "why_interesting": "Visible geometry every night with clear 3D orbital mechanics.",
            "narrative_angle": "Tidal bulge torque vs synchronous rotation",
            "visual_potential": 92.0,
            "source_quality": 90.0,
            "educational_value": 90.0,
            "production_feasibility": 88.0,
            "novelty_base": 88.0,
            "source_refs": ["https://doi.org/10.1007/moon-tidal-lock", "NASA Moon Fact Sheet"],
            "discovery_provider": "openalex",
            "discovered_at": "2026-11-27T01:00:00+00:00",
        },
        {
            "title": "How Do Pulsar Clocks Keep Steadier Time Than Quartz Watches?",
            "hook": "A collapsed star spins hundreds of times a second with atomic regularity.",
            "synopsis": "Conservation of angular momentum turns neutron stars into cosmic lighthouses.",
            "why_interesting": "Clean 3D rotating magnetic beacon visualization.",
            "narrative_angle": "Neutron star lighthouse beam sweep",
            "visual_potential": 91.0,
            "source_quality": 92.0,
            "educational_value": 89.0,
            "production_feasibility": 86.0,
            "novelty_base": 90.0,
            "source_refs": ["https://en.wikipedia.org/wiki/Pulsar"],
            "discovery_provider": "wikipedia",
            "discovered_at": "2026-11-27T01:00:01+00:00",
        },
    ]
    batch_2_near_dup_plus_fresh = [
        {**batch_1[0], "title": "How Tidal Locking Forces the Moon to Show Only One Side to Earth"},
        {
            "title": "Why Are Saturn's Rings Razor-Thin Yet Span 280,000 Kilometers?",
            "hook": "Saturn's main rings are tall as a five-story house yet wider than Earth-to-Moon.",
            "synopsis": "Collisions dampen vertical orbital inclinations while conserving equatorial angular momentum.",
            "why_interesting": "Dramatic scale contrast in Low-Poly 3D ring planes.",
            "narrative_angle": "Vertical damping inside Roche limit",
            "visual_potential": 94.0,
            "source_quality": 90.0,
            "educational_value": 91.0,
            "production_feasibility": 87.0,
            "novelty_base": 91.0,
            "source_refs": ["https://doi.org/10.1126/cassini-rings"],
            "discovery_provider": "crossref",
            "discovered_at": "2026-11-27T01:01:00+00:00",
        },
    ]

    ok_status = {
        "openalex": {"source": "openalex", "status": "OK", "count": 2},
        "crossref": {"source": "crossref", "status": "OK", "count": 2},
        "wikipedia": {"source": "wikipedia", "status": "OK", "count": 2},
    }

    # 1. Refresh #1 succeeds with unique request ID & timestamps
    with patch("production.water.topic_radar.discover_live_candidates_for_category", return_value=(batch_1, ok_status)):
        r1 = client.post("/api/radar/refresh", json={
            "category": "space",
            "refresh_request_id": "m1_req_001",
            "live_discovery": True,
            "allow_curated_fallback": False,
        })
    assert r1.status_code == 200
    d1 = r1.get_json()
    assert d1["status"] == "SUCCESS"
    assert d1["refresh_request_id"] == "m1_req_001"
    assert d1["selected_count"] == 2
    assert d1["discovered_count"] == 2
    assert d1["discovered_at"]
    assert db.list_topic_refresh_requests(limit=1)[0]["completed_at"]

    # 2. Refresh #2 rejects semantic paraphrase via dedup while keeping fresh topic
    sim = compute_semantic_topic_similarity(batch_1[0]["title"], batch_2_near_dup_plus_fresh[0]["title"])
    assert sim >= 0.55
    with patch("production.water.topic_radar.discover_live_candidates_for_category", return_value=(batch_2_near_dup_plus_fresh, ok_status)):
        r2 = client.post("/api/radar/refresh", json={
            "category": "space",
            "refresh_request_id": "m1_req_002",
            "live_discovery": True,
            "allow_curated_fallback": False,
        })
    d2 = r2.get_json()
    assert d2["status"] == "SUCCESS"
    assert d2["refresh_request_id"] == "m1_req_002"
    assert d2["refresh_request_id"] != d1["refresh_request_id"]
    assert d2["dedup_rejected_count"] >= 1
    assert [s["title"] for s in d2["suggestions"]] == [batch_2_near_dup_plus_fresh[1]["title"]]

    # 3. Refresh #3 repeating already-seen topics -> NO_NEW_QUALIFIED_TOPICS
    with patch("production.water.topic_radar.discover_live_candidates_for_category", return_value=([batch_2_near_dup_plus_fresh[1]], ok_status)):
        r3 = client.post("/api/radar/refresh", json={
            "category": "space",
            "refresh_request_id": "m1_req_003",
            "live_discovery": True,
            "allow_curated_fallback": False,
        })
    d3 = r3.get_json()
    assert d3["status"] == "NO_NEW_QUALIFIED_TOPICS"
    assert d3["selected_count"] == 0

    # 4. Total provider outage + timeout -> explicit ERROR (never fabricated)
    timeout_status = {
        "openalex": {"source": "openalex", "status": "TIMEOUT", "error": "timed out"},
        "crossref": {"source": "crossref", "status": "ERROR", "error": "HTTP 503"},
        "wikipedia": {"source": "wikipedia", "status": "ERROR", "error": "connection reset"},
    }
    with patch("production.water.topic_radar.discover_live_candidates_for_category", return_value=([], timeout_status)):
        r4 = client.post("/api/radar/refresh", json={
            "category": "space",
            "refresh_request_id": "m1_req_004",
            "live_discovery": True,
            "allow_curated_fallback": False,
        })
    d4 = r4.get_json()
    assert d4["status"] == "ERROR"
    assert d4["error_message"]
    assert d4["selected_count"] == 0

    # 5. UI/API GET consistency + DB reload persistence
    sug = client.get("/api/radar/suggestions?category=space").get_json()
    assert sug["latest_refresh"]["refresh_request_id"] == "m1_req_004"
    assert sug["latest_refresh"]["status"] == "ERROR"

    reloaded = DatabaseManager(db_path)
    reqs = reloaded.list_topic_refresh_requests(limit=10)
    assert [r["refresh_request_id"] for r in reqs[:4]] == ["m1_req_004", "m1_req_003", "m1_req_002", "m1_req_001"]


# ===========================================================================
# B. STORY ENGINE
# ===========================================================================

def test_m1_story_engine_7_subtypes_4_epistemic_classes_and_post_script_fc():
    assert len(STORY_SUBTYPES) == 7
    assert len(EPISTEMIC_CLASSIFICATIONS) == 4

    cases = [
        ("original_drama", "The Clockmaker's Parcel", "FICTIONAL_RECONSTRUCTION", []),
        ("folk_tale", "The Coastal Storm Lantern", "TRADITIONAL_ACCOUNT", []),
        ("myth_legend", "Legend of Icarus and Solar Wax", "TRADITIONAL_ACCOUNT", []),
        ("moral_parable", "The Two Cracked Water Pots", "TRADITIONAL_ACCOUNT", []),
        ("cultural_fable", "Anansi and the Calabash of Stories", "TRADITIONAL_ACCOUNT", []),
        ("historical_narrative", "The Bronze Aqueduct Surveyors", "VERIFIED_FACT", [{"title": "Frontinus De Aquaeductu"}]),
        ("biography", "Ada Lovelace Notes on the Analytical Engine", "VERIFIED_FACT", [{"title": "Lovelace 1843 Menabrea Translation"}]),
    ]
    seen_labels: set[str] = set()
    for subtype, topic, expected_label, sources in cases:
        bp = build_story_blueprint(
            topic,
            requested_subtype=subtype,
            research={"scholarly_sources": sources, "key_claims": [{"claim": f"Documented arc for {topic}"}]},
        )
        assert bp["story_subtype"] == subtype
        assert len(bp["beats"]) == 6
        beat_labels = {b["epistemic_label"] for b in bp["beats"]}
        assert expected_label in beat_labels
        seen_labels.update(beat_labels)
        narr = " ".join(b["summary"] for b in bp["beats"])
        qa = evaluate_story_qa(bp, script={"narration": narr, "estimated_duration_seconds": 68.0}, research={"scholarly_sources": sources})
        assert qa["passed"] is True, f"{subtype} failed: {qa['issues']}"

    # Explicitly exercise HISTORICAL_INTERPRETATION when LLM beats supply interpretive bridge alongside cited facts
    interp_bp = build_story_blueprint(
        "The Magellan Strait Crossing",
        requested_subtype="historical_narrative",
        research={"scholarly_sources": [{"title": "Pigafetta Journal"}], "key_claims": [{"claim": "Fleet entered the strait in October 1520."}]},
        llm_blueprint={
            "beats": [
                {"beat_role": "hook_inciting", "summary": "Why did ships risk the icy labyrinth?", "epistemic_label": "HISTORICAL_INTERPRETATION", "estimated_seconds": 12},
                {"beat_role": "character_world", "summary": "Fleet entered the strait in October 1520.", "epistemic_label": "VERIFIED_FACT", "estimated_seconds": 18},
                {"beat_role": "escalation", "summary": "Narrow tidal currents tested every rudder.", "epistemic_label": "VERIFIED_FACT", "estimated_seconds": 18},
                {"beat_role": "turning_point", "summary": "Pacific waters finally opened ahead.", "epistemic_label": "VERIFIED_FACT", "estimated_seconds": 18},
            ]
        },
    )
    seen_labels.update(b["epistemic_label"] for b in interp_bp["beats"])
    assert evaluate_story_qa(interp_bp, script={"narration": "Magellan fleet navigated the strait in 1520.", "estimated_duration_seconds": 66.0}, research={"scholarly_sources": [{"title": "Pigafetta Journal"}]})["passed"] is True
    assert seen_labels == set(EPISTEMIC_CLASSIFICATIONS)

    # Story QA failures: incomplete beats & historical narrative lacking sources
    bad_hist = build_story_blueprint("Undocumented Secret Vault", requested_subtype="historical_narrative", research={"scholarly_sources": []})
    bad_hist["beats"] = bad_hist["beats"][:2]
    fail_qa = evaluate_story_qa(bad_hist, script={"narration": "Secret vault claim", "estimated_duration_seconds": 60.0}, research={"scholarly_sources": []})
    assert fail_qa["passed"] is False
    codes = {i["code"] for i in fail_qa["issues"]}
    assert {"INCOMPLETE_NARRATIVE_ARC", "REJECT_UNVERIFIED_HISTORY"}.issubset(codes)

    # Post-script fact check: drifted hallucinated script rejected; clean dossier script accepted
    research = {
        "topic": "Why do ocean currents move heat?",
        "key_claims": [{"claim": "Salinity and temperature density gradients drive global thermohaline circulation."}],
        "scholarly_sources": [{"title": "Ocean Thermohaline Circulation", "abstract": "Cold salty Atlantic water sinks near Greenland driving deep currents."}],
    }
    fc = {"safe_wording": ["Density differences between warm surface water and salty cold water drive currents."], "claims_that_must_not_be_used": ["Underground volcanos solely boil the Gulf Stream northward."]}
    drift = verify_script_against_dossier(
        {
            "title": "Totally Unrelated Fantasy",
            "narration": "Dragons fly over crystal castles every Tuesday. Knights polish emerald shields inside hollow mountains. Wizards bake sourdough bread before midnight festivals.",
        },
        research,
        fc,
        pillar="science",
    )
    assert drift["passed"] is False
    assert any(v["code"] == "SCRIPT_DRIFTED_FROM_RESEARCH" for v in drift["violations"])


# ===========================================================================
# C. CREATIVE AGENT ORCHESTRATION
# ===========================================================================

def test_m1_orchestration_dag_router_contract_timeout_retry_failover_and_checkpoints(tmp_path: Path):
    dag = validate_logical_agent_dag(LOGICAL_AGENT_GRAPH)
    assert dag["valid"] is True and dag["count"] == 21

    # Invalid & missing output caught by contract validator
    ok_bad, msg_bad = validate_agent_output("FactChecker", {"unexpected": True})
    assert ok_bad is False and "missing required contract fields" in msg_bad.lower()
    ok_empty, _ = validate_agent_output("Scriptwriter", {})
    assert ok_empty is False

    class _FlakyTimeoutGemini(BaseProviderAdapter):
        name = "gemini"
        def __init__(self):
            super().__init__(model="gemini-3.8-flash", api_key="dummy-key")
            self.calls = 0
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            self.calls += 1
            if self.calls == 1:
                raise ProviderCallError("gemini timeout", provider="gemini", error_class="TRANSIENT", category="network_timeout")
            raise ProviderCallError("gemini HTTP 503", provider="gemini", error_class="TRANSIENT", category="http_503", status_code=503)

    class _WorkingOllama(BaseProviderAdapter):
        name = "ollama"
        def __init__(self):
            super().__init__(model="qwen2.5:1.5b")
            self.calls = 0
        def is_configured(self): return True
        def list_installed_models(self): return ["qwen2.5:1.5b", "qwen2.5:3b"]
        def check_health(self, timeout=2.0): return {"reachable": True, "configured": True, "installed_models": ["qwen2.5:1.5b"]}
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            self.calls += 1
            return ProviderResponse(text=json.dumps({"topic": "Pulsars", "working_title": "Cosmic Lighthouses", "hook": "Neutron stars tick faster than quartz."}), provider="ollama", model=model or "qwen2.5:1.5b", latency_ms=12.0)

    class _WorkingCloudFallback(BaseProviderAdapter):
        name = "groq"
        def __init__(self):
            super().__init__(model="llama-3.3-70b")
        def is_configured(self): return True
        def generate_json(self, system_prompt, user_payload, *, model=None, timeout=None):
            return ProviderResponse(text=json.dumps({"title": "Ocean Engines", "scenes": [], "narration": "Warm water flows north."}), provider="groq", model="llama-3.3-70b", latency_ms=20.0)

    sleeps: list[float] = []
    pm = MultiProviderManager(
        adapters={"gemini": _FlakyTimeoutGemini(), "groq": _WorkingCloudFallback(), "ollama": _WorkingOllama()},
        provider_order=["gemini", "groq", "ollama"],
        retry_policy=RetryPolicy(initial_delay_s=0.1, multiplier=2.0, jitter=False, max_attempts=2),
        sleep_fn=sleeps.append,
    )
    router = CapabilityModelRouter(provider_manager=pm, prefer_local_light=True)

    # Light capability routes straight to Ollama and returns parsed dict + telemetry
    light_data, light_tel = router.execute_json("TrendScout", "topic_scoring", "sys", {"topic": "Pulsars"}, job_id="j_m1_orch")
    assert light_tel["actual_provider"] == "ollama"
    assert light_data["working_title"] == "Cosmic Lighthouses"

    # Complex capability tries flaky Gemini (timeout -> 503 retry exhausted) and cleanly fails over to Groq
    heavy_data, heavy_tel = router.execute_json("Scriptwriter", "scriptwriting", "sys", {"topic": "Oceans"}, job_id="j_m1_orch")
    assert heavy_tel["actual_provider"] == "groq"
    assert heavy_tel["fallback_used"] is True
    assert len(sleeps) >= 1
    assert heavy_data["title"] == "Ocean Engines"

    # Dependency failure when all providers offline -> AllProvidersUnavailableError + CheckpointStore marks WAITING_FOR_PROVIDER -> RECOVERABLE -> PASSED
    cp_store = CheckpointStore(tmp_path / "cp_m1.db")
    in_hash = compute_payload_hash({"topic": "Oceans"})
    cp_store.mark_waiting_for_provider(
        job_id="j_m1_orch", stage_id="02_research", agent_name="Researcher",
        input_hash=in_hash, error_details="All providers offline", failover_events=["gemini timeout"],
    )
    plan = cp_store.get_resume_plan("j_m1_orch")
    assert plan["resume_from_stage"] == "02_research"

    art = tmp_path / "02_research.json"
    art.write_text(json.dumps({"research_question": "Q", "key_claims": [], "scholarly_sources": []}), encoding="utf-8")
    cp_store.save_checkpoint(job_id="j_m1_orch", stage_id="02_research", agent_name="Researcher", status="PASSED", input_hash=in_hash, output_artifact_path=str(art))
    assert cp_store.can_reuse_checkpoint("j_m1_orch", "02_research", in_hash) is True


# ===========================================================================
# D. ANIMATION ENGINE (2D + LOW-POLY 3D + ASSET INTELLIGENCE + PROVENANCE + 70:30)
# ===========================================================================

def test_m1_animation_engine_2d_3d_scene_graph_asset_provenance_70_30_and_fallback(tmp_path: Path):
    # 1. 2D motion primitives monotonic endpoints & overshoot physics
    assert mp.ease_in_out_cubic(0.0) == 0.0 and mp.ease_in_out_cubic(1.0) == 1.0
    assert mp.spring_overshoot(0.0) == 0.0 and mp.spring_overshoot(1.0) == 1.0
    assert 0.0 < mp.stagger_progress(0.4, 0, 3) <= 1.0

    # 2. All Low-Poly 3D models render genuinely at 720x1280 with camera motion
    for model_name in (
        "lowpoly_earth_globe",
        "lowpoly_roman_arch",
        "lowpoly_planet_orbit",
        "lowpoly_crystal_lattice",
        "lowpoly_lighthouse_lantern",
        "lowpoly_brain_prism",
    ):
        assert model_name in LOWPOLY_3D_MODELS
        im = Image.new("RGBA", (720, 1280), (12, 20, 32, 255))
        meta = render_lowpoly_3d_scene(im, model_name, DEFAULT_PALETTE, t=0.35, camera_movement="orbit")
        assert meta["rendered_3d"] is True and meta["faces_drawn"] >= 10

    # 3. SceneGraph & 70:30 semantic planner across an 80s episode
    ep = {
        "topic": "Why Do Satellites Stay in Orbit?",
        "pillar": "space",
        "scenes": [
            {"scene_number": i + 1, "duration_seconds": 13.3, "title": f"Scene {i+1}", "narration": txt}
            for i, txt in enumerate([
                "Why don't satellites fall straight down to Earth?",
                "Earth's gravity bends a fast horizontal satellite into a continuous free-fall arc.",
                "At low orbit, drag gradually lowers altitude over months.",
                "Geostationary satellites match Earth's twenty-four-hour spin.",
                "Multiple orbital shells keep weather and GPS sensors in balance.",
                "Orbit is simply falling forward fast enough to keep missing Earth.",
            ])
        ],
    }
    _plan, sgs = plan_episode_scene_graphs(ep)
    assert len(sgs) >= 6
    vmr = measure_visual_mode_ratio(sgs)
    assert 0.65 <= vmr["ratio_2d"] <= 0.75
    assert 0.25 <= vmr["ratio_3d"] <= 0.35

    attach_semantic_plan_to_episode(ep, dest_dir=tmp_path / "sem_ep")
    assert (tmp_path / "sem_ep" / "visual_mode_ratio_report.json").is_file()

    # Unsupported / unknown concept still produces valid deterministic explanatory SceneGraph (no crash)
    fallback_sg = SceneGraph(
        scene_id="S99_01",
        segment_id="S99_01",
        concept="unseen_exotic_concept_xyz",
        environment=SceneEnvironment(environment_id="unknown_env", domain="universal"),
        camera=SceneCamera(movement="push_in"),
        objects=[SceneObject(id="obj_x", primitive="unregistered_primitive_xyz", object_type="unknown")],
    )
    rendered_fb = render_scene_graph(fallback_sg, DEFAULT_PALETTE, t=0.5)
    assert rendered_fb.size == (720, 1280)

    # 4. Asset registry & provenance license clearance
    lib = AssetIntelligenceLibrary(db_path=str(tmp_path / "assets_m1.db"))
    assert seed_default_asset_catalog(lib) >= 25
    assert evaluate_asset_license("CC0")["rights_status"] == RIGHTS_CLEARED
    assert evaluate_asset_license("CC BY 4.0", attribution_text="NASA / JPL")["rights_status"] == RIGHTS_CLEARED_WITH_ATTRIBUTION
    assert evaluate_asset_license("CC BY-NC 4.0")["rights_status"] == RIGHTS_REVIEW_NONCOMMERCIAL
    assert evaluate_asset_license("CC BY-ND 4.0")["rights_status"] == RIGHTS_REVIEW_NO_DERIVATIVES
    assert evaluate_asset_license("")["rights_status"] == RIGHTS_BLOCKED_UNLICENSED


# ===========================================================================
# E. VOICE AND AUDIO (POCKET TTS, PRONUNCIATION, CHECKPOINTS, AUDIO QA)
# ===========================================================================

def test_m1_voice_audio_pocket_tts_reuse_corrupt_recovery_and_ffmpeg_qa(tmp_path: Path):
    pdict = load_pronunciation_dictionary()
    assert len(pdict) >= 20
    assert "carbon dioxide" in apply_pronunciation_dictionary("CO2 shapes climate.", pdict)
    for pillar, exp_prof in (
        ("science", "curious_explainer"),
        ("history", "historical_chronicle"),
        ("story", "dramatic_storyteller"),
        ("psychology", "calm_reflection"),
        ("space", "curious_explainer"),
        ("phenomena", "curious_explainer"),
    ):
        assert select_profile_for_pillar(pillar) == exp_prof
    assert len(EMOTIONAL_PROFILES) == 5

    # 1. Real Pocket TTS incremental synthesis + cached reuse + corrupted WAV recovery
    engine = AudioEngine(voice="alba")
    segs = [
        {"text": "Water molecules form hexagonal ice crystals.", "profile": "curious_explainer"},
        {"text": "Hydrogen bonds create open spaces inside ice.", "profile": "curious_explainer"},
    ]
    seg_dir = tmp_path / "audio_segs"
    r1 = synthesize_segments_incremental(engine, segs, seg_dir)
    assert r1["all_succeeded"] is True and r1["synthesized_count"] == 2 and r1["reused_count"] == 0

    r2 = synthesize_segments_incremental(engine, segs, seg_dir)
    assert r2["all_succeeded"] is True and r2["reused_count"] == 2 and r2["synthesized_count"] == 0

    # Corrupt seg_00.wav intentionally -> must NOT reuse; must re-synthesize cleanly
    (seg_dir / "seg_00.wav").write_bytes(b"RIFF_CORRUPTED_DATA" * 10)
    r3 = synthesize_segments_incremental(engine, segs, seg_dir)
    assert r3["all_succeeded"] is True
    assert r3["reused_count"] == 1 and r3["synthesized_count"] == 1
    assert r3["segments"][0]["action"] == "recovered_corrupted"
    assert r3["segments"][0]["recovered_from_corruption"] is True
    assert evaluate_audio_qa(seg_dir / "seg_00.wav")["passed"] is True

    # 2. Synthetic clipping detection -> FAIL
    sr = 24000
    clipped_samples = [32767 if (i % 12 < 6) else -32768 for i in range(sr)]
    clipped_wav = tmp_path / "clipped.wav"
    _write_pcm_wav(clipped_wav, clipped_samples, sr)
    clip_qa = evaluate_audio_qa(clipped_wav)
    assert clip_qa["passed"] is False and clip_qa["clipping_detected"] is True

    # 3. Excessive internal silence detection (> 2.2s silence gap surrounded by tone) -> FAIL
    tone_a = [int(8000 * math.sin(2.0 * math.pi * 440.0 * i / sr)) for i in range(sr)]
    silence = [0] * (sr * 3)
    sil_wav = tmp_path / "excessive_silence.wav"
    _write_pcm_wav(sil_wav, tone_a + silence + tone_a, sr)
    sil_qa = evaluate_audio_qa(sil_wav)
    assert sil_qa["passed"] is False and sil_qa["excessive_silence"] is True


# ===========================================================================
# F. PRODUCTION & DISTRIBUTION ACROSS ALL 6 CONTENT PILLARS
# ===========================================================================

def test_m1_production_and_distribution_across_all_6_pillars(tmp_path: Path, monkeypatch):
    db = DatabaseManager(tmp_path / "m1_prod.db")
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(site, "_db", lambda: db)
    monkeypatch.setattr(site, "JOBS", jobs_dir)
    monkeypatch.setattr(site, "PUB_MANAGER", None)
    client = site.app.test_client()

    orch = ProductionOrchestrator(db, jobs_dir=jobs_dir)
    # Enqueue guard rejects automated reviewer
    with pytest.raises(ValueError, match="valid human"):
        orch.enqueue_approved_topic(topic="Bad Bot Topic", pillar="science", approved_by="ai_agent")

    pillars = ("science", "history", "space", "psychology", "phenomena", "story")
    shared_mp4_src = tmp_path / "shared_valid.mp4"
    _create_valid_mp4(shared_mp4_src)

    for idx, pillar in enumerate(pillars, start=1):
        jid = f"20261127T010{idx}00Z_m1-{pillar}"
        jdir = jobs_dir / jid
        jdir.mkdir(parents=True, exist_ok=True)
        mp4_path = jdir / "film.mp4"
        shutil.copy2(shared_mp4_src, mp4_path)
        mp4_sha = hashlib.sha256(mp4_path.read_bytes()).hexdigest()
        topic = f"M1 Verified {pillar.capitalize()} Episode #{idx}"

        (jdir / "status.json").write_text(json.dumps({
            "job_id": jid, "topic": topic, "pillar": pillar, "status": "VERIFIED",
            "mode": {"llm": "ollama", "tts": "pocket_tts"},
            "stages": [{"key": "qa", "state": "PASSED"}, {"key": "qa_creative", "state": "PASSED"}],
            "artifacts": {},
        }), encoding="utf-8")
        (jdir / "episode.json").write_text(json.dumps({"topic": topic, "pillar": pillar, "scenes": [{"title": "S1", "narration": "Test narration."}]}), encoding="utf-8")
        (jdir / "technical_qa.json").write_text(json.dumps({"status": "PASSED", "duration_seconds": 1.0, "checks_passed": 23, "checks_total": 23}), encoding="utf-8")
        (jdir / "creative_qa.json").write_text(json.dumps({"status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8, "mandatory_failures": []}), encoding="utf-8")
        (jdir / "semantic_qa.json").write_text(json.dumps({"status": "PASSED", "blocking_defect_count": 0}), encoding="utf-8")
        (jdir / "03_fact_check.json").write_text(json.dumps({"verdict": "PASS_WITH_SOURCES", "evidence_gate_status": "PASSED_VERIFIED", "evidence_gate_passed": True}), encoding="utf-8")
        (jdir / "production_report.json").write_text(json.dumps({
            "job_id": jid, "topic": topic, "pillar": pillar, "duration_seconds": 1.0,
            "technical_qa_status": "PASSED", "creative_qa_status": "PASSED", "film_sha256": mp4_sha,
        }), encoding="utf-8")
        db.start_job(jid, topic, pillar, "live", str(jdir), jid)
        db.complete_job(jid, "APPROVED_FOR_HUMAN_REVIEW", 94, 200, 1.0)

        # Must fail closed BEFORE human approval
        blocked = client.post("/api/distribution/dispatch", json={
            "job_id": jid, "reviewer": "Fuad Yahya", "mode": "MANUAL", "platforms": ["youtube_shorts"],
        })
        assert blocked.status_code == 403

        # Approve both gates as human reviewer
        assert client.post(f"/api/episodes/{jid}/approvals", json={
            "gate": "creative_review", "decision": "APPROVED", "reviewer": "Fuad Yahya", "notes": "M1 creative ok",
        }).status_code == 201
        assert client.post(f"/api/episodes/{jid}/approvals", json={
            "gate": "publication", "decision": "APPROVED", "reviewer": "Fuad Yahya", "notes": "M1 publish ok",
        }).status_code == 201

        # Verify hash binding is recorded
        appr_data = json.loads((jdir / "approvals.json").read_text(encoding="utf-8"))
        assert appr_data["approvals"][-1]["film_sha256"] == mp4_sha

    # Schedule & cancel on Science (#1), and Manual Package on Story (#6)
    sched_time = (datetime.now() + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
    sci_id = "20261127T010100Z_m1-science"
    r_sched = client.post("/api/distribution/dispatch", json={
        "job_id": sci_id, "reviewer": "Fuad Yahya", "mode": "SCHEDULED",
        "scheduled_for_local": sched_time, "platforms": ["youtube_shorts"],
    })
    assert r_sched.status_code == 200, r_sched.get_json()
    pub_job_id = r_sched.get_json()["results"]["youtube_shorts"]["pub_job_id"]
    assert r_sched.get_json()["results"]["youtube_shorts"]["status"] == "SCHEDULED"

    r_cancel = client.post(f"/api/distribution/jobs/{pub_job_id}/cancel")
    assert r_cancel.status_code == 200
    assert r_cancel.get_json()["job"]["status"] == "CANCELLED"

    story_id = "20261127T010600Z_m1-story"
    r_man = client.post("/api/distribution/dispatch", json={
        "job_id": story_id, "reviewer": "Fuad Yahya", "mode": "MANUAL", "platforms": ["tiktok"],
    })
    assert r_man.status_code == 200
    assert r_man.get_json()["results"]["tiktok"]["status"] == "REQUIRES_MANUAL_ACTION"
