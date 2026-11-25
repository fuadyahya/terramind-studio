"""Preservation guards: the Water v1.0.0 fixture path must never change.

Pins the bundled fixture assets by SHA-256 (values from the Water v1.0.0
release manifest) and the fixture typography/geometry of the renderer.
"""
import hashlib
import inspect
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

WATER = ROOT / "production" / "water"

# SHA-256 values from TerraMind-Water-v1.0.0 SHA256SUMS (verified on intake).
FIXTURE_HASHES = {
    "story.json": "de962269e36e3e8017d14c8c1be85015a266f1192b83fad619f425fbc4c9bb96",
    "atlas.png": "65a1b12ab9a3baded5a47feca2b7a85a581a96b24150a61f4497ad048a03cc76",
    "cycle.svg": "3673ef8688bb97eac8aec6ada6d35c001b51d0807c8ec9fa1c5fa420ee5c0b16",
    "take1.mp3": "0efafa74a1916152b7b41588286c8c1fa65962ffe117b600fbc61d832614c5a4",
    "take2.mp3": "ae5c416149832106f205d805741354460c38b84ad23d9146d4dfced87375fd33",
    "take3.mp3": "fc5b9e13312e5eb03512d64f8b8dd411b2f1fd0cd709c4944de53c954ae09bc0",
    "take4.mp3": "7ecacb1ff0fa3fdd0cd7f85ecf4b95e8982021cf2c7fd544d361e808032b8c5c",
    "take5.mp3": "e84c11b6691192ed4e3b391abe56b4d698625094fa302bbc8fc000b53273cfc8",
}


class FixtureAssetTests(unittest.TestCase):
    def test_bundled_assets_are_bit_identical_to_release(self):
        for name, digest in FIXTURE_HASHES.items():
            path = WATER / name
            self.assertTrue(path.is_file(), f"missing fixture asset {name}")
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(actual, digest, f"{name} changed from the Water v1.0.0 release")

    def test_build_signature_keeps_fixture_default(self):
        from production.water import render
        sig = inspect.signature(render.build)
        self.assertEqual(list(sig.parameters), ["dest", "episode"])
        self.assertIsNone(sig.parameters["episode"].default)


class FixturePlateTests(unittest.TestCase):
    def _capture_text(self, scene_index):
        from production.water import render
        from PIL import ImageDraw
        recorded = []
        original = ImageDraw.ImageDraw.text

        def spy(self_draw, xy, text, *args, **kwargs):
            recorded.append((tuple(xy), str(text)))
            return original(self_draw, xy, text, *args, **kwargs)

        scene = render.STORY["scenes"][scene_index]
        with patch.object(ImageDraw.ImageDraw, "text", spy):
            image = render.plate(scene_index, scene)
        return image, recorded

    def test_fixture_plate_typography_is_unchanged(self):
        image, texts = self._capture_text(0)
        self.assertEqual(image.size, (720, 1280))
        by_text = {text: xy for xy, text in texts}
        self.assertIn("TERRA MIND   /   FIELD JOURNAL", by_text)
        self.assertEqual(by_text["TERRA MIND   /   FIELD JOURNAL"], (48, 54))
        self.assertIn("WATER STUDIES     FIG. 01", by_text)
        self.assertEqual(by_text["WATER STUDIES     FIG. 01"], (48, 146))
        self.assertIn("A missing puddle", by_text)
        self.assertEqual(by_text["A missing puddle"], (44, 199))
        self.assertIn("SURFACE WATER", by_text)
        self.assertEqual(by_text["SURFACE WATER"], (48, 974))
        self.assertIn("Look closer.", by_text)
        self.assertEqual(by_text["Look closer."], (44, 1022))
        self.assertIn("HYDROLOGY   /   SERIES 01", by_text)
        self.assertEqual(by_text["HYDROLOGY   /   SERIES 01"], (48, 1200))

    def test_fixture_plate_figure_numbers(self):
        for index in (1, 4):
            _, texts = self._capture_text(index)
            joined = " | ".join(text for _, text in texts)
            self.assertIn(f"FIG. 0{index+1}", joined)


class FixtureAnimateTests(unittest.TestCase):
    def test_progress_bar_geometry_unchanged(self):
        from production.water import render
        from PIL import Image, ImageDraw
        base = Image.new("RGB", (720, 1280), render.INK)
        recorded = []
        original = ImageDraw.ImageDraw.rectangle

        def spy(self_draw, xy, *args, **kwargs):
            recorded.append(tuple(tuple(v) if isinstance(v, (list, tuple)) else v for v in xy))
            return original(self_draw, xy, *args, **kwargs)

        with patch.object(ImageDraw.ImageDraw, "rectangle", spy):
            render.animate(base, 4, 0.5)
        self.assertIn((48, 1154, 672, 1158), recorded)
        # fixture progress always spans five scenes: (i+t)/5
        expected = (48, 1154, 48 + 624 * (4 + 0.5) / 5, 1158)
        self.assertIn(expected, recorded)

    def test_fixture_motion_default_matches_scene_index_branches(self):
        from production.water import render
        from PIL import Image
        base = Image.new("RGB", (720, 1280), render.INK)
        # motion=None keeps the original per-index fixture behavior; calling
        # every scene index must produce a 720x1280 frame without error.
        for index in range(5):
            frame = render.animate(base, index, 0.25)
            self.assertEqual(frame.size, (720, 1280))


if __name__ == "__main__":
    unittest.main()
