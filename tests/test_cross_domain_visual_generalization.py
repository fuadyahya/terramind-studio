"""Phase 2 Cross-Domain Visual Generalization Tests.

Verifies that the SAME Universal Creative Engine handles all 4 benchmark domains
(Seismic Waves, Water Cycle, Photosynthesis, Suspension Bridges) without manual
scene-level patches, while meeting V2.1-calibrated color/depth/motion/continuity
standards and preserving parent-scene semantic context.
"""
from __future__ import annotations

import math
from pathlib import Path

import pytest
from PIL import ImageChops, ImageStat

from production.water import cinematic_2d, creative_qa
from production.water.semantic import (
    analyze_narration_segment,
    evaluate_episode_semantic_qa,
    mix_storytelling_audio,
    pipeline_bridge,
    plan_episode_scene_graphs,
    render_scene_graph,
    validate_episode_with_domain_adapter,
)


def test_parent_scene_context_inheritance_eliminates_subshot_confidence_drops() -> None:
    """Short trailing sub-shot clauses must inherit parent-scene entities instead of dropping to 0.42."""
    parent = (
        "How does a quiet green leaf capture raw sunlight from millions of kilometers away "
        "and transform it into living chemical fuel?"
    )
    seg = analyze_narration_segment(
        narration="chemical fuel?",
        topic="How Photosynthesis Turns Sunlight Into Plant Energy",
        pillar="science",
        segment_id="S01_03",
        parent_narration=parent,
    )
    assert seg.primary_concept.hierarchy.domain == "biology"
    assert "biological_cell" in seg.primary_concept.entity_types()
    assert seg.confidence >= 0.58
    assert seg.primary_concept.uncertain is False

    # Genuine low-confidence narration with NO parent context still stays honestly uncertain!
    seg_unc = analyze_narration_segment("It simply happens.", topic="Unknown Abstract Notion")
    assert seg_unc.primary_concept.uncertain is True
    assert seg_unc.human_review_required is True


@pytest.mark.parametrize(
    "domain_name,topic,pillar,scenes,expected_domain",
    [
        (
            "Seismic Waves",
            "How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
            "science",
            [
                "Locked tectonic faults accumulate elastic strain deep beneath calm city valleys.",
                "At the deep hypocenter, displaced rock layers snap violently and launch seismic waves.",
                "Primary P-waves compress rock while slower S-waves shear rock sideways.",
                "Because S-waves carry stronger sideways shear, tall buildings begin swaying violently across the valley.",
                "Borehole seismograph stations detect early P-waves and record the larger S-wave surge.",
                "Early seismic alerts warn communities seconds before heavy shaking reaches city buildings.",
            ],
            "geophysics",
        ),
        (
            "Water Cycle",
            "How Ocean Water Rises and Falls Back as Rain",
            "science",
            [
                "Warm sunlight heats the vast ocean surface until liquid water evaporates into invisible vapor.",
                "Buoyant moist air rises steadily into cooler upper atmospheric layers.",
                "Chilled vapor condenses around airborne specks to sculpt towering cumulus clouds.",
                "Steady ocean winds transport moisture-heavy cloud banks toward coastal mountain ridges.",
                "Colliding cloud droplets fall as rain onto highland watersheds and mountain rivers.",
                "Sparkling rivers flow downhill back into the ocean, closing the continuous water cycle.",
            ],
            "science",
        ),
        (
            "Photosynthesis",
            "How Photosynthesis Turns Sunlight Into Plant Energy",
            "science",
            [
                "How does a quiet green leaf capture raw sunlight and transform it into living chemical fuel?",
                "Inside green leaf cells sit chloroplasts packed with stacked green thylakoid chlorophyll disks.",
                "Golden sunlight strikes chlorophyll stacks and splits incoming water molecules drawn from roots.",
                "Splitting water molecules releases fresh oxygen gas while capturing hydrogen inside the stroma.",
                "Leaf pores draw carbon dioxide from the air to assemble energy-rich glucose sugar molecules.",
                "Freshly synthesized glucose powers plant growth, turning sunlight, water, and air into life.",
            ],
            "biology",
        ),
        (
            "Suspension Bridges",
            "How Suspension Bridges Carry Massive Loads Across Wide Valleys",
            "science",
            [
                "How can a slender ribbon of steel stretch kilometers across a deep valley gorge?",
                "Twin structural towers and sweeping parabolic steel cables convert heavy deck weight into tension.",
                "Vertical steel suspender hangers pull upward on the bridge deck under rolling traffic load.",
                "Thick main cables channel immense tensile force over twin towers into concrete bedrock anchorages.",
                "Towering steel piers absorb vertical compression, pushing combined weight into solid bedrock.",
                "Balanced cable tension and tower compression let suspension bridges span our widest valleys.",
            ],
            "engineering",
        ),
    ],
)
def test_four_domain_universal_visual_generalization(
    tmp_path: Path,
    domain_name: str,
    topic: str,
    pillar: str,
    scenes: list[str],
    expected_domain: str,
) -> None:
    """Same universal creative engine must handle all 4 benchmark domains with V2.1-calibrated quality."""
    ep = {
        "topic": topic,
        "pillar": pillar,
        "scenes": [{"scene_number": i + 1, "duration_estimate_seconds": 18.0, "narration": txt} for i, txt in enumerate(scenes)],
    }
    cinematic_2d.build_cinematic_shotlist(ep)
    res = pipeline_bridge.attach_semantic_plan_to_episode(ep, dest_dir=tmp_path / expected_domain)
    plan = res["plan"]
    sgs = res["scene_graphs"]

    assert plan.inferred_domain == expected_domain
    assert len(sgs) >= 18

    # 1. Multi-stage visual progression & spatial continuity (never identical flat cards)
    stages = {sg.visual_stage for sg in sgs}
    cameras = {sg.camera.movement for sg in sgs}
    worlds = {sg.persistent_world_id for sg in sgs}
    assert len(stages) >= 4, f"{domain_name}: expected >=4 visual stages, got {stages}"
    assert len(cameras) >= 4, f"{domain_name}: expected >=4 camera moves, got {cameras}"
    assert len(worlds) == 1, f"{domain_name}: expected cohesive persistent world, got {worlds}"

    # 2. Zero blocking semantic defects & passing modular domain adapter
    qa = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=False)
    assert qa["blocking_defect_count"] == 0, f"{domain_name}: blocking defects {qa['segments_failed']}"
    dom = validate_episode_with_domain_adapter(plan, sgs)
    assert dom.passed is True, f"{domain_name}: adapter failed {dom.issues}"

    # 3. V2.1-calibrated pixel richness, luminance depth & causal motion on rendered frames
    sample_sg = sgs[len(sgs) // 2]
    f0 = render_scene_graph(sample_sg, t=0.20).convert("RGB")
    f1 = render_scene_graph(sample_sg, t=0.75).convert("RGB")
    unique_colors = len(f0.resize((180, 320)).getcolors(maxcolors=65536) or [])
    gray = f0.convert("L")
    bands = [
        ImageStat.Stat(gray.crop((0, 0, 720, 426))).mean[0],
        ImageStat.Stat(gray.crop((0, 426, 720, 853))).mean[0],
        ImageStat.Stat(gray.crop((0, 853, 720, 1280))).mean[0],
    ]
    band_spread = max(bands) - min(bands)
    motion = sum(ImageStat.Stat(ImageChops.difference(f0, f1)).mean) / 3.0

    assert unique_colors >= 1500, f"{domain_name}: low color richness ({unique_colors})"
    assert band_spread >= 8.0, f"{domain_name}: flat vertical depth ({band_spread:.2f})"
    assert motion > 0.35, f"{domain_name}: insufficient causal motion ({motion:.3f})"

    # 4. Audio storytelling regression check (48 kHz stereo, ducking, intelligible margin)
    sr = 48000
    voice = [0.25 * math.sin(2 * math.pi * 210.0 * (k / sr)) if 0.2 <= k / sr <= 1.6 else 0.0 for k in range(sr * 2)]
    rep = mix_storytelling_audio(
        voice,
        [{"segment_id": sgs[0].segment_id, "start_time": 0.0, "end_time": 2.0, "audio_cue": sgs[0].audio_cue}],
        domain=expected_domain,
    )
    assert rep["voiced_margin_db"] > 6.0
    assert rep["peak_dbfs"] <= -1.5


def test_creative_qa_art_direction_evaluates_declarative_scene_graphs_strictly(tmp_path: Path) -> None:
    """Creative QA art_direction accepts validated composed_primitive SceneGraphs and rejects neutral_diagram."""
    good_dir = tmp_path / "good_decl"
    good_dir.mkdir()
    good_sgs = [
        {"concept": "photosynthesis_light", "visual_stage": st, "resolution_strategy": "composed_primitive"}
        for st in ("establish", "zoom_detail", "cutaway", "force_flow", "micro_mechanism", "synthesis")
    ]
    (good_dir / "scene_graphs.json").write_text(__import__("json").dumps(good_sgs), encoding="utf-8")

    ctx_good = {
        "job_dir": good_dir,
        "topic": "How Photosynthesis Turns Sunlight Into Plant Energy",
        "pillar": "science",
        "report": {},
        "episode": {"series_label": "SCIENCE STUDIES", "footer_label": "SCIENCE   /   EPISODE 01", "presentation_mode": "clean_fullscreen_2d"},
        "qa": {"presentation_mode": "clean_fullscreen_2d", "compositions": ["universal_concept_flow:establishing"] * 6},
        "scenes": [{"narration": "Chloroplasts harvest sunlight"} for _ in range(6)],
        "motifs": ["nature"] * 6,
    }
    motion_plan = [{"scene_number": i + 1, "motif_family": "earth", "derived_from_scene_text": True} for i in range(6)]
    res_good = creative_qa._check_art_direction(ctx_good, motion_plan)
    assert res_good["measurements"]["generic_composition_ratio"] == 0.0
    assert res_good["measurements"]["distinct_composition_variants"] == 6

    # Neutral fallback SceneGraphs MUST still be counted as generic fallback (no gate weakening!)
    bad_dir = tmp_path / "bad_neutral"
    bad_dir.mkdir()
    bad_sgs = [{"concept": "abstract", "visual_stage": "establish", "resolution_strategy": "neutral_diagram"} for _ in range(6)]
    (bad_dir / "scene_graphs.json").write_text(__import__("json").dumps(bad_sgs), encoding="utf-8")
    ctx_bad = {**ctx_good, "job_dir": bad_dir}
    res_bad = creative_qa._check_art_direction(ctx_bad, motion_plan)
    assert res_bad["status"] == "FAIL"
    assert res_bad["measurements"]["generic_composition_ratio"] == 1.0
