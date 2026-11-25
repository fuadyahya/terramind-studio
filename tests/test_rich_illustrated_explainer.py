"""Comprehensive test suite for TerraMind Water 5.0 Rich Illustrated Cartoon Explainer."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from production.water import (  # noqa: E402
    asset_library,
    camera_engine,
    cinematic_2d,
    creative_qa,
    episode as ep_mod,
    gpu_backend,
    illustrated_assets,
    illustrated_characters,
    visual_style_selector,
)


def _mean_diff(a: Image.Image, b: Image.Image) -> float:
    diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
    stat = ImageStat.Stat(diff)
    return sum(stat.mean) / 3.0


def test_adaptive_palettes_and_topic_domains():
    cfg = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    assert cfg["visual_style"] == "rich_illustrated_cartoon_explainer"
    assert cfg["visual_direction"] == "2d_cartoon_explainer"
    assert cfg["character_style"] == "recurring_guide"
    assert cfg["illustration_detail"] == "rich_illustrated_assets"
    assert cfg["animation_style"] == "story_driven"
    assert cfg["color_system"] == "adaptive_palette"

    pal_offshore = ep_mod.select_topic_palette("How Offshore Oil and Gas Platforms Produce Hydrocarbons")
    pal_res = ep_mod.select_topic_palette("How Oil and Gas Collect Inside a Petroleum Reservoir")
    pal_sat = ep_mod.select_topic_palette("How Do Satellites Stay in Orbit Without Running Out of Fuel?")
    pal_seis = ep_mod.select_topic_palette("How Seismic P-Waves and S-Waves Move Through Earth")
    assert pal_offshore["name"] != pal_sat["name"]
    assert pal_res["name"] != pal_sat["name"]
    assert pal_seis["name"] != pal_offshore["name"]
    assert "terramind_motion_navy" in ep_mod.TOPIC_PALETTES


def test_recurring_guide_characters_views_poses_and_subtitle_safe_framing():
    reg = illustrated_characters.ILLUSTRATED_CHARACTER_REGISTRY
    for req_id in ("oil_gas_guide", "geologist_guide", "aerospace_guide", "science_guide", "historical_guide"):
        assert req_id in reg
        assert reg[req_id]["reusable"] is True
        assert reg[req_id]["views"] == ["front", "three_quarter", "side"]

    assert illustrated_characters.select_guide_for_topic("Offshore Oil & Gas Drilling Platform")[0] == "oil_gas_guide"
    assert illustrated_characters.select_guide_for_topic("Petroleum Reservoir Porous Sandstone Strata")[0] == "geologist_guide"
    assert illustrated_characters.select_guide_for_topic("Seismic Fault Earthquake Waves")[0] == "geologist_guide"
    assert illustrated_characters.select_guide_for_topic("Satellite Orbit Angular Momentum")[0] == "aerospace_guide"

    # Bust foreground terminates cleanly at anchor_y=1015 so subtitle zone y>=1035 stays clear
    for view in ("front", "three_quarter", "side"):
        im = Image.new("RGBA", (720, 1280), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        illustrated_characters.draw_illustrated_guide(
            d,
            "oil_gas_guide",
            cx=130.0,
            anchor_y=1015.0,
            scale=1.05,
            t=0.45,
            framing="bust_foreground",
            view=view,
            action="pointing_diagram",
            expression="explaining",
            prop="industrial_tablet",
        )
        # Upper character pixels exist, lower subtitle strip y>=1025 remains clean
        upper_alpha = im.crop((40, 720, 260, 1015)).getchannel("A")
        lower_alpha = im.crop((0, 1025, 720, 1280)).getchannel("A")
        assert upper_alpha.getbbox() is not None
        assert lower_alpha.getbbox() is None, f"bust_foreground leaked into subtitle band for view={view}"

    # Full-body walking frames animate cleanly across t
    f0 = Image.new("RGBA", (720, 1280), (20, 30, 45, 255))
    f1 = Image.new("RGBA", (720, 1280), (20, 30, 45, 255))
    illustrated_characters.draw_illustrated_guide(
        ImageDraw.Draw(f0), "geologist_guide", 220.0, 960.0, 1.0, 0.10,
        framing="full_body", view="three_quarter", action="walking", expression="curious",
    )
    illustrated_characters.draw_illustrated_guide(
        ImageDraw.Draw(f1), "geologist_guide", 260.0, 960.0, 1.0, 0.72,
        framing="full_body", view="three_quarter", action="walking", expression="amazed",
    )
    assert _mean_diff(f0, f1) > 0.5

    # Character presence helper respects both recurring_guide and minimal/none
    assert illustrated_characters.should_include_guide_character(
        "Imagine how an engineer operates this offshore platform",
        "character_cutaway_brief",
        character_style="recurring_guide",
        purpose="hook",
    ) is True
    assert illustrated_characters.should_include_guide_character(
        "Porous sandstone pores",
        "reservoir_porous_rock_macro",
        character_style="recurring_guide",
    ) is False
    assert illustrated_characters.should_include_guide_character(
        "Imagine this rig",
        "character_cutaway_brief",
        character_style="none",
    ) is False


def test_all_18_illustrated_assets_environments_and_rough_primitives_animate():
    assert len(illustrated_assets.ANIMATION_BEHAVIORS) == 16
    assert len(illustrated_assets.ILLUSTRATED_ASSET_CATALOG) == 18

    pal = ep_mod.select_topic_palette("Offshore Oil & Gas")

    # Test all 6 rich environments + upper cloud band guardrail (luma <= 210 in y=108..215)
    envs = (
        "offshore_ocean_day",
        "onshore_facility_day",
        "subsurface_geology_cutaway",
        "deep_space_earth_horizon",
        "seismic_valley_surface",
        "control_room_console",
    )
    for env_id in envs:
        im = Image.new("RGBA", (720, 1280), (15, 25, 42, 255))
        illustrated_assets.draw_illustrated_environment(ImageDraw.Draw(im), env_id, pal, 520.0, 0.45)
        band = im.crop((80, 110, 640, 212)).convert("L")
        mean_luma = ImageStat.Stat(band).mean[0]
        assert mean_luma < 208.0, f"env {env_id} sky band too bright ({mean_luma})"

    # Render & verify motion delta across every single one of the 18 catalog assets
    for obj_id, spec in illustrated_assets.ILLUSTRATED_ASSET_CATALOG.items():
        fn = (
            illustrated_assets.draw_illustrated_industrial_object
            if spec["category"] == "industrial"
            else illustrated_assets.draw_illustrated_scientific_object
        )
        im_a = Image.new("RGBA", (720, 1280), (14, 24, 38, 255))
        im_b = Image.new("RGBA", (720, 1280), (14, 24, 38, 255))
        ok_a = fn(ImageDraw.Draw(im_a), obj_id, pal, 0.12)
        ok_b = fn(ImageDraw.Draw(im_b), obj_id, pal, 0.84)
        assert ok_a is True and ok_b is True, f"asset {obj_id} failed to render"
        diff = _mean_diff(im_a, im_b)
        assert diff > 0.5, f"asset {obj_id} did not animate meaningfully (diff={diff:.3f})"

    # Rough.js primitives draw visible ink
    im_r = Image.new("RGBA", (720, 1280), (16, 26, 40, 255))
    dr = ImageDraw.Draw(im_r)
    illustrated_assets.rough_rect(dr, 80, 300, 640, 560, fill_hex="#182C46", stroke_hex="#22D3EE", hachure=True)
    illustrated_assets.rough_ellipse(dr, 360, 720, 140, 85, stroke_hex="#F59E0B")
    illustrated_assets.rough_line(dr, 120, 860, 600, 860, "#FACC15", width=4)
    assert _mean_diff(im_r, Image.new("RGBA", (720, 1280), (16, 26, 40, 255))) > 1.0


def test_zero_cross_domain_leakage_across_satellite_offshore_reservoir_seismic():
    sat_topic = "How Do Satellites Stay in Orbit Without Running Out of Fuel?"
    sat_env = asset_library.select_environment_for_topic(sat_topic, "")
    assert sat_env == "deep_space_earth_horizon"
    sat_objs = asset_library.select_domain_objects(sat_topic)
    forbidden = ("wellhead", "wellbore", "drilling", "offshore", "reservoir", "seismic", "fault_rupture")
    assert all(not any(bad in o for bad in forbidden) for o in sat_objs)

    off_topic = "How Offshore Oil and Gas Platforms Extract Hydrocarbons"
    assert asset_library.select_environment_for_topic(off_topic, "") == "offshore_ocean_day"
    res_topic = "How Petroleum Reservoirs Trap Oil and Natural Gas Underground"
    assert asset_library.select_environment_for_topic(res_topic, "") == "subsurface_geology_cutaway"
    eq_topic = "How Earthquakes Generate Fast P-Waves and Shear S-Waves"
    assert asset_library.select_environment_for_topic(eq_topic, "") == "seismic_valley_surface"


def test_visual_story_planner_and_style_selector():
    adapters = visual_style_selector.probe_optional_render_adapters()
    assert adapters["illustrated_cartoon_2d"]["available"] is True
    assert adapters["rough_sketch_2d"]["available"] is True
    assert adapters["scientific_diagram_2d"]["available"] is True

    shot_sketch = {
        "shot_renderer": "eq_particle_mechanics",
        "focal_object": "seismic_particle_mechanics_illustrated",
        "environment": "seismic_valley_surface",
        "main_subject": "P-Wave vs S-Wave particle motion",
        "narration_segment": "Notice how longitudinal rock compression pushes forward while transverse shear shakes sideways.",
        "camera": {"mode": "static_reveal"},
        "transition_in": "wipe_right",
        "transition_out": "cross_dissolve",
        "character": None,
    }
    plan = visual_style_selector.build_visual_event_plan(shot_sketch, "Earthquake Seismic Waves")
    assert plan["render_backend"]["requested_backend"] == "rough_sketch_2d"
    assert plan["render_backend"]["active_backend"] == "rough_sketch_2d"
    assert plan["animation_behavior"] == "transforming"
    assert "longitudinal" not in plan["character_role"]


def _spawn_postprocess_worker(_: int) -> str:
    src = Image.new("RGB", (720, 1280), (40, 80, 120))
    _, tag = gpu_backend.postprocess_frame(src, mood="offshore_daylight", t=0.5)
    return tag


def test_gpu_backend_cpu_fallback_orientation_and_benchmark(monkeypatch):
    import concurrent.futures
    import multiprocessing

    # Force CPU fallback and confirm upright colors are preserved
    monkeypatch.setenv("TERRAMIND_DISABLE_GPU", "1")
    src = Image.new("RGB", (720, 1280), (0, 0, 0))
    d = ImageDraw.Draw(src)
    d.rectangle((0, 0, 720, 640), fill=(210, 40, 38))
    d.rectangle((0, 640, 720, 1280), fill=(24, 75, 206))
    cpu_out, cpu_tag = gpu_backend.postprocess_frame(src, mood="offshore_daylight", t=0.5)
    assert cpu_tag == "cpu_pillow"
    assert cpu_out.getpixel((360, 100))[0] > 170
    assert cpu_out.getpixel((360, 1180))[2] > 160

    # Clear env and run real hardware probe + short benchmark + spawn worker safety check
    monkeypatch.delenv("TERRAMIND_DISABLE_GPU", raising=False)
    bench = gpu_backend.benchmark_cpu_vs_gpu(8)
    assert bench["frames_tested"] == 8
    assert bench["cpu_postprocess"]["fps"] > 0
    if bench["gpu_opengl_shader"]["available"]:
        assert bench["gpu_opengl_shader"]["fps"] > 0
        out_gpu, tag_gpu = gpu_backend.postprocess_frame(src, mood="offshore_daylight", t=0.5)
        assert tag_gpu.startswith("opengl_gpu:")
        assert out_gpu.getpixel((360, 100))[0] > 170
        assert out_gpu.getpixel((360, 1180))[2] > 160

        # Regression test: spawned workers initialize independent OpenGL contexts after parent init
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=2, mp_context=multiprocessing.get_context("spawn")
        ) as pool:
            tags = list(pool.map(_spawn_postprocess_worker, [1, 2]))
        assert all(t.startswith("opengl_gpu:") for t in tags), tags

        # Regression test: forked children safely fall back to CPU instead of SIGABRTing D3D12
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=1, mp_context=multiprocessing.get_context("fork")
        ) as pool:
            fork_tags = list(pool.map(_spawn_postprocess_worker, [1]))
        assert fork_tags == ["cpu_pillow"], fork_tags


def test_creative_qa_32_and_strict_under_90s_policy():
    shots = [
        {
            "shot_index": i + 1,
            "shot_renderer": f"offshore_shot_{i}",
            "shot_variant": i % 3,
            "is_generic_fallback": False,
            "narration_segment": f"Offshore platform processes oil and gas in stage {i + 1}.",
            "main_subject": "Offshore platform stages",
            "visual_concept": "Offshore hydrocarbons",
            "duration_seconds": 3.25,
            "camera": {"mode": ("push_in", "pan_right", "follow_target", "cutaway_reveal")[i % 4]},
            "transition_in": ("cross_dissolve", "zoom_morph", "wipe_left", "flash_cut")[i % 4],
            "character": {"id": "oil_gas_guide", "action": "pointing_diagram"} if i % 2 == 0 else None,
            "motion_description": "drilling and separating hydrocarbons",
            "beats": [{"beat_index": 1}, {"beat_index": 2}],
            "beat_count": 2,
        }
        for i in range(24)
    ]
    # Distinct scene frames to verify real dHash scene_diversity computation
    frame_sets = {}
    for sn in range(1, 7):
        im = Image.new("RGB", (720, 1280), (20 * sn % 200, 40 * sn % 220, 60 * sn % 240))
        d = ImageDraw.Draw(im)
        d.rectangle((60 * sn, 180 + sn * 70, 260 + 50 * sn, 560 + sn * 60), fill=(250, 200 - sn * 25, 60))
        frame_sets[sn] = [im, im, im]

    dims = {
        "art_direction": {"measurements": {"generic_composition_ratio": 0.0}},
        "kinetic_typography": {"measurements": {"subtitle_band_ink": 0.12, "forbidden_headings_found": [], "opening_title_clean_exit": True}},
        "camera": {"measurements": {"measured_motion_energy": {}, "motion_thresholds": {}}},
        "depth": {"measurements": {"layered_scenes": [1, 2, 3, 4, 5, 6], "per_scene_panel_stats": {i: {} for i in range(1, 7)}}},
        "continuity": {"measurements": {"subject_scene_ratio": 1.0}},
    }

    def _run_score(duration_str: str) -> dict:
        ctx = {
            "cinematic_storyboard": {
                "visual_direction": "2d_cartoon_explainer",
                "character_style": "recurring_guide",
                "illustration_detail": "rich_illustrated_assets",
                "animation_style": "story_driven",
                "creative_direction": "Rich Illustrated Cartoon Explainer",
                "domain_family": "offshore_oil_gas",
                "shots": shots,
            },
            "scenes": [],
            "qa": {"probe": {"format": {"duration": duration_str}, "streams": [{"codec_type": "video", "width": 720, "height": 1280}]}},
            "qa_scenes": [],
        }
        return creative_qa._build_creative_qa_3(ctx, dims, {}, clean_fs=True, frame_sets=frame_sets)

    ok_card = _run_score("89.99")
    assert ok_card["standard"] == "TerraMind Creative QA 3.2"
    assert ok_card["acceptance_targets"]["within_90s_hard_limit"] is True
    assert ok_card["acceptance_targets"]["character_consistent"] is True
    assert len(ok_card["visual_quality_assessment"]["criteria"]) == 10
    assert ok_card["visual_quality_assessment"]["criteria"]["duration_policy"]["pass"] is True
    assert ok_card["visual_quality_assessment"]["criteria"]["scene_diversity"]["mean_pairwise_dhash_dissimilarity"] is not None
    assert ok_card["generic_fallback_audit"]["pass"] is True

    fail_card = _run_score("90.01")
    assert fail_card["acceptance_targets"]["within_90s_hard_limit"] is False
    assert fail_card["visual_quality_assessment"]["criteria"]["duration_policy"]["pass"] is False


def test_cinematic_shotlist_builds_illustrated_arcs_for_all_4_topics():
    topics = (
        ("How Offshore Oil and Gas Production Works", "offshore_oil_gas"),
        ("How Petroleum Reservoirs Store Oil and Gas", "petroleum_reservoir"),
        ("How Do Satellites Stay in Orbit Without Running Out of Fuel?", "space_satellite"),
        ("How Earthquake Seismic P-Waves and S-Waves Travel", "earthquakes"),
    )
    for topic, expected_family in topics:
        scenes = []
        for idx in range(6):
            t0 = idx * 13.0
            scenes.append({
                "scene_number": idx + 1,
                "narration_segment": f"Scene {idx + 1} explains {topic} with clear drilling pipeline orbit fault wave mechanisms.",
                "visual_plan": {"composition": f"comp_{idx}", "domain": "SCIENCE & TECHNOLOGY"},
                "timing": {"start": t0, "end": t0 + 13.0, "duration": 13.0},
            })
        ep = {"topic": topic, "scenes": scenes, "character_style": "recurring_guide"}
        shots = cinematic_2d.build_cinematic_shotlist(ep)
        csb = ep["cinematic_storyboard"]
        assert csb["domain_family"] == expected_family
        assert 22 <= len(shots) <= 36
        assert all(not sh["is_generic_fallback"] for sh in shots)
        assert all("visual_event_plan" in sh for sh in shots)
