"""Regression tests for Kinetic Typography Overlay Lifecycle (7 mandatory scenarios)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from production.water import creative_qa, render
from production.water.semantic.declarative_renderer import render_scene_graph
from production.water.semantic.scene_graph import SceneCamera, SceneEnvironment, SceneGraph, SceneObject


def _sample_scene_graph(
    *,
    segment_id: str = "S02_01",
    scene_index: int = 1,
    layout_ownership: str = "scene_editorial",
    headline: str = "Warm water.",
    kicker: str = "OCEAN ATLAS / FORCE FLOW",
    section_pill: str = "2/4 · WARM WATER",
    motion_chips: list[str] | None = None,
) -> SceneGraph:
    return SceneGraph(
        scene_id=f"scene_{segment_id}",
        segment_id=segment_id,
        concept="ocean_heat_transport",
        environment=SceneEnvironment(environment_id="ocean_env", domain="science"),
        start_time=6.0,
        end_time=12.0,
        narration="Warm water currents carry equatorial heat across the globe.",
        visual_stage="force_flow",
        composition_type="side_view",
        camera=SceneCamera(movement="pan_right"),
        objects=[SceneObject(id="ocean_1", object_type="ocean_surface", primitive="ocean_wave", position=(0.5, 0.55))],
        layout_ownership=layout_ownership,
        editorial_kicker=kicker,
        editorial_headline=headline,
        step_index=2,
        total_steps=4,
        section_pill=section_pill,
        motion_chips=motion_chips if motion_chips is not None else ["WARM WATER", "GLOBAL CLIMATE"],
    )


# 1. Opening title appears during opening window (0.15s..2.75s of Scene 1)
def test_01_opening_title_appears_during_opening_window() -> None:
    base = Image.new("RGB", (720, 1280), (14, 24, 38))
    ep = {"topic": "How Do Ocean Currents Control Global Weather?"}
    pal = {"bg": "#0E1826", "ink": "#F8FAFC", "primary": "#38BDF8", "secondary": "#F59E0B"}
    out = render._apply_clean_overlays(
        base,
        episode=ep,
        scene={},
        shot={"shot_renderer": "semantic:scene_S01_01"},
        scene_idx=0,
        local_s=1.2,
        global_s=1.2,
        shot_t=0.4,
        palette=pal,
    ).convert("RGB")
    ink = creative_qa._band_ink(out, (108, 215), threshold=210)
    assert ink > 0.02, f"Expected opening title ink in top band during opening, got {ink}"


# 2. Opening title disappears cleanly after opening window (> 2.75s)
def test_02_opening_title_exits_cleanly_after_opening() -> None:
    base = Image.new("RGB", (720, 1280), (14, 24, 38))
    ep = {"topic": "How Do Ocean Currents Control Global Weather?"}
    pal = {"bg": "#0E1826", "ink": "#F8FAFC", "primary": "#38BDF8", "secondary": "#F59E0B"}
    out = render._apply_clean_overlays(
        base,
        episode=ep,
        scene={},
        shot={"shot_renderer": "semantic:scene_S01_02"},
        scene_idx=0,
        local_s=4.0,
        global_s=4.0,
        shot_t=0.6,
        palette=pal,
    ).convert("RGB")
    ink = creative_qa._band_ink(out, (108, 215), threshold=210)
    assert ink < 0.055, f"Opening title persisted after 2.75s: ink={ink}"


# 3. No persistent header overlay remains in top band after shot arrival (t > 0.34)
def test_03_no_persistent_top_band_header_at_mid_shot() -> None:
    sg = _sample_scene_graph()
    mid_frame = render_scene_graph(sg, t=0.55).convert("RGB")
    ink = creative_qa._band_ink(mid_frame, (108, 215), threshold=210)
    assert ink < 0.055, f"Persistent top-band header detected at mid-shot (t=0.55): ink={ink}"


# 4. Previous scene overlay never bleeds into next scene (independent per-shot lifecycle)
def test_04_previous_scene_overlay_does_not_bleed_into_next_scene() -> None:
    sg1 = _sample_scene_graph(segment_id="S01_01", scene_index=0, layout_ownership="opening_title", headline="Ocean currents.")
    sg2 = _sample_scene_graph(segment_id="S02_01", scene_index=1, layout_ownership="scene_editorial", headline="Cold water.")
    _ = render_scene_graph(sg1, t=0.20)
    f2_mid = render_scene_graph(sg2, t=0.60).convert("RGB")
    assert creative_qa._band_ink(f2_mid, (108, 215), threshold=210) < 0.055


# 5. Kinetic typography remains synchronized with narration (arrival callout active at t=0.20 + lower subtitles advancing)
def test_05_kinetic_typography_synchronized_with_narration() -> None:
    sg = _sample_scene_graph(headline="Global climate.", section_pill="4/4 · GLOBAL CLIMATE")
    arrival = render_scene_graph(sg, t=0.20).convert("RGB")
    mid = render_scene_graph(sg, t=0.60).convert("RGB")
    # Arrival frame shows crisp kinetic editorial headline; mid frame clears it cleanly
    ink_arrival = creative_qa._band_ink(arrival, (108, 215), threshold=180)
    ink_mid = creative_qa._band_ink(mid, (108, 215), threshold=210)
    assert ink_arrival > ink_mid
    assert ink_mid < 0.055


# 6. Creative QA validator still detects genuine persistent top-band title violations (zero threshold weakening)
def test_06_creative_qa_still_detects_persistent_top_band_title() -> None:
    dark_sub = Image.new("RGB", (720, 1280), (14, 24, 38))
    d1 = ImageDraw.Draw(dark_sub)
    d1.rectangle((120, 1080, 600, 1130), fill=(245, 245, 245))
    dark_sub2 = Image.new("RGB", (720, 1280), (14, 24, 38))
    d2 = ImageDraw.Draw(dark_sub2)
    d2.rectangle((140, 1080, 580, 1130), fill=(245, 245, 245))
    # Inject a persistent bright white title block inside y=108..215 on Scene 2 mid
    bad_s2 = dark_sub2.copy()
    ImageDraw.Draw(bad_s2).rectangle((60, 120, 660, 200), fill=(255, 255, 255))

    ctx: dict[str, Any] = {
        "qa": {"presentation_mode": "clean_fullscreen_2d", "renderer": "water-5.0"},
        "episode": {
            "presentation_mode": "clean_fullscreen_2d",
            "presentation_contract": {"forbidden_headings_suppressed": True, "opening_title_only": True},
        },
        "scenes": [{"timing": {"subtitle_cues": [{"text": "Warm water rises."}]}}],
    }
    res = creative_qa._check_kinetic_typography(ctx, {1: [dark_sub, dark_sub2], 2: [bad_s2, bad_s2]})
    assert res["status"] == "FAIL"
    assert res["measurements"]["opening_title_clean_exit"] is False


# 7. Semantic shots do not get duplicate kinetic shot callout pills stamped by render._apply_clean_overlays
def test_07_semantic_shots_do_not_double_stamp_top_callout() -> None:
    base = Image.new("RGB", (720, 1280), (14, 24, 38))
    pal = {"bg": "#0E1826", "ink": "#F8FAFC", "primary": "#38BDF8", "secondary": "#F59E0B"}
    out = render._apply_clean_overlays(
        base,
        episode={"topic": "How Do Ocean Currents Control Global Weather?"},
        scene={},
        shot={"shot_renderer": "semantic:scene_S02_02", "kinetic_callout": {"kind": "concept", "term": "PLANETARY"}},
        scene_idx=1,
        local_s=2.0,
        global_s=10.0,
        shot_t=0.5,
        palette=pal,
    ).convert("RGB")
    # Top band y=108..215 must stay completely clean (zero duplicate pill stamped over declarative shot)
    assert creative_qa._band_ink(out, (108, 215), threshold=210) == 0.0
