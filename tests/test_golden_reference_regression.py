"""Golden-reference regression suite anchored to the immutable rebuilt V2.1 master.

Validates:
1. Immutable golden-reference file existence & SHA-256 integrity.
2. Distinction between rebuilt V2.1, original V2.1 reference, and V2 prototype.
3. Manifest metadata agreement with live ffprobe stream inspection.
4. TerraMind delivery contract parity (BT.709 limited-range, stereo AAC-LC 48 kHz)
   and deterministic cache hashing.
5. Follow-the-Bolt visual & motion milestone regression (opening composition,
   camera pullback, bolt separation, slab descent, gravity tension, offshore witness,
   final synthesis, edge density, luminance separation, clean frame margins).
6. Audio integrity, loudness, true peak, and A/V sync on the golden reference.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from production.water import atlas_assets, creative_qa, render, technical_qa

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "config" / "golden_reference_manifest.json"
FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _frame_diff_mean(a: Image.Image, b: Image.Image) -> float:
    ba = a.convert("RGB").resize((180, 320)).tobytes()
    bb = b.convert("RGB").resize((180, 320)).tobytes()
    return sum(abs(x - y) for x, y in zip(ba, bb)) / max(1, len(ba))


class GoldenReferenceRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        cls.ref = cls.manifest["immutable_reference"]
        cls.ref_path = Path(cls.ref["path"])
        cls.pal = render._default_palette()

    def test_01_golden_reference_exists_and_hash_matches(self):
        self.assertTrue(self.ref_path.is_file(), f"Missing golden ref: {self.ref_path}")
        self.assertEqual(_sha256(self.ref_path), self.ref["sha256"])
        self.assertEqual(self.ref_path.stat().st_size, self.ref["size_bytes"])

    def test_02_original_v21_and_v2_prototype_remain_distinct(self):
        hist = self.manifest["distinct_historical_references"]
        orig_v21 = Path(hist["original_v21_reference"]["path"])
        proto_v2 = Path(hist["original_v2_prototype"]["path"])
        self.assertTrue(orig_v21.is_file())
        self.assertTrue(proto_v2.is_file())
        h_rebuilt = self.ref["sha256"]
        h_orig = _sha256(orig_v21)
        h_proto = _sha256(proto_v2)
        self.assertEqual(h_orig, hist["original_v21_reference"]["sha256"])
        self.assertEqual(h_proto, hist["original_v2_prototype"]["sha256"])
        self.assertNotEqual(h_rebuilt, h_orig)
        self.assertNotEqual(h_rebuilt, h_proto)
        self.assertNotEqual(h_orig, h_proto)

    @unittest.skipUnless(FFPROBE, "ffprobe required")
    def test_03_manifest_metadata_matches_live_ffprobe(self):
        probe = technical_qa._run_ffprobe(self.ref_path, ffprobe=FFPROBE)
        v = next(s for s in probe["streams"] if s["codec_type"] == "video")
        a = next(s for s in probe["streams"] if s["codec_type"] == "audio")
        self.assertAlmostEqual(float(probe["format"]["duration"]), self.ref["duration_seconds"], places=3)
        self.assertEqual(int(v["nb_frames"]), self.ref["frame_count"])
        self.assertEqual((int(v["width"]), int(v["height"])), (self.ref["video"]["width"], self.ref["video"]["height"]))
        self.assertEqual(v["avg_frame_rate"], self.ref["video"]["frame_rate"])
        self.assertEqual(v["codec_name"], self.ref["video"]["codec_name"])
        self.assertEqual(v["profile"], self.ref["video"]["profile"])
        self.assertEqual(v["pix_fmt"], self.ref["video"]["pix_fmt"])
        self.assertEqual(v["color_space"], self.ref["video"]["color_space"])
        self.assertEqual(v["color_transfer"], self.ref["video"]["color_transfer"])
        self.assertEqual(v["color_primaries"], self.ref["video"]["color_primaries"])
        self.assertEqual(a["codec_name"], self.ref["audio"]["codec_name"])
        self.assertEqual(a["profile"], self.ref["audio"]["profile"])
        self.assertEqual(int(a["channels"]), self.ref["audio"]["channels"])
        self.assertEqual(int(a["sample_rate"]), self.ref["audio"]["sample_rate"])

    def test_04_delivery_contract_and_deterministic_metadata_parity(self):
        parity = self.manifest["delivery_contract_parity"]
        self.assertEqual(technical_qa.LIMITS["width"], parity["resolution"][0])
        self.assertEqual(technical_qa.LIMITS["height"], parity["resolution"][1])
        self.assertEqual(technical_qa.LIMITS["fps"], parity["fps"])
        self.assertEqual(technical_qa.LIMITS["color_space"], parity["color_space"])
        self.assertEqual(technical_qa.LIMITS["color_transfer"], parity["color_transfer"])
        self.assertEqual(technical_qa.LIMITS["color_primaries"], parity["color_primaries"])
        self.assertEqual(technical_qa.LIMITS["audio_channels"], parity["audio_channels"])
        self.assertEqual(technical_qa.LIMITS["audio_sample_rate"], parity["audio_sample_rate"])
        self.assertEqual(technical_qa.LIMITS["audio_profile"], parity["audio_profile"])
        # Deterministic render cache key check
        sc = {"scene_id": "scene_01", "narration": "Follow the bolt."}
        h1 = render._scene_cache_hash(sc, "pull_back", 192, 9, "ATLAS", "TERRAMIND")
        h2 = render._scene_cache_hash(sc, "pull_back", 192, 9, "ATLAS", "TERRAMIND")
        self.assertEqual(h1, h2)
        self.assertIn("bt709", render.COLOR_TAG_ARGS)

    def test_05_follow_the_bolt_visual_and_motion_milestones(self):
        milestones = self.manifest["follow_the_bolt_motion_milestones"]
        self.assertEqual(len(milestones), 9)
        edge_densities: list[float] = []
        for beat in milestones:
            im0 = Image.new("RGBA", (720, 1280), (7, 19, 36, 255))
            im1 = Image.new("RGBA", (720, 1280), (7, 19, 36, 255))
            ok0 = atlas_assets.draw_bolt_atlas_scene(ImageDraw.Draw(im0), beat, self.pal, 0.12)
            ok1 = atlas_assets.draw_bolt_atlas_scene(ImageDraw.Draw(im1), beat, self.pal, 0.88)
            self.assertTrue(ok0 and ok1, f"Beat {beat} failed to render")
            # Motion milestone: every beat must exhibit measurable visual progression
            diff = _frame_diff_mean(im0, im1)
            self.assertGreater(diff, 0.35, f"Beat {beat} appeared static (diff={diff:.3f})")
            stats = creative_qa._luma_stats(im1.convert("RGB"), creative_qa.ART_BOX)
            edge_densities.append(float(stats["edge_density_percent"]))
        mean_edge = sum(edge_densities) / len(edge_densities)
        self.assertGreaterEqual(mean_edge, 0.90, f"Mean edge density {mean_edge:.3f}% below V2.1 0.90% floor")

    @unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe required")
    def test_06_golden_reference_audio_and_sync_regression(self):
        probe = technical_qa._run_ffprobe(self.ref_path, ffprobe=FFPROBE)
        v = next(s for s in probe["streams"] if s["codec_type"] == "video")
        a = next(s for s in probe["streams"] if s["codec_type"] == "audio")
        self.assertLessEqual(abs(float(v["duration"]) - float(a["duration"])), 0.05)
        a_eng = technical_qa._measure_audio_engineering(self.ref_path, ffmpeg=FFMPEG)
        self.assertEqual(a_eng["returncode"], 0)
        self.assertIsNotNone(a_eng["integrated_lufs"])
        self.assertGreaterEqual(a_eng["integrated_lufs"], -21.0)
        self.assertLessEqual(a_eng["integrated_lufs"], -12.0)
        self.assertLessEqual(a_eng["true_peak_dbfs"], -1.0)


if __name__ == "__main__":
    unittest.main()
