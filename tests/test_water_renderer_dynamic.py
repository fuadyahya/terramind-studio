"""Dynamic-mode tests for the generalized Water renderer.

Covers motif classification, deterministic procedural art, plate layout for
generated episodes, and the fail-closed episode/take guards in build().
The full encode-and-verify render runs only when TERRAMIND_RENDER_TESTS=1
and ffmpeg/ffprobe are available (heavy: ~2300 frames).
"""
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from production.water import render  # noqa: E402

RENDER_TESTS = os.environ.get("TERRAMIND_RENDER_TESTS") == "1"
HAS_FFMPEG = bool(shutil.which("ffmpeg")) and bool(shutil.which("ffprobe"))


def _scene(title, subtitle, tag, narration):
    return {"title": title, "subtitle": subtitle, "tag": tag, "narration": narration}


class MotifClassificationTests(unittest.TestCase):
    def test_keyword_families(self):
        cases = {
            "water": _scene("Rain", "drops", "Hydrology", "Water evaporates from the ocean and returns as rain."),
            "sky": _scene("Night sky", "stars", "Astronomy", "Why is the night sky dark? Every star and planet and galaxy is enormously far away in space."),
            "heat": _scene("Fire", "flame", "Thermal", "Heat from lava and flame rises; the volcano erupts hot magma."),
            "earth": _scene("Rocks", "strata", "Geology", "Layers of rock and soil record earthquakes in the earth crust and sediment."),
            "life": _scene("Cells", "nucleus", "Biology", "Every cell of a plant or animal carries DNA; life evolves species by species."),
            "human": _scene("Rome", "columns", "History", "The ancient Roman empire built every city with stone monuments; history of civilization."),
            "air": _scene("Wind", "streamlines", "Weather", "Wind moves air through the atmosphere; every storm and breeze follows pressure."),
            "abstract": _scene("Ideas", "shapes", "Concept", "Consider how sequences of reasoning proceed stepwise toward conclusions."),
        }
        for family, scene in cases.items():
            self.assertEqual(render.classify_motif(scene), family, msg=family)

    def test_psychology_and_technology_topics_get_their_own_families(self):
        """Five content pillars must not all collapse onto 'abstract' art."""
        cases = {
            "mind": _scene("Dreams", "sleep", "Psychology",
                           "Why do we dream? The sleeping brain replays memory "
                           "and emotion from the day."),
            "machine": _scene("Chip", "circuit", "Technology",
                              "A computer algorithm routes data through the "
                              "network and the device battery."),
        }
        for family, scene in cases.items():
            self.assertEqual(render.classify_motif(scene), family, msg=family)

    def test_phenomena_topics_get_content_families_not_the_abstract_fallback(self):
        """Regression: 'Why Does the Aurora Appear?' rendered abstract x5 and
        failed the V2.1 art_direction + informational_motion dimensions
        (abstract fallback share 0.83 > 0.34, explanatory motion 0.50 < 0.6).
        Observed phenomena must reach a content-derived family."""
        cases = {
            "sky": ("Why Does the Aurora Appear?",
                    "Aurora appear, drawn large across the panel."),
            "life": ("Why Do Fireflies Glow?",
                     "Fireflies glow at night in the meadow."),
            "air": ("Why Does Lightning Strike?",
                    "Lightning splits the thunderstorm above the plain."),
            "heat": ("How Does a Mirage Form?",
                     "A mirage shimmers above the hot desert road."),
            "air": ("Why Do We See a Rainbow?",
                    "A rainbow forms by refraction and dispersion in droplets."),
            "heat": ("Why Do Smartphones Overheat?",
                     "Smartphone battery thermal runaway while charging."),
            "machine": ("Why Do Batteries Degrade?",
                        "Electrode degradation inside a lithium battery cell."),
            "human": ("How Does the Printing Press Change History?",
                      "Movable type and manuscript copying in a workshop."),
        }
        for expected, (title, text) in cases.items():
            scene = _scene(title, text, text.split()[0], text)
            self.assertEqual(render.classify_motif(scene), expected,
                             msg=f"{title} -> {expected}")
            self.assertNotEqual(render.classify_motif(scene), "abstract")
            # a content family always maps to a motion that explains something
            self.assertIn(render.MOTIF_MOTION[expected],
                          render.EXPLANATORY_MOTIONS
                          if hasattr(render, "EXPLANATORY_MOTIONS")
                          else {"ripple", "rise", "orbit", "fall", "drift"})

    def test_behaviour_topics_reach_the_mind_family(self):
        """Regression: 'Why Do We Yawn?' rendered abstract x5 and failed the
        V2.1 gate 6/8. Psychology topics are often about a visible act rather
        than the word 'mind', so the family has to cover behaviour vocabulary
        — without stealing words that belong to other subjects."""
        cases = [
            ("mind", "Why Do We Yawn?",
             "Yawning is contagious across a room; mirror neuron systems and "
             "social bonding both appear in the evidence."),
            ("mind", "Why Do We Laugh?",
             "Laughter is a social signal; a laugh spreads faster than a "
             "yawn in a group."),
            ("mind", "Why Do We Blush?",
             "Blushing follows embarrassment; the face warms and a smile "
             "disappears."),
            ("mind", "Why Can't We Sleep at Night?",
             "Circadian rhythm and melatonin decide when sleep arrives; a nap "
             "too late worsens insomnia."),
            ("mind", "Why Do We Cry?",
             "Tears follow emotion; a cry is a signal, not only a reflex."),
            ("mind", "Why Do We Forget Names?",
             "Memory consolidation during sleep explains forgetting a name "
             "moments later."),
        ]
        from production.water.creative_qa import EXPLANATORY_MOTIONS
        for expected, title, text in cases:
            scene = _scene(title, text.split(".")[0], text.split()[0], text)
            self.assertEqual(render.classify_motif(scene), expected,
                             msg=f"{title} -> {expected}")
            self.assertNotEqual(render.classify_motif(scene), "abstract")
            # the family's motion must be one the V2.1 gate counts as
            # explanatory, otherwise the episode fails informational_motion
            self.assertIn(render.MOTIF_MOTION[expected], EXPLANATORY_MOTIONS)

    def test_behaviour_vocabulary_does_not_steal_other_families(self):
        """'cry' is short and 'social' is common: neither may pull an
        encryption, crystal or city topic into the mind family."""
        cases = [
            ("machine", "How Does Encryption Work?",
             "Encryption scrambles data with a key; a cipher and a network "
             "protocol keep a message private."),
            ("earth", "How Do Crystals Form?",
             "A crystal grows from a solution as minerals arrange into a "
             "lattice inside rock."),
            ("human", "How Did the Printing Press Spread Knowledge?",
             "Movable type, a printing press and manuscript copies let books "
             "travel along a trade route."),
            ("water", "Why Is the Ocean Salty?",
             "Rivers carry dissolved minerals from rock and soil into the sea."),
            ("life", "Why Do Fireflies Glow?",
             "Fireflies glow through bioluminescence, a luciferase reaction in "
             "plankton-like chemistry."),
            ("sky", "Why Does the Aurora Appear?",
             "Charged particles from the solar wind excite the ionosphere and "
             "the aurora glows."),
        ]
        for expected, title, text in cases:
            scene = _scene(title, text.split(".")[0], text.split()[0], text)
            self.assertEqual(render.classify_motif(scene), expected,
                             msg=f"{title} -> {expected}")

    def test_no_configured_pillar_topic_collapses_onto_abstract(self):
        """Every pillar of config/settings.json must produce subject-specific
        art for at least its representative topics."""
        from core.utils import load_settings
        pillars = load_settings(ROOT / "config" / "settings.json")[
            "content_pillars"]
        representative = {
            "science": ("How Do Sea Turtles Navigate Oceans?",
                        "Sea turtles navigate the ocean using magnetic cues."),
            "history": ("How Did the Silk Road Shape Empires?",
                        "Caravan crossing the silk road toward the empire."),
            "space": ("How Do Satellites Stay in Orbit?",
                      "Satellites orbit Earth in vacuum above the atmosphere."),
            "technology": ("Why Do Smartphones Overheat?",
                           "Smartphone battery thermal runaway while charging."),
            "psychology": ("Why Do We Dream?",
                           "Dream memory replay during deep sleep."),
            "phenomena": ("Why Does the Aurora Appear?",
                          "Aurora appear, drawn large across the panel."),
            "story": ("The Lighthouse Keeper's Lantern",
                      "Coastal lighthouse lantern guiding ships across ocean waves."),
        }
        for pillar in pillars:
            title, text = representative[pillar]
            scene = _scene(title, text, title.split()[-1].strip("?"), text)
            family = render.classify_motif(scene)
            self.assertNotEqual(family, "abstract", msg=f"{pillar}: {title}")
            self.assertNotEqual(render.MOTIF_MOTION[family], "pulse",
                                msg=f"{pillar}: {title}")

    def test_new_families_draw_deterministic_subject_specific_panels(self):
        for family in ("mind", "machine"):
            scene = _scene("T", "S", family, f"{family} keyword context")
            art, detected = render.motif_art(3, scene)
            self.assertEqual(art.size, render.ART_SIZE)
            again, _ = render.motif_art(3, scene)
            self.assertEqual(art.tobytes(), again.tobytes())
            other, _ = render.motif_art(4, scene)
            self.assertNotEqual(art.tobytes(), other.tobytes())
            # not the generic fallback panel
            fallback, _ = render.motif_art(3, _scene("T", "S", "abstract",
                                                     "abstract keyword context"))
            self.assertNotEqual(art.tobytes(), fallback.tobytes())

    def test_motion_follows_the_narrative_arc(self):
        scenes = [{"title": "Ocean water", "subtitle": "waves",
                   "tag": "Ocean", "narration": "Ocean water rises as vapor."}] * 4
        episode = {"scenes": scenes}
        self.assertEqual(render.motion_for(0, scenes[0], episode),
                         render.OPENING_MOTION)
        self.assertEqual(render.motion_for(3, scenes[3], episode),
                         render.CLOSING_MOTION)
        self.assertEqual(render.motion_for(1, scenes[1], episode),
                         render.MOTIF_MOTION["water"])
        # the fixture path keeps its own per-index motion
        self.assertIsNone(render.motion_for(0, scenes[0], None))
        self.assertEqual(render._motion_for(2, scenes[2], episode),
                         render.motion_for(2, scenes[2], episode))

    def test_every_family_motion_explains_a_process_except_the_fallback(self):
        for family, motion in render.MOTIF_MOTION.items():
            if family == "abstract":
                self.assertEqual(motion, "pulse")
            else:
                self.assertNotEqual(motion, "pulse",
                                    f"{family} must not be attention-only")

    def test_fixture_lists_classify_too(self):
        scene = ["A missing puddle", "Look closer.", "Surface water",
                 "The puddle outside your door has vanished; the water is gone."]
        self.assertEqual(render.classify_motif(scene), "water")


class ProceduralArtTests(unittest.TestCase):
    def test_every_motif_renders_a_panel(self):
        for family in render.MOTIF_DRAW:
            scene = _scene("T", "S", family, f"{family} keyword context")
            art, detected = render.motif_art(0, scene)
            self.assertEqual(art.size, render.ART_SIZE)

    def test_art_is_deterministic(self):
        scene = _scene("Orbit", "planet", "Sky", "A planet in orbit around a distant star, space and gravity.")
        a, _ = render.motif_art(2, scene)
        b, _ = render.motif_art(2, scene)
        self.assertEqual(a.tobytes(), b.tobytes())
        c, _ = render.motif_art(3, scene)  # different scene index varies the art
        self.assertNotEqual(a.tobytes(), c.tobytes())


class DynamicPlateTests(unittest.TestCase):
    def _episode(self):
        return {
            "topic": "Why is the night sky dark?",
            "source": "https://example.org/olbers",
            "series_label": "SPACE STUDIES",
            "footer_label": "ASTRONOMY   /   EPISODE 02",
            "scenes": [],
            "takes": [],
        }

    def test_dynamic_plate_layout(self):
        from PIL import ImageDraw
        recorded = []
        original = ImageDraw.ImageDraw.text

        def spy(draw, xy, text, *a, **k):
            recorded.append(str(text))
            return original(draw, xy, text, *a, **k)

        scene = _scene("The dark sky question", "A very long subtitle that certainly will not fit on one line", "Olbers paradox",
                       "Why is the night sky dark?")
        from unittest.mock import patch
        with patch.object(ImageDraw.ImageDraw, "text", spy):
            image = render.plate(0, scene, self._episode())
        self.assertEqual(image.size, (720, 1280))
        joined = " | ".join(recorded)
        self.assertIn("TERRA MIND   /   FIELD JOURNAL", joined)
        self.assertIn("SPACE STUDIES     FIG. 01", joined)
        self.assertIn("ASTRONOMY   /   EPISODE 02", joined)
        self.assertIn("OLBERS PARADOX", joined)
        # long subtitle is wrapped, never overflowing the frame
        self.assertTrue(any("…" in line for line in recorded))

    def test_scene_tuple_accepts_lists_and_dicts(self):
        self.assertEqual(
            render._scene_tuple(["a", "b", "c", "d"]), ("a", "b", "c", "d"))
        self.assertEqual(
            render._scene_tuple(_scene("a", "b", "c", "d")), ("a", "b", "c", "d"))


class DynamicMotionTests(unittest.TestCase):
    def test_every_motion_kind_produces_a_frame(self):
        from PIL import Image
        base = Image.new("RGB", (720, 1280), render.INK)
        for motion in ("ripple", "rise", "orbit", "fall", "drift", "pulse"):
            frame = render.animate(base, 1, 0.4, motion, total=6)
            self.assertEqual(frame.size, (720, 1280))

    def test_progress_bar_uses_dynamic_scene_total(self):
        from PIL import Image, ImageDraw
        base = Image.new("RGB", (720, 1280), render.INK)
        recorded = []
        original = ImageDraw.ImageDraw.rectangle

        def spy(draw, xy, *a, **k):
            recorded.append(xy)
            return original(draw, xy, *a, **k)

        from unittest.mock import patch
        with patch.object(ImageDraw.ImageDraw, "rectangle", spy):
            render.animate(base, 2, 0.5, "drift", total=6)
        self.assertIn((48, 1154, 48 + 624 * 2.5 / 6, 1158), recorded)


class BuildGuardTests(unittest.TestCase):
    def _episode(self, takes, scenes):
        return {
            "topic": "T", "source": "S", "research": "R",
            "series_label": "TEST", "footer_label": "TEST",
            "scenes": scenes, "takes": takes,
        }

    def test_take_count_mismatch_fails_before_encoding(self):
        scene = _scene("a", "b", "c", "narration")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "take count"):
                render.build(Path(tmp), self._episode([], [scene, scene]))

    def test_missing_take_file_fails_before_encoding(self):
        scene = _scene("a", "b", "c", "narration")
        with tempfile.TemporaryDirectory() as tmp:
            episode = self._episode([Path(tmp) / "x1.wav", Path(tmp) / "x2.wav"],
                                    [scene, scene])
            with self.assertRaisesRegex(ValueError, "missing or empty"):
                render.build(Path(tmp), episode)


def _sine_take(path: Path, seconds: float, freq: int = 220, rate: int = 48000):
    """Pure-python mono 16-bit sine WAV — no external tools needed."""
    n = int(seconds * rate)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        frames = bytearray()
        for k in range(n):
            value = int(12000 * math.sin(2 * math.pi * freq * k / rate))
            frames += struct.pack("<h", value)
        wav.writeframes(bytes(frames))


@unittest.skipUnless(RENDER_TESTS and HAS_FFMPEG,
                     "set TERRAMIND_RENDER_TESTS=1 with ffmpeg/ffprobe installed")
class FullDynamicRenderTests(unittest.TestCase):
    """End-to-end dynamic render: two generated scenes, measured takes, real
    FFmpeg encode, real FFprobe contract verification, real audio audit."""

    def test_dynamic_episode_renders_and_passes_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            scenes = [
                _scene("Why is the night sky dark", "Stars are distant suns",
                       "Olbers paradox",
                       "Why is the night sky dark? Every star is a distant sun."),
                _scene("An expanding universe", "Space itself stretches",
                       "Expansion",
                       "Space keeps expanding, and ancient light stretches thin."),
            ]
            takes = []
            for i, seconds in enumerate((40.0, 40.4)):
                take = tmp / f"take{i+1}.wav"
                _sine_take(take, seconds)
                takes.append(take)
            episode = {
                "topic": "Why is the night sky dark?",
                "source": "https://example.org/olbers",
                "research": "Olbers' paradox; expanding universe.",
                "series_label": "SPACE STUDIES",
                "footer_label": "ASTRONOMY   /   EPISODE 01",
                "scenes": scenes,
                "takes": [str(t) for t in takes],
                "qa_extra": {"llm": "unit-test", "tts": "sine-fixture"},
            }
            dest = tmp / "delivery"
            result = render.build(dest, episode)

            film = dest / "film.mp4"
            qa_path = dest / "qa.json"
            self.assertTrue(film.is_file())
            self.assertTrue(qa_path.is_file())
            self.assertEqual(len(result), 2)

            import json
            qa = json.loads(qa_path.read_text())
            video = [s for s in qa["probe"]["streams"] if s["codec_type"] == "video"][0]
            audio = [s for s in qa["probe"]["streams"] if s["codec_type"] == "audio"][0]
            self.assertEqual(video["codec_name"], "h264")
            self.assertEqual((video["width"], video["height"]), (720, 1280))
            self.assertEqual(video["avg_frame_rate"], "24/1")
            self.assertEqual(audio["codec_name"], "aac")
            duration = float(qa["probe"]["format"]["duration"])
            self.assertTrue(70.0 <= duration <= 90.0, duration)
            self.assertEqual(qa["topic"], "Why is the night sky dark?")
            self.assertEqual(qa["renderer"], render.RENDERER_VERSION)
            self.assertEqual(qa["motifs"], ["sky", "sky"])
            self.assertEqual(qa["production"], {"llm": "unit-test", "tts": "sine-fixture"})
            self.assertEqual(qa["source"], "https://example.org/olbers")
            # silence/volume audit ran on the encoded master
            self.assertTrue(any("mean_volume" in line for line in qa["audio"]))


if __name__ == "__main__":
    unittest.main()
