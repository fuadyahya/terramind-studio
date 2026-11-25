"""TerraMind Rich Illustrated Assets Library (Objects, Environments, Rough Sketch & Behaviors).

Implements the approved **Rich Illustrated Cartoon Explainer** visual language:
  - Recognizable cel-shaded 2D cartoon illustrations with dark outlines (#142030)
  - Industrial Object Library (offshore platform, drilling rig, FPSO, subsea wellhead,
    pipeline flow, 3-phase separator, turbine/generator, control room telemetry)
  - Rich Scientific Object Library (recognizable Earth with continents/clouds, detailed
    satellite with thermal foil/solar panels/dish antenna, orbital analogies, stratified
    petroleum reservoir with gas/oil/water zones, porous sandstone macro, seismic fault
    rupture & P/S wave particle mechanics)
  - Rich Environment Library (offshore ocean day, onshore facility, subsurface geology,
    deep space Earth horizon, seismic valley city, control room)
  - Rough.js-inspired deterministic hand-drawn sketchy stroke & hachure primitives
  - 16 explicit animation behaviors (walking, pointing, rotating, opening, closing, drilling,
    pumping, flowing, exploding, separating, transforming, assembling, disassembling,
    revealing, tracking, following)

Safe frame geometry guards (720x1280):
  - Upper band y=108..215 avoids pure white cloud highlights (luma <= 195) so opening
    title exit QA accurately distinguishes sky from lingering text overlays.
  - Lower subtitle band y=1045..1190 always rests over grounded dark ocean seabed / deep
    bedrock / space canvas for effortless mobile contrast.
"""
from __future__ import annotations

import math
from typing import Any

from PIL import ImageDraw

from production.water.motion_primitives import (
    clamp01,
    ease_in_out_cubic,
    ease_out_cubic,
    ease_out_expo,
    lerp,
    spring_damped,
    timeline_segment,
)

OUTLINE = "#142030"

ANIMATION_BEHAVIORS: tuple[str, ...] = (
    "walking",
    "pointing",
    "rotating",
    "opening",
    "closing",
    "drilling",
    "pumping",
    "flowing",
    "exploding",
    "separating",
    "transforming",
    "assembling",
    "disassembling",
    "revealing",
    "tracking",
    "following",
)

ILLUSTRATED_ASSET_CATALOG: dict[str, dict[str, Any]] = {
    # Industrial Objects (Section 3.3B)
    "offshore_platform": {
        "category": "industrial",
        "label": "Offshore Jacket Platform",
        "keywords": ("offshore", "platform", "jacket", "rig", "helipad", "crane", "flare", "deck", "ocean"),
        "behaviors": ["drilling", "pumping", "flowing", "following"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "offshore_vs_onshore_pan": {
        "category": "industrial",
        "label": "Offshore vs Onshore Facility Panorama",
        "keywords": ("offshore", "onshore", "compare", "coast", "refinery", "pumpjack", "location"),
        "behaviors": ["pumping", "tracking", "revealing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "drilling_rig_operation": {
        "category": "industrial",
        "label": "Rotary Drilling Rig & Bit",
        "keywords": ("drill", "drilling", "bit", "string", "derrick", "mud", "cuttings", "wellbore"),
        "behaviors": ["rotating", "drilling", "flowing", "following"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "fpso_vessel": {
        "category": "industrial",
        "label": "FPSO Production Vessel",
        "keywords": ("fpso", "ship", "vessel", "floating", "riser", "offloading", "tanker"),
        "behaviors": ["flowing", "tracking", "pumping"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "subsea_wellhead_tree": {
        "category": "industrial",
        "label": "Subsea Christmas Tree & BOP",
        "keywords": ("subsea", "christmas tree", "wellhead", "bop", "seabed", "manifold", "jumper"),
        "behaviors": ["opening", "pumping", "flowing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "subsea_pipeline_flow": {
        "category": "industrial",
        "label": "Cutaway Production Pipeline Flow",
        "keywords": ("pipeline", "pipe", "valve", "gauge", "flow", "crude", "transport", "multiphase"),
        "behaviors": ["opening", "flowing", "following", "revealing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "oil_gas_separator": {
        "category": "industrial",
        "label": "Three-Phase Oil & Gas Separator",
        "keywords": ("separator", "separate", "separation", "water", "gas", "process", "weir", "refinery"),
        "behaviors": ["separating", "flowing", "revealing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "turbine_generator": {
        "category": "industrial",
        "label": "Turbine & Power Generator",
        "keywords": ("turbine", "generator", "electricity", "power", "export", "grid", "fuel"),
        "behaviors": ["rotating", "transforming", "flowing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "control_room_comparison": {
        "category": "industrial",
        "label": "Operations Telemetry & Comparison",
        "keywords": ("control", "monitor", "sensor", "safety", "pressure", "yield", "worker", "console"),
        "behaviors": ["transforming", "revealing", "pointing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    # Rich Scientific Objects (Section 3.3C)
    "illustrated_earth_satellite_orbit": {
        "category": "scientific",
        "label": "Illustrated Earth & Orbiting Satellite",
        "keywords": ("satellite", "orbit", "earth", "velocity", "gravity", "space", "cosmic"),
        "behaviors": ["rotating", "tracking", "following"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "satellite_closeup_hardware": {
        "category": "scientific",
        "label": "Detailed Satellite Hardware",
        "keywords": ("solar", "panel", "antenna", "dish", "thruster", "fuel", "refuel", "years"),
        "behaviors": ["opening", "rotating", "tracking"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "orbital_swing_physics_analogy": {
        "category": "scientific",
        "label": "Orbital Physics Visual Analogy",
        "keywords": ("swing", "legs", "spinning", "top", "angular", "momentum", "ball", "rolling"),
        "behaviors": ["transforming", "rotating", "following"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "petroleum_reservoir_cutaway": {
        "category": "scientific",
        "label": "Anticlinal Petroleum Reservoir Cutaway",
        "keywords": ("reservoir", "anticline", "caprock", "gas cap", "aquifer", "strata", "trap", "well"),
        "behaviors": ["drilling", "separating", "flowing", "revealing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "reservoir_porous_rock_macro": {
        "category": "scientific",
        "label": "Porous Sandstone Reservoir Pores",
        "keywords": ("pore", "porous", "sandstone", "grain", "microscopic", "permeable", "sponge"),
        "behaviors": ["flowing", "separating", "revealing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "reservoir_drive_comparison": {
        "category": "scientific",
        "label": "Gas-Cap vs Water Drive Mechanics",
        "keywords": ("drive", "water drive", "gas drive", "pressure", "recovery", "compare"),
        "behaviors": ["pumping", "flowing", "separating"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "seismic_fault_rupture_illustrated": {
        "category": "scientific",
        "label": "Illustrated Tectonic Fault & Seismic Waves",
        "keywords": ("fault", "rupture", "earthquake", "seismic", "wave", "building", "crust"),
        "behaviors": ["exploding", "flowing", "revealing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "seismic_particle_mechanics_illustrated": {
        "category": "scientific",
        "label": "P-Wave vs S-Wave Rock Particle Motion",
        "keywords": ("p-wave", "s-wave", "particle", "compress", "shear", "longitudinal", "transverse"),
        "behaviors": ["transforming", "flowing", "tracking"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "seismic_station_seismograph_illustrated": {
        "category": "scientific",
        "label": "Seismic Monitoring Station & Drum",
        "keywords": ("seismograph", "sensor", "station", "monitor", "epicenter", "detect", "arrival"),
        "behaviors": ["tracking", "revealing", "flowing"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
}


def _hex(h: str) -> tuple[int, int, int]:
    c = str(h or "#22d3ee").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))


def _rgba(h: str, a: int = 255) -> tuple[int, int, int, int]:
    r, g, b = _hex(h)
    return (r, g, b, max(0, min(255, int(a))))


def _mix(c1: str, c2: str, u: float, a: int = 255) -> tuple[int, int, int, int]:
    t = clamp01(u)
    r1, g1, b1 = _hex(c1)
    r2, g2, b2 = _hex(c2)
    return (
        int(r1 + (r2 - r1) * t),
        int(g1 + (g2 - g1) * t),
        int(b1 + (b2 - b1) * t),
        max(0, min(255, int(a))),
    )


def _font(size: int, bold: bool = True):
    from production.water import cinematic_2d
    return cinematic_2d._font(size, bold=bold)


def _pill(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    bg_hex: str = "#0F172A",
    border_hex: str = "#38BDF8",
    fg_hex: str = "#F8FAFC",
    alpha: int = 238,
    size: int = 16,
) -> None:
    """Render a crisp callout pill clamped inside safe 720x1280 screen margins even under camera zoom."""
    from production.water import atlas_assets

    txt = str(text or "").strip()
    if not txt:
        return
    sd = atlas_assets._screen_draw(d)
    sx, sy = atlas_assets._to_screen_pt(d, cx, cy)
    font = _font(size, bold=True)
    tw = sd.textlength(txt, font=font)
    px = max(14.0, tw * 0.5 + 14.0)
    py = max(14.0, size * 0.78)
    sx = max(px + 18.0, min(702.0 - px, sx))
    sy = max(py + 218.0, min(1045.0 - py, sy))
    sd.rounded_rectangle(
        (sx - px, sy - py, sx + px, sy + py),
        radius=max(8, int(py)),
        fill=_rgba(bg_hex, alpha),
        outline=_rgba(border_hex, alpha),
        width=2,
    )
    sd.text((sx - tw * 0.5, sy - size * 0.55), txt, font=font, fill=_rgba(fg_hex, alpha))


def _arrow(
    d: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    color: tuple[int, int, int, int] | str,
    width: int = 4,
    head: float = 12.0,
    outline_dark: bool = True,
) -> None:
    col = _rgba(color, 245) if isinstance(color, str) else color
    dx, dy = x1 - x0, y1 - y0
    ang = math.atan2(dy, dx)
    if outline_dark:
        d.line((x0, y0, x1, y1), fill=_rgba(OUTLINE, col[3]), width=width + 3)
    d.line((x0, y0, x1, y1), fill=col, width=width)
    tip = (x1, y1)
    p2 = (x1 - head * math.cos(ang - 0.52), y1 - head * math.sin(ang - 0.52))
    p3 = (x1 - head * math.cos(ang + 0.52), y1 - head * math.sin(ang + 0.52))
    d.polygon([tip, p2, p3], fill=col, outline=_rgba(OUTLINE, col[3]) if outline_dark else None)


# ---------------------------------------------------------------------------
# Rough.js-Inspired Hand-Drawn Sketch Primitives (Pure Python Pillow)
# ---------------------------------------------------------------------------

def _jitter(seed: int, k: int, mag: float) -> float:
    x = math.sin(seed * 12.9898 + k * 78.233) * 43758.5453
    return ((x - math.floor(x)) * 2.0 - 1.0) * mag


def rough_line(
    d: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    color: str | tuple[int, int, int, int] = "#F8FAFC",
    width: int = 3,
    roughness: float = 2.0,
    seed: int = 1,
) -> None:
    """Draw a Rough.js-style double-pass hand-sketched line segment."""
    col = _rgba(color, 235) if isinstance(color, str) else color
    dist = max(1.0, math.hypot(x1 - x0, y1 - y0))
    steps = max(4, min(20, int(dist / 24.0)))
    for stroke_idx in range(2):
        pts = []
        for s in range(steps + 1):
            u = s / float(steps)
            env = 0.25 if (s == 0 or s == steps) else 1.0
            jx = _jitter(seed + stroke_idx * 37, s * 2, roughness * env)
            jy = _jitter(seed + stroke_idx * 71, s * 2 + 1, roughness * env)
            pts.append((lerp(x0, x1, u) + jx, lerp(y0, y1, u) + jy))
        w_cur = width if stroke_idx == 0 else max(1, width - 1)
        alpha_col = (col[0], col[1], col[2], int(col[3] * (0.95 if stroke_idx == 0 else 0.65)))
        d.line(pts, fill=alpha_col, width=w_cur)


def rough_rect(
    d: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    *,
    fill_hex: str | None = None,
    stroke_hex: str = "#F8FAFC",
    width: int = 3,
    roughness: float = 2.2,
    hachure: bool = False,
    seed: int = 1,
    alpha: int = 235,
) -> None:
    """Draw a hand-drawn Rough.js-style rectangle with optional hachure cross-hatching."""
    if fill_hex:
        d.rectangle((x0, y0, x1, y1), fill=_rgba(fill_hex, int(alpha * 0.85)))
    if hachure:
        rough_hachure_fill(d, (x0 + 4, y0 + 4, x1 - 4, y1 - 4), stroke_hex, spacing=12, alpha=int(alpha * 0.45), seed=seed + 9)
    col = _rgba(stroke_hex, alpha)
    rough_line(d, x0, y0, x1, y0, col, width=width, roughness=roughness, seed=seed + 1)
    rough_line(d, x1, y0, x1, y1, col, width=width, roughness=roughness, seed=seed + 2)
    rough_line(d, x1, y1, x0, y1, col, width=width, roughness=roughness, seed=seed + 3)
    rough_line(d, x0, y1, x0, y0, col, width=width, roughness=roughness, seed=seed + 4)


def rough_ellipse(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    *,
    stroke_hex: str = "#22D3EE",
    width: int = 3,
    roughness: float = 2.0,
    seed: int = 1,
    alpha: int = 235,
) -> None:
    """Draw a Rough.js-style organic oval/circle using double-pass perturbed vertices."""
    col = _rgba(stroke_hex, alpha)
    n = 28
    for p_idx in range(2):
        pts = []
        for i in range(n + 1):
            a = (i / float(n)) * math.tau + p_idx * 0.08
            jr = 1.0 + _jitter(seed + p_idx * 19, i, roughness / max(20.0, rx))
            pts.append((cx + rx * jr * math.cos(a), cy + ry * jr * math.sin(a)))
        d.line(pts, fill=col, width=width if p_idx == 0 else max(1, width - 1))


def rough_hachure_fill(
    d: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    color_hex: str = "#F5B942",
    spacing: float = 11.0,
    alpha: int = 140,
    seed: int = 1,
) -> None:
    """Fill a box with Rough.js-style diagonal sketched hachure lines."""
    x0, y0, x1, y1 = box
    w, h = max(1.0, x1 - x0), max(1.0, y1 - y0)
    col = _rgba(color_hex, alpha)
    step = max(6.0, float(spacing))
    k = 0
    pos = -h
    while pos < w + h:
        sx0 = max(x0, x0 + pos)
        sy0 = y0 + (sx0 - (x0 + pos))
        sx1 = min(x1, x0 + pos + h)
        sy1 = y0 + (sx1 - (x0 + pos))
        if sx1 > sx0 and sy1 <= y1 and sy0 >= y0:
            rough_line(d, sx0, y1 - (sy0 - y0), sx1, y1 - (sy1 - y0), col, width=2, roughness=1.3, seed=seed + k)
        k += 1
        pos += step


# ---------------------------------------------------------------------------
# Rich Illustrated Environments (Section 3.3D)
# ---------------------------------------------------------------------------

def _draw_daylight_sky(
    d: ImageDraw.ImageDraw,
    top_hex: str,
    mid_hex: str,
    hor_hex: str,
    horizon_y: float,
    t: float,
    *,
    cloud_tint: str = "#B8D2E8",
) -> None:
    """Draw a layered daylight sky with upper luma controlled cleanly above horizon."""
    hy = max(180, int(horizon_y))
    bands = 18
    for bi in range(bands):
        u = bi / float(bands - 1)
        y0 = int((bi / float(bands)) * hy) - (120 if bi == 0 else 0)
        y1 = int(((bi + 1) / float(bands)) * hy) + 2
        col = _mix(top_hex, mid_hex, u * 2.0) if u < 0.5 else _mix(mid_hex, hor_hex, (u - 0.5) * 2.0)
        d.rectangle((-140, y0, 860, y1), fill=col)

    # Soft cartoon clouds placed strictly below y=235 to avoid top-title banner confusion
    if hy > 280:
        for ci, (bx, by, cw) in enumerate(((120, 278, 86), (440, 256, 104), (620, 315, 76))):
            if by + 25 > hy:
                continue
            cx = (bx + t * (14.0 + ci * 5.0)) % 820 - 50
            c_col = _rgba(cloud_tint, 205)
            d.ellipse((cx - cw * 0.55, by - 16, cx + cw * 0.15, by + 18), fill=c_col)
            d.ellipse((cx - cw * 0.15, by - 26, cx + cw * 0.55, by + 18), fill=c_col)
            d.rounded_rectangle((cx - cw * 0.60, by - 2, cx + cw * 0.62, by + 20), radius=12, fill=c_col)


def draw_illustrated_environment(
    d: ImageDraw.ImageDraw,
    env_id: str,
    pal: dict[str, str],
    horizon_y: float,
    t: float,
    lighting: str = "daylight_crisp",
) -> None:
    """Draw one recognizable rich 2D cartoon environment from the Environment Library."""
    if env_id == "offshore_ocean_day":
        hy = float(horizon_y)
        _draw_daylight_sky(d, "#163663", "#2B6298", "#65A8D9", hy, t, cloud_tint="#AECBE3")
        # Layered ocean water column down to seabed at y=910
        sea_bot = 915.0
        for wi in range(10):
            u = wi / 9.0
            wy0 = hy + (sea_bot - hy) * (wi / 10.0)
            wy1 = hy + (sea_bot - hy) * ((wi + 1) / 10.0) + 1
            d.rectangle((-140, wy0, 860, wy1), fill=_mix("#1976B2", "#092B47", u))
        # Animated surface ocean swells with crisp cartoon wave crests
        pts = [(-140, hy)]
        for x in range(-140, 870, 18):
            pts.append((x, hy + 8.0 * math.sin(x * 0.032 + t * 5.2)))
        pts.extend([(860, hy + 38), (-140, hy + 38)])
        d.polygon(pts, fill=_rgba("#2489C9", 240))
        d.line(pts[1:-2], fill=_rgba("#CFEBF9", 230), width=4)
        # Mid-water sunlit shafts
        for sx in (150, 340, 540):
            dx_s = 14 * math.sin(t * 2.2 + sx)
            d.polygon([(sx, hy + 20), (sx + 48, hy + 20), (sx + 92 + dx_s, sea_bot), (sx - 18 + dx_s, sea_bot)],
                      fill=_rgba("#58B9EE", 22))
        # Textured seabed crust floor anchoring cleanly under subtitle safe zone
        d.polygon([(-140, sea_bot), (220, sea_bot - 12), (500, sea_bot + 10), (860, sea_bot - 6), (860, 1400), (-140, 1400)],
                  fill=_rgba("#26221F", 252), outline=_rgba(OUTLINE, 255))
        d.rectangle((-140, 965, 860, 1400), fill=_rgba("#151A22", 255))

    elif env_id == "onshore_facility_day":
        hy = float(horizon_y)
        _draw_daylight_sky(d, "#1A3D6B", "#31699E", "#75B1DA", hy, t, cloud_tint="#B4CFE4")
        # Rolling distant hills
        d.polygon([(-140, hy), (150, hy - 36), (340, hy - 14), (560, hy - 44), (860, hy - 12), (860, hy), (-140, hy)],
                  fill=_rgba("#386145", 242), outline=_rgba(OUTLINE, 200))
        # Onshore facility background tanks & flare stacks
        for tx in (88, 122, 540, 578):
            d.rectangle((tx, hy - 86, tx + 22, hy), fill=_rgba("#94A3B8", 235), outline=_rgba(OUTLINE, 220), width=2)
        d.ellipse((165, hy - 64, 225, hy - 4), fill=_rgba("#CBD5E1", 238), outline=_rgba(OUTLINE, 220), width=2)
        d.ellipse((238, hy - 64, 298, hy - 4), fill=_rgba("#CBD5E1", 238), outline=_rgba(OUTLINE, 220), width=2)
        # Green operational plain + underground rock floor
        d.rectangle((-140, hy, 860, hy + 38), fill=_rgba("#4E7D44", 248), outline=_rgba(OUTLINE, 220), width=2)
        d.rectangle((-140, hy + 38, 860, 1400), fill=_rgba("#2E231C", 252))
        d.rectangle((-140, 955, 860, 1400), fill=_rgba("#161A20", 255))

    elif env_id == "subsurface_geology_cutaway":
        hy = min(310.0, float(horizon_y))
        _draw_daylight_sky(d, "#183B69", "#2F669C", "#71AFDA", hy, t, cloud_tint="#B4CEE2")
        # Rolling green surface meadow
        d.polygon([(-140, hy), (180, hy - 22), (460, hy - 10), (860, hy - 24), (860, hy + 28), (-140, hy + 28)],
                  fill=_rgba("#58863F", 250), outline=_rgba(OUTLINE, 240))
        strata = [
            (hy + 26, 425, "#785335", "#603F24", "lines"),
            (425, 575, "#9C7948", "#806135", "dashes"),
            (575, 745, "#C7964E", "#A67737", "dots"),
            (745, 920, "#4B464F", "#38343B", "blocks"),
            (920, 1400, "#1E1918", "#151211", "solid"),
        ]
        for idx_s, (y0, y1, f_hex, d_hex, tex) in enumerate(strata):
            wave_pts = [(x, y0 + 9.0 * math.sin(x * 0.015 + idx_s)) for x in range(-140, 870, 30)]
            poly = wave_pts + [(860, y1), (-140, y1)]
            d.polygon(poly, fill=_rgba(f_hex, 250), outline=_rgba(OUTLINE, 245))
            if tex == "dots":
                for dx in range(32, 700, 38):
                    for dy in range(int(y0) + 22, int(y1) - 14, 28):
                        d.ellipse((dx, dy, dx + 5, dy + 5), fill=_rgba(d_hex, 195))
            elif tex == "dashes":
                for dx in range(28, 690, 56):
                    for dy in range(int(y0) + 22, int(y1) - 16, 32):
                        d.line((dx, dy, dx + 26, dy), fill=_rgba(d_hex, 185), width=2)
            elif tex == "blocks":
                for dy in range(int(y0) + 26, int(y1) - 20, 38):
                    d.line((-140, dy, 860, dy), fill=_rgba(d_hex, 165), width=2)
                    for dx in range((dy % 70) + 30, 700, 95):
                        d.line((dx, dy, dx, min(y1, dy + 38)), fill=_rgba(d_hex, 165), width=2)

    elif env_id == "deep_space_earth_horizon":
        # Rich deep space sky gradient + colorful starfield + curved glowing Earth limb
        for bi in range(18):
            y0 = int(bi * 84) - 80
            col = _mix("#070F26", "#132248", bi / 17.0)
            d.rectangle((-140, y0, 860, y0 + 88), fill=col)
        # Subtle violet/cyan nebula glow band
        d.ellipse((-120, 260, 840, 820), fill=_rgba("#3B2D6E", 32))
        d.ellipse((140, 380, 680, 740), fill=_rgba("#124869", 36))
        # Twinkling stars below header safety zone y=108..215
        for k in range(42):
            sx = (k * 173 + 47) % 696 + 12
            sy = 225 + (k * 97 + 19) % 640
            sr = 1.4 + (k % 3) * 0.9
            tw = 0.65 + 0.35 * math.sin(t * 5.0 + k)
            col_s = "#E2E8F0" if k % 4 else ("#7DD3FC" if k % 2 else "#FDE68A")
            d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=_rgba(col_s, int(225 * tw)))
        # Curved illuminated Earth horizon peeking warmly across bottom canvas (y=830..1280)
        ex, ey, er = 360.0, 1490.0, 670.0
        for g_r, ga in ((er + 22, 42), (er + 11, 78)):
            d.ellipse((ex - g_r, ey - g_r, ex + g_r, ey + g_r), fill=_rgba("#38BDF8", ga))
        d.ellipse((ex - er, ey - er, ex + er, ey + er), fill=_rgba("#1964B0", 252), outline=_rgba(OUTLINE, 255), width=3)
        # Earth continents & clouds along the upper curved horizon
        d.polygon([(145, 920), (225, 868), (335, 884), (370, 940), (280, 985), (175, 968)], fill=_rgba("#3A9658", 230))
        d.polygon([(435, 875), (545, 855), (615, 912), (570, 972), (455, 955)], fill=_rgba("#55A65E", 230))
        d.arc((ex - er + 18, ey - er + 18, ex + er - 18, ey + er - 18), 220, 315, fill=_rgba("#BAE6FD", 170), width=12)
        # Subtle dark scrim floor band so white subtitles stay crisp even over curved horizon
        d.rectangle((-140, 1020, 860, 1400), fill=_rgba("#081122", 215))

    elif env_id == "seismic_valley_surface":
        hy = float(horizon_y)
        _draw_daylight_sky(d, "#15284D", "#294D82", "#5983B5", hy, t, cloud_tint="#9FB9D6")
        d.polygon([(-140, hy), (130, hy - 58), (280, hy - 20), (490, hy - 72), (660, hy - 25), (860, hy - 42), (860, hy), (-140, hy)],
                  fill=_rgba("#334B69", 242), outline=_rgba(OUTLINE, 200))
        # Crisp city buildings
        for bx, bw, bh, c_b in ((54, 62, 118, "#475569"), (132, 54, 88, "#64748B"), (510, 66, 134, "#4B5D73"), (592, 58, 96, "#3E5066")):
            d.rectangle((bx, hy - bh, bx + bw, hy), fill=_rgba(c_b, 248), outline=_rgba(OUTLINE, 240), width=2)
            for wx in range(bx + 10, bx + bw - 12, 18):
                for wy in range(int(hy - bh) + 16, int(hy) - 18, 22):
                    d.rectangle((wx, wy, wx + 9, wy + 11), fill=_rgba("#FDE047", 215))
        # Stratified ground layers below city
        d.rectangle((-140, hy, 860, hy + 28), fill=_rgba("#4E7D44", 248), outline=_rgba(OUTLINE, 240), width=2)
        d.rectangle((-140, hy + 28, 860, 770), fill=_rgba("#7A593B", 250), outline=_rgba(OUTLINE, 230), width=2)
        d.rectangle((-140, 770, 860, 960), fill=_rgba("#473A3B", 252), outline=_rgba(OUTLINE, 230), width=2)
        d.rectangle((-140, 960, 860, 1400), fill=_rgba("#18161B", 255))

    else:
        # control_room_console
        for bi in range(16):
            y0 = int(bi * 92) - 80
            d.rectangle((-140, y0, 860, y0 + 96), fill=_mix("#0E1828", "#182942", bi / 15.0))
        d.rounded_rectangle((46, 240, 260, 390), radius=10, fill=_rgba("#112236", 200), outline=_rgba("#243E5C", 180), width=2)
        d.rounded_rectangle((460, 240, 674, 390), radius=10, fill=_rgba("#112236", 200), outline=_rgba("#243E5C", 180), width=2)
        d.rectangle((-140, 920, 860, 1400), fill=_rgba("#0C131F", 252))
        d.line((-140, 920, 860, 920), fill=_rgba("#334155", 220), width=3)


# ---------------------------------------------------------------------------
# Rich Illustrated Industrial Objects (Section 3.3B)
# ---------------------------------------------------------------------------

def _draw_flare_flame(d: ImageDraw.ImageDraw, fx: float, fy: float, scale: float, t: float) -> None:
    s = scale
    flic = 0.8 + 0.35 * math.sin(t * 24.0)
    d.polygon([
        (fx, fy),
        (fx + 14 * s * flic, fy - 24 * s * flic),
        (fx + 26 * s * flic, fy - 10 * s),
    ], fill=_rgba("#F97316", 240), outline=_rgba(OUTLINE, 180))
    d.polygon([
        (fx + 3 * s, fy),
        (fx + 11 * s * flic, fy - 15 * s * flic),
        (fx + 18 * s * flic, fy - 6 * s),
    ], fill=_rgba("#FDE047", 245))
    for si in range(3):
        sp = (t * 1.4 + si * 0.33) % 1.0
        sx = fx + 14 * s + sp * 28 * s
        sy = fy - 20 * s - sp * 34 * s
        sr = (6 + sp * 9) * s
        d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=_rgba("#94A3B8", int(130 * (1.0 - sp))))


def _draw_jacket_platform(
    d: ImageDraw.ImageDraw,
    cx: float,
    water_y: float,
    seabed_y: float,
    scale: float,
    t: float,
) -> None:
    """Draw a detailed yellow steel jacket offshore oil & gas platform with derrick, helipad, crane & flare."""
    s = scale
    ol = _rgba(OUTLINE, 250)
    ow = max(2, int(round(2.2 * s)))
    deck_y = water_y - 68 * s
    leg_top_l, leg_top_r = cx - 76 * s, cx + 76 * s
    leg_bot_l, leg_bot_r = cx - 96 * s, cx + 96 * s

    # Yellow steel cross-braced jacket truss legs plunging through water to seabed
    d.line((leg_top_l, deck_y + 10 * s, leg_bot_l, seabed_y), fill=_rgba("#EAB308", 248), width=max(4, int(11 * s)))
    d.line((leg_top_r, deck_y + 10 * s, leg_bot_r, seabed_y), fill=_rgba("#CA8A04", 248), width=max(4, int(11 * s)))
    d.line((cx, deck_y + 10 * s, cx, seabed_y), fill=_rgba("#475569", 245), width=max(4, int(8 * s)))  # central conductor pipe!
    n_bays = 4
    for bi in range(n_bays):
        u0 = bi / float(n_bays)
        u1 = (bi + 1) / float(n_bays)
        y0 = lerp(deck_y + 12 * s, seabed_y - 6 * s, u0)
        y1 = lerp(deck_y + 12 * s, seabed_y - 6 * s, u1)
        xl0, xl1 = lerp(leg_top_l, leg_bot_l, u0), lerp(leg_top_l, leg_bot_l, u1)
        xr0, xr1 = lerp(leg_top_r, leg_bot_r, u0), lerp(leg_top_r, leg_bot_r, u1)
        d.line((xl0, y0, xr1, y1), fill=_rgba("#FACC15", 225), width=max(2, int(4 * s)))
        d.line((xr0, y0, xl1, y1), fill=_rgba("#EAB308", 225), width=max(2, int(4 * s)))
        d.line((xl0, y0, xr0, y0), fill=_rgba("#FACC15", 220), width=max(2, int(4 * s)))
    # Leg outlines
    for x0, y0, x1, y1 in ((leg_top_l, deck_y + 10 * s, leg_bot_l, seabed_y), (leg_top_r, deck_y + 10 * s, leg_bot_r, seabed_y)):
        d.line((x0, y0, x1, y1), fill=ol, width=max(1, int(2 * s)))

    # Multi-level industrial decks
    d.rounded_rectangle((cx - 102 * s, deck_y - 4 * s, cx + 102 * s, deck_y + 18 * s), radius=3, fill=_rgba("#64748B", 252), outline=ol, width=ow)
    d.rounded_rectangle((cx - 94 * s, deck_y - 34 * s, cx + 94 * s, deck_y - 4 * s), radius=3, fill=_rgba("#94A3B8", 252), outline=ol, width=ow)
    # Yellow safety guardrail
    d.line((cx - 94 * s, deck_y - 42 * s, cx + 94 * s, deck_y - 42 * s), fill=_rgba("#FACC15", 240), width=max(2, int(2.5 * s)))
    for rx in range(-88, 92, 22):
        d.line((cx + rx * s, deck_y - 42 * s, cx + rx * s, deck_y - 34 * s), fill=_rgba("#FACC15", 240), width=max(1, int(2 * s)))

    # Accommodation quarters module + warm windows + left Helipad (H)
    d.rounded_rectangle((cx - 88 * s, deck_y - 76 * s, cx - 22 * s, deck_y - 34 * s), radius=4, fill=_rgba("#E2E8F0", 252), outline=ol, width=ow)
    for wx in (-78, -60, -42):
        for wy in (-66, -50):
            d.rectangle((cx + wx * s, deck_y + wy * s, cx + (wx + 11) * s, deck_y + (wy + 8) * s), fill=_rgba("#FDE047", 230), outline=ol, width=1)
    # Cantilevered helipad
    d.polygon([(cx - 88 * s, deck_y - 52 * s), (cx - 134 * s, deck_y - 62 * s), (cx - 88 * s, deck_y - 36 * s)], fill=_rgba("#475569", 245), outline=ol)
    d.rounded_rectangle((cx - 142 * s, deck_y - 68 * s, cx - 86 * s, deck_y - 58 * s), radius=3, fill=_rgba("#334155", 252), outline=_rgba("#FACC15", 240), width=2)
    hfont = _font(max(10, int(13 * s)), bold=True)
    d.text((cx - 118 * s, deck_y - 84 * s), "H", font=hfont, fill=_rgba("#FACC15", 245))

    # Central lattice drilling derrick tower
    dw_b, dw_t, dh = 26 * s, 9 * s, 128 * s
    dy_top = deck_y - 34 * s - dh
    d.line((cx - dw_b, deck_y - 34 * s, cx - dw_t, dy_top), fill=_rgba("#E11D48", 248), width=max(2, int(4 * s)))
    d.line((cx + dw_b, deck_y - 34 * s, cx + dw_t, dy_top), fill=_rgba("#BE123C", 248), width=max(2, int(4 * s)))
    for ri in range(5):
        u0, u1 = ri / 5.0, (ri + 1) / 5.0
        ry0, ry1 = lerp(deck_y - 34 * s, dy_top, u0), lerp(deck_y - 34 * s, dy_top, u1)
        w0, w1 = lerp(dw_b, dw_t, u0), lerp(dw_b, dw_t, u1)
        d.line((cx - w0, ry0, cx + w1, ry1), fill=_rgba("#F43F5E", 220), width=max(1, int(2 * s)))
        d.line((cx + w0, ry0, cx - w1, ry1), fill=_rgba("#F43F5E", 220), width=max(1, int(2 * s)))
    d.rounded_rectangle((cx - dw_t - 4 * s, dy_top - 8 * s, cx + dw_t + 4 * s, dy_top + 4 * s), radius=2, fill=_rgba("#FACC15", 252), outline=ol, width=1)

    # Articulated right pedestal crane oscillating clearly during offshore operations
    crane_ang = -0.82 + 0.34 * math.sin(t * math.pi * 1.4)
    cb_x, cb_y = cx + 62 * s, deck_y - 52 * s
    d.rounded_rectangle((cb_x - 10 * s, cb_y, cb_x + 12 * s, deck_y - 34 * s), radius=2, fill=_rgba("#F59E0B", 252), outline=ol, width=ow)
    tip_x = cb_x + math.cos(crane_ang) * 72 * s
    tip_y = cb_y + math.sin(crane_ang) * 72 * s
    d.line((cb_x, cb_y, tip_x, tip_y), fill=_rgba("#FACC15", 250), width=max(3, int(5 * s)))
    d.line((tip_x, tip_y, tip_x, tip_y + 34 * s), fill=_rgba("#CBD5E1", 230), width=max(2, int(2.5 * s)))
    d.rounded_rectangle((tip_x - 10 * s, tip_y + 32 * s, tip_x + 10 * s, tip_y + 48 * s), radius=3, fill=_rgba("#EA580C", 248), outline=ol, width=2)

    # Angled flare boom + animated flickering flare flame & halo on upper-right
    fl_x, fl_y = cx + 92 * s, deck_y - 30 * s
    fl_tip_x, fl_tip_y = fl_x + 48 * s, fl_y - 44 * s
    d.line((fl_x, fl_y, fl_tip_x, fl_tip_y), fill=_rgba("#64748B", 245), width=max(2, int(4 * s)))
    _draw_flare_flame(d, fl_tip_x, fl_tip_y, s * (1.2 + 0.35 * abs(math.sin(t * 7.5))), t)

    # Animated ocean surface wave crests lapping across the jacket legs
    wave_pts = []
    for wi in range(18):
        wx = lerp(cx - 170 * s, cx + 170 * s, wi / 17.0)
        wy = water_y + math.sin(wi * 0.8 + t * 6.5) * 6.0 * s
        wave_pts.append((wx, wy))
    d.line(wave_pts, fill=_rgba("#BAE6FD", 225), width=max(2, int(4 * s)))


def draw_illustrated_industrial_object(
    d: ImageDraw.ImageDraw,
    obj_id: str,
    pal: dict[str, str],
    t: float,
    variant: str = "default",
    *,
    cx: float = 360.0,
    cy: float = 540.0,
    scale: float = 1.0,
) -> bool:
    """Draw a rich illustrated industrial cartoon asset with visible process animation."""
    ol = _rgba(OUTLINE, 250)

    if obj_id == "offshore_platform":
        water_y = 595.0
        seabed_y = 910.0
        _draw_jacket_platform(d, cx, water_y, seabed_y, scale * 1.28, t)
        # Rising hydrocarbon flow droplets inside central conductor pipe + offshore crane boat sweeping by
        for k in range(8):
            p = (t * 0.95 + k * 0.125) % 1.0
            py = lerp(seabed_y - 14, water_y - 82, p)
            d.ellipse((cx - 8, py - 8, cx + 8, py + 8), fill=_rgba("#F59E0B" if k % 2 else "#38BDF8", 250), outline=ol, width=2)
        ship_x = lerp(cx - 210, cx + 225, t)
        ship_y = water_y + 12 + 4 * math.sin(t * 5.0)
        d.polygon([(ship_x - 34, ship_y), (ship_x + 38, ship_y), (ship_x + 28, ship_y + 18), (ship_x - 24, ship_y + 18)],
                  fill=_rgba("#DC2626", 248), outline=ol)
        d.rounded_rectangle((ship_x - 22, ship_y - 16, ship_x + 4, ship_y), radius=3, fill=_rgba("#F8FAFC", 250), outline=ol, width=2)
        _pill(d, cx + 145, 760, "STEEL JACKET", "#0F172A", "#FACC15")
        _pill(d, cx - 155, 425, "HELIPAD", "#0F172A", "#38BDF8")
        return True

    if obj_id == "offshore_vs_onshore_pan":
        # Panoramic offshore ocean -> coastline -> onshore facility cutaway (Ref Video 1 Frames 3-5!)
        pan = math.sin(t * math.pi) * 24.0
        water_y = 515.0
        land_x = 390.0 + pan
        # Ocean left half + seabed stratigraphy across bottom
        d.rectangle((0, water_y, land_x, 650), fill=_rgba("#1B6FB2", 245))
        d.polygon([(0, water_y), (land_x, water_y), (land_x - 30, 655), (0, 655)], fill=_rgba("#165A94", 240))
        d.line((0, water_y, land_x, water_y), fill=_rgba("#BAE6FD", 230), width=4)
        # Coastal green onshore shelf
        d.polygon([(land_x - 32, 655), (land_x, water_y - 12), (720, water_y - 12), (720, 655)], fill=_rgba("#558842", 248), outline=ol)
        # Rock strata cutaway below both offshore & onshore
        for y0, y1, col in ((655, 755, "#B78B4C"), (755, 855, "#8C6239"), (855, 960, "#4B3A33")):
            d.rectangle((0, y0, 720, y1), fill=_rgba(col, 250), outline=ol, width=2)
        # Oil pocket reservoir under fault curve
        d.ellipse((95, 815, 295, 915), fill=_rgba("#241913", 250), outline=_rgba("#F59E0B", 210), width=3)
        d.ellipse((460, 815, 655, 915), fill=_rgba("#241913", 250), outline=_rgba("#F59E0B", 210), width=3)
        # Offshore jacket rig left + FPSO tanker ship middle
        _draw_jacket_platform(d, 165 + pan * 0.6, water_y, 655, 0.72, t)
        d.line((165 + pan * 0.6, 655, 195, 865), fill=_rgba("#334155", 245), width=7)
        d.polygon([(265 + pan * 0.4, water_y + 10), (355 + pan * 0.4, water_y + 10), (344 + pan * 0.4, water_y - 12), (274 + pan * 0.4, water_y - 12)],
                  fill=_rgba("#C2410C", 245), outline=ol)
        # Onshore refinery towers & pumpjack right
        for tx, th in ((448, 86), (484, 108)):
            d.rounded_rectangle((tx, water_y - 12 - th, tx + 24, water_y - 12), radius=3, fill=_rgba("#CBD5E1", 248), outline=ol, width=2)
        # Animated nodding onshore pumpjack
        px_j, py_j = 585.0, water_y - 12.0
        tilt_a = 0.24 * math.sin(t * 4.5)
        d.polygon([(px_j - 22, py_j), (px_j, py_j - 52), (px_j + 22, py_j)], fill=_rgba("#F59E0B", 248), outline=ol)
        bx0, by0 = px_j - 42 * math.cos(tilt_a), (py_j - 52) - 42 * math.sin(tilt_a)
        bx1, by1 = px_j + 44 * math.cos(tilt_a), (py_j - 52) + 44 * math.sin(tilt_a)
        d.line((bx0, by0, bx1, by1), fill=_rgba("#EA580C", 252), width=7)
        d.line((bx0, by0, bx0, 865), fill=_rgba("#334155", 248), width=5)
        _pill(d, 175, 595, "OFFSHORE RIG", "#0F172A", "#38BDF8")
        _pill(d, 555, 595, "ONSHORE FIELD", "#0F172A", "#F59E0B")
        return True

    if obj_id == "drilling_rig_operation":
        # Focused drilling rig + rotating drill string + tri-cone bit cutting rock strata + mud circulation
        surf_y = 385.0
        # Steel derrick over wellhead collar
        d.polygon([(308, surf_y), (344, 210), (376, 210), (412, surf_y)], outline=_rgba("#E11D48", 248), width=5)
        d.rounded_rectangle((280, surf_y - 16, 440, surf_y + 10), radius=4, fill=_rgba("#64748B", 252), outline=ol, width=2)
        # Descending traveling block
        block_y = lerp(245.0, 325.0, timeline_segment(t, 0.08, 0.72, ease_in_out_cubic))
        d.rounded_rectangle((344, block_y, 376, block_y + 32), radius=4, fill=_rgba("#FACC15", 252), outline=ol, width=2)
        # Wellbore shaft penetrating layered earth down to drill bit
        bit_y = lerp(630.0, 825.0, timeline_segment(t, 0.12, 0.78, ease_in_out_cubic))
        d.rectangle((328, surf_y + 8, 392, 910), fill=_rgba("#1E293B", 248), outline=_rgba("#94A3B8", 230), width=3)
        # Rotating helical stripes along drill string pipe
        d.rectangle((348, block_y + 32, 372, bit_y), fill=_rgba("#CBD5E1", 250), outline=ol, width=2)
        phase_px = int((t * 48.0) % 24)
        for sy in range(int(block_y + 42) + phase_px, int(bit_y - 6), 24):
            d.line((349, sy, 371, sy + 10), fill=_rgba("#334155", 230), width=3)
        # Detailed Tri-Cone Toothed Drill Bit visibly grinding sandstone!
        d.polygon([(340, bit_y), (380, bit_y), (360, bit_y + 34)], fill=_rgba("#F59E0B", 252), outline=ol, width=2)
        for tooth in range(3):
            tx = 345 + tooth * 14
            ty = bit_y + 14 + (tooth % 2) * 8
            d.ellipse((tx - 5, ty - 5, tx + 5, ty + 5), fill=_rgba("#334155", 252), outline=_rgba("#FDE047", 240))
        # Animated swirling rock cuttings & drilling mud flowing up annulus!
        for k in range(8):
            u = (t * 1.15 + k * 0.125) % 1.0
            cx_side = 337 if k % 2 == 0 else 383
            cy_mud = lerp(bit_y + 10, surf_y + 20, u)
            d.ellipse((cx_side - 4, cy_mud - 4, cx_side + 4, cy_mud + 4), fill=_rgba("#D97706" if k % 3 else "#38BDF8", 240))
        _pill(d, 540, bit_y + 10, "TRI-CONE DRILL BIT", "#0F172A", "#F59E0B")
        _pill(d, 540, 495, "MUD CIRCULATION", "#0F172A", "#38BDF8")
        return True

    if obj_id == "fpso_vessel":
        water_y = 585.0
        bob = 7.0 * math.sin(t * 2.8)
        vy = water_y + bob
        # Animated ocean FPSO hull (dark navy + crimson waterline + topside processing skids)
        d.polygon([
            (115, vy - 18), (610, vy - 26), (590, vy + 36), (138, vy + 36), (105, vy + 8)
        ], fill=_rgba("#1E293B", 252), outline=ol, width=3)
        d.polygon([(126, vy + 18), (598, vy + 18), (590, vy + 36), (138, vy + 36)], fill=_rgba("#C2410C", 250), outline=ol)
        # White accommodation superstructure & Helipad
        d.rounded_rectangle((490, vy - 95, 578, vy - 24), radius=4, fill=_rgba("#F1F5F9", 252), outline=ol, width=2)
        d.rounded_rectangle((568, vy - 68, 624, vy - 56), radius=3, fill=_rgba("#334155", 252), outline=_rgba("#FACC15", 240), width=2)
        # Topside yellow/blue processing separator & gas compression modules
        for mx, mw, mh, mcol in ((195, 58, 42, "#EAB308"), (268, 68, 52, "#38BDF8"), (352, 62, 46, "#F97316"), (426, 48, 38, "#10B981")):
            d.rounded_rectangle((mx, vy - 20 - mh, mx + mw, vy - 20), radius=4, fill=_rgba(mcol, 248), outline=ol, width=2)
        # Flare tower + flickering flame on bow
        d.line((150, vy - 20, 128, vy - 110), fill=_rgba("#94A3B8", 250), width=5)
        _draw_flare_flame(d, 128, vy - 110, 1.05, t)
        # Flexible subsea risers hanging from FPSO turret down to seabed manifold
        for ri in range(3):
            rx0 = 215 + ri * 28
            rx1 = 275 + ri * 52
            rpts = [(lerp(rx0, rx1, u), lerp(vy + 34, 895, u) + 32 * math.sin(u * math.pi)) for u in (0.0, 0.25, 0.5, 0.75, 1.0)]
            d.line(rpts, fill=_rgba("#F59E0B" if ri == 1 else "#475569", 245), width=6)
            for pu in range(3):
                fp = (t * 0.8 + pu * 0.33 + ri * 0.1) % 1.0
                fx = lerp(rx0, rx1, fp)
                fy = lerp(vy + 34, 895, fp) + 32 * math.sin(fp * math.pi)
                d.ellipse((fx - 5, fy - 5, fx + 5, fy + 5), fill=_rgba("#FDE047", 245))
        _pill(d, 360, 395, "FPSO PROCESSING DECK", "#0F172A", "#FACC15")
        _pill(d, 510, 770, "FLEXIBLE RISERS", "#0F172A", "#38BDF8")
        return True

    if obj_id == "subsea_wellhead_tree":
        # Bright yellow seabed Christmas Tree valve assembly + subsea manifold + export jumper
        sb_y = 875.0
        # Mudmat & protective yellow frame
        d.rounded_rectangle((220, sb_y - 18, 490, sb_y + 10), radius=4, fill=_rgba("#475569", 252), outline=ol, width=2)
        d.rounded_rectangle((260, sb_y - 195, 440, sb_y - 18), radius=8, fill=_rgba("#EAB308", 250), outline=ol, width=3)
        d.rounded_rectangle((285, sb_y - 175, 415, sb_y - 38), radius=6, fill=_rgba("#1E293B", 230), outline=ol, width=2)
        # Central vertical BOP spool & red/cyan valve actuators + animated ROV submarine inspecting tree!
        d.rectangle((334, sb_y - 235, 366, sb_y - 18), fill=_rgba("#94A3B8", 252), outline=ol, width=2)
        for vy_off, col in ((65, "#E11D48"), (115, "#38BDF8"), (155, "#F97316")):
            vy = sb_y - vy_off
            d.rounded_rectangle((296, vy - 12, 404, vy + 12), radius=5, fill=_rgba(col, 248), outline=ol, width=2)
            # Valve actuator spinning lever indicator
            ang = t * math.pi * 3.0 + vy_off
            d.line((350 - 24 * math.cos(ang), vy - 5 * math.sin(ang), 350 + 24 * math.cos(ang), vy + 5 * math.sin(ang)), fill=_rgba("#FFFFFF", 250), width=4)
        # Animated wellstream slugs climbing BOP spool + yellow ROV scanning from left
        for k in range(4):
            wy_p = lerp(sb_y - 24, sb_y - 220, (t * 0.9 + k * 0.25) % 1.0)
            d.ellipse((343, wy_p - 6, 357, wy_p + 6), fill=_rgba("#FACC15", 250), outline=ol, width=1)
        rov_x = lerp(85.0, 215.0, 0.5 + 0.5 * math.sin(t * math.pi * 1.4))
        rov_y = sb_y - 125.0 + 14.0 * math.cos(t * 4.2)
        d.rounded_rectangle((rov_x - 32, rov_y - 20, rov_x + 32, rov_y + 18), radius=7, fill=_rgba("#FACC15", 250), outline=ol, width=3)
        d.polygon([(rov_x + 32, rov_y), (rov_x + 115, rov_y - 26), (rov_x + 115, rov_y + 26)], fill=_rgba("#38BDF8", 68))
        # Export subsea flowline pulsing rightward
        d.rounded_rectangle((404, sb_y - 98, 700, sb_y - 72), radius=6, fill=_rgba("#64748B", 252), outline=ol, width=2)
        for k in range(6):
            px = lerp(415, 685, (t * 1.1 + k / 6.0) % 1.0)
            d.ellipse((px - 8, sb_y - 93, px + 8, sb_y - 77), fill=_rgba("#F59E0B", 252), outline=ol, width=1)
        _pill(d, 350, 565, "SUBSEA CHRISTMAS TREE", "#0F172A", "#FACC15")
        _pill(d, 560, 725, "SUBSEA EXPORT LINE", "#0F172A", "#38BDF8")
        return True

    if obj_id == "subsea_pipeline_flow":
        # Large detailed cutaway industrial pipeline with bolted flanges, valve & animated multiphase fluid flow!
        py0, py1 = 500.0, 610.0
        # External steel casing & cutaway dark interior core
        d.rectangle((24, py0 - 16, 696, py1 + 16), fill=_rgba("#64748B", 252), outline=ol, width=3)
        d.rectangle((24, py0 + 8, 696, py1 - 8), fill=_rgba("#1E293B", 252), outline=ol, width=2)
        # Bolted steel pipe flanges along span
        for fx in (135, 360, 585):
            d.rounded_rectangle((fx - 12, py0 - 28, fx + 12, py1 + 28), radius=4, fill=_rgba("#94A3B8", 252), outline=ol, width=3)
            for by in (py0 - 18, py0 + 18, py1 - 18, py1 + 18):
                d.ellipse((fx - 4, by - 4, fx + 4, by + 4), fill=_rgba("#334155", 252))
        # Animated crude oil liquid band + gas bubbles + flow chevrons moving left -> right
        d.rectangle((28, py0 + 46, 692, py1 - 10), fill=_rgba("#92400E", 235))
        d.rectangle((28, py0 + 10, 692, py0 + 46), fill=_rgba("#0F4C6E", 220))
        for k in range(12):
            u = (t * 0.85 + k / 12.0) % 1.0
            px = lerp(42, 678, u)
            # Crude slugs in lower half
            d.ellipse((px - 18, py0 + 52, px + 18, py1 - 18), fill=_rgba("#D97706", 242), outline=_rgba("#78350F", 220), width=1)
            # Gas bubbles rising in top gas stream
            gx = lerp(42, 678, (u + 0.04) % 1.0)
            d.ellipse((gx - 7, py0 + 18 + (k % 3) * 6, gx + 7, py0 + 32 + (k % 3) * 6), fill=_rgba("#7DD3FC", 235), outline=_rgba("#BAE6FD", 240))
        for ci in range(4):
            cx_a = lerp(95, 620, ((t * 0.7 + ci * 0.25) % 1.0))
            _arrow(d, cx_a - 28, (py0 + py1) * 0.5, cx_a + 18, (py0 + py1) * 0.5, "#FACC15", width=4, head=11)
        # Mechanical red valve wheel & live pressure gauge mounted atop center
        d.rectangle((245, py0 - 72, 275, py0 - 14), fill=_rgba("#94A3B8", 252), outline=ol, width=2)
        d.ellipse((216, py0 - 104, 304, py0 - 66), fill=_rgba("#DC2626", 252), outline=ol, width=3)
        d.line((230, py0 - 85, 290, py0 - 85), fill=_rgba("#FCA5A5", 240), width=4)
        # Pressure gauge right-of-valve
        gx_c, gy_c = 470.0, py0 - 84.0
        d.rectangle((gx_c - 6, gy_c + 24, gx_c + 6, py0 - 14), fill=_rgba("#94A3B8", 252), outline=ol, width=2)
        d.ellipse((gx_c - 34, gy_c - 34, gx_c + 34, gy_c + 34), fill=_rgba("#F8FAFC", 252), outline=ol, width=3)
        n_ang = -2.2 + 0.35 * math.sin(t * 7.5)
        d.line((gx_c, gy_c, gx_c + 22 * math.cos(n_ang), gy_c + 22 * math.sin(n_ang)), fill=_rgba("#DC2626", 252), width=3)
        _pill(d, 470, 355, "FLOW PRESSURE GAUGE", "#0F172A", "#38BDF8")
        _pill(d, 360, 705, "CRUDE OIL + GAS MULTIPHASE FLOW", "#0F172A", "#F59E0B")
        return True

    if obj_id == "oil_gas_separator":
        # 3-Phase Horizontal Separator Cutaway: Wellstream -> GAS (top) + OIL (mid) + WATER (bottom)
        vx0, vy0, vx1, vy1 = 105.0, 405.0, 615.0, 675.0
        # Steel support legs
        for lx in (175, 515):
            d.rectangle((lx, vy1 - 4, lx + 28, 765), fill=_rgba("#475569", 252), outline=ol, width=2)
        # Vessel outer shell & cutaway chamber
        d.rounded_rectangle((vx0, vy0, vx1, vy1), radius=76, fill=_rgba("#94A3B8", 252), outline=ol, width=4)
        d.rounded_rectangle((vx0 + 18, vy0 + 18, vx1 - 18, vy1 - 18), radius=60, fill=_rgba("#162336", 252), outline=ol, width=2)
        # Water settling layer bottom (cyan-blue), Crude oil middle layer (amber-brown), Gas dome top
        d.rounded_rectangle((vx0 + 22, 575, 455, vy1 - 22), radius=12, fill=_rgba("#1D6FA8", 235))
        oil_lvl = 505 + 8 * math.sin(t * 5.0)
        d.rounded_rectangle((vx0 + 22, oil_lvl, 455, 582), radius=8, fill=_rgba("#B45309", 242))
        d.rounded_rectangle((465, 540 - 6 * math.sin(t * 5.0), vx1 - 22, vy1 - 22), radius=12, fill=_rgba("#D97706", 242))
        # Animated surface ripple along oil-water & gas-oil interfaces
        wave_sep = [(lerp(vx0 + 28, 450, wi / 12.0), oil_lvl + 5 * math.sin(wi * 0.9 + t * 9.0)) for wi in range(13)]
        d.line(wave_sep, fill=_rgba("#FACC15", 230), width=3)
        # Internal weir baffle plate separating oil spillover
        d.rectangle((454, 518, 466, vy1 - 22), fill=_rgba("#CBD5E1", 252), outline=ol, width=2)
        # Demister pad & inlet deflector
        d.rectangle((148, 445, 162, 555), fill=_rgba("#64748B", 252), outline=ol, width=2)
        d.rectangle((500, 428, 542, 462), fill=_rgba("#475569", 230), outline=_rgba("#38BDF8", 220), width=2)
        # Inlet wellstream pipe left + animated rising/settling droplets (bold radii)
        d.rectangle((22, 480, vx0 + 24, 514), fill=_rgba("#64748B", 252), outline=ol, width=2)
        in_x = lerp(36, 134, (t * 1.4) % 1.0)
        _arrow(d, max(28, in_x - 36), 497, in_x, 497, "#F59E0B", width=6, head=13)
        for k in range(12):
            u = (t * 0.95 + k / 12.0) % 1.0
            if k % 3 == 0:  # rising gas bubbles
                gx = lerp(180, 515, u)
                gy = lerp(495, 434, u)
                d.ellipse((gx - 8, gy - 8, gx + 8, gy + 8), fill=_rgba("#7DD3FC", 245), outline=ol, width=1)
            elif k % 3 == 1:  # oil overflow droplets
                ox = lerp(180, 555, u)
                oy = 538 + 14 * math.sin(u * 6.0)
                d.ellipse((ox - 9, oy - 9, ox + 9, oy + 9), fill=_rgba("#FACC15", 248), outline=ol, width=1)
            else:  # water sinking
                wx = lerp(180, 410, u)
                wy = lerp(520, 628, u)
                d.ellipse((wx - 8, wy - 8, wx + 8, wy + 8), fill=_rgba("#60A5FA", 245), outline=ol, width=1)
        # Three distinct outlet pipes: GAS TOP, OIL RIGHT, WATER BOTTOM
        d.rectangle((505, 315, 539, vy0 + 18), fill=_rgba("#38BDF8", 245), outline=ol, width=2)
        _arrow(d, 522, 395, 522, 326, "#7DD3FC", width=4, head=11)
        d.rectangle((vx1 - 18, 595, 696, 625), fill=_rgba("#D97706", 248), outline=ol, width=2)
        _arrow(d, 610, 610, 682, 610, "#FACC15", width=4, head=11)
        d.rectangle((345, vy1 - 18, 379, 775), fill=_rgba("#2563EB", 248), outline=ol, width=2)
        _arrow(d, 362, 675, 362, 762, "#60A5FA", width=4, head=11)
        _pill(d, 522, 295, "GAS OUTLET", "#0F172A", "#38BDF8")
        _pill(d, 610, 558, "CRUDE OIL", "#0F172A", "#F59E0B")
        _pill(d, 362, 805, "WATER DRAIN", "#0F172A", "#60A5FA")
        return True

    if obj_id == "turbine_generator":
        # Industrial gas turbine driving generator & copper coil electrical grid
        d.rounded_rectangle((115, 420, 345, 620), radius=24, fill=_rgba("#475569", 252), outline=ol, width=3)
        # Spinning turbine blades on left
        tx_c, ty_c = 225.0, 520.0
        d.ellipse((tx_c - 64, ty_c - 64, tx_c + 64, ty_c + 64), fill=_rgba("#1E293B", 252), outline=_rgba("#38BDF8", 230), width=3)
        for bi in range(6):
            ang = bi * (math.pi / 3.0) + t * 14.0
            d.polygon([
                (tx_c, ty_c),
                (tx_c + 56 * math.cos(ang - 0.14), ty_c + 56 * math.sin(ang - 0.14)),
                (tx_c + 56 * math.cos(ang + 0.14), ty_c + 56 * math.sin(ang + 0.14)),
            ], fill=_rgba("#38BDF8", 240), outline=ol)
        d.ellipse((tx_c - 14, ty_c - 14, tx_c + 14, ty_c + 14), fill=_rgba("#FACC15", 252), outline=ol, width=2)
        # Drive shaft -> copper generator coils
        d.rectangle((345, 506, 415, 534), fill=_rgba("#CBD5E1", 252), outline=ol, width=2)
        d.rounded_rectangle((415, 435, 605, 605), radius=16, fill=_rgba("#1E3A5F", 252), outline=ol, width=3)
        for cx_c in range(445, 595, 34):
            d.rounded_rectangle((cx_c, 468, cx_c + 22, 572), radius=5, fill=_rgba("#D97706", 248), outline=ol, width=2)
        # Animated electric output pulse line
        e_prog = timeline_segment(t, 0.12, 0.78, ease_out_expo)
        pts = [(605, 520), (636, 488), (628, 528), (668, 494), (660, 536), (696, 515)]
        d.line(pts[:max(2, int(len(pts) * e_prog) + 1)], fill=_rgba("#FDE047", 252), width=5)
        _pill(d, 230, 665, "TURBINE ROTOR", "#0F172A", "#38BDF8")
        _pill(d, 510, 665, "POWER GENERATOR", "#0F172A", "#FACC15")
        return True

    if obj_id == "control_room_comparison":
        # Inspired by Ref Video 1 frames 6-7 & 10-12: Animated circular gauge + OFFSHORE vs ONSHORE cards
        cx_g, cy_g = 360.0, 410.0
        rad = 112.0
        d.ellipse((cx_g - rad - 10, cy_g - rad - 10, cx_g + rad + 10, cy_g + rad + 10),
                  fill=_rgba("#0F172A", 242), outline=_rgba("#334155", 230), width=3)
        prog = timeline_segment(t, 0.08, 0.68, ease_out_cubic)
        d.arc((cx_g - rad + 10, cy_g - rad + 10, cx_g + rad - 10, cy_g + rad - 10), -90, -90 + 280 * prog, fill=_rgba("#38BDF8", 252), width=14)
        val_txt = f"{int(round(prog * 100))}%"
        vf = _font(42, bold=True)
        tw = d.textlength(val_txt, font=vf)
        d.text((cx_g - tw * 0.5, cy_g - 26), val_txt, font=vf, fill=_rgba("#F8FAFC", 252))
        # Dual crisp comparison pills below gauge
        c_u = timeline_segment(t, 0.25, 0.45, spring_damped)
        _pill(d, 210, 610, "OFFSHORE YIELD", "#1D4ED8", "#93C5FD", alpha=int(240 * max(0.2, c_u)))
        _pill(d, 510, 610, "ONSHORE GRID", "#D97706", "#FDE047", alpha=int(240 * max(0.2, c_u)))
        return True

    return False


# ---------------------------------------------------------------------------
# Rich Illustrated Scientific Objects (Section 3.3C)
# ---------------------------------------------------------------------------

def _draw_illustrated_earth(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r: float,
    t: float,
    *,
    rot_offset: float = 0.0,
) -> None:
    """Draw a large recognizable illustrated cartoon Earth with continents, clouds & glow."""
    ol = _rgba(OUTLINE, 252)
    # Atmospheric glow halo rings
    for gr, ga in ((r + 18, 42), (r + 9, 86)):
        d.ellipse((cx - gr, cy - gr, cx + gr, cy + gr), fill=_rgba("#38BDF8", ga))
    # Ocean sphere
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_rgba("#1D6EC7", 254), outline=ol, width=3)

    # Continents shifting smoothly across globe curvature (analytically clipped inside sphere!)
    shift = (t * 0.35 + rot_offset) % 1.0
    # Normalized continent patches in [-0.8..0.8] local units
    land_patches = [
        [(-0.55, -0.52), (-0.25, -0.60), (-0.12, -0.35), (-0.22, -0.08), (-0.42, -0.10), (-0.58, -0.30)],
        [(-0.22, 0.05), (-0.02, 0.14), (0.04, 0.48), (-0.12, 0.68), (-0.28, 0.42)],
        [(0.18, -0.44), (0.56, -0.38), (0.64, -0.05), (0.45, 0.15), (0.20, 0.02), (0.14, -0.22)],
        [(0.28, 0.18), (0.55, 0.25), (0.46, 0.56), (0.24, 0.45)],
    ]
    dx_wrap = (shift - 0.5) * 0.48
    for p_idx, poly_norm in enumerate(land_patches):
        pts = []
        for nx, ny in poly_norm:
            sx = nx + dx_wrap
            # Soft spherical foreshortening clamp to radius*0.92
            dist = math.hypot(sx, ny)
            if dist > 0.90:
                sx *= 0.90 / dist
                ny *= 0.90 / dist
            pts.append((cx + sx * r, cy + ny * r))
        col_l = "#4CA65B" if p_idx != 2 else "#64AD52"
        d.polygon(pts, fill=_rgba(col_l, 240), outline=_rgba("#246032", 210))

    # Crisp swirling white cloud bands inside disk
    for ci, (cy_n, cw_n, ang) in enumerate(((-0.34, 0.52, -10), (0.12, 0.62, 5), (-0.56, 0.38, 12))):
        cl_x = cx + math.sin(t * 2.2 + ci) * r * 0.16
        cl_y = cy + cy_n * r
        cw = cw_n * r * 0.48
        d.rounded_rectangle((cl_x - cw, cl_y - 7, cl_x + cw, cl_y + 7), radius=7, fill=_rgba("#F1F5F9", 185))

    # Cel shadow crescent along lower-right terminator
    d.arc((cx - r + 8, cy - r + 8, cx + r - 8, cy + r - 8), 315, 115, fill=_rgba("#0A254D", 125), width=max(10, int(r * 0.24)))
    # Polar ice caps & specular highlight rim
    d.chord((cx - r * 0.56, cy - r, cx + r * 0.56, cy - r * 0.68), 195, 345, fill=_rgba("#F8FAFC", 215))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=ol, width=3)


def _draw_illustrated_satellite(
    d: ImageDraw.ImageDraw,
    sx: float,
    sy: float,
    scale: float,
    t: float,
    angle_rad: float = -0.35,
    *,
    solar_unfold: float = 1.0,
    dish_scan: bool = True,
    thruster_on: bool = False,
) -> None:
    """Draw a detailed illustrated cartoon satellite: gold MLI bus, twin gridded solar wings, dish & beam."""
    s = scale
    ol = _rgba(OUTLINE, 252)
    ow = max(2, int(round(2.0 * s)))
    ca, sa = math.cos(angle_rad), math.sin(angle_rad)

    def _rot(lx: float, ly: float) -> tuple[float, float]:
        return (sx + (lx * ca - ly * sa) * s, sy + (lx * sa + ly * ca) * s)

    def _poly(pts: list[tuple[float, float]], fill: str, stroke: str = OUTLINE) -> None:
        rpts = [_rot(x, y) for x, y in pts]
        d.polygon(rpts, fill=_rgba(fill, 252), outline=_rgba(stroke, 250))

    # Twin unfolding solar panel wings (deep blue photovoltaic arrays + silver grid lines)
    wing_span = 76.0 * max(0.25, solar_unfold)
    for side in (-1, 1):
        # Strut boom connecting bus to panel
        p0, p1 = _rot(side * 16, 0), _rot(side * (24 + wing_span), 0)
        d.line((p0, p1), fill=_rgba("#CBD5E1", 252), width=max(2, int(4 * s)))
        inner_x = side * 24
        outer_x = side * (24 + wing_span)
        _poly([(inner_x, -16), (outer_x, -16), (outer_x, 16), (inner_x, 16)], "#1E3A8A")
        # Bright blue cel bevel on wing + clean white-cyan cell grid lines
        _poly([(inner_x, -16), (outer_x, -16), (outer_x, 0), (inner_x, 0)], "#2563EB")
        for gx_i in range(1, 4):
            gx = lerp(inner_x, outer_x, gx_i / 4.0)
            d.line((_rot(gx, -16), _rot(gx, 16)), fill=_rgba("#93C5FD", 220), width=max(1, int(1.6 * s)))
        d.line((_rot(inner_x, 0), _rot(outer_x, 0)), fill=_rgba("#93C5FD", 220), width=max(1, int(1.6 * s)))
        rpts = [_rot(x, y) for x, y in [(inner_x, -16), (outer_x, -16), (outer_x, 16), (inner_x, 16)]]
        d.polygon(rpts, outline=ol, width=ow)

    # Central hexagonal thermal-foil gold/amber spacecraft bus + instrument lens
    _poly([(-18, -18), (18, -18), (22, 16), (-22, 16)], "#D97706")
    _poly([(-15, -18), (15, -18), (18, 4), (-18, 4)], "#FBBF24")
    _poly([(-11, -12), (11, -12), (11, 2), (-11, 2)], "#E2E8F0")
    bus_rpts = [_rot(x, y) for x, y in [(-18, -18), (18, -18), (22, 16), (-22, 16)]]
    d.polygon(bus_rpts, outline=ol, width=ow)

    # Parabolic white communication dish pointed toward Earth (bottom-side)
    dish_c = _rot(0, 26)
    dish_r = 16.0 * s
    d.ellipse((dish_c[0] - dish_r, dish_c[1] - dish_r * 0.55, dish_c[0] + dish_r, dish_c[1] + dish_r * 0.55),
              fill=_rgba("#F1F5F9", 252), outline=ol, width=ow)
    feed = _rot(0, 34)
    d.line((_rot(0, 16), feed), fill=ol, width=max(2, int(2.2 * s)))
    d.ellipse((feed[0] - 3 * s, feed[1] - 3 * s, feed[0] + 3 * s, feed[1] + 3 * s), fill=_rgba("#22D3EE", 252))

    # Animated RF signal arcs beaming down toward Earth
    if dish_scan:
        pulse = (t * 1.4) % 1.0
        for ri in range(3):
            rp = (pulse + ri * 0.33) % 1.0
            rad_s = (14 + rp * 34) * s
            bc = _rot(0, 36 + rp * 20)
            a_deg = int(math.degrees(angle_rad) + 90)
            d.arc((bc[0] - rad_s, bc[1] - rad_s, bc[0] + rad_s, bc[1] + rad_s),
                  a_deg - 28, a_deg + 28, fill=_rgba("#22D3EE", int(225 * (1.0 - rp))), width=max(2, int(2.5 * s)))

    # Optional tiny reaction-control thruster puff on top nozzle
    _poly([(-6, -24), (6, -24), (9, -18), (-9, -18)], "#64748B")
    if thruster_on and (int(t * 8.0) % 2 == 0):
        t_tip = _rot(0, -40)
        d.ellipse((t_tip[0] - 8 * s, t_tip[1] - 8 * s, t_tip[0] + 8 * s, t_tip[1] + 8 * s), fill=_rgba("#F97316", 220))


def draw_illustrated_scientific_object(
    d: ImageDraw.ImageDraw,
    obj_id: str,
    pal: dict[str, str],
    t: float,
    variant: str = "default",
    *,
    cx: float = 360.0,
    cy: float = 540.0,
    scale: float = 1.0,
) -> bool:
    """Draw a rich illustrated scientific object + process interaction."""
    ol = _rgba(OUTLINE, 250)

    if obj_id == "illustrated_earth_satellite_orbit":
        # Recognizable Earth center + Detailed Satellite orbiting along track + Gravity/Velocity vectors!
        ex, ey, er = cx, cy + 45.0, 138.0 * scale
        rx, ry = 265.0 * scale, 215.0 * scale
        # Orbital path dashed ellipse behind & in front of Earth
        d.ellipse((ex - rx, ey - ry, ex + rx, ey + ry), outline=_rgba("#38BDF8", 135), width=3)
        _draw_illustrated_earth(d, ex, ey, er, t, rot_offset=0.15)
        # Satellite gliding smoothly along orbital trajectory (-155 deg -> -25 deg across upper hemisphere)
        orb_ang = math.radians(lerp(-148.0, -24.0, ease_in_out_cubic(t)))
        sx = ex + rx * math.cos(orb_ang)
        sy = ey + ry * math.sin(orb_ang)
        # Orbital trail arc behind satellite
        trail_pts = [
            (ex + rx * math.cos(math.radians(lerp(-155.0, math.degrees(orb_ang), u))),
             ey + ry * math.sin(math.radians(lerp(-155.0, math.degrees(orb_ang), u))))
            for u in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
        ]
        d.line(trail_pts, fill=_rgba("#F5B942", 225), width=4)
        # Tangent velocity vector + inward gravity vector
        dx_t = -rx * math.sin(orb_ang)
        dy_t = ry * math.cos(orb_ang)
        mag_t = max(1e-5, math.hypot(dx_t, dy_t))
        vx, vy = (dx_t / mag_t) * 95.0, (dy_t / mag_t) * 95.0
        _arrow(d, sx, sy, sx + vx, sy + vy, "#22D3EE", width=5, head=13)
        gx_u, gy_u = (ex - sx) / max(1.0, math.hypot(ex - sx, ey - sy)), (ey - sy) / max(1.0, math.hypot(ex - sx, ey - sy))
        _arrow(d, sx, sy, sx + gx_u * 82.0, sy + gy_u * 82.0, "#F59E0B", width=5, head=13)
        _draw_illustrated_satellite(d, sx, sy, 0.96 * scale, t, angle_rad=orb_ang + math.pi * 0.5)
        _pill(d, sx + vx + 14, sy + vy - 18, "ORBITAL VELOCITY", "#0F172A", "#22D3EE", size=13)
        _pill(d, sx + gx_u * 68 - 32, sy + gy_u * 68 + 16, "GRAVITY", "#0F172A", "#F59E0B", size=13)
        return True

    if obj_id == "satellite_closeup_hardware":
        # Large close-up hero satellite unfolding solar wings & scanning Earth limb
        unfold = timeline_segment(t, 0.05, 0.45, spring_damped)
        sat_y = 470.0 + math.sin(t * 2.4) * 14.0
        _draw_illustrated_satellite(d, cx, sat_y, 2.05 * scale, t, angle_rad=-0.16, solar_unfold=0.35 + 0.65 * unfold, dish_scan=True)
        # Sunbeams hitting solar wings + zero-fuel thruster comparison badge
        for ray_x in (140, 210, 510, 580):
            d.line((ray_x - 36, 260, ray_x, 380), fill=_rgba("#FDE047", 95), width=3)
        _pill(d, 195, 290, "SOLAR ARRAYS", "#0F172A", "#38BDF8")
        _pill(d, 525, 290, "LOW FUEL USE", "#0F172A", "#F59E0B")
        _pill(d, 360, 745, "PARABOLIC DATA DISH", "#0F172A", "#22D3EE")
        return True

    if obj_id == "orbital_swing_physics_analogy":
        if variant == "spinning_top":
            # Spinning Top / Gyroscope demonstrating Angular Momentum
            tx, ty = cx, 610.0
            d.ellipse((tx - 150, ty - 26, tx + 150, ty + 26), outline=_rgba("#22D3EE", 200), width=4)
            # Tilted wobbling top cone + colorful stripes
            wob = 10.0 * math.sin(t * 6.0)
            d.polygon([(tx + wob, ty + 48), (tx - 78 + wob * 0.4, ty - 68), (tx + 78 + wob * 0.4, ty - 68)],
                      fill=_rgba("#F59E0B", 248), outline=ol, width=3)
            d.ellipse((tx - 82 + wob * 0.4, ty - 84, tx + 82 + wob * 0.4, ty - 50),
                      fill=_rgba("#38BDF8", 252), outline=ol, width=3)
            d.rounded_rectangle((tx - 12 + wob * 0.3, ty - 138, tx + 12 + wob * 0.3, ty - 76), radius=5,
                                fill=_rgba("#E11D48", 252), outline=ol, width=3)
            # Orbiting rotational momentum ring around top
            a_s = int((t * 320.0) % 360)
            d.arc((tx - 128, ty - 122, tx + 128, ty - 34), a_s, a_s + 210, fill=_rgba("#FDE047", 245), width=5)
            _pill(d, 360, 325, "ANGULAR MOMENTUM CONSERVATION", "#0F172A", "#F59E0B")
        elif variant == "rolling_ball_vacuum":
            # Top: Air Drag slows object; Bottom: Empty space vacuum keeps orbital speed
            d.rounded_rectangle((56, 290, 664, 515), radius=16, fill=_rgba("#1E293B", 232), outline=_rgba("#F97316", 220), width=3)
            bx_slow = lerp(120, 415, ease_out_expo(t))
            d.line((90, 445, 630, 445), fill=_rgba("#94A3B8", 220), width=4)
            d.ellipse((bx_slow - 24, 397, bx_slow + 24, 445), fill=_rgba("#F97316", 252), outline=ol, width=3)
            _arrow(d, bx_slow + 30, 420, bx_slow - 28, 420, "#EF4444", width=4, head=10)
            _pill(d, 360, 330, "ON EARTH: FRICTION SLOWS MOTION", "#0F172A", "#F97316")

            d.rounded_rectangle((56, 565, 664, 795), radius=16, fill=_rgba("#0B162C", 242), outline=_rgba("#22D3EE", 235), width=3)
            bx_vac = lerp(110, 595, t)
            d.line((100, 700, 610, 700), fill=_rgba("#22D3EE", 150), width=3)
            _draw_illustrated_satellite(d, bx_vac, 695, 0.78, t, angle_rad=0.0, dish_scan=False)
            _pill(d, 360, 605, "IN SPACE VACUUM: ZERO DRAG COASTING", "#0F172A", "#22D3EE")
        else:
            # Playground swing push analogy vs Orbital Curve
            ax, ay = 215.0, 295.0
            d.line((ax - 95, 660, ax, ay), fill=_rgba("#94A3B8", 252), width=6)
            d.line((ax + 95, 660, ax, ay), fill=_rgba("#64748B", 252), width=6)
            sw_ang = 0.55 * math.sin(t * 4.8)
            seat_x = ax + math.sin(sw_ang) * 215.0
            seat_y = ay + math.cos(sw_ang) * 215.0
            d.line((ax, ay, seat_x, seat_y), fill=_rgba("#E2E8F0", 240), width=4)
            d.rounded_rectangle((seat_x - 24, seat_y, seat_x + 24, seat_y + 12), radius=3, fill=_rgba("#F59E0B", 252), outline=ol, width=2)
            # Rider figure on swing
            d.ellipse((seat_x - 14, seat_y - 44, seat_x + 14, seat_y - 16), fill=_rgba("#F0C3A0", 252), outline=ol, width=2)
            d.rounded_rectangle((seat_x - 14, seat_y - 18, seat_x + 14, seat_y + 4), radius=4, fill=_rgba("#2563EB", 252), outline=ol, width=2)
            _arrow(d, seat_x, seat_y - 6, seat_x + 64 * math.cos(sw_ang), seat_y - 24 * math.sin(sw_ang), "#22C55E", width=5, head=12)
            # Orbital curve panel right
            d.rounded_rectangle((395, 315, 675, 665), radius=16, fill=_rgba("#0A1630", 240), outline=_rgba("#38BDF8", 230), width=3)
            _draw_illustrated_earth(d, 535, 555, 76, t)
            orb_p = lerp(-145.0, -35.0, t)
            sx = 535 + 115 * math.cos(math.radians(orb_p))
            sy = 555 + 102 * math.sin(math.radians(orb_p))
            _draw_illustrated_satellite(d, sx, sy, 0.52, t, angle_rad=math.radians(orb_p + 90), dish_scan=False)
            _pill(d, 215, 715, "SWING NEEDS PUSH", "#0F172A", "#22C55E")
            _pill(d, 535, 715, "ORBIT FALLS AROUND EARTH", "#0F172A", "#38BDF8")
        return True

    if obj_id == "petroleum_reservoir_cutaway":
        # Rich Geological Anticline Dome Cutaway with Caprock Seal, Gas Cap, Oil Zone, Water Aquifer & Wellbore!
        cap_pts = [(40, 620), (140, 530), (275, 455), (360, 438), (445, 455), (580, 530), (680, 620)]
        # Impermeable Caprock Dome arch above reservoir
        arch_outer = [(40, 575), (140, 485), (275, 412), (360, 395), (445, 412), (580, 485), (680, 575)]
        d.polygon(arch_outer + list(reversed(cap_pts)), fill=_rgba("#475569", 252), outline=ol)
        # 3-Zone hydrocarbon trap interior: GAS (top golden) -> OIL (middle rich dark amber) -> WATER (bottom ocean blue)
        d.polygon([(140, 530), (275, 455), (360, 438), (445, 455), (580, 530), (580, 625), (140, 625)],
                  fill=_rgba("#FDE047", 235), outline=ol)
        d.rectangle((100, 560, 620, 675), fill=_rgba("#92400E", 246), outline=ol, width=2)
        d.rectangle((80, 675, 640, 790), fill=_rgba("#1D4ED8", 245), outline=ol, width=2)
        # Re-clip outer dome borders so zones sit inside anticlinal fold!
        d.polygon([(0, 400), (40, 575), (140, 485), (275, 412), (360, 395), (445, 412), (580, 485), (680, 575), (720, 400), (720, 810), (640, 810), (640, 625), (120, 625), (120, 810), (0, 810)],
                  fill=_rgba("#8B6D52", 120))
        # Surface wellhead derrick + animated pumpjack + cased wellbore down through oil zone
        d.polygon([(332, 265), (355, 195), (365, 195), (388, 265)], outline=_rgba("#E11D48", 248), width=4)
        tilt_w = 0.28 * math.sin(t * math.pi * 2.0)
        d.line((320, 224 - 28 * math.sin(tilt_w), 400, 224 + 28 * math.sin(tilt_w)), fill=_rgba("#F59E0B", 252), width=6)
        d.rectangle((348, 265, 372, 650), fill=_rgba("#334155", 252), outline=_rgba("#CBD5E1", 240), width=2)
        # Animated hydrocarbon droplets flowing into wellbore perforations and rising upward + gas-oil migration arrows!
        for k in range(10):
            u = (t * 1.05 + k * 0.1) % 1.0
            py = lerp(642, 268, u)
            d.ellipse((352, py - 8, 368, py + 8), fill=_rgba("#F59E0B" if k % 2 else "#FDE047", 252), outline=ol, width=1)
        ax_sweep = lerp(155, 336, (t * 1.1) % 1.0)
        bx_sweep = lerp(565, 384, (t * 1.1) % 1.0)
        _arrow(d, ax_sweep, 615, ax_sweep + 42, 615, "#FACC15", width=5, head=11)
        _arrow(d, bx_sweep, 615, bx_sweep - 42, 615, "#FACC15", width=5, head=11)
        # Rising water aquifer drive front wave
        aq_y = lerp(692, 666, t)
        d.line(
            [(lerp(95, 625, xi / 15.0), aq_y + 5 * math.sin(xi * 0.9 + t * 8.0)) for xi in range(16)],
            fill=_rgba("#93C5FD", 240),
            width=4,
        )
        _pill(d, 175, 415, "IMPERMEABLE CAPROCK", "#0F172A", "#94A3B8", size=13)
        _pill(d, 215, 520, "GAS CAP", "#0F172A", "#FDE047", size=14)
        _pill(d, 525, 615, "OIL ZONE", "#0F172A", "#F59E0B", size=14)
        _pill(d, 360, 735, "WATER AQUIFER", "#0F172A", "#60A5FA", size=14)
        return True

    if obj_id == "reservoir_porous_rock_macro":
        # Circular magnified geological lens: sandstone mineral grains + oil/gas droplets squeezing through pores
        lcx, lcy, lrad = cx, 535.0, 235.0
        d.ellipse((lcx - lrad - 12, lcy - lrad - 12, lcx + lrad + 12, lcy + lrad + 12),
                  fill=_rgba("#475569", 240), outline=_rgba("#F59E0B", 240), width=5)
        d.ellipse((lcx - lrad, lcy - lrad, lcx + lrad, lcy + lrad), fill=_rgba("#1C2736", 252), outline=ol, width=2)
        # Packed rounded sandstone grains
        grains = [
            (-115, -80, 44), (-20, -110, 48), (85, -90, 46), (145, -15, 40),
            (-135, 18, 46), (-38, 12, 42), (65, 22, 48), (-85, 115, 44),
            (18, 118, 48), (118, 102, 42),
        ]
        for gx, gy, gr in grains:
            d.ellipse((lcx + gx - gr, lcy + gy - gr, lcx + gx + gr, lcy + gy + gr),
                      fill=_rgba("#C69052", 248), outline=ol, width=3)
            d.arc((lcx + gx - gr + 6, lcy + gy - gr + 6, lcx + gx + gr - 6, lcy + gy + gr - 6),
                  200, 310, fill=_rgba("#ECC88F", 180), width=4)
        # Animated oil & gas droplets migrating rightward through winding pore throats!
        for k in range(12):
            u = (t * 0.85 + k / 12.0) % 1.0
            px = lerp(lcx - 185, lcx + 185, u)
            py = lcy - 54 + (k % 3 - 1) * 58 + 20 * math.sin(u * 9.0 + k)
            r_drop = 14 if k % 2 else 12
            d.ellipse((px - r_drop, py - r_drop, px + r_drop, py + r_drop),
                      fill=_rgba("#F59E0B" if k % 2 else "#38BDF8", 250), outline=ol, width=2)
        _arrow(d, lcx - 120 + 60 * ((t * 1.2) % 1.0), lcy - 4, lcx - 40 + 60 * ((t * 1.2) % 1.0), lcy - 4, "#FACC15", width=4, head=10)
        _pill(d, 360, 815, "SANDSTONE PORES & HYDROCARBON MIGRATION", "#0F172A", "#F59E0B", size=14)
        return True

    if obj_id == "reservoir_drive_comparison":
        # Split cutaway comparing GAS-CAP DRIVE vs WATER DRIVE
        d.rounded_rectangle((36, 305, 348, 795), radius=16, fill=_rgba("#241F1B", 245), outline=_rgba("#FDE047", 230), width=3)
        exp_g = timeline_segment(t, 0.1, 0.8, ease_in_out_cubic)
        d.rectangle((56, 365, 328, 445 + 75 * exp_g), fill=_rgba("#FDE047", 225), outline=ol)
        d.rectangle((56, 445 + 75 * exp_g, 328, 690), fill=_rgba("#B45309", 245), outline=ol)
        _arrow(d, 192, 395, 192, 480 + 40 * exp_g, "#F97316", width=5, head=11)
        _pill(d, 192, 745, "GAS-CAP DRIVE", "#0F172A", "#FDE047", size=15)

        d.rounded_rectangle((372, 305, 684, 795), radius=16, fill=_rgba("#1B2430", 245), outline=_rgba("#38BDF8", 230), width=3)
        rise_w = timeline_segment(t, 0.1, 0.8, ease_in_out_cubic)
        d.rectangle((392, 395, 664, 620 - 65 * rise_w), fill=_rgba("#B45309", 245), outline=ol)
        d.rectangle((392, 620 - 65 * rise_w, 664, 700), fill=_rgba("#1D6EC7", 245), outline=ol)
        _arrow(d, 528, 675, 528, 575 - 40 * rise_w, "#38BDF8", width=5, head=11)
        _pill(d, 528, 745, "WATER DRIVE", "#0F172A", "#38BDF8", size=15)
        return True

    if obj_id == "seismic_fault_rupture_illustrated":
        # Rich illustrated geological crust cutaway + angled fault rupture + P & S waves shaking city buildings
        surf_y = 480.0
        rupture = timeline_segment(t, 0.24, 0.28, spring_damped)
        slip = 26.0 * rupture
        shake = 12.0 * math.sin(t * 34.0) * math.exp(-max(0.0, t - 0.30) * 3.8) if t > 0.26 else 0.0
        # Hanging wall (left) & Footwall (right) layered rocks
        d.polygon([(0, surf_y - slip * 0.4), (395, surf_y - slip * 0.4), (275, 920), (0, 920)],
                  fill=_rgba("#8C6747", 250), outline=ol)
        d.polygon([(0, surf_y + 125 - slip * 0.4), (345, surf_y + 125 - slip * 0.4), (275, 920), (0, 920)],
                  fill=_rgba("#4E4142", 250), outline=ol)
        d.polygon([(395, surf_y + slip * 0.4), (720, surf_y + slip * 0.4), (720, 920), (275, 920)],
                  fill=_rgba("#A3784E", 250), outline=ol)
        d.polygon([(345, surf_y + 125 + slip * 0.4), (720, surf_y + 125 + slip * 0.4), (720, 920), (275, 920)],
                  fill=_rgba("#594945", 250), outline=ol)
        # Glowing fault plane fracture
        d.line((395, surf_y - slip * 0.4, 275, 920), fill=_rgba("#EF4444", 248), width=6)
        _arrow(d, 110, 675, 255, 675, "#F97316", width=5, head=13)
        _arrow(d, 610, 675, 465, 675, "#F97316", width=5, head=13)
        # Swaying cartoon buildings on fault sides
        for bx, bw, bh, c_b in ((95, 58, 96, "#475569"), (175, 64, 128, "#64748B"), (470, 62, 114, "#475569"), (555, 54, 88, "#334155")):
            by = surf_y + (-slip * 0.4 if bx < 360 else slip * 0.4)
            sw = shake * (bh / 115.0)
            d.polygon([(bx, by), (bx + bw, by), (bx + bw + sw, by - bh), (bx + sw, by - bh)], fill=_rgba(c_b, 250), outline=ol)
        # Hypocenter + P-wave (cyan fast) + S-wave (orange shear) rings
        hx, hy = 335.0, 690.0
        d.ellipse((hx - 14, hy - 14, hx + 14, hy + 14), fill=_rgba("#FACC15", 252), outline=ol, width=3)
        if t > 0.20:
            wu = clamp01((t - 0.20) / 0.78)
            for rk in range(3):
                pr = ((wu * 1.4 + rk * 0.24) % 1.0) * 410.0
                d.ellipse((hx - pr, hy - pr, hx + pr, hy + pr), outline=_rgba("#22D3EE", int(230 * (1.0 - pr / 420.0))), width=4)
            sr = max(12.0, wu * 290.0)
            d.ellipse((hx - sr, hy - sr, hx + sr, hy + sr), outline=_rgba("#F97316", int(240 * (1.0 - wu * 0.45))), width=6)
        _pill(d, 175, 295, "P-WAVES (FAST)", "#0F172A", "#22D3EE")
        _pill(d, 545, 295, "S-WAVES (SHEAR)", "#0F172A", "#F97316")
        return True

    if obj_id == "seismic_particle_mechanics_illustrated":
        # Rough.js-style hand-drawn sketch containers + P-wave compressional vs S-wave transverse rock particles!
        rough_rect(d, 48, 255, 672, 545, fill_hex="#132238", stroke_hex="#22D3EE", width=3, hachure=False, seed=11)
        _pill(d, 360, 290, "P-WAVE: PUSH-PULL COMPRESSION", "#0F172A", "#22D3EE", size=15)
        for r in range(3):
            for c in range(10):
                bx = 112 + c * 54
                by = 350 + r * 44
                dx = 15.0 * math.sin(c * 0.85 - t * 14.0)
                col_c = "#FACC15" if math.cos(c * 0.85 - t * 14.0) > 0.35 else "#38BDF8"
                d.ellipse((bx + dx - 9, by - 9, bx + dx + 9, by + 9), fill=_rgba(col_c, 245), outline=ol, width=2)
        _arrow(d, 130, 505, 590, 505, "#22D3EE", width=4, head=12)

        rough_rect(d, 48, 575, 672, 865, fill_hex="#221922", stroke_hex="#F97316", width=3, hachure=False, seed=29)
        _pill(d, 360, 610, "S-WAVE: SIDEWAYS / UP-DOWN SHEAR", "#0F172A", "#F97316", size=15)
        for r in range(3):
            for c in range(10):
                bx = 112 + c * 54
                by = 670 + r * 44
                dy = 22.0 * math.sin(c * 0.72 - t * 9.5)
                d.ellipse((bx - 9, by + dy - 9, bx + 9, by + dy + 9), fill=_rgba("#F97316", 245), outline=ol, width=2)
        _arrow(d, 130, 825, 590, 825, "#F97316", width=4, head=12)
        return True

    if obj_id == "seismic_station_seismograph_illustrated":
        # Cartoon hillside seismic monitoring station + animated rotating seismograph paper drum
        d.rounded_rectangle((56, 265, 664, 515), radius=16, fill=_rgba("#0F172A", 242), outline=_rgba("#22D3EE", 230), width=3)
        d.line((88, 390, 632, 390), fill=_rgba("#334155", 200), width=2)
        pts = []
        for k in range(88):
            u = k / 87.0
            x = lerp(92, 628, u)
            amp = 3.0 if u < 0.22 else (24.0 * math.exp(-((u - 0.32) * 4.5) ** 2) + 8.0 if u < 0.52 else 74.0 * math.exp(-max(0.0, u - 0.56) * 3.8))
            pts.append((x, 390 + amp * math.sin(u * 92.0)))
        vis_n = max(2, int(len(pts) * clamp01(t * 1.05)))
        d.line(pts[:vis_n], fill=_rgba("#FACC15", 252), width=3)
        tip = pts[vis_n - 1]
        d.ellipse((tip[0] - 6, tip[1] - 6, tip[0] + 6, tip[1] + 6), fill=_rgba("#EF4444", 252), outline=ol)
        _pill(d, 250, 302, "P-ARRIVAL", "#0F172A", "#22D3EE", size=14)
        _pill(d, 475, 302, "S-ARRIVAL SPIKE", "#0F172A", "#F97316", size=14)
        # Illustrated field monitoring station + buried borehole sensor below
        d.polygon([(80, 695), (360, 645), (640, 695), (640, 880), (80, 880)], fill=_rgba("#557A44", 245), outline=ol)
        d.polygon([(80, 725), (640, 725), (640, 880), (80, 880)], fill=_rgba("#6C503A", 250), outline=ol)
        # Sensor hut + solar panel
        d.rounded_rectangle((285, 585, 435, 665), radius=8, fill=_rgba("#E2E8F0", 252), outline=ol, width=3)
        d.polygon([(275, 585), (360, 545), (445, 585)], fill=_rgba("#1E3A8A", 252), outline=ol)
        d.line((360, 665, 360, 825), fill=_rgba("#94A3B8", 252), width=6)
        d.rounded_rectangle((344, 805, 376, 845), radius=5, fill=_rgba("#22D3EE", 252), outline=ol, width=2)
        _pill(d, 540, 795, "BOREHOLE SENSOR", "#0F172A", "#22D3EE", size=14)
        return True

    return False
