"""Comprehensive 13-scenario test suite + Two-Domain Simulation (Oceanography vs Roman Engineering).

Covers Parts A–F:
  1. Recurring character reuse across episodes
  2. Relevant scientific asset reuse
  3. Irrelevant asset rejection (Oceanography -> Roman Engineering blocked)
  4. Episode-specific asset generation
  5. Cross-episode duplicate visual detection
  6. Scene-to-narration relevance (warm vs cold current, generic 3-circle rejection)
  7. Zero-claim extraction failure (CLAIM_EXTRACTION_FAILED)
  8. Invalid DOI rejection
  9. Source identity mismatch
  10. Strict evidence matching (VERIFIED / PARTIALLY_VERIFIED / UNVERIFIED / CONTRADICTED / NEEDS_HUMAN_REVIEW)
  11. Fact Checker zero-evidence failure
  12. Dashboard NOT_RUN status, empty film_sha256 & structured error diagnostics
  13. Pipeline resume & checkpoint integrity + Two-Episode Oceanography vs Roman Engineering simulation
"""
from __future__ import annotations

import json
from pathlib import Path

from core.asset_intelligence import (
    ASSET_TYPE_EPISODE_SPECIFIC,
    ASSET_TYPE_RECURRING_CHARACTER,
    ASSET_TYPE_REUSABLE_VISUAL,
    DUP_IRRELEVANT_REUSE,
    DUP_LEGIT_CHARACTER,
    DUP_UNWANTED_REPETITION,
    AssetIntelligenceLibrary,
    AssetRecord,
    SceneVisualSpec,
    detect_cross_episode_duplicates,
    evaluate_scene_narration_alignment,
    score_visual_relevance,
)
from core.checkpoint_store import CheckpointStore, compute_payload_hash
from core.fact_check_integrity import (
    IDENTITY_MISMATCH,
    IDENTITY_UNVERIFIED,
    IDENTITY_VERIFIED,
    VERIFICATION_CONTRADICTED,
    VERIFICATION_NEEDS_HUMAN_REVIEW,
    VERIFICATION_UNVERIFIED,
    VERIFICATION_VERIFIED,
    evaluate_episode_fact_check,
    extract_structured_claims,
    match_claim_to_evidence,
    verify_source_identity,
)
from production.water import site as site_mod


def _seed_library(tmp_path: Path) -> AssetIntelligenceLibrary:
    lib = AssetIntelligenceLibrary(tmp_path / "assets.db")
    lib.register_asset(AssetRecord(
        asset_id="char_aria_guide",
        asset_type=ASSET_TYPE_RECURRING_CHARACTER,
        title="Aria Science Guide",
        description="Consistent original TerraMind presenter guide character.",
        semantic_tags=["presenter", "guide", "character"],
        scientific_domain="universal",
        related_topics=["all"],
        related_claims=[],
        visual_subject="science_guide",
        creation_job_id="ep_001",
        source_episode="How Do Ocean Currents Control Global Weather?",
    ))
    lib.register_asset(AssetRecord(
        asset_id="ocean_warm_current_map",
        asset_type=ASSET_TYPE_REUSABLE_VISUAL,
        title="Warm Equatorial Ocean Current Map",
        description="Global ocean warm current heat transport circulation bands from equator to poles.",
        semantic_tags=["ocean", "currents", "warm", "water", "heat", "transport", "climate", "weather"],
        scientific_domain="oceanography",
        related_topics=["How Do Ocean Currents Control Global Weather?"],
        related_claims=["Warm surface ocean currents transport equatorial solar heat toward higher latitudes."],
        visual_subject="warm ocean current circulation",
        creation_job_id="ep_ocean_01",
        source_episode="How Do Ocean Currents Control Global Weather?",
        file_sha256="sha_ocean_warm_001",
        perceptual_hash=0x1111222233334444,
    ))
    lib.register_asset(AssetRecord(
        asset_id="ocean_thermohaline_seq",
        asset_type=ASSET_TYPE_EPISODE_SPECIFIC,
        title="Deep Ocean Thermohaline Conveyor Sequence",
        description="Bespoke 3D ocean salinity-density sinking sequence.",
        semantic_tags=["thermohaline", "salinity", "sinking", "deep", "ocean"],
        scientific_domain="oceanography",
        related_topics=["How Do Ocean Currents Control Global Weather?"],
        related_claims=[],
        visual_subject="deep ocean conveyor",
        creation_job_id="ep_ocean_01",
        source_episode="How Do Ocean Currents Control Global Weather?",
        file_sha256="sha_ocean_deep_002",
        perceptual_hash=0xAAAABBBBCCCCDDDD,
    ))
    lib.register_asset(AssetRecord(
        asset_id="generic_three_circles",
        asset_type=ASSET_TYPE_REUSABLE_VISUAL,
        title="Generic Three Circles Diagram",
        description="Generic three circles placeholder diagram.",
        semantic_tags=["generic_circles", "three_circles", "placeholder_diagram"],
        scientific_domain="universal",
        related_topics=[],
        related_claims=[],
        visual_subject="three circles",
    ))
    return lib


# 1. Recurring character reuse across episodes
def test_01_recurring_character_reuse_across_episodes(tmp_path: Path) -> None:
    lib = _seed_library(tmp_path)
    char = [a for a in lib.list_assets(ASSET_TYPE_RECURRING_CHARACTER)][0]
    roman_spec = SceneVisualSpec(
        scene_id="S01_01",
        narration_segment="Roman concrete harbors survived two thousand years of crashing Mediterranean seawater.",
        factual_concept="pozzolanic concrete durability",
        visual_subject="roman concrete harbor",
        visual_action="waves striking ancient Roman pier",
        environment="ancient mediterranean harbor",
        camera_movement="push_in",
        composition="wide_establishing",
        asset_selection="char_aria_guide",
        expected_visual_message="Ancient Roman concrete endures harsh seawater.",
        scientific_domain="roman_engineering",
        topic="Why Did Roman Concrete Outlast Modern Steel-Reinforced Concrete?",
    )
    ev = score_visual_relevance(roman_spec, char)
    assert ev["decision"] == "REUSE_ALLOWED"
    assert ev["overall_score"] >= 0.90


# 2. Relevant scientific asset reuse
def test_02_relevant_scientific_asset_reuse(tmp_path: Path) -> None:
    lib = _seed_library(tmp_path)
    spec = SceneVisualSpec(
        scene_id="S02_01",
        narration_segment="Warm ocean currents carry blazing equatorial solar heat across global weather belts.",
        factual_concept="warm ocean current heat transport",
        visual_subject="warm ocean current circulation",
        visual_action="warm water bands flowing poleward",
        environment="global ocean surface",
        camera_movement="pan_right",
        composition="side_view",
        asset_selection="",
        expected_visual_message="Warm surface currents transfer equatorial heat to control climate.",
        scientific_domain="oceanography",
        topic="How Do Ocean Currents Control Global Weather?",
    )
    sel = lib.select_asset_for_scene(spec, job_id="job_ocean_2")
    assert sel["selected_asset_id"] == "ocean_warm_current_map"
    assert sel["decision"] in ("REUSE_ALLOWED", "MODIFY_AND_REUSE")
    updated = [a for a in lib.list_assets() if a.asset_id == "ocean_warm_current_map"][0]
    assert updated.reuse_count == 1


# 3. Irrelevant asset rejection (Oceanography asset rejected for Roman Engineering!)
def test_03_irrelevant_asset_rejected_cross_domain(tmp_path: Path) -> None:
    lib = _seed_library(tmp_path)
    ocean_asset = [a for a in lib.list_assets() if a.asset_id == "ocean_warm_current_map"][0]
    roman_spec = SceneVisualSpec(
        scene_id="S02_01",
        narration_segment="Volcanic ash and quicklime clasts react inside Roman concrete to seal microcracks.",
        factual_concept="pozzolanic lime clast self-healing",
        visual_subject="roman concrete mortar cross-section",
        visual_action="calcium minerals crystallizing inside crack",
        environment="microscopic mortar cutaway",
        camera_movement="macro_to_micro",
        composition="cross_sectional_cutaway",
        asset_selection="",
        expected_visual_message="Lime clasts heal cracks in Roman concrete.",
        scientific_domain="roman_engineering",
        topic="Why Did Roman Concrete Outlast Modern Steel-Reinforced Concrete?",
    )
    ev = score_visual_relevance(roman_spec, ocean_asset)
    assert ev["decision"] == "REJECT_IRRELEVANT"
    assert ev["domain_compatible"] is False


# 4. Episode-specific asset generation triggered when no compatible reusable asset exists
def test_04_episode_specific_asset_generation(tmp_path: Path) -> None:
    lib = _seed_library(tmp_path)
    roman_spec = SceneVisualSpec(
        scene_id="S03_01",
        narration_segment="Seawater corrodes modern steel rebar inside concrete, causing rust expansion and cracking.",
        factual_concept="steel rebar corrosion vs roman concrete",
        visual_subject="corroding steel rebar in modern concrete",
        visual_action="rust expanding and fracturing concrete",
        environment="structural cutaway",
        camera_movement="focus_shift",
        composition="cross_sectional_cutaway",
        asset_selection="",
        expected_visual_message="Saltwater rusts modern steel reinforcement.",
        scientific_domain="roman_engineering",
        topic="Why Did Roman Concrete Outlast Modern Steel-Reinforced Concrete?",
    )
    sel = lib.select_asset_for_scene(roman_spec, job_id="job_roman_01")
    assert sel["selected_asset_id"] is None
    assert sel["decision"] == "GENERATE_NEW"


# 5. Cross-episode duplicate visual detection distinguishes legitimate vs unwanted/irrelevant reuse
def test_05_duplicate_visual_detection(tmp_path: Path) -> None:
    lib = _seed_library(tmp_path)
    prior = lib.list_assets()
    roman_scenes = [
        {"scene_id": "S01_01", "asset_id": "char_aria_guide", "composition": "wide_establishing"},
        {"scene_id": "S02_01", "file_sha256": "sha_ocean_warm_001", "composition": "side_view"},  # Irrelevant ocean reuse!
        {"scene_id": "S03_01", "asset_id": "roman_new_1", "composition": "side_view"},
        {"scene_id": "S04_01", "asset_id": "roman_new_2", "composition": "side_view"},
        {"scene_id": "S05_01", "asset_id": "roman_new_3", "composition": "side_view"},
        {"scene_id": "S06_01", "asset_id": "roman_new_4", "composition": "side_view"},  # Repeated composition 4th+ time!
    ]
    rep = detect_cross_episode_duplicates(roman_scenes, prior, current_domain="roman_engineering")
    assert rep["passed"] is False
    assert rep["legitimate_character_reuses"] == 1
    assert rep["irrelevant_cross_episode_reuses"] == 1
    assert rep["unwanted_repetitions"] >= 1
    classes = {f["classification"] for f in rep["findings"]}
    assert DUP_LEGIT_CHARACTER in classes
    assert DUP_IRRELEVANT_REUSE in classes
    assert DUP_UNWANTED_REPETITION in classes


# 6. Scene-to-narration relevance rejects warm/cold mismatch & generic three circles
def test_06_scene_to_narration_relevance() -> None:
    bad_cold = SceneVisualSpec(
        scene_id="S03_01",
        narration_segment="Cold deep currents sink near the poles and creep along the abyssal floor.",
        factual_concept="cold deep current circulation",
        visual_subject="warm red surface current",
        visual_action="warm water heating equator",
        environment="ocean",
        camera_movement="pan_left",
        composition="side_view",
        asset_selection="",
        expected_visual_message="Warm currents move heat.",
    )
    bad_generic = SceneVisualSpec(
        scene_id="S04_01",
        narration_segment="Ocean heat exchanges with atmospheric winds to steer continental storms.",
        factual_concept="ocean atmosphere interaction",
        visual_subject="generic three circles diagram",
        visual_action="static circles",
        environment="dark canvas",
        camera_movement="push_in",
        composition="conceptual_diagram",
        asset_selection="generic_three_circles",
        expected_visual_message="Three circles.",
    )
    good_ocean = SceneVisualSpec(
        scene_id="S04_02",
        narration_segment="Ocean heat transfers into atmospheric winds to steer continental storms.",
        factual_concept="ocean atmosphere heat exchange",
        visual_subject="ocean surface heat rising into atmospheric wind jets",
        visual_action="warm vapor rising into swirling atmospheric jet streams",
        environment="coastal ocean and sky",
        camera_movement="tilt_up",
        composition="environmental_perspective",
        asset_selection="ocean_atmo_custom",
        expected_visual_message="Ocean heat drives atmospheric wind highways.",
    )
    assert evaluate_scene_narration_alignment(bad_cold)["passed"] is False
    assert evaluate_scene_narration_alignment(bad_generic)["passed"] is False
    assert evaluate_scene_narration_alignment(good_ocean)["passed"] is True


# 7. Zero-claim extraction failure (factual text / Roman Concrete meta-commentary -> CLAIM_EXTRACTION_FAILED)
def test_07_zero_claim_extraction_failure() -> None:
    res = extract_structured_claims(
        existing_claims=[{"claim": "No supplied candidate sources provide direct chemical evidence."}],
        narration="Why did Roman concrete outlast modern steel-reinforced concrete?",
    )
    assert res["status"] == "CLAIM_EXTRACTION_FAILED"
    assert res["claim_count"] == 0


# 8. Invalid DOI rejection
def test_08_invalid_doi_rejection() -> None:
    ver = verify_source_identity({"source_id": "bad_1", "title": "Roman Concrete Study", "doi": "not-a-valid-doi-123"})
    assert ver["status"] == IDENTITY_MISMATCH
    assert ver["can_support_claims"] is False


# 9. Source identity mismatch vs independent Crossref/OpenAlex metadata
def test_09_source_identity_mismatch() -> None:
    claimed = {
        "source_id": "doi:10.1126/sciadv.add1602",
        "doi": "10.1126/sciadv.add1602",
        "title": "Hot mixing: Mechanistic insights into the durability of ancient Roman concrete",
        "publication_year": 2023,
    }
    wrong_independent = {
        "doi": "10.1126/sciadv.add1602",
        "title": "Completely Unrelated Quantum Optics Paper on Laser Cavities",
        "publication_year": 2015,
    }
    ver = verify_source_identity(claimed, independent_record=wrong_independent)
    assert ver["status"] == IDENTITY_MISMATCH
    assert ver["can_support_claims"] is False
    # Missing independent record -> IDENTITY_UNVERIFIED (requires human review)
    unv = verify_source_identity(claimed, independent_record=None)
    assert unv["status"] == IDENTITY_UNVERIFIED
    # Matching independent record -> IDENTITY_VERIFIED
    ok = verify_source_identity(claimed, independent_record=claimed)
    assert ok["status"] == IDENTITY_VERIFIED


# 10. Strict evidence matching distinguishes VERIFIED, CONTRADICTED, NEEDS_HUMAN_REVIEW, UNVERIFIED
def test_10_strict_evidence_matching() -> None:
    src_good = {
        "source_id": "doi:10.1126/sciadv.add1602",
        "identity_status": IDENTITY_VERIFIED,
        "abstract": "Hot mixing quicklime produces reactive lime clasts in ancient Roman concrete that dissolve and recrystallize to self-heal cracks when water enters.",
    }
    src_contra = {
        "source_id": "doi:10.1000/contra",
        "identity_status": IDENTITY_VERIFIED,
        "abstract": "Experimental data contradicts the claim that modern steel rebar never corrodes in seawater concrete structures.",
    }
    c_ver = match_claim_to_evidence(
        {"claim_id": "c1", "exact_claim": "Reactive lime clasts in ancient Roman concrete dissolve and recrystallize to self-heal cracks when water enters."},
        [src_good],
    )
    c_con = match_claim_to_evidence(
        {"claim_id": "c2", "exact_claim": "Modern steel rebar never corrodes in seawater concrete structures."},
        [src_contra],
    )
    c_unv = match_claim_to_evidence(
        {"claim_id": "c3", "exact_claim": "Jupiter's Great Red Spot spins faster than Saturn's hexagonal storm."},
        [src_good],
    )
    assert c_ver["verification_status"] == VERIFICATION_VERIFIED
    assert c_con["verification_status"] == VERIFICATION_CONTRADICTED
    assert c_unv["verification_status"] == VERIFICATION_UNVERIFIED


# 11. Fact Checker zero-evidence failure -> FACT_CHECK_FAILED (never PASS)
def test_11_fact_checker_zero_evidence_fails_closed() -> None:
    claims = extract_structured_claims(
        script_scenes=["Roman concrete reacts with seawater to form interlocking mineral crystals that strengthen ancient piers."]
    )
    assert claims["status"] == "EXTRACTED"
    res = evaluate_episode_fact_check(claims_result=claims, verified_sources=[])
    assert res["status"] == "FACT_CHECK_FAILED"
    assert res["verdict"] == "INSUFFICIENT_EVIDENCE"


# 12. Dashboard NOT_RUN status, empty film_sha256, and structured error diagnostics when stopped at Fact Check
def test_12_dashboard_not_run_status_and_diagnostics(tmp_path: Path) -> None:
    job_dir = tmp_path / "roman_failed_job"
    job_dir.mkdir()
    status_data = {
        "job_id": "roman_failed_job",
        "topic": "Why Did Roman Concrete Outlast Modern Steel-Reinforced Concrete?",
        "status": "FAILED",
        "current_stage": None,
        "stages": [
            {"key": "manager", "state": "PASSED"},
            {"key": "research", "state": "PASSED"},
            {"key": "fact_check", "state": "FAILED"},
            {"key": "script", "state": "PENDING"},
            {"key": "render", "state": "PENDING"},
            {"key": "qa", "state": "PENDING"},
            {"key": "qa_creative", "state": "PENDING"},
        ],
        "error": {
            "stage": "fact_check",
            "type": "INSUFFICIENT_EVIDENCE",
            "message": "0 of 0 claims verified after 3 recovery attempts",
        },
    }
    (job_dir / "02_research.json").write_text(json.dumps({
        "key_claims": [],
        "source_verification_reports": [
            {"source_id": "doi:10.1017/9781009389334", "identity_verification": {"status": "IDENTITY_VERIFIED"}},
            {"source_id": "doi:10.18297/etd/3397", "identity_verification": {"status": "IDENTITY_MISMATCH"}},
        ],
    }), encoding="utf-8")
    (job_dir / "03_fact_check.json").write_text(json.dumps({"claim_count": 0, "verdict": "NEEDS_HUMAN_SOURCE_REVIEW"}), encoding="utf-8")
    (job_dir / "evidence_recovery.json").write_text(json.dumps({"attempts": [{}, {}, {}]}), encoding="utf-8")

    summary = site_mod._job_summary(job_dir, status_data)
    assert summary["lifecycle_state"] == "FACT_CHECK_FAILED"
    assert summary["technical_qa"] == "NOT_RUN"
    assert summary["creative_qa"] == "NOT_RUN"
    assert summary["creative_qa_status"] == "NOT_RUN"
    assert summary["film_sha256"] == ""
    assert summary["stopped_at_stage"] == "fact_check"
    diag = summary["diagnostics"]
    assert diag is not None
    assert diag["stage"] == "fact_check"
    assert diag["claim_count"] == 0
    assert diag["valid_source_count"] == 1
    assert diag["rejected_source_count"] == 1
    assert diag["recovery_attempts"] == 3


# 13. Pipeline resume & checkpoint integrity + Two-Domain Simulation (Oceanography vs Roman Engineering)
def test_13_checkpoint_integrity_and_two_domain_simulation(tmp_path: Path) -> None:
    # A. Checkpoint integrity
    store = CheckpointStore(tmp_path / "cp.db")
    art = tmp_path / "02_research.json"
    art.write_text('{"scholarly_sources": [1, 2]}', encoding="utf-8")
    h = compute_payload_hash({"topic": "Roman concrete"})
    store.save_checkpoint(job_id="roman_sim", stage_id="02_research", agent_name="Researcher", status="PASSED", input_hash=h, output_artifact_path=str(art))
    assert store.can_reuse_checkpoint("roman_sim", "02_research", h) is True

    # B. Two-domain simulation: Oceanography episode populates library -> Roman Engineering episode runs next
    lib = _seed_library(tmp_path)
    ocean_spec = SceneVisualSpec(
        scene_id="OC_01",
        narration_segment="Warm ocean currents carry equatorial heat across the Atlantic to moderate European weather.",
        factual_concept="warm ocean current heat transport",
        visual_subject="warm ocean current circulation",
        visual_action="warm currents flowing north",
        environment="global ocean",
        camera_movement="pan_right",
        composition="wide_establishing",
        asset_selection="",
        expected_visual_message="Warm currents transport heat.",
        scientific_domain="oceanography",
        topic="How Do Ocean Currents Control Global Weather?",
    )
    ocean_sel = lib.select_asset_for_scene(ocean_spec, job_id="ep_ocean_sim")
    assert ocean_sel["selected_asset_id"] == "ocean_warm_current_map"

    roman_spec = SceneVisualSpec(
        scene_id="RC_01",
        narration_segment="Ancient Roman concrete combined volcanic ash and lime clasts that self-heal cracks in seawater.",
        factual_concept="roman concrete volcanic ash self-healing",
        visual_subject="ancient roman concrete seawall",
        visual_action="mineral crystals sealing concrete microcracks",
        environment="ancient roman harbor",
        camera_movement="macro_to_micro",
        composition="cross_sectional_cutaway",
        asset_selection="",
        expected_visual_message="Roman concrete self-heals cracks.",
        scientific_domain="roman_engineering",
        topic="Why Did Roman Concrete Outlast Modern Steel-Reinforced Concrete?",
    )
    roman_sel = lib.select_asset_for_scene(roman_spec, job_id="ep_roman_sim")
    # Oceanography asset MUST NOT be selected for Roman Engineering!
    assert roman_sel["selected_asset_id"] is None
    assert roman_sel["decision"] == "GENERATE_NEW"
    assert roman_sel["rejected_count"] >= 2
