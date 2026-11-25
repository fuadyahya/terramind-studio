"""Centralized TerraMind Studio Design Token System (Phase 1).

Single source of truth for brand colors, domain palettes, typography, safe zones,
radii, shadows, timing curves, camera presets, and configurable render profiles.
Never scatter arbitrary colors, font sizes, or layout constants across scenes.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import ImageFont

# ---------------------------------------------------------------------------
# Original TerraMind Brand & Semantic Color Tokens
# ---------------------------------------------------------------------------
BRAND_TOKENS: dict[str, Any] = {
    "studio_mark": "TERRAMIND",
    "bg_deep_navy": "#0B1524",
    "bg_slate": "#132238",
    "surface_card": "#1A2D46",
    "surface_elevated": "#223A58",
    "primary_teal": "#2DD4BF",
    "secondary_amber": "#F5B841",
    "accent_coral": "#E86A4A",
    "warning_red": "#D94336",
    "ink_white": "#F4F8FC",
    "ink_muted": "#9BB0C9",
    "ink_dark": "#0D1724",
    "caption_bg_rgba": (10, 18, 30, 178),
    "shadow_rgba": (5, 10, 18, 125),
}

DOMAIN_PALETTES: dict[str, dict[str, str]] = {
    "engineering": {
        "bg_top": "#0C1829",
        "bg_bot": "#182C45",
        "surface": "#223854",
        "primary": "#38BDF8",
        "secondary": "#F5B841",
        "accent": "#F97316",
        "ink": "#F4F8FC",
        "muted": "#94A9C2",
        "pill_start": "#FDE68A",
        "pill_end": "#7DD3FC",
    },
    "geophysics": {
        "bg_top": "#0E1624",
        "bg_bot": "#1E2A3D",
        "surface": "#28364C",
        "primary": "#4FB3D9",
        "secondary": "#F2B84B",
        "accent": "#E86A4A",
        "ink": "#F4F8FC",
        "muted": "#93A4BA",
        "pill_start": "#FDE68A",
        "pill_end": "#93C5FD",
    },
    "biology": {
        "bg_top": "#0A1E19",
        "bg_bot": "#14352B",
        "surface": "#1B4638",
        "primary": "#34D399",
        "secondary": "#F5C542",
        "accent": "#F97316",
        "ink": "#F2FBF7",
        "muted": "#8EC5B2",
        "pill_start": "#FEF08A",
        "pill_end": "#6EE7B7",
    },
    "science": {
        "bg_top": "#0A1B2E",
        "bg_bot": "#13314D",
        "surface": "#1B4263",
        "primary": "#38BDF8",
        "secondary": "#F5C542",
        "accent": "#FB923C",
        "ink": "#F4F9FD",
        "muted": "#8FB5D1",
        "pill_start": "#FEF08A",
        "pill_end": "#7DD3FC",
    },
    "space": {
        "bg_top": "#070D1A",
        "bg_bot": "#131D36",
        "surface": "#1C294A",
        "primary": "#60A5FA",
        "secondary": "#FACC15",
        "accent": "#F472B6",
        "ink": "#F5F8FF",
        "muted": "#93A3C6",
        "pill_start": "#FEF08A",
        "pill_end": "#93C5FD",
    },
    "history": {
        "bg_top": "#1A140E",
        "bg_bot": "#2D2218",
        "surface": "#3D2E21",
        "primary": "#D9A86C",
        "secondary": "#F5C542",
        "accent": "#D95D39",
        "ink": "#FAF4EC",
        "muted": "#B8A28B",
        "pill_start": "#FDE68A",
        "pill_end": "#FDBA74",
    },
}

# ---------------------------------------------------------------------------
# Typography (Deterministic Local Fonts — Lato geometric sans with DejaVu fallback)
# ---------------------------------------------------------------------------
_FONT_CANDIDATES: dict[str, tuple[str, ...]] = {
    "black": (
        "/usr/share/fonts/truetype/lato/Lato-Black.ttf",
        "/usr/share/fonts/truetype/lato/Lato-Heavy.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    "bold": (
        "/usr/share/fonts/truetype/lato/Lato-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    "semibold": (
        "/usr/share/fonts/truetype/lato/Lato-Semibold.ttf",
        "/usr/share/fonts/truetype/lato/Lato-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    "regular": (
        "/usr/share/fonts/truetype/lato/Lato-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ),
}

_FONT_CACHE: dict[tuple[str, int], Any] = {}


def load_font(weight: str = "bold", size: int = 24) -> Any:
    """Load a deterministic local font by semantic weight and pixel size."""
    key = (weight, int(size))
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    for path_str in _FONT_CANDIDATES.get(weight, _FONT_CANDIDATES["bold"]):
        if Path(path_str).is_file():
            try:
                f = ImageFont.truetype(path_str, int(size))
                _FONT_CACHE[key] = f
                return f
            except OSError:
                continue
    f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


# ---------------------------------------------------------------------------
# Layout Safe Zones, Spacing, Radii, Timing & Render Profiles
# ---------------------------------------------------------------------------
SAFE_ZONES: dict[str, float] = {
    "margin_x_ratio": 0.055,       # ~40px on 720w, ~60px on 1080w
    "top_safe_ratio": 0.125,       # Platform UI top safe margin
    "bottom_safe_ratio": 0.165,    # Platform UI bottom safe margin
    "visual_band_top": 0.24,
    "visual_band_bottom": 0.74,
}

RADII: dict[str, int] = {
    "pill": 999,
    "chip": 14,
    "card": 18,
    "caption": 14,
    "stamp": 10,
}

TIMING_PRESETS: dict[str, dict[str, float]] = {
    "chip_spring": {"duration_s": 0.35, "stagger_s": 0.18, "overshoot": 0.08},
    "title_enter": {"duration_s": 0.42, "slide_px": 22.0},
    "card_slide": {"duration_s": 0.40, "stagger_s": 0.22},
    "stamp_impact": {"duration_s": 0.22, "start_scale": 1.65, "angle_deg": -7.5},
    "dial_count": {"duration_s": 1.10},
    "camera_drift": {"duration_s": 3.50},
}

RENDER_PROFILES: dict[str, dict[str, Any]] = {
    "preview_720p24": {
        "name": "preview_720p24",
        "width": 720,
        "height": 1280,
        "fps": 24,
        "crf": 18,
        "target_lufs": -16.0,
        "true_peak_dbtp": -2.0,
    },
    "production_1080p30": {
        "name": "production_1080p30",
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "crf": 17,
        "target_lufs": -14.0,
        "true_peak_dbtp": -1.0,
    },
}


def get_domain_palette(domain: str) -> dict[str, str]:
    """Return a consistent semantic palette for a given domain."""
    dom = str(domain or "science").lower().strip()
    return dict(DOMAIN_PALETTES.get(dom, DOMAIN_PALETTES["science"]))


def hex_rgba(hx: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = str(hx or "#FFFFFF").lstrip("#")
    if len(h) != 6:
        return (240, 245, 250, alpha)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(alpha))
