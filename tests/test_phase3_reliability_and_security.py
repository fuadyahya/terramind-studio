"""Phase 3 reliability, recovery, audiovisual contract, and security tests.

Covers:
- Priority B: strict <= -1.5 dBFS true peak enforcement, 2-line title/subtitle
  descender bounding-box safety, leaked style meta-phrase scrubbing, and
  scene-to-scene visual differentiation.
- Priority D: crash/resume recovery, atomic job locking (live vs stale PID),
  missing/corrupt visual assets, invalid storyboard, failed/missing takes,
  LLM timeout/no-fallback policy, restart persistence.
- Priority E & F: Screening Room outcome_class, asset endpoint serving &
  traversal blocking, takes_dir path traversal rejection, zero-secret &
  no-shell-injection source audit.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parents[1]

from core import llm as llm_mod
from production.water import assets as asset_manager
from production.water import creative_qa
from production.water import episode as episode_mod
from production.water import pipeline as pipeline_mod
from production.water import render
from production.water import site
from production.water import technical_qa


class Phase3AudiovisualContractTests(unittest.TestCase):
    def test_strict_true_peak_contract_rejects_minus_1_48_dbfs(self):
        self.assertEqual(technical_qa.LIMITS["max_true_peak_dbfs"], -1.5)
        settings = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
        self.assertLessEqual(settings["audio"]["true_peak_dbfs"], -2.0)

        with tempfile.TemporaryDirectory() as td:
            job_dir = Path(td)
            film = job_dir / "film.mp4"
            film.write_bytes(b"fake-mp4")
            (job_dir / "qa.json").write_text(json.dumps({"scenes": []}), encoding="utf-8")

            fake_probe = {
                "format": {"duration": "80.0"},
                "streams": [
                    {
                        "codec_type": "video",
                        "codec_name": "h264",
                        "width": 720,
                        "height": 1280,
                        "avg_frame_rate": "24/1",
                        "nb_frames": "1920",
                        "pix_fmt": "yuv420p",
                    },
                    {
                        "codec_type": "audio",
                        "codec_name": "aac",
                        "sample_rate": "48000",
                        "channels": 1,
                        "duration": "80.0",
                    },
                ],
            }
            with patch.object(technical_qa, "_run_ffprobe", return_value=fake_probe), \
                 patch.object(technical_qa, "_measure_audio_engineering", return_value={
                     "returncode": 0,
                     "integrated_lufs": -16.05,
                     "loudness_range_lu": 3.5,
                     "true_peak_dbfs": -1.48,  # Phase 2 overshoot — MUST FAIL now!
                     "loudness_threshold": -26.0,
                     "mean_volume_db": -17.0,
                     "max_volume_db": -1.5,
                     "silence_gap_count": 0,
                     "silence_starts_s": [],
                     "silence_durations_s": [],
                 }), \
                 patch.object(technical_qa, "_measure_video_integrity", return_value={
                     "decode_returncode": 0,
                     "decode_error_count": 0,
                     "decode_errors": [],
                     "black_frame_events": [],
                     "freeze_events": [],
                 }):
                report = technical_qa.validate_technical_quality(job_dir)
        self.assertEqual(report["status"], "FAILED")
        self.assertIn("audio_true_peak", report["failed_checks"])

    def test_two_line_title_descenders_stay_clear_of_art_box(self):
        """A long two-line title packed with descenders (g, p, q, y) must stay
        strictly inside TEXT_BANDS['title']=(175, 300) and never touch y=300."""
        ep = {
            "topic": "Why Do Quiet Galaxies Grip Heavy Planets?",
            "series_label": "SPACE STUDIES",
            "footer_label": "ASTRONOMY   /   EPISODE 01",
            "scenes": [],
            "takes": [],
        }
        scene = {
            "title": "Why Do Quiet Galaxies Grip Heavy Planets?",
            "subtitle": "Applying gravity equations gently explains planetary orbits properly.",
            "tag": "GRAVITY",
            "narration": "Why do quiet galaxies grip heavy planets in space?",
        }
        # Measure exact ink pixels in the title band and subtitle band
        boxes = []
        orig_text = ImageDraw.ImageDraw.text

        def capture_text(draw, xy, text, *args, **kwargs):
            font = kwargs.get("font")
            bbox = draw.textbbox(xy, text, font=font)
            boxes.append((str(text), bbox))
            return orig_text(draw, xy, text, *args, **kwargs)

        with patch.object(ImageDraw.ImageDraw, "text", capture_text):
            im = render.plate(0, scene, ep)
        self.assertEqual(im.size, (720, 1280))

        title_boxes = [b for txt, b in boxes if b[1] >= 175 and b[1] < 295]
        self.assertGreaterEqual(len(title_boxes), 2, "Expected 2-line wrapped title")
        max_title_bottom = max(b[3] for b in title_boxes)
        min_title_top = min(b[1] for b in title_boxes)
        self.assertGreaterEqual(min_title_top, creative_qa.TEXT_BANDS["series"][1])
        self.assertLess(max_title_bottom, render.ART_ORIGIN[1],
                        f"Title descender reached y={max_title_bottom} >= ART_BOX {render.ART_ORIGIN[1]}")

        sub_boxes = [b for txt, b in boxes if b[1] >= 1010 and b[1] < 1140]
        self.assertGreaterEqual(len(sub_boxes), 2, "Expected 2-line wrapped subtitle")
        max_sub_bottom = max(b[3] for b in sub_boxes)
        self.assertLess(max_sub_bottom, creative_qa.PROGRESS_BAR[1],
                        f"Subtitle reached y={max_sub_bottom} >= PROGRESS_BAR {creative_qa.PROGRESS_BAR[1]}")

    def test_subtitle_strips_leaked_style_meta_phrases(self):
        raw = "Air molecules vibrating in a stylized 3D cartoon style across the room."
        cleaned = episode_mod.derive_subtitle(raw)
        self.assertNotIn("stylized 3d", cleaned.lower())
        self.assertNotIn("cartoon", cleaned.lower())
        self.assertIn("molecules", cleaned.lower())

    def test_consecutive_same_motif_scenes_are_visually_distinct(self):
        """Even if two scenes classify into the same motif family, narrative
        purpose + 3D viewpoint differentiation must make their rendered art
        panels measurably distinct."""
        ep = {
            "topic": "Why Is Space Silent?",
            "series_label": "SCIENCE STUDIES",
            "footer_label": "SCIENCE   /   EPISODE 01",
            "scenes": [],
            "takes": [],
        }
        s1 = {
            "title": "Cosmic Silence", "subtitle": "Outer space vacuum.",
            "tag": "VACUUM", "narration": "Space is a vast vacuum between stars.",
            "narrative_purpose": "hook",
        }
        s2 = {
            "title": "Orbital Evidence", "subtitle": "Measurements in orbit.",
            "tag": "EVIDENCE", "narration": "Space measurements confirm the vacuum.",
            "narrative_purpose": "evidence",
        }
        p1 = render.plate(0, s1, ep)
        p2 = render.plate(1, s2, ep)
        f1 = render.animate(p1, 0, 0.5, "orbit", total=6, scene=s1, family="sky")
        f2 = render.animate(p2, 1, 0.5, "orbit", total=6, scene=s2, family="sky")
        art_box = (50, 300, 670, 920)
        diff = ImageChops.difference(f1.crop(art_box), f2.crop(art_box))
        self.assertIsNotNone(diff.getbbox())


class Phase3ReliabilityAndRecoveryTests(unittest.TestCase):
    def test_stale_job_lock_is_recovered_and_live_lock_blocks_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            jobs_root = Path(td) / "jobs"
            job_dir = jobs_root / "job_lock_test"
            job_dir.mkdir(parents=True)
            settings = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
            pipe = pipeline_mod.ScreeningRoomPipeline(ROOT, settings, demo=True, jobs_root=jobs_root)
            pipe.job_dir = job_dir
            # Live PID lock must reject duplicate run
            (job_dir / "job.lock").write_text(
                json.dumps({"pid": os.getpid(), "job_id": "job_lock_test"}),
                encoding="utf-8",
            )
            with self.assertRaises(pipeline_mod.ProductionError) as ctx:
                pipe._acquire_job_lock()
            self.assertEqual(ctx.exception.error_type, "DuplicateJobError")

            # Stale PID lock must be recovered cleanly
            (job_dir / "job.lock").write_text(
                json.dumps({"pid": 99999999, "job_id": "job_lock_test"}),
                encoding="utf-8",
            )
            lock_path = pipe._acquire_job_lock()
            self.assertTrue(lock_path.is_file())
            lock_path.unlink()
            self.assertFalse(lock_path.exists())

    def test_corrupt_or_missing_visual_asset_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            job_dir = Path(td)
            assets_dir = job_dir / asset_manager.ASSETS_DIRNAME
            assets_dir.mkdir()
            img = Image.new("RGB", (720, 1280), "#09282f")
            saved = asset_manager.save_image_atomic(img, assets_dir / "scene_01_plate.png")
            asset_manager.register_scene_assets(
                job_dir,
                topic="Test",
                renderer_version=render.RENDERER_VERSION,
                scene_records=[{
                    "asset_id": "scene_01_plate",
                    "scene_id": "scene_01",
                    "scene_number": 1,
                    "role": "plate",
                    "abs_path": saved,
                    "motif_family": "sky",
                    "motion_directive": "orbit",
                }],
            )
            ok = asset_manager.validate_asset_manifest(job_dir)
            self.assertEqual(ok["status"], "PASSED")

            # Corrupt asset bytes -> must fail SHA-256 & image decode
            saved.write_bytes(b"corrupted-not-a-png")
            bad = asset_manager.validate_asset_manifest(job_dir)
            self.assertEqual(bad["status"], "FAILED")
            self.assertTrue(bad["issues"])

            # Delete asset -> must fail missing-asset check
            saved.unlink()
            missing = asset_manager.validate_asset_manifest(job_dir)
            self.assertEqual(missing["status"], "FAILED")

    def test_invalid_storyboard_and_missing_take_fail_deterministically(self):
        with self.assertRaises(ValueError):
            episode_mod.validate_episode({"topic": "Test", "scenes": [], "takes": []})
        with tempfile.TemporaryDirectory() as td:
            missing_take = Path(td) / "nonexistent.wav"
            bad_ep = {
                "topic": "Test",
                "source": "test",
                "series_label": "SCIENCE",
                "footer_label": "TERRA MIND",
                "scenes": [{"title": "A", "subtitle": "B", "tag": "C", "narration": "Hello world."}],
                "takes": [str(missing_take)],
            }
            with self.assertRaises(ValueError):
                render.build(Path(td) / "out", episode=bad_ep)

    def test_ollama_timeout_raises_without_silent_fallback(self):
        client = llm_mod.OllamaClient({
            "base_url": "http://127.0.0.1:11434",
            "model": "qwen2.5:3b",
            "timeout_seconds": 5,
            "keep_alive": "15m",
        })
        with patch("core.llm.urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(llm_mod.OllamaError):
                client.chat_json("sys", {"k": "v"})

        # Verify HybridLLMClient with allow_fallback=False NEVER switches to Ollama
        cfg = {
            "provider": "hybrid",
            "primary": "gemini",
            "fallback": "ollama",
            "allow_fallback": False,
            "gemini": {"model": "gemini-3.8-flash"},
            "ollama": {"model": "qwen2.5:3b"},
        }
        with patch.dict(os.environ, {"GEMINI_API_KEY": "dummy_test_key"}, clear=False):
            hybrid = llm_mod.HybridLLMClient(cfg)
        with patch.object(hybrid.gemini, "chat_json", side_effect=llm_mod.GeminiError("timeout")), \
             patch.object(hybrid.ollama, "chat_json") as fb_spy:
            with self.assertRaises(llm_mod.GeminiError):
                hybrid.chat_json("sys", {"k": "v"})
            fb_spy.assert_not_called()

    def test_restart_persistence_and_resume_endpoint_behaviour(self):
        with tempfile.TemporaryDirectory() as td:
            jobs_root = Path(td) / "jobs"
            job_id = "20261122T010101Z_resume-test"
            folder = jobs_root / job_id
            folder.mkdir(parents=True)
            status_payload = {
                "job_id": job_id,
                "topic": "Why Do We Dream?",
                "pillar": "psychology",
                "status": "FAILED",
                "outcome_class": "QUALITY_REJECTED",
                "current_stage": "qa_creative",
                "stages": [{"key": "manager", "label": "00", "state": "PASSED"}],
                "error": {"stage": "qa_creative", "type": "CreativeQAFailed", "message": "failed"},
                "mode": {"llm": "demo", "tts": "file", "takes_dir": None},
                "artifacts": {},
            }
            (folder / "status.json").write_text(json.dumps(status_payload), encoding="utf-8")

            with patch.object(site, "JOBS", jobs_root), \
                 patch.object(site, "DB_ENABLED", False):
                client = site.app.test_client()
                listing = client.get("/api/episodes").get_json()
                self.assertEqual(listing["total"], 1)
                row = listing["jobs"][0]
                self.assertEqual(row["outcome_class"], "QUALITY_REJECTED")
                self.assertTrue(row["resumable"])

                review = client.get(f"/api/episodes/{job_id}/review").get_json()
                self.assertEqual(review["outcome_class"], "QUALITY_REJECTED")
                self.assertFalse(review["approval"]["auto_publish_allowed"])

                # Locked job must return 409 on /resume
                (folder / "job.lock").write_text('{"pid": 1}', encoding="utf-8")
                res = client.post(f"/api/episodes/{job_id}/resume")
                self.assertEqual(res.status_code, 409)


class Phase3SecurityAuditTests(unittest.TestCase):
    def test_takes_dir_traversal_and_outside_root_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            jobs_root = Path(td) / "jobs"
            jobs_root.mkdir()
            with patch.object(site, "JOBS", jobs_root), \
                 patch.object(site, "DB_ENABLED", False):
                client = site.app.test_client()
                for bad in ("../../../etc", "/etc/passwd", "/etc", "takes\x00evil"):
                    res = client.post("/api/episodes", json={
                        "topic": "Why Is the Sky Blue?",
                        "demo": True,
                        "voice_backend": "file",
                        "takes_dir": bad,
                    })
                    self.assertEqual(res.status_code, 400, msg=f"Should reject takes_dir={bad!r}")
                # No job directory should have been created
                self.assertEqual(list(jobs_root.iterdir()), [])

    def test_asset_endpoint_serves_valid_png_and_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            jobs_root = Path(td) / "jobs"
            job_id = "20261122T020202Z_asset-sec"
            folder = jobs_root / job_id
            assets_dir = folder / "assets"
            assets_dir.mkdir(parents=True)
            (folder / "status.json").write_text(json.dumps({"job_id": job_id, "status": "VERIFIED"}), encoding="utf-8")
            img = Image.new("RGB", (64, 64), "#09282f")
            img.save(assets_dir / "scene_01_plate.png")

            # Symlink escaping assets_dir -> must be rejected
            outside = Path(td) / "secret.png"
            outside.write_bytes(b"SECRET_DATA")
            (assets_dir / "escape.png").symlink_to(outside)

            with patch.object(site, "JOBS", jobs_root), \
                 patch.object(site, "DB_ENABLED", False):
                client = site.app.test_client()
                ok = client.get(f"/api/episodes/{job_id}/assets/scene_01_plate.png")
                self.assertEqual(ok.status_code, 200)
                self.assertEqual(ok.mimetype, "image/png")

                # Disallowed extensions & traversal must return 400/404
                for bad in ("status.json", "..%2Fstatus.json", "evil.py", "escape.png"):
                    resp = client.get(f"/api/episodes/{job_id}/assets/{bad}")
                    self.assertIn(resp.status_code, (400, 404), msg=f"Should block {bad}")

    def test_source_tree_has_no_shell_injection_or_hardcoded_secrets(self):
        secret_patterns = [
            re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
            re.compile(r"sk-[A-Za-z0-9]{24,}"),
            re.compile(r"shell\s*=\s*True"),
            re.compile(r"\bos\.system\s*\("),
        ]
        scan_dirs = ("core", "agents", "production", "scripts", "integrations", "database")
        hits = []
        for sub in scan_dirs:
            base = ROOT / sub
            if not base.is_dir():
                continue
            for py in base.rglob("*.py"):
                text = py.read_text(encoding="utf-8", errors="ignore")
                for pat in secret_patterns:
                    if pat.search(text):
                        hits.append(f"{py.relative_to(ROOT)}: {pat.pattern}")
        self.assertEqual(hits, [], f"Security scan violations: {hits}")

    def test_llm_log_redaction_hides_api_keys(self):
        fake_key = "AIza" + "SyFAKE_TEST_SECRET_" + "0123456789"
        with patch.dict(os.environ, {"GEMINI_API_KEY": fake_key}, clear=False):
            gclient = llm_mod.GeminiClient({"model": "gemini-3.8-flash"})
        sample = f"Request failed for https://example.com?key={fake_key} Bearer {fake_key}"
        redacted = gclient._redact(sample)
        self.assertNotIn(fake_key, redacted)
        self.assertIn("REDACTED", redacted)


if __name__ == "__main__":
    unittest.main()
