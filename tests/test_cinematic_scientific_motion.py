"""Comprehensive verification suite for TerraMind Phases 0–F Visual Development Upgrade.

Tests:
  - Phase 0: Strict < 90s ceiling, calibrated 185-218 word range at speech_rate 0.92,
             zero obsolete 100-130s/95-135s/120s active defaults
  - Phase A: Cinematic Scientific Motion Design config, Minimal Character policy,
             Dark Navy / Cyan / Purple / White / Gold brand palette hierarchy,
             repositioned 2D Animator & <90s Editor contracts
  - Phase B: Unified motion_primitives single source of truth (no duplicated easing in
             render.py / cinematic_2d.py), deterministic curves & stagger
  - Phase C: Zero-loss CreativeDirector -> shotlist choreography bridge, continuous
             eased cameras, narrative-driven transitions, real pixel-distinct transitions
  - Phase D: All 12 expanded scientific visualization modules (Space, Physics, Energy,
             Biology, Chemistry, Timelines, Tech, Causal Loops) + Kinetic Typography
  - Phase E: 3-plane compositor + CameraVectorDraw zero-blur vector camera rendering
  - Phase F: Creative QA 3.1 Minimal Character pass (0 characters valid) + wired
             motion_craft_audit score >= 80
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw

from agents.animator import Animator
from agents.creative_director import CreativeDirector
from agents.editor import VideoEditor
from core.duration_policy import (
    DEFAULT_SPEECH_RATE,
    TARGET_WORDS_MAX,
    TARGET_WORDS_MIN,
    check_hard_duration_limit,
    estimate_narration_duration_seconds,
)
from integrations.audio_engine import MAX_DURATION_S
from production.water import (
    asset_library,
    camera_engine,
    cinematic_2d,
    creative_qa,
    episode as ep_mod,
    kinetic_text,
    motion_primitives,
    render,
    scientific_visuals,
    transition_engine,
)

ROOT = Path(__file__).resolve().parent.parent


def _mean_pixel_diff(im_a: Image.Image, im_b: Image.Image) -> float:
    diff = ImageChops.difference(im_a.convert("RGB"), im_b.convert("RGB"))
    hist = diff.histogram()
    total = 0.0
    count = 0
    for idx, freq in enumerate(hist):
        total += (idx % 256) * freq
        count += freq
    return total / max(1, count)


# ---------------------------------------------------------------------------
# Phase 0 — Strict < 90s Duration Hygiene & Word Calibration
# ---------------------------------------------------------------------------


def test_phase0_strict_under_90s_and_word_calibration():
    assert MAX_DURATION_S < 90.0
    assert TARGET_WORDS_MIN == 185
    assert TARGET_WORDS_MAX == 218
    assert check_hard_duration_limit(89.99)["passed"] is True
    assert check_hard_duration_limit(90.00)["passed"] is False
    assert check_hard_duration_limit(90.01)["passed"] is False

    # Calibrated word bounds at speech_rate 0.92 with natural 15-word sentences stay cleanly under 90s
    words_min_txt = " ".join(
        ["Gravity gently warps the fabric of spacetime around massive stars and guides planets along curved orbits."] * 12
    )  # 192 words, 12 natural sentences
    est_min = estimate_narration_duration_seconds(words_min_txt, speech_rate=DEFAULT_SPEECH_RATE, scene_count=6)
    assert 70.0 <= est_min["estimated_video_seconds"] < 90.0
    assert est_min["exceeds_hard_limit"] is False

    words_max_txt = " ".join(
        ["Orbital speed neatly balances inward gravitational pull so planets glide smoothly around their host star every year."] * 12
    )  # 204 words -> comfortably in 75-85s sweet spot, strictly < 90s
    est_max = estimate_narration_duration_seconds(words_max_txt, speech_rate=DEFAULT_SPEECH_RATE, scene_count=6)
    assert 75.0 <= est_max["estimated_video_seconds"] <= 85.0
    assert est_max["exceeds_hard_limit"] is False

    # Editor prompt no longer references obsolete 120-second format
    assert "120-second" not in VideoEditor.system_prompt
    assert "90" in VideoEditor.system_prompt


# ---------------------------------------------------------------------------
# Phase A — Creative Direction, Minimal Character & Brand Palette
# ---------------------------------------------------------------------------


def test_phaseA_settings_and_brand_palette_hierarchy():
    cfg = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    assert cfg["visual_style"] == "rich_illustrated_cartoon_explainer"
    assert cfg["visual_direction"] == "2d_cartoon_explainer"
    assert cfg["character_style"] == "recurring_guide"
    assert cfg["brand_palette"] == "adaptive_topic_palette"

    def _luma(hex_col: str) -> float:
        h = hex_col.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0

    # terramind_motion_navy preserves Dark Navy contrast; all adaptive palettes stay legible
    assert "terramind_motion_navy" in ep_mod.TOPIC_PALETTES
    navy = ep_mod.TOPIC_PALETTES["terramind_motion_navy"]
    assert int(navy["bg_top"][1:3], 16) < 35 and int(navy["ink"][1:3], 16) > 235
    for name, pal in ep_mod.TOPIC_PALETTES.items():
        for req_key in ("bg_top", "bg_bot", "primary", "secondary", "accent", "purple", "gold", "ink"):
            assert req_key in pal and str(pal[req_key]).startswith("#"), f"{name}.{req_key}"
        assert abs(_luma(pal["ink"]) - _luma(pal["bg_top"])) >= 0.30, f"{name} contrast"


def test_phaseA_creative_director_and_animator_motion_contracts():
    cd = CreativeDirector(llm=None, demo=True)
    sb = cd.execute({
        "topic": "How Does Gravity Bend Light?",
        "script": {
            "title": "How Does Gravity Bend Light?",
            "narration": (
                "Why can gravity bend a beam of light that has zero mass? "
                "Albert Einstein showed that massive stars warp the fabric of spacetime. "
                "Light simply follows the straightest path through that curved geometry. "
                "Near a galaxy cluster, spacetime acts like a giant cosmic lens. "
                "Astronomers use this gravitational lensing to observe galaxies billions of light years away. "
                "Gravity is not just a pull; it is the shape of space itself."
            ),
        },
        "target_duration_seconds": 80.0,
    })
    assert "Rich Illustrated Cartoon Explainer" in sb["visual_style"]
    assert sb["mascot_bible"]["character_policy"] == "recurring_guide"
    assert len(sb["scenes"]) == 6
    assert all(s.get("character_mode") in ("none", "recurring_guide", "minimal_context") for s in sb["scenes"])
    assert all(s.get("transition") for s in sb["scenes"])

    anim = Animator(llm=None, demo=True)
    plan = anim.execute({"storyboard": sb, "settings": {"fps": 24, "resolution": "720x1280"}})
    assert "Water 5.0" in plan["renderer"]
    assert "Blender" not in plan["renderer"]
    assert plan["scene_count"] == 6
    assert all(item.get("easing") and item.get("transition") for item in plan["scene_asset_plan"])


# ---------------------------------------------------------------------------
# Phase B — Unified Motion Primitives Single Source of Truth
# ---------------------------------------------------------------------------


def test_phaseB_unified_motion_primitives_wired():
    # render.py & cinematic_2d.py directly bind functions from motion_primitives (zero duplication)
    assert render._clamp01 is motion_primitives.clamp01
    assert render._ease_expo_out is motion_primitives.ease_out_expo
    assert render._ease_spring is motion_primitives.spring_damped
    assert render._tl_seg is motion_primitives.timeline_segment
    assert cinematic_2d._clamp01 is motion_primitives.clamp01
    assert cinematic_2d._ease_expo_out is motion_primitives.ease_out_expo
    assert cinematic_2d._ease_spring is motion_primitives.spring_damped
    assert cinematic_2d._tl is motion_primitives.timeline_segment

    for name, fn in motion_primitives.EASING_CURVES.items():
        assert fn(0.0) == pytest.approx(0.0, abs=1e-4), name
        assert fn(1.0) == pytest.approx(1.0, abs=1e-2), name


# ---------------------------------------------------------------------------
# Phase C — Camera Continuity & Narrative Transition Engine
# ---------------------------------------------------------------------------


def test_phaseC_zero_loss_choreography_bridge_and_minimal_characters():
    scenes = [
        {
            "scene_number": i,
            "narration": seg,
            "visual_description": f"Spacetime astrophysics diagram {i}",
            "camera": cam,
            "motion": f"Spacetime mesh warps cleanly in step {i}",
            "transition": tr,
            "character_mode": "none",
            "duration_estimate_seconds": 13.5,
        }
        for i, (seg, cam, tr) in enumerate([
            ("Why can gravity bend light across 10 billion light years of dark space?", "push-in into glowing spacetime mesh", "fade_in"),
            ("Massive stars curve spacetime downward like a deep gravitational funnel.", "tilt down into curved spacetime well", "zoom_through"),
            ("Unlike a solid lens, curved geometry deflects photons cleanly without glass.", "pan right along bending light rays", "wipe_left"),
            ("Inside a black hole accretion disk, relativistic jets carry intense energy.", "macro zoom detail into photon ring", "mask_reveal"),
            ("This cosmic lens connects ancient light to modern orbiting telescopes.", "track focus across orbital receivers", "match_cut"),
            ("Gravity is the dynamic geometry shaping the entire universe today.", "pull back to cosmic panorama", "dip_to_dark"),
        ], start=1)
    ]
    episode = {
        "topic": "How Does Gravity Bend Light?",
        "pillar": "science",
        "palette": ep_mod.select_topic_palette("How Does Gravity Bend Light?", "science"),
        "presentation_contract": {"character_style": "minimal", "visual_direction": "motion"},
        "scenes": scenes,
    }
    shots = cinematic_2d.build_cinematic_shotlist(episode)
    csb = episode["cinematic_storyboard"]

    assert 22 <= len(shots) <= 28
    # Pure space physics topic -> 0 characters under Minimal Character Design!
    assert csb["character_shots_count"] == 0
    assert csb["character_presence_ratio"] == 0.0
    assert csb["motion_craft_audit"]["craft_score"] >= 80.0
    assert csb["motion_craft_audit"]["status"] == "PASS"

    # CreativeDirector camera & transition directives flow to shot level
    scene_lead_shots = [sh for sh in shots if sh["shot_id"].endswith("_01")]
    assert any(sh["camera"]["camera_source"] == "creative_director_scene" for sh in scene_lead_shots)
    assert all(sh["camera"].get("easing") for sh in shots)
    assert all(sh["camera"]["continuity_linked"] for sh in shots[1:])
    assert all(sh.get("transition_reason") for sh in shots)
    # Zero consecutive identical transitions
    tr_seq = [sh["transition_in"] for sh in shots[1:]]
    assert all(tr_seq[i] != tr_seq[i - 1] for i in range(1, len(tr_seq)))


def test_phaseC_all_narrative_transitions_produce_distinct_visual_frames():
    prev_im = Image.new("RGB", (720, 1280), (12, 24, 56))
    ImageDraw.Draw(prev_im).ellipse((160, 340, 560, 740), fill=(34, 211, 238))
    cur_im = Image.new("RGB", (720, 1280), (24, 14, 52))
    ImageDraw.Draw(cur_im).rectangle((180, 360, 540, 720), fill=(245, 185, 66))

    plain_dissolve = transition_engine.render_transition_frame(prev_im, cur_im, 0.5, "dissolve")
    for kind in (
        "zoom_through", "match_cut", "mask_reveal", "whip_pan",
        "wipe_left", "wipe_up", "morph_dissolve", "dip_to_dark",
        "object_based_transition", "iris_zoom", "slide_pan",
    ):
        fr = transition_engine.render_transition_frame(prev_im, cur_im, 0.5, kind)
        assert fr.size == (720, 1280)
        assert _mean_pixel_diff(fr, prev_im) > 2.0, f"{kind} unchanged from prev"
        assert _mean_pixel_diff(fr, cur_im) > 2.0, f"{kind} unchanged from cur"
        # Morph, match_cut, mask_reveal, object_based_transition must genuinely differ from plain dissolve!
        if kind in ("morph_dissolve", "match_cut", "mask_reveal", "object_based_transition", "dip_to_dark"):
            assert _mean_pixel_diff(fr, plain_dissolve) > 1.5, f"{kind} collapsed to plain dissolve"


# ---------------------------------------------------------------------------
# Phase D — Expanded Scientific Visualizations & Kinetic Typography
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("obj_id", sorted(scientific_visuals.EXTENDED_SCIENTIFIC_OBJECTS.keys()))
def test_phaseD_all_12_scientific_visualizations_animate_meaningfully(obj_id):
    pal = ep_mod.TERRAMIND_BRAND_PALETTE
    frames = []
    for t in (0.1, 0.55, 0.92):
        im = Image.new("RGBA", (720, 1280), (7, 14, 32, 255))
        d = ImageDraw.Draw(im)
        handled = scientific_visuals.draw_extended_scientific_object(d, obj_id, 360, 540, 1.0, pal, t)
        assert handled is True
        frames.append(im.convert("RGB"))
    # Must draw real content and animate visibly across time
    assert _mean_pixel_diff(frames[0], frames[1]) > 0.25 or _mean_pixel_diff(frames[1], frames[2]) > 0.25


def test_phaseD_domain_routing_covers_space_bio_energy_physics_history():
    assert "orbital_planetary_system" in asset_library.select_domain_objects("Why Do Planets Orbit Stars?")
    assert "dna_double_helix" in asset_library.select_domain_objects("How Does DNA Encode Evolution?")
    assert "energy_flow_grid" in asset_library.select_domain_objects("How Does Renewable Energy Power Cities?")
    assert "force_vector_dynamics" in asset_library.select_domain_objects("How Do Newton's Laws of Physics Work?")
    assert "cinematic_era_timeline" in asset_library.select_domain_objects("How Did Ancient History Shape Printing?")


def test_phaseD_kinetic_typography_metric_and_clean_mp4_safety():
    metric = kinetic_text.extract_kinetic_callout("Light travels 300,000 km/s through empty space.", focal_label="Photon Wave")
    assert metric is not None and metric["kind"] == "metric"
    assert metric["target_value"] == 300000.0

    # Forbidden production headings are never emitted as callouts
    safe = kinetic_text.extract_kinetic_callout("Scene 01 hook mechanism part 1.", focal_label="HOOK")
    assert safe is None or all(b not in str(safe).lower() for b in ("hook", "part 1", "scene 01"))

    pal = ep_mod.TERRAMIND_BRAND_PALETTE
    base = Image.new("RGBA", (720, 1280), (7, 14, 32, 255))
    t_title = kinetic_text.render_kinetic_opening_title(base, "How Does Gravity Bend Light?", 0.9, pal)
    assert _mean_pixel_diff(base, t_title) > 0.2

    shot = {"narration_segment": "Light travels 300,000 km/s through vacuum.", "focal_object": "electromagnetic_wave_field"}
    f1 = kinetic_text.render_kinetic_shot_callout(base, shot, 0.20, pal)
    f2 = kinetic_text.render_kinetic_shot_callout(base, shot, 0.55, pal)
    assert _mean_pixel_diff(base, f2) > 0.05
    assert _mean_pixel_diff(f1, f2) > 0.01  # animated count-up changes pixels over time
    # Lower subtitle safe box (y: 1045..1190) remains completely untouched!
    assert _mean_pixel_diff(base.crop((40, 1045, 680, 1190)), f2.crop((40, 1045, 680, 1190))) == 0.0


# ---------------------------------------------------------------------------
# Phase E — 3-Plane Compositor + Vector Camera Performance
# ---------------------------------------------------------------------------


def test_phaseE_3plane_vector_compositor_renders_crisp_and_fast():
    pal = ep_mod.TERRAMIND_BRAND_PALETTE
    backdrop = render._build_story_backdrop(pal, "universal_concept_flow", "establishing", 1)
    shot = {
        "global_shot_number": 2,
        "shot_renderer": "composed:isometric_25d_mechanism:orbital_planetary_system:s2",
        "archetype": "isometric_25d_mechanism",
        "environment": "observatory_dome",
        "focal_object": "orbital_planetary_system",
        "secondary_object": "gravity_spacetime_well",
        "lighting_preset": "lab_cyan_glow",
        "character": None,
        "character_staging": "none_subject_focus",
        "narration_segment": "Planets orbit at 30 km/s around their parent star.",
        "camera": camera_engine.build_continuous_camera("push_in", narrative_purpose="mechanism"),
    }
    scene = {"scene_number": 1, "visual_plan": {"shots": [shot]}, "timing": {"subtitle_cues": []}}
    episode = {"topic": "Orbital Mechanics", "palette": pal, "scenes": [scene]}

    t0 = time.perf_counter()
    f0 = render._render_cinematic_shot_frame(backdrop, episode, scene, 0, shot, 0.1, 3.2, 3.2)
    f1 = render._render_cinematic_shot_frame(backdrop, episode, scene, 0, shot, 0.85, 5.2, 5.2)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0 / 2.0

    assert f0.size == (720, 1280) and f1.size == (720, 1280)
    assert _mean_pixel_diff(f0, f1) > 1.5
    # CPU-friendly performance envelope on Intel i7-8650U
    assert elapsed_ms < 250.0, f"Single frame took {elapsed_ms:.1f} ms"


# ---------------------------------------------------------------------------
# Phase F — Creative QA 3.1 Minimal Character & Motion Craft Alignment
# ---------------------------------------------------------------------------


def test_phaseF_creative_qa_31_passes_zero_character_motion_episode():
    shots = [
        {
            "shot_id": f"S{(i // 4) + 1:02d}_{(i % 4) + 1:02d}",
            "duration_seconds": 3.3,
            "shot_renderer": f"composed:arch_{i}:orbital_planetary_system:s{i+1}",
            "shot_variant": 0,
            "is_generic_fallback": False,
            "character": None,
            "narration_segment": "Orbital velocity keeps planets moving cleanly.",
            "camera": {"mode": ("push_in", "pan_right", "zoom_detail", "pull_back")[i % 4], "easing": "ease_out_cubic"},
            "transition_in": "fade_in" if i == 0 else ("zoom_through", "match_cut", "mask_reveal", "whip_pan")[i % 4],
            "motion_description": "animated orbital mechanics",
            "beats": [{"beat_index": 1}, {"beat_index": 2}],
            "beat_count": 2,
        }
        for i in range(24)
    ]
    ctx = {
        "cinematic_storyboard": {
            "visual_direction": "motion",
            "character_style": "minimal",
            "creative_direction": "Cinematic Scientific Motion Design (Motion · Minimal Character)",
            "domain_family": "universal",
            "shots": shots,
        },
        "scenes": [],
        "qa": {
            "probe": {
                "format": {"duration": "79.20"},
                "streams": [{"codec_type": "video", "width": 720, "height": 1280}],
            }
        },
        "qa_scenes": [],
    }
    dims = {
        "art_direction": {"measurements": {"generic_composition_ratio": 0.0}},
        "kinetic_typography": {"measurements": {"subtitle_band_ink": 0.12, "forbidden_headings_found": [], "opening_title_clean_exit": True}},
        "camera": {"measurements": {"measured_motion_energy": {}, "motion_thresholds": {}}},
        "depth": {"measurements": {"layered_scenes": [1, 2, 3], "per_scene_panel_stats": {1: {}, 2: {}, 3: {}}}},
        "continuity": {"measurements": {"subject_scene_ratio": 1.0}},
    }
    cqa3 = creative_qa._build_creative_qa_3(ctx, dims, {}, clean_fs=True)
    targets = cqa3["acceptance_targets"]
    assert targets["within_90s_hard_limit"] is True
    assert targets["character_consistent"] is True  # 0 characters is VALID under Minimal Character Design!
    assert targets["motion_craft_pass"] is True
    assert cqa3["metrics"]["motion_craft_score"] >= 80.0


def test_regression_satellites_and_ice_avoid_generic_universal_concept_flow(tmp_path):
    """Regression test for live QA_CREATIVE failure on 'How Do Satellites Stay in Orbit Without Running Out of Fuel?'."""
    takes = []
    for i in range(1, 7):
        tp = tmp_path / f"take{i}.wav"
        tp.write_bytes(b"RIFF" + bytes([i]) * 64)
        takes.append(tp)

    sat_sb = {
        "scenes": [
            {"scene_number": 1, "narration_segment": "Imagine you're watching a satellite orbiting Earth. But what keeps it there?",
             "visual_description": "Orbital dance of a satellite around Earth", "motion": "satellite orbit diagram with orbital velocity vectors", "camera": "pan_right"},
            {"scene_number": 2, "narration_segment": "The answer lies in the laws of physics. Imagine you're on a swing pushing off.",
             "visual_description": "Satellite swing analogy", "motion": "orbital velocity vectors and angular momentum", "camera": "push_in"},
            {"scene_number": 3, "narration_segment": "Satellites have a special speed called orbital velocity that keeps them in orbit.",
             "visual_description": "Satellite orbit in space", "motion": "satellite orbit diagram with orbital velocity vectors", "camera": "pan_left"},
            {"scene_number": 4, "narration_segment": "Instead, they rely on angular momentum, like a spinning top that keeps spinning.",
             "visual_description": "Satellite angular momentum", "motion": "angular momentum diagram with spinning top and satellite orbit", "camera": "tilt_down"},
            {"scene_number": 5, "narration_segment": "For satellites, this means they stay in orbit without needing extra fuel.",
             "visual_description": "Satellite orbit without fuel", "motion": "satellite orbit diagram with orbital velocity vectors", "camera": "pan_right"},
            {"scene_number": 6, "narration_segment": "Simple concepts like angular momentum keep satellites high in the sky.",
             "visual_description": "Satellite orbit and maintenance", "motion": "satellite orbit diagram with orbital velocity vectors", "camera": "pull_back"},
        ]
    }
    ep_sat = ep_mod.build_episode(
        topic="How Do Satellites Stay in Orbit Without Running Out of Fuel?",
        pillar="technology",
        research_note="Orbital velocity and angular momentum.",
        storyboard=sat_sb,
        script_title="How Do Satellites Stay in Orbit?",
        takes=takes,
        source="https://example.org/orbital-mechanics",
    )
    comps_sat = [sc["visual_plan"]["composition"] for sc in ep_sat["scenes"]]
    assert "universal_concept_flow" not in comps_sat, comps_sat
    assert len(set(comps_sat)) >= 3
    assert all(c in render._STORY_COMPOSITORS for c in comps_sat)

    ice_sb = {
        "scenes": [
            {"scene_number": 1, "narration_segment": "Why does ice float when almost every other solid sinks?",
             "visual_description": "Ice cubes floating in liquid water", "motion": "density comparison", "camera": "push_in"},
            {"scene_number": 2, "narration_segment": "When water cools, molecules slow down and pack closer together.",
             "visual_description": "Water molecules cooling", "motion": "molecular motion slowing", "camera": "pan_right"},
            {"scene_number": 3, "narration_segment": "Below freezing, hydrogen bonds lock water molecules into an open hexagonal crystal lattice.",
             "visual_description": "Hexagonal ice crystal lattice", "motion": "lattice expansion", "camera": "zoom_detail"},
            {"scene_number": 4, "narration_segment": "That open crystal structure leaves empty space so ice is less dense than liquid water.",
             "visual_description": "Open lattice vs liquid packing", "motion": "density vector comparison", "camera": "pan_left"},
            {"scene_number": 5, "narration_segment": "Buoyant force pushes the lighter ice upward to the surface.",
             "visual_description": "Upward buoyant force vectors on ice", "motion": "force vector dynamics", "camera": "tilt_down"},
            {"scene_number": 6, "narration_segment": "Floating ice insulates lakes and oceans, protecting aquatic life underneath.",
             "visual_description": "Frozen lake surface ecosystem", "motion": "thermal equilibrium", "camera": "pull_back"},
        ]
    }
    ep_ice = ep_mod.build_episode(
        topic="Why Does Ice Float When Almost Every Other Solid Sinks?",
        pillar="science",
        research_note="Hydrogen bonding hexagonal crystal lattice.",
        storyboard=ice_sb,
        script_title="Why Does Ice Float?",
        takes=takes,
        source="https://example.org/ice-density",
    )
    comps_ice = [sc["visual_plan"]["composition"] for sc in ep_ice["scenes"]]
    assert comps_ice.count("universal_concept_flow") <= 1, comps_ice
    assert len(set(comps_ice)) >= 3
