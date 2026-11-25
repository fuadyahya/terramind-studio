"""Unit tests for Stage 1 (Semantic Contracts & Analyzer) and Stage 2 (Semantic Asset Registry)."""
from __future__ import annotations

from production.water.semantic import (
    analyze_episode_semantics,
    analyze_narration_segment,
    get_default_registry,
)


def test_seismic_building_sway_semantic_extraction() -> None:
    seg = analyze_narration_segment(
        narration="Tall buildings begin swaying violently across the valley.",
        topic="How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        pillar="science",
        segment_id="S04_02",
        start_time=44.33,
        end_time=48.04,
    )
    assert seg.validate() == []
    c = seg.primary_concept
    assert c.concept == "earthquake_induced_building_oscillation"
    assert "urban_building" in c.entity_types()
    assert "valley" in c.entity_types()
    assert "buildings_oscillate_laterally" in c.actions
    assert c.properties.get("motion") == "lateral_oscillation"
    assert c.properties.get("intensity") == "violent"
    assert c.spatial_context == "urban_valley"
    assert c.confidence >= 0.75
    assert not c.uncertain


def test_domain_independence_unseen_topic_photosynthesis() -> None:
    seg = analyze_narration_segment(
        narration="Inside green leaf chloroplasts, sunlight splits water molecules to convert carbon dioxide into glucose.",
        topic="How Photosynthesis Turns Sunlight Into Plant Energy",
        pillar="science",
        segment_id="P01_01",
        start_time=0.0,
        end_time=4.0,
    )
    assert seg.validate() == []
    c = seg.primary_concept
    assert c.hierarchy.domain == "biology"
    assert "biological_cell" in c.entity_types()
    assert "biological_conversion" in c.actions
    assert c.concept == "photosynthesis_light_energy_conversion"
    assert c.confidence >= 0.70


def test_low_confidence_segment_flags_uncertainty() -> None:
    seg = analyze_narration_segment(
        narration="It simply happens.",
        topic="Unknown Abstract Notion",
        pillar="general",
        segment_id="U01_01",
        start_time=0.0,
        end_time=2.5,
    )
    assert seg.validate() == []
    assert seg.primary_concept.uncertain is True
    assert seg.human_review_required is True
    assert seg.confidence < 0.55


def test_asset_registry_negative_compatibility_rejects_coffee_cup_and_anachronisms() -> None:
    reg = get_default_registry()

    # 1. Coffee cup must be rejected for building sway
    sway_seg = analyze_narration_segment(
        "Tall buildings begin swaying violently across the valley.",
        topic="Earthquake Seismic Waves",
        segment_id="S04_02",
    )
    coffee_asset = reg.get("eq_coffee_ripple")
    assert coffee_asset is not None
    res_coffee = reg.score_asset(coffee_asset, sway_seg.primary_concept)
    assert res_coffee.compatible is False
    assert len(res_coffee.rejection_reasons) >= 1

    # Top retrieved asset for building sway must be eq_valley_buildings_sway
    top = reg.retrieve(sway_seg.primary_concept, limit=3)
    assert top and top[0].asset.asset_id == "eq_valley_buildings_sway"

    # 2. Modern offshore oil platform must be rejected for an ancient Roman history scene
    hist_seg = analyze_narration_segment(
        "Roman engineers built layered basalt roads across the ancient empire.",
        topic="How Roman Roads Lasted Two Thousand Years",
        pillar="history",
        segment_id="H01_01",
    )
    rig_asset = reg.get("offshore_hero_platform")
    assert rig_asset is not None
    res_rig = reg.score_asset(rig_asset, hist_seg.primary_concept)
    assert res_rig.compatible is False
    assert any("excluded" in r.lower() or "anachronistic" in r.lower() for r in res_rig.rejection_reasons)


def test_episode_semantic_plan_progression() -> None:
    ep = {
        "topic": "How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        "pillar": "science",
        "scenes": [
            {"narration": "Locked tectonic faults snap violently at the hypocenter.", "duration_estimate_seconds": 12.0},
            {"narration": "Fast P-waves compress rock while slower S-waves shear rock sideways.", "duration_estimate_seconds": 13.0},
            {"narration": "Tall buildings begin swaying violently across the valley.", "duration_estimate_seconds": 12.0},
        ],
    }
    plan = analyze_episode_semantics(ep)
    assert plan.validate() == []
    assert plan.inferred_domain == "geophysics"
    assert len(plan.segments) == 3
    assert plan.concept_progression[-1] == "earthquake_induced_building_oscillation"
