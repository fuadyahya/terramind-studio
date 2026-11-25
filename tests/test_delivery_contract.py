"""Delivery contract tests: BT.709 limited-range video + stereo AAC-LC 48 kHz.

Uses the REAL ffmpeg/ffprobe with the same filter/tag constants the renderer
uses (production.water.render), on a 2-second synthetic fixture, so both the
pixel conversion and the metadata signalling are verified - not just tags.
Zero third-party numeric dependencies (pure Python stdlib + PIL).
"""
from __future__ import annotations

import array
import json
import math
import re
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from production.water import render, technical_qa

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
W, H, FPS, SECONDS = 720, 1280, 24, 2


def _bars_frame() -> bytes:
    """Saturated colour bars: the worst case for a wrong colour matrix."""
    cols = [(220, 40, 40), (40, 200, 60), (50, 70, 230), (230, 210, 40), (128, 128, 128)]
    step = H // len(cols)
    chunks: list[bytes] = []
    for i, c in enumerate(cols):
        rows = step if i < len(cols) - 1 else (H - step * (len(cols) - 1))
        chunks.append(bytes(c) * (W * rows))
    return b"".join(chunks)


def _write_mono_wav(path: Path, seconds: float, hz: int = 48000, amp: float = 0.25) -> None:
    n = int(seconds * hz)
    buf = array.array("h")
    two_pi = 2.0 * math.pi
    scale = (amp / 1.5) * 32767.0
    for i in range(n):
        t = i / hz
        val = int(round(scale * (math.sin(two_pi * 220.0 * t) + 0.5 * math.sin(two_pi * 440.0 * t))))
        buf.append(max(-32768, min(32767, val)))
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, hz, 0, "NONE", "not compressed"))
        w.writeframes(buf.tobytes())


def _probe(path: Path) -> dict:
    out = subprocess.check_output(
        [FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])
    return json.loads(out)


def _lufs(path: Path) -> float:
    p = subprocess.run(
        [FFMPEG, "-nostdin", "-hide_banner", "-i", str(path), "-af", "ebur128=peak=true",
         "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?\d+\.\d+)\s+LUFS", p.stderr)
    return float(m[-1])


def _mean_abs_rgb_diff(a: bytes, b: bytes, stride_px: int = 20) -> float:
    step = stride_px * 3
    total = 0
    count = 0
    for y in range(0, H, stride_px):
        row_off = y * W * 3
        for off in range(row_off, row_off + W * 3, step):
            total += abs(a[off] - b[off]) + abs(a[off + 1] - b[off + 1]) + abs(a[off + 2] - b[off + 2])
            count += 3
    return total / max(1, count)


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe required")
class DeliveryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls._tmp.name)
        cls.tmp = tmp
        frame = _bars_frame()
        cls.src_frame = frame

        def chunk(vf_args, tags, name):
            out = tmp / name
            cmd = [FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                   "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0", *vf_args, *tags,
                   "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-g", "1",
                   "-pix_fmt", "yuv420p", "-f", "matroska", str(out)]
            subprocess.run(cmd, input=frame * (FPS * SECONDS), check=True)
            return out

        cls.chunk709 = chunk(["-vf", render.RGB_TO_BT709_VF], render.COLOR_TAG_ARGS, "c709.mkv")
        cls.chunk_legacy = chunk([], [], "clegacy.mkv")

        wav_p = tmp / "master.wav"
        _write_mono_wav(wav_p, SECONDS)
        cls.wav = wav_p

        def final(chunk_path, name, stereo):
            concat = tmp / (name + ".txt")
            concat.write_text(f"file '{chunk_path.as_posix()}'\n")
            out = tmp / name
            af = "alimiter=limit=0.8128:attack=5:release=50:level=false"
            if stereo:
                af += "," + render.STEREO_DELIVERY_PAN
            cmd = [FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0",
                   "-i", str(concat), "-i", str(wav_p),
                   "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"]
            if stereo:
                cmd += [*render.COLOR_TAG_ARGS]
            cmd += ["-r", str(FPS), "-af", af, "-ar", "48000",
                    "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
            subprocess.run(cmd, check=True)
            return out

        cls.film = final(cls.chunk709, "film.mp4", True)
        cls.legacy_film = final(cls.chunk_legacy, "legacy.mp4", False)
        cls.probe = _probe(cls.film)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_video_is_bt709_limited_range_yuv420p_h264_high(self):
        v = next(s for s in self.probe["streams"] if s["codec_type"] == "video")
        self.assertEqual(v["codec_name"], "h264")
        self.assertEqual(v["profile"], "High")
        self.assertEqual(v["pix_fmt"], "yuv420p")
        self.assertEqual((v["color_space"], v["color_transfer"], v["color_primaries"]),
                         ("bt709", "bt709", "bt709"))
        self.assertEqual(v["color_range"], "tv")
        self.assertEqual((v["width"], v["height"]), (720, 1280))
        self.assertEqual(v["avg_frame_rate"], "24/1")
        self.assertEqual(v["r_frame_rate"], "24/1")

    def test_audio_is_stereo_aac_lc_48k(self):
        a = next(s for s in self.probe["streams"] if s["codec_type"] == "audio")
        self.assertEqual((a["codec_name"], a["profile"]), ("aac", "LC"))
        self.assertEqual(int(a["channels"]), 2)
        self.assertEqual(int(a["sample_rate"]), 48000)

    def test_legacy_pipeline_was_untagged_so_the_fix_is_real(self):
        v = next(s for s in _probe(self.legacy_film)["streams"] if s["codec_type"] == "video")
        self.assertNotEqual(v.get("color_space"), "bt709")

    def _decode_back(self, path: Path, matrix: str) -> bytes:
        return subprocess.check_output(
            [FFMPEG, "-nostdin", "-v", "error", "-i", str(path), "-frames:v", "1",
             "-vf", f"scale=in_color_matrix={matrix}:in_range=tv:out_range=pc,format=rgb24",
             "-f", "rawvideo", "-"])

    def test_pixels_round_trip_with_bt709_matrix(self):
        back = self._decode_back(self.film, "bt709")
        err709 = _mean_abs_rgb_diff(back, self.src_frame)
        self.assertLess(err709, 6.0)

    def test_wrong_matrix_would_have_been_visibly_different(self):
        right = _mean_abs_rgb_diff(self._decode_back(self.film, "bt709"), self.src_frame)
        wrong = _mean_abs_rgb_diff(self._decode_back(self.film, "bt601"), self.src_frame)
        self.assertGreater(wrong, right + 2.0)

    def test_legacy_601_pixels_are_not_bt709(self):
        legacy_as_709 = _mean_abs_rgb_diff(self._decode_back(self.legacy_film, "bt709"), self.src_frame)
        fixed_as_709 = _mean_abs_rgb_diff(self._decode_back(self.film, "bt709"), self.src_frame)
        self.assertGreater(legacy_as_709, fixed_as_709 + 2.0)

    def test_dual_mono_has_identical_channels_and_preserves_loudness(self):
        mono_ref = self.tmp / "mono_ref.m4a"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(self.wav),
                        "-af", "alimiter=limit=0.8128:attack=5:release=50:level=false",
                        "-ar", "48000", "-c:a", "aac", "-b:a", "128k", str(mono_ref)], check=True)
        self.assertAlmostEqual(_lufs(self.film), _lufs(mono_ref), delta=0.35)
        raw = subprocess.check_output(
            [FFMPEG, "-nostdin", "-v", "error", "-i", str(self.film), "-vn", "-f", "s16le",
             "-ac", "2", "-ar", "48000", "-"])
        samples = array.array("h")
        samples.frombytes(raw)
        # Pearson correlation between L and R channels (identical dual-mono -> ~1.0)
        n_pairs = len(samples) // 2
        dot = sum(samples[2 * i] * samples[2 * i + 1] for i in range(0, n_pairs, 4))
        nl = math.sqrt(sum(samples[2 * i] ** 2 for i in range(0, n_pairs, 4)))
        nr = math.sqrt(sum(samples[2 * i + 1] ** 2 for i in range(0, n_pairs, 4)))
        corr = dot / max(1.0, nl * nr)
        self.assertGreater(corr, 0.9999)

    def test_av_sync_preserved(self):
        v = next(s for s in self.probe["streams"] if s["codec_type"] == "video")
        a = next(s for s in self.probe["streams"] if s["codec_type"] == "audio")
        self.assertLessEqual(abs(float(a["duration"]) - float(v["duration"])), 0.05)

    def _qa(self, probe, **overrides):
        job = self.tmp / "qa_job"
        job.mkdir(exist_ok=True)
        (job / "film.mp4").write_bytes(b"fake")
        (job / "qa.json").write_text(json.dumps({"scenes": []}))
        p = json.loads(json.dumps(probe))
        for s in p["streams"]:
            if s["codec_type"] == "audio":
                s.update(overrides.get("audio", {}))
            else:
                s.update(overrides.get("video", {}))
        eng = {"returncode": 0, "integrated_lufs": -16.1, "loudness_range_lu": 3.0,
               "true_peak_dbfs": -2.0, "loudness_threshold": -26.0, "mean_volume_db": -17.0,
               "max_volume_db": -2.0, "silence_gap_count": 0, "silence_starts_s": [],
               "silence_durations_s": []}
        vid = {"decode_returncode": 0, "decode_error_count": 0, "decode_errors": [],
               "black_frame_events": [], "freeze_events": []}
        from core.duration_policy import TARGET_DURATION_SECONDS
        dur_s = float(TARGET_DURATION_SECONDS)
        p["format"]["duration"] = f"{dur_s:.1f}"
        for s in p["streams"]:
            s["duration"] = f"{dur_s:.1f}"
            if s["codec_type"] == "video":
                s["nb_frames"] = str(int(round(dur_s * 24)))
        with patch.object(technical_qa, "_run_ffprobe", return_value=p), \
             patch.object(technical_qa, "_measure_audio_engineering", return_value=eng), \
             patch.object(technical_qa, "_measure_video_integrity", return_value=vid):
            return technical_qa.validate_technical_quality(job, require_assets=False)

    def test_technical_qa_accepts_compliant_delivery(self):
        rep = self._qa(self.probe)
        for key in ("color_metadata_bt709", "audio_channels_stereo",
                    "audio_sample_rate_48k", "audio_profile_lc"):
            self.assertTrue(rep["checks"][key]["passed"], rep["checks"][key])
        self.assertEqual(rep["status"], "PASSED", rep["failed_checks"])

    def test_technical_qa_rejects_untagged_video(self):
        rep = self._qa(self.probe, video={"color_space": "unknown", "color_primaries": "unknown"})
        self.assertIn("color_metadata_bt709", rep["failed_checks"])
        self.assertEqual(rep["status"], "FAILED")

    def test_technical_qa_rejects_mono(self):
        rep = self._qa(self.probe, audio={"channels": 1})
        self.assertIn("audio_channels_stereo", rep["failed_checks"])

    def test_technical_qa_rejects_wrong_sample_rate_and_profile(self):
        rep = self._qa(self.probe, audio={"sample_rate": "44100", "profile": "HE-AAC"})
        self.assertIn("audio_sample_rate_48k", rep["failed_checks"])
        self.assertIn("audio_profile_lc", rep["failed_checks"])

    def test_technical_qa_rejects_limited_range_mismatch(self):
        rep = self._qa(self.probe, video={"color_range": "pc"})
        self.assertIn("color_metadata_bt709", rep["failed_checks"])


if __name__ == "__main__":
    unittest.main()
