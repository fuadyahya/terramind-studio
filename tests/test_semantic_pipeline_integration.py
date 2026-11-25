"""Integration & Failure-Injection Tests for Universal Semantic Pipeline (Stages 1–8)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from production.water import cinematic_2d
from production.water.semantic import (
    analyze_narration_segment,
    pipeline_bridge,
)
from production.water.site import JobAdmission


def test_analyzer_robustness_passive_metaphor_and_technical_terms() -> None:
    # Passive voice
    s1 = analyze_narration_segment("Tall skyscrapers are swayed violently across the valley.", topic="Earthquakes")
    assert "urban_building" in s1.primary_concept.entity_types()
    assert "buildings_oscillate_laterally" in s1.primary_concept.actions

    # Metaphor + technical biochemistry terms
    s2 = analyze_narration_segment(
        "Inside the leaf solar factory, photons strike thylakoids to turn H2O and CO2 into ATP and sugar.",
        topic="How Photosynthesis Works",
    )
    assert s2.primary_concept.hierarchy.domain == "biology"
    assert "biological_cell" in s2.primary_concept.entity_types()
    assert s2.confidence >= 0.70

    # Cosmic metaphor
    s3 = analyze_narration_segment("The satellite performs a cosmic dance falling around Earth.", topic="Satellites")
    assert s3.primary_concept.hierarchy.domain == "space"
    assert "orbital_motion" in s3.primary_concept.actions

    # Ambiguous low-confidence narration -> explicit uncertainty, never fabricated
    s4 = analyze_narration_segment("Things change over time somehow.", topic="Abstract Idea")
    assert s4.primary_concept.uncertain is True
    assert s4.human_review_required is True


def test_pipeline_bridge_routes_new_topics_to_declarative_and_blocks_injected_coffee_cup(tmp_path: Path) -> None:
    # 1. New topic (Photosynthesis) -> routed through declarative `semantic:` SceneGraphs
    ep_bio = {
        "topic": "How Photosynthesis Turns Sunlight Into Plant Energy",
        "pillar": "science",
        "scenes": [
            {"scene_number": 1, "duration_estimate_seconds": 12.0, "narration": "Inside green leaf chloroplasts, sunlight strikes chlorophyll stacks and splits water molecules."},
            {"scene_number": 2, "duration_estimate_seconds": 12.0, "narration": "Plants convert carbon dioxide and hydrogen into glucose to power cellular growth."},
        ],
    }
    cinematic_2d.build_cinematic_shotlist(ep_bio)
    res_bio = pipeline_bridge.attach_semantic_plan_to_episode(ep_bio, dest_dir=tmp_path / "bio")
    assert (tmp_path / "bio" / "semantic_alignment.json").is_file()
    assert (tmp_path / "bio" / "scene_graphs.json").is_file()
    assert (tmp_path / "bio" / "asset_selection_report.json").is_file()
    assert res_bio["asset_selection_report"]["declarative_shot_count"] >= 1
    assert all(
        str(sh.get("shot_renderer") or "").startswith("semantic:")
        for sh in ep_bio["cinematic_storyboard"]["shots"]
    )

    # 2. Failure injection: force `eq_coffee_ripple` into Seismic building-sway shot -> MUST be blocked & replaced!
    ep_eq = {
        "topic": "How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        "pillar": "science",
        "scenes": [
            {"scene_number": 1, "duration_estimate_seconds": 12.0, "narration": "Because S-waves carry strong sideways shear, tall buildings begin swaying violently across the valley."},
        ],
    }
    cinematic_2d.build_cinematic_shotlist(ep_eq)
    for sh in ep_eq["cinematic_storyboard"]["shots"]:
        if "buildings" in str(sh.get("narration_segment") or "").lower():
            sh["shot_renderer"] = "eq_coffee_ripple"
    res_eq = pipeline_bridge.attach_semantic_plan_to_episode(ep_eq, dest_dir=tmp_path / "eq")
    assert res_eq["asset_selection_report"]["negative_violations_blocked"] >= 1
    for sh in ep_eq["cinematic_storyboard"]["shots"]:
        assert str(sh.get("shot_renderer") or "").partition(":")[0] != "eq_coffee_ripple"


def test_failure_injection_blocks_bad_production_and_preserves_job_admission(tmp_path: Path) -> None:
    """Inject wrong-object defect into persisted production artifacts and verify Semantic QA blocks it without leaking JobAdmission."""
    job_dir = tmp_path / "injected_job"
    job_dir.mkdir()
    ep = {
        "topic": "How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        "pillar": "science",
        "scenes": [
            {"scene_number": 1, "duration_estimate_seconds": 4.0, "narration": "Tall buildings begin swaying violently across the valley."}
        ],
    }
    (job_dir / "episode.json").write_text(json.dumps(ep), encoding="utf-8")
    pipeline_bridge.attach_semantic_plan_to_episode(ep, dest_dir=job_dir)

    # Corrupt persisted semantic_alignment.json with forbidden eq_coffee_ripple
    al_path = job_dir / "semantic_alignment.json"
    al = json.loads(al_path.read_text(encoding="utf-8"))
    al["segments"][0]["selected_assets"] = ["eq_coffee_ripple"]
    al_path.write_text(json.dumps(al), encoding="utf-8")

    admission = JobAdmission()
    tok = admission.acquire("job_fail_1")
    assert tok is not None
    try:
        qa = pipeline_bridge.run_production_semantic_qa(job_dir, episode=ep, verify_decoded_video=False)
        assert qa["status"] == "FAILED"
        assert qa["blocking_defect_count"] >= 1
    finally:
        admission.release(tok)

    # Future job must NOT be blocked after a failed semantic QA episode
    tok2 = admission.acquire("job_next_ok")
    assert tok2 is not None
    admission.release(tok2)


@pytest.mark.parametrize(
    "topic,pillar,narration",
    [
        ("How Ocean Water Rises and Falls Back as Rain", "science", "Sunlit ocean water evaporates into rising vapor clouds before falling as rain."),
        ("How Earthquake Seismic P-Waves and S-Waves Travel Through Earth", "science", "Tall buildings begin swaying violently across the valley floor."),
        ("How Offshore Oil and Gas Platforms Drill Beneath the Seafloor", "science", "Offshore drilling rigs rotate a heavy drill bit through marine strata."),
        ("How Oil and Gas Stay Trapped Inside Underground Petroleum Reservoirs", "science", "Impermeable caprock seals gas and crude oil inside porous sandstone reservoirs."),
        ("How Do Satellites Stay in Orbit Without Running Out of Fuel", "science", "An orbiting satellite balances forward orbital velocity against Earth gravity."),
        ("How Roman Engineers Built Roads That Lasted Two Thousand Years", "history", "Roman engineers surveyed straight highways with basalt flagstones and pozzolana mortar."),
        ("How Photosynthesis Turns Sunlight Into Plant Energy", "science", "Inside green leaf chloroplasts, sunlight splits water and converts carbon dioxide into glucose."),
        ("How Suspension Bridges Carry Massive Loads Across Wide Valleys", "science", "Steel suspension cables carry heavy deck tension between tall towers anchored into bedrock."),
    ],
)
def test_eight_domain_integrated_pipeline_bridge(tmp_path: Path, topic: str, pillar: str, narration: str) -> None:
    ep = {
        "topic": topic,
        "pillar": pillar,
        "scenes": [{"scene_number": 1, "duration_estimate_seconds": 12.0, "narration": narration}],
    }
    cinematic_2d.build_cinematic_shotlist(ep)
    job_dir = tmp_path / topic[:18].replace(" ", "_")
    pipeline_bridge.attach_semantic_plan_to_episode(ep, dest_dir=job_dir)
    qa = pipeline_bridge.run_production_semantic_qa(job_dir, episode=ep, verify_decoded_video=False)
    assert qa["blocking_defect_count"] == 0, f"Failed for {topic}: {qa}"
    assert qa["domain_adapter"]["passed"] is True
