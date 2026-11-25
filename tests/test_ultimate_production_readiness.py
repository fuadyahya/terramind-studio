"""Tests for Ultimate Production Readiness (1080p30 profile, strict profile QA, CLI packaging)."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from production.water import technical_qa
from scripts.produce_episode import _build_visual_qa_report


def _mock_probe(w: int, h: int, fps: str, dur: float = 80.0) -> dict:
    return {
        "format": {"duration": f"{dur:.4f}"},
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": w,
                "height": h,
                "avg_frame_rate": fps,
                "nb_frames": str(int(round(dur * int(fps.split("/")[0])))),
                "pix_fmt": "yuv420p",
                "color_space": "bt709",
                "color_transfer": "bt709",
                "color_primaries": "bt709",
                "color_range": "tv",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "profile": "LC",
                "sample_rate": "48000",
                "channels": 2,
                "duration": f"{dur:.4f}",
            },
        ],
    }


def _run_tech_qa_with_profile(tmp_path: Path, profile: str, w: int, h: int, fps: str, lufs: float = -14.1, tp: float = -1.2) -> dict:
    (tmp_path / "film.mp4").write_bytes(b"fake-mp4")
    (tmp_path / "qa.json").write_text(json.dumps({"scenes": []}), encoding="utf-8")
    (tmp_path / "render_config.json").write_text(json.dumps({"render_profile": profile}), encoding="utf-8")
    with patch.object(technical_qa, "_run_ffprobe", return_value=_mock_probe(w, h, fps)), \
         patch.object(technical_qa, "_measure_audio_engineering", return_value={
             "returncode": 0, "integrated_lufs": lufs, "loudness_range_lu": 4.0,
             "true_peak_dbfs": tp, "loudness_threshold": -24.0,
             "mean_volume_db": -15.5, "max_volume_db": tp,
             "silence_gap_count": 0, "silence_starts_s": [], "silence_durations_s": [],
         }), \
         patch.object(technical_qa, "_measure_video_integrity", return_value={
             "decode_returncode": 0, "decode_error_count": 0, "decode_errors": [],
             "black_frame_events": [], "freeze_events": [],
         }):
        return technical_qa.validate_technical_quality(tmp_path, require_assets=False)


def test_production_1080p30_profile_passes_1080p30_and_rejects_720p24(tmp_path: Path) -> None:
    d_ok = tmp_path / "ok"
    d_ok.mkdir()
    rep_ok = _run_tech_qa_with_profile(d_ok, "production_1080p30", 1080, 1920, "30/1", lufs=-14.1, tp=-1.1)
    assert rep_ok["status"] == "PASSED", rep_ok["failed_checks"]

    # Must NEVER silently pass 720p24 when production_1080p30 was declared!
    d_bad = tmp_path / "bad"
    d_bad.mkdir()
    rep_bad = _run_tech_qa_with_profile(d_bad, "production_1080p30", 720, 1280, "24/1", lufs=-14.1, tp=-1.1)
    assert rep_bad["status"] == "FAILED"
    assert "resolution" in rep_bad["failed_checks"]
    assert "fps" in rep_bad["failed_checks"]


def test_visual_qa_report_builder(tmp_path: Path) -> None:
    sqa = {
        "composition_audit": {"passed": True, "distinct_count": 10, "unnecessary_consecutive_repeats": 0},
        "comprehension_audit": {"passed": True, "overly_abstract_segments": [], "abstract_ratio": 0.0},
        "independent_decoded_video_checks": [{"segment_id": "S01_01", "non_blank": True, "decoded_motion_energy": 8.2}],
    }
    cqa = {"status": "PASSED", "creative_qa_4": {"overall_score_out_of_5": 4.6}}
    aqa = {"status": "PASSED"}
    vqa = _build_visual_qa_report(tmp_path, sqa, cqa, aqa)
    assert vqa["status"] == "PASSED"
    assert vqa["decoded_non_blank_all"] is True
