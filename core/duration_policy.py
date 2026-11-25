"""Centralized 60–90 second inclusive duration policy and calibrated estimator for TerraMind.

Authoritative global policy (single source of truth across config, agents, storyboard,
TTS, renderer, Technical QA, Creative QA, Publishing, UI):
  - Minimum duration:       60.00 s (inclusive: 60.0 s ACCEPT, 59.0 s REJECT)
  - Ideal target duration:  80.0 s  (sweet spot: 75.0 - 85.0 s)
  - Hard maximum duration:  90.00 s (inclusive: 90.0 s ACCEPT, 90.01 s / 91.0 s REJECT)
  - Target spoken words:    185 - 218 words (~2.35-2.78 words/sec at speech_rate 0.92 + ~2.12s render padding)
  - Any final video shorter than 60.00 s or longer than 90.00 s, or missing valid positive
    duration metadata, MUST FAIL Technical QA and is blocked from publication dispatch.
  - The obsolete 100-130s / 95-135s production specification is completely retired.
"""
from __future__ import annotations

import math
import re
from typing import Any

MAX_VIDEO_DURATION_SECONDS: float = 90.0
HARD_DURATION_LIMIT_SECONDS: float = MAX_VIDEO_DURATION_SECONDS
TARGET_DURATION_SECONDS: float = 80.0
TARGET_DURATION_MIN_SECONDS: float = 75.0
TARGET_DURATION_MAX_SECONDS: float = 85.0
MIN_DELIVERY_DURATION_SECONDS: float = 60.0
ALLOWED_OVERSHOOT_SECONDS: float = 0.0
DEFAULT_DURATION_TOLERANCE_SECONDS: float = 15.0

TARGET_WORDS_MIN: int = 185
TARGET_WORDS_MAX: int = 218
DEFAULT_SPEECH_RATE: float = 0.92
BASE_POCKET_TTS_WPS: float = 3.02  # Empirically measured on live Pocket TTS 'alba' voice


def resolve_duration_policy(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve active duration targets and hard 90.0s ceiling from settings.

    Reads `max_video_duration_seconds` (preferred) or `hard_duration_limit_seconds`
    and never allows the active production ceiling to exceed MAX_VIDEO_DURATION_SECONDS (90.0s)
    unless an explicit lower cap is requested.
    """
    cfg = settings if isinstance(settings, dict) else {}
    audio = cfg.get("audio") if isinstance(cfg.get("audio"), dict) else {}

    tol_raw = audio.get("duration_tolerance_seconds")
    tol = float(tol_raw) if tol_raw is not None else DEFAULT_DURATION_TOLERANCE_SECONDS
    tol = max(0.0, tol)

    explicit_min = cfg.get("target_duration_min_seconds")
    explicit_max = cfg.get("target_duration_max_seconds")
    explicit_target = cfg.get("target_duration_seconds")
    explicit_hard = (
        cfg.get("max_video_duration_seconds")
        if cfg.get("max_video_duration_seconds") is not None
        else cfg.get("hard_duration_limit_seconds")
    )

    min_s = float(explicit_min) if explicit_min is not None else TARGET_DURATION_MIN_SECONDS
    max_s = float(explicit_max) if explicit_max is not None else TARGET_DURATION_MAX_SECONDS
    if explicit_target is not None:
        target_s = float(explicit_target)
    else:
        target_s = round((min_s + max_s) / 2.0, 2)

    if explicit_hard is not None:
        hard_limit = min(float(explicit_hard), MAX_VIDEO_DURATION_SECONDS)
    else:
        hard_limit = MAX_VIDEO_DURATION_SECONDS
    if hard_limit <= 0:
        hard_limit = MAX_VIDEO_DURATION_SECONDS

    # Ensure target range never exceeds hard ceiling
    max_s = min(max_s, hard_limit)
    min_s = min(min_s, max_s)
    target_s = min(max(target_s, min_s), max_s)

    window_min = max(MIN_DELIVERY_DURATION_SECONDS, min_s - tol)
    window_max = min(hard_limit, max_s + tol)

    words_min = int(cfg.get("target_words_min") or TARGET_WORDS_MIN)
    words_max = int(cfg.get("target_words_max") or TARGET_WORDS_MAX)
    if words_max < words_min:
        words_max = words_min

    return {
        "target_seconds": round(target_s, 2),
        "min_seconds": round(min_s, 2),
        "max_seconds": round(max_s, 2),
        "max_video_duration_seconds": round(hard_limit, 2),
        "hard_limit_seconds": round(hard_limit, 2),
        "allowed_overshoot_seconds": ALLOWED_OVERSHOOT_SECONDS,
        "tolerance_seconds": round(tol, 2),
        "window_min_seconds": round(window_min, 2),
        "window_max_seconds": round(window_max, 2),
        "words_min": words_min,
        "words_max": words_max,
    }


def estimate_narration_duration_seconds(
    text: str,
    *,
    speech_rate: float = DEFAULT_SPEECH_RATE,
    scene_count: int = 6,
    fps: int = 24,
    base_wps: float = BASE_POCKET_TTS_WPS,
    hard_limit_seconds: float = HARD_DURATION_LIMIT_SECONDS,
) -> dict[str, Any]:
    """Estimate spoken TTS + rendered video duration before audio synthesis.

    Accounts for word count, long technical words, numerical expressions,
    sentence/clause pauses, speech_rate scaling, and the renderer's exact
    per-scene frame padding (`ceil(d * fps) + 8` frames per scene).
    """
    cleaned = str(text or "").strip()
    words = re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", cleaned)
    wc = len(words)

    if wc == 0:
        return {
            "word_count": 0,
            "estimated_speech_seconds": 0.0,
            "render_padding_seconds": 0.0,
            "estimated_video_seconds": 0.0,
            "speech_rate": round(float(speech_rate), 3),
            "fits_target_window": False,
            "exceeds_hard_limit": False,
            "hard_limit_seconds": round(float(hard_limit_seconds), 2),
        }

    rate = max(0.5, min(2.0, float(speech_rate or DEFAULT_SPEECH_RATE)))
    effective_wps = max(1.0, float(base_wps) * rate)

    # Extra articulation time for multi-syllable technical words and numbers
    long_words = sum(1 for w in words if len(w) >= 10)
    numeric_tokens = sum(1 for w in words if any(ch.isdigit() for ch in w))
    sentence_breaks = len(re.findall(r"[.!?]+(?:\s|$)", cleaned))
    clause_breaks = len(re.findall(r"[,;:—–](?:\s|$)", cleaned))

    base_speech_s = wc / effective_wps
    articulation_s = (long_words * 0.10 + numeric_tokens * 0.14) / rate
    pause_s = (sentence_breaks * 0.18 + clause_breaks * 0.07) / rate

    estimated_speech_s = round(base_speech_s + articulation_s + pause_s, 2)
    # Renderer pads each scene by 8 frames + up to ~0.5 frame ceiling rounding
    sc = max(1, int(scene_count or 1))
    padding_s = round((sc * 8.5) / max(1, int(fps or 24)), 2)
    estimated_video_s = round(estimated_speech_s + padding_s, 2)

    return {
        "word_count": wc,
        "estimated_speech_seconds": estimated_speech_s,
        "render_padding_seconds": padding_s,
        "estimated_video_seconds": estimated_video_s,
        "speech_rate": round(rate, 3),
        "fits_target_window": TARGET_DURATION_MIN_SECONDS <= estimated_video_s <= TARGET_DURATION_MAX_SECONDS,
        "exceeds_hard_limit": estimated_video_s >= float(hard_limit_seconds),
        "hard_limit_seconds": round(float(hard_limit_seconds), 2),
    }


def check_duration_window(
    duration_seconds: float | None,
    *,
    min_seconds: float = MIN_DELIVERY_DURATION_SECONDS,
    max_seconds: float = MAX_VIDEO_DURATION_SECONDS,
) -> dict[str, Any]:
    """Inclusive 60–90s duration window check (59s REJECT, 60s ACCEPT, 90s ACCEPT, 91s REJECT)."""
    lo = float(min_seconds)
    hi = float(max_seconds)
    try:
        dur = float(duration_seconds) if duration_seconds is not None else float("nan")
    except (TypeError, ValueError):
        dur = float("nan")
    if not math.isfinite(dur) or dur <= 0.0:
        return {
            "passed": False,
            "duration_seconds": None,
            "min_seconds": round(lo, 2),
            "max_seconds": round(hi, 2),
            "reason": "Duration metadata is missing, zero, or non-finite.",
        }
    passed = lo <= dur <= hi
    if dur < lo:
        reason = f"DURATION BELOW MINIMUM: {dur:.2f}s < {lo:.2f}s (must be >= {lo:.2f}s)."
    elif dur > hi:
        reason = f"DURATION ABOVE MAXIMUM: {dur:.2f}s > {hi:.2f}s (must be <= {hi:.2f}s)."
    else:
        reason = f"Duration {dur:.2f}s is within the inclusive [{lo:.2f}s, {hi:.2f}s] window."
    return {
        "passed": passed,
        "duration_seconds": round(dur, 4),
        "min_seconds": round(lo, 2),
        "max_seconds": round(hi, 2),
        "reason": reason,
    }


def check_hard_duration_limit(
    duration_seconds: float | None,
    *,
    hard_limit_seconds: float = MAX_VIDEO_DURATION_SECONDS,
) -> dict[str, Any]:
    """Inclusive upper-bound duration check (90.00s ACCEPT; > 90.00s REJECT)."""
    limit = float(hard_limit_seconds)
    try:
        dur = float(duration_seconds) if duration_seconds is not None else float("nan")
    except (TypeError, ValueError):
        dur = float("nan")
    if not math.isfinite(dur) or dur <= 0.0:
        return {
            "passed": False,
            "duration_seconds": None,
            "hard_limit_seconds": round(limit, 2),
            "overshoot_seconds": None,
            "reason": "Duration metadata is missing, zero, or non-finite.",
        }
    overshoot = round(max(0.0, dur - limit), 4)
    passed = dur <= limit
    reason = (
        f"Duration {dur:.2f}s is within the {limit:.2f}s ceiling."
        if passed
        else (
            f"HARD LIMIT VIOLATION: duration {dur:.2f}s exceeds {limit:.2f}s ceiling "
            f"(overshoot {overshoot:.2f}s; must be <= {limit:.2f}s)."
        )
    )
    return {
        "passed": passed,
        "duration_seconds": round(dur, 4),
        "hard_limit_seconds": round(limit, 2),
        "overshoot_seconds": overshoot,
        "reason": reason,
    }
