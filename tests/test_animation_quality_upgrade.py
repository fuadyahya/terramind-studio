"""Tests for TerraMind Reference-Level Universal Animation Quality Upgrade (Phases 1–3)."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from production.water.semantic import design_tokens as dtok, motion_graphics as mg
from production.water.semantic.declarative_renderer import render_scene_graph
from production.water.semantic.pipeline_bridge import (
    attach_semantic_plan_to_episode,
    build_episode_timeline,
    build_research_visual_brief,
)
from production.water.semantic.planner import plan_episode_scene_graphs
from production.water.semantic.presenter import (
    ARIA_IDENTITY,
    VALID_EXPRESSIONS,
    VALID_POSES,
    PresenterState,
    render_presenter,
)
from production.water.semantic.scene_graph import AnimationSpec
from production.water.semantic.semantic_qa import (
    build_animation_qa_report,
    evaluate_episode_semantic_qa,
    evaluate_five_principles_gate,
    verify_visual_facts,
)


def test_design_tokens_and_render_profiles() -> None:
    assert dtok.BRAND_TOKENS["studio_mark"] == "TERRAMIND"
    assert "preview_720p24" in dtok.RENDER_PROFILES
    assert "production_1080p30" in dtok.RENDER_PROFILES
    assert dtok.RENDER_PROFILES["production_1080p30"]["width"] == 1080
    assert dtok.RENDER_PROFILES["production_1080p30"]["fps"] == 30
    for dom in ("engineering", "geophysics", "biology", "science", "space", "history"):
        pal = dtok.get_domain_palette(dom)
        assert "primary" in pal and "secondary" in pal and "bg_top" in pal


def test_original_terramind_presenter_all_poses_and_expressions() -> None:
    assert ARIA_IDENTITY["character_id"] == "terramind_aria_v1"
    for pose in VALID_POSES:
        for expr in ("neutral", "smile", "excited", "surprised"):
            st = PresenterState(visible=True, pose=pose, expression=expr, prop="tablet" if pose == "holding_object" else "none", speaking_level=0.6, lighting_tint=0.15)
            assert st.validate() == []
            canvas = Image.new("RGBA", (720, 1280), (12, 22, 36, 255))
            render_presenter(canvas, st, t=0.5)
            assert canvas.size == (720, 1280)
    assert len(VALID_EXPRESSIONS) == 7
    assert len(VALID_POSES) == 6


def test_motion_graphics_deterministic_curves_and_primitives() -> None:
    assert mg.ease_in(0.0) == 0.0 and mg.ease_in(1.0) == 1.0
    assert mg.ease_out(0.0) == 0.0 and mg.ease_out(1.0) == 1.0
    assert mg.ease_in_out(0.5) == 0.5
    assert mg.spring_overshoot(0.0) == 0.0 and mg.spring_overshoot(1.0) == 1.0
    assert mg.stagger_progress(0.10, 1, delay_s=0.18) == 0.0
    assert mg.stagger_progress(0.60, 1, delay_s=0.18, duration_s=0.35) == 1.0

    im = Image.new("RGBA", (720, 1280), (12, 22, 36, 255))
    d = ImageDraw.Draw(im, "RGBA")
    pal = dtok.get_domain_palette("engineering")
    mg.draw_step_progress_bar(d, 720, 60, 2, 4)
    mg.draw_section_pill(d, 720, 82, "2/4 · LOAD PATH", pal, progress=0.8)
    mg.draw_editorial_title(d, 720, 130, "CABLE TENSION", "TENSION", progress=0.9)
    cw, ch = mg.draw_motion_chip(d, 48, 220, "Pure tension", pal, progress=0.9, tone="accent")
    assert cw > 40 and ch > 20
    mg.draw_dial_counter(d, 360, 560, 110, 1200, "TONS", pal, progress=0.75)
    mg.draw_card_stack(d, 48, 720, 320, ["Main Cable", "Suspender", "Tower"], pal, local_s=1.5)
    mg.draw_impact_stamp(im, 360, 420, "NOT JUST STEEL!", progress=0.85)


def test_timeline_research_brief_fact_check_and_five_principles_gate(tmp_path: Path) -> None:
    ep = {
        "topic": "How Suspension Bridges Carry Massive Loads Across Wide Valleys",
        "pillar": "science",
        "scenes": [
            {"scene_number": 1, "narration": "How can a slender steel suspension bridge carry thousands of heavy trucks across a wide canyon?"},
            {"scene_number": 2, "narration": "At the heart of every suspension bridge stand two tall steel towers supporting thick main cables."},
            {"scene_number": 3, "narration": "Deep beneath canyon cliffs, concrete anchorages lock main cables solidly into underground bedrock."},
            {"scene_number": 4, "narration": "Vertical suspender cables pull roadway deck weight upward into the curved main cables."},
        ],
        "cinematic_storyboard": {
            "shots": [
                {"shot_id": "S01_01", "parent_scene_number": 1, "start_seconds": 0.0, "duration_seconds": 4.0, "narration_segment": "How can a slender steel suspension bridge carry thousands of heavy trucks?", "shot_renderer": "composed:a:b:s1"},
                {"shot_id": "S02_01", "parent_scene_number": 2, "start_seconds": 4.0, "duration_seconds": 4.0, "narration_segment": "At the heart of every suspension bridge stand two tall steel towers.", "shot_renderer": "composed:a:b:s2"},
                {"shot_id": "S03_01", "parent_scene_number": 3, "start_seconds": 8.0, "duration_seconds": 4.0, "narration_segment": "Concrete anchorages lock main cables solidly into underground bedrock.", "shot_renderer": "composed:a:b:s3"},
                {"shot_id": "S04_01", "parent_scene_number": 4, "start_seconds": 12.0, "duration_seconds": 4.0, "narration_segment": "Vertical suspender cables pull roadway deck weight upward.", "shot_renderer": "composed:a:b:s4"},
            ]
        },
    }
    attach_semantic_plan_to_episode(ep, dest_dir=tmp_path)
    assert (tmp_path / "research_visual_brief.json").is_file()
    assert (tmp_path / "episode_timeline.json").is_file()
    tl = json.loads((tmp_path / "episode_timeline.json").read_text(encoding="utf-8"))
    assert len(tl["sub_shots"]) == 4
    assert tl["sub_shots"][0]["presenter"]["visible"] is True

    plan, sgs = plan_episode_scene_graphs(ep, shots=ep["cinematic_storyboard"]["shots"])
    # Render a frame with presenter + progress bar + section pill + chips
    im = render_scene_graph(sgs[1], dtok.get_domain_palette("engineering"), 0.6)
    assert im.size == (720, 1280)

    vf = verify_visual_facts(plan, sgs)
    assert vf["status"] == "PASS"

    sqa = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=False)
    aqa = build_animation_qa_report(plan, sgs, sqa)
    fp = evaluate_five_principles_gate(plan, sgs, sqa, aqa)
    assert fp["passed"] is True
    assert all(v == "YES" for v in fp["principles"].values())

    # Inject stationary object oscillation -> visual fact-check MUST return BLOCKED!
    bridge = next(o for o in sgs[0].objects if o.object_type == "structural_bridge")
    bridge.animation = AnimationSpec(type="oscillation", amplitude=0.8)
    vf_bad = verify_visual_facts(plan, sgs)
    assert vf_bad["status"] == "BLOCKED"
