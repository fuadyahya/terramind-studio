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
from production.water.semantic import design_tokens as dtok, illustration_kit as ikit, motion_graphics as mgraph
from production.water.semantic.lowpoly_3d import render_lowpoly_3d_scene, select_lowpoly_model
from production.water.semantic.presenter import PresenterState, render_presenter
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
    """Return deterministic, eased (dx, dy, scale_factor) for purposeful camera movement."""
    depth_mult = 0.45 + 0.35 * layer * parallax
    u_raw = max(0.0, min(1.0, float(t)))
    # Smooth ease-in-out cubic so camera motion feels cinematic, never robotic
    u = 3.0 * u_raw * u_raw - 2.0 * u_raw * u_raw * u_raw
    if movement == "pan_right":
        return (-48.0 * (u - 0.5) * depth_mult, 0.0, 1.0)
    if movement == "pan_left":
        return (48.0 * (u - 0.5) * depth_mult, 0.0, 1.0)
    if movement == "tilt_up":
        return (0.0, 42.0 * (u - 0.5) * depth_mult, 1.02)
    if movement == "tilt_down":
        return (0.0, -42.0 * (u - 0.5) * depth_mult, 1.02)
    if movement in ("push_in", "zoom_in", "dolly_in"):
        return (0.0, 0.0, 1.0 + intensity * u)
    if movement == "macro_to_micro":
        return (0.0, -14.0 * u * depth_mult, 1.0 + (intensity + 0.08) * u)
    if movement == "focus_shift":
        return (12.0 * (u - 0.5) * depth_mult, -8.0 * (u - 0.5) * depth_mult, 1.04 + 0.04 * u)
    if movement in ("pull_out", "zoom_out", "dolly_out"):
        return (0.0, 0.0, 1.0 + intensity * (1.0 - u))
    if movement == "tracking":
        return (28.0 * math.sin(u * math.pi) * depth_mult, -12.0 * u * depth_mult, 1.0 + 0.04 * u)
    return (0.0, 0.0, 1.0)


def _draw_environment(
    im: Image.Image,
    d: ImageDraw.ImageDraw,
    env_id: str,
    domain: str,
    pal: dict[str, str],
    w: int,
    h: int,
    t: float,
    stage: str = "establish",
) -> None:
    """Composite cached V2.1-calibrated contoured atmospheric backdrop + domain depth planes."""
    base = ikit.build_atlas_backdrop(domain, env_id, width=w, height=h)
    im.paste(base, (0, 0))

    if env_id == "biological_cross_section":
        # Sun orb with soft botanical light halo + leaf canopy depth silhouette
        sx, sy = 565, 225
        for rr, aa in ((84, 38), (56, 72), (34, 190)):
            d.ellipse((sx - rr, sy - rr, sx + rr, sy + rr), fill=_hex_rgba(pal["secondary"], aa))
        if stage in ("establish", "synthesis"):
            # Macro botanical leaf silhouette & central midrib vein
            leaf_pts = [(110, 820), (165, 450), (360, 290), (555, 450), (610, 820), (360, 895)]
            d.polygon(leaf_pts, fill=(24, 78, 54, 215), outline=_hex_rgba("#7be8a8", 210))
            d.line((360, 310, 360, 880), fill=_hex_rgba("#a8f5c4", 190), width=5)
            for vi in range(4):
                vy = 410 + vi * 105
                d.line((360, vy, 210, vy - 45), fill=_hex_rgba("#8ce8b2", 140), width=3)
                d.line((360, vy, 510, vy - 45), fill=_hex_rgba("#8ce8b2", 140), width=3)
        else:
            # Cutaway mesophyll chamber frame
            d.rounded_rectangle((42, 285, w - 42, 885), radius=46, fill=(18, 58, 44, 210), outline=_hex_rgba("#7be8a8", 220), width=4)
    elif env_id == "historical_environment":
        d.polygon([(0, 620), (180, 505), (390, 558), (580, 490), (w, 550), (w, 650), (0, 650)], fill=(82, 64, 44, 225))
        ikit.draw_rock_strata(d, 0, 620, w, 960, (66, 50, 36), (195, 162, 114), seed=7)
    elif env_id == "earth_orbital_space":
        for k in range(48):
            sx = (k * 97 + 43) % w
            sy = (k * 131 + 19) % 920
            sz = 2 if k % 3 else 4
            d.ellipse((sx, sy, sx + sz, sy + sz), fill=_hex_rgba(pal["ink"], 195 if sz == 4 else 120))
    elif env_id in ("subsurface_crust", "subsurface_geological_cross_section"):
        ikit.draw_rock_strata(d, 0, 470, w, 950, (54, 42, 36), (180, 145, 112), seed=3)
        d.line((0, 470, w, 470), fill=_hex_rgba(pal["secondary"], 215), width=4)
    elif env_id in ("urban_valley", "structural_diagram"):
        # Multi-plane valley ridges with atmospheric perspective + stratified bedrock cutaway
        d.polygon([(0, 680), (130, 520), (295, 595), (510, 498), (w, 585), (w, 720), (0, 720)], fill=(26, 48, 66, 215))
        d.polygon([(0, 690), (190, 595), (380, 640), (600, 580), (w, 645), (w, 720), (0, 720)], fill=(20, 38, 54, 230))
        ikit.draw_rock_strata(d, 0, 685, w, 960, (36, 32, 42), (128, 168, 192), seed=5)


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
    stage: str = "establish",
    composition_type: str = "wide_establishing",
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
    if p in ("buildings", "urban_building"):
        # Clear lateral-shear adjacent rock-block displacement cutaway when force_flow/cutaway
        if stage in ("force_flow", "cutaway") or composition_type == "cross_sectional_cutaway":
            slip = 26.0 * math.sin(t * 6.0)
            y_ground = cy + 30
            # Left crustal block moving right/left opposite to right block across fault line
            d.rectangle((50 + slip, y_ground, cx - 8 + slip, y_ground + 135), fill=(62, 52, 48, 245), outline=prim, width=3)
            d.rectangle((cx + 8 - slip, y_ground, w - 50 - slip, y_ground + 135), fill=(48, 42, 46, 245), outline=sec, width=3)
            # Clear fault plane vertical shear seam + opposing shear arrows
            d.line((cx, y_ground - 12, cx, y_ground + 148), fill=acc, width=5)
            ikit.draw_causal_arrow(d, cx - 175, y_ground + 68, cx - 32, y_ground + 68, sec, width=6, progress=1.0)
            ikit.draw_causal_arrow(d, cx + 175, y_ground + 68, cx + 32, y_ground + 68, acc, width=6, progress=1.0)
        # Rich architectural valley skyline with stepped setbacks, illuminated facade grids,
        # rooftop spires, and curved lateral oscillation motion arcs
        towers = (
            (-235, 68, 225, True),
            (-150, 78, 305, True),
            (-56, 72, 245, False),
            (30, 88, 355, True),
            (132, 74, 275, False),
            (220, 70, 215, True),
        )
        for bi, (ox, bw, bh, spire) in enumerate(towers):
            sway = dx * (bh / 250.0) * math.cos(bi * 0.55)
            bx = cx + ox * sc
            by = cy + (24 if stage in ("force_flow", "cutaway") else 0)
            b_fill = _hex_rgba(pal["surface"], 248) if bi % 2 == 0 else (30, 44, 62, 248)
            d.polygon(
                [(bx, by), (bx + bw * sc, by), (bx + bw * sc + sway, by - bh * sc), (bx + sway, by - bh * sc)],
                fill=b_fill, outline=prim,
            )
            # Crown parapet & spire
            d.line((bx + sway, by - bh * sc, bx + bw * sc + sway, by - bh * sc), fill=ink, width=3)
            if spire:
                sx = bx + bw * sc * 0.5 + sway
                d.line((sx, by - bh * sc, sx + sway * 0.2, by - bh * sc - 30 * sc), fill=ink, width=3)
                d.ellipse((sx + sway * 0.2 - 5, by - bh * sc - 35 * sc, sx + sway * 0.2 + 5, by - bh * sc - 25 * sc), fill=acc if bi == 3 else sec)
            for wy in range(int(by - bh * sc + 20), int(by - 20), 24):
                frac = (by - wy) / max(1.0, bh * sc)
                for wx in range(int(bx + 10), int(bx + bw * sc - 14), 18):
                    if ((wx + wy + bi * 5) % 3) != 0:
                        d.rectangle((wx + sway * frac, wy, wx + 10 + sway * frac, wy + 13), fill=sec)
            if bh >= 300 and abs(sway) > 4.0:
                ax = (bx + bw * sc + sway + 10) if sway > 0 else (bx + sway - 28)
                d.arc((ax, by - bh * sc + 12, ax + 22, by - bh * sc + 74), 295 if sway > 0 else 115, 65 if sway > 0 else 245, fill=sec, width=3)
    elif p == "seismograph":
        # Concrete borehole seismometer station & live P-wave / S-wave arrival waveform
        y_surf = cy + 65
        d.line((55, y_surf, w - 55, y_surf), fill=sec, width=4)
        # Station housing & deep vertical borehole sensor shaft
        d.rectangle((cx - 56, y_surf - 54, cx + 56, y_surf), fill=surf, outline=ink, width=3)
        d.line((cx, y_surf, cx, y_surf + 140), fill=prim, width=6)
        d.ellipse((cx - 16, y_surf + 128, cx + 16, y_surf + 160), fill=acc, outline=ink, width=3)
        # Live seismograph screen above station showing distinct P-wave vs larger S-wave spike
        d.rounded_rectangle((70, cy - 195, w - 70, cy - 25), radius=14, fill=(14, 22, 34, 245), outline=prim, width=3)
        pts_w = []
        n_pts = 44
        active_n = max(6, int(n_pts * (0.25 + 0.75 * t)))
        for wi in range(active_n):
            wx = 92 + (w - 184) * (wi / float(n_pts - 1))
            if wi < 12:
                wy = cy - 110 + 3 * math.sin(wi * 1.4)
            elif wi < 22:
                wy = cy - 110 + 22 * math.sin(wi * 2.4)  # Fast P-wave arrival
            else:
                wy = cy - 110 + 54 * math.sin(wi * 1.9) * math.exp(-0.04 * (wi - 22))  # Larger S-wave
            pts_w.append((wx, wy))
        if len(pts_w) >= 2:
            d.line(pts_w, fill=sec, width=4)
    elif p == "chloroplast":
        # Macro-to-micro botanical progression with stationary organelles & natural particle transport
        if stage == "establish" and composition_type == "wide_establishing":
            # Whole sunlit plant in soil before zooming into leaf canopy
            d.line((70, cy + 165, w - 70, cy + 165), fill=_hex_rgba("#c8a878", 215), width=4)
            d.line((cx, cy + 165, cx, cy - 115), fill=_hex_rgba("#88e0a4", 235), width=9)
            for rx_off in (-95, -35, 35, 95):
                d.line((cx, cy + 165, cx + rx_off, cy + 235), fill=_hex_rgba("#b89464", 215), width=4)
            d.polygon([(cx, cy + 35), (cx - 165, cy - 35), (cx - 105, cy - 105), (cx, cy - 15)], fill=(40, 148, 86, 240), outline=_hex_rgba("#c2ffd8", 220))
            d.polygon([(cx, cy - 15), (cx + 165, cy - 85), (cx + 105, cy - 155), (cx, cy - 65)], fill=(40, 148, 86, 240), outline=_hex_rgba("#c2ffd8", 220))
            for k in range(5):
                u = (t * 1.2 + k * 0.2) % 1.0
                x0, y0 = cx + 185 + k * 12, cy - 275
                x1, y1 = cx - 75 + k * 42, cy - 45
                d.line((x0, y0, x1, y1), fill=_hex_rgba(pal["secondary"], 105), width=3)
                d.ellipse((x0 + (x1 - x0) * u - 7, y0 + (y1 - y0) * u - 7, x0 + (x1 - x0) * u + 7, y0 + (y1 - y0) * u + 7), fill=sec)
        elif stage == "establish":
            # Macro sunlit leaf on botanical stem with stationary chloroplast pockets & arriving photon rays
            d.line((cx, cy + 250, cx, cy - 180), fill=_hex_rgba("#90f0b4", 220), width=7)
            for side in (-1, 1):
                for vi in range(4):
                    vy = cy + 120 - vi * 72
                    d.line((cx, vy, cx + side * (165 - vi * 18), vy - 52), fill=_hex_rgba("#7be8a8", 175), width=4)
            # Stationary embedded chloroplast nodes along leaf lamina (no random pulsing!)
            for kx, ky in ((-90, -20), (85, 10), (-65, 85), (72, -85), (0, 35)):
                d.ellipse((cx + kx - 22, cy + ky - 13, cx + kx + 22, cy + ky + 13),
                          fill=(40, 152, 86, 235), outline=_hex_rgba("#c8ffdc", 220), width=2)
            for k in range(5):
                u = (t * 1.3 + k * 0.2) % 1.0
                x0, y0 = cx + 170 + k * 14, cy - 270
                x1, y1 = cx - 90 + k * 45, cy + 20
                d.line((x0, y0, x1, y1), fill=_hex_rgba(pal["secondary"], 110), width=3)
                d.ellipse((x0 + (x1 - x0) * u - 7, y0 + (y1 - y0) * u - 7, x0 + (x1 - x0) * u + 7, y0 + (y1 - y0) * u + 7), fill=sec)
        elif stage == "cutaway":
            # Leaf cross-section: upper epidermis -> palisade mesophyll columns -> stationary chloroplasts -> stomata
            d.rounded_rectangle((70, cy - 220, w - 70, cy - 165), radius=10, fill=(38, 128, 76, 240), outline=_hex_rgba("#a8f5c4", 225), width=3)
            for ci in range(5):
                px = 105 + ci * 106
                d.rounded_rectangle((px, cy - 155, px + 88, cy + 45), radius=18, fill=(28, 96, 60, 238), outline=_hex_rgba("#7be8a8", 220), width=3)
                # Stationary chloroplasts inside each palisade cell (Principle 3: no random organelle bobbing!)
                for ki in range(3):
                    cy_c = cy - 118 + ki * 56
                    d.ellipse((px + 18, cy_c - 10, px + 70, cy_c + 10), fill=(52, 178, 98, 245), outline=_hex_rgba("#d2ffe2", 210), width=2)
            # Lower epidermis + open stoma pore drawing CO2 upward
            d.rounded_rectangle((70, cy + 125, cx - 42, cy + 172), radius=10, fill=(34, 112, 68, 240), outline=_hex_rgba("#8ce8b2", 210), width=3)
            d.rounded_rectangle((cx + 42, cy + 125, w - 70, cy + 172), radius=10, fill=(34, 112, 68, 240), outline=_hex_rgba("#8ce8b2", 210), width=3)
            for k in range(3):
                u = (t * 1.2 + k * 0.33) % 1.0
                d.ellipse((cx - 8, cy + 205 - u * 130 - 8, cx + 8, cy + 205 - u * 130 + 8), fill=prim, outline=ink, width=2)
        elif stage == "micro_mechanism":
            # Scientifically accurate multi-step Calvin Cycle (Carbon Fixation -> Reduction -> Regeneration -> Sugars)
            cyc_r = 128 * sc
            d.ellipse((cx - cyc_r, cy - cyc_r, cx + cyc_r, cy + cyc_r), outline=_hex_rgba("#8ef5b8", 200), width=5)
            # Three distinct enzymatic stages around the cycle (never a single-step CO2->glucose jump!)
            stage_angles = (-math.pi / 2.0, math.pi / 6.0, 5.0 * math.pi / 6.0)
            for si, ang in enumerate(stage_angles):
                sx = cx + cyc_r * math.cos(ang)
                sy = cy + cyc_r * math.sin(ang)
                col_s = sec if si == 0 else (prim if si == 1 else acc)
                d.ellipse((sx - 34, sy - 34, sx + 34, sy + 34), fill=(26, 86, 58, 245), outline=col_s, width=4)
            # Electron/ATP carrier pulse progressing sequentially around the 3-step cycle
            u_ang = -math.pi / 2.0 + t * 2.0 * math.pi
            px_c = cx + cyc_r * math.cos(u_ang)
            py_c = cy + cyc_r * math.sin(u_ang)
            d.ellipse((px_c - 12, py_c - 12, px_c + 12, py_c + 12), fill=sec, outline=ink, width=2)
            # Outgoing carbohydrate synthesis product exiting lower right
            ikit.draw_causal_arrow(d, cx + 92, cy + 78, cx + 215, cy + 148, sec, width=5, progress=min(1.0, 0.25 + 0.75 * t))
        elif stage == "synthesis":
            # Whole-system closed botanical energy loop: Sun -> Leaf -> Roots -> Carbohydrate distribution
            d.line((cx, cy + 215, cx, cy - 85), fill=_hex_rgba("#88e0a4", 230), width=10)
            d.line((80, cy + 135, w - 80, cy + 135), fill=_hex_rgba("#c8a878", 210), width=4)
            for rx_off in (-110, -45, 45, 110):
                d.line((cx, cy + 135, cx + rx_off, cy + 225), fill=_hex_rgba("#b89464", 220), width=4)
            d.polygon([(cx, cy + 15), (cx - 175, cy - 55), (cx - 115, cy - 125), (cx, cy - 35)], fill=(42, 152, 88, 240), outline=_hex_rgba("#c2ffd8", 220))
            d.polygon([(cx, cy - 25), (cx + 175, cy - 95), (cx + 115, cy - 165), (cx, cy - 75)], fill=(42, 152, 88, 240), outline=_hex_rgba("#c2ffd8", 220))
            for k in range(4):
                u = (t * 1.2 + k * 0.25) % 1.0
                d.ellipse((cx - 7, cy + 200 - u * 230 - 7, cx + 7, cy + 200 - u * 230 + 7), fill=prim, outline=ink, width=2)
        else:
            # zoom_detail / force_flow: Chloroplast double membrane + thylakoid grana + light absorption & water splitting
            rx, ry = 240 * sc, 148 * sc
            d.ellipse((cx - rx - 10, cy - ry - 10, cx + rx + 10, cy + ry + 10), fill=(24, 82, 52, 235), outline=_hex_rgba("#7be8a8", 240), width=4)
            d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(32, 112, 70, 245), outline=_hex_rgba("#b2ffd0", 210), width=2)
            for ly in (cy - 22, cy + 16):
                d.line((cx - 145, ly, cx + 145, ly), fill=_hex_rgba("#8ef5b8", 180), width=4)
            for gi in (-118, 0, 118):
                for st_k in range(5):
                    sy = cy - 52 + st_k * 21
                    d.rounded_rectangle((cx + gi - 42, sy, cx + gi + 42, sy + 15), radius=7, fill=(44, 158, 92, 248), outline=_hex_rgba("#c8ffdc", 225), width=2)
            for k in range(4):
                u = (t * 1.45 + k * 0.25) % 1.0
                px0, py0 = cx + 120 + k * 34, cy - 265
                px1, py1 = cx - 115 + k * 78, cy - 42
                d.line((px0, py0, px1, py1), fill=_hex_rgba(pal["secondary"], 115), width=3)
                d.ellipse((px0 + (px1 - px0) * u - 9, py0 + (py1 - py0) * u - 9, px0 + (px1 - px0) * u + 9, py0 + (py1 - py0) * u + 9), fill=sec, outline=ink, width=2)
            for k in range(4):
                u = (t * 1.25 + k * 0.25) % 1.0
                ox = cx - 95 + k * 68
                oy = cy + 75 - u * 185
                d.ellipse((ox - 9, oy - 9, ox + 9, oy + 9), fill=prim if k % 2 == 0 else acc, outline=ink, width=2)
    elif p == "bridge":
        # Universal stage + composition-specific structural engineering progression (100% stationary structures!)
        if stage == "zoom_detail" and composition_type == "macro_detail":
            # Macro cross-section of main suspension cable bundled from thousands of steel wires
            r_cab = 148 * sc
            d.ellipse((cx - r_cab, cy - r_cab, cx + r_cab, cy + r_cab), fill=surf, outline=sec, width=8)
            for ring_r, cnt in ((38, 6), (78, 12), (116, 18)):
                for wi in range(cnt):
                    ang = wi * (2.0 * math.pi / cnt)
                    wx, wy = cx + ring_r * sc * math.cos(ang), cy + ring_r * sc * math.sin(ang)
                    d.ellipse((wx - 11, wy - 11, wx + 11, wy + 11), fill=prim, outline=ink, width=2)
            d.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), fill=sec, outline=ink, width=2)
            ikit.draw_causal_arrow(d, cx - 220, cy, cx - r_cab - 12, cy, acc, width=6, progress=min(1.0, 0.3 + 0.7 * t))
            ikit.draw_causal_arrow(d, cx + 220, cy, cx + r_cab + 12, cy, acc, width=6, progress=min(1.0, 0.3 + 0.7 * t))
        elif stage == "zoom_detail":
            # Close-up of ONE stationary steel suspension tower saddle, curved cable, and vertical hangers
            tx = cx - 45
            d.rectangle((tx - 38, cy - 210, tx + 38, cy + 235), fill=surf, outline=prim, width=4)
            for by_br in range(int(cy - 180), int(cy + 200), 54):
                d.line((tx - 34, by_br, tx + 34, by_br + 44), fill=prim, width=3)
                d.line((tx + 34, by_br, tx - 34, by_br + 44), fill=prim, width=3)
            d.rounded_rectangle((tx - 52, cy - 228, tx + 52, cy - 192), radius=10, fill=sec, outline=ink, width=3)
            pts_c = [(x, cy - 210 + 0.0022 * ((x - tx) ** 2)) for x in range(40, w - 40, 18)]
            d.line(pts_c, fill=sec, width=12)
            for px, py in pts_c[2:-2:3]:
                d.line((px, py, px, cy + 165), fill=ink, width=4)
            d.rectangle((40, cy + 165, w - 40, cy + 200), fill=prim, outline=ink, width=3)
            for k in range(3):
                u = (t * 1.2 + k * 0.33) % 1.0
                px_r = tx + u * 260
                py_r = cy - 210 + 0.0022 * ((px_r - tx) ** 2)
                d.ellipse((px_r - 9, py_r - 9, px_r + 9, py_r + 9), fill=acc, outline=ink, width=2)
        elif stage == "force_flow" and composition_type == "side_view":
            # Side-view detail of vertical suspender cables pulling roadway deck load straight up to main cable
            y_deck = cy + 135
            d.rectangle((55, y_deck, w - 55, y_deck + 34), fill=prim, outline=ink, width=3)
            pts_top = [(x, cy - 155 + 0.0007 * ((x - cx) ** 2)) for x in range(55, w - 54, 24)]
            d.line(pts_top, fill=sec, width=11)
            for hx, hy in pts_top[2:-2:3]:
                d.line((hx, hy, hx, y_deck), fill=ink, width=4)
                # Upward tension arrow along each suspender hanger
                ikit.draw_causal_arrow(d, hx, y_deck - 18, hx, hy + 24, acc, width=5, progress=min(1.0, 0.2 + 0.8 * t))
        elif stage == "cutaway":
            # Subsurface bedrock concrete anchorage block + steel tension cable anchors + deep pier compression
            d.line((40, cy - 35, w - 40, cy - 35), fill=sec, width=5)
            # Concrete anchorage chamber embedded in stratified bedrock
            d.polygon([(95, cy - 35), (345, cy - 35), (385, cy + 175), (75, cy + 175)], fill=(76, 84, 96, 248), outline=ink)
            # Main suspension cable entering anchorage and fanning into steel eye-bars
            d.line((w - 60, cy - 205, 290, cy - 35), fill=sec, width=11)
            for off_y in (25, 68, 112):
                d.line((290, cy - 35, 145, cy + off_y), fill=sec, width=5)
                d.ellipse((135, cy + off_y - 10, 155, cy + off_y + 10), fill=acc, outline=ink, width=2)
            # Deep compression pier on right pushing downward into bedrock
            d.rectangle((475, cy - 210, 565, cy + 185), fill=surf, outline=prim, width=4)
            ikit.draw_causal_arrow(d, 520, cy - 130, 520, cy + 145, acc, width=7, progress=min(1.0, 0.25 + 0.75 * t))
        elif stage == "micro_mechanism":
            # Magnified bridge truss deck section showing triangular tension/compression stress nodes!
            y_top, y_bot = cy - 85, cy + 85
            nodes_t = [(90 + k * 108, y_top) for k in range(6)]
            nodes_b = [(144 + k * 108, y_bot) for k in range(5)]
            d.line((nodes_t[0][0], y_top, nodes_t[-1][0], y_top), fill=prim, width=8)
            d.line((nodes_b[0][0], y_bot, nodes_b[-1][0], y_bot), fill=sec, width=8)
            for k in range(5):
                d.line((nodes_t[k][0], y_top, nodes_b[k][0], y_bot), fill=acc, width=5)
                d.line((nodes_b[k][0], y_bot, nodes_t[k + 1][0], y_top), fill=prim, width=5)
            # Stationary steel truss joints; load pulses travel along tension/compression members
            for nx, ny in nodes_t + nodes_b:
                r_n = 11
                d.ellipse((nx - r_n, ny - r_n, nx + r_n, ny + r_n), fill=sec if ny == y_bot else acc, outline=ink, width=2)
            for k in range(4):
                u = (t * 1.15 + k * 0.25) % 1.0
                px_l = nodes_t[0][0] + u * (nodes_t[-1][0] - nodes_t[0][0])
                d.ellipse((px_l - 7, y_top - 7, px_l + 7, y_top + 7), fill=ink, outline=sec, width=2)
        else:
            # establish / force_flow / synthesis: Wide valley gorge suspension bridge.
            # Stationary towers & deck unless explicit oscillation animation is active.
            span_l, span_r = cx - 285 * sc, cx + 285 * sc
            deck_sway = (5.0 * math.sin(t * 7.5) * amp) if anim.type == "oscillation" else 0.0
            deck_y = cy + 28 + deck_sway
            d.polygon([(span_l - 40, deck_y + 12), (span_l + 60, deck_y + 12), (span_l + 95, deck_y + 185), (span_l - 40, deck_y + 185)], fill=(52, 42, 38, 248), outline=prim)
            d.polygon([(span_r + 40, deck_y + 12), (span_r - 60, deck_y + 12), (span_r - 95, deck_y + 185), (span_r + 40, deck_y + 185)], fill=(52, 42, 38, 248), outline=prim)
            d.rectangle((span_l + 60, deck_y + 130, span_r - 60, deck_y + 185), fill=(24, 62, 92, 235))
            for tx in (cx - 142 * sc, cx + 142 * sc):
                d.rectangle((tx - 16, cy - 175 * sc, tx + 16, deck_y + 145), fill=surf, outline=prim, width=3)
                for by_br in range(int(cy - 150 * sc), int(deck_y + 110), 42):
                    d.line((tx - 14, by_br, tx + 14, by_br + 30), fill=prim, width=2)
                    d.line((tx + 14, by_br, tx - 14, by_br + 30), fill=prim, width=2)
                d.ellipse((tx - 6, cy - 183 * sc, tx + 6, cy - 171 * sc), fill=acc)
                if stage in ("force_flow", "synthesis"):
                    ikit.draw_causal_arrow(d, tx, cy - 125 * sc, tx, deck_y + 110, acc, width=5, progress=min(1.0, 0.3 + 0.7 * t))
            pts_mid = []
            for k in range(25):
                u = k / 24.0
                px = (cx - 142 * sc) + (284 * sc) * u
                py = (cy - 168 * sc) + 148 * sc * (1.0 - (2 * u - 1.0) ** 2)
                pts_mid.append((px, py))
            d.line([(span_l + 10, deck_y + 12), (cx - 142 * sc, cy - 168 * sc)], fill=sec, width=6)
            d.line(pts_mid, fill=sec, width=6)
            d.line([(cx + 142 * sc, cy - 168 * sc), (span_r - 10, deck_y + 12)], fill=sec, width=6)
            for px, py in pts_mid[1:-1:2]:
                d.line((px, py, px, deck_y), fill=_hex_rgba(pal["ink"], 195), width=2)
            d.rectangle((span_l, deck_y, span_r, deck_y + 22), fill=prim, outline=ink, width=2)
            for tx_d in range(int(span_l + 10), int(span_r - 20), 28):
                d.line((tx_d, deck_y, tx_d + 14, deck_y + 22), fill=surf, width=2)
                d.line((tx_d + 14, deck_y + 22, tx_d + 28, deck_y), fill=surf, width=2)
            for k in range(4):
                u = (t * 1.1 + k * 0.25) % 1.0
                idx_p = min(len(pts_mid) - 1, int(u * (len(pts_mid) - 1)))
                px, py = pts_mid[idx_p]
                d.ellipse((px - 6, py - 6, px + 6, py + 6), fill=acc, outline=ink, width=2)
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
    elif p == "neural_network":
        # Prefrontal attentional gating diagram: incoming sensory inputs -> selective gate -> working-memory hub
        gate_x = cx - 22
        d.rounded_rectangle((gate_x - 16, cy - 155, gate_x + 16, cy + 155), radius=8, fill=surf, outline=sec, width=3)
        in_ys = (-105, -35, 35, 105)
        hub_x, hub_y = cx + 165, cy
        d.ellipse((hub_x - 56 * sc, hub_y - 56 * sc, hub_x + 56 * sc, hub_y + 56 * sc), fill=surf, outline=prim, width=4)
        d.ellipse((hub_x - 20 * sc, hub_y - 20 * sc, hub_x + 20 * sc, hub_y + 20 * sc), fill=sec, outline=ink, width=2)
        for idx_n, oy in enumerate(in_ys):
            sx_n, sy_n = cx - 215, cy + oy
            d.ellipse((sx_n - 18, sy_n - 18, sx_n + 18, sy_n + 18), fill=surf, outline=prim if idx_n in (1, 2) else acc, width=3)
            u_sig = (t * 1.35 + idx_n * 0.23) % 1.0
            if idx_n in (1, 2):
                # Task-relevant signals pass cleanly through prefrontal gate into working memory
                d.line((sx_n + 18, sy_n, gate_x, sy_n), fill=prim, width=4)
                d.line((gate_x, sy_n, hub_x - 52, hub_y + oy * 0.25), fill=sec, width=4)
                px_s = sx_n + (hub_x - 52 - sx_n) * u_sig
                py_s = sy_n + (hub_y + oy * 0.25 - sy_n) * max(0.0, (u_sig - 0.45) / 0.55)
                d.ellipse((px_s - 8, py_s - 8, px_s + 8, py_s + 8), fill=sec, outline=ink, width=2)
            else:
                # Distractor signals are attenuated/blocked at the inhibitory gate
                d.line((sx_n + 18, sy_n, gate_x - 18, sy_n), fill=_hex_rgba(pal["accent"], 150), width=3)
                px_d = sx_n + (gate_x - 26 - sx_n) * min(1.0, u_sig * 1.2)
                d.ellipse((px_d - 6, sy_n - 6, px_d + 6, sy_n + 6), fill=acc)
    elif p == "optical_prism":
        # Atmospheric hexagonal ice crystal refracting solar rays at 22 degrees into a luminous halo ring
        halo_r = 188 * sc
        d.ellipse((cx - halo_r, cy - halo_r, cx + halo_r, cy + halo_r), outline=_hex_rgba(pal["secondary"], 185), width=5)
        d.ellipse((cx - halo_r - 10, cy - halo_r - 10, cx + halo_r + 10, cy + halo_r + 10), outline=_hex_rgba(pal["primary"], 110), width=3)
        hex_r = 72 * sc
        rot = 0.18 * math.sin(t * 2.0 * math.pi)
        hex_pts = [
            (cx + hex_r * math.cos(rot + k * math.pi / 3.0), cy + hex_r * math.sin(rot + k * math.pi / 3.0))
            for k in range(6)
        ]
        d.polygon(hex_pts, fill=(38, 72, 108, 225), outline=ink)
        # Incoming solar beam from left refracting into upper & lower 22-degree halo rays
        d.line((cx - 260, cy, cx - hex_r * 0.85, cy), fill=sec, width=6)
        for sign in (-1, 1):
            tx_r = cx + halo_r * math.cos(sign * 0.38)
            ty_r = cy + halo_r * math.sin(sign * 0.38)
            d.line((cx, cy, tx_r, ty_r), fill=prim if sign < 0 else acc, width=5)
            u_p = (t * 1.4 + (0.0 if sign < 0 else 0.5)) % 1.0
            px_r = cx + (tx_r - cx) * u_p
            py_r = cy + (ty_r - cy) * u_p
            d.ellipse((px_r - 8, py_r - 8, px_r + 8, py_r + 8), fill=sec, outline=ink, width=2)
    else:
        # Structured layered editorial concept diagram (clear depth planes + directional causal flow)
        panel_l, panel_r = cx - 258, cx + 258
        panel_t, panel_b = cy - 122, cy + 128
        d.rounded_rectangle(
            (panel_l, panel_t, panel_r, panel_b),
            radius=22,
            fill=(16, 26, 38, 190),
            outline=_hex_rgba(pal["primary"], 115),
            width=2,
        )
        # Background reference grid & baseline horizon rule
        for gy in (cy - 54, cy + 54):
            d.line((panel_l + 22, gy, panel_r - 22, gy), fill=_hex_rgba(pal["grid"], 140), width=2)
        d.line((panel_l + 18, panel_b - 22, panel_r - 18, panel_b - 22), fill=sec, width=3)
        for tick_x in range(int(panel_l + 36), int(panel_r - 30), 64):
            d.line((tick_x, panel_b - 30, tick_x, panel_b - 14), fill=prim, width=2)

        node_xs = (-172, 0, 172)
        for ni, ox in enumerate(node_xs):
            nx = cx + ox
            pulse = 1.0 + 0.06 * math.sin(t * 6.0 + ni * 1.1)
            nr = 50 * pulse
            # Outer stepped octagonal/hex frame + inner luminous core ring
            hex_pts = [
                (nx + (nr + 8) * math.cos(k * math.pi / 3.0), cy + (nr + 8) * math.sin(k * math.pi / 3.0))
                for k in range(6)
            ]
            d.polygon(hex_pts, fill=(22, 36, 52, 235), outline=_hex_rgba(pal["secondary"] if ni == 1 else pal["primary"], 200))
            d.ellipse((nx - nr * 0.72, cy - nr * 0.72, nx + nr * 0.72, cy + nr * 0.72), fill=surf, outline=sec if ni == 1 else acc, width=4)
            d.ellipse((nx - 14, cy - 14, nx + 14, cy + 14), fill=sec if ni == 1 else prim, outline=ink, width=2)
            # Step sub-bars anchored below each node for layered foreground structure
            d.rounded_rectangle((nx - 34, cy + nr + 16, nx + 34, cy + nr + 26), radius=4, fill=prim if ni != 1 else sec)
            if ni < 2:
                x_start = nx + nr + 12
                x_end = cx + node_xs[ni + 1] - nr - 12
                ikit.draw_causal_arrow(d, x_start, cy, x_end, cy, sec, width=5, progress=1.0)
                u_dot = (t * 1.4 + ni * 0.4) % 1.0
                px_dot = x_start + (x_end - x_start) * u_dot
                d.ellipse((px_dot - 6, cy - 6, px_dot + 6, cy + 6), fill=acc, outline=ink, width=2)

    return (dx, dy)


def render_scene_graph(
    scene_graph: SceneGraph,
    pal: dict[str, str] | None = None,
    t: float = 0.5,
    *,
    width: int = 720,
    height: int = 1280,
    shot_idx: int = 0,
    suppress_editorial_header: bool = False,
) -> Image.Image:
    """Deterministically render any validated SceneGraph into an RGBA frame."""
    palette = dict(DEFAULT_PALETTE)
    if pal:
        palette.update(pal)

    im = Image.new("RGBA", (width, height), _hex_rgba(palette["bg_top"]))
    d = ImageDraw.Draw(im, "RGBA")
    stage = str(getattr(scene_graph, "visual_stage", "establish") or "establish")

    # 1. Genuine Low-Poly 3D shot mode (target 30% of episode runtime)
    vis_mode = str(getattr(scene_graph, "visual_mode", "2d_motion") or "2d_motion")
    if vis_mode == "lowpoly_3d":
        _draw_environment(im, d, scene_graph.environment.environment_id, scene_graph.environment.domain, palette, width, height, t, stage=stage)
        model_name = getattr(scene_graph, "lowpoly_model", None) or select_lowpoly_model(
            scene_graph.environment.domain, scene_graph.concept, scene_graph.narration
        )
        render_lowpoly_3d_scene(
            im,
            model_name,
            palette,
            t,
            camera_movement=scene_graph.camera.movement,
            visual_stage=stage,
            width=width,
            height=height,
        )
        d = ImageDraw.Draw(im, "RGBA")
    # 2. Delegate to validated specialized Atlas/Illustrated renderer when bound (2D mode)
    elif scene_graph.specialized_renderer:
        _draw_environment(im, d, scene_graph.environment.environment_id, scene_graph.environment.domain, palette, width, height, t, stage=stage)
        cinematic_2d.render_cinematic_shot(
            d,
            {"shot_renderer": scene_graph.specialized_renderer},
            palette,
            max(0.0, min(1.0, float(t))),
            shot_idx,
        )
        return im
    else:
        # 3. Compose directly from V2.1-calibrated environment + ordered 2D layers + relationships + camera
        _draw_environment(im, d, scene_graph.environment.environment_id, scene_graph.environment.domain, palette, width, height, t, stage=stage)
        ikit.draw_soft_shadow(im, (width * 0.16, height * 0.62, width * 0.84, height * 0.70), radius=18, alpha=95)
        d = ImageDraw.Draw(im, "RGBA")

        # Stage + composition-specific framing scale so consecutive shots evolve visually
        comp_type = str(getattr(scene_graph, "composition_type", "wide_establishing") or "wide_establishing")
        stage_scale = {"establish": 0.94, "zoom_detail": 1.12, "cutaway": 1.04, "force_flow": 1.02, "micro_mechanism": 1.16, "synthesis": 0.96}.get(stage, 1.0)
        comp_scale = {"wide_establishing": 0.95, "environmental_perspective": 0.98, "medium_subject": 1.06, "macro_detail": 1.14, "structural_detail": 1.10, "cross_sectional_cutaway": 1.05, "side_view": 1.02, "tracking_shot": 1.04, "overhead_view": 0.96, "conceptual_diagram": 1.02, "full_scene_synthesis": 0.94}.get(comp_type, 1.0)
        parent_offsets: dict[str, tuple[float, float]] = {}
        for obj in sorted(scene_graph.objects, key=lambda o: o.layer):
            cdx, cdy, csc = _camera_offset(
                scene_graph.camera.movement,
                t,
                obj.layer,
                scene_graph.camera.intensity,
                scene_graph.camera.parallax_strength,
            )
            off = _draw_primitive_object(d, obj, palette, width, height, t, cdx, cdy, csc * stage_scale * comp_scale, parent_offsets, stage=stage, composition_type=comp_type)
            parent_offsets[obj.id] = off

    # Causal force/energy flow indicator overlay on force_flow stages
    if stage == "force_flow":
        ikit.draw_causal_arrow(d, width * 0.22, height * 0.67, width * 0.78, height * 0.67, _hex_rgba(palette["secondary"], 230), width=5, progress=min(1.0, 0.25 + 0.75 * t))

    # Universal overlay lifecycle:
    # - Opening episode title exclusively owns the upper header band on Scene 1 (0.15s..2.75s via render.py).
    # - Non-opening shots keep compact progress/section markers strictly above y=108 and display
    #   a brief, time-bounded kinetic editorial reveal (0.04 <= t <= 0.32) that clears cleanly
    #   before mid-shot & scene transitions — preventing persistent top-band header clutter.
    owner = str(getattr(scene_graph, "layout_ownership", "scene_editorial") or "scene_editorial")
    if not suppress_editorial_header and owner != "opening_title":
        step_i = int(getattr(scene_graph, "step_index", 0) or 0)
        tot_s = int(getattr(scene_graph, "total_steps", 4) or 4)
        if step_i > 0:
            mgraph.draw_step_progress_bar(d, width, int(height * 0.036), step_i, tot_s)
        sec_pill = str(getattr(scene_graph, "section_pill", "") or "")
        if sec_pill:
            mgraph.draw_section_pill(d, width, int(height * 0.052), sec_pill, palette, progress=min(1.0, max(0.25, t * 2.5)))
        # Time-bounded kinetic arrival headline (clears cleanly after t > 0.56 before scene transition)
        if (scene_graph.editorial_kicker or scene_graph.editorial_headline) and (0.04 <= t <= 0.56):
            ikit.draw_editorial_header(d, scene_graph.editorial_kicker, scene_graph.editorial_headline, palette, y=int(height * 0.105))
        # Deduplicated motion chip(s) positioned cleanly below the opening-title band (y >= 0.195 * H)
        _seen_txt = {sec_pill.upper(), str(scene_graph.editorial_headline or "").strip().rstrip(".").upper()}
        _chip_idx = 0
        for chip_txt in (getattr(scene_graph, "motion_chips", None) or [])[:2]:
            norm_c = str(chip_txt or "").strip().upper()
            if not norm_c or any(norm_c in s or s in norm_c for s in _seen_txt if s):
                continue
            _seen_txt.add(norm_c)
            cp = mgraph.stagger_progress(t * 3.0, _chip_idx, delay_s=0.18, duration_s=0.40)
            mgraph.draw_motion_chip(d, int(width * 0.055), int(height * 0.195) + _chip_idx * 52, chip_txt, palette, progress=cp, tone="accent" if _chip_idx == 0 else "primary", width_ref=width)
            _chip_idx += 1

    # 3. Render clamped declarative callout labels
    font = dtok.load_font("bold", 20)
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

    # 4. Composite consistent original TerraMind Presenter ("Aria") cleanly in lower-right safe corner
    pres_d = getattr(scene_graph, "presenter", None)
    if isinstance(pres_d, dict) and pres_d.get("visible", False):
        # Deterministic speaking modulation from normalized segment time t
        spk_lvl = float(pres_d.get("speaking_level", 0.5)) * (0.5 + 0.5 * math.sin(t * 18.0))
        p_state = PresenterState(
            visible=True,
            pose=str(pres_d.get("pose") or "explaining"),
            expression=str(pres_d.get("expression") or "smile"),
            prop=str(pres_d.get("prop") or "none"),
            scale=float(pres_d.get("scale", 0.58)),
            anchor_x=float(pres_d.get("anchor_x", 0.85)),
            speaking_level=spk_lvl,
            lighting_tint=float(pres_d.get("lighting_tint", 0.10)),
        )
        render_presenter(im, p_state, t=t, global_time_s=scene_graph.start_time + t * max(0.5, scene_graph.end_time - scene_graph.start_time))

    return im
