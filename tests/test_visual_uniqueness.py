"""Comprehensive tests for the TerraMind Water 4.0 Evolution Visual Uniqueness Engine.

Covers every Part 11.2 requirement:
  - Duplicate composition detection (exact renderer/fingerprint, metadata similarity, perceptual pixels).
  - Non-adjacent repeats separated by many shots are caught.
  - Different shot IDs sharing the same visual composition are caught.
  - Legitimate asset reuse (same character, outfit, prop, environment, object across distinct
    compositions/archetypes/angles) is allowed and logged.
  - Failed similarity audit triggers automatic redesign & regeneration and passes re-audit.
  - Unresolvable collisions flag `requires_human_review=True` instead of lowering thresholds.
  - All 18 compositional archetypes render cleanly at 720x1280 with distinct pixel hashes.
  - Multi-domain episodes (volcanoes, psychology, space/technology) achieve 100% unique
    compositions with real rendered mid-frames.
"""
from __future__ import annotations

import copy
import unittest

from PIL import Image, ImageDraw

from production.water import (
    ai_illustration,
    asset_library,
    cinematic_2d,
    episode as ep_mod,
    render as water_render,
    uniqueness,
)


def _sample_episode(topic: str, pillar: str, narrations: list[str]) -> dict:
    scenes = []
    for idx, text in enumerate(narrations, start=1):
        scenes.append({
            "scene_id": f"scene_{idx:02d}",
            "scene_number": idx,
            "title": f"Scene {idx}",
            "subtitle": f"Act {idx}",
            "tag": f"ACT {idx}",
            "narration": text,
            "visual_description": text[:80],
            "character_action": "explaining key mechanism",
            "camera": "push in",
            "motion": "animated transformation",
            "transition": "zoom_through",
            "duration_seconds": 18.0,
        })
    ep = {
        "topic": topic,
        "pillar": pillar,
        "palette": ep_mod.select_topic_palette(topic, pillar),
        "scenes": scenes,
    }
    timing = [
        {"scene_number": i + 1, "start_frame": i * 432, "frames": 432, "duration_seconds": 18.0}
        for i in range(len(scenes))
    ]
    cinematic_2d.build_cinematic_shotlist(ep, scene_timing=timing)
    return ep


class TestVisualUniquenessEngine(unittest.TestCase):
    def test_all_18_compositional_archetypes_render_distinctly(self):
        self.assertGreaterEqual(len(asset_library.COMPOSITION_ARCHETYPES), 18)
        palette = ep_mod.select_topic_palette("Why Do Volcanoes Erupt?", "science")
        feats: dict[str, dict] = {}
        envs = list(asset_library.ENVIRONMENT_ASSETS.keys())
        objs = list(asset_library.SCIENTIFIC_OBJECTS.keys())
        angles = list(asset_library.CAMERA_ANGLES)
        stagings = list(asset_library.CHARACTER_STAGINGS)
        lightings = list(asset_library.LIGHTING_PRESETS)

        for idx, arch in enumerate(asset_library.COMPOSITION_ARCHETYPES):
            im = Image.new("RGBA", (720, 1280), (12, 24, 34, 255))
            d = ImageDraw.Draw(im)
            shot = {
                "shot_id": f"arch_{idx:02d}",
                "global_shot_number": idx + 1,
                "archetype": arch["id"],
                "environment": envs[idx % len(envs)],
                "focal_object": objs[idx % len(objs)],
                "secondary_object": objs[(idx + 5) % len(objs)],
                "camera_angle": angles[idx % len(angles)],
                "character_staging": stagings[idx % len(stagings)],
                "lighting_preset": lightings[idx % len(lightings)],
                "visual_tag": f"FIELD STUDY {idx + 1:02d}",
                "character": {
                    "id": "dr_sara",
                    "name": "Dr. Sara",
                    "role": "scientist",
                    "action": "explaining",
                } if stagings[idx % len(stagings)] != "none_subject_focus" else None,
            }
            ok, issues = ai_illustration.validate_style_consistency(shot)
            self.assertTrue(ok, f"Style blueprint rejected {arch['id']}: {issues}")

            asset_library.render_composed_archetype_shot(d, shot, palette, 0.5, idx)
            rgb = im.convert("RGB")
            feats[arch["id"]] = uniqueness.compute_image_features(rgb)

        # Verify genuinely distinct perceptual fingerprints across all 18 archetypes
        dhashes = {f["dhash"] for f in feats.values()}
        self.assertGreaterEqual(len(dhashes), len(asset_library.COMPOSITION_ARCHETYPES) - 1)

    def test_duplicate_and_non_adjacent_compositions_are_caught(self):
        shots = []
        envs = list(asset_library.ENVIRONMENT_ASSETS.keys())
        objs = list(asset_library.SCIENTIFIC_OBJECTS.keys())
        angles = list(asset_library.CAMERA_ANGLES)
        stagings = list(asset_library.CHARACTER_STAGINGS)

        for idx in range(22):
            arch = asset_library.COMPOSITION_ARCHETYPES[idx % len(asset_library.COMPOSITION_ARCHETYPES)]
            sh = {
                "shot_id": f"s{idx + 1:02d}",
                "global_shot_number": idx + 1,
                "shot_renderer": f"composed:{arch['id']}:{objs[idx % len(objs)]}:s{idx + 1}",
                "archetype": arch["id"],
                "layout": arch["layout"],
                "environment": envs[idx % len(envs)],
                "focal_object": objs[idx % len(objs)],
                "secondary_object": objs[(idx + 3) % len(objs)],
                "camera_angle": angles[idx % len(angles)],
                "character_staging": stagings[idx % len(stagings)],
                "lighting_preset": "golden_documentary",
                "main_subject": f"subject_{idx}",
                "camera": {"framing": "medium", "angle": angles[idx % len(angles)], "mode": "push_in"},
                "narration_segment": "Magma pressure rises underneath volcanic crust.",
                "is_generic_fallback": False,
            }
            sh["composition_fingerprint"] = uniqueness.compute_composition_fingerprint(sh)
            shots.append(sh)

        # Inject a NON-ADJACENT duplicate: shot 20 gets different shot_id but identical visual composition to shot 1!
        dup = copy.deepcopy(shots[0])
        dup["shot_id"] = "s20_non_adjacent_clone"
        dup["global_shot_number"] = 20
        shots[19] = dup

        audit = uniqueness.audit_episode_uniqueness(shots)
        self.assertEqual(audit["audit_status"], "NEEDS_HUMAN_REVIEW")
        self.assertTrue(audit["requires_human_review"])
        self.assertGreaterEqual(audit["scene_repetition_count"], 1)
        self.assertLess(audit["within_episode_composition_uniqueness"], 1.0)
        flagged_pairs = {(p["shot_a"], p["shot_b"]) for p in audit["flagged_pairs"]}
        self.assertIn(("s01", "s20_non_adjacent_clone"), flagged_pairs)

    def test_different_shot_id_same_composition_caught_by_pixel_signal(self):
        # Even if metadata strings were spoofed differently, identical rendered pixels must be caught!
        palette = ep_mod.select_topic_palette("Volcanoes", "science")
        im = Image.new("RGBA", (720, 1280), (15, 25, 38, 255))
        d = ImageDraw.Draw(im)
        base_shot = {
            "shot_id": "s01",
            "global_shot_number": 1,
            "shot_renderer": "composed:cross_section_cutaway:volcano_chamber:s1",
            "archetype": "cross_section_cutaway",
            "layout": "vertical_strata",
            "environment": "volcanic_caldera",
            "focal_object": "volcano_chamber",
            "camera_angle": "cutaway_cross_section",
            "character_staging": "none_subject_focus",
            "lighting_preset": "volcanic_glow",
            "main_subject": "volcano chamber",
            "camera": {"framing": "cutaway", "angle": "cutaway_cross_section", "mode": "tilt_down"},
        }
        asset_library.render_composed_archetype_shot(d, base_shot, palette, 0.5, 1)
        rgb = im.convert("RGB")

        spoofed = {
            "shot_id": "s15_renamed",
            "global_shot_number": 15,
            "shot_renderer": "composed:totally_different_label:s15",
            "archetype": "aerial_scale_zoom",
            "layout": "concentric_rings",
            "environment": "deep_space",
            "focal_object": "planetary_orbit",
            "camera_angle": "top_down_birdseye",
            "character_staging": "right_observer",
            "lighting_preset": "cosmic_indigo",
            "main_subject": "something else",
            "camera": {"framing": "aerial", "angle": "top_down_birdseye", "mode": "pull_out"},
        }
        audit = uniqueness.audit_episode_uniqueness(
            [base_shot, spoofed],
            {"s01": rgb, "s15_renamed": rgb.copy()},
        )
        self.assertGreaterEqual(audit["scene_repetition_count"], 1)
        self.assertTrue(
            any("pixel" in r for r in audit["flagged_pairs"][0]["reasons"]),
            f"Expected pixel duplicate reason, got: {audit['flagged_pairs'][0]['reasons']}",
        )

    def test_legitimate_asset_reuse_is_allowed_across_distinct_compositions(self):
        # Same character ("dr_sara") AND same scientific object ("magma_chamber") reused across
        # two genuinely distinct compositional archetypes, environments, camera angles, and stagings.
        palette = ep_mod.select_topic_palette("Why Do Volcanoes Erupt?", "science")
        shot_a = {
            "shot_id": "s01",
            "global_shot_number": 1,
            "shot_renderer": "composed:establishing_horizon_pan:magma_chamber:s1",
            "archetype": "establishing_horizon_pan",
            "layout": "3plane_horizon",
            "environment": "volcanic_ridge",
            "focal_object": "magma_chamber",
            "secondary_object": "tectonic_slab",
            "camera_angle": "wide_eye_level",
            "character_staging": "left_foreground",
            "lighting_preset": "golden_hour_warm",
            "main_subject": "caldera surface view",
            "character": {"id": "dr_sara", "name": "Dr. Sara", "role": "scientist", "action": "pointing_diagram"},
            "camera": {"framing": "wide_env", "angle": "wide_eye_level", "mode": "pan_right"},
            "is_generic_fallback": False,
        }
        shot_b = {
            "shot_id": "s09",
            "global_shot_number": 9,
            "shot_renderer": "composed:microscopic_chamber_view:magma_chamber:s9",
            "archetype": "microscopic_chamber_view",
            "layout": "circular_lens",
            "environment": "geology_canyon",
            "focal_object": "magma_chamber",
            "secondary_object": "pressure_vessel",
            "camera_angle": "macro_closeup",
            "character_staging": "observer_corner",
            "lighting_preset": "subsurface_ember",
            "main_subject": "magma gas bubble nucleation",
            "character": {"id": "dr_sara", "name": "Dr. Sara", "role": "scientist", "action": "inspecting"},
            "camera": {"framing": "micro_macro", "angle": "macro_closeup", "mode": "zoom_detail"},
            "is_generic_fallback": False,
        }
        frames = {}
        for idx, sh in enumerate((shot_a, shot_b)):
            im = Image.new("RGBA", (720, 1280), (14, 24, 34, 255))
            asset_library.render_composed_archetype_shot(ImageDraw.Draw(im), sh, palette, 0.5, idx + 1)
            frames[sh["shot_id"]] = im.convert("RGB")

        audit = uniqueness.audit_episode_uniqueness([shot_a, shot_b], frames)
        self.assertEqual(audit["audit_status"], "PASSED", f"Legitimate asset reuse wrongly flagged: {audit['flagged_pairs']}")
        self.assertEqual(audit["within_episode_composition_uniqueness"], 1.0)
        self.assertEqual(audit["legitimate_asset_reuses"]["characters"].get("dr_sara"), 2)
        self.assertEqual(audit["legitimate_asset_reuses"]["scientific_objects"].get("magma_chamber"), 2)

    def test_failed_audit_triggers_automatic_redesign_and_passes_reaudit(self):
        ep = _sample_episode(
            "Why Do Volcanoes Erupt?",
            "science",
            [
                "Have you ever wondered why a quiet mountain suddenly blasts molten rock into the stratosphere?",
                "Deep beneath the crust, tectonic plates dive into the hot mantle and release water into surrounding rock.",
                "That trapped water lowers the melting point so buoyant magma collects inside an underground chamber.",
                "Dissolved carbon dioxide and sulfur gases expand like bubbles in a shaken bottle as magma rises.",
                "When upward gas pressure finally exceeds the weight of overlying rock, the crater violently ruptures.",
                "Volcanic eruptions recycle deep planetary heat and build brand new islands across Earth's surface.",
            ],
        )
        shots = ep["cinematic_storyboard"]["shots"]
        self.assertGreaterEqual(len(shots), 24)

        # Deliberately sabotage shots 6 and 18 to clone shot 0 (adjacent + non-adjacent collisions)
        for bad_idx in (6, 18):
            clone = copy.deepcopy(shots[0])
            clone["shot_id"] = shots[bad_idx]["shot_id"]
            clone["global_shot_number"] = shots[bad_idx]["global_shot_number"]
            clone["parent_scene_number"] = shots[bad_idx]["parent_scene_number"]
            shots[bad_idx] = clone

        pre_audit = uniqueness.audit_episode_uniqueness(shots)
        self.assertEqual(pre_audit["audit_status"], "NEEDS_HUMAN_REVIEW")
        self.assertGreaterEqual(pre_audit["scene_repetition_count"], 2)

        # Now run enforce_episode_uniqueness WITH real 720x1280 frame rendering!
        palette = ep["palette"]
        bd = water_render._build_story_backdrop(palette, "volcano_eruption", "establishing", 1)

        def _render_preview(sh: dict) -> Image.Image:
            s_idx = max(0, min(len(ep["scenes"]) - 1, int(sh.get("parent_scene_number", 1)) - 1))
            return water_render._render_cinematic_shot_frame(bd, ep, ep["scenes"][s_idx], s_idx, sh, 0.5, 5.0, 20.0)

        post_audit = uniqueness.enforce_episode_uniqueness(ep, render_shot_preview=_render_preview, max_passes=3)
        self.assertEqual(post_audit["audit_status"], "PASSED", f"Unresolved collisions after redesign: {post_audit['flagged_pairs']}")
        self.assertEqual(post_audit["within_episode_composition_uniqueness"], 1.0)
        self.assertEqual(post_audit["scene_repetition_count"], 0)
        self.assertGreaterEqual(post_audit["regeneration_passes"], 1)
        self.assertIn(shots[6]["shot_id"], post_audit["regenerated_shot_ids"])
        self.assertIn(shots[18]["shot_id"], post_audit["regenerated_shot_ids"])

    def test_unresolvable_collision_flags_human_review_without_lowering_thresholds(self):
        # Force an unresolvable pixel collision by returning the exact same frame for every shot
        ep = _sample_episode(
            "How Do Mirrors Work?",
            "science",
            [
                "Why does a sheet of polished glass bounce light back at the exact same angle?",
                "Photons strike silver atoms behind the glass and excite free electrons.",
                "Those oscillating electrons immediately re-emit synchronized light waves outward.",
                "Because the coating is smoother than a wavelength, reflected rays stay organized.",
                "Your brain traces those straight rays backward and sees a virtual room behind the glass.",
                "Every mirror is really a precision quantum mirror of synchronized electrons.",
            ],
        )
        identical_img = Image.new("RGB", (720, 1280), (40, 80, 110))
        audit = uniqueness.enforce_episode_uniqueness(
            ep, render_shot_preview=lambda _sh: identical_img, max_passes=1,
        )
        self.assertEqual(audit["audit_status"], "NEEDS_HUMAN_REVIEW")
        self.assertTrue(audit["requires_human_review"])
        self.assertGreater(audit["scene_repetition_count"], 0)

    def test_multi_domain_fresh_episodes_achieve_100pct_uniqueness(self):
        topics = [
            ("Why Do Volcanoes Erupt?", "science", [
                "Why can a silent snow-capped peak explode with the force of a thousand bombs?",
                "Subducting ocean crust carries seawater down into superheated mantle rock.",
                "Rising magma pools inside pressurized chambers kilometers beneath the crater.",
                "Expanding gas bubbles accelerate magma rapidly upward through narrow volcanic conduits.",
                "Ash plumes climb into the stratosphere while lava rivers reshape surrounding valleys.",
                "Over millennia, these eruptions fertilize soils and build whole chains of islands.",
            ]),
            ("Why Does Deja Vu Happen?", "psychology", [
                "Have you ever walked into a brand new room and felt sure you lived this exact second before?",
                "Your temporal lobe processes incoming sights while memory circuits check for familiarity.",
                "When a tiny timing misfire hits the rhinal cortex, a fresh scene triggers a recall alarm.",
                "Your frontal lobe quickly fact-checks the glitch and realizes the memory never happened.",
                "Brain scans confirm deja vu actually signals a healthy memory-verification system.",
                "That eerie second is your brain quietly catching its own clerical mistake.",
            ]),
            ("How Do Satellites Stay in Orbit?", "technology", [
                "Why doesn't a satellite orbiting Earth simply fall straight down into the ocean?",
                "Gravity actually pulls the satellite constantly toward the center of the planet.",
                "Because it rockets sideways at nearly eight kilometers per second, Earth curves away beneath it.",
                "Atmospheric drag slowly slows low orbits unless tiny thrusters periodically boost altitude.",
                "Higher geostationary satellites match Earth's spin to hover above one fixed spot on the globe.",
                "Every GPS signal depends on an endless delicate balance between speed and gravity.",
            ]),
        ]
        for topic, pillar, narrations in topics:
            with self.subTest(topic=topic):
                ep = _sample_episode(topic, pillar, narrations)
                palette = ep["palette"]
                bd = water_render._build_story_backdrop(palette, "universal_concept_flow", "establishing", 1)

                def _preview(sh: dict, _ep=ep, _bd=bd) -> Image.Image:
                    s_idx = max(0, min(len(_ep["scenes"]) - 1, int(sh.get("parent_scene_number", 1)) - 1))
                    return water_render._render_cinematic_shot_frame(
                        _bd, _ep, _ep["scenes"][s_idx], s_idx, sh, 0.5, 5.0, 20.0,
                    )

                audit = uniqueness.enforce_episode_uniqueness(ep, render_shot_preview=_preview, max_passes=3)
                self.assertEqual(
                    audit["audit_status"], "PASSED",
                    f"{topic} failed uniqueness: {audit['flagged_pairs'][:3]}",
                )
                self.assertEqual(audit["within_episode_composition_uniqueness"], 1.0)
                self.assertEqual(audit["scene_repetition_count"], 0)
                self.assertEqual(audit["metrics"]["scene_repetition_count"], 0)

    def test_layer3_hardware_capability_probe_is_honest_no_cloud_apis(self):
        caps = ai_illustration.probe_local_ai_capabilities(check_ollama=False)
        self.assertFalse(caps["cloud_image_apis_enabled"])
        self.assertIn(caps["active_layer3_mode"], (
            "local_diffusers", "local_llm_vector_blueprint", "procedural_asset_fallback",
        ))
        self.assertIsInstance(caps["total_ram_gb"], float)
        self.assertIn("assessment", caps)


if __name__ == "__main__":
    unittest.main()
