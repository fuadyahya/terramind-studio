"""CPU-Friendly Narration Prosody, Expressiveness & Audio QA Analyzer (Sections 4.4, 10, 11).

Uses Python stdlib (`wave`, `struct`, `math`) + FFmpeg for deterministic, zero-GPU
narration diagnostics on WSL2 CPU hardware:
  - Measures exact duration, RMS loudness, true/sample peak, clipping ratio.
  - Computes active-frame RMS dynamic range (90th vs 20th percentile spread in dB)
    to distinguish expressive storyteller delivery from flat/monotonous TTS.
  - Measures silence ratio, natural pause count, and longest uninterrupted pause gap.
  - Enforces TerraMind's centralized 90.00s hard duration ceiling via `core.duration_policy`.
  - Provides an OPTIONAL lazy-imported `librosa` pitch-variation hook (never required
    at import time so core Python runtime remains light).
  - Defines a clean `TranscriptionAlignmentAdapter` interface with an honest
    `UnavailableWhisperXAdapter` stub (explaining why WhisperX is deferred on 16 GB
    CPU-only WSL2 while keeping future GPU/Colab word-timestamp alignment pluggable).
"""
from __future__ import annotations

import math
import struct
import subprocess
import tempfile
import wave
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from core.duration_policy import MAX_VIDEO_DURATION_SECONDS, check_hard_duration_limit


def _convert_to_mono_pcm_wav(source: Path, dest_wav: Path, *, ffmpeg_path: str = "ffmpeg") -> None:
    cmd = [
        ffmpeg_path, "-v", "error", "-y",
        "-i", str(source),
        "-ac", "1", "-ar", "24000", "-sample_fmt", "s16",
        str(dest_wav),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if res.returncode != 0 or not dest_wav.is_file():
        raise RuntimeError(f"FFmpeg decode failed for {source.name}: {res.stderr.strip()}")


def _read_pcm16_mono(wav_path: Path) -> tuple[int, list[float]]:
    with wave.open(str(wav_path), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)
    if sw != 2 or ch < 1 or sr <= 0:
        raise ValueError(f"Unsupported WAV format (ch={ch}, sampwidth={sw}, sr={sr})")
    total_samples = len(raw) // 2
    vals = struct.unpack(f"<{total_samples}h", raw)
    if ch == 1:
        mono = [v / 32768.0 for v in vals]
    else:
        mono = [
            sum(vals[i + c] for c in range(ch)) / (ch * 32768.0)
            for i in range(0, total_samples - (total_samples % ch), ch)
        ]
    return sr, mono


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = max(0, min(len(sorted_vals) - 1, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def _optional_librosa_pitch_stats(wav_path: Path) -> dict[str, Any]:
    """Lazily run librosa pitch-variation metrics ONLY if librosa is already installed."""
    try:
        import librosa  # type: ignore
        import numpy as np  # type: ignore
    except Exception:
        return {"available": False, "pitch_std_hz": None, "pitch_range_hz": None}

    try:
        y, sr = librosa.load(str(wav_path), sr=22050, mono=True)
        f0 = librosa.yin(y, fmin=70, fmax=420, sr=sr)
        voiced = f0[np.isfinite(f0) & (f0 > 75) & (f0 < 410)]
        if len(voiced) < 5:
            return {"available": True, "pitch_std_hz": 0.0, "pitch_range_hz": 0.0}
        return {
            "available": True,
            "pitch_std_hz": round(float(np.std(voiced)), 2),
            "pitch_range_hz": round(float(np.percentile(voiced, 90) - np.percentile(voiced, 10)), 2),
        }
    except Exception as exc:
        return {"available": True, "error": str(exc), "pitch_std_hz": None, "pitch_range_hz": None}


def analyze_narration_audio(
    audio_path: Path | str,
    *,
    ffmpeg_path: str = "ffmpeg",
    hard_limit_seconds: float = MAX_VIDEO_DURATION_SECONDS,
    silence_threshold_db: float = -42.0,
    min_pause_seconds: float = 0.25,
    include_optional_librosa: bool = False,
) -> dict[str, Any]:
    """Analyze a narration audio file for duration, clipping, pauses, and expressive dynamics."""
    src = Path(audio_path)
    if not src.is_file() or src.stat().st_size == 0:
        return {
            "status": "FAILED",
            "file": str(src),
            "error": "Audio file is missing or empty.",
            "within_duration_limit": False,
        }

    with tempfile.TemporaryDirectory() as tmp:
        work_wav = src
        need_convert = src.suffix.lower() != ".wav"
        if not need_convert:
            try:
                sr, samples = _read_pcm16_mono(src)
            except Exception:
                need_convert = True
        if need_convert:
            work_wav = Path(tmp) / "decoded.wav"
            try:
                _convert_to_mono_pcm_wav(src, work_wav, ffmpeg_path=ffmpeg_path)
                sr, samples = _read_pcm16_mono(work_wav)
            except Exception as exc:
                return {
                    "status": "FAILED",
                    "file": str(src),
                    "error": f"Audio decode error: {exc}",
                    "within_duration_limit": False,
                }

        n = len(samples)
        if n == 0 or sr <= 0:
            return {
                "status": "FAILED",
                "file": str(src),
                "error": "Decoded audio has zero samples.",
                "within_duration_limit": False,
            }

        duration_s = round(n / float(sr), 4)
        dur_check = check_hard_duration_limit(duration_s, hard_limit_seconds=hard_limit_seconds)

        # Peak & clipping analysis
        peak = max(abs(x) for x in samples)
        peak_dbfs = round(20.0 * math.log10(max(peak, 1e-9)), 2)
        clipped_samples = sum(1 for x in samples if abs(x) >= 0.995)
        clipping_ratio = round(clipped_samples / float(n), 6)
        has_clipping = clipping_ratio > 0.001 or peak_dbfs >= -0.1

        # Overall RMS
        mean_sq = sum(x * x for x in samples) / float(n)
        rms_db = round(10.0 * math.log10(max(mean_sq, 1e-12)), 2)

        # 50 ms frame analysis for dynamic range & pause cadence
        frame_len = max(1, int(sr * 0.05))
        frame_step_s = frame_len / float(sr)
        active_frame_dbs: list[float] = []
        silent_frames = 0
        total_frames = 0
        pause_runs_s: list[float] = []
        cur_silent_run = 0

        for start in range(0, n, frame_len):
            chunk = samples[start:start + frame_len]
            if not chunk:
                continue
            total_frames += 1
            f_msq = sum(x * x for x in chunk) / float(len(chunk))
            f_db = 10.0 * math.log10(max(f_msq, 1e-12))
            if f_db < silence_threshold_db:
                silent_frames += 1
                cur_silent_run += 1
            else:
                active_frame_dbs.append(f_db)
                if cur_silent_run > 0:
                    run_s = cur_silent_run * frame_step_s
                    if run_s >= min_pause_seconds:
                        pause_runs_s.append(round(run_s, 3))
                    cur_silent_run = 0

        if cur_silent_run > 0:
            run_s = cur_silent_run * frame_step_s
            if run_s >= min_pause_seconds:
                pause_runs_s.append(round(run_s, 3))

        silence_ratio = round(silent_frames / float(max(1, total_frames)), 4)
        longest_pause_s = max(pause_runs_s) if pause_runs_s else 0.0

        active_sorted = sorted(active_frame_dbs)
        if len(active_sorted) >= 5:
            p20 = _percentile(active_sorted, 20.0)
            p90 = _percentile(active_sorted, 90.0)
            dynamic_range_db = round(max(0.0, p90 - p20), 2)
        else:
            dynamic_range_db = 0.0

        if not active_sorted:
            expressiveness = "SILENT"
        elif dynamic_range_db >= 5.5:
            expressiveness = "EXPRESSIVE"
        elif dynamic_range_db >= 2.5:
            expressiveness = "MODERATE"
        else:
            expressiveness = "FLAT_MONOTONOUS"

        issues: list[str] = []
        if not dur_check["passed"]:
            issues.append(dur_check["reason"])
        if has_clipping:
            issues.append(f"Audio clipping detected (peak={peak_dbfs:.2f} dBFS, ratio={clipping_ratio:.4f}).")
        if silence_ratio >= 0.85:
            issues.append(f"Audio is predominantly silent (silence_ratio={silence_ratio:.2f}).")
        if longest_pause_s > 3.5:
            issues.append(f"Unnatural long silence gap detected ({longest_pause_s:.2f}s > 3.5s).")

        advisories: list[str] = []
        if expressiveness == "FLAT_MONOTONOUS":
            advisories.append(
                f"Low active RMS dynamic range ({dynamic_range_db:.1f} dB); narration may sound flat or monotonous."
            )

        librosa_stats = _optional_librosa_pitch_stats(work_wav) if include_optional_librosa else {"available": False}

        status = "PASSED" if not issues else "FAILED"
        return {
            "status": status,
            "file": src.name,
            "sample_rate": sr,
            "duration_seconds": duration_s,
            "hard_limit_seconds": float(hard_limit_seconds),
            "within_duration_limit": bool(dur_check["passed"]),
            "rms_db": rms_db,
            "peak_dbfs": peak_dbfs,
            "clipping_ratio": clipping_ratio,
            "has_clipping": has_clipping,
            "dynamic_range_db": dynamic_range_db,
            "expressiveness_grade": expressiveness,
            "silence_ratio": silence_ratio,
            "pause_count": len(pause_runs_s),
            "longest_pause_seconds": round(longest_pause_s, 3),
            "issues": issues,
            "advisories": advisories,
            "optional_librosa": librosa_stats,
        }


# ---------------------------------------------------------------------------
# Pluggable Word-Timestamp Alignment Interface (WhisperX deferred on CPU-only WSL2)
# ---------------------------------------------------------------------------


class TranscriptionAlignmentAdapter(ABC):
    """Modular adapter contract for future word-level narration/subtitle alignment."""

    adapter_name: str = "abstract"

    @abstractmethod
    def is_available(self) -> bool:
        """Return True iff local runtime dependencies & hardware meet adapter requirements."""

    @abstractmethod
    def align(self, audio_path: Path | str, transcript: str) -> dict[str, Any]:
        """Return structured word timestamps or an honest UNAVAILABLE diagnostic."""


class UnavailableWhisperXAdapter(TranscriptionAlignmentAdapter):
    """Honest placeholder adapter for WhisperX (deferred on 16 GB CPU-only WSL2)."""

    adapter_name = "whisperx"

    def is_available(self) -> bool:
        return False

    def align(self, audio_path: Path | str, transcript: str) -> dict[str, Any]:
        return {
            "status": "UNAVAILABLE",
            "adapter": self.adapter_name,
            "reason": (
                "WhisperX is deferred on CPU-only WSL2 (no NVIDIA CUDA GPU, ~2-4 GB RAM overhead). "
                "Use deterministic sentence-level scene timing from measured Pocket TTS WAV durations."
            ),
            "words": [],
        }
