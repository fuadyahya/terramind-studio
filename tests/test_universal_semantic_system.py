"""Comprehensive tests for TerraMind Universal Semantic Visual Production System (Stages 3–9).

Covers:
- Declarative SceneGraph schema, relationships, deterministic rendering
- Semantic Planner (specialized + declarative primitive + neutral fallback)
- All 9 Semantic QA Regression Fixtures (Section 16.4)
- Audio Storytelling Engine (V2.1 Foley, score, 20ms look-ahead ducking, 48kHz stereo WAV)
- Modular Domain Adapters (Physics/Geology, Space, History anachronism, Energy, Biology)
- Cross-Domain Validation Matrix (6 domains + 2 genuinely new non-hardcoded topics)
"""
from __future__ import annotations

import math
import wave
from pathlib import Path

import pytest
from PIL import ImageChops, ImageStat

from production.water.semantic import (
    AnimationSpec,
    ObjectRelationship,
    SceneCamera,
    SceneEnvironment,
    SceneGraph,
    SceneObject,
    analyze_narration_segment,
    build_semantic_review_pack,
    evaluate_episode_semantic_qa,
    evaluate_segment_semantic_qa,
    get_default_registry,
    mix_storytelling_audio,
    plan_episode_scene_graphs,
    plan_segment_scene,
    render_scene_graph,
    synthesize_semantic_foley,
    validate_episode_with_domain_adapter,
)


def test_scene_graph_validation_and_deterministic_render() -> None:
    sg = SceneGraph(
        scene_id="scene_rotary_drilling",
        segment_id="S01_01",
        concept="offshore_rotary_drilling_process",
        environment=SceneEnvironment(environment_id="subsurface_geological_cross_section", domain="energy"),
        camera=SceneCamera(movement="push_in"),
        objects=[
            SceneObject(id="wave_src", primitive="waves", object_type="seismic_wave", layer=0, animation=AnimationSpec(type="wave_propagation")),
            SceneObject(
                id="urban_sky",
                primitive="buildings",
                object_type="urban_building",
                layer=1,
                relationships=[ObjectRelationship(type="above", target="wave_src", strength=0.4)],
                animation=AnimationSpec(type="oscillation", amplitude=1.2),
            ),
        ],
    )
    assert sg.validate() == []

    # Determinism: same timestamp -> byte-identical pixels
    f_a = render_scene_graph(sg, t=0.35)
    f_b = render_scene_graph(sg, t=0.35)
    assert f_a.tobytes() == f_b.tobytes()

    # Motion: different timestamp -> visibly different pixels
    f_c = render_scene_graph(sg, t=0.72)
    diff = sum(ImageStat.Stat(ImageChops.difference(f_a.convert("RGB"), f_c.convert("RGB"))).mean) / 3.0
    assert diff > 0.8

    # Invalid relationship target must be caught by schema validation
    bad_sg = SceneGraph(
        scene_id="bad",
        segment_id="S01_02",
        concept="test",
        environment=SceneEnvironment(environment_id="urban_valley"),
        objects=[
            SceneObject(
                id="a",
                primitive="buildings",
                object_type="urban_building",
                relationships=[ObjectRelationship(type="attached_to", target="nonexistent")],
            )
        ],
    )
    assert any("nonexistent" in e for e in bad_sg.validate())


def test_semantic_qa_all_nine_regression_fixtures() -> None:
    """Verify Semantic QA distinguishes all 9 Section 16.4 regression fixtures."""
    reg = get_default_registry()

    # 1. Correct narrative + correct visual -> PASSED
    seg_ok = analyze_narration_segment(
        "Tall buildings begin swaying violently across the valley.",
        topic="Earthquake Seismic Waves",
        segment_id="F01",
        start_time=0.0,
        end_time=3.5,
    )
    seg_ok, sg_ok = plan_segment_scene(seg_ok, reg)
    r1 = evaluate_segment_semantic_qa(seg_ok, sg_ok, registry=reg)
    assert r1.status == "PASSED"
    assert r1.defects == []

    # 2. Correct narrative + wrong object (coffee cup) -> FAILED (wrong_object)
    seg_coffee = analyze_narration_segment(
        "Tall buildings begin swaying violently across the valley.",
        topic="Earthquake Seismic Waves",
        segment_id="F02",
    )
    seg_coffee.selected_assets = ["eq_coffee_ripple"]
    sg_coffee = SceneGraph(
        scene_id="bad_coffee",
        segment_id="F02",
        concept=seg_coffee.primary_concept.concept,
        environment=SceneEnvironment(environment_id="cafe_table_closeup", domain="geophysics"),
        specialized_renderer="eq_coffee_ripple",
    )
    r2 = evaluate_segment_semantic_qa(seg_coffee, sg_coffee, registry=reg, verify_pixels=False)
    assert r2.status == "FAILED"
    assert any(d.category == "wrong_object" for d in r2.defects)

    # 3. Correct object (buildings) + wrong action (calm resilient outro on violent sway) -> FAILED
    seg_calm = analyze_narration_segment(
        "Tall buildings begin swaying violently across the valley.",
        topic="Earthquake Seismic Waves",
        segment_id="F03",
    )
    seg_calm.selected_assets = ["eq_resilient_city_outro"]
    sg_calm = SceneGraph(
        scene_id="bad_calm",
        segment_id="F03",
        concept=seg_calm.primary_concept.concept,
        environment=SceneEnvironment(environment_id="urban_valley", domain="geophysics"),
        specialized_renderer="eq_resilient_city_outro",
    )
    r3 = evaluate_segment_semantic_qa(seg_calm, sg_calm, registry=reg, verify_pixels=False)
    assert r3.status == "FAILED"
    assert any(d.category in ("wrong_object", "wrong_action") for d in r3.defects)

    # 4. Wrong environment / anachronism (offshore platform in ancient history) -> FAILED (wrong_environment)
    seg_hist = analyze_narration_segment(
        "Roman engineers built layered basalt roads across the ancient empire.",
        topic="Roman Roads",
        pillar="history",
        segment_id="F04",
    )
    seg_hist.selected_assets = ["offshore_hero_platform"]
    sg_hist = SceneGraph(
        scene_id="bad_hist",
        segment_id="F04",
        concept=seg_hist.primary_concept.concept,
        environment=SceneEnvironment(environment_id="historical_environment", domain="history"),
        specialized_renderer="offshore_hero_platform",
    )
    r4 = evaluate_segment_semantic_qa(seg_hist, sg_hist, registry=reg, verify_pixels=False)
    assert r4.status == "FAILED"
    assert any(d.category == "wrong_environment" for d in r4.defects)

    # 5. Correct scene + incorrect caption -> FAILED (caption_visual_mismatch)
    seg_cap = analyze_narration_segment(
        "Tall buildings begin swaying violently across the valley.",
        topic="Earthquake Seismic Waves",
        segment_id="F05",
        caption="Photosynthesis converts sunlight into plant glucose.",
    )
    seg_cap, sg_cap = plan_segment_scene(seg_cap, reg)
    r5 = evaluate_segment_semantic_qa(seg_cap, sg_cap, registry=reg, verify_pixels=False)
    assert r5.status == "FAILED"
    assert any(d.category == "caption_visual_mismatch" for d in r5.defects)

    # 6. Unresolved / irrelevant fallback -> FAILED (irrelevant_visual)
    seg_unres = analyze_narration_segment("Tall buildings begin swaying violently.", topic="Earthquakes", segment_id="F06")
    seg_unres.resolution_strategy = "unresolved"
    seg_unres.selected_assets = []
    sg_unres = SceneGraph(
        scene_id="unres",
        segment_id="F06",
        concept=seg_unres.primary_concept.concept,
        environment=SceneEnvironment(environment_id="urban_valley"),
        resolution_strategy="unresolved",
    )
    r6 = evaluate_segment_semantic_qa(seg_unres, sg_unres, registry=reg, verify_pixels=False)
    assert r6.status == "FAILED"
    assert any(d.category == "irrelevant_visual" for d in r6.defects)

    # 7. Missing primary object -> FAILED (missing_primary_object)
    seg_miss = analyze_narration_segment("Tall buildings begin swaying violently.", topic="Earthquakes", segment_id="F07")
    seg_miss.selected_assets = []
    sg_miss = SceneGraph(
        scene_id="miss",
        segment_id="F07",
        concept=seg_miss.primary_concept.concept,
        environment=SceneEnvironment(environment_id="urban_valley"),
    )
    r7 = evaluate_segment_semantic_qa(seg_miss, sg_miss, registry=reg, verify_pixels=False)
    assert r7.status == "FAILED"
    assert any(d.category == "missing_primary_object" for d in r7.defects)

    # 8. Low-confidence semantic match -> NEEDS_HUMAN_REVIEW (never silent pass!)
    seg_low = analyze_narration_segment("It simply happens.", topic="Abstract Idea", segment_id="F08")
    seg_low, sg_low = plan_segment_scene(seg_low, reg)
    r8 = evaluate_segment_semantic_qa(seg_low, sg_low, registry=reg, verify_pixels=False)
    assert r8.status == "NEEDS_HUMAN_REVIEW"
    assert r8.human_review_required is True

    # 9. Multi-scene causal progression -> PASSED
    ep = {
        "topic": "How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        "pillar": "science",
        "scenes": [
            {"narration": "Locked tectonic faults snap violently at the deep hypocenter.", "duration_estimate_seconds": 4.0},
            {"narration": "Fast P-waves compress rock while S-waves shear rock sideways.", "duration_estimate_seconds": 4.0},
            {"narration": "Tall buildings begin swaying violently across the valley.", "duration_estimate_seconds": 4.0},
            {"narration": "Borehole seismograph stations detect and record the wave arrivals.", "duration_estimate_seconds": 4.0},
        ],
    }
    plan, sgs = plan_episode_scene_graphs(ep)
    ep_qa = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=True)
    assert ep_qa["status"] == "PASSED"
    assert ep_qa["blocking_defect_count"] == 0
    assert ep_qa["segments_passed"] == 4


def test_audio_storytelling_engine_foley_ducking_and_stereo_wav(tmp_path: Path) -> None:
    sr = 48000
    dur_s = 3.0
    n = int(sr * dur_s)
    # Synthetic dry voice tone burst in [0.4s..2.2s] so ducking engages cleanly
    voice = [
        (0.28 * math.sin(2 * math.pi * 220.0 * (i / sr)) if 0.4 <= (i / sr) <= 2.2 else 0.0)
        for i in range(n)
    ]
    cues = [
        {"segment_id": "S01_01", "start_time": 0.0, "end_time": 1.5, "audio_cue": "earth_rupture"},
        {"segment_id": "S01_02", "start_time": 1.5, "end_time": 3.0, "audio_cue": "structural_sway"},
    ]
    wav_path = tmp_path / "story_mix.wav"
    rep_path = tmp_path / "mix_report.json"
    rep = mix_storytelling_audio(voice, cues, domain="geophysics", out_wav=wav_path, out_report=rep_path)

    assert wav_path.exists()
    assert rep_path.exists()
    with wave.open(str(wav_path), "rb") as wf:
        assert wf.getnchannels() == 2
        assert wf.getframerate() == 48000
    assert rep["foley_event_count"] == 2
    assert rep["max_duck_reduction_db"] < -5.0
    assert rep["voiced_margin_db"] > 6.0
    assert rep["peak_dbfs"] <= -1.5

    # Verify Foley synthesis determinism
    assert synthesize_semantic_foley("space_resonance") == synthesize_semantic_foley("space_resonance")


@pytest.mark.parametrize(
    "domain_label,topic,pillar,narration,expected_domain",
    [
        ("Science", "How Ocean Water Rises and Falls Back as Rain", "science", "Sunlit ocean water evaporates into rising vapor clouds before falling as rain across mountain watersheds.", "science"),
        ("Geophysics", "How Earthquake Seismic P-Waves and S-Waves Travel Through Earth", "science", "Because secondary S-waves carry stronger sideways shear, tall buildings begin swaying violently across the valley.", "geophysics"),
        ("Energy", "How Offshore Oil and Gas Platforms Drill Beneath the Seafloor", "science", "Offshore drilling rigs rotate a heavy drill bit through marine rock strata to extract crude oil.", "energy"),
        ("Geology", "How Oil and Gas Stay Trapped Inside Underground Petroleum Reservoirs", "science", "Impermeable caprock seals buoyant gas and crude oil inside porous sandstone anticline reservoirs.", "geology"),
        ("Space", "How Do Satellites Stay in Orbit Without Running Out of Fuel", "science", "An orbiting satellite balances fast forward orbital velocity against Earth gravity in space vacuum.", "space"),
        ("History", "How Roman Engineers Built Roads That Lasted Two Thousand Years", "history", "Roman engineers surveyed straight highways and laid layered basalt flagstones with volcanic pozzolana mortar.", "history"),
        # Genuinely NEW non-hardcoded topics!
        ("New Topic: Biology", "How Photosynthesis Turns Sunlight Into Plant Energy", "science", "Inside green leaf chloroplasts, sunlight splits water molecules and converts carbon dioxide into glucose.", "biology"),
        ("New Topic: Engineering", "How Suspension Bridges Carry Massive Loads Across Wide Valleys", "science", "Steel suspension cables carry heavy deck tension between tall towers anchored deeply into bedrock.", "engineering"),
    ],
)
def test_cross_domain_validation_matrix_and_new_topics(
    tmp_path: Path,
    domain_label: str,
    topic: str,
    pillar: str,
    narration: str,
    expected_domain: str,
) -> None:
    ep = {
        "topic": topic,
        "pillar": pillar,
        "scenes": [{"narration": narration, "duration_estimate_seconds": 4.0}],
    }
    plan, sgs = plan_episode_scene_graphs(ep)
    assert plan.inferred_domain == expected_domain, f"{domain_label}: got {plan.inferred_domain}"
    assert len(sgs) == 1
    assert sgs[0].validate() == []

    qa = evaluate_episode_semantic_qa(plan, sgs, verify_pixels=True)
    assert qa["status"] == "PASSED", f"{domain_label} failed Semantic QA: {qa}"
    assert qa["blocking_defect_count"] == 0

    dom_val = validate_episode_with_domain_adapter(plan, sgs)
    assert dom_val.passed is True, f"{domain_label} failed domain adapter: {dom_val.issues}"

    # Verify enhanced Visual Review Pack builds cleanly for every domain
    pack = build_semantic_review_pack(tmp_path / expected_domain, plan, sgs, qa)
    assert Path(pack["review_pack_json"]).exists()
    assert Path(pack["review_sheet_png"]).exists()
