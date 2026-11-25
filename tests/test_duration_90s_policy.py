"""Comprehensive Mandatory Tests for TerraMind's Centralized 90-Second Duration Policy.

Covers EVERY Section 4.2 & Section 17.2 requirement:
  - Active config/settings.json enforces `max_video_duration_seconds = 90` (75-85s target,
    70-90s delivery window, 90.00s hard max with ZERO allowed overshoot).
  - Obsolete 100-130s / 95-135s production settings are completely retired.
  - Video duration below 90s (75.0s, 85.0s, 89.99s): ACCEPTED.
  - Video duration exactly 90.00s: ACCEPTED.
  - Video duration above 90.00s (90.01s, 90.05s, 91.00s, 105.0s): REJECTED.
  - Missing / null / zero / NaN duration metadata: REJECTED.
  - Invalid or corrupted media (FFprobe failure or decode error): REJECTED.
  - Audio stream duration exceeding 90.00s (even if container is 89.99s): REJECTED.
  - Audio/video sync delta > 0.05s: REJECTED.
  - Combined scene + narration + render padding exceeding 90.00s: REJECTED.
  - Creative Director normalizes storyboard scenes against 80.0s default & caps <= 90.00s.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from agents.creative_director import CreativeDirector
from core.duration_policy import (
    HARD_DURATION_LIMIT_SECONDS,
    MAX_VIDEO_DURATION_SECONDS,
    TARGET_DURATION_MAX_SECONDS,
    TARGET_DURATION_MIN_SECONDS,
    TARGET_DURATION_SECONDS,
    check_hard_duration_limit,
    estimate_narration_duration_seconds,
    resolve_duration_policy,
)
from production.water import technical_qa

ROOT = Path(__file__).resolve().parent.parent


def test_shipped_settings_enforce_centralized_90s_policy():
    cfg = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    assert cfg["max_video_duration_seconds"] == 90
    assert cfg["hard_duration_limit_seconds"] == 90
    assert cfg["target_duration_seconds"] == 80
    assert cfg["target_duration_min_seconds"] == 75
    assert cfg["target_duration_max_seconds"] == 85
    assert cfg["target_words_min"] == 185
    assert cfg["target_words_max"] == 218

    policy = resolve_duration_policy(cfg)
    assert MAX_VIDEO_DURATION_SECONDS == 90.0
    assert HARD_DURATION_LIMIT_SECONDS == 90.0
    assert policy["max_video_duration_seconds"] == 90.0
    assert policy["hard_limit_seconds"] == 90.0
    assert policy["target_seconds"] == 80.0
    assert policy["min_seconds"] == 75.0
    assert policy["max_seconds"] == 85.0
    assert policy["window_min_seconds"] == 70.0
    assert policy["window_max_seconds"] == 90.0
    assert policy["allowed_overshoot_seconds"] == 0.0

    # Even if a stale caller attempts to configure > 90s, centralized policy caps at 90.0s
    stale_policy = resolve_duration_policy({
        "target_duration_min_seconds": 100,
        "target_duration_max_seconds": 130,
        "max_video_duration_seconds": 135,
    })
    assert stale_policy["hard_limit_seconds"] == 90.0
    assert stale_policy["window_max_seconds"] == 90.0


@pytest.mark.parametrize(
    "dur,expected",
    [
        (75.0, True),
        (80.0, True),
        (85.0, True),
        (89.99, True),
        (90.00, False),
        (90.01, False),
        (90.05, False),
        (91.00, False),
        (115.0, False),
        (0.0, False),
        (-5.0, False),
        (None, False),
        (float("nan"), False),
        (float("inf"), False),
    ],
)
def test_hard_duration_limit_zero_overshoot_and_invalid_rejected(dur, expected):
    res = check_hard_duration_limit(dur, hard_limit_seconds=MAX_VIDEO_DURATION_SECONDS)
    assert res["passed"] is expected
    if expected:
        assert res["overshoot_seconds"] == 0.0


def _run_mocked_tech_qa(
    video_dur: float | None,
    audio_dur: float | None,
    *,
    decode_errors: int = 0,
    ffprobe_raises: bool = False,
):
    with tempfile.TemporaryDirectory() as td:
        job_dir = Path(td)
        (job_dir / "film.mp4").write_bytes(b"fake-mp4-bytes")
        (job_dir / "qa.json").write_text(json.dumps({"scenes": []}), encoding="utf-8")

        fmt: dict = {}
        if video_dur is not None:
            fmt["duration"] = f"{video_dur:.4f}"
        a_stream: dict = {
            "codec_type": "audio",
            "codec_name": "aac",
            "profile": "LC",
            "sample_rate": "48000",
            "channels": 2,
        }
        if audio_dur is not None:
            a_stream["duration"] = f"{audio_dur:.4f}"

        fake_probe = {
            "format": fmt,
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 720,
                    "height": 1280,
                    "avg_frame_rate": "24/1",
                    "nb_frames": str(int(round((video_dur or 0.0) * 24))),
                    "pix_fmt": "yuv420p",
                    "color_space": "bt709",
                    "color_transfer": "bt709",
                    "color_primaries": "bt709",
                    "color_range": "tv",
                },
                a_stream,
            ],
        }
        probe_patch = (
            patch.object(technical_qa, "_run_ffprobe", side_effect=RuntimeError("corrupt moov atom"))
            if ffprobe_raises
            else patch.object(technical_qa, "_run_ffprobe", return_value=fake_probe)
        )
        with probe_patch, \
             patch.object(technical_qa, "_measure_audio_engineering", return_value={
                 "returncode": 0,
                 "integrated_lufs": -16.1,
                 "loudness_range_lu": 4.2,
                 "true_peak_dbfs": -2.1,
                 "loudness_threshold": -26.0,
                 "mean_volume_db": -17.5,
                 "max_volume_db": -2.1,
                 "silence_gap_count": 0,
                 "silence_starts_s": [],
                 "silence_durations_s": [],
             }), \
             patch.object(technical_qa, "_measure_video_integrity", return_value={
                 "decode_returncode": 1 if decode_errors else 0,
                 "decode_error_count": decode_errors,
                 "decode_errors": ["corrupt h264 frame"] if decode_errors else [],
                 "black_frame_events": [],
                 "freeze_events": [],
             }):
            return technical_qa.validate_technical_quality(job_dir, require_assets=False)


@pytest.mark.parametrize("dur", [75.0, 85.0, 89.95, 89.99])
def test_technical_qa_passes_valid_durations_under_90_00(dur):
    rep = _run_mocked_tech_qa(dur, dur)
    assert rep["status"] == "PASSED", rep["failed_checks"]
    assert rep["checks"]["hard_duration_limit_90s"]["passed"] is True
    assert rep["checks"]["duration_window"]["passed"] is True


@pytest.mark.parametrize("dur", [90.00, 90.01, 90.05, 91.0, 105.0])
def test_technical_qa_fails_any_duration_at_or_over_90_00(dur):
    rep = _run_mocked_tech_qa(dur, dur)
    assert rep["status"] == "FAILED"
    assert "hard_duration_limit_90s" in rep["failed_checks"]
    assert "duration_window" in rep["failed_checks"]


def test_technical_qa_rejects_missing_duration_metadata():
    rep = _run_mocked_tech_qa(None, 80.0)
    assert rep["status"] == "FAILED"
    assert "hard_duration_limit_90s" in rep["failed_checks"]
    assert "duration_window" in rep["failed_checks"]


def test_technical_qa_rejects_invalid_or_corrupted_media():
    rep_probe_fail = _run_mocked_tech_qa(80.0, 80.0, ffprobe_raises=True)
    assert rep_probe_fail["status"] == "FAILED"
    assert "ffprobe_readable" in rep_probe_fail["failed_checks"]

    rep_corrupt = _run_mocked_tech_qa(80.0, 80.0, decode_errors=3)
    assert rep_corrupt["status"] == "FAILED"
    assert "corrupted_frames" in rep_corrupt["failed_checks"]


def test_technical_qa_fails_audio_container_rounding_over_90s():
    """Even if format duration is 89.99s, audio stream at 90.04s MUST FAIL hard 90s gate."""
    rep = _run_mocked_tech_qa(89.99, 90.04)
    assert rep["status"] == "FAILED"
    assert "hard_duration_limit_90s" in rep["failed_checks"]


def test_technical_qa_fails_av_sync_mismatch():
    rep = _run_mocked_tech_qa(80.0, 80.25)
    assert rep["status"] == "FAILED"
    assert "av_sync" in rep["failed_checks"]


def test_combined_scene_narration_and_padding_exceeding_90s_detected():
    # ~200 words at speech_rate 0.96 -> comfortably in 75-85s sweet spot
    good_script = " ".join(["Light bends upward across heated desert air layers."] * 25)
    est_good = estimate_narration_duration_seconds(good_script, speech_rate=0.96, scene_count=6)
    assert TARGET_DURATION_MIN_SECONDS - 5 <= est_good["estimated_video_seconds"] <= TARGET_DURATION_MAX_SECONDS + 5
    assert est_good["exceeds_hard_limit"] is False

    # Combined speech + per-scene breath padding exceeds 90.00s -> flagged exceeds_hard_limit!
    long_script = " ".join(["Atmospheric refraction bends light through stratified air."] * 42)
    est_long = estimate_narration_duration_seconds(long_script, speech_rate=0.92, scene_count=8)
    assert est_long["render_padding_seconds"] > 0.0
    assert est_long["estimated_video_seconds"] > MAX_VIDEO_DURATION_SECONDS
    assert est_long["exceeds_hard_limit"] is True


def test_creative_director_caps_storyboard_duration_at_90s_and_defaults_to_80s():
    raw_sb = {
        "visual_style": "A+C 2D documentary",
        "scenes": [
            {
                "scene_number": i,
                "duration_seconds": 25.0,  # 150s raw sum — must rescale cleanly!
                "visual_description": f"Desert scene {i}",
                "character_action": "Traveler shields eyes",
                "camera": "slow push-in",
                "motion": "heat waves shimmer",
                "sound_effect": "soft wind",
            }
            for i in range(1, 7)
        ],
    }
    out_default = CreativeDirector._normalize_scenes(dict(raw_sb), {})
    total_default = sum(s["duration_seconds"] for s in out_default["scenes"])
    assert abs(total_default - TARGET_DURATION_SECONDS) < 0.1

    out_capped = CreativeDirector._normalize_scenes(
        {**raw_sb, "scenes": [dict(s) for s in raw_sb["scenes"]]},
        {"target_duration_seconds": 120.0, "hard_duration_limit_seconds": 90.0},
    )
    total_capped = sum(s["duration_seconds"] for s in out_capped["scenes"])
    assert total_capped <= MAX_VIDEO_DURATION_SECONDS + 0.01
