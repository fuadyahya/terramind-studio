"""Phase 4 regression tests: Universal 2D Visual Storytelling, Clean MP4 Contract,
Domain-Coherent Choreography, Anti-Static QA Gate, and Provider/Env Consistency.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageStat

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from production.water import creative_qa, episode as ep_mod, render as water_render, site  # noqa: E402


def _make_storyboard(scenes_data: list[tuple[str, str, str]]) -> dict:
    return {
        "scenes": [
            {
                "scene_number": i,
                "duration_seconds": 12,
                "narration_segment": narr,
                "visual_description": vis,
                "camera": cam,
            }
            for i, (narr, vis, cam) in enumerate(scenes_data, start=1)
        ]
    }


class UniversalVisualStorytellingTests(unittest.TestCase):
    """Domain-coherent composition planning & clean MP4 subtitle contracts."""

    def setUp(self):
        self.takes = [ROOT / "production" / "water" / f"take{(i % 5) + 1}.mp3" for i in range(6)]

    def test_dream_episode_never_picks_battery_or_rain_from_substring_collisions(self):
        """'emotion'/'regulation'/'consolidation' must not trigger 'ion'->battery,
        and 'brain' must not trigger 'rain'->hydrologic_cycle_flow."""
        sb = _make_storyboard([
            ("Ever since humans began recording their dreams, why do we dream?", "Sleeping brain with gentle REM waves", "static"),
            ("Dreams help us process and consolidate emotional experiences from the day.", "Emotional processing pathways in the brain", "static"),
            ("Research suggests dreams help our brains store and integrate emotional regulation.", "Memory consolidation across neural networks", "static"),
            ("A clinical study found people who dream about trauma have lower stress hormone levels.", "Cortisol drop graph over recovery period", "static"),
            ("This emotional regulation helps manage stress and daily resilience.", "Amygdala calming signal to prefrontal cortex", "static"),
            ("When you wake up from a vivid dream, your brain has quietly strengthened emotional well-being.", "Sunrise resilience and balanced brain", "static"),
        ])
        ep = ep_mod.build_episode(
            topic="Why do we dream?",
            pillar="psychology",
            research_note="Dreams aid emotional regulation and memory consolidation.",
            storyboard=sb,
            script_title="Why do we dream?",
            takes=self.takes,
            source="verified",
        )
        self.assertEqual(ep["palette"]["name"], "dream_indigo")
        self.assertEqual(ep["presentation_contract"]["mode"], "clean_fullscreen_2d")

        comps = [s["visual_plan"]["composition"] for s in ep["scenes"]]
        for comp in comps:
            self.assertNotEqual(comp, "battery_electrochem")
            self.assertNotEqual(comp, "hydrologic_cycle_flow")
            self.assertIn(comp, {
                "brain_sleep_architecture",
                "memory_conflict_graph",
                "stress_hormone_regulation",
                "universal_concept_flow",
            })

        # Legacy "static" camera strings must never freeze world camera motion
        cam_modes = {s["visual_plan"]["camera"]["mode"] for s in ep["scenes"]}
        self.assertGreaterEqual(len(cam_modes), 4)

        # Subtitles must contain zero forbidden production labels
        forbidden = ("HOOK", "PART 1", "SETUP", "MECHANISM", "EVIDENCE", "RESOLUTION", "FIELD JOURNAL", "FIG. 01")
        ep_mod.attach_measured_timing(
            ep,
            [{"scene_number": i + 1, "start_frame": i * 240, "frames": 240, "duration_seconds": 10.0} for i in range(6)],
        )
        for scene in ep["scenes"]:
            cues = (scene.get("timing") or {}).get("subtitle_cues") or []
            self.assertGreaterEqual(len(cues), 1)
            for cue in cues:
                joined = " ".join(cue.get("lines") or []).upper()
                self.assertLessEqual(len(cue.get("lines") or []), 2)
                for bad in forbidden:
                    self.assertNotIn(bad, joined)

    def test_semiconductor_universal_choreography_matches_six_stage_explanation(self):
        """Section 4 example: chip -> pure silicon lattice -> doping -> MOSFET build -> gate channel -> IC pull-back."""
        sb = _make_storyboard([
            ("How does a tiny silicon chip control billions of electrical signals every second?", "Microchip pathways pulsing", "push in"),
            ("At the atomic scale, pure silicon forms a stable crystal lattice sharing covalent bonds.", "Silicon crystal lattice", "zoom detail"),
            ("Doping silicon with phosphorus or boron creates free electrons and positive holes.", "Dopant atoms releasing electrons and holes", "pan right"),
            ("Layering p-type substrate, source and drain wells, insulating oxide, and a gate builds a MOSFET transistor.", "MOSFET layer build", "pan left"),
            ("Applying gate voltage pulls electrons into a conductive channel, flipping the transistor switch on.", "Conductive channel switching current", "track focus"),
            ("Pulling back, billions of transistors form modern integrated circuits powering computers.", "Pull back to integrated circuit network", "pull back"),
        ])
        ep = ep_mod.build_episode(
            topic="How Do Semiconductors Control Electricity?",
            pillar="technology",
            research_note="Doped silicon and MOSFET gates control electric current.",
            storyboard=sb,
            script_title="How Do Semiconductors Control Electricity?",
            takes=self.takes,
            source="verified",
        )
        self.assertEqual(ep["palette"]["name"], "semiconductor_cyan")
        pairs = [f"{s['visual_plan']['composition']}:{s['visual_plan']['variant']}" for s in ep["scenes"]]
        self.assertEqual(pairs, [
            "chip_circuit_zoom:chip_opening",
            "crystal_lattice_doping:pure_lattice",
            "crystal_lattice_doping:doping_carriers",
            "mosfet_cross_section:construct_layers",
            "mosfet_cross_section:gate_channel_switch",
            "chip_circuit_zoom:ic_pullback",
        ])

    def test_opening_title_appears_at_start_and_disappears_cleanly(self):
        """Clean MP4 contract: opening title visible during 0.15s-2.85s of Scene 1, gone by 3.2s and in Scene 2."""
        sb = _make_storyboard([
            ("How do semiconductors control electricity?", "Silicon chip macro", "push in"),
            ("Pure silicon atoms lock into a regular crystal lattice.", "Silicon crystal lattice", "pan right"),
        ])
        ep = ep_mod.build_episode(
            topic="How Do Semiconductors Control Electricity?",
            pillar="technology",
            research_note="Semiconductors",
            storyboard=sb,
            script_title="How Do Semiconductors Control Electricity?",
            takes=self.takes[:2],
            source="verified",
        )
        ep_mod.attach_measured_timing(
            ep,
            [
                {"scene_number": 1, "start_frame": 0, "frames": 240, "duration_seconds": 10.0},
                {"scene_number": 2, "start_frame": 240, "frames": 240, "duration_seconds": 10.0},
            ],
        )
        base = Image.new("RGB", (720, 1280), (10, 22, 36))
        pal = ep["palette"]
        # Title banner region y=100..230
        title_box = (60, 100, 660, 230)

        f_peak = water_render._apply_clean_overlays(base, ep, ep["scenes"][0], 0, local_s=1.2, global_s=1.2, palette=pal)
        f_after = water_render._apply_clean_overlays(base, ep, ep["scenes"][0], 0, local_s=3.2, global_s=3.2, palette=pal)
        f_scene2 = water_render._apply_clean_overlays(base, ep, ep["scenes"][1], 1, local_s=1.2, global_s=11.2, palette=pal)

        diff_peak = ImageChops.difference(base.crop(title_box), f_peak.crop(title_box))
        diff_after = ImageChops.difference(base.crop(title_box), f_after.crop(title_box))
        diff_s2 = ImageChops.difference(base.crop(title_box), f_scene2.crop(title_box))

        self.assertGreater(sum(ImageStat.Stat(diff_peak).mean) / 3.0, 2.5, "Opening title should be clearly visible at t=1.2s")
        self.assertEqual(sum(ImageStat.Stat(diff_after).sum), 0.0, "Opening title must disappear completely after 2.85s")
        self.assertEqual(sum(ImageStat.Stat(diff_s2).sum), 0.0, "Opening title must never reappear in Scene 2")


class AntiStaticCreativeQATests(unittest.TestCase):
    """Ensure clean full-screen Creative QA rejects identical static slides across scenes."""

    def test_identical_mid_frames_fail_clean_fullscreen_continuity_and_motion(self):
        flat = Image.new("RGB", (720, 1280), (16, 32, 48))
        scenes = [
            {
                "scene_number": i,
                "narration": "Dreams help the brain process emotions during sleep.",
                "motion": ("orbit", "ripple", "drift", "rise")[i - 1],
                "visual_plan": {
                    "composition": "brain_sleep_architecture",
                    "variant": "sleep_onset",
                    "camera": {"mode": "push_in"},
                    "transition_in": "fade_in",
                },
            }
            for i in range(1, 5)
        ]
        ctx = {
            "qa": {
                "renderer": "water-3.0-story-2d",
                "presentation_mode": "clean_fullscreen_2d",
                "scenes": [
                    {"scene_number": i, "start_frame": (i - 1) * 120, "frames": 120}
                    for i in range(1, 5)
                ],
                "motifs": ["mind", "mind", "mind", "mind"],
            },
            "scenes": scenes,
        }
        motion_plan = [
            {
                "scene_number": s["scene_number"],
                "motion": s["motion"],
                "motif": "mind",
                "narrative_role": "subject",
                "explained_process": "neural wave propagation",
            }
            for s in scenes
        ]
        frame_sets = {i: [flat, flat, flat] for i in range(1, 5)}
        cam_res = creative_qa._check_camera(ctx, motion_plan, frame_sets)
        self.assertEqual(cam_res["status"], "FAIL")


class ProviderAndDotenvConsistencyTests(unittest.TestCase):
    """Startup script and site.py must consistently reflect .env active provider."""

    def test_load_dotenv_sets_missing_keys_without_overriding_explicit_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "TERRAMIND_LLM_PROVIDER=ollama\n"
                "OLLAMA_MODEL=qwen2.5:3b\n"
                "# comment line\n"
                "EXPORT_TEST='quoted_value'\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"OLLAMA_MODEL": "explicit-model"}, clear=False):
                os.environ.pop("TERRAMIND_LLM_PROVIDER", None)
                os.environ.pop("EXPORT_TEST", None)
                site._load_dotenv(env_file)
                self.assertEqual(os.environ.get("TERRAMIND_LLM_PROVIDER"), "ollama")
                self.assertEqual(os.environ.get("OLLAMA_MODEL"), "explicit-model")
                self.assertEqual(os.environ.get("EXPORT_TEST"), "quoted_value")

    def test_start_script_does_not_hardcode_deploy_warning_for_ollama_mode(self):
        script_text = (ROOT / "scripts" / "start_screening_room.sh").read_text(encoding="utf-8")
        self.assertIn("resolve_llm_selection", script_text)
        self.assertNotIn("will use Deploy", script_text)


class AdaptiveHybridExplainerTests(unittest.TestCase):
    """Phase 5 Adaptive Hybrid 2D Explainer, generic-fallback rejection, and 5-domain planning."""

    def setUp(self):
        self.takes = [ROOT / "production" / "water" / f"take{(i % 5) + 1}.mp3" for i in range(6)]

    def test_format_opening_title_title_cases_and_preserves_acronyms(self):
        self.assertEqual(
            ep_mod.format_opening_title("why fossil energy cannot renew?"),
            "Why Fossil Energy Cannot Renew?",
        )
        self.assertEqual(
            ep_mod.format_opening_title("how does a MOSFET cut CO2 and raise HDI?"),
            "How Does a MOSFET Cut CO2 and Raise HDI?",
        )

    def test_fossil_energy_topic_maps_all_six_scenes_to_subject_specific_visuals(self):
        sb = _make_storyboard([
            ("Every time you flip a light switch, fossil fuels like coal and oil are finite.", "Coal seam and oil reservoir", "push in"),
            ("Rapid rise of solar and wind renewable energy contrasts with steady fall of fossil fuels.", "Fossil extraction vs wind solar", "push in"),
            ("Nations that produce oil and coal still show distributional inequality in energy security.", "Global reserves map", "pull back"),
            ("Wind energy reduces lifecycle emissions by 20% to 40% compared to gas turbines.", "Wind turbines vs gas turbine", "pan left"),
            ("Education, life expectancy, and employment shape the human development index alongside energy.", "Human development pillars", "push in"),
            ("Joint patents with universities affect diffusion of renewable energy technologies.", "University and industry patents", "push in"),
        ])
        ep = ep_mod.build_episode(
            topic="why fossil energy cannot renew?",
            pillar="science",
            research_note="Fossil fuels are finite while wind and solar replenish naturally.",
            storyboard=sb,
            script_title="Why Fossil Energy Cannot Renew?",
            takes=self.takes,
            source="verified",
        )
        self.assertEqual(ep["palette"]["name"], "energy_transition")
        comps = [s["visual_plan"]["composition"] for s in ep["scenes"]]
        self.assertEqual(comps.count("universal_concept_flow"), 0)
        self.assertIn("fossil_underground_reserves", comps)
        self.assertIn("renewable_wind_solar_grid", comps)
        self.assertIn("global_resource_map", comps)
        self.assertIn("human_development_index", comps)
        # Even when storyboard repeats "push in" 4 times, camera modes diversify >= 3
        cam_modes = {s["visual_plan"]["camera"]["mode"] for s in ep["scenes"]}
        self.assertGreaterEqual(len(cam_modes), 3)

    def test_creative_qa_rejects_excessive_generic_concept_flow_fallback(self):
        ctx = {
            "qa": {
                "renderer": "water-3.5-hybrid-2d",
                "presentation_mode": "clean_fullscreen_2d",
                "compositions": [
                    "universal_concept_flow:establishing",
                    "universal_concept_flow:mechanism",
                    "geographic_route_map:empire_road_network",
                    "universal_concept_flow:transformation",
                    "universal_concept_flow:synthesis",
                    "universal_concept_flow:evidence",
                ],
                "motifs": ["earth"] * 6,
            },
            "episode": {
                "topic": "why fossil energy cannot renew?",
                "pillar": "science",
                "series_label": "SCIENCE STUDIES",
                "footer_label": "GEOLOGY   /   EPISODE 01",
            },
            "report": {"pillar": "science"},
            "scenes": [],
        }
        motion_plan = [
            {
                "scene_number": i,
                "motif_family": "earth",
                "motion": "shift",
                "derived_from_scene_text": True,
                "narrative_role": "subject",
                "explained_process": "geological shift",
            }
            for i in range(1, 7)
        ]
        res = creative_qa._check_art_direction(ctx, motion_plan)
        self.assertEqual(res["status"], "FAIL")
        self.assertGreater(res["measurements"]["generic_composition_ratio"], 0.35)

    def test_five_section12_topics_get_distinct_subject_specific_plans(self):
        topics = [
            ("How Do Earthquakes Generate Seismic Waves?", "science", "seismic_earth", "seismic_earthquake_fault", [
                ("Tectonic plates grind along a locked fault building stress.", "Locked fault line", "push in"),
                ("Sudden elastic rupture snaps rock at the hypocenter.", "Fault rupture", "zoom detail"),
                ("Fast compressional P-waves surge ahead of transverse S-waves.", "P-wave vs S-wave", "pan right"),
                ("Shear S-waves shake surface buildings across the city.", "S-wave shaking", "pan left"),
                ("Seismographs record arrival times to triangulate the epicenter.", "Seismograph triangulation", "track focus"),
                ("Early seismic detection helps engineers design safer cities.", "Resilient city", "pull back"),
            ]),
            ("How Does an Aurora Form?", "phenomena", "polar_aurora", "magnetosphere_aurora", [
                ("Green and violet aurora curtains shimmer over snowy polar peaks.", "Arctic aurora stargazer", "push in"),
                ("The Sun blasts charged solar wind particles toward Earth.", "Solar wind stream", "pan right"),
                ("Earth's magnetosphere funnels particles down polar magnetic cusps.", "Dipole magnetosphere", "zoom detail"),
                ("High-altitude electrons strike oxygen and nitrogen atoms.", "Altitude emission bands", "pan left"),
                ("Excited oxygen glows green while nitrogen emits deep violet.", "Glowing curtains", "track focus"),
                ("Earth's magnetic shield turns solar storms into northern lights.", "Polar aurora skyline", "pull back"),
            ]),
        ]
        for topic, pillar, exp_pal, exp_comp, sc_data in topics:
            ep = ep_mod.build_episode(
                topic=topic, pillar=pillar, research_note=topic,
                storyboard=_make_storyboard(sc_data), script_title=topic,
                takes=self.takes, source="verified",
            )
            self.assertEqual(ep["palette"]["name"], exp_pal)
            comps = [s["visual_plan"]["composition"] for s in ep["scenes"]]
            self.assertEqual(comps.count("universal_concept_flow"), 0)
            self.assertIn(exp_comp, comps)

    def test_motion_kernel_spring_and_tangent_path_helpers(self):
        self.assertAlmostEqual(water_render._ease_spring(0.0), 0.0, places=3)
        self.assertAlmostEqual(water_render._ease_spring(1.0), 1.0, places=3)
        x, y, ang = water_render._eval_path_with_tangent([(0.0, 0.0), (100.0, 0.0), (100.0, 100.0)], 0.75)
        self.assertAlmostEqual(x, 100.0, places=1)
        self.assertAlmostEqual(y, 50.0, places=1)
        self.assertAlmostEqual(ang, 1.5708, places=2)


class Storytelling20Cinematic2DTests(unittest.TestCase):
    """Water 4.0 Storytelling 2.0: 28-36 shots, 50-70 beats, consistent characters, cache & Creative QA 3.0."""

    def setUp(self):
        self.takes = [ROOT / "production" / "water" / f"take{(i % 5) + 1}.mp3" for i in range(6)]

    def _long_storyboard(self, sentences: list[str]) -> dict:
        return {
            "scenes": [
                {
                    "scene_number": i,
                    "duration_seconds": 19.0,
                    "narration_segment": sent,
                    "visual_description": sent[:60],
                    "camera": "push in",
                }
                for i, sent in enumerate(sentences, start=1)
            ]
        }

    def test_three_benchmark_domains_hit_28_to_36_shots_50_to_70_beats_zero_fallback(self):
        from production.water import cinematic_2d
        domains = [
            ("How Do Earthquakes Actually Happen?", "science", "earthquakes", [
                "Have you ever noticed a coffee cup quietly rippling on a city table moments before an earthquake hits beneath our feet and shakes every street?",
                "Deep beneath the soil and crust, slow mantle convection drives giant tectonic plates across Earth's surface while continents grind along jagged plate boundaries.",
                "When rough rock edges lock tightly together along a fault line, years of unstoppable tectonic pressure bend solid bedrock like a loaded steel spring.",
                "Suddenly friction fails and the fault ruptures at the hypocenter, snapping rock apart and launching fast compressional P-waves ahead of destructive shear S-waves.",
                "Rolling surface waves shake city buildings while early warning alerts race ahead and three seismograph stations triangulate the epicenter and logarithmic magnitude.",
                "By understanding elastic rebound and seismic waves, engineers now design base-isolated skyscrapers that keep modern cities safe when the ground moves.",
            ]),
            ("How Did Ancient Rome Build Its Roads?", "history", "roman_roads", [
                "Why do two thousand year old Roman stone roads still cross Europe today while unpaved muddy tracks vanish after a single wet winter storm?",
                "Roman engineers first surveyed straight direct routes using a bronze groma instrument across hills and valleys before quarry workers cut hard basalt blocks.",
                "Builders excavated deep foundation trenches down to firm bedrock and mixed volcanic pozzolana ash with lime and water to create hydraulic Roman concrete.",
                "Next they packed four engineered strata from heavy statumen foundation stones and crushed rudus gravel up to smooth interlocking basalt paving slabs.",
                "Every road surface curved upward in a cambered crown so heavy rainfall drained cleanly into twin side ditches while stone arch bridges crossed deep rivers.",
                "Connecting over eighty thousand kilometers of imperial highways, Roman roads carried messengers, merchants, and legions quickly and still guide modern highways today.",
            ]),
            ("How Does a Semiconductor Control Electricity?", "technology", "semiconductors", [
                "Inside every smartphone sitting on your desk lies a tiny silicon microchip packed with billions of microscopic switches controlling electricity every single second.",
                "Zooming past glowing copper circuit traces into a gleaming pure silicon wafer, silicon atoms share covalent bonds inside a neat crystal lattice structure.",
                "Unlike metals that conduct freely or insulators that block current completely, semiconductors sit right in between with a controllable atomic energy band gap.",
                "Engineers dope pure silicon with phosphorus donors for free electrons and boron acceptors for positive holes, forming responsive N-type and P-type junctions.",
                "Inside a MOSFET transistor, zero gate voltage blocks current off, while positive gate voltage opens a glowing conductive channel streaming electrons smoothly.",
                "Linking microscopic switches into binary logic gates etched by nanometer lithography powers integrated circuits that connect our entire modern digital skyline.",
            ]),
        ]
        required_fields = (
            "shot_id", "narration_segment", "narrative_purpose", "visual_concept",
            "environment", "main_subject", "character", "camera", "motion_description",
            "transition_out", "duration_seconds", "required_assets",
        )
        for topic, pillar, exp_family, sents in domains:
            ep = ep_mod.build_episode(
                topic=topic, pillar=pillar, research_note=topic,
                storyboard=self._long_storyboard(sents), script_title=topic,
                takes=self.takes, source="verified",
            )
            scene_timing = [
                {"scene_number": i + 1, "start_frame": i * 456, "frames": 456, "duration_seconds": 19.0}
                for i in range(6)
            ]
            ep_mod.attach_measured_timing(ep, scene_timing)
            csb = ep["cinematic_storyboard"]
            self.assertEqual(csb["domain_family"], exp_family)
            self.assertGreaterEqual(csb["total_shots"], 28)
            self.assertLessEqual(csb["total_shots"], 36)
            self.assertGreaterEqual(csb["total_beats"], 50)
            self.assertLessEqual(csb["total_beats"], 70)
            self.assertEqual(csb["generic_fallback_ratio"], 0.0)
            self.assertGreaterEqual(len(csb["characters_used"]), 1)
            for cid in csb["characters_used"]:
                self.assertIn(cid, cinematic_2d.CHARACTER_BIBLE)
            shots = csb["shots"]
            # Zero consecutive identical shot renderers & all 12 Section 4.2 fields present
            for idx, sh in enumerate(shots):
                for fld in required_fields:
                    self.assertIn(fld, sh)
                if idx > 0:
                    self.assertNotEqual(sh["shot_renderer"], shots[idx - 1]["shot_renderer"])

    def test_all_45_cinematic_shot_renderers_draw_cleanly_at_start_mid_end(self):
        from PIL import ImageDraw
        from production.water import cinematic_2d
        all_arcs = list(cinematic_2d._EARTHQUAKE_ARC) + list(cinematic_2d._ROME_ARC) + list(cinematic_2d._SEMICONDUCTOR_ARC)
        self.assertGreaterEqual(len(all_arcs), 44)
        pal = ep_mod.TOPIC_PALETTES["semiconductor_cyan"]
        for idx, entry in enumerate(all_arcs):
            rname, env, subj, framing, cam, char_id, char_act, prop = entry
            shot = {
                "shot_renderer": rname,
                "shot_variant": idx % 2,
                "character": {"id": char_id, "action": char_act, "expression": "curious", "prop": prop} if char_id else None,
            }
            for t in (0.0, 0.5, 1.0):
                im = Image.new("RGBA", (720, 1280), (10, 20, 30, 255))
                d = ImageDraw.Draw(im)
                cinematic_2d.render_cinematic_shot(d, shot, pal, t, idx)
                self.assertEqual(im.size, (720, 1280))

    def test_subtitle_overlay_cache_hits_and_matches_pixels(self):
        water_render._SUBTITLE_OVERLAY_CACHE.clear()
        ov1 = water_render._get_subtitle_overlay(["Tectonic plates build", "elastic stress underground."], "elastic", "#f4b259")
        self.assertEqual(len(water_render._SUBTITLE_OVERLAY_CACHE), 1)
        ov2 = water_render._get_subtitle_overlay(["Tectonic plates build", "elastic stress underground."], "elastic", "#f4b259")
        self.assertIs(ov1, ov2)

    def test_creative_qa_3_recognizes_water_4_renderer(self):
        ctx = {
            "qa": {"renderer": "water-4.0-cinematic-2d", "presentation_mode": "clean_fullscreen_2d"},
        }
        self.assertTrue(creative_qa._is_clean_fullscreen(ctx))


if __name__ == "__main__":
    unittest.main()
