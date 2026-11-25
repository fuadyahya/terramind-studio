"""Post-Production Quality Remediation regression tests (Section 9).

Covers:
- Universal composition variation & intentional vs. unnecessary repetition
- Purposeful camera movement constraints (macro_to_micro, tilt_up, dolly_in, focus_shift)
- Stationary object preservation (bridge, chloroplasts) & natural motion
- Macro-to-micro continuity & multi-step Calvin cycle accuracy (Photosynthesis)
- Lateral-shear rock-block cutaway & borehole seismograph clarity (Seismic Waves)
- Water Cycle S04_02 high-confidence resolution
- General-audience visual comprehension audit
"""
from __future__ import annotations

from production.water.semantic.analyzer import analyze_narration_segment
from production.water.semantic.declarative_renderer import render_scene_graph
from production.water.semantic.planner import plan_episode_scene_graphs
from production.water.semantic.scene_graph import VALID_CAMERA_MOVEMENTS, VALID_COMPOSITIONS
from production.water.semantic.semantic_qa import evaluate_episode_semantic_qa


def _build_multi_shot_episode(topic: str, scenes: list[str]) -> tuple[dict, list[dict]]:
    ep = {
        "topic": topic,
        "pillar": "science",
        "scenes": [{"scene_number": i + 1, "narration": txt} for i, txt in enumerate(scenes)],
    }
    shots = []
    t = 0.0
    for s_idx, txt in enumerate(scenes, start=1):
        words = txt.split()
        mid = max(1, len(words) // 2)
        for sub_idx, chunk in enumerate((" ".join(words[:mid]), " ".join(words[mid:])), start=1):
            shots.append({
                "shot_id": f"S{s_idx:02d}_{sub_idx:02d}",
                "parent_scene_number": s_idx,
                "start_seconds": t,
                "duration_seconds": 3.5,
                "narration_segment": chunk,
            })
            t += 3.5
    return ep, shots


def test_composition_variation_and_no_unnecessary_repetition_across_domains() -> None:
    ep, shots = _build_multi_shot_episode(
        "How Suspension Bridges Carry Massive Loads Across Wide Valleys",
        [
            "How can a slender steel suspension bridge carry thousands of heavy trucks across a wide canyon?",
            "At the heart of every suspension bridge stand two steel towers supporting thick main cables.",
            "Deep beneath canyon cliffs, concrete anchorages lock main cables solidly into underground bedrock.",
            "Vertical suspender cables pull roadway deck weight straight upward into curved main cables.",
            "A rigid triangular steel truss deck distributes shifting vehicle weight evenly across hangers.",
            "Twin towers push vertical compression into bedrock, achieving structural equilibrium.",
        ],
    )
    plan, sgs = plan_episode_scene_graphs(ep, shots=shots)
    qa = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=False)
    assert qa["composition_audit"]["passed"] is True
    assert qa["composition_audit"]["unnecessary_consecutive_repeats"] == 0
    assert qa["composition_audit"]["distinct_count"] >= 5
    for sg in sgs:
        assert sg.composition_type in VALID_COMPOSITIONS
        assert sg.camera.movement in VALID_CAMERA_MOVEMENTS
        # Stationary bridge structures remain stationary
        for obj in sg.objects:
            if obj.object_type == "structural_bridge":
                assert obj.motion_class == "stationary"
                assert obj.animation.type == "static"


def test_photosynthesis_macro_to_micro_and_multistep_calvin_cycle() -> None:
    ep, shots = _build_multi_shot_episode(
        "How Photosynthesis Turns Sunlight Into Plant Energy",
        [
            "How does a quiet green leaf capture raw sunlight and turn it into living food?",
            "Zoom inside a leaf cell to discover microscopic chloroplasts packed with stacked green disks.",
            "Beneath the leaf surface, mesophyll cells and tiny pores pull in carbon dioxide and water.",
            "Sunlight splits water molecules inside thylakoids, releasing oxygen and energizing electrons.",
            "Inside the stroma, enzymes drive carbon fixation through a multi-step cycle to build sugars.",
            "Fresh carbohydrates nourish roots, stems, and flowers across the whole plant.",
        ],
    )
    plan, sgs = plan_episode_scene_graphs(ep, shots=shots)
    # First shot starts wide whole plant; micro_mechanism never claims single-step CO2 -> GLUCOSE
    assert sgs[0].composition_type == "wide_establishing"
    micro_sgs = [sg for sg in sgs if sg.visual_stage == "micro_mechanism"]
    assert micro_sgs
    for sg in micro_sgs:
        assert "MULTI-STEP CALVIN CYCLE" in sg.labels[0].text
        assert "CARBON DIOXIDE -> GLUCOSE" not in sg.labels[0].text
    # Render a few key compositions cleanly without exceptions
    for sg in (sgs[0], sgs[3], sgs[6], sgs[9], sgs[-1]):
        img = render_scene_graph(sg, None, 0.5)
        assert img.size == (720, 1280)


def test_seismic_lateral_shear_and_seismograph_render_concretely() -> None:
    ep, shots = _build_multi_shot_episode(
        "How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        [
            "Powerful S-waves shear valley ground sideways, making entire city blocks rock back and forth.",
            "Buried borehole sensors and automated seismograph stations detect fast P-wave arrivals instantly.",
        ],
    )
    plan, sgs = plan_episode_scene_graphs(ep, shots=shots)
    for sg in sgs:
        # Force declarative render test (strip specialized_renderer) to verify concrete primitives
        sg.specialized_renderer = None
        img = render_scene_graph(sg, None, 0.5)
        assert img.size == (720, 1280)
        assert not all(o.primitive == "neutral_nodes" for o in sg.objects)


def test_water_cycle_s04_02_resolves_with_high_confidence() -> None:
    seg = analyze_narration_segment(
        narration="across turquoise seas toward sunlit coastal hills. Forced",
        topic="How Ocean Water Rises and Falls Back as Rain",
        pillar="science",
        segment_id="S04_02",
        parent_narration="Steady ocean winds push those drifting cloud banks across turquoise seas toward sunlit coastal hills.",
        episode_domain="science",
    )
    assert seg.confidence >= 0.75
    assert seg.human_review_required is False
    assert "water_body" in seg.primary_concept.entity_types()
    assert "evaporation_condensation" in seg.primary_concept.actions


def test_general_audience_comprehension_audit_flags_abstract_diagrams() -> None:
    ep = {
        "topic": "How Photosynthesis Turns Sunlight Into Plant Energy",
        "pillar": "science",
        "scenes": [{"scene_number": 1, "narration": "Chloroplasts capture sunlight inside green leaves."}],
    }
    plan, sgs = plan_episode_scene_graphs(ep)
    qa_good = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=False)
    assert qa_good["comprehension_audit"]["passed"] is True
    assert qa_good["comprehension_audit"]["overly_abstract_segments"] == []

    # Force neutral_diagram strategy -> comprehension audit catches abstract fallback
    sgs[0].resolution_strategy = "neutral_diagram"
    qa_abs = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=False)
    assert qa_abs["comprehension_audit"]["overly_abstract_segments"] == [sgs[0].segment_id]
