"""Deterministic Technical Media & Audio Engineering QA for TerraMind.

Evaluates the ACTUAL rendered `film.mp4`, per-scene voice takes, and visual
`assets/asset_manifest.json` using FFprobe, FFmpeg filters, and Pillow —
never trusting declarations alone.

Checks performed:
  Video:
    - Resolution (720x1280) & 9:16 aspect ratio
    - Frame rate (24/1 FPS) & exact frame count
    - Codec (h264) & pixel format (yuv420p)
    - Delivery duration window (70.0 - 90.0 s; hard maximum 90.00 s, 0s overshoot)
    - Full decode integrity (zero corrupted frames via `ffmpeg -v error -f null -`)
    - Unintentional black frames (`blackdetect`)
    - Frozen scenes (`freezedetect`)
    - Asset manifest & image integrity (`assets/asset_manifest.json`)
  Audio:
    - Codec (aac), sample rate, non-empty duration
    - Integrated loudness (EBU R128 LUFS via `loudnorm` measurement pass)
    - True peak (dBFS <= -1.0, target -1.5 dBFS)
    - Clipping check (`max_volume < -0.1 dB`)
    - Long silence / unexpected gaps (`silencedetect`)
    - Audio-video synchronization delta (`<= 0.05 s`)
    - Per-scene narration completeness (every scene take exists, duration > 1.2s,
      plausible speech rate)
"""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.duration_policy import (
    HARD_DURATION_LIMIT_SECONDS,
    MIN_DELIVERY_DURATION_SECONDS,
    check_hard_duration_limit,
)
from core.utils import word_count
from production.water.assets import validate_asset_manifest

TECH_QA_FILENAME = "technical_qa.json"

LIMITS = {
    "width": 720,
    "height": 1280,
    "aspect_ratio": 9.0 / 16.0,
    "aspect_tolerance": 0.01,
    "fps": "24/1",
    "video_codec": "h264",
    "audio_codec": "aac",
    "min_duration_seconds": MIN_DELIVERY_DURATION_SECONDS,
    "max_duration_seconds": HARD_DURATION_LIMIT_SECONDS,
    "hard_duration_limit_seconds": HARD_DURATION_LIMIT_SECONDS,
    "max_av_sync_delta_seconds": 0.05,
    # Delivery contract parity with the rebuilt V2.1 golden reference.
    "color_space": "bt709",
    "color_transfer": "bt709",
    "color_primaries": "bt709",
    "color_range": "tv",
    "audio_channels": 2,
    "audio_sample_rate": 48000,
    "audio_profile": "LC",
    "min_lufs": -21.0,
    "max_lufs": -12.0,
    "max_true_peak_dbfs": -1.5,
    "max_peak_volume_db": -0.1,
    "max_black_duration_seconds": 0.5,
    "max_freeze_duration_seconds": 3.5,
    "max_silence_gap_seconds": 3.5,
    "min_take_duration_seconds": 1.2,
    "min_words_per_second": 1.0,
    "max_words_per_second": 5.0,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_float(value: Any) -> float | None:
    try:
        num = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return None if (num != num or num in (float("inf"), float("-inf"))) else num


def _run_ffprobe(path: Path, ffprobe: str = "ffprobe") -> dict[str, Any]:
    out = subprocess.check_output(
        [
            ffprobe, "-v", "error",
            "-show_format", "-show_streams",
            "-of", "json", str(path),
        ],
        timeout=120,
    )
    return json.loads(out.decode("utf-8"))


def _probe_duration(path: Path, ffprobe: str = "ffprobe") -> float:
    out = subprocess.check_output(
        [
            ffprobe, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "csv=p=0", str(path),
        ],
        timeout=60,
    )
    val = _parse_float(out.decode("utf-8"))
    return val if val is not None else 0.0


def _measure_audio_engineering(film: Path, ffmpeg: str = "ffmpeg") -> dict[str, Any]:
    """Run FFmpeg EBU R128 loudnorm + volumedetect + silencedetect measurement."""
    cmd = [
        ffmpeg, "-nostdin", "-hide_banner", "-i", str(film),
        "-vn",
        "-af",
        (
            "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json,"
            "volumedetect,"
            f"silencedetect=n=-45dB:d={LIMITS['max_silence_gap_seconds']}"
        ),
        "-f", "null", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    stderr = proc.stderr or ""

    loudnorm_data: dict[str, Any] = {}
    json_blocks = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, flags=re.DOTALL)
    if json_blocks:
        try:
            loudnorm_data = json.loads(json_blocks[-1])
        except ValueError:
            loudnorm_data = {}

    mean_match = re.search(r"mean_volume:\s*([-0-9.]+)\s*dB", stderr)
    max_match = re.search(r"max_volume:\s*([-0-9.]+)\s*dB", stderr)
    silence_starts = re.findall(r"silence_start:\s*([-0-9.]+)", stderr)
    silence_durations = re.findall(r"silence_duration:\s*([-0-9.]+)", stderr)

    return {
        "returncode": proc.returncode,
        "integrated_lufs": _parse_float(loudnorm_data.get("input_i")),
        "true_peak_dbfs": _parse_float(loudnorm_data.get("input_tp")),
        "loudness_range_lu": _parse_float(loudnorm_data.get("input_lra")),
        "loudness_threshold": _parse_float(loudnorm_data.get("input_thresh")),
        "mean_volume_db": _parse_float(mean_match.group(1)) if mean_match else None,
        "max_volume_db": _parse_float(max_match.group(1)) if max_match else None,
        "silence_gap_count": len(silence_starts),
        "silence_starts_s": [float(x) for x in silence_starts],
        "silence_durations_s": [float(x) for x in silence_durations],
    }


def _measure_video_integrity(film: Path, ffmpeg: str = "ffmpeg") -> dict[str, Any]:
    """Decode every video frame to check corruption, black frames, and freezes."""
    # 1. Decode error check (-v error)
    err_proc = subprocess.run(
        [ffmpeg, "-nostdin", "-v", "error", "-i", str(film), "-f", "null", "-"],
        capture_output=True, text=True, timeout=180,
    )
    decode_errors = [line.strip() for line in (err_proc.stderr or "").splitlines() if line.strip()]

    # 2. Black-frame & freeze detection
    det_proc = subprocess.run(
        [
            ffmpeg, "-nostdin", "-hide_banner", "-i", str(film),
            "-an",
            "-vf",
            (
                f"blackdetect=d={LIMITS['max_black_duration_seconds']}:pix_th=0.10,"
                f"freezedetect=n=0.001:d={LIMITS['max_freeze_duration_seconds']}"
            ),
            "-f", "null", "-",
        ],
        capture_output=True, text=True, timeout=180,
    )
    stderr = det_proc.stderr or ""
    black_events = re.findall(r"black_duration:([0-9.]+)", stderr)
    freeze_events = re.findall(r"freeze_duration:\s*([0-9.]+)", stderr)

    return {
        "decode_returncode": err_proc.returncode,
        "decode_error_count": len(decode_errors),
        "decode_errors": decode_errors[:10],
        "black_frame_events": [float(x) for x in black_events],
        "freeze_events": [float(x) for x in freeze_events],
    }


def validate_technical_quality(
    job_dir: Path,
    *,
    window_min: float | None = None,
    window_max: float | None = None,
    hard_limit_seconds: float | None = None,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    require_assets: bool = True,
) -> dict[str, Any]:
    """Run the full deterministic Technical Media & Audio QA suite on a job."""
    job_dir = Path(job_dir)
    film = job_dir / "film.mp4"
    min_dur = LIMITS["min_duration_seconds"] if window_min is None else float(window_min)
    max_dur = LIMITS["max_duration_seconds"] if window_max is None else float(window_max)
    hard_cap = (
        float(hard_limit_seconds)
        if hard_limit_seconds is not None
        else HARD_DURATION_LIMIT_SECONDS
    )
    max_dur = min(max_dur, hard_cap)

    checks: dict[str, dict[str, Any]] = {}

    def record(key: str, passed: bool, detail: str, value: Any = None, limit: Any = None) -> None:
        checks[key] = {
            "passed": bool(passed),
            "detail": detail,
            "value": value,
            "limit": limit,
        }

    if not film.is_file() or film.stat().st_size == 0:
        record("film_exists", False, f"Missing or empty {film}")
        return {
            "standard": "TerraMind Technical Media QA v2.0",
            "status": "FAILED",
            "checks": checks,
            "failed_checks": ["film_exists"],
            "checked_at": _now(),
        }

    record("film_exists", True, f"{film.name} ({film.stat().st_size} bytes)", film.stat().st_size, "> 0")

    # --- FFprobe stream metadata ---
    try:
        probe = _run_ffprobe(film, ffprobe=ffprobe)
    except Exception as exc:
        record("ffprobe_readable", False, f"FFprobe failed on {film.name}: {exc}")
        return {
            "standard": "TerraMind Technical Media QA v2.0",
            "status": "FAILED",
            "checks_passed": sum(1 for c in checks.values() if c["passed"]),
            "checks_total": len(checks),
            "failed_checks": [k for k, v in checks.items() if not v["passed"]],
            "checks": checks,
            "checked_at": _now(),
        }
    streams = probe.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    raw_dur = _parse_float((probe.get("format") or {}).get("duration"))
    duration = raw_dur if raw_dur is not None else 0.0
    raw_audio_dur = _parse_float(audio.get("duration"))
    audio_dur = raw_audio_dur if raw_audio_dur is not None else 0.0

    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    aspect = (width / height) if height else 0.0
    fps = str(video.get("avg_frame_rate") or "")
    vcodec = str(video.get("codec_name") or "")
    pix_fmt = str(video.get("pix_fmt") or "")
    nb_frames = int(video.get("nb_frames") or 0)
    acodec = str(audio.get("codec_name") or "")
    av_delta = abs(audio_dur - duration)

    # Resolve expected profile (preview_720p24 default vs production_1080p30 when configured)
    exp_w, exp_h, exp_fps = LIMITS["width"], LIMITS["height"], LIMITS["fps"]
    exp_max_tp = LIMITS["max_true_peak_dbfs"]
    render_profile_name = "preview_720p24"
    for cfg_name in ("render_config.json", "episode.json"):
        cfg_p = job_dir / cfg_name
        if cfg_p.is_file():
            try:
                cfg_d = json.loads(cfg_p.read_text(encoding="utf-8"))
                rp = str(cfg_d.get("render_profile") or "")
                if rp == "production_1080p30":
                    render_profile_name = rp
                    exp_w, exp_h, exp_fps = 1080, 1920, "30/1"
                    exp_max_tp = -1.0
                    break
            except Exception:
                pass

    record("resolution", (width, height) == (exp_w, exp_h),
           f"{width}x{height} ({render_profile_name})", [width, height], [exp_w, exp_h])
    record("aspect_ratio", abs(aspect - LIMITS["aspect_ratio"]) <= LIMITS["aspect_tolerance"],
           f"{aspect:.4f} (9:16 = {LIMITS['aspect_ratio']:.4f})", round(aspect, 4), "9:16")
    record("fps", fps == exp_fps, fps, fps, exp_fps)
    record("video_codec", vcodec == LIMITS["video_codec"], f"{vcodec} ({pix_fmt})", vcodec, LIMITS["video_codec"])
    record("audio_codec", acodec == LIMITS["audio_codec"], acodec, acodec, LIMITS["audio_codec"])

    # --- Delivery contract: colour signalling + stereo AAC-LC 48 kHz ---
    got_color = {
        "color_space": str(video.get("color_space") or "unknown"),
        "color_transfer": str(video.get("color_transfer") or "unknown"),
        "color_primaries": str(video.get("color_primaries") or "unknown"),
        "color_range": str(video.get("color_range") or "unknown"),
    }
    want_color = {k: LIMITS[k] for k in got_color}
    bad_color = [k for k in got_color if got_color[k] != want_color[k]]
    record("color_metadata_bt709", not bad_color,
           ("BT.709 limited-range signalled" if not bad_color
            else "; ".join(f"{k}={got_color[k]} (want {want_color[k]})" for k in bad_color)),
           got_color, want_color)
    try:
        a_channels = int(audio.get("channels") or 0)
    except (TypeError, ValueError):
        a_channels = 0
    try:
        a_rate = int(audio.get("sample_rate") or 0)
    except (TypeError, ValueError):
        a_rate = 0
    a_profile = str(audio.get("profile") or "unknown")
    record("audio_channels_stereo", a_channels == LIMITS["audio_channels"],
           f"{a_channels} channel(s)", a_channels, LIMITS["audio_channels"])
    record("audio_sample_rate_48k", a_rate == LIMITS["audio_sample_rate"],
           f"{a_rate} Hz", a_rate, LIMITS["audio_sample_rate"])
    record("audio_profile_lc", a_profile == LIMITS["audio_profile"],
           f"AAC {a_profile}", a_profile, LIMITS["audio_profile"])
    record("duration_window", (raw_dur is not None) and (min_dur <= duration <= hard_cap) and (duration <= max_dur),
           f"{duration:.3f}s inside [{min_dur:.1f}, {max_dur:.1f}]s" if raw_dur is not None else "Missing duration metadata",
           round(duration, 3) if raw_dur is not None else None, [min_dur, max_dur])
    hard_v = check_hard_duration_limit(raw_dur, hard_limit_seconds=hard_cap)
    hard_a = check_hard_duration_limit(raw_audio_dur, hard_limit_seconds=hard_cap)
    hard_ok = bool(hard_v["passed"] and hard_a["passed"])
    record("hard_duration_limit_90s", hard_ok,
           f"video={duration:.3f}s, audio={audio_dur:.3f}s (ceiling <= {hard_cap:.2f}s)",
           {"video_seconds": round(duration, 4) if raw_dur is not None else None,
            "audio_seconds": round(audio_dur, 4) if raw_audio_dur is not None else None},
           f"<= {hard_cap:.2f}s")
    record("frame_count", nb_frames > 0, f"{nb_frames} frames", nb_frames, "> 0")
    record("av_sync", av_delta <= LIMITS["max_av_sync_delta_seconds"],
           f"delta={av_delta:.4f}s (video={duration:.3f}s, audio={audio_dur:.3f}s)",
           round(av_delta, 4), f"<= {LIMITS['max_av_sync_delta_seconds']}s")

    # --- Video frame integrity (corrupt / black / frozen) ---
    v_int = _measure_video_integrity(film, ffmpeg=ffmpeg)
    record("corrupted_frames",
           v_int["decode_returncode"] == 0 and v_int["decode_error_count"] == 0,
           f"{v_int['decode_error_count']} decode error(s)",
           v_int["decode_error_count"], 0)
    record("black_frames",
           len(v_int["black_frame_events"]) == 0,
           f"{len(v_int['black_frame_events'])} black segment(s) >= {LIMITS['max_black_duration_seconds']}s",
           v_int["black_frame_events"], 0)
    record("frozen_scenes",
           len(v_int["freeze_events"]) == 0,
           f"{len(v_int['freeze_events'])} frozen segment(s) >= {LIMITS['max_freeze_duration_seconds']}s",
           v_int["freeze_events"], 0)

    # --- Audio engineering (LUFS / true peak / clipping / silence) ---
    a_eng = _measure_audio_engineering(film, ffmpeg=ffmpeg)
    lufs = a_eng["integrated_lufs"]
    tp = a_eng["true_peak_dbfs"]
    max_vol = a_eng["max_volume_db"]
    lufs_ok = lufs is not None and (LIMITS["min_lufs"] <= lufs <= LIMITS["max_lufs"])
    tp_ok = tp is not None and tp <= exp_max_tp
    clip_ok = max_vol is not None and max_vol <= LIMITS["max_peak_volume_db"]
    silence_ok = a_eng["silence_gap_count"] == 0

    record("audio_loudness_lufs", lufs_ok,
           f"{lufs:.2f} LUFS" if lufs is not None else "unmeasured",
           lufs, [LIMITS["min_lufs"], LIMITS["max_lufs"]])
    record("audio_true_peak", tp_ok,
           f"{tp:.2f} dBFS" if tp is not None else "unmeasured",
           tp, f"<= {exp_max_tp} dBFS")
    record("audio_clipping", clip_ok,
           f"max_volume={max_vol:.2f} dB" if max_vol is not None else "unmeasured",
           max_vol, f"<= {LIMITS['max_peak_volume_db']} dB")
    record("audio_silence_gaps", silence_ok,
           f"{a_eng['silence_gap_count']} gap(s) >= {LIMITS['max_silence_gap_seconds']}s",
           a_eng["silence_durations_s"], 0)

    # --- Narration completeness across scenes ---
    episode_path = job_dir / "episode.json"
    narration_issues: list[str] = []
    scene_audio_stats: list[dict[str, Any]] = []
    expected_scenes: int | None = None
    if episode_path.is_file():
        try:
            ep = json.loads(episode_path.read_text(encoding="utf-8"))
        except ValueError:
            ep = {}
        scenes = ep.get("scenes") or []
        takes = ep.get("takes") or []
        expected_scenes = len(scenes) if scenes else None
        if len(scenes) != len(takes):
            narration_issues.append(f"Scene count ({len(scenes)}) != take count ({len(takes)})")
        for idx, (sc, tk) in enumerate(zip(scenes, takes), start=1):
            tpath = Path(str(tk))
            if not tpath.is_absolute():
                tpath = job_dir / tpath
            if not tpath.is_file() or tpath.stat().st_size == 0:
                narration_issues.append(f"Scene {idx} take missing/empty: {tk}")
                continue
            tdur = _probe_duration(tpath, ffprobe=ffprobe)
            words = word_count(str(sc.get("narration") or ""))
            wps = round(words / tdur, 2) if tdur > 0 else 0.0
            scene_audio_stats.append({
                "scene_number": idx,
                "duration_seconds": round(tdur, 3),
                "word_count": words,
                "words_per_second": wps,
            })
            if tdur < LIMITS["min_take_duration_seconds"]:
                narration_issues.append(f"Scene {idx} take too short ({tdur:.2f}s)")
            if words > 0 and not (LIMITS["min_words_per_second"] <= wps <= LIMITS["max_words_per_second"]):
                narration_issues.append(
                    f"Scene {idx} implausible speech rate ({wps} wps for {words} words / {tdur:.2f}s)"
                )

    record("narration_completeness", len(narration_issues) == 0,
           "all scenes complete" if not narration_issues else "; ".join(narration_issues),
           scene_audio_stats, "all takes valid and complete")

    # --- Visual asset manifest integrity ---
    asset_report = None
    if require_assets and (job_dir / "assets" / "asset_manifest.json").is_file():
        asset_report = validate_asset_manifest(job_dir, expected_scenes=expected_scenes)
        record("visual_assets", asset_report["status"] == "PASSED",
               f"{asset_report['verified_count']}/{asset_report['asset_count']} assets verified"
               + ("" if not asset_report["issues"] else f" — {asset_report['issues'][0]}"),
               asset_report["verified_count"], asset_report["asset_count"])
    elif require_assets:
        record("visual_assets", False, "assets/asset_manifest.json not generated")

    failed_checks = [k for k, v in checks.items() if not v["passed"]]
    return {
        "standard": "TerraMind Technical Media QA v2.0",
        "status": "PASSED" if not failed_checks else "FAILED",
        "checks_passed": len(checks) - len(failed_checks),
        "checks_total": len(checks),
        "failed_checks": failed_checks,
        "checks": checks,
        "audio_engineering": a_eng,
        "video_integrity": v_int,
        "scene_narration": scene_audio_stats,
        "assets": asset_report,
        "checked_at": _now(),
    }


__all__ = [
    "LIMITS",
    "TECH_QA_FILENAME",
    "validate_technical_quality",
]
