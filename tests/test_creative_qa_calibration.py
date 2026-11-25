"""Creative QA 4.0 calibration & discrimination regression fixtures.

Verifies that calibrated Creative QA 4.0 measurably distinguishes:
1. Clean title vs Clipped title.
2. Clean callout vs Clipped callout.
3. Clean seismic scene vs Seismic scene with unrelated bar-chart contamination.
4. Clean Atlas-native scene vs Repetitive scene sequence.
5. Human review flag remains mandatory (`human_review_required=True`).
"""
from __future__ import annotations

import unittest
from PIL import Image, ImageDraw

from production.water import creative_qa, kinetic_text


def _base_dims(edge_pct: float = 1.8) -> dict:
    return {
        "art_direction": {"status": "PASS"},
        "continuity": {"status": "PASS"},
        "camera": {"status": "PASS", "measurements": {}},
        "depth": {"status": "PASS", "measurements": {"mean_edge_density_percent": edge_pct}},
        "kinetic_typography": {"status": "PASS"},
        "narration_synchronization": {"status": "PASS"},
        "informational_motion": {"status": "PASS"},
        "hook": {"status": "PASS"},
    }


def _base_c3() -> dict:
    return {
        "metrics": {
            "visual_hierarchy_score": 1.0,
            "camera_variation": {"distinct_modes": 6},
            "motion_craft_score": 96.0,
            "narration_visual_relevance_ratio": 1.0,
            "generic_fallback_ratio": 0.0,
            "max_static_frame_span_seconds": 0.0,
            "character_consistency_verified": True,
        }
    }


def _ctx(topic: str, shots: list[dict], dur: float = 80.0) -> dict:
    return {
        "episode": {"topic": topic, "atlas_visual_plan": {"domain": "auto"}},
        "scenes": [{"narration": topic}],
        "cinematic_storyboard": {"shots": shots},
        "qa": {"probe": {"format": {"duration": str(dur)}}},
    }


class CreativeQACalibrationTests(unittest.TestCase):
    def test_clipped_title_reduces_readability_and_overall_score(self):
        # Clean title frame (centered, wide margins)
        im_clean = Image.new("RGB", (720, 1280), (7, 16, 30))
        d_c = ImageDraw.Draw(im_clean)
        f = kinetic_text._font(34, bold=True)
        d_c.text((160, 110), "Clean Centered Title", font=f, fill=(248, 250, 252))

        # Clipped title frame (bright glyphs touching x=0..9 and x=711..719)
        im_clip = Image.new("RGB", (720, 1280), (7, 16, 30))
        d_x = ImageDraw.Draw(im_clip)
        d_x.text((-12, 110), "HOW OFFSHORE OIL AND GAS PLATFORMS EXTRACT ENERGY FROM SEAFLOOR", font=f, fill=(252, 252, 252))

        shots = [{"shot_renderer": "bolt_01_two_bolts", "focal_object": "asset_hex_bolt"}]
        ctx = _ctx("Follow the Bolt: Slab Pull", shots)
        q_clean = creative_qa._build_creative_qa_4(ctx, _base_dims(), _base_c3(), True, frame_sets={1: [im_clean]})
        q_clip = creative_qa._build_creative_qa_4(ctx, _base_dims(), _base_c3(), True, frame_sets={1: [im_clip]})

        self.assertFalse(q_clean["margin_clipping"]["title_clip_detected"])
        self.assertTrue(q_clip["margin_clipping"]["title_clip_detected"])
        self.assertGreater(
            q_clean["criteria"]["typography_annotation_readability"]["score"],
            q_clip["criteria"]["typography_annotation_readability"]["score"] + 0.4,
        )
        self.assertGreater(q_clean["overall_score_out_of_5"], q_clip["overall_score_out_of_5"])

    def test_clipped_callout_reduces_readability_score(self):
        im_clean = Image.new("RGB", (720, 1280), (8, 18, 32))
        d_c = ImageDraw.Draw(im_clean)
        f = kinetic_text._font(16, bold=True)
        d_c.rounded_rectangle((220, 480, 460, 520), radius=8, fill=(15, 23, 42), outline=(245, 245, 245), width=2)
        d_c.text((240, 492), "MUD CIRCULATION", font=f, fill=(248, 250, 252))

        im_clip = Image.new("RGB", (720, 1280), (8, 18, 32))
        d_x = ImageDraw.Draw(im_clip)
        for y in (460, 520, 580, 640):
            d_x.rounded_rectangle((620, y, 760, y + 36), radius=8, fill=(15, 23, 42), outline=(252, 252, 252), width=3)
            d_x.text((635, y + 10), "MUD CIRCULATION", font=f, fill=(252, 252, 252))

        shots = [{"shot_renderer": "offshore_drilling_strata", "focal_object": "asset_drill_bit"}]
        ctx = _ctx("How Offshore Oil Platforms Drill", shots)
        q_clean = creative_qa._build_creative_qa_4(ctx, _base_dims(), _base_c3(), True, frame_sets={2: [im_clean]})
        q_clip = creative_qa._build_creative_qa_4(ctx, _base_dims(), _base_c3(), True, frame_sets={2: [im_clip]})

        self.assertFalse(q_clean["margin_clipping"]["callout_clip_detected"])
        self.assertTrue(q_clip["margin_clipping"]["callout_clip_detected"])
        self.assertGreater(
            q_clean["criteria"]["typography_annotation_readability"]["score"],
            q_clip["criteria"]["typography_annotation_readability"]["score"] + 0.25,
        )

    def test_seismic_bar_chart_contamination_triggers_blocking_and_drops_score(self):
        clean_shots = [{"shot_renderer": "eq_illustrated_valley_fault", "focal_object": "asset_tectonic_fault_plane"}]
        bad_shots = [{"shot_renderer": "eq_city_morning", "focal_object": "generic_bar_chart", "visual_concept": "bar_chart dashboard_widget"}]
        q_clean = creative_qa._build_creative_qa_4(_ctx("How Earthquake Seismic Waves Travel", clean_shots), _base_dims(), _base_c3(), True)
        q_bad = creative_qa._build_creative_qa_4(_ctx("How Earthquake Seismic Waves Travel", bad_shots), _base_dims(), _base_c3(), True)

        self.assertEqual(q_clean["status"], "PASSED")
        self.assertEqual(q_bad["status"], "FAILED")
        self.assertIn("unrelated_visual_asset", q_bad["blocking_failures"])
        self.assertGreater(q_clean["overall_score_out_of_5"], q_bad["overall_score_out_of_5"] + 0.5)

    def test_atlas_native_outscores_repetitive_and_legacy_sequences(self):
        atlas_shots = [
            {"shot_renderer": "sat_01_cosmic_dance", "focal_object": "asset_satellite_primary"},
            {"shot_renderer": "sat_03_orbital_velocity", "focal_object": "asset_satellite_primary"},
        ]
        legacy_shots = [
            {"shot_renderer": "eq_city_morning", "focal_object": "asset_tectonic_fault_plane"},
            {"shot_renderer": "eq_city_morning", "focal_object": "asset_tectonic_fault_plane"},
        ]
        q_atlas = creative_qa._build_creative_qa_4(
            _ctx("How Satellites Stay in Orbit", atlas_shots), _base_dims(edge_pct=2.45), _base_c3(), True,
            uniqueness_audit={"within_episode_composition_uniqueness": 1.0},
        )
        q_rep = creative_qa._build_creative_qa_4(
            _ctx("How Earthquakes Propagate", legacy_shots), _base_dims(edge_pct=1.32), _base_c3(), True,
            uniqueness_audit={"within_episode_composition_uniqueness": 0.45},
        )
        self.assertTrue(q_atlas["human_review_required"])
        self.assertGreater(q_atlas["overall_score_out_of_5"], q_rep["overall_score_out_of_5"] + 0.20)
        self.assertGreater(
            q_atlas["criteria"]["reference_style_similarity"]["score"],
            q_rep["criteria"]["reference_style_similarity"]["score"] + 0.40,
        )


if __name__ == "__main__":
    unittest.main()
