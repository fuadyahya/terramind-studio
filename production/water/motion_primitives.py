"""Unified Deterministic Motion Primitives, Style Presets & Craft Audit for Water 4.0.

Single source of truth for all easing curves, damped spring physics, stagger timing,
timeline segments, brand-anchored motion style presets, and advisory motion-craft auditing
across `render.py`, `cinematic_2d.py`, `asset_library.py`, `camera_engine.py`,
`transition_engine.py`, `scientific_visuals.py`, `kinetic_text.py`, and `creative_qa.py`.

100% pure Python stdlib (zero Node.js, GPU, or heavyweight dependencies).
"""
from __future__ import annotations

import math
from typing import Any, Callable


def clamp01(t: float) -> float:
    return 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else float(t))


def lerp(a: float, b: float, u: float) -> float:
    return float(a) + (float(b) - float(a)) * float(u)


# ---------------------------------------------------------------------------
# Deterministic Easing & Physics Curves (0.0 -> 1.0)
# ---------------------------------------------------------------------------


def ease_in_out_cubic(t: float) -> float:
    """Smooth cubic S-curve (classic smoothstep)."""
    x = clamp01(t)
    return x * x * (3.0 - 2.0 * x)


def ease_out_cubic(t: float) -> float:
    x = clamp01(t)
    return 1.0 - (1.0 - x) ** 3


def ease_in_out_quart(t: float) -> float:
    x = clamp01(t)
    if x < 0.5:
        return 8.0 * (x ** 4)
    return 1.0 - ((-2.0 * x + 2.0) ** 4) / 2.0


def ease_out_expo(t: float) -> float:
    x = clamp01(t)
    return 1.0 if x >= 0.999 else 1.0 - (2.0 ** (-10.0 * x))


def ease_power3_in(t: float) -> float:
    """Accelerating exit / zoom-through curve."""
    x = clamp01(t)
    return x * x * x


def ease_out_back(t: float, *, overshoot: float = 1.4) -> float:
    x = clamp01(t)
    c1 = float(overshoot)
    c3 = c1 + 1.0
    return 1.0 + c3 * ((x - 1.0) ** 3) + c1 * ((x - 1.0) ** 2)


def spring_overshoot(t: float, *, damping: float = 0.68, frequency: float = 2.2) -> float:
    """Critically/under-damped spring settling cleanly at 1.0 with tactile overshoot."""
    x = clamp01(t)
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    decay = math.exp(-6.0 * damping * x)
    osc = math.cos(2.0 * math.pi * frequency * x)
    val = 1.0 - decay * osc
    # Smooth end-cap blend so x==1.0 reaches 1.0 continuously without snap
    if x > 0.85:
        blend = (x - 0.85) / 0.15
        val = val * (1.0 - blend) + 1.0 * blend
    return round(val, 6)


def spring_damped(t: float, *, damping: float = 0.78, freq: float = 9.0) -> float:
    """Closed-form damped harmonic oscillator for crisp scientific diagram arrival."""
    x = clamp01(t)
    if x <= 0.0:
        return 0.0
    if x >= 0.999:
        return 1.0
    decay = math.exp(-damping * freq * x)
    rt = math.sqrt(max(0.01, 1.0 - damping * damping))
    w = freq * rt
    return 1.0 - decay * (math.cos(w * x) + (damping / rt) * math.sin(w * x))


def anticipate_and_settle(t: float, *, pullback: float = 0.08) -> float:
    """Brief anticipation dip before crisp ease-out arrival (classic 2D animation feel)."""
    x = clamp01(t)
    pb = max(0.0, min(0.25, float(pullback)))
    if x < 0.18:
        u = x / 0.18
        return round(-pb * math.sin(math.pi * u), 6)
    u = (x - 0.18) / 0.82
    return round(ease_out_cubic(u), 6)


def stagger_progress(global_t: float, index: int, count: int, *, overlap: float = 0.45) -> float:
    """Compute staggered [0, 1] local progress for element `index` of `count`."""
    if count <= 1:
        return clamp01(global_t)
    ov = max(0.0, min(0.85, float(overlap)))
    step = (1.0 - ov) / max(1, count - 1)
    span = max(0.15, 1.0 - step * (count - 1))
    start = index * step
    return clamp01((clamp01(global_t) - start) / span)


def timeline_segment(
    t: float,
    start: float,
    dur: float,
    ease_fn: Callable[[float], float] = ease_out_expo,
) -> float:
    """Overlapping timeline segment evaluator in normalized [0, 1] shot time."""
    if dur <= 1e-4:
        return 1.0 if t >= start else 0.0
    return ease_fn(clamp01((t - start) / dur))


EASING_CURVES: dict[str, Callable[[float], float]] = {
    "ease_in_out_cubic": ease_in_out_cubic,
    "ease_out_cubic": ease_out_cubic,
    "ease_in_out_quart": ease_in_out_quart,
    "ease_out_expo": ease_out_expo,
    "ease_power3_in": ease_power3_in,
    "ease_out_back": ease_out_back,
    "spring_overshoot": spring_overshoot,
    "spring_damped": spring_damped,
    "anticipate_and_settle": anticipate_and_settle,
}


def resolve_easing(name: str | None) -> Callable[[float], float]:
    """Return a named non-linear easing callable (defaults to ease_in_out_quart)."""
    key = str(name or "").strip().lower()
    return EASING_CURVES.get(key, ease_in_out_quart)


def select_easing_for_purpose(narrative_purpose: str, camera_mode: str = "") -> str:
    """Choose a purposeful non-linear easing curve matched to shot role & camera move."""
    purpose = str(narrative_purpose or "").strip().lower()
    cam = str(camera_mode or "").strip().lower()
    if cam in ("zoom_detail", "zoom_through_cam", "push_in"):
        return "ease_out_expo" if purpose in ("cold_open", "hook", "mechanism") else "ease_out_cubic"
    if cam in ("whip_pan_cam",):
        return "ease_out_expo"
    if cam in ("pull_back", "pull_out"):
        return "ease_in_out_quart"
    if purpose in ("cold_open", "hook"):
        return "ease_out_expo"
    if purpose in ("escalation", "mechanism"):
        return "ease_out_cubic"
    if purpose in ("resolution", "closing_image"):
        return "ease_in_out_quart"
    return "ease_in_out_cubic"


# ---------------------------------------------------------------------------
# Brand-Anchored Educational Motion Style Presets
# Dark Navy base · Cyan/Turquoise primary · Purple secondary · White ink · Gold emphasis
# ---------------------------------------------------------------------------


MOTION_STYLE_PRESETS: dict[str, dict[str, Any]] = {
    "editorial_science": {
        "name": "editorial_science",
        "pillars": ("science", "phenomena", "space"),
        "default_curve": "ease_out_cubic",
        "accent_curve": "spring_overshoot",
        "camera_tempo": "measured_push",
        "bg_hex": "#070E20",
        "surface_hex": "#16294D",
        "accent_hex": "#22D3EE",
        "purple_hex": "#9D7BFF",
        "highlight_hex": "#F5B942",
        "text_hex": "#F8FAFC",
    },
    "warm_documentary": {
        "name": "warm_documentary",
        "pillars": ("history", "facts"),
        "default_curve": "ease_in_out_quart",
        "accent_curve": "ease_out_cubic",
        "camera_tempo": "gentle_drift",
        "bg_hex": "#0C1224",
        "surface_hex": "#26304F",
        "accent_hex": "#2DD4BF",
        "purple_hex": "#A78BFA",
        "highlight_hex": "#F5B942",
        "text_hex": "#F8FAFC",
    },
    "kinetic_tech": {
        "name": "kinetic_tech",
        "pillars": ("technology", "engineering"),
        "default_curve": "ease_out_expo",
        "accent_curve": "anticipate_and_settle",
        "camera_tempo": "crisp_snap",
        "bg_hex": "#071022",
        "surface_hex": "#153059",
        "accent_hex": "#22D3EE",
        "purple_hex": "#9D7BFF",
        "highlight_hex": "#F5B942",
        "text_hex": "#F8FAFC",
    },
    "natural_phenomena": {
        "name": "natural_phenomena",
        "pillars": ("phenomena", "nature"),
        "default_curve": "ease_in_out_quart",
        "accent_curve": "spring_overshoot",
        "camera_tempo": "flowing_pan",
        "bg_hex": "#060D20",
        "surface_hex": "#142D52",
        "accent_hex": "#2EE6C5",
        "purple_hex": "#B388FF",
        "highlight_hex": "#F5B942",
        "text_hex": "#F8FAFC",
    },
    "psychology_mind": {
        "name": "psychology_mind",
        "pillars": ("psychology",),
        "default_curve": "anticipate_and_settle",
        "accent_curve": "spring_overshoot",
        "camera_tempo": "curious_zoom",
        "bg_hex": "#090F26",
        "surface_hex": "#1F2E61",
        "accent_hex": "#38D9E8",
        "purple_hex": "#A78BFA",
        "highlight_hex": "#F5B942",
        "text_hex": "#F8FAFC",
    },
    "historical_archive": {
        "name": "historical_archive",
        "pillars": ("history",),
        "default_curve": "ease_out_cubic",
        "accent_curve": "ease_in_out_quart",
        "camera_tempo": "archival_pan",
        "bg_hex": "#0C1224",
        "surface_hex": "#26304F",
        "accent_hex": "#2DD4BF",
        "purple_hex": "#A78BFA",
        "highlight_hex": "#F5B942",
        "text_hex": "#F8FAFC",
    },
}


def select_motion_style(pillar: str | None) -> dict[str, Any]:
    """Select the best matching brand-anchored motion design preset for a content pillar."""
    p = str(pillar or "science").strip().lower()
    for preset in MOTION_STYLE_PRESETS.values():
        if p in preset["pillars"]:
            return dict(preset)
    return dict(MOTION_STYLE_PRESETS["editorial_science"])


# ---------------------------------------------------------------------------
# Motion Craft Auditor (Advisory Quality Signal — Wired into Creative QA 3.x)
# ---------------------------------------------------------------------------


def evaluate_motion_craft(scenes: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Audit storyboard/shot motion specifications for robotic curves, static holds, or abrupt cuts.

    Accepts either macro storyboard scenes (`camera: str`, `motion: str`) or Water 4.0
    cinematic shots (`camera: {mode, easing}`, `motion_description: str`, `transition_in: str`).
    """
    items = [s for s in (scenes or []) if isinstance(s, dict)]
    if not items:
        return {
            "status": "NO_SCENES",
            "craft_score": 0.0,
            "scene_count": 0,
            "flags": ["No scenes provided for motion craft audit."],
        }

    flags: list[str] = []
    linear_count = 0
    static_count = 0
    abrupt_count = 0
    varied_cameras: set[str] = set()
    varied_curves: set[str] = set()
    varied_transitions: set[str] = set()

    for idx, sc in enumerate(items, start=1):
        dur = float(sc.get("duration_seconds") or 0.0)
        cam_raw = sc.get("camera")
        if isinstance(cam_raw, dict):
            cam = str(cam_raw.get("mode") or "").strip().lower()
            curve = str(cam_raw.get("easing") or sc.get("easing") or sc.get("curve") or "").strip().lower()
        else:
            cam = str(cam_raw or "").strip().lower()
            curve = str(sc.get("easing") or sc.get("curve") or "").strip().lower()
        motion = str(sc.get("motion") or sc.get("motion_description") or sc.get("object_animation") or "").strip().lower()
        tr = str(sc.get("transition_in") or sc.get("transition") or "").strip().lower()

        if cam:
            varied_cameras.add(cam)
        if curve:
            varied_curves.add(curve)
        if tr and tr != "fade_in":
            varied_transitions.add(tr)

        if curve == "linear":
            linear_count += 1
            flags.append(f"Item {idx}: uses raw 'linear' easing; prefer ease_out_cubic, ease_out_expo, or ease_in_out_quart.")
        if (not motion or "static" in motion or "still" in motion) and dur > 4.0:
            static_count += 1
            flags.append(f"Item {idx}: static hold of {dur:.1f}s exceeds 4.0s visual engagement threshold.")
        if 0.0 < dur < 1.0:
            abrupt_count += 1
            flags.append(f"Item {idx}: shot duration {dur:.2f}s is overly abrupt (< 1.0s).")

    score = 100.0
    score -= linear_count * 8.0
    score -= static_count * 12.0
    score -= abrupt_count * 8.0
    if len(items) >= 4 and len(varied_cameras) <= 1:
        score -= 10.0
        flags.append("Low camera motion variety across scenes; vary push-ins, pans, tilts, and pull-backs.")
    if len(items) >= 6 and varied_transitions and len(varied_transitions) <= 1:
        score -= 6.0
        flags.append("Monotonous transitions across shots; vary narrative transitions.")
    score = round(max(0.0, min(100.0, score)), 1)

    status = "PASS" if score >= 80.0 and static_count == 0 else ("WARNING" if score >= 60.0 else "NEEDS_POLISH")
    return {
        "status": status,
        "craft_score": score,
        "scene_count": len(items),
        "linear_curve_scenes": linear_count,
        "static_hold_scenes": static_count,
        "abrupt_cut_scenes": abrupt_count,
        "unique_camera_moves": len(varied_cameras),
        "unique_easing_curves": len(varied_curves),
        "unique_transitions": len(varied_transitions),
        "flags": flags,
    }
