"""Comprehensive automated tests for the TerraMind Illustrated Atlas + Official Veo 3.1 Overhaul."""
from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.creative_director import CreativeDirector  # noqa: E402
from integrations import google_workflows, veo_provider  # noqa: E402
from production.water import (  # noqa: E402
    atlas_assets,
    cinematic_2d,
    creative_qa,
    episode as ep_mod,
    render,
)


def _mean_diff(a: Image.Image, b: Image.Image) -> float:
    stat = ImageStat.Stat(ImageChops.difference(a.convert("RGB"), b.convert("RGB")))
    return sum(stat.mean) / 3.0


def _make_valid_test_mp4(path: Path, *, duration_s: float = 2.0) -> Path:
    """Create a tiny real decodable H.264 MP4 clip for mocked Veo download & FFmpeg compositing tests."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc=size=360x640:rate=24:duration={duration_s}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(path),
        ],
        check=True,
        timeout=30,
    )
    return path


# ---------------------------------------------------------------------------
# 1. Visual System, Materials, Environments, Hero Objects & Continuity
# ---------------------------------------------------------------------------

def test_atlas_registries_materials_environments_and_hero_objects():
    assert atlas_assets.VISUAL_IDENTITY_ID == "illustrated_atlas_motion_explainer"
    assert atlas_assets.GOLDEN_REFERENCE_ID == "V2.1-Follow-the-Bolt.mp4"
    assert len(atlas_assets.MATERIAL_REGISTRY) == 13
    assert len(atlas_assets.ENVIRONMENT_REGISTRY) >= 11
    assert len(atlas_assets.HERO_OBJECT_REGISTRY) >= 17
    for req_hero in (
        "asset_hex_bolt",
        "asset_bathymetric_seabed",
        "asset_oceanic_slab",
        "asset_ocean_evaporation_surface",
        "asset_condensation_cumulus_cloud",
        "asset_rainfall_watershed_basin",
        "asset_offshore_platform",
        "asset_drill_bit",
        "asset_subsea_wellhead",
        "asset_petroleum_reservoir",
        "asset_satellite_primary",
        "asset_tectonic_fault_plane",
    ):
        assert req_hero in atlas_assets.HERO_OBJECT_REGISTRY
        spec = atlas_assets.HERO_OBJECT_REGISTRY[req_hero]
        assert spec["materials"] and spec["palette"] and spec["animation_behavior"]


def test_follow_the_bolt_9_beats_and_water_cycle_6_beats_animate_distinctly():
    pal = ep_mod.select_topic_palette("Follow the Bolt slab pull")
    bolt_beats = (
        "bolt_01_two_bolts", "bolt_02_apart_split", "bolt_03_spreading_ridge",
        "bolt_04_follow_plate_b", "bolt_05_geological_cutaway", "bolt_06_slab_bending",
        "bolt_07_slab_pull", "bolt_08_offshore_witness", "bolt_09_final_synthesis",
    )
    for bid in bolt_beats:
        a = Image.new("RGBA", (720, 1280), (8, 22, 34, 255))
        b = Image.new("RGBA", (720, 1280), (8, 22, 34, 255))
        assert atlas_assets.draw_bolt_atlas_scene(ImageDraw.Draw(a), bid, pal, 0.10) is True
        assert atlas_assets.draw_bolt_atlas_scene(ImageDraw.Draw(b), bid, pal, 0.88) is True
        assert _mean_diff(a, b) > 0.6, f"{bid} did not animate meaningfully"

    wc_beats = (
        "wc_01_ocean_evaporation", "wc_02_vapor_ascent", "wc_03_cloud_condensation",
        "wc_04_wind_cloud_transport", "wc_05_rainfall_watershed", "wc_06_closed_loop",
    )
    for bid in wc_beats:
        a = Image.new("RGBA", (720, 1280), (8, 22, 34, 255))
        b = Image.new("RGBA", (720, 1280), (8, 22, 34, 255))
        assert atlas_assets.draw_water_cycle_atlas_scene(ImageDraw.Draw(a), bid, pal, 0.10) is True
        assert atlas_assets.draw_water_cycle_atlas_scene(ImageDraw.Draw(b), bid, pal, 0.88) is True
        assert _mean_diff(a, b) > 0.6, f"{bid} did not animate meaningfully"


def test_hero_reference_images_export_and_continuity_contract(tmp_path):
    scenes = [
        {"scene_number": i + 1, "narration": f"Scene {i + 1} tracks bolt B across the spreading ridge toward the trench.", "duration_seconds": 8.8}
        for i in range(9)
    ]
    ep = {"topic": "Follow the Bolt: How Slab Pull Moves Tectonic Plates", "scenes": scenes}
    res = atlas_assets.export_hero_reference_images(tmp_path, ep)
    assert res["domain"] == "tectonic_slab_pull"
    assert len(res["reference_assets"]) == 3
    for ref in res["reference_assets"]:
        p = tmp_path / ref["path"]
        assert p.is_file() and p.stat().st_size > 1000
        assert len(ref["sha256"]) == 64
    # Every scene inherits the exact same persistent reference image paths (max 3 for Veo 3.1)
    first_refs = scenes[0]["atlas_scene_spec"]["continuity"]["reference_images"]
    assert 1 <= len(first_refs) <= 3
    assert all(sc["atlas_scene_spec"]["continuity"]["reference_images"] == first_refs for sc in scenes)


# ---------------------------------------------------------------------------
# 2. Storyboard Contract & Domain / Universal-Domain Anti-Contamination Routing
# ---------------------------------------------------------------------------

def test_creative_director_attaches_section5_atlas_scene_spec():
    cd = CreativeDirector(llm=None, demo=True)
    sb = cd.execute({
        "topic": "Follow the Bolt: How Slab Pull Moves Continents",
        "script": {
            "title": "Follow the Bolt",
            "narration": (
                "How can two steel bolts fixed in solid seafloor rock drift apart? "
                "Put them on opposite sides of a mid-ocean spreading ridge. "
                "Follow Plate B across bathymetric seamounts toward the subduction trench. "
                "Look at the geological cross-section: the dense oceanic slab bends and sinks. "
                "Gravity pulls the descending slab downward, tugging the entire plate along. "
                "Even far out at sea, rock and bolt travel together through slab pull."
            ),
        },
        "target_duration_seconds": 80.0,
    })
    assert sb["atlas_visual_plan"]["domain"] == "tectonic_slab_pull"
    for sc in sb["scenes"]:
        spec = sc["atlas_scene_spec"]
        for key in (
            "scene_id", "narration", "duration_target_seconds", "domain",
            "visual_intent", "hero_subject", "supporting_objects", "environment",
            "spatial_relationships", "physical_action", "action_start_state",
            "action_end_state", "camera", "animation", "art_direction",
            "continuity", "scientific_constraints", "negative_constraints",
            "generation_prompt",
        ):
            assert key in spec, f"Missing {key} in atlas_scene_spec"


def test_all_6_domains_route_cleanly_without_cross_domain_contamination():
    cases = (
        ("Follow the Bolt: How Slab Pull Moves Tectonic Plates", "tectonic_slab_pull", "bolt_"),
        ("How Offshore Oil and Gas Platforms Produce Energy", "offshore_oil_gas", "offshore_"),
        ("How Petroleum Reservoirs Trap Oil and Natural Gas", "petroleum_reservoir", "res_"),
        ("How Do Satellites Stay in Orbit Without Running Out of Fuel?", "space_satellite", "sat_"),
        ("How Earthquakes Generate P-Waves and S-Waves", "earthquakes", "eq_"),
        ("How does ocean water rise into the sky and fall back as rain?", "water_cycle", "wc_"),
    )
    for topic, expected_family, prefix in cases:
        scenes = [
            {
                "scene_number": i + 1,
                "narration": f"Scene {i + 1} explains {topic} with clear physical motion.",
                "visual_plan": {"composition": f"c_{i}"},
                "timing": {"start": i * 13.0, "end": (i + 1) * 13.0, "duration": 13.0},
            }
            for i in range(6)
        ]
        ep = {"topic": topic, "scenes": scenes}
        shots = cinematic_2d.build_cinematic_shotlist(ep)
        assert ep["cinematic_storyboard"]["domain_family"] == expected_family
        assert len(shots) >= 22
        assert all(sh["shot_renderer"].startswith(prefix) for sh in shots), [sh["shot_renderer"] for sh in shots]
        forbidden = atlas_assets.FORBIDDEN_CROSS_DOMAIN_TOKENS.get(expected_family, ())
        for sh in shots:
            blob = f"{sh['shot_renderer']} {sh['focal_object']} {sh['environment']} {sh['visual_concept']}".lower()
            for bad in forbidden:
                assert bad not in blob, f"Contamination {bad} found in {expected_family}: {blob}"


# ---------------------------------------------------------------------------
# 3. Official Google Veo 3.1 Provider Adapter, Retries, Resume & Fail-Closed
# ---------------------------------------------------------------------------

def test_veo_official_payload_schemas_vertex_and_gemini(tmp_path):
    ref1 = tmp_path / "ref1.png"
    ref2 = tmp_path / "ref2.png"
    last_f = tmp_path / "last.png"
    for p in (ref1, ref2, last_f):
        Image.new("RGB", (64, 64), (20, 80, 120)).save(p, format="PNG")

    cfg = veo_provider.VeoConfig(
        provider="google_veo",
        model="veo-3.1-generate-001",
        google_cloud_project="demo-proj",
        google_cloud_location="us-central1",
        access_token="mock-token",
        max_cost_usd=20.0,
        paid_api_authorized=True,
    )
    prov = veo_provider.GoogleVeoProvider(cfg)
    v_payload = prov.build_predict_payload(
        prompt="Metallic hex bolt embedded in turquoise bathymetric rock",
        model_id="veo-3.1-generate-001",
        surface="vertex_ai",
        duration_seconds=6,
        aspect_ratio="9:16",
        resolution="720p",
        last_frame_path=last_f,
        reference_image_paths=[ref1, ref2],
        storage_uri="gs://demo-bucket/veo/",
    )
    inst = v_payload["instances"][0]
    assert v_payload["parameters"]["durationSeconds"] == 8  # referenceImages requires 8s on Veo 3.1
    assert v_payload["parameters"]["aspectRatio"] == "9:16"
    assert v_payload["parameters"]["storageUri"] == "gs://demo-bucket/veo/"
    # Verify exact Vertex AI schema gotchas: lowercase "asset" + direct lastFrame without extra image wrapper
    assert len(inst["referenceImages"]) == 2
    assert inst["referenceImages"][0]["referenceType"] == "asset"
    assert "bytesBase64Encoded" in inst["referenceImages"][0]["image"]
    assert "bytesBase64Encoded" in inst["lastFrame"] and "image" not in inst["lastFrame"]


def test_veo_orchestrator_mocked_lro_retry_resume_budget_and_fail_closed(tmp_path):
    sample_mp4 = _make_valid_test_mp4(tmp_path / "sample_veo.mp4", duration_s=2.0)
    mp4_b64 = base64.b64encode(sample_mp4.read_bytes()).decode("ascii")

    calls: list[tuple[str, str]] = []
    submit_count = {"n": 0}
    poll_count = {"n": 0}

    def fake_http(method: str, url: str, headers: dict, payload: dict | None, timeout: float):
        calls.append((method, url))
        if url.endswith(":predictLongRunning"):
            submit_count["n"] += 1
            # First submit fails with transient 503 -> must trigger bounded exponential backoff retry!
            if submit_count["n"] == 1:
                return 503, {"error": {"message": "Service temporarily unavailable"}}
            return 200, {"name": f"projects/p/locations/us-central1/operations/op_{submit_count['n']}"}
        if url.endswith(":fetchPredictOperation"):
            poll_count["n"] += 1
            if poll_count["n"] == 1:
                return 200, {"name": payload["operationName"], "done": False}
            return 200, {
                "name": payload["operationName"],
                "done": True,
                "response": {"videos": [{"bytesBase64Encoded": mp4_b64, "mimeType": "video/mp4"}]},
            }
        return 404, {"error": {"message": "unexpected url"}}

    slept: list[float] = []
    cfg = veo_provider.VeoConfig(
        provider="google_veo",
        model="veo-3.1-generate-001",
        google_cloud_project="demo-proj",
        google_cloud_location="us-central1",
        access_token="mock-token",
        max_cost_usd=5.0,
        paid_api_authorized=True,
        max_retries=2,
        base_backoff_seconds=1.0,
        poll_interval_seconds=0.1,
    )
    prov = veo_provider.GoogleVeoProvider(cfg, http_caller=fake_http, sleep_fn=slept.append)
    job_dir = tmp_path / "job_veo"
    orch = veo_provider.SceneGenerationOrchestrator(job_dir, provider=prov, job_id="job_veo")

    ep = {
        "topic": "Follow the Bolt",
        "scenes": [
            {"scene_number": 1, "narration": "Two metallic bolts fixed in solid rock.", "duration_seconds": 8.0},
            {"scene_number": 2, "narration": "They drift apart across a spreading ridge.", "duration_seconds": 8.0},
        ],
    }
    atlas_assets.export_hero_reference_images(job_dir, ep)

    # First run: scene 1 retries once on 503 then succeeds; scene 2 succeeds -> total cost 2 * $1.60 = $3.20 <= $5.00
    st1 = orch.run_episode(ep)
    assert st1["status"] == "APPROVED"
    assert st1["scenes"]["scene_01"]["state"] == "APPROVED"
    assert st1["scenes"]["scene_02"]["state"] == "APPROVED"
    assert slept[0] == 1.0  # exponential backoff ran
    submits_after_run1 = submit_count["n"]

    # Second run (resume): already APPROVED clips MUST NOT re-submit (zero duplicate cost!)
    st2 = orch.run_episode(ep)
    assert st2["status"] == "APPROVED"
    assert submit_count["n"] == submits_after_run1

    # Third test: budget ceiling blocks BEFORE HTTP dispatch and marks FAILED_INCOMPLETE (fail-closed!)
    cfg_tight = veo_provider.VeoConfig(
        provider="google_veo",
        model="veo-3.1-generate-001",
        google_cloud_project="demo-proj",
        google_cloud_location="us-central1",
        access_token="mock-token",
        max_cost_usd=0.50,  # below 1 clip ($1.60)
        paid_api_authorized=True,
    )
    prov_tight = veo_provider.GoogleVeoProvider(cfg_tight, http_caller=fake_http, sleep_fn=slept.append)
    orch_tight = veo_provider.SceneGenerationOrchestrator(tmp_path / "job_budget", provider=prov_tight)
    st_fail = orch_tight.run_episode(ep)
    assert st_fail["status"] == "FAILED_INCOMPLETE"
    assert st_fail["scenes"]["scene_01"]["error_class"] == "BUDGET_EXCEEDED"
    assert submit_count["n"] == submits_after_run1  # ZERO HTTP calls dispatched!


def test_veo_clip_compositing_via_render_chunk(tmp_path):
    """Verify approved Veo clip decodes, conforms to 720x1280 @ 24fps, and receives deterministic overlays."""
    clip = _make_valid_test_mp4(tmp_path / "veo_scene1.mp4", duration_s=2.0)
    frames = render._decode_veo_clip_frames(clip, target_frames=48)
    assert len(frames) == 48
    assert frames[0].size == (720, 1280)

    # Also verify GoogleWorkflows adapter readiness wrapper works without paid calls
    adapter = google_workflows.VeoOfficialApiAdapter()
    readiness = adapter.check_live_readiness()
    assert readiness["status"] in ("READY", "BLOCKED")
    assert "blockers" in readiness


# ---------------------------------------------------------------------------
# 4. Creative QA 4.0 Semantic Blocking Gate (Cross-Domain Contamination Block)
# ---------------------------------------------------------------------------

def test_creative_qa_4_blocks_unrelated_volcanic_ash_in_water_cycle():
    # Simulate the exact previous defect: a water-cycle episode whose shots leaked volcanic ash & bedrock!
    bad_shots = [
        {
            "shot_id": "S01_01",
            "shot_renderer": "composed:split_versus_compare:atmosphere_plume",
            "focal_object": "atmosphere_plume",
            "environment": "stratospheric_ash",
            "visual_concept": "stratospheric ash & pressure vessel",
            "is_generic_fallback": False,
            "narration_segment": "Sunlight warms the ocean and turns water into clouds.",
            "duration_seconds": 3.3,
            "camera": {"mode": "push_in"},
            "beats": [{"beat_index": 1}, {"beat_index": 2}],
            "beat_count": 2,
        }
    ]
    ctx = {
        "episode": {"topic": "How does ocean water rise into the sky and fall back as rain?"},
        "scenes": [{"scene_number": 1, "narration": "Sunlight warms the ocean and turns water into clouds."}],
        "cinematic_storyboard": {"domain_family": "water_cycle", "shots": bad_shots},
        "qa": {"probe": {"format": {"duration": "80.0"}, "streams": [{"codec_type": "video", "width": 720, "height": 1280}]}},
        "qa_scenes": [],
        "report": {"topic": "How does ocean water rise into the sky and fall back as rain?"},
    }
    dims = {
        "art_direction": {"status": "PASS", "evidence": [], "measurements": {"generic_composition_ratio": 0.0}},
        "kinetic_typography": {"status": "PASS", "evidence": [], "measurements": {"subtitle_band_ink": 0.1, "forbidden_headings_found": [], "opening_title_clean_exit": True}},
        "camera": {"status": "PASS", "evidence": [], "measurements": {"measured_motion_energy": {}, "motion_thresholds": {}}},
        "depth": {"status": "PASS", "evidence": [], "measurements": {"mean_edge_density_percent": 1.4, "layered_scenes": [1], "per_scene_panel_stats": {1: {}}}},
        "continuity": {"status": "PASS", "evidence": [], "measurements": {"subject_scene_ratio": 1.0}},
        "narration_synchronization": {"status": "PASS", "evidence": [], "measurements": {}},
        "informational_motion": {"status": "PASS", "evidence": [], "measurements": {}},
        "hook": {"status": "PASS", "evidence": [], "measurements": {}},
    }
    c3 = creative_qa._build_creative_qa_3(ctx, dims, {}, clean_fs=True)
    c4 = creative_qa._build_creative_qa_4(ctx, dims, c3, clean_fs=True)
    assert c4["status"] == "FAILED"
    assert "unrelated_visual_asset" in c4["blocking_failures"]
    fails, passed_n = creative_qa._apply_creative_qa_4_gate(dims, [], c4)
    assert "art_direction" in fails
    assert dims["art_direction"]["status"] == "FAIL"
    assert passed_n == 7
