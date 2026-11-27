"""Phase 2 Milestone 4 tests: Genuine Low-Poly 3D rasterizer, 70:30 ratio planner & contextual Asset Intelligence."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from core.asset_intelligence import (
    AssetIntelligenceLibrary,
    SceneVisualSpec,
    disambiguate_domain_terms,
    score_visual_relevance,
    seed_default_asset_catalog,
)
from production.water.semantic.declarative_renderer import DEFAULT_PALETTE, render_scene_graph
from production.water.semantic.lowpoly_3d import LOWPOLY_3D_MODELS, render_lowpoly_3d_scene
from production.water.semantic.pipeline_bridge import scene_graph_from_dict
from production.water.semantic.planner import assign_visual_modes_70_30, measure_visual_mode_ratio
from production.water.semantic.scene_graph import SceneCamera, SceneEnvironment, SceneGraph, SceneObject


def test_all_8_lowpoly_3d_models_render_with_real_motion():
    assert len(LOWPOLY_3D_MODELS) >= 8
    for name in LOWPOLY_3D_MODELS:
        im1 = Image.new("RGBA", (720, 1280), (15, 23, 34, 255))
        im2 = Image.new("RGBA", (720, 1280), (15, 23, 34, 255))
        m1 = render_lowpoly_3d_scene(im1, name, DEFAULT_PALETTE, t=0.1, camera_movement="orbit")
        m2 = render_lowpoly_3d_scene(im2, name, DEFAULT_PALETTE, t=0.8, camera_movement="orbit")
        assert m1["rendered_3d"] is True
        assert m1["faces_drawn"] >= 10
        assert m1["camera_yaw_deg"] != m2["camera_yaw_deg"]
        arr1 = np.asarray(im1, dtype=np.int16)
        arr2 = np.asarray(im2, dtype=np.int16)
        mean_diff = float(np.abs(arr1 - arr2).mean())
        assert mean_diff > 0.35, f"3D model {name} produced insufficient inter-frame motion: {mean_diff}"


def test_70_30_duration_ratio_across_timelines_and_round_trip():
    for count in (6, 12, 18):
        sgs = []
        stages = ["establish", "zoom_detail", "cutaway", "force_flow", "micro_mechanism", "synthesis"]
        t_cur = 0.0
        for i in range(count):
            dur = 3.5 + (i % 3) * 0.5
            sgs.append(
                SceneGraph(
                    scene_id=f"scene_{i+1:02d}",
                    segment_id=f"S01_{i+1:02d}",
                    concept="ocean_current_flow",
                    environment=SceneEnvironment(environment_id="open_ocean", domain="oceanography"),
                    camera=SceneCamera(movement="orbit"),
                    objects=[SceneObject(id="obj1", primitive="earth_globe", object_type="celestial_body")],
                    start_time=t_cur,
                    end_time=t_cur + dur,
                    visual_stage=stages[i % len(stages)],
                )
            )
            t_cur += dur

        rep = assign_visual_modes_70_30(sgs, default_domain="oceanography")
        assert 0.65 <= rep["ratio_2d"] <= 0.75, f"count={count}: {rep}"
        assert 0.25 <= rep["ratio_3d"] <= 0.35, f"count={count}: {rep}"
        assert rep["within_target_band"] is True

        # Round-trip serialization preserves 3D mode & model + renders cleanly
        three_d_sg = next(s for s in sgs if s.visual_mode == "lowpoly_3d")
        rehydrated = scene_graph_from_dict(three_d_sg.to_dict())
        assert rehydrated.visual_mode == "lowpoly_3d"
        assert rehydrated.lowpoly_model == three_d_sg.lowpoly_model
        frame = render_scene_graph(rehydrated, DEFAULT_PALETTE, t=0.45)
        assert frame.size == (720, 1280)


def test_seeded_asset_library_has_25_plus_assets_and_disambiguates_quiet_space(tmp_path: Path):
    lib = AssetIntelligenceLibrary(db_path=str(tmp_path / "assets.db"))
    n_seeded = seed_default_asset_catalog(lib)
    assert n_seeded >= 25
    all_assets = lib.list_assets()
    assert len(all_assets) >= 25

    dis = disambiguate_domain_terms("Sitting in a quiet space helps your prefrontal cortex calm down.", declared_domain="space")
    assert "outer_space" in dis["suppressed_concepts"]
    assert dis["resolved_domain"] == "psychology"

    space_asset = next(a for a in all_assets if a.asset_id == "lp3d_planet_orbit")
    spec = SceneVisualSpec(
        scene_id="S01_01",
        narration_segment="Creating a quiet space in your office lowers cognitive load.",
        factual_concept="attention_recovery",
        visual_subject="quiet room focus",
        visual_action="calm reflection",
        environment="study_room",
        camera_movement="push_in",
        composition="medium_subject",
        asset_selection="lp3d_planet_orbit",
        expected_visual_message="Quiet room cognitive attention stage",
        scientific_domain="psychology",
        topic="How Quiet Environments Restore Focus",
    )
    score = score_visual_relevance(spec, space_asset)
    assert score["decision"] == "REJECT_IRRELEVANT"
    assert score["domain_compatible"] is False
