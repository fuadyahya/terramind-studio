"""Regression & acceptance tests for Phase 3 Universal Creative Engine Remediation.

Verifies:
1. Official 60-90s inclusive duration policy (59s REJECT, 60s ACCEPT, 75-85s ACCEPT, 90s ACCEPT, 91s REJECT).
2. Domain integrity: figurative phrases ("at the heart of every suspension bridge") never
   trigger biological entities/leaf/chloroplast visuals in engineering episodes.
3. Incompatible specialized assets (offshore_hero_platform) and legacy `composed:*` panels
   cannot leak into suspension bridge / new-topic episodes.
4. Natural Object Behavior (Principle 3): stationary objects remain stationary; Gate B rejects
   unjustified animation on stationary objects.
5. Three independent QA gates (A: Semantic, B: Animation/Motion, C: Rendered Visual) and strict
   score capping (< 4.0) whenever any blocking defect exists.
6. Seismic Waves action accuracy (no `load_distribution` leak; `sensor_detection` selects station).
"""
from __future__ import annotations

import pytest

from core.duration_policy import check_duration_window, check_hard_duration_limit
from production.water.semantic.analyzer import analyze_episode_semantics, analyze_narration_segment
from production.water.semantic.asset_registry import get_default_registry
from production.water.semantic.pipeline_bridge import attach_semantic_plan_to_episode
from production.water.semantic.planner import plan_episode_scene_graphs
from production.water.semantic.scene_graph import AnimationSpec
from production.water.semantic.semantic_qa import build_animation_qa_report, evaluate_episode_semantic_qa


@pytest.mark.parametrize(
    "dur,expected",
    [
        (59.0, False),
        (59.99, False),
        (60.0, True),
        (75.0, True),
        (80.0, True),
        (85.0, True),
        (90.0, True),
        (90.01, False),
        (91.0, False),
    ],
)
def test_official_60_to_90s_inclusive_duration_boundaries(dur: float, expected: bool) -> None:
    res = check_duration_window(dur)
    assert res["passed"] is expected, res["reason"]
    if dur >= 60.0:
        assert check_hard_duration_limit(dur)["passed"] is expected


def test_figurative_heart_of_bridge_stays_engineering_never_biology() -> None:
    ep = {
        "topic": "How Suspension Bridges Carry Massive Loads Across Wide Valleys",
        "pillar": "science",
        "scenes": [
            {
                "scene_number": 2,
                "narration": "At the heart of every suspension bridge stand two massive steel towers carrying sweeping cables.",
            }
        ],
    }
    shots = [
        {
            "shot_id": "S02_01",
            "parent_scene_number": 2,
            "start_seconds": 0.0,
            "duration_seconds": 3.5,
            "narration_segment": "At the heart of every suspension bridge stand two",
            "shot_renderer": "composed:foreground_prop_macro:cinematic_era_timeline:s5",
        },
        {
            "shot_id": "S02_02",
            "parent_scene_number": 2,
            "start_seconds": 3.5,
            "duration_seconds": 3.5,
            "narration_segment": "cables spun from thousands of tightly bundled steel wires",
            "shot_renderer": "composed:proportional_scale_spheres:crystal_lattice:s6",
        },
    ]
    ep["cinematic_storyboard"] = {"shots": shots}
    attach_semantic_plan_to_episode(ep)
    plan = ep["semantic_alignment"]
    assert plan["inferred_domain"] == "engineering"
    for seg in plan["segments"]:
        assert seg["primary_concept"]["hierarchy"]["domain"] == "engineering"
        ent_types = [e["canonical_type"] for e in seg["primary_concept"]["entities"]]
        assert "biological_cell" not in ent_types
        assert "univ_biological_process" not in seg["selected_assets"]
    for sh in ep["cinematic_storyboard"]["shots"]:
        assert sh["shot_renderer"].startswith("semantic:")
        assert not sh["shot_renderer"].startswith("composed:")


def test_offshore_platform_rejected_for_bridge_truss_and_legacy_composed_blocked() -> None:
    ep = {
        "topic": "How Suspension Bridges Carry Massive Loads Across Wide Valleys",
        "pillar": "science",
        "scenes": [
            {
                "scene_number": 5,
                "narration": "Beneath the roadway, a rigid triangular steel truss deck distributes shifting weight cleanly.",
            }
        ],
        "cinematic_storyboard": {
            "shots": [
                {
                    "shot_id": "S05_01",
                    "parent_scene_number": 5,
                    "start_seconds": 0.0,
                    "duration_seconds": 4.0,
                    "narration_segment": "a rigid triangular steel truss deck distributes shifting weight",
                    "shot_renderer": "composed:handheld_device_scan:cinematic_era_timeline:s19",
                }
            ]
        },
    }
    out = attach_semantic_plan_to_episode(ep)
    sel = out["asset_selection_report"]["selections"][0]
    assert "offshore_hero_platform" not in sel["selected_assets"]
    assert sel["final_renderer"].startswith("semantic:")
    assert not sel["final_renderer"].startswith("composed:")


def test_natural_object_behavior_stationary_bridge_and_gate_b_violation_caught() -> None:
    ep = {
        "topic": "How Suspension Bridges Carry Massive Loads Across Wide Valleys",
        "pillar": "science",
        "scenes": [
            {
                "scene_number": 1,
                "narration": "A suspension bridge carries heavy traffic across a wide canyon using strong steel cables.",
            }
        ],
    }
    plan, sgs = plan_episode_scene_graphs(ep)
    bridge_obj = next(o for o in sgs[0].objects if o.object_type == "structural_bridge")
    assert bridge_obj.motion_class == "stationary"
    assert bridge_obj.animation.type == "static"

    qa_clean = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=False)
    assert qa_clean["status"] == "PASSED"
    assert qa_clean["gates"]["gate_b_animation_execution"]["passed"] is True

    # Inject unjustified oscillation on stationary bridge -> Gate B MUST FAIL & cap score < 4.0!
    bridge_obj.animation = AnimationSpec(type="oscillation", amplitude=0.6, frequency=1.0)
    qa_bad = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=False)
    assert qa_bad["status"] == "FAILED"
    assert qa_bad["gates"]["gate_b_animation_execution"]["passed"] is False
    assert qa_bad["overall_score_out_of_5"] <= 3.8
    anim_qa = build_animation_qa_report(plan, sgs, qa_bad)
    assert anim_qa["status"] == "FAILED"
    assert anim_qa["segments"][0]["stationary_objects_respected"] is False


def test_gate_c_blocks_legacy_composed_and_caps_score() -> None:
    ep = {
        "topic": "How Suspension Bridges Carry Massive Loads Across Wide Valleys",
        "pillar": "science",
        "scenes": [
            {"scene_number": 1, "narration": "Steel cables suspend the bridge roadway across a canyon."}
        ],
    }
    plan, sgs = plan_episode_scene_graphs(ep)
    fake_report = {
        "selections": [
            {"shot_id": sgs[0].segment_id, "final_renderer": "composed:handheld_device_scan:cinematic_era_timeline:s19"}
        ]
    }
    qa = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=False, asset_selection_report=fake_report)
    assert qa["status"] == "FAILED"
    assert qa["gates"]["gate_c_rendered_visual"]["passed"] is False
    assert qa["overall_score_out_of_5"] <= 3.8


def test_seismic_waves_action_accuracy_no_load_distribution_leak_and_sensor_match() -> None:
    ep = {
        "topic": "How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        "pillar": "science",
        "scenes": [
            {
                "scene_number": 1,
                "narration": "S-waves carry destructive sideways energy through solid rock layers.",
            },
            {
                "scene_number": 2,
                "narration": "Automated seismic networks record both fast P-waves and slower S-waves on live seismographs.",
            },
            {
                "scene_number": 3,
                "narration": "Rolling surface waves make entire city blocks rock back and forth.",
            },
        ],
    }
    plan, sgs = plan_episode_scene_graphs(ep)
    qa = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=False)
    assert qa["blocking_defect_count"] == 0, qa["segments"]
    assert qa["status"] == "PASSED"
    # Scene 2 sensor detection must select a seismograph/station asset, not wave diagram
    assert plan.segments[1].selected_assets[0] in ("eq_illustrated_station", "eq_seismograph_triangulation")
    # Scene 3 "city blocks" must never trigger electronic_switching
    assert "electronic_switching" not in plan.segments[2].primary_concept.actions
