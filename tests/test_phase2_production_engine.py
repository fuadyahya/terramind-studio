"""Phase 2 Production Engine tests: storyboard contract, visual asset management,
2D+3D motion renderer + resumable cache, Technical Media QA, job lock & resume,
bounded quality repair, and Screening Room review/resume integration.
"""
from __future__ import annotations

import json
import math
import shutil
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from production.water import assets as asset_manager  # noqa: E402
from production.water import episode as episode_contract  # noqa: E402
from production.water import render as water_render  # noqa: E402
from production.water import technical_qa  # noqa: E402
from production.water.pipeline import ProductionError, ScreeningRoomPipeline  # noqa: E402


def _make_speech_like_wav(path: Path, seconds: float, freq: float = 220.0) -> Path:
    """Create a normalized non-silent 24kHz mono WAV with speech-like amplitude modulation."""
    sr = 24000
    n = int(sr * seconds)
    samples = bytearray()
    for i in range(n):
        t = i / sr
        env = 0.25 + 0.15 * math.sin(2 * math.pi * 3.2 * t)
        val = int(max(-32767, min(32767, 32767 * env * math.sin(2 * math.pi * freq * t))))
        samples.extend(struct.pack("<h", val))
    with wave.open(str(path), "wb") as wf:
        wf.setparams((1, 2, sr, n, "NONE", "not compressed"))
        wf.writeframes(bytes(samples))
    return path


class StoryboardContractTests(unittest.TestCase):
    def test_build_episode_emits_machine_readable_scene_contract_and_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            t1 = _make_speech_like_wav(Path(tmp) / "take1.wav", 5.0)
            t2 = _make_speech_like_wav(Path(tmp) / "take2.wav", 5.0)
            sb = {
                "visual_style": "editorial 2D motion + low-poly 3D",
                "continuity_rules": ["Keep space vacuum motif consistent"],
                "scenes": [
                    {
                        "scene_number": 1,
                        "narration_segment": "Why is space silent? Sound waves need air molecules to travel.",
                        "visual_description": "Space vacuum with planet and sparse molecules.",
                        "camera": "wide establishing push-in",
                        "motion": "orbital sweep",
                        "character_action": "pointer highlights vacuum",
                        "sound_effect": "soft cosmic hum",
                        "duration_seconds": 18,
                    },
                    {
                        "scene_number": 2,
                        "narration_segment": "Without dense air particles, mechanical vibrations cannot propagate across space.",
                        "visual_description": "Air molecule compression fading into deep space vacuum.",
                        "camera": "slow crane resolve",
                        "motion": "wave dissipation",
                        "character_action": "diagram fades",
                        "sound_effect": "gentle fade",
                        "duration_seconds": 18,
                    },
                ],
            }
            ep = episode_contract.build_episode(
                topic="Why Is Space Silent?",
                pillar="science",
                research_note="Sound requires a material medium.",
                storyboard=sb,
                script_title="Why Is Space Silent?",
                takes=[t1, t2],
                source="https://doi.org/10.1016/0042-207x(67)90798-1",
            )
            self.assertEqual(ep["storyboard_meta"]["visual_style"], "editorial 2D motion + low-poly 3D")
            s1, s2 = ep["scenes"]
            self.assertEqual(s1["scene_id"], "scene_01")
            self.assertEqual(s1["narrative_purpose"], "hook")
            self.assertEqual(s2["narrative_purpose"], "resolution")
            self.assertEqual(s1["camera"], "wide establishing push-in")
            self.assertEqual(s1["transition"], "fade_in")
            self.assertEqual(s2["transition"], "fade_out")
            self.assertIn("accent_3d", s1["visual_concept"])
            self.assertTrue(s1["text_overlays"]["clauses"])

            episode_contract.attach_measured_timing(ep, [
                {"scene_number": 1, "start_frame": 0, "frames": 480, "duration_seconds": 20.0},
                {"scene_number": 2, "start_frame": 480, "frames": 480, "duration_seconds": 20.0},
            ])
            self.assertEqual(s1["timing"]["start_seconds"], 0.0)
            self.assertEqual(s1["timing"]["end_seconds"], 20.0)
            self.assertEqual(s2["timing"]["start_seconds"], 20.0)
            self.assertTrue(s1["timing"]["sync_events"])


class VisualAssetManagerTests(unittest.TestCase):
    def test_asset_manifest_register_validate_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            p_path = asset_manager.save_image_atomic(
                Image.new("RGB", (720, 1280), "#09282f"),
                job / "assets" / "scene_01_plate.png",
            )
            a_path = asset_manager.save_image_atomic(
                Image.new("RGB", (620, 620), "#123840"),
                job / "assets" / "scene_01_art.png",
            )
            manifest = asset_manager.register_scene_assets(
                job,
                topic="Why Is Space Silent?",
                renderer_version=water_render.RENDERER_VERSION,
                scene_records=[
                    {"asset_id": "scene_01_plate", "scene_id": "scene_01", "scene_number": 1,
                     "role": "plate", "abs_path": p_path, "motif_family": "sky"},
                    {"asset_id": "scene_01_art", "scene_id": "scene_01", "scene_number": 1,
                     "role": "art_panel", "abs_path": a_path, "motif_family": "sky"},
                ],
            )
            self.assertEqual(manifest["asset_count"], 2)
            ok_rep = asset_manager.validate_asset_manifest(job, expected_scenes=1)
            self.assertEqual(ok_rep["status"], "PASSED", ok_rep)

            # Corrupt file must fail closed on SHA-256 / Pillow check
            p_path.write_bytes(b"corrupted-not-a-png")
            bad_rep = asset_manager.validate_asset_manifest(job, expected_scenes=1)
            self.assertEqual(bad_rep["status"], "FAILED")
            self.assertTrue(bad_rep["issues"])

            # Temp cleanup deletes only *.tmp.* files and keeps real assets
            tmp_file = job / "assets" / ".scratch.tmp.999"
            tmp_file.write_text("junk", encoding="utf-8")
            removed = asset_manager.cleanup_temp_artifacts(job)
            self.assertEqual(len(removed), 1)
            self.assertTrue(a_path.is_file())


class Renderer2D3DAndStaticControlTests(unittest.TestCase):
    def test_all_motif_3d_accents_render_and_preserve_static_control_box(self):
        from production.water.creative_qa import STATIC_CONTROL_BOX
        for family in water_render.MOTIF_DRAW:
            scene = {
                "scene_id": "scene_01",
                "narrative_purpose": "mechanism",
                "title": f"{family.title()} process",
                "subtitle": f"Visualizing {family} motion",
                "tag": family.upper(),
                "narration": f"How {family} behaves in nature. Let us observe the mechanism.",
                "text_overlays": {"clauses": [f"How {family} behaves in nature."], "emphasis_keywords": [family.upper()]},
            }
            ep = {"series_label": "SCIENCE STUDIES", "footer_label": "PHYSICS / EPISODE 01", "scenes": [scene]}
            base = water_render.plate(0, scene, ep)
            f0 = water_render.animate(base, 0, 0.1, "orbit", 6, scene=scene, family=family)
            f1 = water_render.animate(base, 0, 0.8, "orbit", 6, scene=scene, family=family)
            # Series control band must remain 100% static across frames for V2.1 QA
            self.assertEqual(f0.crop(STATIC_CONTROL_BOX).tobytes(), f1.crop(STATIC_CONTROL_BOX).tobytes())
            # Art panel must show genuine motion between frames
            art_box = (50, 300, 670, 920)
            self.assertNotEqual(f0.crop(art_box).tobytes(), f1.crop(art_box).tobytes())


class JobReliabilityAndResumeTests(unittest.TestCase):
    def test_duplicate_job_lock_prevents_concurrent_render(self):
        from core.utils import load_settings
        settings = load_settings(ROOT / "config" / "settings.json")
        with tempfile.TemporaryDirectory() as tmp:
            jobs = Path(tmp) / "jobs"
            job_dir = jobs / "20261122T000000Z_locked"
            job_dir.mkdir(parents=True)
            (job_dir / "job.lock").write_text('{"pid": 1}', encoding="utf-8")
            pipeline = ScreeningRoomPipeline(ROOT, settings, demo=True, voice_backend="file", jobs_root=jobs)
            with self.assertRaises(ProductionError) as ctx:
                pipeline.run("Why Is Space Silent?", job_id="20261122T000000Z_locked", resume=True)
            self.assertEqual(ctx.exception.error_type, "DuplicateJobError")

    def test_resume_skips_already_passed_stages(self):
        from core.utils import load_settings
        settings = load_settings(ROOT / "config" / "settings.json")
        with tempfile.TemporaryDirectory() as tmp:
            jobs = Path(tmp) / "jobs"
            job_id = "20261122T000001Z_resume-test"
            job_dir = jobs / job_id
            job_dir.mkdir(parents=True)
            pipeline = ScreeningRoomPipeline(ROOT, settings, demo=True, voice_backend="file", jobs_root=jobs)
            pipeline.job_dir = job_dir
            pipeline._init_status(job_id, "Why Is Space Silent?")
            # Mark manager as PASSED and write its artifact
            (job_dir / "00_studio_brief.json").write_text(
                json.dumps({"production_goal": "Already done", "creative_principle": "p", "handoff_notes": "n"}),
                encoding="utf-8",
            )
            pipeline._stage_state("manager", "PASSED", "cached")
            cached = pipeline._stage_passed_with_artifact("manager", "00_studio_brief.json")
            self.assertIsNotNone(cached)
            self.assertEqual(cached["production_goal"], "Already done")


class TechnicalQAFailClosedTests(unittest.TestCase):
    def test_missing_film_fails_technical_qa(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = technical_qa.validate_technical_quality(Path(tmp))
            self.assertEqual(rep["status"], "FAILED")
            self.assertIn("film_exists", rep["failed_checks"])


if __name__ == "__main__":
    unittest.main()
