"""Screening-room production pipeline tests.

Always-run tests stub the encoder (production.water.render.build) so the full
orchestration is verified without FFmpeg. The genuine end-to-end render
(pipeline -> real FFmpeg encode -> real FFprobe QA) runs when
TERRAMIND_RENDER_TESTS=1 and ffmpeg/ffprobe are on PATH.

The offline demo brain (built-in agents) provides script/storyboard content;
voice takes are pure-python sine WAVs. This mirrors the mission's mocked-run
policy: no fabricated provider results, every stage honestly labelled.
"""
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.utils import load_settings, word_count  # noqa: E402
from production.water import creative_qa as creative_validator  # noqa: E402
from production.water.pipeline import (  # noqa: E402
    STAGE_PLAN,
    ProductionError,
    ScreeningRoomPipeline,
)

RENDER_TESTS = os.environ.get("TERRAMIND_RENDER_TESTS") == "1"
HAS_FFMPEG = bool(shutil.which("ffmpeg")) and bool(shutil.which("ffprobe"))

TOPIC = "Why is the night sky dark?"


def _settings():
    return load_settings(ROOT / "config" / "settings.json")


def _demo_scene_word_counts(topic=TOPIC) -> list[int]:
    """Deterministic demo-brain discovery: per-scene word counts produced by the chain."""
    from agents import CreativeDirector, Scriptwriter
    base = {
        "topic": topic, "pillar": "space",
        "target_words": {"min": 205, "max": 240},
        "target_duration_seconds": 80,
    }
    script = Scriptwriter(None, True).execute({
        **base, "idea": {"topic": topic}, "research": {"key_claims": [
            {"claim": f"Identify why {topic.lower().rstrip('?')} is dark"}]},
        "fact_check": {"verdict": "NEEDS_HUMAN_SOURCE_REVIEW"},
        "safe_wording": [], "must_avoid": [],
    })
    storyboard = CreativeDirector(None, True).execute({
        "idea": {"topic": topic}, "script": script,
        "target_duration_seconds": 80,
        "target_duration_min_seconds": 75,
        "target_duration_max_seconds": 85,
        "hard_duration_limit_seconds": 90,
        "visual_style": "stylized_3d_cartoon",
    })
    return [max(1, word_count(str(sc.get("narration_segment") or ""))) for sc in storyboard["scenes"]]


def _demo_scene_count(topic=TOPIC):
    """Deterministic demo-brain discovery: how many scenes will the chain make?"""
    return len(_demo_scene_word_counts(topic))


def _sine_take(path: Path, seconds: float, freq: int = 220, rate: int = 48000):
    n = int(seconds * rate)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        frames = bytearray()
        for k in range(n):
            frames += struct.pack("<h", int(11000 * math.sin(2 * math.pi * freq * k / rate)))
        wav.writeframes(bytes(frames))


def _make_takes(directory: Path, count: int, each_seconds: float) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for i in range(1, count + 1):
        _sine_take(directory / f"take{i}.wav", each_seconds, freq=180 + 40 * i)
    return directory


def _make_proportional_takes(directory: Path, word_counts: list[int], total_seconds: float = 78.0) -> Path:
    """Create per-scene takes proportional to word counts (~2.5-3.0 wps) fitting strictly <= 90s."""
    directory.mkdir(parents=True, exist_ok=True)
    total_w = max(1, sum(word_counts))
    for i, wc in enumerate(word_counts, start=1):
        dur = max(2.2, round(total_seconds * (wc / total_w), 2))
        _sine_take(directory / f"take{i}.wav", dur, freq=180 + 40 * i)
    return directory


def _fake_build(dest, episode=None):
    """Encoder stub with the exact artifact contract of render.build."""
    from core.utils import write_json
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    scenes = [
        {"scene_number": i + 1, "title": s["title"], "start_frame": i * 240,
         "frames": 240, "duration_seconds": 10.0}
        for i, s in enumerate(episode["scenes"])
    ]
    total = len(scenes) * 10.0
    write_json(dest / "qa.json", {
        "probe": {
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "profile": "High",
                 "width": 720, "height": 1280, "avg_frame_rate": "24/1",
                 "nb_frames": len(scenes) * 240},
                {"codec_type": "audio", "codec_name": "aac", "sample_rate": 48000,
                 "channels": 1, "duration": str(total)},
            ],
            "format": {"duration": str(total)},
        },
        "scenes": scenes, "edit": {}, "audio": ["mean_volume: -19.5 dB"],
        "source": episode["source"], "topic": episode["topic"],
        "renderer": "water-1.1-dynamic",
        "motifs": ["sky"] * len(scenes), "production": episode.get("qa_extra", {}),
    })
    (dest / "film.mp4").write_bytes(b"stub-master")
    return scenes


def _fake_creative_qa(status="PASSED", failures=()):
    """Creative-QA stand-in for tests that stub the encoder.

    With ``render.build`` stubbed, ``film.mp4`` is not a real video, so the
    frame-measured V2.1 dimensions cannot run. These tests verify pipeline
    orchestration; the gated real-render test below runs the genuine validator
    on a genuine H.264/AAC master.
    """
    failures = tuple(failures)
    dimensions = {}
    for name in creative_validator.DIMENSIONS:
        failed = name in failures
        dimensions[name] = {
            "dimension": name,
            "status": "FAIL" if failed else "PASS",
            "criteria": f"stub criteria for {name}",
            "evidence": ([f"FAIL reason: stubbed {name} deficiency"]
                         if failed else ["stub evidence"]),
            "measurements": {"stub": True},
            "measured_from": ["stub (encoder stubbed)"],
        }
    return {
        "standard": creative_validator.STANDARD,
        "validator": "stub",
        "llm_used": False,
        "job_id": "stub",
        "topic": TOPIC,
        "status": status,
        "dimensions_passed": len(dimensions) - len(failures),
        "dimensions_total": len(dimensions),
        "mandatory_failures": list(failures),
        "dimensions": dimensions,
        "motion_plan": [],
        "frames_sampled": 0,
        "frame_timestamps": [],
        "boundary_energies": [],
        "boundary_static_controls": [],
        "artifacts_inspected": [],
        "limitations": ["encoder stubbed: no frames decoded"],
        "thresholds": dict(creative_validator.LIMITS),
        "generated_at": "2026-11-21T00:00:00Z",
    }


def _fake_technical_qa():
    return {
        "standard": "TerraMind Technical Media QA v2.0",
        "status": "PASSED",
        "checks_passed": 16,
        "checks_total": 16,
        "failed_checks": [],
        "checks": {},
        "audio_engineering": {"integrated_lufs": -16.0, "true_peak_dbfs": -1.5, "silence_gap_count": 0},
        "video_integrity": {"decode_error_count": 0, "black_frame_events": [], "freeze_events": []},
        "checked_at": "2026-11-22T00:00:00Z",
    }


def _patch_creative_qa(status="PASSED", failures=()):
    from contextlib import ExitStack, contextmanager

    @contextmanager
    def _ctx():
        with ExitStack() as stack:
            stack.enter_context(patch(
                "production.water.pipeline.creative_validator.validate_creative_quality",
                lambda job_dir, **kwargs: _fake_creative_qa(status, failures),
            ))
            stack.enter_context(patch(
                "production.water.pipeline.technical_validator.validate_technical_quality",
                lambda job_dir, **kwargs: _fake_technical_qa(),
            ))
            yield

    return _ctx()


class PipelineContractTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.jobs = self.tmp / "jobs"
        self.settings = _settings()
        self.scene_count = _demo_scene_count()
        self.assertGreaterEqual(self.scene_count, 2)
        self.take_seconds = round(78.0 / self.scene_count, 2)

    def tearDown(self):
        self._tmp.cleanup()

    def _pipeline(self, **kwargs):
        kwargs.setdefault("demo", True)
        kwargs.setdefault("voice_backend", "file")
        return ScreeningRoomPipeline(
            ROOT, self.settings, jobs_root=self.jobs,
            logger=__import__("logging").getLogger("test.pipeline.quiet"),
            **kwargs,
        )

    # ---------------- happy path (stubbed encoder) ----------------

    def test_full_demo_run_produces_verified_episode(self):
        takes_dir = _make_takes(self.tmp / "takes", self.scene_count,
                                self.take_seconds)
        events = []
        pipeline = self._pipeline(takes_dir=takes_dir,
                                  on_event=lambda k, s, d: events.append((k, s)))
        with patch("production.water.pipeline.water_render.build", _fake_build), \
             _patch_creative_qa():
            result = pipeline.run(TOPIC)

        job_dir = Path(result["job_directory"])
        self.assertEqual(result["status"], "VERIFIED")
        self.assertTrue((job_dir / "film.mp4").is_file())
        self.assertTrue((job_dir / "qa.json").is_file())
        self.assertTrue((job_dir / "production_report.json").is_file())

        # status.json: every stage PASSED, no error, artifacts recorded
        status = json.loads((job_dir / "status.json").read_text())
        self.assertEqual(status["status"], "VERIFIED")
        self.assertIsNone(status["error"])
        self.assertEqual([s["key"] for s in status["stages"]],
                         [k for k, _ in STAGE_PLAN])
        self.assertTrue(all(s["state"] == "PASSED" for s in status["stages"]),
                        [(s["key"], s["state"], s["detail"]) for s in status["stages"]])
        for artifact in ("04_script", "05_storyboard", "episode", "film",
                         "qa_json", "production_report", "handoff_validation"):
            self.assertIn(artifact, status["artifacts"])
        self.assertEqual(status["mode"]["llm"], "demo-builtin-agents (no LLM calls)")
        self.assertEqual(status["mode"]["tts"], "file")

        # events fired RUNNING+PASSED for every stage
        self.assertIn(("manager", "RUNNING"), events)
        self.assertIn(("qa", "PASSED"), events)

        # narration flows VERBATIM: script -> storyboard -> episode
        script = json.loads((job_dir / "04_script.json").read_text())
        storyboard = json.loads((job_dir / "05_storyboard.json").read_text())
        episode = json.loads((job_dir / "episode.json").read_text())
        self.assertEqual(len(episode["scenes"]), self.scene_count)
        joined_script = " ".join(script["narration"].split())
        joined_storyboard = " ".join(
            " ".join(s["narration_segment"].split()) for s in storyboard["scenes"])
        joined_episode = " ".join(
            " ".join(s["narration"].split()) for s in episode["scenes"])
        self.assertEqual(joined_storyboard, joined_script)
        self.assertEqual(joined_episode, joined_script)

        # word count lands inside the studio target for the demo brain
        self.assertTrue(script["word_count_in_range"],
                        f"demo narration {script['measured_word_count']} words")

        # handoff validation persisted with all agent stages validated
        handoffs = json.loads((job_dir / "handoff_validation.json").read_text())
        self.assertEqual(handoffs["blocked_count"], 0)
        self.assertEqual(handoffs["failed_count"], 0)
        self.assertEqual(handoffs["agent_count"], 7)  # manager..voice

        # production report contents
        report = json.loads((job_dir / "production_report.json").read_text())
        self.assertEqual(report["status"], "VERIFIED_TECHNICAL_DELIVERY")
        self.assertEqual(report["fact_check_verdict"], "NEEDS_HUMAN_SOURCE_REVIEW")
        self.assertEqual(report["resolution"], [720, 1280])
        self.assertIn("never publishes", report["editorial_note"])
        self.assertIsNone(report["llm_metrics_summary"])  # demo: no LLM calls
        self.assertEqual(report["mode"]["tts"], "file")

        # QA stage detail mentions the delivery contract
        qa_stage = next(s for s in status["stages"] if s["key"] == "qa")
        self.assertIn("h264+aac verified", qa_stage["detail"])

    def test_demo_fact_gate_allows_human_review_with_note(self):
        takes_dir = _make_takes(self.tmp / "takes", self.scene_count,
                                self.take_seconds)
        pipeline = self._pipeline(takes_dir=takes_dir)
        with patch("production.water.pipeline.water_render.build", _fake_build), \
             _patch_creative_qa():
            result = pipeline.run(TOPIC)
        status = json.loads((Path(result["job_directory"]) / "status.json").read_text())
        fc = next(s for s in status["stages"] if s["key"] == "fact_check")
        self.assertEqual(fc["state"], "PASSED")
        self.assertIn("human source review required", fc["detail"])

    # ---------------- fail-closed paths ----------------

    def test_empty_topic_fails_before_creating_a_job(self):
        pipeline = self._pipeline(takes_dir=self.tmp)
        with self.assertRaises(ProductionError) as ctx:
            pipeline.run("   ")
        self.assertEqual(ctx.exception.error_type, "InputError")
        self.assertFalse(self.jobs.exists())

    def test_invalid_voice_backend_rejected_at_construction(self):
        with self.assertRaisesRegex(ValueError, "voice_backend"):
            ScreeningRoomPipeline(ROOT, self.settings, voice_backend="cloud")

    def test_file_backend_requires_takes_dir(self):
        pipeline = self._pipeline(takes_dir=None)
        with self.assertRaises(ProductionError) as ctx:
            pipeline.run(TOPIC)
        self.assertEqual(ctx.exception.stage, "takes")
        self.assertEqual(ctx.exception.error_type, "ConfigurationError")
        self._assert_failed_status(ctx, "takes")

    def test_missing_takes_fail_with_clear_message(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        pipeline = self._pipeline(takes_dir=empty)
        with self.assertRaises(ProductionError) as ctx:
            pipeline.run(TOPIC)
        self.assertEqual(ctx.exception.stage, "takes")
        self.assertIn("missing takes", str(ctx.exception))
        self._assert_failed_status(ctx, "takes")
        job_dir = Path(pipeline.job_dir)
        self.assertFalse((job_dir / "film.mp4").exists())
        # upstream artifacts survived for inspection
        self.assertTrue((job_dir / "04_script.json").is_file())
        self.assertTrue((job_dir / "05_storyboard.json").is_file())

    # ---------------- Creative QA gate (TerraMind V2.1) -------------------

    def test_stage_plan_separates_technical_and_creative_qa(self):
        keys = [key for key, _ in STAGE_PLAN]
        self.assertIn("qa", keys)
        self.assertIn("qa_creative", keys)
        self.assertLess(keys.index("qa"), keys.index("qa_creative"))
        labels = dict(STAGE_PLAN)
        self.assertIn("Technical QA", labels["qa"])
        self.assertIn("Creative QA", labels["qa_creative"])
        self.assertIn("V2.1", labels["qa_creative"])

    def test_creative_qa_failure_blocks_delivery(self):
        """A failing V2.1 dimension stops the job: no VERIFIED status, and the
        measurements are preserved as an artifact with actionable detail."""
        takes_dir = _make_takes(self.tmp / "takes_cq", self.scene_count,
                                self.take_seconds)
        events = []
        pipeline = self._pipeline(takes_dir=takes_dir,
                                  on_event=lambda k, s, d: events.append((k, s)))
        failures = ("art_direction", "continuity")
        with patch("production.water.pipeline.water_render.build", _fake_build), \
             _patch_creative_qa(status="FAILED", failures=failures):
            with self.assertRaises(ProductionError) as ctx:
                pipeline.run(TOPIC)

        self.assertEqual(ctx.exception.stage, "qa_creative")
        self.assertEqual(ctx.exception.error_type, "CREATIVE_QA_FAILED")
        self.assertIn("TerraMind V2.1", str(ctx.exception))
        self.assertIn("art_direction", str(ctx.exception))

        job_dir = self.jobs / sorted(os.listdir(self.jobs))[-1]
        status = json.loads((job_dir / "status.json").read_text())
        self.assertEqual(status["status"], "FAILED")
        self.assertEqual(status["error"]["stage"], "qa_creative")
        self.assertEqual(status["error"]["type"], "CREATIVE_QA_FAILED")
        stages = {s["key"]: s["state"] for s in status["stages"]}
        self.assertEqual(stages["qa"], "PASSED")        # technical QA passed...
        self.assertEqual(stages["qa_creative"], "FAILED")   # ...creative did not
        self.assertIn(("qa_creative", "FAILED"), events)

        # the creative report is preserved with per-dimension reasons
        creative = json.loads((job_dir / "creative_qa.json").read_text())
        self.assertEqual(creative["status"], "FAILED")
        self.assertEqual(sorted(creative["mandatory_failures"]),
                         sorted(failures))
        self.assertFalse(creative["llm_used"])
        issues = status["error"]["issues"]
        self.assertEqual(sorted(i["dimension"] for i in issues),
                         sorted(failures))
        for issue in issues:
            self.assertTrue(issue["criteria"])
            self.assertTrue(any(line.startswith("FAIL reason")
                                for line in issue["reasons"]))
            self.assertTrue(issue["measured_from"])

        report = json.loads((job_dir / "production_report.json").read_text())
        self.assertEqual(report["technical_qa_status"], "PASSED")
        self.assertEqual(report["creative_qa_status"], "FAILED")
        self.assertNotIn("delivery_status", report)
        self.assertEqual(status["artifacts"]["creative_qa_json"],
                         "creative_qa.json")

    def test_production_report_records_creative_qa_and_approval_gates(self):
        takes_dir = _make_takes(self.tmp / "takes_cq2", self.scene_count,
                                self.take_seconds)
        pipeline = self._pipeline(takes_dir=takes_dir)
        with patch("production.water.pipeline.water_render.build", _fake_build), \
             _patch_creative_qa():
            result = pipeline.run(TOPIC)
        report = json.loads(
            (Path(result["job_directory"]) / "production_report.json").read_text())
        self.assertEqual(result["creative_qa_status"], "PASSED")
        self.assertEqual(report["creative_qa_status"], "PASSED")
        self.assertEqual(report["technical_qa_status"], "PASSED")
        self.assertEqual(report["delivery_status"],
                         "VERIFIED_TECHNICAL_AND_CREATIVE")
        self.assertEqual(report["creative_qa"]["standard"], "TerraMind V2.1")
        self.assertEqual(report["creative_qa"]["dimensions_total"], 8)
        self.assertFalse(report["creative_qa"]["llm_used"])
        self.assertEqual(report["creative_qa"]["report_path"], "creative_qa.json")
        # nothing is ever auto-published; a human gate stays pending
        self.assertTrue(report["approval_required"])
        self.assertEqual(report["approval_status"], "PENDING_HUMAN_REVIEW")
        self.assertFalse(report["auto_publish_allowed"])

    def test_duration_gate_blocks_before_render(self):
        # takes of 8s each = ~48s narration — far below the 95s window
        takes_dir = _make_takes(self.tmp / "short", self.scene_count, 8.0)
        pipeline = self._pipeline(takes_dir=takes_dir)
        from unittest.mock import MagicMock
        fake = MagicMock(side_effect=_fake_build)
        with patch("production.water.pipeline.water_render.build", fake):
            with self.assertRaises(ProductionError) as ctx:
                pipeline.run(TOPIC)
        self.assertEqual(ctx.exception.stage, "takes")
        self.assertEqual(ctx.exception.error_type, "DurationGate")
        self.assertIn("delivery window", str(ctx.exception))
        fake.assert_not_called()  # renderer never started
        self._assert_failed_status(ctx, "takes")

    def test_pocket_tts_backend_fails_closed_without_cli(self):
        pipeline = ScreeningRoomPipeline(
            ROOT, self.settings, demo=True, voice_backend="pocket_tts",
            jobs_root=self.jobs,
        )
        with patch("shutil.which", return_value=None):
            with self.assertRaises(ProductionError) as ctx:
                pipeline.run(TOPIC)
        self.assertEqual(ctx.exception.stage, "takes")
        self.assertEqual(ctx.exception.error_type, "ConfigurationError")
        self.assertIn("install_optional_integrations.sh", str(ctx.exception))

    def test_duplicate_job_directory_rejected(self):
        takes_dir = _make_takes(self.tmp / "takes", self.scene_count,
                                self.take_seconds)
        pipeline = self._pipeline(takes_dir=takes_dir)
        job_id = "20260101T000000Z_duplicate"
        (self.jobs / job_id).mkdir(parents=True)
        (self.jobs / job_id / "status.json").write_text("{}")
        with self.assertRaises(ProductionError) as ctx:
            pipeline.run(TOPIC, job_id=job_id)
        self.assertEqual(ctx.exception.error_type, "InputError")

    def _assert_failed_status(self, ctx, stage_key):
        # the failing pipeline persisted its status before raising
        # (find the newest job dir)
        job_dirs = sorted(self.jobs.iterdir()) if self.jobs.exists() else []
        self.assertTrue(job_dirs)
        status = json.loads((job_dirs[-1] / "status.json").read_text())
        self.assertEqual(status["status"], "FAILED")
        self.assertEqual(status["error"]["stage"], stage_key)
        failed = next(s for s in status["stages"] if s["key"] == stage_key)
        self.assertEqual(failed["state"], "FAILED")


@unittest.skipUnless(RENDER_TESTS and HAS_FFMPEG,
                     "set TERRAMIND_RENDER_TESTS=1 with ffmpeg/ffprobe installed")
class PipelineRealRenderTests(unittest.TestCase):
    """Genuine end-to-end: demo brain -> sine takes -> real FFmpeg encode ->
    real FFprobe delivery contract -> production report."""

    def test_real_render_verifies_delivery_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            word_counts = _demo_scene_word_counts()
            scene_count = len(word_counts)
            takes_dir = _make_proportional_takes(tmp / "takes", word_counts, total_seconds=78.0)
            pipeline = ScreeningRoomPipeline(
                ROOT, _settings(), demo=True, voice_backend="file",
                takes_dir=takes_dir, jobs_root=tmp / "jobs",
            )
            result = pipeline.run(TOPIC)
            self.assertEqual(result["status"], "VERIFIED")
            job_dir = Path(result["job_directory"])

            report = json.loads((job_dir / "production_report.json").read_text())
            self.assertTrue(70.0 <= report["duration_seconds"] <= 90.0,
                            f"Rendered duration {report['duration_seconds']}s outside [70.0, 90.0]s")
            self.assertEqual(report["resolution"], [720, 1280])
            self.assertEqual(report["fps"], "24/1")
            self.assertEqual(report["video_codec"], "h264")
            self.assertEqual(report["audio_codec"], "aac")
            self.assertLess(report["audio_sync_delta_seconds"], 0.05)
            self.assertEqual(len(report["scene_timing"]), scene_count)
            self.assertTrue(any("mean_volume" in line
                                for line in report["audio_audit"]))
            import hashlib
            self.assertEqual(
                report["film_sha256"],
                hashlib.sha256((job_dir / "film.mp4").read_bytes()).hexdigest())

            # --- Creative QA ran for real on the encoded master -------------
            self.assertEqual(result["creative_qa_status"], "PASSED")
            self.assertEqual(report["creative_qa_status"], "PASSED")
            self.assertEqual(report["delivery_status"],
                             "VERIFIED_TECHNICAL_AND_CREATIVE")
            creative_path = job_dir / "creative_qa.json"
            self.assertTrue(creative_path.is_file())
            creative = json.loads(creative_path.read_text())
            self.assertEqual(creative["standard"], "TerraMind V2.1")
            self.assertFalse(creative["llm_used"])
            self.assertEqual(creative["status"], "PASSED")
            self.assertEqual(sorted(creative["dimensions"]),
                             sorted(creative_validator.DIMENSIONS))
            self.assertEqual(creative["dimensions_passed"], 8)
            self.assertEqual(creative["mandatory_failures"], [])
            # frames were genuinely decoded from film.mp4 (not a stub)
            self.assertGreater(creative["frames_sampled"], 0)
            self.assertEqual(creative["limitations"], [])
            sync = creative["dimensions"]["narration_synchronization"]
            self.assertTrue(sync["measurements"]["take_durations_seconds"])
            art = creative["dimensions"]["art_direction"]["measurements"]
            self.assertTrue(art["content_derived_families"],
                            "every scene fell back to the generic panel")
            self.assertTrue(art["identity_from_topic"])


# ---------------------------------------------------------------------------
# Production wiring: real (non-demo) mode must select HybridLLMClient with
# Deploy/DeepSeek primary + Ollama fallback, and the pocket_tts backend must
# invoke the pocket-tts CLI with the built-in Alba voice and English.
# These tests verify wiring only — no network calls are ever made (the
# DeployClient constructor reads the fake key but nothing calls the API).
# ---------------------------------------------------------------------------

STUB_CLI = '''#!{python}
"""Stub pocket-tts CLI: records argv, writes a proportional sine WAV.

Duration model: ~156 words/minute (2.6 words/s), 24 kHz mono like the real
pocket-tts native output. Clearly a stub — the real CLI runs the Kyutai model.
"""
import json, math, os, struct, sys, wave
args = sys.argv[1:]
log = os.environ.get("POCKET_TTS_STUB_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(args) + "\\n")
def value(flag):
    return args[args.index(flag) + 1] if flag in args else None
if not args or args[0] != "generate":
    print("stub: expected 'generate'", file=sys.stderr); sys.exit(2)
text = value("--text") or ""
out = value("--output-path")
if not out:
    print("stub: --output-path required", file=sys.stderr); sys.exit(2)
words = len([w for w in text.split() if w])
seconds = max(6.0, words / 2.6)
rate = 24000
frames = bytearray()
for k in range(int(seconds * rate)):
    frames += struct.pack("<h", int(9000 * math.sin(2 * math.pi * 196.0 * k / rate)))
with wave.open(out, "wb") as wav:
    wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(rate)
    wav.writeframes(bytes(frames))
print(f"stub pocket-tts: wrote {{out}} ({{seconds:.2f}}s)")
'''

FAILING_STUB_CLI = '''#!{python}
import sys
print("stub: model weights unavailable", file=sys.stderr)
sys.exit(3)
'''


class TestProductionWiring(unittest.TestCase):
    """Objective 2/3/4 audit as executable tests (fast, no media)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.settings = _settings()

    def tearDown(self):
        self._tmp.cleanup()

    def test_settings_pin_production_defaults(self):
        llm = self.settings["llm"]
        self.assertEqual(llm["provider"], "hybrid")
        self.assertEqual(llm["primary"], "gemini")
        self.assertEqual(llm["fallback"], "ollama")
        # PRODUCTION POLICY: Explicit provider selection with allow_fallback=False.
        # Gemini API Free Tier is the preferred cloud option; Deploy and Ollama
        # are explicitly selectable alternatives with zero silent switching.
        self.assertFalse(llm["allow_fallback"])
        self.assertEqual(llm["gemini"]["model"], "gemini-3.8-flash")
        self.assertEqual(llm["deploy"]["model"], "deepseek-ai/deepseek-v4.1-flash-1017")
        self.assertEqual(llm["deploy"]["base_url"], "https://api-cdn.deploy.com/api/v1")
        audio = self.settings["audio"]
        self.assertEqual(audio["voice"], "alba")
        self.assertEqual(str(audio["language"]).lower(), "english")
        pipeline = ScreeningRoomPipeline(ROOT, self.settings,
                                         jobs_root=self.tmp / "jobs")
        self.assertFalse(pipeline.demo)                      # real mode default
        self.assertEqual(pipeline.voice_backend, "pocket_tts")  # real TTS default
        self.assertEqual(pipeline._delivery_window(), (70.0, 90.0))
        self.assertEqual(self.settings["max_video_duration_seconds"], 90)
        self.assertEqual(self.settings["target_duration_min_seconds"], 75)
        self.assertEqual(self.settings["target_duration_max_seconds"], 85)
        self.assertEqual(self.settings["hard_duration_limit_seconds"], 90)
        self.assertEqual(self.settings["resolution"], "720x1280")
        self.assertEqual(self.settings["fps"], 24)

    def test_hybrid_client_primary_without_fallback(self):
        from core.llm import DeployClient, DeployError, GeminiClient, GeminiError, HybridLLMClient
        # 1. Shipped default: Gemini primary without fallback.
        with patch.dict(os.environ, {"GEMINI_API_KEY": "wiring-test-fake-gemini-key"}):
            g_client = HybridLLMClient(self.settings["llm"])
        self.assertEqual(g_client.primary_name, "gemini")
        g_primary, g_label = g_client._select_primary()
        self.assertEqual(g_label, "gemini")
        self.assertIsInstance(g_primary, GeminiClient)
        self.assertTrue(g_primary.is_configured())
        self.assertFalse(g_client.allow_fallback)
        self.assertNotIn("wiring-test-fake-gemini-key",
                         g_primary._redact("leaked wiring-test-fake-gemini-key here"))
        g_ollama_calls = []
        g_client.ollama.chat_json = lambda *a, **k: g_ollama_calls.append(a)
        g_client.gemini.chat_json = lambda *a, **k: (_ for _ in ()).throw(
            GeminiError("429 rate limited", category="rate_limit", retryable=True)
        )
        with self.assertRaises(GeminiError):
            g_client.chat_json("system", {"topic": "Why Do We Dream?"})
        self.assertEqual(g_ollama_calls, [])

        # 2. Explicitly selectable alternative: Deploy primary without fallback.
        deploy_cfg = dict(self.settings["llm"])
        deploy_cfg["primary"] = "deploy"
        with patch.dict(os.environ, {"DEPLOY_API_KEY": "wiring-test-fake-key"}):
            client = HybridLLMClient(deploy_cfg)
        self.assertEqual(client.primary_name, "deploy")
        primary, label = client._select_primary()
        self.assertEqual(label, "deploy")
        self.assertIsInstance(primary, DeployClient)
        self.assertTrue(primary.is_configured())
        self.assertEqual(primary.default_model, "deepseek-ai/deepseek-v4.1-flash-1017")
        self.assertEqual(primary.lite_model, primary.default_model)
        self.assertEqual(client._resolve_deploy_model("Scriptwriter"),
                         (primary.default_model, "standard"))
        self.assertEqual(client._resolve_deploy_model("Trend Scout"),
                         (primary.lite_model, "lite"))
        self.assertFalse(client.allow_fallback)
        self.assertEqual(client.ollama.model, "qwen2.5:3b")
        ollama_calls = []
        client.ollama.chat_json = lambda *a, **k: ollama_calls.append(a)

        def rate_limited(*_args, **_kwargs):
            raise DeployError("429 rate limited", category="rate_limit",
                              retryable=True)

        client.deploy.chat_json = rate_limited
        with self.assertRaises(DeployError):
            client.chat_json("system", {"topic": "Why Do We Dream?"})
        self.assertEqual(ollama_calls, [])
        self.assertNotIn("wiring-test-fake-key",
                         primary._redact("leaked wiring-test-fake-key here"))

    def test_pipeline_live_branch_builds_hybrid_client_and_reaches_agents(self):
        from unittest.mock import MagicMock
        captured = {}

        class _StopManager:
            def __init__(self, llm, demo):
                captured["llm"] = llm
                captured["demo"] = demo

            def execute(self, payload):
                raise ProductionError("manager", "wiring-test stop",
                                      error_type="InputError")

        hybrid = MagicMock(name="HybridLLMClient")
        ollama = MagicMock(name="OllamaClient")
        pipeline = ScreeningRoomPipeline(
            ROOT, self.settings, demo=False, voice_backend="pocket_tts",
            jobs_root=self.tmp / "jobs",
        )
        with patch("production.water.pipeline.HybridLLMClient", hybrid), \
             patch("production.water.pipeline.OllamaClient", ollama), \
             patch("production.water.pipeline.StudioManager", _StopManager):
            with self.assertRaises(ProductionError):
                pipeline.run(TOPIC)
        hybrid.assert_called_once_with(self.settings["llm"])
        ollama.assert_not_called()          # hybrid owns the fallback internally
        self.assertIs(captured["llm"], hybrid.return_value)  # agents get the hybrid
        self.assertFalse(captured["demo"])
        status = json.loads((pipeline.job_dir / "status.json").read_text())
        self.assertEqual(status["status"], "FAILED")
        self.assertEqual(status["error"]["stage"], "manager")
        self.assertNotIn("demo", status["mode"]["llm"].lower())

    def test_tts_cli_failure_fails_closed_as_voice_generation_error(self):
        stub_bin = self.tmp / "bin"
        stub_bin.mkdir()
        stub = stub_bin / "pocket-tts"
        stub.write_text(FAILING_STUB_CLI.format(python=sys.executable))
        stub.chmod(0o755)
        pipeline = ScreeningRoomPipeline(
            ROOT, self.settings, demo=True, voice_backend="pocket_tts",
            jobs_root=self.tmp / "jobs",
        )
        with patch.dict(os.environ, {"PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}"}):
            with patch("production.water.pipeline.water_render.build", _fake_build):
                with self.assertRaises(ProductionError) as ctx:
                    pipeline.run(TOPIC)
        self.assertEqual(ctx.exception.stage, "takes")
        self.assertEqual(ctx.exception.error_type, "VoiceGenerationError")
        self.assertIn("model weights unavailable", str(ctx.exception))
        status = json.loads((pipeline.job_dir / "status.json").read_text())
        self.assertEqual(status["status"], "FAILED")
        self.assertFalse((pipeline.job_dir / "film.mp4").exists())


@unittest.skipUnless(RENDER_TESTS and HAS_FFMPEG,
                     "set TERRAMIND_RENDER_TESTS=1 with ffmpeg/ffprobe on PATH")
class TestPocketTTSBackendEndToEnd(unittest.TestCase):
    """Full pipeline through the pocket_tts backend.

    The pocket-tts CLI itself is a recorded stub (no Kyutai model in CI), but
    EVERYTHING downstream is real: AudioEngine subprocess invocation, real
    FFmpeg two-pass EBU R128 normalization at speech_rate, real FFprobe QC,
    duration gate, episode assembly. The video encoder is stubbed (the real
    encoder path is covered by PipelineRealRenderTests). Agents run in demo
    mode so no LLM network calls happen; status.mode records this honestly.
    """

    def test_tts_run_normalizes_and_verifies_with_alba_english(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stub_bin = tmp / "bin"
            stub_bin.mkdir()
            stub = stub_bin / "pocket-tts"
            stub.write_text(STUB_CLI.format(python=sys.executable))
            stub.chmod(0o755)
            cli_log = tmp / "cli_calls.jsonl"

            pipeline = ScreeningRoomPipeline(
                ROOT, _settings(), demo=True, voice_backend="pocket_tts",
                jobs_root=tmp / "jobs",
            )
            env = {
                "PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}",
                "POCKET_TTS_STUB_LOG": str(cli_log),
            }
            with patch.dict(os.environ, env), \
                 patch("production.water.pipeline.water_render.build", _fake_build), \
                 _patch_creative_qa():
                result = pipeline.run(TOPIC)
            self.assertEqual(result["status"], "VERIFIED")
            job_dir = Path(result["job_directory"])

            # --- CLI invocation contract (objective 3 + 4) ------------------
            calls = [json.loads(line) for line in
                     cli_log.read_text().splitlines() if line.strip()]
            scene_count = _demo_scene_count()
            self.assertEqual(len(calls), scene_count)
            for args in calls:
                self.assertEqual(args[0], "generate")
                self.assertIn("--text", args)
                self.assertTrue(args[args.index("--text") + 1].strip())
                self.assertEqual(args[args.index("--language") + 1], "english")
                self.assertEqual(args[args.index("--device") + 1], "cpu")
                self.assertIn("--output-path", args)
                # Built-in Alba = --voice omitted (mirrors integrations/pocket_tts.py)
                self.assertNotIn("--voice", args)

            # --- real FFmpeg normalization happened (24 kHz mono takes) -----
            takes_dir = job_dir / "takes"
            for index in range(1, scene_count + 1):
                take = takes_dir / f"take{index}.wav"
                self.assertTrue(take.is_file())
                with wave.open(str(take)) as wav:
                    self.assertEqual(wav.getframerate(), 24000)  # NATIVE_SAMPLE_RATE
                    self.assertEqual(wav.getnchannels(), 1)
                    self.assertGreater(wav.getnframes(), 0)
                self.assertFalse((takes_dir / f"take{index}_raw.wav").exists())
            attribution = (takes_dir / "ATTRIBUTION.txt").read_text()
            self.assertIn("alba", attribution.lower())

            # --- honest mode labels ------------------------------------------
            status = json.loads((job_dir / "status.json").read_text())
            self.assertEqual(status["mode"]["tts"], "pocket_tts")
            self.assertIn("demo", status["mode"]["llm"])  # agents: demo brain
            voice_plan = json.loads((job_dir / "07_voice_plan.json").read_text())
            self.assertEqual(voice_plan["tts_backend"], "pocket_tts")
            self.assertEqual(len(voice_plan["takes"]), scene_count)
            for take in voice_plan["takes"]:
                self.assertGreater(take["duration_seconds"], 2.0)


if __name__ == "__main__":
    unittest.main()
