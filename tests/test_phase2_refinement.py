"""Targeted unit tests for Phase 2 Final Refinement (4 universal architectural fixes)."""
from __future__ import annotations

from PIL import ImageChops, ImageStat

from production.water.semantic import (
    analyze_narration_segment,
    evaluate_segment_semantic_qa,
    get_default_registry,
    plan_episode_scene_graphs,
    render_scene_graph,
)


def test_opening_title_layout_ownership_suppresses_header_collision() -> None:
    """Scene 1 opening title owns upper safe zone; Scene 2+ renders editorial header cleanly."""
    ep = {
        "topic": "How Photosynthesis Turns Sunlight Into Plant Energy",
        "pillar": "science",
        "scenes": [
            {"narration": "How does a quiet green leaf capture raw sunlight?", "duration_estimate_seconds": 4.0},
            {"narration": "Inside green leaf cells sit chloroplasts packed with thylakoid stacks.", "duration_estimate_seconds": 4.0},
        ],
    }
    _plan, sgs = plan_episode_scene_graphs(ep)
    assert sgs[0].layout_ownership == "opening_title"
    assert sgs[1].layout_ownership == "scene_editorial"

    # Compare header band (y=135..210, x=30..440) with opening_title ownership vs scene_editorial
    im_suppressed = render_scene_graph(sgs[0], t=0.5).convert("RGB")
    sgs[0].layout_ownership = "scene_editorial"
    im_with_header = render_scene_graph(sgs[0], t=0.5).convert("RGB")
    diff = sum(
        ImageStat.Stat(
            ImageChops.difference(
                im_suppressed.crop((30, 135, 440, 210)),
                im_with_header.crop((30, 135, 440, 210)),
            )
        ).mean
    ) / 3.0
    assert diff > 2.5, f"Expected opening_title ownership to suppress header pixels, got diff={diff:.3f}"


def test_domain_aware_entity_and_headline_resolution_prevents_cross_domain_leaks() -> None:
    """Generic terms like 'compression' and 'towers' must resolve within the episode's inferred domain."""
    # Engineering: vertical compression + twin steel towers must NOT become seismic_wave or urban_building
    ep_bridge = {
        "topic": "How Suspension Bridges Carry Massive Loads Across Wide Valleys",
        "pillar": "science",
        "scenes": [
            {"narration": "Twin structural towers and sweeping parabolic steel cables convert weight into tension.", "duration_estimate_seconds": 4.0},
            {"narration": "Towering steel piers absorb vertical compression into solid bedrock anchorages.", "duration_estimate_seconds": 4.0},
        ],
    }
    plan_b, sgs_b = plan_episode_scene_graphs(ep_bridge)
    for seg, sg in zip(plan_b.segments, sgs_b):
        ents = set(seg.primary_concept.entity_types())
        assert "seismic_wave" not in ents, f"Off-domain seismic_wave leaked into engineering: {ents}"
        assert "urban_building" not in ents, f"Off-domain urban_building leaked into engineering: {ents}"
        assert "seismic" not in sg.editorial_headline.lower()
        assert "urban" not in sg.editorial_headline.lower()

    # Geophysics: 'compression' in an earthquake topic STILL legitimately resolves to seismic_wave!
    seg_eq = analyze_narration_segment(
        "Primary P-waves push and pull rock in longitudinal compression.",
        topic="How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        pillar="science",
    )
    assert "seismic_wave" in seg_eq.primary_concept.entity_types()


def test_reusable_asset_action_compatibility_positive_and_negative() -> None:
    """Multi-actor scenes pass when primary action is supported; contradictory actions still block."""
    reg = get_default_registry()

    # Positive: multi-actor seismic alert scene (primary=sensor_detection, secondary=shaking)
    seg_alert = analyze_narration_segment(
        narration="seconds before shaking reaches cities",
        parent_narration="Measuring that arrival gap lets seismologists broadcast early earthquake alerts seconds before shaking reaches cities.",
        topic="How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        segment_id="S06_02",
    )
    station = reg.get("eq_illustrated_station")
    assert station is not None
    ok, reason = reg.check_action_compatibility(station, seg_alert.primary_concept)
    assert ok is True, f"Valid multi-actor alert scene should pass: {reason}"

    # Negative: primary action is violent building sway -> calm resilient outro MUST STILL BE REJECTED!
    seg_sway = analyze_narration_segment(
        narration="Tall buildings begin swaying violently across the valley.",
        topic="How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        segment_id="S04_02",
    )
    outro = reg.get("eq_resilient_city_outro")
    assert outro is not None
    ok_bad, _reason_bad = reg.check_action_compatibility(outro, seg_sway.primary_concept)
    assert ok_bad is False, "Calm outro must still fail action compatibility on primary violent building sway"


def test_stage_specific_declarative_composition_produces_distinct_geometry() -> None:
    """Different visual_stages (establish, zoom_detail, cutaway, micro_mechanism, synthesis) must render distinct focal geometry."""
    for topic, narr in (
        ("How Photosynthesis Turns Sunlight Into Plant Energy", "Inside green leaf chloroplasts, sunlight splits water molecules into glucose."),
        ("How Suspension Bridges Carry Massive Loads Across Wide Valleys", "Steel suspension cables carry heavy deck tension across tall towers anchored in bedrock."),
    ):
        ep = {
            "topic": topic,
            "pillar": "science",
            "scenes": [{"narration": narr, "duration_estimate_seconds": 3.0} for _ in range(6)],
        }
        _plan, sgs = plan_episode_scene_graphs(ep)
        frames = [render_scene_graph(sg, t=0.5, suppress_editorial_header=True).convert("RGB").crop((40, 260, 680, 920)) for sg in sgs]
        # Verify establish vs cutaway vs micro_mechanism vs synthesis differ substantially in actual pixel geometry!
        diff_ec = sum(ImageStat.Stat(ImageChops.difference(frames[0], frames[2])).mean) / 3.0
        diff_cm = sum(ImageStat.Stat(ImageChops.difference(frames[2], frames[4])).mean) / 3.0
        diff_ms = sum(ImageStat.Stat(ImageChops.difference(frames[4], frames[5])).mean) / 3.0
        assert diff_ec > 6.0, f"{topic}: establish vs cutaway too similar ({diff_ec:.2f})"
        assert diff_cm > 6.0, f"{topic}: cutaway vs micro_mechanism too similar ({diff_cm:.2f})"
        assert diff_ms > 6.0, f"{topic}: micro_mechanism vs synthesis too similar ({diff_ms:.2f})"
