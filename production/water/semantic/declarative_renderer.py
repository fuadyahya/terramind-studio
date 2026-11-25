"""Deterministic Universal Declarative Scene Renderer (Stage 4).

Connects declarative SceneGraphs to the existing Illustrated Atlas renderer:
- Calls existing specialized renderers (`cinematic_2d.render_cinematic_shot`) when bound.
- Composes genuinely new topics directly from reusable environment, object,
  relationship, animation, and camera primitives.
"""
from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from production.water import cinematic_2d
from production.water.semantic.scene_graph import SceneGraph, SceneObject


DEFAULT_PALETTE: dict[str, str] = {
    "bg_top": "#0f1722",
    "bg_bot": "#1a2433",
    "surface": "#263447",
    "primary": "#58a6c8",
    "secondary": "#e6b450",
    "accent": "#e06c4d",
    "ink": "#eef3f8",
    "muted": "#8fa2b8",
    "grid": "#33475b",
}


def _hex_rgba(hx: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = hx.lstrip("#")
    if len(h) != 6:
        return (180, 200, 220, alpha)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def _camera_offset(movement: str, t: float, layer: int, intensity: float, parallax: float) -> tuple[float, float, float]:
    """Return deterministic (dx, dy, scale_factor) for a given layer at normalized time t."""
    depth_mult = 0.45 + 0.35 * layer * parallax
    u = max(0.0, min(1.0, float(t)))
    if movement == "pan_right":
        return (-48.0 * u * depth_mult, 0.0, 1.0)
    if movement == "pan_left":
        return (48.0 * u * depth_mult, 0.0, 1.0)
    if movement in ("push_in", "zoom_in"):
        return (0.0, 0.0, 1.0 + intensity * u)
    if movement in ("pull_out", "zoom_out"):
        return (0.0, 0.0, 1.0 + intensity * (1.0 - u))
    if movement == "tracking":
        return (30.0 * math.sin(u * math.pi) * depth_mult, -12.0 * u * depth_mult, 1.0 + 0.04 * u)
    return (0.0, 0.0, 1.0)


def _draw_environment(d: ImageDraw.ImageDraw, env_id: str, pal: dict[str, str], w: int, h: int, t: float) -> None:
    """Render deterministic layered environment backdrop."""
    top = _hex_rgba(pal["bg_top"])
    bot = _hex_rgba(pal["bg_bot"])
    for y in range(0, h, 8):
        f = y / max(1, h)
        r = int(top[0] + (bot[0] - top[0]) * f)
        g = int(top[1] + (bot[1] - top[1]) * f)
        b = int(top[2] + (bot[2] - top[2]) * f)
        d.rectangle((0, y, w, y + 8), fill=(r, g, b, 255))

    if env_id == "biological_cross_section":
        # Sunlit emerald-teal botanical cutaway background
        d.rectangle((0, 0, w, 460), fill=(18, 44, 48, 175))
        d.ellipse((520, 120, 660, 260), fill=_hex_rgba(pal["secondary"], 70))
        d.rounded_rectangle((46, 290, w - 46, 900), radius=42, fill=(22, 62, 46, 235), outline=_hex_rgba("#6fd39b", 220), width=4)
    elif env_id == "historical_environment":
        # Warm parchment-stone sunlit horizon for historical reconstructions
        d.rectangle((0, 0, w, 620), fill=(48, 38, 28, 160))
        d.polygon([(0, 620), (180, 510), (390, 560), (580, 495), (w, 555), (w, 650), (0, 650)], fill=(78, 60, 42, 225))
        d.rectangle((0, 620, w, 960), fill=(58, 44, 32, 245))
    elif env_id == "earth_orbital_space":
        # Deep starfield
        for k in range(36):
            sx = (k * 97 + 43) % w
            sy = (k * 131 + 19) % 900
            d.ellipse((sx, sy, sx + 3, sy + 3), fill=_hex_rgba(pal["ink"], 170))
    elif env_id in ("subsurface_crust", "subsurface_geological_cross_section"):
        d.rectangle((0, 460, w, 620), fill=(54, 42, 34, 240))
        d.rectangle((0, 620, w, 780), fill=(42, 33, 38, 245))
        d.rectangle((0, 780, w, 960), fill=(62, 30, 28, 248))
        d.line((0, 460, w, 460), fill=_hex_rgba(pal["secondary"], 200), width=4)
    elif env_id in ("urban_valley", "structural_diagram"):
        d.polygon([(0, 680), (140, 540), (320, 610), (540, 520), (w, 600), (w, 720), (0, 720)], fill=_hex_rgba(pal["surface"], 190))
        d.rectangle((0, 680, w, 950), fill=(30, 25, 34, 245))
    else:
        # Clean grid lines for general explanatory diagrams
        for gx in range(60, w, 90):
            d.line((gx, 180, gx, 940), fill=_hex_rgba(pal["grid"], 55), width=1)
        for gy in range(200, 940, 90):
            d.line((40, gy, w - 40, gy), fill=_hex_rgba(pal["grid"], 55), width=1)


def _draw_primitive_object(
    d: ImageDraw.ImageDraw,
    obj: SceneObject,
    pal: dict[str, str],
    w: int,
    h: int,
    t: float,
    cam_dx: float,
    cam_dy: float,
    cam_scale: float,
    parent_offsets: dict[str, tuple[float, float]],
) -> tuple[float, float]:
    """Render one reusable SceneObject primitive and return its computed (dx, dy) for child relationships."""
    cx = obj.position[0] * w + cam_dx
    cy = obj.position[1] * h + cam_dy
    for rel in obj.relationships:
        if rel.type in ("attached_to", "connected_to", "following", "inside", "causing_movement_in") and rel.target in parent_offsets:
            px, py = parent_offsets[rel.target]
            cx += px * rel.strength
            cy += py * rel.strength

    anim = obj.animation
    amp = float(anim.amplitude)
    freq = float(anim.frequency)
    phase = float(anim.phase)
    dx, dy = 0.0, 0.0

    if anim.type == "oscillation":
        dx = 26.0 * amp * math.sin(t * 12.0 * freq + phase)
    elif anim.type == "translation":
        dx = 95.0 * amp * anim.direction[0] * (t - 0.5)
        dy = 95.0 * amp * anim.direction[1] * (t - 0.5)
    elif anim.type == "wave_propagation":
        dy = 16.0 * amp * math.sin(t * 10.0 * freq + phase)
    elif anim.type == "particle_motion":
        dx = 60.0 * amp * ((t * freq + phase) % 1.0 - 0.5)

    cx += dx
    cy += dy
    sc = obj.scale * cam_scale
    prim = _hex_rgba(pal["primary"], 240)
    sec = _hex_rgba(pal["secondary"], 240)
    acc = _hex_rgba(pal["accent"], 240)
    ink = _hex_rgba(pal["ink"], 240)
    surf = _hex_rgba(pal["surface"], 245)

    p = obj.primitive
    if p == "buildings":
        for bi, (ox, bw, bh) in enumerate(((-180, 68, 220), (-86, 78, 300), (14, 84, 340), (118, 74, 260))):
            sway = dx * (bh / 260.0) * math.cos(bi * 0.5)
            bx = cx + ox * sc
            by = cy
            d.polygon(
                [(bx, by), (bx + bw * sc, by), (bx + bw * sc + sway, by - bh * sc), (bx + sway, by - bh * sc)],
                fill=surf, outline=prim,
            )
            for wy in range(int(by - bh * sc + 18), int(by - 20), 26):
                frac = (by - wy) / max(1.0, bh * sc)
                d.rectangle((bx + 14 + sway * frac, wy, bx + 26 + sway * frac, wy + 13), fill=sec)
    elif p == "chloroplast":
        # Detailed illustrated plant cell / chloroplast with thylakoid stacks, photons, CO2/H2O -> O2/Glucose
        rx, ry = 220 * sc, 130 * sc
        d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(32, 110, 68, 240), outline=_hex_rgba("#90f0b4", 240), width=5)
        for gi in (-110, 0, 110):
            for st in range(4):
                sy = cy - 42 + st * 22
                d.rounded_rectangle((cx + gi - 36, sy, cx + gi + 36, sy + 14), radius=6, fill=(46, 152, 88, 245), outline=_hex_rgba("#b8ffd0", 210), width=2)
        # Animated sunlight rays hitting thylakoids
        for k in range(4):
            u = (t * 1.4 + k * 0.25) % 1.0
            px0, py0 = cx - 180 + k * 90, cy - 260
            px1, py1 = cx - 100 + k * 65, cy - 45
            mx = px0 + (px1 - px0) * u
            my = py0 + (py1 - py0) * u
            d.line((px0, py0, px1, py1), fill=_hex_rgba(pal["secondary"], 95), width=3)
            d.ellipse((mx - 8, my - 8, mx + 8, my + 8), fill=sec)
        # Rising O2 / glucose output molecules
        for k in range(5):
            u = (t * 1.2 + k * 0.2) % 1.0
            ox = cx - 120 + k * 60
            oy = cy + 90 - u * 165
            d.ellipse((ox - 9, oy - 9, ox + 9, oy + 9), fill=prim if k % 2 == 0 else acc, outline=ink, width=2)
    elif p == "bridge":
        # Suspension / arch bridge with animated tension cables & load arrows
        span_l, span_r = cx - 250 * sc, cx + 250 * sc
        deck_y = cy + 20 + 8 * math.sin(t * 8.0) * amp
        # Towers
        for tx in (cx - 130 * sc, cx + 130 * sc):
            d.rectangle((tx - 14, cy - 165 * sc, tx + 14, cy + 95 * sc), fill=surf, outline=prim, width=3)
        # Parabolic main cable
        pts = []
        for k in range(25):
            u = k / 24.0
            px = span_l + (span_r - span_l) * u
            py = (cy - 155 * sc) + 150 * sc * (4 * (u - 0.5) ** 2 - 1.0) * -0.85
            pts.append((px, py))
        d.line(pts, fill=sec, width=5)
        for px, py in pts[2:-2:2]:
            d.line((px, py, px, deck_y), fill=_hex_rgba(pal["ink"], 170), width=2)
        d.rectangle((span_l, deck_y, span_r, deck_y + 18), fill=prim, outline=ink, width=2)
    elif p == "artifact":
        # Historical architectural arch / monument / press with progressive construction reveal
        prog = max(0.15, min(1.0, t * 1.15))
        cols = 4
        for ci in range(cols):
            ax = cx - 180 + ci * 120
            bh = 165 * prog
            d.rectangle((ax - 18, cy + 40 - bh, ax + 18, cy + 40), fill=(184, 154, 114, 245), outline=(232, 206, 168, 235), width=3)
            if ci < cols - 1 and prog > 0.45:
                d.arc((ax + 8, cy - 125, ax + 112, cy - 20), 180, 360, fill=(212, 178, 128, 240), width=12)
        d.rectangle((cx - 210, cy + 40, cx + 210, cy + 68), fill=(120, 96, 72, 245), outline=sec, width=2)
    elif p == "waves":
        pts = [(cx - 260 + k * 20, cy + 28 * amp * math.sin(k * 0.55 - t * 12.0 * freq)) for k in range(27)]
        d.line(pts, fill=acc, width=6)
        pts2 = [(cx - 260 + k * 20, cy + 70 + 18 * amp * math.sin(k * 0.45 - t * 9.0 * freq)) for k in range(27)]
        d.line(pts2, fill=prim, width=4)
    elif p == "particles":
        for r in range(3):
            for c in range(8):
                px = cx - 210 + c * 60 + 18 * math.sin(c * 0.8 - t * 10.0 * freq)
                py = cy - 55 + r * 55 + 14 * math.cos(c * 0.6 - t * 8.0 * freq)
                d.ellipse((px - 8, py - 8, px + 8, py + 8), fill=sec if (r + c) % 2 == 0 else prim)
    elif p == "celestial_body":
        r_body = 88 * sc
        d.ellipse((cx - r_body, cy - r_body, cx + r_body, cy + r_body), fill=prim, outline=ink, width=3)
        orb_r = 168 * sc
        d.ellipse((cx - orb_r, cy - orb_r, cx + orb_r, cy + orb_r), outline=_hex_rgba(pal["secondary"], 160), width=2)
        ang = t * 2.0 * math.pi * freq
        sx = cx + orb_r * math.cos(ang)
        sy = cy + orb_r * math.sin(ang)
        d.rectangle((sx - 14, sy - 10, sx + 14, sy + 10), fill=sec, outline=ink, width=2)
    elif p == "arrows":
        d.line((cx - 120, cy, cx + 120, cy), fill=acc, width=6)
        d.polygon([(cx + 128, cy), (cx + 106, cy - 12), (cx + 106, cy + 12)], fill=acc)
    else:
        # Neutral explanatory concept nodes (conservative, clean, never off-subject)
        for ni, ox in enumerate((-175, 0, 175)):
            nx = cx + ox
            pulse = 1.0 + 0.08 * math.sin(t * 6.0 + ni)
            nr = 46 * pulse
            d.ellipse((nx - nr, cy - nr, nx + nr, cy + nr), fill=surf, outline=sec if ni == 1 else prim, width=4)
            if ni < 2:
                d.line((nx + nr + 6, cy, nx + 175 - nr - 6, cy), fill=sec, width=4)

    return (dx, dy)


def render_scene_graph(
    scene_graph: SceneGraph,
    pal: dict[str, str] | None = None,
    t: float = 0.5,
    *,
    width: int = 720,
    height: int = 1280,
    shot_idx: int = 0,
) -> Image.Image:
    """Deterministically render any validated SceneGraph into an RGBA frame."""
    palette = dict(DEFAULT_PALETTE)
    if pal:
        palette.update(pal)

    im = Image.new("RGBA", (width, height), _hex_rgba(palette["bg_top"]))
    d = ImageDraw.Draw(im, "RGBA")

    # 1. Delegate to validated specialized Atlas/Illustrated renderer when bound
    if scene_graph.specialized_renderer:
        _draw_environment(d, scene_graph.environment.environment_id, palette, width, height, t)
        cinematic_2d.render_cinematic_shot(
            d,
            {"shot_renderer": scene_graph.specialized_renderer},
            palette,
            max(0.0, min(1.0, float(t))),
            shot_idx,
        )
        return im

    # 2. Compose directly from declarative environment + ordered layers + relationships + camera
    _draw_environment(d, scene_graph.environment.environment_id, palette, width, height, t)
    parent_offsets: dict[str, tuple[float, float]] = {}
    for obj in sorted(scene_graph.objects, key=lambda o: o.layer):
        cdx, cdy, csc = _camera_offset(
            scene_graph.camera.movement,
            t,
            obj.layer,
            scene_graph.camera.intensity,
            scene_graph.camera.parallax_strength,
        )
        off = _draw_primitive_object(d, obj, palette, width, height, t, cdx, cdy, csc, parent_offsets)
        parent_offsets[obj.id] = off

    # 3. Render clamped declarative callout labels
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
    except Exception:
        font = ImageFont.load_default()
    for lbl in scene_graph.labels:
        txt = lbl.text.upper()[:42]
        bb = d.textbbox((0, 0), txt, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        lx = max(36 + tw / 2, min(width - 36 - tw / 2, lbl.position[0] * width))
        ly = max(210, min(height - 230, lbl.position[1] * height))
        bg = _hex_rgba(palette["secondary"], 235) if lbl.accent else _hex_rgba(palette["surface"], 230)
        fg = (14, 20, 28, 255) if lbl.accent else _hex_rgba(palette["ink"], 250)
        d.rounded_rectangle((lx - tw / 2 - 16, ly - th / 2 - 8, lx + tw / 2 + 16, ly + th / 2 + 8), radius=10, fill=bg, outline=_hex_rgba(palette["primary"], 200), width=2)
        d.text((lx - tw / 2, ly - th / 2), txt, font=font, fill=fg)

    return im
