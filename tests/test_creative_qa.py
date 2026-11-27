"""TerraMind V2.1 creative validator tests.

Policy (mirrors the mission's mocked-run rules):

* The always-run tests build their own artifacts. Frames come from the real
  renderer (``render.plate`` / ``render.animate``) so measurements are taken on
  genuine plates — but nothing is encoded and no provider is called.
* The gated tests (``TERRAMIND_RENDER_TESTS=1`` with ffmpeg/ffprobe) encode a
  real H.264/AAC master and validate it end to end, proving the eight
  dimensions can PASS on a properly directed episode and that they FAIL when
  the storyboard's visual direction degrades — the validator neither
  rubber-stamps nor always rejects.
* No test here is evidence of live production: narration is a synthetic sine
  WAV and the story text is written in this file, not produced by an LLM.

Two calibration facts these tests pin (both measured on real renders, see the
comments in ``creative_qa.LIMITS``):

1. Motion is judged against the film's own encoder-noise floor, measured on a
   region that is static for the whole episode.
2. A narration boundary counts as a cut only if the content region changes by
   more than that same noise floor allows.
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
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from core.director import StudioDirector  # noqa: E402
from production.water import creative_qa as cq  # noqa: E402
from production.water import episode as ep  # noqa: E402
from production.water import render  # noqa: E402

RENDER_TESTS = os.environ.get("TERRAMIND_RENDER_TESTS") == "1"
HAS_FFMPEG = bool(shutil.which("ffmpeg")) and bool(shutil.which("ffprobe"))

# ---------------------------------------------------------------------------
# A properly directed episode: subject-specific text in every scene, two motif
# families, explanatory motion, a question hook. This is the reference case the
# validator must PASS — thresholds that no real episode can reach would make
# the gate meaningless.
# ---------------------------------------------------------------------------
DIRECTED_TOPIC = "How does ocean water rise into the sky and fall back as rain?"
DIRECTED_SCENES = [
    ("How does ocean water rise into the sky and fall back as rain? The answer "
     "begins at the sea surface, where the ocean never rests.",
     "Ocean waves rolling under a bright sky, water vapor lifting from the sea "
     "surface."),
    ("Sunlight warms the ocean and turns surface water into invisible vapor "
     "that rises through the air above the sea.",
     "Warm ocean water releasing rising vapor, sunlight striking the sea "
     "surface."),
    ("High above the ground the sun and the sky turn cold, and light fades as "
     "vapor condenses into cloud.",
     "The sun dimming in a cold sky as light fades above the ground."),
    ("The sun warms the sky while wind carries that cloud far above the light "
     "of the ground below.",
     "Wind moving cloud across the sky under the sun, far above the ground."),
    ("When the sky turns dark, the cloud releases rain and the sun disappears "
     "behind the falling light.",
     "A dark sky releasing rain as the sun disappears behind falling light."),
    ("So the ocean and the sky are one connected water cycle, a loop that has "
     "run for millions of years.",
     "The ocean and the sea joined to the sky in one looping water cycle."),
]

# The same episode with generic, subject-free visual direction: every scene
# falls back to the renderer's abstract motif. The film is still well formed,
# so only the creative dimensions may fail.
GENERIC_SCENES = [
    ("How does this work? Here is a short explanation of the process.",
     "A simple graphic with moving shapes."),
    ("Next we look at another part of the same process in more detail.",
     "A simple graphic with moving shapes."),
    ("This third part matters because it changes what happens next.",
     "A simple graphic with moving shapes."),
    ("The fourth part follows directly from the third part of the process.",
     "A simple graphic with moving shapes."),
    ("Almost every example behaves this way under normal conditions.",
     "A simple graphic with moving shapes."),
    ("So the process closes the loop and repeats again from the start.",
     "A simple graphic with moving shapes."),
]

TAKE_SECONDS = 13.0


@lru_cache(maxsize=32)
def _sine_pcm(seconds: float, freq: int, rate: int) -> bytes:
    """Synthetic narration stand-in — computed once per (duration, tone)."""
    frames = bytearray()
    for k in range(int(seconds * rate)):
        frames += struct.pack(
            "<h", int(11000 * math.sin(2 * math.pi * freq * k / rate)))
    return bytes(frames)


def _sine_take(path: Path, seconds: float = TAKE_SECONDS, freq: int = 200,
               rate: int = 48000) -> Path:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(_sine_pcm(seconds, freq, rate))
    return path


def _takes(directory: Path, count: int, seconds: float = TAKE_SECONDS) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    return [_sine_take(directory / f"take{i + 1}.wav", seconds, freq=180 + 40 * i)
            for i in range(count)]


def _build_episode(topic: str, scenes: list[tuple[str, str]], takes: list[Path],
                   pillar: str = "science", episode_number: int = 1) -> dict:
    storyboard = {
        "scenes": [
            {"narration_segment": narration, "visual_description": visual,
             "duration_seconds": TAKE_SECONDS}
            for narration, visual in scenes
        ]
    }
    return ep.build_episode(
        topic=topic, pillar=pillar, research_note="Test research note.",
        storyboard=storyboard, script_title="Test Episode", takes=takes,
        source="https://example.org/test-source",
        episode_number=episode_number,
    )


def _qa_scenes(count: int, take_seconds: float = TAKE_SECONDS) -> list[dict]:
    """Scene timing exactly as render.build computes it from measured takes."""
    scenes = []
    frame = 0
    for index in range(count):
        pcm_bytes = take_seconds * 48000 * 2
        frames = math.ceil(pcm_bytes / 4000) + 8   # renderer's 8-frame breath
        scenes.append({
            "scene_number": index + 1,
            "title": f"scene {index + 1}",
            "start_frame": frame,
            "frames": frames,
            "duration_seconds": frames / 24,
        })
        frame += frames
    return scenes


@lru_cache(maxsize=16)
def _cached_frames(key: tuple) -> tuple:
    """Plates are expensive to draw; identical episode text reuses the frames."""
    topic, series, footer, scene_text, motions, stamps = key
    episode = {"topic": topic, "series_label": series, "footer_label": footer}
    rendered = []
    for index, (scene, motion) in enumerate(zip(scene_text, motions)):
        title, subtitle, tag, narration = scene
        base = render.plate(index, {"title": title, "subtitle": subtitle,
                                    "tag": tag, "narration": narration}, episode)
        rendered.append(tuple(
            render.animate(base, index, stamp, motion, len(scene_text))
            for stamp in stamps
        ))
    return tuple(rendered)


def _plate_frames(episode: dict, stamps=(0.05, 0.5, 0.95)) -> dict[int, list[Image.Image]]:
    """Real rendered plates + animation for every scene (no encoding)."""
    plan = cq._motion_plan(episode["scenes"])
    scene_text = tuple(
        (scene.get("title", ""), scene.get("subtitle", ""), scene.get("tag", ""),
         scene.get("narration", ""))
        for scene in episode["scenes"]
    )
    key = (episode["topic"], episode["series_label"], episode["footer_label"],
           scene_text, tuple(item["motion"] for item in plan), tuple(stamps))
    rendered = _cached_frames(key)
    return {index + 1: list(frames) for index, frames in enumerate(rendered)}


def _ctx(job_dir: Path, episode: dict, scenes_spec: list[tuple[str, str]],
         takes: list[Path], *, av_delta: float = 0.0,
         master_duration: float | None = None) -> dict:
    """A validator context assembled from real artifact shapes."""
    qa_scenes = _qa_scenes(len(scenes_spec))
    total = master_duration
    if total is None:
        total = round(sum(s["duration_seconds"] for s in qa_scenes), 3)
    return {
        "job_dir": job_dir,
        "episode": episode,
        "qa": {
            "scenes": qa_scenes,
            "edit": {"timeline": [{"transition": "cut"}] * len(scenes_spec)},
            "probe": {
                "streams": [
                    {"codec_type": "video", "codec_name": "h264",
                     "width": 720, "height": 1280, "avg_frame_rate": "24/1",
                     "nb_frames": sum(s["frames"] for s in qa_scenes),
                     "duration": str(total)},
                    {"codec_type": "audio", "codec_name": "aac",
                     "sample_rate": 48000, "channels": 1,
                     "duration": str(total)},
                ],
                "format": {"duration": str(total)},
            },
            "topic": episode["topic"],
            "renderer": "water-1.1-dynamic",
        },
        "report": {
            "topic": episode["topic"],
            "pillar": episode["pillar"],
            "audio_sync_delta_seconds": av_delta,
            "duration_seconds": total,
            "status": "VERIFIED_TECHNICAL_DELIVERY",
        },
        "script": {
            "narration": " ".join(narration for narration, _ in scenes_spec),
            "title": "Test Episode",
            "word_count_in_range": True,
        },
        "storyboard": {
            "scenes": [{"narration_segment": narration, "visual_description": visual}
                       for narration, visual in scenes_spec]
        },
        "status": {"job_id": "test-job", "topic": episode["topic"]},
        "research": {},
        "scenes": episode["scenes"],
        "qa_scenes": qa_scenes,
        "takes": [str(path) for path in takes],
        "film": job_dir / "film.mp4",
        "artifacts_inspected": [],
    }


def _write_job(job_dir: Path, episode: dict, ctx: dict) -> Path:
    """Persist the artifacts the validator reads, exactly as the pipeline does."""
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "episode.json").write_text(json.dumps(episode, indent=2))
    (job_dir / "qa.json").write_text(json.dumps(ctx["qa"], indent=2))
    (job_dir / "production_report.json").write_text(json.dumps(ctx["report"], indent=2))
    (job_dir / "04_script.json").write_text(json.dumps(ctx["script"], indent=2))
    (job_dir / "05_storyboard.json").write_text(json.dumps(ctx["storyboard"], indent=2))
    (job_dir / "status.json").write_text(json.dumps(ctx["status"], indent=2))
    return job_dir


# ---------------------------------------------------------------------------
# Measurement primitives
# ---------------------------------------------------------------------------

def _solid(color=(9, 40, 47)) -> Image.Image:
    return Image.new("RGB", (cq.FRAME_W, cq.FRAME_H), color)


def _striped(step: int = 128) -> Image.Image:
    """Alternating bands coarse enough to survive the analysis downscale."""
    image = _solid()
    draw = ImageDraw.Draw(image)
    for y in range(0, cq.FRAME_H, step):
        draw.rectangle((0, y, cq.FRAME_W, y + step // 2), fill=(246, 235, 205))
    return image


class MeasurementPrimitiveTests(unittest.TestCase):
    def test_region_energy_is_zero_for_identical_frames(self):
        frame = _striped()
        self.assertEqual(cq._region_energy(frame, frame.copy(), cq.ART_BOX), 0.0)

    def test_region_energy_detects_a_real_change(self):
        before = _solid()
        after = _solid()
        ImageDraw.Draw(after).ellipse((200, 500, 500, 800), fill=(128, 213, 201))
        self.assertGreater(cq._region_energy(before, after, cq.ART_BOX), 1.0)

    def test_region_energy_returns_zero_for_mismatched_sizes(self):
        small = _solid().resize((360, 640))
        self.assertEqual(cq._region_energy(_solid(), small, cq.ART_BOX), 0.0)

    def test_scene_motion_energy_catches_periodic_motion_endpoints_miss(self):
        """Regression: ripple returns to a similar phase, so first-vs-last
        sampling reported a moving scene as static. Every pair is compared."""
        a, b = _solid(), _solid()
        ImageDraw.Draw(b).ellipse((240, 600, 480, 780), outline=(128, 213, 201), width=6)
        frames = [a, b, a.copy()]          # periodic: A B A
        endpoint_only = cq._region_energy(frames[0], frames[-1], cq.ART_BOX)
        self.assertEqual(endpoint_only, 0.0)
        self.assertGreater(cq._scene_motion_energy(frames, cq.ART_BOX), 0.0)

    def test_scene_motion_energy_reports_the_largest_pair(self):
        a, b, c = _solid(), _solid(), _solid()
        ImageDraw.Draw(b).rectangle((300, 600, 340, 640), fill=(255, 201, 109))
        ImageDraw.Draw(c).rectangle((100, 400, 600, 900), fill=(255, 201, 109))
        frames = [a, b, c]
        self.assertEqual(
            cq._scene_motion_energy(frames, cq.ART_BOX),
            max(cq._region_energy(x, y, cq.ART_BOX)
                for i, x in enumerate(frames) for y in frames[i + 1:]),
        )

    def test_static_control_energy_is_zero_without_encoder_noise(self):
        frame = _striped()
        self.assertEqual(cq._static_control_energy([frame, frame.copy()]), 0.0)

    def test_motion_threshold_rises_with_a_noisier_film(self):
        quiet = cq._motion_threshold(0.02)
        noisy = cq._motion_threshold(1.5)
        self.assertEqual(quiet, cq.LIMITS["motion_min_energy"])
        self.assertEqual(noisy, round(1.5 * cq.LIMITS["motion_min_energy_vs_static"], 3))
        self.assertGreater(noisy, quiet)

    def test_scene_change_threshold_rises_with_a_noisier_film(self):
        self.assertEqual(cq._scene_change_threshold(0.01),
                         cq.LIMITS["scene_change_min_energy"])
        self.assertEqual(cq._scene_change_threshold(2.0),
                         round(2.0 * cq.LIMITS["scene_change_vs_static"], 3))

    def test_luma_stats_reports_three_vertical_bands(self):
        image = _solid((20, 20, 20))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, cq.FRAME_W, cq.FRAME_H // 3), fill=(200, 200, 200))
        stats = cq._luma_stats(image, (0, 0, cq.FRAME_W, cq.FRAME_H))
        self.assertEqual(len(stats["band_luminance"]), 3)
        self.assertGreater(stats["band_spread"], cq.LIMITS["depth_min_band_spread"])
        self.assertGreater(stats["unique_colors"], 1)

    def test_luma_stats_measures_edges(self):
        flat = cq._luma_stats(_solid(), (0, 0, cq.FRAME_W, cq.FRAME_H))
        striped = cq._luma_stats(_striped(), (0, 0, cq.FRAME_W, cq.FRAME_H))
        self.assertLess(flat["edge_density_percent"], 0.01)
        self.assertGreater(striped["edge_density_percent"],
                           cq.LIMITS["depth_min_edge_density"])

    def test_band_ink_distinguishes_blank_from_rendered_text(self):
        blank = _band = cq._band_ink(_solid(), cq.TEXT_BANDS["title"])
        plate = render.plate(0, {
            "title": "Ocean water rises", "subtitle": "Vapor lifts from the sea",
            "tag": "Ocean", "narration": "Ocean water rises into the sky.",
        }, {"series_label": "SCIENCE STUDIES",
            "footer_label": "OCEANOGRAPHY   /   EPISODE 01",
            "topic": DIRECTED_TOPIC, "script_title": "Test"})
        inked = cq._band_ink(plate, cq.TEXT_BANDS["title"])
        self.assertLess(blank, cq.LIMITS["typography_min_band_ink"])
        self.assertGreater(inked, cq.LIMITS["typography_min_band_ink"])
        self.assertGreater(inked, blank)
        self.assertIsNotNone(_band)

    def test_progress_fill_reads_the_timeline_bar(self):
        base = render.plate(0, {
            "title": "Ocean water rises", "subtitle": "Vapor lifts",
            "tag": "Ocean", "narration": "Ocean water rises into the sky.",
        }, {"series_label": "SCIENCE STUDIES",
            "footer_label": "OCEANOGRAPHY   /   EPISODE 01",
            "topic": DIRECTED_TOPIC, "script_title": "Test"})
        first_start = cq._progress_fill(render.animate(base, 0, 0.0, "ripple", 6))
        first_middle = cq._progress_fill(render.animate(base, 0, 0.5, "ripple", 6))
        first_end = cq._progress_fill(render.animate(base, 0, 1.0, "ripple", 6))
        last_end = cq._progress_fill(render.animate(base, 5, 1.0, "ripple", 6))
        self.assertLess(first_start, 0.1)
        self.assertLess(first_start, first_middle)
        self.assertLess(first_middle, first_end)
        # the bar tracks (scene_index + t) / total, so the final frame is full
        self.assertGreater(last_end, 0.8)

    def test_rgb_and_gray_helpers_match_the_frame_size(self):
        frame = _solid()
        self.assertEqual(len(cq._rgb_triples(frame)), cq.FRAME_W * cq.FRAME_H)
        self.assertEqual(len(cq._gray_values(frame)), cq.FRAME_W * cq.FRAME_H)


class MotionCalibrationTests(unittest.TestCase):
    """The shipped renderer's weakest animation must clear the gate, and a
    genuinely static panel must not — otherwise the check proves nothing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.job_dir = Path(self.tmp.name)
        self.takes = _takes(self.job_dir / "takes", len(DIRECTED_SCENES))
        self.episode = _build_episode(DIRECTED_TOPIC, DIRECTED_SCENES, self.takes)

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_renderer_motion_clears_the_calibrated_threshold(self):
        measured = {}
        for index, motion in enumerate(sorted(render.MOTIF_MOTION.values())):
            base = render.plate(index, self.episode["scenes"][0], self.episode)
            frames = [render.animate(base, index, t, motion, 6)
                      for t in (0.05, 0.25, 0.5, 0.75, 0.95)]
            control = cq._static_control_energy(frames)
            energy = cq._scene_motion_energy(frames, cq.ART_BOX)
            measured[motion] = (energy, cq._motion_threshold(control))
            self.assertGreaterEqual(
                energy, cq._motion_threshold(control),
                f"motion '{motion}' measured {energy} below its threshold "
                f"{cq._motion_threshold(control)} — the gate would reject real "
                f"animation: {measured}")

    def test_a_static_panel_does_not_clear_the_threshold(self):
        base = render.plate(0, self.episode["scenes"][0], self.episode)
        frames = [base.copy() for _ in range(3)]
        self.assertEqual(cq._scene_motion_energy(frames, cq.ART_BOX), 0.0)
        self.assertLess(cq._scene_motion_energy(frames, cq.ART_BOX),
                        cq._motion_threshold(cq._static_control_energy(frames)))


# ---------------------------------------------------------------------------
# Artifact contract
# ---------------------------------------------------------------------------

class ArtifactContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.job_dir = Path(self.tmp.name)
        self.takes = _takes(self.job_dir / "takes", len(DIRECTED_SCENES))
        self.episode = _build_episode(DIRECTED_TOPIC, DIRECTED_SCENES, self.takes)

    def tearDown(self):
        self.tmp.cleanup()

    def test_motion_plan_derives_directives_from_scene_text(self):
        plan = cq._motion_plan(self.episode["scenes"])
        self.assertEqual([item["motif_family"] for item in plan],
                         ["water", "water", "sky", "sky", "sky", "water"])
        # the renderer shapes motion by narrative position: establish the
        # opening scene, carry the subject's own motion in between, lift the
        # closing scene into the resolution.
        self.assertEqual([item["motion"] for item in plan],
                         ["orbit", "ripple", "orbit", "orbit", "orbit", "rise"])
        self.assertEqual([item["subject_motion"] for item in plan],
                         ["ripple", "ripple", "orbit", "orbit", "orbit", "ripple"])
        self.assertEqual([item["narrative_role"] for item in plan],
                         ["opening", "subject", "subject", "subject", "subject",
                          "closing"])
        self.assertTrue(all(item["derived_from_scene_text"] for item in plan))
        self.assertTrue(all(item["explanatory"] for item in plan))
        for item in plan:
            self.assertIn(item["motion"], cq.MOTION_SEMANTICS)
            self.assertNotEqual(item["explained_process"], "none")

    def test_motion_plan_marks_generic_fallback_as_not_derived(self):
        generic = _build_episode(DIRECTED_TOPIC, GENERIC_SCENES, self.takes)
        plan = cq._motion_plan(generic["scenes"])
        self.assertTrue(all(item["motif_family"] == "abstract" for item in plan))
        self.assertTrue(all(not item["derived_from_scene_text"] for item in plan))
        # every scene's SUBJECT motion is attention-only pulsing; only the
        # narrative arc (opening/closing) contributes an explanatory movement
        self.assertTrue(all(item["subject_motion"] == "pulse" for item in plan))
        self.assertEqual(sum(item["explanatory"] for item in plan), 2)
        self.assertEqual(sum(not item["explanatory"] for item in plan),
                         len(GENERIC_SCENES) - 2)

    def test_collect_artifacts_reads_the_pipeline_artifact_set(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        _write_job(self.job_dir, self.episode, ctx)
        collected = cq.collect_artifacts(self.job_dir)
        self.assertEqual(collected["episode"]["topic"], DIRECTED_TOPIC)
        self.assertEqual(len(collected["scenes"]), len(DIRECTED_SCENES))
        self.assertEqual(len(collected["qa_scenes"]), len(DIRECTED_SCENES))
        # takes are file paths in the real contract, not duration dicts
        self.assertTrue(all(isinstance(take, str) for take in collected["takes"]))
        self.assertIn("episode.json", collected["artifacts_inspected"])
        self.assertNotIn("film.mp4", collected["artifacts_inspected"])

    def test_collect_artifacts_never_invents_missing_files(self):
        collected = cq.collect_artifacts(self.job_dir / "does-not-exist")
        self.assertEqual(collected["episode"], {})
        self.assertEqual(collected["scenes"], [])
        self.assertEqual(collected["artifacts_inspected"], [])

    def test_missing_film_fails_closed_with_an_explicit_limitation(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        _write_job(self.job_dir, self.episode, ctx)
        with patch.object(cq, "probe_duration", return_value=TAKE_SECONDS):
            report = cq.validate_creative_quality(self.job_dir)
        self.assertEqual(report["status"], "FAILED")
        self.assertTrue(any("film.mp4 is missing" in note
                            for note in report["limitations"]), report["limitations"])
        for name in ("depth", "kinetic_typography", "camera",
                     "informational_motion"):
            self.assertEqual(report["dimensions"][name]["status"], "FAIL",
                             f"{name} must not pass without decoded frames")

    def test_validator_never_writes_into_the_job_directory(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        _write_job(self.job_dir, self.episode, ctx)
        before = {path.name: (path.stat().st_mtime_ns, path.stat().st_size)
                  for path in sorted(self.job_dir.iterdir())}
        with patch.object(cq, "probe_duration", return_value=TAKE_SECONDS):
            cq.validate_creative_quality(self.job_dir)
        after = {path.name: (path.stat().st_mtime_ns, path.stat().st_size)
                 for path in sorted(self.job_dir.iterdir())}
        self.assertEqual(before, after)


# ---------------------------------------------------------------------------
# Pillar routing + episode identity (art direction depends on both)
# ---------------------------------------------------------------------------

class PillarRoutingAndIdentityTests(unittest.TestCase):
    def test_every_configured_pillar_is_reachable_by_topic_routing(self):
        settings = json.loads((ROOT / "config" / "settings.json").read_text())
        pillars = settings["content_pillars"]
        self.assertEqual(pillars,
                         ["science", "history", "space", "psychology",
                          "phenomena", "story"])
        examples = {
            "science": "How Do Sea Turtles Navigate Across Entire Oceans?",
            "history": "How Did the Printing Press Change History?",
            "space": "Why Do Black Holes Bend Starlight in Space?",
            "psychology": "Why Do We Dream?",
            "phenomena": "Why Does the Aurora Appear Over Polar Skies?",
            "story": "The Lighthouse Keeper's Lantern (Folklore)",
        }
        self.assertEqual(sorted(examples), sorted(pillars))
        for pillar, topic in examples.items():
            self.assertEqual(StudioDirector._infer_pillar(topic), pillar,
                             f"topic {topic!r} should route to {pillar}")

    def test_routing_is_not_a_hardcoded_topic_list(self):
        """Unseen topics in the same domain must route the same way."""
        unseen = {
            "psychology": ["Why Do We Forget Names Moments After Meeting Someone?",
                           "How Does Fear Override Rational Decisions?"],
            "technology": ["How Does Encryption Keep Messages Private?",
                           "Why Do Batteries Degrade Over Time?"],
            "phenomena": ["Why Does Lightning Flash Before Thunder Arrives?",
                          "How Does a Mirage Bend Light on Hot Roads?"],
            "history": ["Why Did Ancient Empires Build Monumental Temples?",
                        "How Did the Silk Road Change Civilizations?"],
            "science": ["Why Is the Ocean Saltier Than the Lakes That Feed It?",
                        "How Do Volcanoes Reshape Continental Crust?"],
        }
        for pillar, topics in unseen.items():
            for topic in topics:
                self.assertEqual(StudioDirector._infer_pillar(topic), pillar,
                                 f"{topic!r} should route to {pillar}")

    def test_astronomy_topics_keep_their_own_plate_identity(self):
        pillar = StudioDirector._infer_pillar("Why Is Space Silent?")
        self.assertEqual(pillar, "space")
        self.assertEqual(ep.resolve_identity(pillar, "Why Is Space Silent?"),
                         ("SPACE STUDIES", "COSMOS & ASTRONOMY"))

    def test_identity_is_episode_specific_for_every_pillar(self):
        cases = [
            ("science", "How Do Coral Reefs Survive Warming Seas?",
             ("SCIENCE STUDIES", "OCEANOGRAPHY")),
            ("science", "Why Do Volcanoes Erupt Without Warning?",
             ("SCIENCE STUDIES", "GEOLOGY")),
            ("psychology", "Why Do We Dream?",
             ("PSYCHOLOGY STUDIES", "MIND & BEHAVIOUR")),
            ("technology", "How Do Batteries Store Energy?",
             ("TECHNOLOGY STUDIES", "ENGINEERING")),
            ("history", "Why Did Rome Fall?",
             ("HISTORY STUDIES", "ANCIENT WORLD")),
            ("phenomena", "Why Does the Aurora Glow?",
             ("PHENOMENA STUDIES", "OBSERVED PHENOMENA")),
        ]
        for pillar, topic, expected in cases:
            self.assertEqual(ep.resolve_identity(pillar, topic), expected,
                             f"identity for {topic!r}")

    def test_history_identity_is_specialised_from_the_topic(self):
        """One CIVILIZATION footer for every history episode would fail V2.1
        dimension 8 (episode-specific identity), so history plates are derived
        from the topic's own subject — and the topic is still routed to the
        history pillar even when it never says the word 'history'."""
        cases = [
            ("How Did the Printing Press Spread Knowledge?",
             ("HISTORY STUDIES", "PRINT & KNOWLEDGE")),
            ("Why Was the Rosetta Stone Important?",
             ("HISTORY STUDIES", "PRINT & KNOWLEDGE")),
            ("How Did the Silk Road Shape Empires?",
             ("HISTORY STUDIES", "TRADE & EXCHANGE")),
            ("How Did Money Replace Barter?",
             ("HISTORY STUDIES", "TRADE & EXCHANGE")),
            ("How Did Maps Change Exploration?",
             ("HISTORY STUDIES", "EXPLORATION & CONTACT")),
            ("Why Did the Renaissance Begin in Italy?",
             ("HISTORY STUDIES", "IDEAS & CULTURE")),
            ("Why Did Rome Fall?",
             ("HISTORY STUDIES", "ANCIENT WORLD")),
            ("Why Did the Library of Alexandria Burn?",
             ("HISTORY STUDIES", "PRINT & KNOWLEDGE")),
        ]
        for topic, expected in cases:
            pillar = StudioDirector._infer_pillar(topic)
            self.assertEqual(pillar, "history", f"{topic!r} should be history")
            self.assertEqual(ep.resolve_identity(pillar, topic), expected,
                             f"identity for {topic!r}")

    def test_history_specialisation_never_steals_other_pillars(self):
        """The broadened history vocabulary must not capture science or
        technology topics that merely mention a shared word."""
        for topic, expected in [
            ("How Do Sea Turtles Navigate Across Entire Oceans?", "science"),
            ("How Does a Code Library Speed Up Development?", "technology"),
            ("How Does a Steam Engine Work?", "technology"),
            ("Why Do Smartphones Overheat?", "technology"),
            ("Why Do We Dream?", "psychology"),
            ("Why Does Lightning Strike?", "phenomena"),
            ("Why Is the Ocean Salty?", "science"),
        ]:
            pillar = StudioDirector._infer_pillar(topic)
            self.assertEqual(pillar, expected, f"{topic!r} routed to {pillar}")
            series, domain = ep.resolve_identity(pillar, topic)
            self.assertNotEqual(series, "HISTORY STUDIES")
            self.assertTrue(domain)

    def test_unknown_pillar_still_defaults_to_science_labels(self):
        self.assertEqual(ep.resolve_identity("cooking", "T"),
                         ("SCIENCE STUDIES", "NATURAL SCIENCE"))
        self.assertEqual(ep.resolve_identity("space", "Why Is Space Silent?"),
                         ("SPACE STUDIES", "COSMOS & ASTRONOMY"))

    def test_built_episode_carries_the_resolved_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            takes = _takes(tmp / "takes", 2)
            episode = ep.build_episode(
                topic="Why Do We Dream?", pillar="psychology",
                research_note="note", script_title="title", takes=takes,
                source="source", episode_number=4,
                storyboard={"scenes": [
                    {"narration_segment": "Why do we dream? The brain keeps working.",
                     "visual_description": "A sleeping mind replaying the day."},
                    {"narration_segment": "Dreams may sort memory during deep sleep.",
                     "visual_description": "Memory fragments drifting in the dark."},
                ]},
            )
        self.assertEqual(episode["series_label"], "PSYCHOLOGY STUDIES")
        self.assertEqual(episode["footer_label"], "MIND & BEHAVIOUR   /   EPISODE 04")
        self.assertEqual(episode["pillar"], "psychology")


# ---------------------------------------------------------------------------
# The eight dimensions
# ---------------------------------------------------------------------------

class DimensionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.job_dir = Path(self.tmp.name)
        self.takes = _takes(self.job_dir / "takes", len(DIRECTED_SCENES))
        self.episode = _build_episode(DIRECTED_TOPIC, DIRECTED_SCENES, self.takes)
        self.generic = _build_episode(DIRECTED_TOPIC, GENERIC_SCENES, self.takes)
        self.frames = _plate_frames(self.episode)
        self.plan = cq._motion_plan(self.episode["scenes"])
        self.generic_plan = cq._motion_plan(self.generic["scenes"])
        self.ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        self.generic_ctx = _ctx(self.job_dir, self.generic, GENERIC_SCENES, self.takes)
        # Real cuts between different scenes; the flat control band is quiet.
        self.boundaries = [8.4, 12.1, 6.2, 9.8, 11.3]
        self.controls = [0.02] * 5

    def tearDown(self):
        self.tmp.cleanup()

    # --- 1 hook -----------------------------------------------------------
    def test_hook_passes_on_a_question_opening_inside_the_window(self):
        result = cq._check_hook(self.ctx)
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["measurements"]["opens_with_question"])

    def test_hook_fails_on_a_flat_declarative_opening(self):
        flat = [("Ocean water rises into the sky and falls back as rain.",
                 "Ocean waves under a bright sky.")] + DIRECTED_SCENES[1:]
        episode = _build_episode(DIRECTED_TOPIC, flat, self.takes)
        ctx = _ctx(self.job_dir, episode, flat, self.takes)
        result = cq._check_hook(ctx)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("no reason to keep watching" in line
                            for line in result["evidence"]))

    def test_hook_fails_when_the_first_scene_exceeds_the_hook_window(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        ctx["qa_scenes"][0]["duration_seconds"] = 31.0
        result = cq._check_hook(ctx)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("hook arrives too late" in line
                            for line in result["evidence"]))

    def test_hook_fails_without_real_narration(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        ctx["scenes"][0]["narration"] = "Ocean."
        ctx["script"]["narration"] = ""
        result = cq._check_hook(ctx)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("no real narration" in line for line in result["evidence"]))

    # --- 2 continuity -----------------------------------------------------
    def test_continuity_passes_on_the_directed_episode(self):
        result = cq._check_continuity(self.ctx, self.plan)
        self.assertEqual(result["status"], "PASS")
        self.assertGreaterEqual(
            result["measurements"]["subject_scene_ratio"],
            cq.LIMITS["continuity_min_subject_scenes_ratio"])

    def test_continuity_fails_when_scenes_drift_off_subject(self):
        drifting = [
            ("How does ocean water rise into the sky and fall back as rain?",
             "Ocean waves under a bright sky."),
            ("A short detour into medieval coin minting and guild records.",
             "Coins stamped in a workshop."),
            ("The guild ledger lists three shipments of wool and dye.",
             "A ledger page with columns."),
            ("Merchants travelled the same road every spring for a decade.",
             "A road with carts."),
            ("That road later became a railway embankment in the valley.",
             "Rails crossing a valley."),
            ("Railway timetables standardised the clock across the region.",
             "A station clock."),
        ]
        episode = _build_episode(DIRECTED_TOPIC, drifting, self.takes)
        ctx = _ctx(self.job_dir, episode, drifting, self.takes)
        result = cq._check_continuity(ctx, cq._motion_plan(episode["scenes"]))
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("drift away from the episode subject" in line
                            for line in result["evidence"]))

    def test_continuity_fails_without_episode_identity_labels(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        ctx["episode"] = {**ctx["episode"], "series_label": "", "footer_label": ""}
        result = cq._check_continuity(ctx, self.plan)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("identity is missing" in line for line in result["evidence"]))

    # --- 3 camera ---------------------------------------------------------
    def test_camera_passes_with_two_content_driven_motions(self):
        result = cq._check_camera(self.ctx, self.plan, self.frames)
        self.assertEqual(result["status"], "PASS", result["evidence"])
        self.assertEqual(result["measurements"]["distinct_motion_count"], 3)
        self.assertEqual(result["measurements"]["motions"],
                         ["orbit", "ripple", "orbit", "orbit", "orbit", "rise"])
        self.assertEqual(len(result["measurements"]["scenes_with_measured_motion"]),
                         len(DIRECTED_SCENES))

    def test_camera_fails_when_most_scenes_only_pulse_for_attention(self):
        """Generic content: every scene's subject motion is attention-only
        pulsing, so camera work does not follow the story."""
        generic_plan = cq._motion_plan(self.generic["scenes"])
        result = cq._check_camera(self.generic_ctx, generic_plan, self.frames)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("attention-only pulsing" in line
                            for line in result["evidence"]))
        self.assertGreater(result["measurements"]["pulse_ratio"],
                           cq.LIMITS["camera_max_pulse_ratio"])

    def test_camera_fails_when_a_single_motion_repeats_without_an_arc(self):
        """One identical movement for every scene is arbitrary camera work."""
        flat_plan = [dict(item, motion="drift", subject_motion="drift",
                          narrative_role="subject", explained_process="lateral "
                          "transport of material across the field",
                          explanatory=True)
                     for item in self.plan]
        result = cq._check_camera(self.ctx, flat_plan, self.frames)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("one identical movement" in line
                            for line in result["evidence"]))

    def test_camera_fails_when_the_frames_do_not_move(self):
        static_frames = {n: [frames[0].copy() for _ in frames]
                         for n, frames in self.frames.items()}
        result = cq._check_camera(self.ctx, self.plan, static_frames)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("show measurable movement" in line
                            for line in result["evidence"]))

    # --- 4 depth ----------------------------------------------------------
    def test_depth_passes_on_rendered_plates(self):
        result = cq._check_depth(self.ctx, self.frames)
        self.assertEqual(result["status"], "PASS", result["evidence"])
        self.assertGreater(result["measurements"]["min_unique_colors"],
                           cq.LIMITS["depth_min_panel_colors"])

    def test_depth_fails_on_flat_panels(self):
        flat = {n: [_solid() for _ in frames] for n, frames in self.frames.items()}
        result = cq._check_depth(self.ctx, flat)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("flat fill" in line for line in result["evidence"]))

    def test_depth_fails_without_decoded_frames(self):
        result = cq._check_depth(self.ctx, {})
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("no frames could be decoded" in line
                            for line in result["evidence"]))

    # --- 5 kinetic typography --------------------------------------------
    def test_kinetic_typography_passes_on_layered_concept_text(self):
        result = cq._check_kinetic_typography(self.ctx, self.frames)
        self.assertEqual(result["status"], "PASS", result["evidence"])
        self.assertGreaterEqual(result["measurements"]["advancing_scenes"], 1)

    def test_kinetic_typography_fails_when_text_ignores_the_narration(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        for scene in ctx["scenes"]:
            scene["title"] = "Zebra Quartz"
            scene["tag"] = "Krypton"
        result = cq._check_kinetic_typography(ctx, self.frames)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("decorative captioning" in line for line in result["evidence"]))

    def test_kinetic_typography_fails_without_time_driven_motion(self):
        frozen = {n: [frames[0].copy() for _ in frames]
                  for n, frames in self.frames.items()}
        result = cq._check_kinetic_typography(self.ctx, frozen)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("no time-driven typographic element" in line
                            for line in result["evidence"]))

    # --- 6 narration synchronization -------------------------------------
    def _sync(self, ctx, probe_value=TAKE_SECONDS, boundaries=None,
              controls=None, frames=None):
        with patch.object(cq, "probe_duration", return_value=probe_value):
            return cq._check_sync(
                ctx, frames if frames is not None else self.frames,
                boundaries if boundaries is not None else self.boundaries,
                boundary_controls=controls if controls is not None else self.controls,
            )

    def test_sync_passes_with_the_renderers_designed_breath(self):
        result = self._sync(self.ctx)
        self.assertEqual(result["status"], "PASS", result["evidence"])
        measurements = result["measurements"]
        # rendered scene = take + 8-frame breath + at most one frame of rounding
        for delta in measurements["scene_take_deltas_signed"]:
            self.assertGreater(delta, 0.3)
            self.assertLessEqual(delta, cq.LIMITS["sync_max_scene_delta_seconds"])
        self.assertEqual(measurements["scene_changes_detected"], 5)

    def test_sync_fails_closed_when_takes_cannot_be_measured(self):
        with patch.object(cq, "probe_duration", return_value=None):
            result = cq._check_sync(self.ctx, self.frames, self.boundaries,
                                    boundary_controls=self.controls)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("synchronisation cannot be established" in line
                            for line in result["evidence"]))

    def test_sync_fails_when_a_scene_is_shorter_than_its_narration(self):
        # Rendered 17.04s vs a 19s take -> narration would be cut off.
        result = self._sync(self.ctx, probe_value=19.0)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("spoken audio is truncated" in line
                            for line in result["evidence"]))

    def test_sync_fails_when_visuals_run_far_past_the_narration(self):
        result = self._sync(self.ctx, probe_value=9.0)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("dead air on screen" in line for line in result["evidence"]))

    def test_sync_fails_when_no_cut_is_visible_at_a_narration_boundary(self):
        boundaries = [8.4, 12.1, 0.03, 9.8, 11.3]     # third pair never changes
        result = self._sync(self.ctx, boundaries=boundaries)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("not present at the narration boundaries" in line
                            for line in result["evidence"]))

    def test_sync_accepts_a_quiet_cut_that_still_beats_encoder_noise(self):
        """A cut that changes only typography is small in absolute terms but
        far above the film's own noise floor — it must count as a change."""
        boundaries = [8.4, 12.1, 0.65, 9.8, 11.3]
        result = self._sync(self.ctx, boundaries=boundaries)
        self.assertEqual(result["status"], "PASS", result["evidence"])

    def test_sync_rejects_a_boundary_that_is_only_encoder_noise(self):
        boundaries = [8.4, 12.1, 0.65, 9.8, 11.3]
        controls = [0.02, 0.02, 0.30, 0.02, 0.02]    # noisy film, tiny change
        result = self._sync(self.ctx, boundaries=boundaries, controls=controls)
        self.assertEqual(result["status"], "FAIL")

    def test_sync_fails_on_a_gapped_timeline(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        ctx["qa_scenes"][3]["start_frame"] += 24
        result = self._sync(ctx)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("gaps" in line or "contigu" in line.lower()
                            for line in result["evidence"]))

    def test_sync_fails_when_audio_and_video_durations_diverge(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes,
                   av_delta=0.8)
        result = self._sync(ctx)
        self.assertEqual(result["status"], "FAIL")

    # --- 7 informational motion -------------------------------------------
    def test_informational_motion_passes_when_motion_explains_a_process(self):
        result = cq._check_informational_motion(self.ctx, self.plan, self.frames)
        self.assertEqual(result["status"], "PASS", result["evidence"])
        self.assertEqual(result["measurements"]["explanatory_ratio"], 1.0)

    def test_informational_motion_fails_on_attention_only_pulsing(self):
        result = cq._check_informational_motion(
            self.generic_ctx, self.generic_plan, self.frames)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("attention-only pulsing" in line
                            for line in result["evidence"]))

    def test_informational_motion_fails_when_the_frames_are_static(self):
        static_frames = {n: [frames[0].copy() for _ in frames]
                         for n, frames in self.frames.items()}
        result = cq._check_informational_motion(self.ctx, self.plan, static_frames)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("effectively static" in line for line in result["evidence"]))

    def test_informational_motion_requires_a_majority_of_explanatory_motion(self):
        """Two of six scenes explaining a process is not enough (33% < 60%)."""
        mixed = [
            ("How does ocean water rise into the sky and fall back as rain?",
             "Ocean waves under a bright sky."),
            ("A generic diagram appears while the narration continues.",
             "A simple graphic with moving shapes."),
            ("Another generic diagram follows the first one closely.",
             "A simple graphic with moving shapes."),
            ("A third generic diagram holds the same layout again.",
             "A simple graphic with moving shapes."),
            ("A fourth generic diagram repeats the pattern once more.",
             "A simple graphic with moving shapes."),
            ("Sunlight warms the ocean and vapor rises above the sea surface.",
             "Warm ocean water releasing rising vapor into the air."),
        ]
        episode = _build_episode(DIRECTED_TOPIC, mixed, self.takes)
        plan = cq._motion_plan(episode["scenes"])
        ctx = _ctx(self.job_dir, episode, mixed, self.takes)
        result = cq._check_informational_motion(ctx, plan, self.frames)
        self.assertEqual(result["status"], "FAIL")
        self.assertLess(result["measurements"]["explanatory_ratio"],
                        cq.LIMITS["motion_min_explanatory_ratio"])

    # --- 8 art direction ---------------------------------------------------
    def test_art_direction_passes_on_an_episode_specific_identity(self):
        result = cq._check_art_direction(self.ctx, self.plan)
        self.assertEqual(result["status"], "PASS", result["evidence"])
        self.assertTrue(result["measurements"]["identity_from_topic"])
        self.assertEqual(result["measurements"]["expected_identity"],
                         ["SCIENCE STUDIES", "OCEANOGRAPHY"])
        self.assertEqual(result["measurements"]["abstract_fallback_ratio"], 0.0)

    def test_art_direction_fails_on_a_single_generic_template(self):
        result = cq._check_art_direction(self.generic_ctx, self.generic_plan)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("generic 'abstract' motif" in line
                            for line in result["evidence"]))
        self.assertTrue(any("no content-derived visual family" in line
                            for line in result["evidence"]))
        self.assertEqual(result["measurements"]["abstract_fallback_ratio"], 1.0)

    def test_art_direction_accepts_one_coherent_subject_specific_family(self):
        """A single-domain topic may stay in one family — that is a coherent
        episode identity, not a generic template."""
        ocean_only = [
            ("How does ocean water rise into the sky and fall back as rain?",
             "Ocean waves rolling under a bright sky."),
            ("Sunlight warms the ocean and lifts water vapor from the sea.",
             "Warm ocean water releasing rising vapor."),
            ("The vapor cools above the ocean and gathers into cloud.",
             "Cloud forming above the open ocean."),
            ("Rain falls back into the ocean and the tide carries it out.",
             "Rain striking the ocean surface at the tide line."),
            ("The ocean keeps this water moving through the sea for years.",
             "Currents moving sea water along the coast."),
            ("So the ocean and the sea repeat the same loop endlessly.",
             "The ocean horizon with the sea stretching out."),
        ]
        episode = _build_episode(DIRECTED_TOPIC, ocean_only, self.takes)
        plan = cq._motion_plan(episode["scenes"])
        ctx = _ctx(self.job_dir, episode, ocean_only, self.takes)
        self.assertEqual({item["motif_family"] for item in plan}, {"water"})
        result = cq._check_art_direction(ctx, plan)
        self.assertEqual(result["status"], "PASS", result["evidence"])
        self.assertEqual(result["measurements"]["motif_families"], ["water"])

    def test_art_direction_fails_on_the_default_series_and_footer(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        ctx["episode"] = {
            **ctx["episode"],
            "series_label": "FIELD STUDIES",
            "footer_label": "TERRA MIND   /   FIELD JOURNAL",
        }
        result = cq._check_art_direction(ctx, self.plan)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("generic default" in line for line in result["evidence"]))

    def test_art_direction_fails_when_the_identity_ignores_the_subject(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        ctx["episode"] = {**ctx["episode"], "series_label": "DAILY DIGEST",
                          "footer_label": "GENERAL DESK   /   EPISODE 01"}
        result = cq._check_art_direction(ctx, self.plan)
        self.assertEqual(result["status"], "FAIL")
        self.assertFalse(result["measurements"]["identity_from_topic"])
        self.assertTrue(any("not the identity derived from" in line
                            for line in result["evidence"]))
        self.assertEqual(result["measurements"]["expected_identity"],
                         ["SCIENCE STUDIES", "OCEANOGRAPHY"])

    def test_art_direction_fails_without_a_resolved_pillar(self):
        ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)
        ctx["episode"] = {**ctx["episode"], "pillar": ""}
        ctx["report"] = {**ctx["report"], "pillar": ""}
        result = cq._check_art_direction(ctx, self.plan)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("no content pillar" in line for line in result["evidence"]))


class DirectedEpisodeTests(unittest.TestCase):
    """All eight dimensions evaluated together on the reference episode."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.job_dir = Path(self.tmp.name)
        self.takes = _takes(self.job_dir / "takes", len(DIRECTED_SCENES))
        self.episode = _build_episode(DIRECTED_TOPIC, DIRECTED_SCENES, self.takes)
        self.frames = _plate_frames(self.episode)
        self.plan = cq._motion_plan(self.episode["scenes"])
        self.ctx = _ctx(self.job_dir, self.episode, DIRECTED_SCENES, self.takes)

    def tearDown(self):
        self.tmp.cleanup()

    def test_all_eight_dimensions_pass_on_a_directed_episode(self):
        with patch.object(cq, "probe_duration", return_value=TAKE_SECONDS):
            results = {
                "hook": cq._check_hook(self.ctx),
                "continuity": cq._check_continuity(self.ctx, self.plan),
                "camera": cq._check_camera(self.ctx, self.plan, self.frames),
                "depth": cq._check_depth(self.ctx, self.frames),
                "kinetic_typography": cq._check_kinetic_typography(
                    self.ctx, self.frames),
                "narration_synchronization": cq._check_sync(
                    self.ctx, self.frames, [8.4, 12.1, 6.2, 9.8, 11.3],
                    boundary_controls=[0.02] * 5),
                "informational_motion": cq._check_informational_motion(
                    self.ctx, self.plan, self.frames),
                "art_direction": cq._check_art_direction(self.ctx, self.plan),
            }
        failing = {name: result["evidence"] for name, result in results.items()
                   if result["status"] != "PASS"}
        self.assertEqual(results.keys(), set(cq.DIMENSIONS))
        self.assertEqual(failing, {}, "dimensions that unexpectedly failed")

    def test_every_dimension_carries_evidence_and_provenance(self):
        with patch.object(cq, "probe_duration", return_value=TAKE_SECONDS):
            results = [
                cq._check_hook(self.ctx),
                cq._check_continuity(self.ctx, self.plan),
                cq._check_camera(self.ctx, self.plan, self.frames),
                cq._check_depth(self.ctx, self.frames),
                cq._check_kinetic_typography(self.ctx, self.frames),
                cq._check_sync(self.ctx, self.frames, [8.4] * 5,
                               boundary_controls=[0.02] * 5),
                cq._check_informational_motion(self.ctx, self.plan, self.frames),
                cq._check_art_direction(self.ctx, self.plan),
            ]
        for result in results:
            self.assertEqual(result["dimension"], result["dimension"].strip())
            self.assertIn(result["dimension"], cq.DIMENSIONS)
            self.assertTrue(result["criteria"], "criteria text is required")
            self.assertTrue(result["evidence"], "measurements are required")
            self.assertTrue(result["measurements"], "measurements are required")
            self.assertTrue(result["measured_from"],
                            "every verdict must name the artifact it measured")

    def test_report_shape_is_machine_readable_and_llm_free(self):
        _write_job(self.job_dir, self.episode, self.ctx)
        with patch.object(cq, "probe_duration", return_value=TAKE_SECONDS), \
             patch.object(cq, "sample_frames",
                          side_effect=lambda film, stamps, ffmpeg="ffmpeg":
                          [self.frames[1][0]] * len(stamps)):
            report = cq.validate_creative_quality(self.job_dir)
        self.assertEqual(report["standard"], "TerraMind V2.1")
        self.assertFalse(report["llm_used"])
        self.assertEqual(report["dimensions_total"], 8)
        self.assertEqual(sorted(report["dimensions"]), sorted(cq.DIMENSIONS))
        self.assertEqual(report["thresholds"], cq.LIMITS)
        self.assertEqual(report["topic"], DIRECTED_TOPIC)
        json.dumps(report)                       # must be serialisable


# ---------------------------------------------------------------------------
# Gated: a real H.264/AAC master, decoded and validated end to end
# ---------------------------------------------------------------------------

@unittest.skipUnless(RENDER_TESTS and HAS_FFMPEG,
                     "set TERRAMIND_RENDER_TESTS=1 with ffmpeg/ffprobe installed")
class RealMasterValidationTests(unittest.TestCase):
    """Genuine encode -> decode -> validate. Synthetic sine narration: this is
    validator coverage, not evidence of live production."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        cls.job_dir = root / "job"
        cls.job_dir.mkdir(parents=True)
        cls.takes = _takes(root / "takes", len(DIRECTED_SCENES))
        cls.episode = _build_episode(DIRECTED_TOPIC, DIRECTED_SCENES, cls.takes)
        ctx = _ctx(cls.job_dir, cls.episode, DIRECTED_SCENES, cls.takes)
        _write_job(cls.job_dir, cls.episode, ctx)
        # Real encode: render.build writes film.mp4 + the authoritative qa.json.
        scenes = render.build(cls.job_dir, cls.episode)
        cls.qa = json.loads((cls.job_dir / "qa.json").read_text())
        total = float(cls.qa["probe"]["format"]["duration"])
        report = {
            "status": "VERIFIED_TECHNICAL_DELIVERY",
            "topic": DIRECTED_TOPIC,
            "pillar": "science",
            "duration_seconds": total,
            "resolution": [720, 1280],
            "fps": "24/1",
            "video_codec": "h264",
            "audio_codec": "aac",
            "audio_sync_delta_seconds": 0.0,
            "scene_timing": scenes,
        }
        (cls.job_dir / "production_report.json").write_text(json.dumps(report, indent=2))
        (cls.job_dir / "status.json").write_text(json.dumps({
            "job_id": cls.job_dir.name, "topic": DIRECTED_TOPIC,
            "status": "VERIFIED", "current_stage": None, "artifacts": {},
        }, indent=2))
        cls.report_ctx = report

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_real_master_passes_all_eight_dimensions(self):
        report = cq.validate_creative_quality(self.job_dir)
        failing = {
            name: [line for line in item["evidence"] if "FAIL reason" in line]
            for name, item in report["dimensions"].items()
            if item["status"] != "PASS"
        }
        self.assertEqual(report["status"], "PASSED", failing)
        self.assertEqual(report["dimensions_passed"], 8)
        self.assertEqual(report["mandatory_failures"], [])
        self.assertFalse(report["llm_used"])
        # frames were really decoded from the encoded master
        self.assertEqual(report["frames_sampled"], 3 * len(DIRECTED_SCENES))
        self.assertGreater(len(report["boundary_energies"]), 0)
        self.assertEqual(report["limitations"], [])
        # timing evidence came from ffprobe, not from a declared duration
        sync = report["dimensions"]["narration_synchronization"]["measurements"]
        self.assertEqual(len(sync["take_durations_seconds"]), len(DIRECTED_SCENES))
        for measured in sync["take_durations_seconds"]:
            self.assertAlmostEqual(measured, TAKE_SECONDS, delta=0.05)
        self.assertEqual(report["artifacts_inspected"][:1], ["04_script.json"])
        self.assertIn("film.mp4", report["artifacts_inspected"])

    def test_degraded_visual_direction_fails_the_creative_dimensions(self):
        """Same encoded master, storyboard metadata stripped of subject matter:
        the creative dimensions must fail while the frame-measured ones still
        pass — the two layers are evaluated independently."""
        degraded_dir = self.job_dir.parent / "degraded"
        degraded_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy(self.job_dir / "film.mp4", degraded_dir / "film.mp4")
        shutil.copy(self.job_dir / "qa.json", degraded_dir / "qa.json")
        shutil.copy(self.job_dir / "production_report.json",
                    degraded_dir / "production_report.json")
        shutil.copy(self.job_dir / "status.json", degraded_dir / "status.json")
        generic = _build_episode(DIRECTED_TOPIC, GENERIC_SCENES, self.takes)
        (degraded_dir / "episode.json").write_text(json.dumps(generic, indent=2))
        (degraded_dir / "04_script.json").write_text(json.dumps({
            "narration": " ".join(narration for narration, _ in GENERIC_SCENES),
            "title": "Test Episode", "word_count_in_range": True,
        }, indent=2))

        report = cq.validate_creative_quality(degraded_dir)
        self.assertEqual(report["status"], "FAILED")
        for name in ("continuity", "camera", "informational_motion",
                     "art_direction"):
            self.assertEqual(report["dimensions"][name]["status"], "FAIL",
                             f"{name} must fail on generic visual direction")
        for name in ("depth", "kinetic_typography"):
            self.assertEqual(report["dimensions"][name]["status"], "PASS",
                             f"{name} is measured from frames only")
        for name in report["mandatory_failures"]:
            self.assertTrue(
                any("FAIL reason" in line
                    for line in report["dimensions"][name]["evidence"]),
                f"{name} failed without stating why")

    def test_cli_reports_failure_with_a_nonzero_exit_code(self):
        degraded_dir = self.job_dir.parent / "degraded"
        out_path = self.job_dir.parent / "creative_qa.json"
        code = cq.main([str(degraded_dir), "--out", str(out_path)])
        self.assertEqual(code, 1)
        written = json.loads(out_path.read_text())
        self.assertEqual(written["status"], "FAILED")

    def test_cli_reports_success_with_a_zero_exit_code(self):
        out_path = self.job_dir.parent / "creative_qa_pass.json"
        code = cq.main([str(self.job_dir), "--out", str(out_path)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out_path.read_text())["status"], "PASSED")

    def test_probe_duration_measures_a_real_audio_file(self):
        measured = cq.probe_duration(self.takes[0])
        self.assertIsNotNone(measured)
        self.assertAlmostEqual(measured, TAKE_SECONDS, delta=0.05)
        self.assertIsNone(cq.probe_duration(self.job_dir / "nope.wav"))


class MissingArtifactCliTests(unittest.TestCase):
    def test_cli_fails_closed_on_an_unknown_job_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = cq.main([str(Path(tmp) / "absent")])
        self.assertEqual(code, 1)

    def test_cli_fails_closed_on_an_empty_job_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.json"
            code = cq.main([tmp, "--out", str(out)])
            report = json.loads(out.read_text())
        self.assertEqual(code, 1)
        self.assertEqual(report["status"], "FAILED")
        self.assertEqual(report["dimensions_passed"], 0)
        self.assertTrue(report["limitations"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
