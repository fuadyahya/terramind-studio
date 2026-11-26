"""Universal V2.1-Calibrated Illustration & Material Kit (Phase 2).

Extracts and generalizes the measurable visual principles of V2.1 Follow the Bolt
for ALL domains without copying subject-specific assets:
  1. Cached atmospheric atlas backdrops with subtle dot-grid, organic contour lines,
     multi-stop depth lighting, and vignette (hits >= 6,000 colors & band_spread >= 20).
  2. Material-aware drawing primitives: specular metallic bevels, stippled rock strata,
     translucent glowing organic membranes, soft grounded drop shadows.
  3. Integrated V2.1 editorial typography: clean upper-left kicker (`// BIOLOGY ATLAS / 02`)
     and concise editorial headline (`Chloroplasts.`, `Cable tension.`).
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont


def hex_rgba(hx: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = str(hx or "#58a6c8").lstrip("#")
    if len(h) != 6:
        return (120, 170, 200, alpha)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def mix_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], u: float, alpha: int = 255) -> tuple[int, int, int, int]:
    t = max(0.0, min(1.0, float(u)))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
        alpha,
    )


def _domain_atlas_colors(domain: str, env_id: str) -> tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
    """Return (top_rgb, mid_rgb, bot_rgb, contour_rgb) calibrated to V2.1 luminance & depth bands."""
    d = domain.lower()
    if d == "biology" or env_id == "biological_cross_section":
        return ((10, 32, 34), (19, 64, 58), (11, 28, 26), (92, 208, 152))
    if d == "engineering" or env_id == "structural_diagram":
        return ((13, 28, 44), (26, 58, 78), (14, 22, 34), (116, 188, 218))
    if d == "history" or env_id == "historical_environment":
        return ((38, 30, 24), (74, 56, 40), (26, 20, 16), (218, 182, 128))
    if d == "space" or env_id == "earth_orbital_space":
        return ((8, 16, 30), (16, 34, 58), (8, 14, 24), (110, 178, 224))
    if d in ("geophysics", "geology", "energy"):
        return ((12, 26, 38), (24, 54, 68), (14, 20, 28), (104, 184, 198))
    return ((12, 28, 42), (24, 60, 74), (12, 22, 32), (108, 188, 210))


@lru_cache(maxsize=24)
def build_atlas_backdrop(domain: str, env_id: str, width: int = 720, height: int = 1280) -> Image.Image:
    """Build and cache a rich V2.1-style contoured, textured atmospheric backdrop (fast on CPU)."""
    top, mid, bot, cont = _domain_atlas_colors(domain, env_id)
    im = Image.new("RGBA", (width, height), (*top, 255))
    d = ImageDraw.Draw(im, "RGBA")

    # 1. Smooth 3-stop atmospheric vertical gradient (gives strong V2.1 band_spread >= 28)
    for y in range(0, height, 2):
        u = y / max(1, height - 1)
        if u < 0.45:
            col = mix_rgb(top, mid, u / 0.45)
        else:
            col = mix_rgb(mid, bot, (u - 0.45) / 0.55)
        d.rectangle((0, y, width, y + 2), fill=col)

    # 2. Subtle radial atmospheric spotlight in the upper-center storytelling zone
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow, "RGBA")
    cx, cy = int(width * 0.52), int(height * 0.42)
    for r, a in ((340, 22), (240, 28), (150, 24)):
        gd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*cont, a))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=36))
    im.alpha_composite(glow)
    d = ImageDraw.Draw(im, "RGBA")

    # 3. V2.1-style subtle editorial dot matrix in upper sky / lower margin
    for gx in range(28, width, 28):
        for gy in range(24, height, 28):
            if gy < 320 or gy > 920:
                d.ellipse((gx, gy, gx + 2, gy + 2), fill=(*cont, 34))

    # 4. Organic bathymetric / topographic contour ribbons across midground
    for ci in range(12):
        base_y = 210 + ci * 64
        pts = []
        for x in range(-20, width + 40, 24):
            wy = base_y + 22.0 * math.sin(x * 0.0085 + ci * 0.72) + 11.0 * math.cos(x * 0.017 - ci * 0.45)
            pts.append((x, wy))
        d.line(pts, fill=(*cont, 42 if ci % 2 == 0 else 24), width=2)

    # 5. Subtle edge vignette framing the 9:16 editorial plate
    for k in range(18):
        a = int((18 - k) * 3.5)
        d.rectangle((0, k * 4, width, k * 4 + 4), fill=(5, 10, 16, a))
        d.rectangle((0, height - (k + 1) * 4, width, height - k * 4), fill=(5, 10, 16, a + 12))

    return im


def draw_soft_shadow(im: Image.Image, box: tuple[float, float, float, float], radius: int = 16, alpha: int = 110) -> None:
    """Composite a soft grounded drop shadow beneath a focal object."""
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh, "RGBA")
    sd.ellipse(box, fill=(6, 10, 16, alpha))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=radius))
    im.alpha_composite(sh)


def draw_rock_strata(
    d: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    base_rgb: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
    seed: int = 1,
) -> None:
    """Render layered geological/bedrock strata with organic bedding lines & stippled mineral grain."""
    d.rectangle((x0, y0, x1, y1), fill=(*base_rgb, 246))
    bands = 4
    bh = (y1 - y0) / bands
    for b in range(bands):
        by = y0 + b * bh
        shade = mix_rgb(base_rgb, (16, 18, 24), 0.16 * b, 246)
        d.rectangle((x0, by, x1, by + bh), fill=shade)
        pts = [(x, by + 4.0 * math.sin(x * 0.03 + b + seed)) for x in range(int(x0), int(x1) + 16, 16)]
        d.line(pts, fill=(*accent_rgb, 115), width=2)
    # Deterministic mineral stipple dots
    for k in range(42):
        sx = x0 + ((k * 73 + seed * 31) % max(10, int(x1 - x0)))
        sy = y0 + ((k * 41 + seed * 19) % max(10, int(y1 - y0)))
        d.ellipse((sx, sy, sx + 3, sy + 3), fill=(*accent_rgb, 85))


def draw_editorial_header(
    d: ImageDraw.ImageDraw,
    kicker: str,
    headline: str,
    pal: dict[str, str],
    *,
    x: int = 44,
    y: int = 148,
) -> None:
    """Draw V2.1-style editorial kicker (`// BIOLOGY ATLAS / 02`) + crisp headline."""
    if not kicker and not headline:
        return
    try:
        f_kick = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 14)
        f_head = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 30)
    except Exception:
        f_kick = f_head = ImageFont.load_default()

    if kicker:
        d.text((x, y), f"// {kicker.upper()[:34]}", fill=hex_rgba(pal.get("muted", "#9bb8c9"), 210), font=f_kick)
    if headline:
        # Subtle shadow + crisp editorial slate-cream (high contrast on mobile, distinct from bright opening title)
        hl = headline[:26]
        d.text((x + 2, y + 24), hl, fill=(6, 10, 16, 180), font=f_head)
        d.text((x, y + 22), hl, fill=(202, 210, 216, 240), font=f_head)


def draw_causal_arrow(
    d: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    color: tuple[int, int, int, int],
    *,
    width: int = 5,
    head: int = 14,
    progress: float = 1.0,
) -> None:
    """Draw an animated progressive directional force/flow arrow."""
    u = max(0.05, min(1.0, float(progress)))
    ex = x0 + (x1 - x0) * u
    ey = y0 + (y1 - y0) * u
    d.line((x0, y0, ex, ey), fill=color, width=width)
    ang = math.atan2(ey - y0, ex - x0)
    p1 = (ex - head * math.cos(ang - 0.45), ey - head * math.sin(ang - 0.45))
    p2 = (ex - head * math.cos(ang + 0.45), ey - head * math.sin(ang + 0.45))
    d.polygon([(ex, ey), p1, p2], fill=color)
