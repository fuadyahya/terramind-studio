"""TerraMind Adaptive 2D Storytelling 2.0 — A+C Premium Flat Vector + Documentary Motion Engine.

Provides modular articulated 2D character rigs, 3-plane parallax illustrated environments,
and 30+ distinct subject-specific shot renderers per domain (Science/Earthquakes,
History/Roman Roads, Technology/Semiconductors, plus Universal Adaptive Documentary shots)
used directly by `production/water/render.py` (`water-4.0-cinematic-2d`).

Zero external dependencies beyond Pillow + Python stdlib; 100% deterministic at any frame t.
"""
from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from production.water.motion_primitives import (
    clamp01 as _clamp01,
    ease_in_out_cubic as _ease_in_out,
    ease_out_expo as _ease_expo_out,
    lerp as _lerp,
    spring_damped as _ease_spring,
    timeline_segment as _tl,
)

# ---------------------------------------------------------------------------
# Color & typography helpers (easing/motion imported from unified motion_primitives)
# ---------------------------------------------------------------------------


def _hex(h: str) -> tuple[int, int, int]:
    h = str(h or "#ffffff").lstrip("#")
    if len(h) != 6:
        return (240, 240, 240)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _rgba(h: str, a: int = 255) -> tuple[int, int, int, int]:
    r, g, b = _hex(h)
    return (r, g, b, max(0, min(255, int(a))))


def _mix(c1: str, c2: str, u: float, a: int = 255) -> tuple[int, int, int, int]:
    u = _clamp01(u)
    r1, g1, b1 = _hex(c1)
    r2, g2, b2 = _hex(c2)
    return (
        int(r1 + (r2 - r1) * u),
        int(g1 + (g2 - g1) * u),
        int(b1 + (b2 - b1) * u),
        max(0, min(255, int(a))),
    )


_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    key = (name, size)
    if key not in _FONT_CACHE:
        for base in ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/TTF"):
            try:
                _FONT_CACHE[key] = ImageFont.truetype(f"{base}/{name}", size)
                break
            except OSError:
                continue
        if key not in _FONT_CACHE:
            _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def _arrow(d: ImageDraw.ImageDraw, x0: float, y0: float, x1: float, y1: float,
           color: tuple, width: int = 4, head: float = 13.0) -> None:
    d.line((x0, y0, x1, y1), fill=color, width=width)
    ang = math.atan2(y1 - y0, x1 - x0)
    d.polygon([
        (x1, y1),
        (x1 + head * math.cos(ang + 2.52), y1 + head * math.sin(ang + 2.52)),
        (x1 + head * math.cos(ang - 2.52), y1 + head * math.sin(ang - 2.52)),
    ], fill=color)


def _glow(d: ImageDraw.ImageDraw, x: float, y: float, r: float, hex_col: str, core: str = "#ffffff") -> None:
    c = _hex(hex_col)
    d.ellipse((x - r * 2.2, y - r * 2.2, x + r * 2.2, y + r * 2.2), fill=(*c, 42))
    d.ellipse((x - r * 1.4, y - r * 1.4, x + r * 1.4, y + r * 1.4), fill=(*c, 105))
    d.ellipse((x - r, y - r, x + r, y + r), fill=(*c, 240))
    cr = max(2.0, r * 0.42)
    d.ellipse((x - cr, y - cr, x + cr, y + cr), fill=_rgba(core, 235))


def _tag(d: ImageDraw.ImageDraw, cx: float, cy: float, text: str, pal: dict,
         alpha: int = 230, accent: bool = False) -> None:
    """Minimal inline technical diagram tag — used sparingly only when physics/engineering needs it."""
    if alpha <= 10 or not text:
        return
    f = _font(16, bold=True)
    tw = d.textlength(text, font=f)
    pad_x, pad_y = 11, 5
    box = (cx - tw / 2 - pad_x, cy - 10 - pad_y, cx + tw / 2 + pad_x, cy + 10 + pad_y)
    bg = pal["secondary"] if accent else pal["surface"]
    fg = pal["bg_top"] if accent else pal["ink"]
    ol = pal["secondary"] if accent else pal["primary"]
    d.rounded_rectangle(box, radius=6, fill=_rgba(bg, int(alpha * 0.90)), outline=_rgba(ol, alpha), width=2)
    d.text((cx - tw / 2, cy - 9), text, font=f, fill=_rgba(fg, alpha))


def _poly_prog(d: ImageDraw.ImageDraw, pts: list[tuple[float, float]], progress: float,
               color: tuple, width: int = 4, arrow: bool = False) -> tuple[float, float] | None:
    progress = _clamp01(progress)
    if len(pts) < 2 or progress <= 0.002:
        return None
    segs = []
    tot = 0.0
    for i in range(len(pts) - 1):
        L = math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        segs.append((pts[i], pts[i + 1], L))
        tot += L
    if tot <= 1e-4:
        return pts[0]
    target = tot * progress
    out = [pts[0]]
    acc = 0.0
    ld = (1.0, 0.0)
    for p0, p1, L in segs:
        if acc + L <= target:
            out.append(p1)
            ld = (p1[0] - p0[0], p1[1] - p0[1])
            acc += L
        else:
            frac = (target - acc) / max(1e-4, L)
            out.append((_lerp(p0[0], p1[0], frac), _lerp(p0[1], p1[1], frac)))
            ld = (p1[0] - p0[0], p1[1] - p0[1])
            break
    if len(out) >= 2:
        d.line(out, fill=color, width=width, joint="curve")
    tip = out[-1]
    if arrow and (abs(ld[0]) + abs(ld[1])) > 1e-3:
        ang = math.atan2(ld[1], ld[0])
        hd = max(10.0, width * 2.6)
        d.polygon([
            tip,
            (tip[0] + hd * math.cos(ang + 2.55), tip[1] + hd * math.sin(ang + 2.55)),
            (tip[0] + hd * math.cos(ang - 2.55), tip[1] + hd * math.sin(ang - 2.55)),
        ], fill=color)
    return tip


# ---------------------------------------------------------------------------
# Modular Consistent Character Bible & Articulated 2D Vector Rig
# ---------------------------------------------------------------------------

CHARACTER_BIBLE: dict[str, dict[str, Any]] = {
    "maya_resident": {
        "name": "Maya",
        "role": "City Resident",
        "skin": "#e8b896",
        "hair": "#25202b",
        "hair_style": "bob",
        "coat": "#3ab8a8",
        "trim": "#f4c063",
        "pants": "#203042",
        "shoes": "#141a24",
        "glasses": False,
        "headgear": None,
    },
    "dr_aria_scientist": {
        "name": "Dr. Aria",
        "role": "Geophysicist",
        "skin": "#dba582",
        "hair": "#3a2720",
        "hair_style": "bun",
        "coat": "#ecf2f5",
        "trim": "#3898b8",
        "pants": "#1d2d3d",
        "shoes": "#151d26",
        "glasses": True,
        "headgear": None,
    },
    "marcus_surveyor": {
        "name": "Marcus",
        "role": "Roman Engineer",
        "skin": "#dfb08b",
        "hair": "#35261e",
        "hair_style": "short",
        "coat": "#ece0cb",
        "trim": "#b94934",
        "pants": "#7c583d",
        "shoes": "#4d3524",
        "glasses": False,
        "headgear": "laurel_band",
    },
    "roman_mason": {
        "name": "Gaius",
        "role": "Roman Builder",
        "skin": "#d6a37c",
        "hair": "#2e2119",
        "hair_style": "short",
        "coat": "#c99557",
        "trim": "#6b472b",
        "pants": "#694a33",
        "shoes": "#402a1b",
        "glasses": False,
        "headgear": None,
    },
    "leo_engineer": {
        "name": "Leo",
        "role": "Chip Engineer",
        "skin": "#e4b692",
        "hair": "#1f2430",
        "hair_style": "short",
        "coat": "#2c7da0",
        "trim": "#5eead4",
        "pants": "#1c2838",
        "shoes": "#111822",
        "glasses": True,
        "headgear": None,
    },
    "terra_guide": {
        "name": "Nova",
        "role": "TerraMind Guide",
        "skin": "#e0b08d",
        "hair": "#262230",
        "hair_style": "bob",
        "coat": "#2f9e95",
        "trim": "#ffc96d",
        "pants": "#1b2e3d",
        "shoes": "#111c26",
        "glasses": False,
        "headgear": None,
    },
}

try:
    from production.water.illustrated_characters import ILLUSTRATED_CHARACTER_REGISTRY as _ILL_CHARS
    CHARACTER_BIBLE.update(_ILL_CHARS)
except Exception:
    pass


def draw_character_rig(
    d: ImageDraw.ImageDraw,
    char_id: str,
    cx: float,
    foot_y: float,
    scale: float,
    t: float,
    *,
    action: str = "explaining",
    expression: str = "curious",
    facing: int = 1,
    prop: str | None = None,
    alpha: int = 248,
) -> None:
    """Draw a consistent, articulated, expressive 2D vector character with layered clothing & props."""
    spec = CHARACTER_BIBLE.get(char_id, CHARACTER_BIBLE["terra_guide"])
    s = scale
    fdir = 1 if facing >= 0 else -1

    # Grounded soft elliptical cast shadow (Alan Becker contact rule!)
    d.ellipse((cx - 34 * s, foot_y - 7 * s, cx + 34 * s, foot_y + 8 * s), fill=(4, 8, 14, int(alpha * 0.42)))

    # Kinematic motion parameters by action (angles in screen coords: +pi/2 = straight down!)
    walk_phase = t * 9.0
    bob = 0.0
    stride = 0.0
    lean = 0.0
    # Natural relaxed downward arm angles with subtle elbow bend (never T-pose!)
    l_arm_ang = 1.48  # back arm hanging naturally downward
    r_arm_ang = 1.12  # front arm gently raised/bent at elbow
    l_elbow_bend = 0.28
    r_elbow_bend = -0.52
    head_tilt = 0.0

    if action == "walking":
        stride = math.sin(walk_phase) * 19 * s
        bob = abs(math.cos(walk_phase)) * 4.5 * s
        l_arm_ang = 1.52 + 0.34 * math.sin(walk_phase + math.pi)
        r_arm_ang = 1.52 + 0.34 * math.sin(walk_phase)
        l_elbow_bend = -0.35
        r_elbow_bend = -0.45
        lean = 4.0 * s * fdir
    elif action in ("pointing", "pointing_diagram", "pointing_route"):
        r_arm_ang = 0.12 if fdir > 0 else (math.pi - 0.12)
        r_elbow_bend = -0.22
        l_arm_ang = 1.55 + 0.08 * math.sin(t * 3.0)
        head_tilt = -0.05 * fdir
    elif action == "pointing_down":
        r_arm_ang = 0.72
        r_elbow_bend = 0.18
        l_arm_ang = 1.58
        lean = 6.5 * s * fdir
        head_tilt = 0.12 * fdir
    elif action in ("bracing_tremor", "reacting_shock"):
        bob = 8.0 * s + 2.8 * s * math.sin(t * 28.0)
        stride = 15.0 * s
        l_arm_ang = 0.85
        r_arm_ang = 0.75
        l_elbow_bend = -0.95
        r_elbow_bend = -1.05
        head_tilt = 0.07 * math.sin(t * 22.0)
    elif action in ("surveying_groma", "inspecting", "holding_wafer", "holding_phone", "holding_scroll"):
        r_arm_ang = 0.88
        r_elbow_bend = -0.95
        l_arm_ang = 1.48
        l_elbow_bend = -0.25
        bob = 1.8 * s * math.sin(t * 3.0)
    elif action in ("laying_stone", "hammering"):
        swing = 0.5 + 0.5 * math.sin(t * 10.0)
        lean = 9.5 * s * fdir
        r_arm_ang = 0.25 + 0.75 * swing
        r_elbow_bend = -0.65 + 0.35 * swing
        l_arm_ang = 1.25
        bob = 5.5 * s
    elif action == "looking_up":
        head_tilt = -0.15 * fdir
        r_arm_ang = 1.05 + 0.08 * math.sin(t * 3.5)
        r_elbow_bend = -0.85
        l_arm_ang = 1.55
    else:  # explaining / gesturing
        bob = 2.0 * s * math.sin(t * 3.4)
        r_arm_ang = 0.92 + 0.16 * math.sin(t * 4.0)
        r_elbow_bend = -0.88 + 0.18 * math.sin(t * 4.0)
        l_arm_ang = 1.48 + 0.08 * math.cos(t * 3.2)
        l_elbow_bend = -0.30

    hip_y = foot_y - 54 * s - bob
    sh_y = foot_y - 108 * s - bob
    head_cy = foot_y - 134 * s - bob
    hip_x = cx + lean * 0.4
    sh_x = cx + lean

    # 1. Legs (back leg slightly darker for depth separation)
    leg_w = max(4, int(13 * s))
    lx_foot = cx - 12 * s - stride
    rx_foot = cx + 12 * s + stride
    d.line((hip_x - 8 * s, hip_y, lx_foot, foot_y - 4 * s), fill=_mix(spec["pants"], "#000000", 0.22, alpha), width=leg_w)
    d.line((hip_x + 8 * s, hip_y, rx_foot, foot_y - 4 * s), fill=_rgba(spec["pants"], alpha), width=leg_w)
    # Shoes
    for fx in (lx_foot, rx_foot):
        x_lo = fx - (9 * s if fdir > 0 else 13 * s)
        x_hi = fx + (13 * s if fdir > 0 else 9 * s)
        d.rounded_rectangle((x_lo, foot_y - 8 * s, x_hi, foot_y + 2 * s),
                            radius=max(2, int(4 * s)), fill=_rgba(spec["shoes"], alpha))

    # 2. Articulated 2-segment back arm (shoulder -> elbow -> hand)
    u_arm = 23 * s
    f_arm = 21 * s
    arm_w = max(3, int(9.5 * s))
    b_sh_x = sh_x - 16 * s * fdir
    b_sh_y = sh_y + 8 * s
    b_el_x = b_sh_x + math.cos(l_arm_ang) * u_arm * (-fdir)
    b_el_y = b_sh_y + math.sin(l_arm_ang) * u_arm
    b_hand_x = b_el_x + math.cos(l_arm_ang + l_elbow_bend) * f_arm * (-fdir)
    b_hand_y = b_el_y + math.sin(l_arm_ang + l_elbow_bend) * f_arm
    back_col = _mix(spec["coat"], "#000000", 0.18, alpha)
    d.line((b_sh_x, b_sh_y, b_el_x, b_el_y), fill=back_col, width=arm_w)
    d.line((b_el_x, b_el_y, b_hand_x, b_hand_y), fill=back_col, width=max(3, int(8.5 * s)))
    d.ellipse((b_el_x - arm_w * 0.48, b_el_y - arm_w * 0.48, b_el_x + arm_w * 0.48, b_el_y + arm_w * 0.48), fill=back_col)
    d.ellipse((b_hand_x - 5.2 * s, b_hand_y - 5.2 * s, b_hand_x + 5.2 * s, b_hand_y + 5.2 * s), fill=_rgba(spec["skin"], alpha))

    # 3. Layered torso / coat / Roman tunic + cloak trim
    torso = [
        (sh_x - 21 * s, sh_y),
        (sh_x + 21 * s, sh_y),
        (hip_x + 19 * s, hip_y + 8 * s),
        (hip_x - 19 * s, hip_y + 8 * s),
    ]
    d.polygon(torso, fill=_rgba(spec["coat"], alpha), outline=_rgba("#0d1520", int(alpha * 0.45)))
    # Consistent sash / lapel / belt / scarf visual signature
    if char_id == "marcus_surveyor":
        # Roman red draped cloak over shoulder + leather belt
        d.polygon([
            (sh_x - 22 * s, sh_y), (sh_x + 8 * s, sh_y + 4 * s),
            (hip_x - 6 * s, hip_y + 6 * s), (hip_x - 25 * s, hip_y + 14 * s),
        ], fill=_rgba(spec["trim"], alpha))
        d.rectangle((hip_x - 19 * s, hip_y - 6 * s, hip_x + 19 * s, hip_y + 2 * s), fill=_rgba("#593720", alpha))
    elif char_id in ("dr_aria_scientist", "leo_engineer"):
        # Lab lapel / cleanroom zipper & ID badge
        d.polygon([(sh_x - 8 * s, sh_y), (sh_x + 8 * s, sh_y), (sh_x, sh_y + 26 * s)], fill=_rgba(spec["trim"], alpha))
        d.rounded_rectangle((sh_x + 6 * s, sh_y + 18 * s, sh_x + 16 * s, sh_y + 30 * s), radius=2, fill=_rgba("#ffc96d", alpha))
    else:
        # Warm scarf / collar trim
        d.rounded_rectangle((sh_x - 16 * s, sh_y - 4 * s, sh_x + 16 * s, sh_y + 10 * s),
                            radius=max(2, int(5 * s)), fill=_rgba(spec["trim"], alpha))

    # 4. Neck & Head with consistent hair, eyes (with natural blink!), eyebrows, and expression
    d.rectangle((sh_x - 6 * s, head_cy + 14 * s, sh_x + 6 * s, sh_y + 4 * s), fill=_mix(spec["skin"], "#000000", 0.08, alpha))
    hr = 21 * s
    hx = sh_x + math.sin(head_tilt) * 6 * s
    hy = head_cy
    # Hair back silhouette
    if spec["hair_style"] == "bob":
        d.ellipse((hx - hr * 1.15, hy - hr * 1.12, hx + hr * 1.15, hy + hr * 0.95), fill=_rgba(spec["hair"], alpha))
    elif spec["hair_style"] == "bun":
        d.ellipse((hx - hr * 1.08, hy - hr * 1.08, hx + hr * 1.08, hy + hr * 0.65), fill=_rgba(spec["hair"], alpha))
        d.ellipse((hx - 14 * s * fdir - 11 * s, hy - hr * 1.25, hx - 14 * s * fdir + 11 * s, hy - hr * 0.30), fill=_rgba(spec["hair"], alpha))
    # Face circle
    d.ellipse((hx - hr, hy - hr, hx + hr, hy + hr), fill=_rgba(spec["skin"], alpha))
    # Hair fringe cap
    d.chord((hx - hr * 1.06, hy - hr * 1.14, hx + hr * 1.06, hy + hr * 0.45), 195, 345, fill=_rgba(spec["hair"], alpha))
    if spec.get("headgear") == "laurel_band":
        d.arc((hx - hr * 0.95, hy - hr * 0.85, hx + hr * 0.95, hy + hr * 0.25), 205, 335, fill=_rgba("#e8b468", alpha), width=max(2, int(4 * s)))

    # Expressive eyes (deterministic brief blink every ~3.2s)
    blink = (int(t * 24) % 76) in (0, 1)
    ex1 = hx + (4 * fdir - 6) * s
    ex2 = hx + (4 * fdir + 6) * s
    ey = hy - 2 * s + head_tilt * 10 * s
    if blink:
        d.line((ex1 - 3 * s, ey, ex1 + 3 * s, ey), fill=_rgba("#161922", alpha), width=max(2, int(2.5 * s)))
        d.line((ex2 - 3 * s, ey, ex2 + 3 * s, ey), fill=_rgba("#161922", alpha), width=max(2, int(2.5 * s)))
    else:
        er = max(2.0, 3.0 * s)
        d.ellipse((ex1 - er, ey - er, ex1 + er, ey + er), fill=_rgba("#161922", alpha))
        d.ellipse((ex2 - er, ey - er, ex2 + er, ey + er), fill=_rgba("#161922", alpha))
        # Subtle catchlight sparkle
        d.ellipse((ex1 - er * 0.4, ey - er * 0.6, ex1 + er * 0.2, ey), fill=(255, 255, 255, alpha))
        d.ellipse((ex2 - er * 0.4, ey - er * 0.6, ex2 + er * 0.2, ey), fill=(255, 255, 255, alpha))
    if spec.get("glasses"):
        gr = 6.5 * s
        d.ellipse((ex1 - gr, ey - gr, ex1 + gr, ey + gr), outline=_rgba("#243242", alpha), width=max(1, int(2 * s)))
        d.ellipse((ex2 - gr, ey - gr, ex2 + gr, ey + gr), outline=_rgba("#243242", alpha), width=max(1, int(2 * s)))
        d.line((ex1 + gr, ey, ex2 - gr, ey), fill=_rgba("#243242", alpha), width=max(1, int(2 * s)))

    # Eyebrows & mouth matching expression
    by_brow = ey - 7 * s
    if expression in ("alert", "shocked"):
        d.line((ex1 - 4 * s, by_brow - 2 * s, ex1 + 4 * s, by_brow + 1 * s), fill=_rgba(spec["hair"], alpha), width=max(1, int(2.2 * s)))
        d.line((ex2 - 4 * s, by_brow + 1 * s, ex2 + 4 * s, by_brow - 2 * s), fill=_rgba(spec["hair"], alpha), width=max(1, int(2.2 * s)))
        d.ellipse((hx + 3 * fdir * s - 4 * s, hy + 6 * s, hx + 3 * fdir * s + 4 * s, hy + 13 * s), fill=_rgba("#401e24", alpha))
    elif expression == "amazed":
        d.arc((hx + 3 * fdir * s - 6 * s, hy + 4 * s, hx + 3 * fdir * s + 6 * s, hy + 14 * s), 0, 180, fill=_rgba("#401e24", alpha), width=max(2, int(2.6 * s)))
    elif expression == "focused":
        d.line((ex1 - 4 * s, by_brow, ex1 + 4 * s, by_brow + 1.5 * s), fill=_rgba(spec["hair"], alpha), width=max(1, int(2.2 * s)))
        d.line((ex2 - 4 * s, by_brow + 1.5 * s, ex2 + 4 * s, by_brow), fill=_rgba(spec["hair"], alpha), width=max(1, int(2.2 * s)))
        d.line((hx + 3 * fdir * s - 5 * s, hy + 9 * s, hx + 3 * fdir * s + 5 * s, hy + 9 * s), fill=_rgba("#401e24", alpha), width=max(2, int(2.2 * s)))
    else:  # curious / friendly smile
        d.arc((hx + 3 * fdir * s - 6 * s, hy + 3 * s, hx + 3 * fdir * s + 6 * s, hy + 12 * s), 15, 165, fill=_rgba("#401e24", alpha), width=max(2, int(2.4 * s)))

    # 5. Articulated 2-segment front arm (shoulder -> elbow -> hand) + held interactive prop
    f_sh_x = sh_x + 15 * s * fdir
    f_sh_y = sh_y + 8 * s
    f_el_x = f_sh_x + math.cos(r_arm_ang) * u_arm * fdir
    f_el_y = f_sh_y + math.sin(r_arm_ang) * u_arm
    f_hand_x = f_el_x + math.cos(r_arm_ang + r_elbow_bend) * f_arm * fdir
    f_hand_y = f_el_y + math.sin(r_arm_ang + r_elbow_bend) * f_arm
    front_col = _rgba(spec["coat"], alpha)
    d.line((f_sh_x, f_sh_y, f_el_x, f_el_y), fill=front_col, width=arm_w)
    d.line((f_el_x, f_el_y, f_hand_x, f_hand_y), fill=front_col, width=max(3, int(8.5 * s)))
    d.ellipse((f_el_x - arm_w * 0.48, f_el_y - arm_w * 0.48, f_el_x + arm_w * 0.48, f_el_y + arm_w * 0.48), fill=front_col)
    d.ellipse((f_hand_x - 5.2 * s, f_hand_y - 5.2 * s, f_hand_x + 5.2 * s, f_hand_y + 5.2 * s), fill=_rgba(spec["skin"], alpha))

    # Held props physically anchored to the hand!
    if prop == "smartphone":
        d.rounded_rectangle((f_hand_x - 7 * s, f_hand_y - 16 * s, f_hand_x + 11 * s, f_hand_y + 6 * s),
                            radius=3, fill=_rgba("#162333", alpha), outline=_rgba("#5eead4", alpha), width=2)
        d.rectangle((f_hand_x - 4 * s, f_hand_y - 12 * s, f_hand_x + 8 * s, f_hand_y + 2 * s), fill=_rgba("#38d9e8", int(alpha * 0.85)))
    elif prop == "groma":
        # Roman surveying groma staff + horizontal cross + plumb bobs!
        gx = f_hand_x + 12 * s * fdir
        d.line((gx, foot_y, gx, f_hand_y - 48 * s), fill=_rgba("#8c5e34", alpha), width=max(2, int(4 * s)))
        d.line((gx - 28 * s, f_hand_y - 44 * s, gx + 28 * s, f_hand_y - 44 * s), fill=_rgba("#e8b468", alpha), width=max(2, int(4 * s)))
        for px_o in (-26 * s, 26 * s):
            d.line((gx + px_o, f_hand_y - 44 * s, gx + px_o, f_hand_y - 10 * s), fill=_rgba("#f7efe4", alpha), width=1)
            d.ellipse((gx + px_o - 3 * s, f_hand_y - 12 * s, gx + px_o + 3 * s, f_hand_y - 6 * s), fill=_rgba("#e8b468", alpha))
    elif prop == "scroll":
        d.rounded_rectangle((f_hand_x - 10 * s, f_hand_y - 14 * s, f_hand_x + 20 * s, f_hand_y + 10 * s),
                            radius=3, fill=_rgba("#f3e3c3", alpha), outline=_rgba("#b5894f", alpha), width=2)
    elif prop == "mallet":
        d.line((f_hand_x, f_hand_y, f_hand_x + 22 * s * fdir, f_hand_y - 18 * s), fill=_rgba("#8c5e34", alpha), width=max(2, int(4 * s)))
        d.rounded_rectangle((f_hand_x + 16 * s * fdir - 10 * s, f_hand_y - 28 * s, f_hand_x + 16 * s * fdir + 10 * s, f_hand_y - 12 * s),
                            radius=3, fill=_rgba("#635952", alpha), outline=_rgba("#e8b468", alpha), width=2)
    elif prop == "wafer":
        wr = 18 * s
        d.ellipse((f_hand_x - wr, f_hand_y - wr, f_hand_x + wr, f_hand_y + wr),
                  fill=_rgba("#1d5f78", alpha), outline=_rgba("#5eead4", alpha), width=2)
        for gi in (-8, 0, 8):
            d.line((f_hand_x + gi * s, f_hand_y - wr * 0.75, f_hand_x + gi * s, f_hand_y + wr * 0.75), fill=_rgba("#38d9e8", 160), width=1)
    elif prop == "clipboard":
        d.rounded_rectangle((f_hand_x - 8 * s, f_hand_y - 16 * s, f_hand_x + 14 * s, f_hand_y + 12 * s),
                            radius=3, fill=_rgba("#d9e6ee", alpha), outline=_rgba("#3898b8", alpha), width=2)
    elif prop == "coffee_cup":
        d.rounded_rectangle((f_hand_x - 6 * s, f_hand_y - 8 * s, f_hand_x + 8 * s, f_hand_y + 8 * s),
                            radius=2, fill=_rgba("#f7efe4", alpha), outline=_rgba("#c28e5c", alpha), width=2)


# ---------------------------------------------------------------------------
# Reusable Stylized World & Mediterranean Maps
# ---------------------------------------------------------------------------

_WORLD_CONTINENTS: tuple[tuple[tuple[float, float], ...], ...] = (
    ((0.05, 0.24), (0.14, 0.15), (0.28, 0.18), (0.33, 0.28), (0.27, 0.38),
     (0.22, 0.44), (0.24, 0.50), (0.19, 0.50), (0.13, 0.39), (0.07, 0.33)),
    ((0.32, 0.10), (0.40, 0.08), (0.42, 0.18), (0.35, 0.20)),
    ((0.23, 0.53), (0.32, 0.55), (0.37, 0.64), (0.33, 0.77), (0.27, 0.88),
     (0.24, 0.85), (0.24, 0.70), (0.20, 0.60)),
    ((0.44, 0.24), (0.52, 0.17), (0.61, 0.18), (0.62, 0.28), (0.55, 0.35),
     (0.47, 0.36), (0.44, 0.31)),
    ((0.44, 0.39), (0.55, 0.38), (0.63, 0.47), (0.60, 0.62), (0.55, 0.78),
     (0.50, 0.77), (0.47, 0.62), (0.41, 0.51)),
    ((0.60, 0.17), (0.76, 0.14), (0.92, 0.21), (0.93, 0.35), (0.85, 0.48),
     (0.77, 0.54), (0.72, 0.47), (0.68, 0.51), (0.62, 0.42), (0.59, 0.31)),
    ((0.77, 0.66), (0.89, 0.64), (0.94, 0.73), (0.89, 0.81), (0.79, 0.79), (0.76, 0.73)),
)


def _draw_world_continents(d: ImageDraw.ImageDraw, pal: dict, box: tuple[int, int, int, int], alpha: int = 225) -> None:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    for gx in range(1, 6):
        d.line((x0 + w * gx / 6.0, y0, x0 + w * gx / 6.0, y1), fill=_rgba(pal["grid"], 65), width=1)
    for gy in range(1, 5):
        d.line((x0, y0 + h * gy / 5.0, x1, y0 + h * gy / 5.0), fill=_rgba(pal["grid"], 65), width=1)
    for cont in _WORLD_CONTINENTS:
        pts = [(x0 + px * w, y0 + py * h) for px, py in cont]
        d.polygon(pts, fill=_rgba(pal["surface"], alpha), outline=_rgba(pal["primary"], min(255, alpha)))
        d.line(pts + [pts[0]], fill=_rgba(pal["primary"], int(alpha * 0.85)), width=2)


# ---------------------------------------------------------------------------
# 3-Plane Layered Environment Backdrops (Far / Mid / Foreground)
# ---------------------------------------------------------------------------

def _draw_city_skyline(d: ImageDraw.ImageDraw, pal: dict, horizon_y: float, t: float,
                       shake: float = 0.0, night: bool = False) -> None:
    # Far mountain silhouette
    mtn = [(0, horizon_y), (120, horizon_y - 130), (260, horizon_y - 60), (430, horizon_y - 165),
           (590, horizon_y - 80), (720, horizon_y - 135), (720, horizon_y + 40), (0, horizon_y + 40)]
    d.polygon(mtn, fill=_mix(pal["bg_bot"], pal["surface"], 0.55, 220))
    # Drifting clouds in sky
    for ci in range(3):
        cx = ((120 + ci * 240 + t * (24 + ci * 8)) % 820) - 50
        cy = 220 + ci * 52
        d.rounded_rectangle((cx - 46, cy - 14, cx + 46, cy + 14), radius=14, fill=_rgba(pal["ink"], 35 if night else 65))
    # Midground buildings
    bldgs = [
        (24, 78, 175), (112, 64, 230), (186, 86, 155), (285, 72, 260),
        (370, 92, 195), (475, 68, 240), (556, 80, 168), (646, 66, 210),
    ]
    for bi, (bx, bw, bh) in enumerate(bldgs):
        sway = shake * (bh / 190.0)
        top_y = horizon_y - bh
        col = _mix(pal["surface"], pal["bg_top"], 0.35 if bi % 2 == 0 else 0.15, 242)
        d.polygon([
            (bx, horizon_y), (bx + bw, horizon_y),
            (bx + bw + sway, top_y), (bx + sway, top_y),
        ], fill=col, outline=_rgba(pal["primary"], 130))
        # Warm lit windows
        for wy in range(int(top_y + 18), int(horizon_y - 22), 28):
            for wx in range(int(bx + 12), int(bx + bw - 16), 22):
                lit = ((wx + wy + bi * 7) % 3) != 0
                if lit:
                    ws = sway * ((horizon_y - wy) / max(1.0, bh))
                    d.rectangle((wx + ws, wy, wx + 12 + ws, wy + 15),
                                fill=_rgba(pal["secondary"], 205 if night else 160))
    # Sidewalk & road foreground
    d.rectangle((0, horizon_y, 720, horizon_y + 32), fill=_mix(pal["surface"], pal["muted"], 0.35, 245))
    d.rectangle((0, horizon_y + 32, 720, 960), fill=_rgba("#161d26", 248))
    # Dashed road centerline
    for rx in range(20, 720, 76):
        d.rectangle((rx, horizon_y + 72, rx + 40, horizon_y + 78), fill=_rgba(pal["secondary"], 165))


def _draw_roman_landscape(d: ImageDraw.ImageDraw, pal: dict, horizon_y: float, t: float) -> None:
    # Warm Mediterranean hills + warm golden sun + distant stone aqueduct silhouette
    d.ellipse((520, 185, 625, 290), fill=_rgba(pal["primary"], 65))
    _glow(d, 572, 238, 28, pal["primary"])
    hills = [(0, horizon_y), (150, horizon_y - 105), (340, horizon_y - 45), (540, horizon_y - 125),
             (720, horizon_y - 65), (720, horizon_y + 40), (0, horizon_y + 40)]
    d.polygon(hills, fill=_mix(pal["bg_bot"], pal["surface"], 0.72, 230))
    # Distant aqueduct arches
    aq_y = horizon_y - 68
    d.rectangle((40, aq_y - 14, 460, aq_y), fill=_rgba(pal["muted"], 145))
    for ax in range(55, 440, 48):
        d.rectangle((ax, aq_y, ax + 12, horizon_y), fill=_rgba(pal["muted"], 135))
        d.arc((ax + 10, aq_y - 4, ax + 50, aq_y + 34), 180, 360, fill=_rgba(pal["muted"], 145), width=4)
    # Cypress silhouettes
    for cx_t, ch in ((60, 88), (94, 72), (618, 95), (658, 76)):
        d.ellipse((cx_t - 11, horizon_y - ch, cx_t + 11, horizon_y + 6), fill=_rgba("#1e2e24", 230))
    # Warm ochre earth ground
    d.rectangle((0, horizon_y, 720, 960), fill=_rgba("#3c2e22", 245))
    d.line((0, horizon_y, 720, horizon_y), fill=_rgba(pal["primary"], 195), width=3)


# ---------------------------------------------------------------------------
# 30+ Dedicated Shot Renderers (Science: Earthquakes | History: Rome | Tech: Semiconductors)
# ---------------------------------------------------------------------------

def _render_illustrated_arc_shot(
    d: ImageDraw.ImageDraw,
    kind: str,
    shot: dict[str, Any],
    pal: dict[str, str],
    t: float,
    shot_idx: int,
) -> bool:
    """Dispatch Illustrated Atlas (Follow the Bolt, Water Cycle, Satellite Orbit, Universal) & rich domain shots cleanly."""
    from production.water import atlas_assets, camera_engine, illustrated_assets, illustrated_characters

    base_kind, _, sub_stage = str(kind or "").partition(":")
    # Smoothly map sub-shot stage slices so a multi-shot macro scene flows continuously instead of resetting,
    # and apply genuine multi-camera cinematic framing (wide -> mid -> detail -> macro focus) per stage
    # so every sub-shot has distinct composition without ever collapsing to dark generic cards!
    t_eff = float(t)
    stage_cam: tuple[float, float, float] | None = None
    if sub_stage:
        st_low = sub_stage.lower()
        # Extract optional _vN seed appended by uniqueness redesign for guaranteed distinct framing
        v_num = 0
        if "_v" in st_low:
            try:
                v_num = int(st_low.rsplit("_v", 1)[-1])
            except ValueError:
                v_num = 0
        if "_open" in st_low or st_low == "open":
            t_eff = 0.0 + 0.44 * t
            stage_cam = (1.14, -42.0, -24.0)
        elif "_mid" in st_low or st_low == "mid":
            t_eff = 0.28 + 0.46 * t
            stage_cam = (1.24, 54.0, -16.0)
        elif "_detail" in st_low or st_low == "detail":
            t_eff = 0.54 + 0.46 * t
            stage_cam = (1.36, -64.0, 44.0)
        elif "_focus" in st_low or st_low == "focus":
            t_eff = 0.16 + 0.72 * t
            stage_cam = (1.32, 66.0, 48.0)
        elif "_payoff" in st_low or st_low == "payoff":
            t_eff = 0.62 + 0.38 * t
            stage_cam = (1.20, 0.0, -56.0)
        elif "_close" in st_low or st_low == "close":
            t_eff = 0.36 + 0.56 * t
            stage_cam = (1.42, -26.0, -38.0)
        elif "_left" in st_low:
            t_eff = 0.22 + 0.55 * t
            stage_cam = (1.28, -76.0, 12.0)
        elif "_right" in st_low:
            t_eff = 0.42 + 0.52 * t
            stage_cam = (1.28, 76.0, -14.0)
        if v_num > 0:
            # Collision-free prime-sized (17) multi-camera framing + phase offset bank so
            # repeated beats in a 24-shot episode never share identical framing or phase.
            v_bank = (
                (1.16, -54.0, -32.0),
                (1.28,  62.0,  38.0),
                (1.36, -68.0,  48.0),
                (1.22,  74.0, -44.0),
                (1.42,  -8.0,  68.0),
                (1.30, -44.0, -64.0),
                (1.38,  52.0,  18.0),
                (1.18, -76.0,  14.0),
                (1.34,  28.0, -72.0),
                (1.44, -60.0, -12.0),
                (1.25,  66.0,  64.0),
                (1.40,  14.0, -52.0),
                (1.20, -34.0,  70.0),
                (1.32,  78.0, -18.0),
                (1.46, -48.0,  34.0),
                (1.27, -18.0, -68.0),
                (1.35,  42.0,  58.0),
            )
            slot = (v_num * 5 + shot_idx * 3) % len(v_bank)
            stage_cam = v_bank[slot]
            t_eff = (0.11 * (slot % 9) + 0.42 * float(t)) % 1.0

    if stage_cam is not None and not base_kind.startswith(("bolt_", "wc_")):
        # Apply crisp vector-space multi-camera framing to repeated/staged domain shots
        sz, sdx, sdy = stage_cam
        d = camera_engine.CameraVectorDraw(d, zoom=sz, dx=sdx, dy=sdy)
    elif stage_cam is not None and "_v" in sub_stage.lower():
        # Subtle editorial re-framing only when explicitly requested on bolt_/wc_ collision pass
        sz, sdx, sdy = stage_cam
        d = camera_engine.CameraVectorDraw(d, zoom=min(1.16, sz), dx=sdx * 0.42, dy=sdy * 0.42)

    # ==================== GOLDEN REFERENCE: FOLLOW THE BOLT (TECTONIC ATLAS) ====================
    if base_kind.startswith("bolt_"):
        return atlas_assets.draw_bolt_atlas_scene(d, base_kind, pal, t_eff)

    # ==================== ILLUSTRATED ATLAS: WATER CYCLE ====================
    if base_kind.startswith("wc_"):
        return atlas_assets.draw_water_cycle_atlas_scene(d, base_kind, pal, t_eff)

    # ==================== ILLUSTRATED ATLAS: SPACE & SATELLITE ORBIT ====================
    if base_kind.startswith("sat_0"):
        sat_var = int(shot.get("shot_variant") or 0) + (shot_idx if sub_stage else 0)
        return atlas_assets.draw_satellite_atlas_scene(d, base_kind, pal, t_eff, variant=sat_var)

    # ==================== ILLUSTRATED ATLAS: UNIVERSAL TOPIC-SPECIFIC ====================
    if base_kind == "atlas_universal":
        return atlas_assets.draw_universal_atlas_scene(
            d,
            str(shot.get("topic") or ""),
            str(shot.get("narration_segment") or ""),
            pal,
            t_eff,
            shot_idx=shot_idx,
        )

    kind = base_kind
    t = t_eff

    char = shot.get("character") if isinstance(shot.get("character"), dict) else None
    cid = str((char or {}).get("id") or "")
    cact = str((char or {}).get("action") or "explaining")
    cexpr = str((char or {}).get("expression") or "curious")
    cprop = (char or {}).get("prop")

    def _guide_bust(gx: float = 160.0, act: str | None = None, facing: int = 1) -> None:
        if char and cid:
            illustrated_characters.draw_illustrated_guide(
                d, cid, gx, 1002.0, 1.12, t,
                framing="bust_foreground", view="front",
                action=act or cact, expression=cexpr, facing=facing, prop=cprop,
            )

    def _guide_full(gx: float, fy: float, scale: float = 0.96, facing: int = 1) -> None:
        if char and cid:
            illustrated_characters.draw_illustrated_guide(
                d, cid, gx, fy, scale, t,
                framing="full_body", view="three_quarter",
                action=cact, expression=cexpr, facing=facing, prop=cprop,
            )

    # ==================== OFFSHORE OIL & GAS ARC ====================
    if kind == "offshore_hero_platform":
        illustrated_assets.draw_illustrated_environment(d, "offshore_ocean_day", pal, 595, t)
        atlas_assets.draw_atlas_contour_overlay(d, t, color_hex="#6ED4D0", alpha=54)
        illustrated_assets.draw_illustrated_industrial_object(d, "offshore_platform", pal, t, cx=395, cy=540, scale=1.0)
        _guide_bust(155.0, act="introducing")
        return True
    if kind == "offshore_vs_onshore_map":
        illustrated_assets.draw_illustrated_environment(d, "offshore_ocean_day", pal, 515, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "offshore_vs_onshore_pan", pal, t)
        _guide_bust(555.0, act="comparing", facing=-1)
        return True
    if kind == "offshore_drilling_strata":
        illustrated_assets.draw_illustrated_environment(d, "subsurface_geology_cutaway", pal, 385, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "drilling_rig_operation", pal, t)
        return True
    if kind == "offshore_subsea_tree":
        illustrated_assets.draw_illustrated_environment(d, "offshore_ocean_day", pal, 285, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "subsea_wellhead_tree", pal, t)
        return True
    if kind == "offshore_pipeline_flow":
        illustrated_assets.draw_illustrated_environment(d, "offshore_ocean_day", pal, 275, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "subsea_pipeline_flow", pal, t)
        _guide_bust(150.0, act="pointing_up")
        return True
    if kind == "offshore_separator_process":
        illustrated_assets.draw_illustrated_environment(d, "onshore_facility_day", pal, 640, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "oil_gas_separator", pal, t)
        return True
    if kind == "offshore_fpso_vessel":
        illustrated_assets.draw_illustrated_environment(d, "offshore_ocean_day", pal, 585, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "fpso_vessel", pal, t)
        _guide_bust(555.0, act="explaining", facing=-1)
        return True
    if kind == "offshore_power_turbine":
        illustrated_assets.draw_illustrated_environment(d, "control_room_console", pal, 620, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "turbine_generator", pal, t)
        return True
    if kind == "offshore_worker_console":
        illustrated_assets.draw_illustrated_environment(d, "control_room_console", pal, 620, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "control_room_comparison", pal, t)
        _guide_bust(360.0, act="holding_tablet")
        return True
    if kind == "offshore_export_outro":
        illustrated_assets.draw_illustrated_environment(d, "offshore_ocean_day", pal, 540, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "offshore_vs_onshore_pan", pal, t)
        _guide_bust(165.0, act="thumbs_up")
        return True

    # ==================== PETROLEUM RESERVOIR ARC ====================
    if kind == "res_surface_horizon":
        illustrated_assets.draw_illustrated_environment(d, "onshore_facility_day", pal, 540, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "petroleum_reservoir_cutaway", pal, t)
        _guide_bust(155.0, act="introducing")
        return True
    if kind == "res_rock_strata_layers":
        illustrated_assets.draw_illustrated_environment(d, "subsurface_geology_cutaway", pal, 285, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "petroleum_reservoir_cutaway", pal, t)
        return True
    if kind == "res_porous_sandstone_zoom":
        illustrated_assets.draw_illustrated_environment(d, "subsurface_geology_cutaway", pal, 260, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "reservoir_porous_rock_macro", pal, t)
        return True
    if kind == "res_anticline_three_zones":
        illustrated_assets.draw_illustrated_environment(d, "subsurface_geology_cutaway", pal, 265, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "petroleum_reservoir_cutaway", pal, t)
        _guide_bust(565.0, act="pointing_diagram", facing=-1)
        return True
    if kind == "res_drilling_penetration":
        illustrated_assets.draw_illustrated_environment(d, "subsurface_geology_cutaway", pal, 385, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "drilling_rig_operation", pal, t)
        return True
    if kind == "res_drive_mechanisms":
        illustrated_assets.draw_illustrated_environment(d, "control_room_console", pal, 620, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "reservoir_drive_comparison", pal, t)
        return True
    if kind == "res_separator_surface":
        illustrated_assets.draw_illustrated_environment(d, "onshore_facility_day", pal, 650, t)
        illustrated_assets.draw_illustrated_industrial_object(d, "oil_gas_separator", pal, t)
        _guide_bust(155.0, act="explaining")
        return True
    if kind == "res_field_summary_outro":
        illustrated_assets.draw_illustrated_environment(d, "subsurface_geology_cutaway", pal, 275, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "petroleum_reservoir_cutaway", pal, t)
        _guide_bust(160.0, act="thumbs_up")
        return True

    # ==================== SPACE & SATELLITE ORBIT ARC ====================
    if kind == "sat_earth_orbit_overview":
        illustrated_assets.draw_illustrated_environment(d, "deep_space_earth_horizon", pal, 760, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "illustrated_earth_satellite_orbit", pal, t, cx=360, cy=485, scale=0.96)
        _guide_bust(148.0, act="introducing")
        return True
    if kind == "sat_swing_push_analogy":
        illustrated_assets.draw_illustrated_environment(d, "deep_space_earth_horizon", pal, 760, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "orbital_swing_physics_analogy", pal, t, variant="swing_push")
        _guide_bust(150.0, act="comparing")
        return True
    if kind == "sat_orbital_velocity_vectors":
        illustrated_assets.draw_illustrated_environment(d, "deep_space_earth_horizon", pal, 760, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "illustrated_earth_satellite_orbit", pal, t, cx=360, cy=520, scale=1.08)
        return True
    if kind == "sat_angular_momentum_top":
        illustrated_assets.draw_illustrated_environment(d, "deep_space_earth_horizon", pal, 760, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "orbital_swing_physics_analogy", pal, t, variant="spinning_top")
        _guide_bust(560.0, act="pointing_diagram", facing=-1)
        return True
    if kind == "sat_hardware_solar_dish":
        illustrated_assets.draw_illustrated_environment(d, "deep_space_earth_horizon", pal, 760, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "satellite_closeup_hardware", pal, t)
        return True
    if kind == "sat_vacuum_coast_no_fuel":
        illustrated_assets.draw_illustrated_environment(d, "deep_space_earth_horizon", pal, 760, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "orbital_swing_physics_analogy", pal, t, variant="rolling_ball_vacuum")
        return True
    if kind == "sat_long_orbit_outro":
        illustrated_assets.draw_illustrated_environment(d, "deep_space_earth_horizon", pal, 760, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "illustrated_earth_satellite_orbit", pal, t, cx=395, cy=495, scale=0.98)
        _guide_bust(150.0, act="thumbs_up")
        return True

    # ==================== ILLUSTRATED SEISMIC ARCS ====================
    if kind == "eq_illustrated_valley_fault":
        illustrated_assets.draw_illustrated_environment(d, "seismic_valley_surface", pal, 480, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "seismic_fault_rupture_illustrated", pal, t)
        return True
    if kind == "eq_illustrated_particles":
        illustrated_assets.draw_illustrated_environment(d, "seismic_valley_surface", pal, 240, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "seismic_particle_mechanics_illustrated", pal, t)
        return True
    if kind == "eq_illustrated_station":
        illustrated_assets.draw_illustrated_environment(d, "seismic_valley_surface", pal, 645, t)
        illustrated_assets.draw_illustrated_scientific_object(d, "seismic_station_seismograph_illustrated", pal, t)
        _guide_bust(150.0, act="holding_tablet")
        return True

    return False


def render_cinematic_shot(
    d: ImageDraw.ImageDraw,
    shot: dict[str, Any],
    pal: dict[str, str],
    t: float,
    shot_idx: int,
) -> None:
    """Render one complete, layered A+C illustrated shot at local progress t in [0, 1]."""
    kind = str(shot.get("shot_renderer") or "universal_story_shot")
    if _render_illustrated_arc_shot(d, kind, shot, pal, t, shot_idx):
        return
    if kind.startswith("composed:"):
        from production.water import asset_library as assets_lib
        assets_lib.render_composed_archetype_shot(d, shot, pal, t, shot_idx)
        return
    # Strip stage/variant suffix (e.g. `eq_surface_reaction:s1_payoff_v2`) and apply vector
    # multi-camera framing so eq_*, rome_*, semi_* shots render their true subject scene
    # rather than falling through to a generic fallback!
    base_kind, _, sub_stage = kind.partition(":")
    if sub_stage:
        from production.water import camera_engine
        st_low = sub_stage.lower()
        v_num = 0
        if "_v" in st_low:
            try:
                v_num = int(st_low.rsplit("_v", 1)[-1])
            except ValueError:
                v_num = 0
        v_bank = (
            (1.16, -48.0, -28.0),
            (1.24,  52.0,  32.0),
            (1.30, -56.0,  40.0),
            (1.20,  58.0, -36.0),
            (1.34,  -8.0,  52.0),
            (1.26, -38.0, -50.0),
            (1.32,  44.0,  16.0),
            (1.18, -60.0,  12.0),
            (1.28,  24.0, -54.0),
            (1.36, -48.0, -10.0),
            (1.22,  54.0,  48.0),
            (1.33,  12.0, -42.0),
            (1.19, -28.0,  54.0),
            (1.27,  60.0, -14.0),
            (1.35, -40.0,  28.0),
            (1.23, -16.0, -52.0),
            (1.29,  36.0,  46.0),
        )
        slot = (v_num * 5 + shot_idx * 3 + len(sub_stage)) % len(v_bank)
        sz, sdx, sdy = v_bank[slot]
        d = camera_engine.CameraVectorDraw(d, zoom=sz, dx=sdx, dy=sdy)
        t = (0.11 * (slot % 9) + 0.42 * float(t)) % 1.0
    kind = base_kind
    char = shot.get("character") or {}
    _rig_fn = globals()["draw_character_rig"]
    # Minimal Character Policy: suppress Layer-1 hardcoded characters whenever shot explicitly omits character
    if not char and str(shot.get("character_staging") or "") == "none_subject_focus":
        draw_character_rig = lambda *a, **k: None  # noqa: E731
    else:
        draw_character_rig = _rig_fn
    variant = int(shot.get("shot_variant") or 0)
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    # Subtle lighting/time-of-day atmospheric differentiation on secondary appearances
    night_var = bool(variant % 2 == 1)

    # ==================== EPISODE A: SCIENCE — EARTHQUAKES ====================
    if kind == "eq_city_morning":
        _draw_city_skyline(d, pal, 695, t, shake=0.0, night=night_var)
        # Illustrated sedan car gliding along street + Maya walking peacefully
        car_x = _lerp(-110, 790, t) if variant == 0 else _lerp(780, -110, t)
        d.rounded_rectangle((car_x, 738, car_x + 96, 766), radius=9, fill=_rgba(prim, 240), outline=_rgba(ink, 220), width=2)
        d.polygon([(car_x + 18, 738), (car_x + 30, 718), (car_x + 68, 718), (car_x + 80, 738)],
                  fill=_mix(prim, ink, 0.25, 240), outline=_rgba(ink, 210))
        d.polygon([(car_x + 24, 736), (car_x + 33, 722), (car_x + 64, 722), (car_x + 73, 736)],
                  fill=_rgba("#162838", 230))
        hl_x = car_x + (94 if variant == 0 else 2)
        _glow(d, hl_x, 750, 5, sec)
        d.ellipse((car_x + 14, 758, car_x + 30, 774), fill=_rgba("#10151d", 252), outline=_rgba(ink, 190), width=2)
        d.ellipse((car_x + 66, 758, car_x + 82, 774), fill=_rgba("#10151d", 252), outline=_rgba(ink, 190), width=2)
        mx = _lerp(185, 315, _ease_in_out(t)) if variant == 0 else _lerp(515, 395, _ease_in_out(t))
        draw_character_rig(d, "maya_resident", mx, 718, 1.05, t, action="walking", expression="curious",
                           facing=1 if variant == 0 else -1, prop="coffee_cup")

    elif kind == "eq_valley_buildings_sway":
        # Wide urban valley skyline with multiple tall buildings visibly swaying under lateral S-wave shear!
        horizon_y = 690
        # Subtle ground vibration & lateral shear wave phase
        shear_wave = math.sin(t * 14.0)
        ground_jx = 7.0 * math.sin(t * 26.0)
        # Distant valley ridges framing the urban basin
        valley_far = [
            (0, horizon_y), (95, horizon_y - 165), (215, horizon_y - 95),
            (360, horizon_y - 140), (520, horizon_y - 88), (645, horizon_y - 175),
            (720, horizon_y - 115), (720, horizon_y + 30), (0, horizon_y + 30),
        ]
        d.polygon(valley_far, fill=_mix(pal["bg_bot"], pal["surface"], 0.48, 225))
        valley_mid = [
            (0, horizon_y), (145, horizon_y - 85), (340, horizon_y - 52),
            (565, horizon_y - 92), (720, horizon_y - 58), (720, horizon_y + 25), (0, horizon_y + 25),
        ]
        d.polygon(valley_mid, fill=_mix(pal["bg_bot"], pal["surface"], 0.65, 230))
        # Subtle seismic shockwave arcs radiating up from valley floor behind skyline
        for rk in range(3):
            ru = (t * 1.45 + rk * 0.33) % 1.0
            rx, ry = 85 + ru * 320, 35 + ru * 150
            d.arc(
                (360 - rx, horizon_y + 20 - ry, 360 + rx, horizon_y + 20 + ry),
                185, 355, fill=_rgba(acc, int(195 * (1.0 - ru))), width=3,
            )
        # Multiple distinct tall urban buildings swaying in phase-shifted lateral oscillation
        towers = [
            (28, 72, 225, True),
            (114, 82, 315, True),
            (212, 74, 255, False),
            (300, 92, 365, True),
            (408, 76, 285, False),
            (498, 86, 335, True),
            (600, 82, 240, False),
        ]
        for bi, (bx, bw, bh, has_spire) in enumerate(towers):
            phase = t * 13.5 + bi * 0.55
            osc = math.sin(phase)
            # Taller buildings visibly sway more at the roofline under S-wave shear
            sway = (22.0 + (bh / 365.0) * 18.0) * osc
            base_x = bx + ground_jx * 0.45
            top_y = horizon_y - bh
            b_col = _mix(pal["surface"], pal["bg_top"], 0.30 if bi % 2 == 0 else 0.14, 246)
            roof_l = (base_x + sway, top_y)
            roof_r = (base_x + bw + sway, top_y)
            d.polygon(
                [(base_x, horizon_y), (base_x + bw, horizon_y), roof_r, roof_l],
                fill=b_col, outline=_rgba(prim, 185),
            )
            # Rooftop antenna / spire emphasizing lateral sway
            if has_spire:
                sx = base_x + bw * 0.5 + sway
                d.line((sx, top_y, sx + sway * 0.22, top_y - 34), fill=_rgba(ink, 220), width=3)
                _glow(d, sx + sway * 0.22, top_y - 34, 4, acc if bi == 3 else sec)
            # Lit skyscraper window grid shearing smoothly with each floor's height
            for wy in range(int(top_y + 20), int(horizon_y - 24), 26):
                frac = (horizon_y - wy) / max(1.0, float(bh))
                ws = sway * frac
                for wx in range(int(base_x + 12), int(base_x + bw - 16), 20):
                    if ((wx + wy + bi * 11) % 3) != 0:
                        d.rectangle(
                            (wx + ws, wy, wx + 11 + ws, wy + 14),
                            fill=_rgba(sec, 210 if bi in (1, 3, 5) else 165),
                        )
            # Dynamic curved oscillation motion-arcs flanking the tallest swaying towers
            if bh >= 300:
                arc_dir = 1 if osc >= 0 else -1
                for k_arc in range(2):
                    pad = 14 + k_arc * 12
                    alpha_arc = int(220 - k_arc * 65)
                    if arc_dir > 0:
                        ax0 = roof_r[0] + pad - 18
                        d.arc((ax0, top_y + 8, ax0 + 26, top_y + 72), 295, 65, fill=_rgba(sec, alpha_arc), width=3)
                    else:
                        ax0 = roof_l[0] - pad - 8
                        d.arc((ax0, top_y + 8, ax0 + 26, top_y + 72), 115, 245, fill=_rgba(sec, alpha_arc), width=3)
        # Valley street & undulating seismic S-wave ground shear cutaway below skyline
        pts_surf = []
        pts_deep = []
        for gx in range(0, 740, 20):
            gy = horizon_y + 6 * math.sin(gx / 48.0 - t * 14.0)
            pts_surf.append((gx, gy))
            pts_deep.append((gx, gy + 240))
        d.polygon(pts_surf + list(reversed(pts_deep)), fill=_rgba("#241d26", 248), outline=_rgba(acc, 210))
        d.line(pts_surf, fill=_rgba(sec, 240), width=5)
        # Opposing lateral shear arrows in the valley soil showing S-wave ground motion
        sh_off = 22.0 * shear_wave
        _arrow(d, 195 + sh_off, horizon_y + 68, 335 + sh_off, horizon_y + 68, _rgba(acc, 240), width=6, head=14)
        _arrow(d, 525 - sh_off, horizon_y + 112, 385 - sh_off, horizon_y + 112, _rgba(prim, 235), width=6, head=14)
        _tag(d, 360, horizon_y + 168, "S-WAVE LATERAL SHEAR · VALLEY SWAY", pal, alpha=235, accent=True)

    elif kind == "eq_coffee_ripple":
        # Close-up foreground cafe table + coffee mug with subtle concentric seismic precursor ripples!
        d.rectangle((0, 620, 720, 960), fill=_rgba("#2e2625", 245))
        d.line((0, 620, 720, 620), fill=_rgba(sec, 190), width=4)
        # Large illustrated coffee cup
        cx, cy = 360, 520
        d.rounded_rectangle((cx - 115, cy - 40, cx + 115, cy + 165), radius=24,
                            fill=_rgba(ink, 240), outline=_rgba(prim, 220), width=4)
        d.arc((cx + 92, cy - 10, cx + 168, cy + 115), 270, 90, fill=_rgba(ink, 235), width=14)
        # Coffee liquid surface with rippling seismic rings!
        d.ellipse((cx - 106, cy - 66, cx + 106, cy - 6), fill=_rgba("#4a2d1b", 250), outline=_rgba(sec, 220), width=3)
        for rk in range(3):
            ru = (t * 2.2 + rk * 0.33) % 1.0
            rx, ry = 18 + ru * 76, 5 + ru * 22
            d.ellipse((cx - rx, cy - 36 - ry, cx + rx, cy - 36 + ry),
                      outline=_rgba(sec, int(235 * (1.0 - ru))), width=3)
        # Maya looking curiously down at the rippling mug
        draw_character_rig(d, "maya_resident", 145, 760, 1.15, t, action="pointing_down", expression="curious")

    elif kind == "eq_descent_underground":
        # Dramatic vertical camera dive from city sidewalk straight down into layered Earth crust!
        shift = _ease_in_out(t) * 145.0
        surf_y = 470 - shift
        _draw_city_skyline(d, pal, surf_y, t)
        draw_character_rig(d, "maya_resident", 220, surf_y + 16, 0.72, t, action="looking_up", expression="curious")
        # Layered geological strata revealed below surface
        layers = [
            (0, 125, "#3a2e24", "SOIL & SEDIMENT"),
            (125, 290, "#2f2629", "UPPER CRUST"),
            (290, 470, "#241d26", "TECTONIC BEDROCK"),
            (470, 680, "#421e1c", "HOT UPPER MANTLE"),
        ]
        for off0, off1, col_h, lbl in layers:
            y0, y1 = surf_y + 32 + off0, surf_y + 32 + off1
            if y1 > 210 and y0 < 980:
                d.rectangle((0, max(210, y0), 720, min(980, y1)), fill=_rgba(col_h, 245))
                d.line((0, y0, 720, y0), fill=_rgba(sec, 130), width=2)
                if 260 < (y0 + y1) / 2 < 870:
                    _tag(d, 535, (y0 + y1) / 2, lbl, pal, alpha=210)
        # Glowing fault seam cracking downward
        _poly_prog(d, [(360, surf_y + 50), (335, surf_y + 230), (370, surf_y + 420), (315, surf_y + 590)],
                   _tl(t, 0.15, 0.75), _rgba(acc, 240), width=6)

    elif kind == "eq_mantle_convection":
        # Earth interior heat engine: rising glowing magma plumes driving tectonic plates overhead
        d.rectangle((0, 360, 720, 430), fill=_rgba(surf, 245), outline=_rgba(prim, 210), width=3)
        d.rectangle((0, 430, 720, 910), fill=_rgba("#381818", 240))
        # Left & right convection loops
        for side, cx_l in ((-1, 210), (1, 510)):
            d.arc((cx_l - 125, 495, cx_l + 125, 795), 0, 360, fill=_rgba(acc, 120), width=4)
            for pk in range(5):
                ang = (t * 2.4 * side + pk * 2 * math.pi / 5.0)
                px = cx_l + 125 * math.cos(ang)
                py = 645 + 150 * math.sin(ang)
                _glow(d, px, py, 9, sec if py < 645 else acc)
        _arrow(d, 260, 395, 110, 395, _rgba(prim, 245), width=6, head=14)
        _arrow(d, 460, 395, 610, 395, _rgba(prim, 245), width=6, head=14)
        _tag(d, 360, 325, "MANTLE CONVECTION DRIVES PLATES", pal, alpha=230)

    elif kind == "eq_global_plates_map":
        _draw_world_continents(d, pal, (20, 255, 700, 765), alpha=225)
        # Glowing Pacific Ring of Fire + Mid-Atlantic tectonic seams
        seams = [
            [(145, 340), (190, 470), (225, 600), (245, 720)],
            [(565, 310), (615, 435), (605, 565), (645, 685)],
            [(345, 290), (355, 445), (370, 585), (365, 725)],
        ]
        prog = _tl(t, 0.08, 0.78)
        for sp in seams:
            _poly_prog(d, sp, prog, _rgba(acc, 240), width=5)
            for pt in sp[::2]:
                _glow(d, pt[0], pt[1], 7, sec)
        draw_character_rig(d, "dr_aria_scientist", 118, 905, 0.92, t, action="pointing", expression="focused", prop="clipboard")
        _tag(d, 430, 845, "TECTONIC PLATE BOUNDARIES", pal, alpha=230, accent=True)

    elif kind == "eq_plates_locking":
        # Close-up of two jagged tectonic rock slabs grinding and locking with building elastic strain!
        jagged = [(375, 280), (345, 385), (392, 485), (332, 595), (382, 700), (340, 840)]
        strain = _ease_in_out(t)
        tremor = 3.5 * strain * math.sin(t * 42.0)
        left_p = [(0, 280)] + [(x + tremor, y) for x, y in jagged] + [(0, 840)]
        right_p = [(720, 280)] + [(x - tremor, y) for x, y in jagged] + [(720, 840)]
        d.polygon(left_p, fill=_rgba(surf, 240), outline=_rgba(prim, 210))
        d.polygon(right_p, fill=_rgba("#2e2226", 242), outline=_rgba(sec, 210))
        d.line([(x, y) for x, y in jagged], fill=_mix(sec, acc, strain, 250), width=6)
        # Growing red pressure arrows + stress sparks at locked teeth
        arr_len = _lerp(75, 165, strain)
        _arrow(d, 85, 540, 85 + arr_len, 540, _rgba(acc, 245), width=8, head=18)
        _arrow(d, 635, 540, 635 - arr_len, 540, _rgba(acc, 245), width=8, head=18)
        for sx, sy in jagged[1:-1]:
            _glow(d, sx, sy, 6 + 10 * strain, acc)
        _tag(d, 360, 240, f"STORED ELASTIC STRESS  {int(30 + 68 * strain)}%", pal, alpha=235, accent=True)

    elif kind == "eq_scientist_fault_brief":
        # Dr. Aria standing beside an illustrated elastic-rebound cutaway explaining plate deformation
        d.rounded_rectangle((240, 260, 680, 740), radius=18, fill=_rgba(pal["bg_top"], 215), outline=_rgba(prim, 200), width=3)
        bend = 42 * math.sin(_ease_in_out(t) * math.pi * 0.65)
        for ri in range(5):
            ry = 330 + ri * 78
            pts = [(275, ry), (385, ry + bend * 0.4), (460, ry + bend), (535, ry - bend * 0.4), (645, ry)]
            d.line(pts, fill=_rgba(sec if ri == 2 else prim, 225), width=5)
        d.line((460, 285, 460, 715), fill=_rgba(acc, 235), width=4)
        draw_character_rig(d, "dr_aria_scientist", 135, 815, 1.15, t, action="pointing_diagram", expression="focused", prop="clipboard")
        _tag(d, 460, 775, "ROCK BENDS LIKE A SPRING", pal, alpha=225)

    elif kind == "eq_fault_rupture_snap":
        # Dramatic rupture snap + hypocenter flash launching concentric P & S waves toward surface town!
        surf_y = 455
        snap = _tl(t, 0.16, 0.20, _ease_spring)
        slip = 32 * snap
        shake = 16 * math.sin(t * 38.0) * math.exp(-max(0.0, t - 0.22) * 3.5) if t > 0.18 else 0.0
        _draw_city_skyline(d, pal, surf_y, t, shake=shake)
        d.polygon([(0, surf_y + 20 - slip * 0.35), (390, surf_y + 20 - slip * 0.35), (275, 920), (0, 920)],
                  fill=_rgba(surf, 242), outline=_rgba(prim, 205))
        d.polygon([(390, surf_y + 20 + slip * 0.35), (720, surf_y + 20 + slip * 0.35), (720, 920), (275, 920)],
                  fill=_rgba("#2b1e24", 245), outline=_rgba(sec, 205))
        d.line((390, surf_y + 20, 275, 920), fill=_rgba(acc, 250), width=7)
        hypo = (335, 685)
        _glow(d, hypo[0], hypo[1], 16 + 10 * snap, acc)
        if t > 0.15:
            wu = _clamp01((t - 0.15) / 0.85)
            for rk in range(3):
                pr = ((wu * 1.6 + rk * 0.25) % 1.0) * 430
                d.ellipse((hypo[0] - pr, hypo[1] - pr, hypo[0] + pr, hypo[1] + pr),
                          outline=_rgba(prim, int(235 * (1.0 - pr / 440.0))), width=4)
            sr = max(12.0, wu * 310)
            d.ellipse((hypo[0] - sr, hypo[1] - sr, hypo[0] + sr, hypo[1] + sr),
                      outline=_rgba(acc, int(240 * (1.0 - wu * 0.45))), width=7)
            _tag(d, 170, 565, "P-WAVES", pal, alpha=225)
            _tag(d, 555, 565, "S-WAVES", pal, alpha=230, accent=True)

    elif kind == "eq_p_vs_s_waves":
        # Clean dual mechanism cutaway: P-wave compression vs S-wave shear
        _tag(d, 360, 275, "P-WAVE · COMPRESSIONAL", pal, alpha=235)
        for r in range(4):
            for c in range(11):
                bx, by = 105 + c * 51, 345 + r * 42
                dx = 15 * math.sin(c * 0.85 - t * 14.0)
                col = sec if math.cos(c * 0.85 - t * 14.0) > 0.35 else prim
                d.ellipse((bx + dx - 7, by - 7, bx + dx + 7, by + 7), fill=_rgba(col, 240))
        _arrow(d, 130, 520, 590, 520, _rgba(prim, 235), width=4, head=13)
        _tag(d, 360, 595, "S-WAVE · TRANSVERSE SHEAR", pal, alpha=235, accent=True)
        for r in range(4):
            for c in range(11):
                bx, by = 105 + c * 51, 665 + r * 44
                dy = 23 * math.sin(c * 0.72 - t * 9.5)
                d.ellipse((bx - 7, by + dy - 7, bx + 7, by + dy + 7), fill=_rgba(acc, 240))
        _arrow(d, 130, 855, 590, 855, _rgba(acc, 235), width=4, head=13)

    elif kind == "eq_surface_reaction":
        # Street-level shaking reaction: buildings oscillating, lamp swaying, Maya bracing safely!
        shake = 18 * math.sin(t * 32.0) * (1.0 - 0.4 * t)
        _draw_city_skyline(d, pal, 710, t, shake=shake)
        # Swaying streetlamp
        d.line((560, 710, 560 + shake * 1.4, 515), fill=_rgba(ink, 230), width=6)
        _glow(d, 560 + shake * 1.4, 515, 14, sec)
        draw_character_rig(d, "maya_resident", 275 + shake * 0.3, 735, 1.22, t,
                           action="bracing_tremor", expression="shocked")

    elif kind == "eq_seismograph_triangulation":
        # Live seismograph tracing P-arrival -> S-arrival above 3-station epicenter triangulation map
        d.rounded_rectangle((58, 255, 662, 485), radius=14, fill=_rgba(pal["bg_top"], 235), outline=_rgba(prim, 215), width=3)
        d.line((82, 370, 638, 370), fill=_rgba(pal["grid"], 140), width=2)
        pts = []
        for k in range(92):
            u = k / 91.0
            x = _lerp(88, 632, u)
            amp = 3.0 if u < 0.22 else (24.0 * math.exp(-((u - 0.30) * 4.5) ** 2) + 8.0 if u < 0.50 else 76.0 * math.exp(-max(0.0, u - 0.56) * 3.6))
            pts.append((x, 370 + amp * math.sin(u * 96.0)))
        tip = _poly_prog(d, pts, _tl(t, 0.04, 0.88, _ease_in_out), _rgba(sec, 245), width=3)
        if tip:
            _glow(d, tip[0], tip[1], 7, acc)
        _tag(d, 255, 295, "P-WAVE", pal, alpha=220)
        _tag(d, 470, 295, "S-WAVE", pal, alpha=230, accent=True)
        _draw_world_continents(d, pal, (56, 525, 664, 885), alpha=190)
        epi = (375, 695)
        tri_u = _tl(t, 0.20, 0.64)
        for sx, sy in ((210, 630), (520, 615), (360, 825)):
            r = math.hypot(epi[0] - sx, epi[1] - sy) * tri_u
            d.ellipse((sx - r, sy - r, sx + r, sy + r), outline=_rgba(prim, 200), width=3)
            _glow(d, sx, sy, 6, prim)
        if tri_u > 0.72:
            _glow(d, epi[0], epi[1], 12, acc)
            _tag(d, epi[0], epi[1] - 32, "EPICENTER", pal, alpha=235, accent=True)

    elif kind == "eq_resilient_city_outro":
        # Safe base-isolated modern city + calm sunset + Dr. Aria & Maya standing in unity over cutaway
        _draw_city_skyline(d, pal, 620, t, shake=0.0, night=night_var)
        d.rectangle((0, 650, 720, 920), fill=_rgba("#241f26", 240))
        # Base-isolator seismic dampers under buildings glowing teal
        for bx in (135, 315, 505):
            d.rounded_rectangle((bx, 622, bx + 62, 652), radius=6, fill=_rgba(prim, 225), outline=_rgba(ink, 220), width=2)
        draw_character_rig(d, "dr_aria_scientist", 245, 760, 1.05, t, action="explaining", expression="curious", prop="clipboard")
        draw_character_rig(d, "maya_resident", 465, 760, 1.05, t, action="looking_up", expression="amazed", facing=-1)
        _tag(d, 360, 845, "BASE-ISOLATED SEISMIC ENGINEERING", pal, alpha=225)

    elif kind == "eq_phone_early_warning":
        # Close-up early-warning smartphone showing fast P-wave detection alerting Maya seconds before S-wave!
        _draw_city_skyline(d, pal, 730, t, shake=0.0, night=True)
        px0, py0, px1, py1 = 275, 295, 595, 755
        d.rounded_rectangle((px0, py0, px1, py1), radius=30, fill=_rgba("#0d1522", 248), outline=_rgba(prim, 240), width=5)
        d.rounded_rectangle((px0 + 18, py0 + 28, px1 - 18, py1 - 32), radius=18, fill=_rgba("#162333", 245))
        # Pulsing warning beacon + expanding P-wave arrival countdown ring
        pulse = 0.5 + 0.5 * math.sin(t * 16.0)
        d.rounded_rectangle((px0 + 36, py0 + 52, px1 - 36, py0 + 132), radius=12,
                            fill=_rgba(acc, int(170 + 75 * pulse)), outline=_rgba(ink, 235), width=2)
        _tag(d, (px0 + px1) / 2, py0 + 92, "SEISMIC ALERT · P-WAVE", pal, alpha=245, accent=True)
        # Mini radar inside phone screen
        rcx, rcy = (px0 + px1) / 2, py0 + 275
        for rk in range(3):
            rr = 28 + ((t * 1.4 + rk * 0.33) % 1.0) * 100
            d.ellipse((rcx - rr, rcy - rr, rcx + rr, rcy + rr), outline=_rgba(sec, int(230 * (1.0 - rr / 135.0))), width=3)
        _glow(d, rcx, rcy, 10, acc)
        draw_character_rig(d, "maya_resident", 145, 790, 1.18, t, action="holding_phone", expression="alert", prop="smartphone")

    elif kind == "eq_magnitude_scale":
        # Illustrated logarithmic magnitude comparison (M5 -> M6 -> M7 = 32x energy jump each step!)
        base_y = 750
        d.line((165, base_y, 675, base_y), fill=_rgba(ink, 210), width=3)
        steps = [
            (225, 34, "M5 · 1x", prim, 785),
            (365, 76, "M6 · 32x", sec, 785),
            (555, 132, "M7 · 1,000x", acc, 785),
        ]
        for si, (cx_m, max_r, lbl, col, ly) in enumerate(steps):
            su = _tl(t, si * 0.18, 0.36, _ease_spring)
            r = max(10.0, max_r * su)
            d.ellipse((cx_m - r, base_y - 35 - r * 2, cx_m + r, base_y - 35), fill=_rgba(col, 155), outline=_rgba(ink, 230), width=3)
            _glow(d, cx_m, base_y - 35 - r, max(5.0, r * 0.18), col)
            _tag(d, cx_m, ly, lbl, pal, alpha=int(235 * su), accent=(si == 2))
        _tag(d, 415, 315, "EACH STEP = 32x MORE ENERGY", pal, alpha=230)
        draw_character_rig(d, "dr_aria_scientist", 98, 865, 0.96, t, action="pointing_diagram", expression="focused", prop="clipboard")

    elif kind == "eq_surface_rolling_waves":
        # Illustrated street cross-section showing Rayleigh/Love rolling surface waves rippling the ground!
        pts_top = []
        pts_bot = []
        for x in range(0, 740, 20):
            wy = 585 + 32 * math.sin(x / 58.0 - t * 12.0)
            pts_top.append((x, wy))
            pts_bot.append((x, wy + 250))
        d.polygon(pts_top + list(reversed(pts_bot)), fill=_rgba("#2b232a", 245), outline=_rgba(acc, 230))
        d.line(pts_top, fill=_rgba(sec, 245), width=6)
        # Tilting lampposts and buildings riding the rolling ground waves
        for bx in (110, 285, 470, 610):
            by = 585 + 32 * math.sin(bx / 58.0 - t * 12.0)
            slope = 0.55 * math.cos(bx / 58.0 - t * 12.0)
            bh = 125 if bx in (285, 470) else 95
            tilt = slope * 28
            d.polygon([(bx - 26, by), (bx + 26, by), (bx + 26 + tilt, by - bh), (bx - 26 + tilt, by - bh)],
                      fill=_rgba(surf, 240), outline=_rgba(prim, 225))
        _tag(d, 360, 295, "SURFACE WAVES · GROUND ROLL", pal, alpha=235, accent=True)

    # ==================== EPISODE B: HISTORY — ROMAN ROADS ====================
    elif kind == "rome_hills_establishing":
        _draw_roman_landscape(d, pal, 645, t)
        # Wide Roman road curving from foreground toward sunlit hills
        road_poly = [(210, 930), (510, 930), (405, 645), (325, 645)]
        d.polygon(road_poly, fill=_rgba("#8f7a62", 245), outline=_rgba(prim, 220))
        draw_character_rig(d, "marcus_surveyor", 245, 765, 1.15, t, action="holding_scroll", expression="focused", prop="scroll")

    elif kind == "rome_groma_survey":
        _draw_roman_landscape(d, pal, 655, t)
        # Marcus sighting straight line through bronze Roman groma across wooden stakes!
        draw_character_rig(d, "marcus_surveyor", 185, 755, 1.20, t, action="surveying_groma", expression="focused", prop="groma")
        line_u = _tl(t, 0.15, 0.72)
        _poly_prog(d, [(245, 640), (655, 640)], line_u, _rgba(sec, 240), width=4, arrow=True)
        for sk, sx in enumerate((360, 480, 600)):
            su = _tl(t, 0.25 + sk * 0.16, 0.25, _ease_spring)
            if su > 0.05:
                sh = 62 * su
                d.rectangle((sx - 4, 710 - sh, sx + 4, 710), fill=_rgba("#9e6b3b", 245))
                d.polygon([(sx + 4, 710 - sh), (sx + 26, 718 - sh), (sx + 4, 726 - sh)], fill=_rgba(acc, 235))
        _tag(d, 465, 585, "GROMA STRAIGHT-LINE SURVEYING", pal, alpha=230)

    elif kind == "rome_trench_digging":
        _draw_roman_landscape(d, pal, 525, t)
        # Excavated roadbed trench (fossa) with Roman workers preparing solid bedrock base
        dig_u = _tl(t, 0.08, 0.65)
        trench_d = _lerp(560, 745, dig_u)
        d.polygon([(110, 525), (610, 525), (565, trench_d), (155, trench_d)], fill=_rgba("#241b15", 245), outline=_rgba(prim, 210))
        d.rectangle((155, trench_d - 22, 565, trench_d), fill=_rgba("#594b40", 245))
        draw_character_rig(d, "roman_mason", 265, trench_d - 16, 0.96, t, action="hammering", expression="focused", prop="mallet")
        draw_character_rig(d, "marcus_surveyor", 625, 560, 0.92, t, action="pointing_down", expression="focused", facing=-1, prop="scroll")
        _tag(d, 360, 805, "EXCAVATED FOUNDATION TRENCH", pal, alpha=230)

    elif kind == "rome_layered_strata":
        # Progressive 4-layer Roman road engineering build (Statumen -> Rudus -> Nucleus -> Summa Crusta)
        strata = [
            (725, 815, "#594b3e", "STATUMEN · HEAVY FOUNDATION"),
            (635, 725, "#78624d", "RUDUS · CRUSHED STONE"),
            (548, 635, "#9c7b5c", "NUCLEUS · VOLCANIC MORTAR"),
            (478, 548, "#c9a579", "SUMMA CRUSTA · BASALT PAVERS"),
        ]
        for li, (y0, y1, col_h, lbl) in enumerate(strata):
            lu = _tl(t, li * 0.18, 0.32, _ease_spring)
            if lu < 0.04:
                continue
            dy = (1.0 - lu) * 65.0
            if li == 3:
                poly = [(78, y1 + dy), (78, y0 + 20 + dy), (360, y0 - 16 + dy), (642, y0 + 20 + dy), (642, y1 + dy)]
                d.polygon(poly, fill=_rgba(col_h, 245), outline=_rgba(ink, 230))
                for vx in range(118, 610, 44):
                    d.line((vx, y0 + 4 + dy, vx - 6, y1 + dy), fill=_rgba(pal["bg_top"], 170), width=3)
            else:
                d.rectangle((78, y0 + dy, 642, y1 + dy), fill=_rgba(col_h, 242), outline=_rgba(prim, 210), width=2)
            _tag(d, 360, (y0 + y1) / 2 + dy, lbl, pal, alpha=int(230 * lu), accent=(li == 3))

    elif kind == "rome_stone_masons":
        # Close-up street construction: Roman mason fitting basalt flagstones with wooden mallet & ox cart behind
        _draw_roman_landscape(d, pal, 580, t)
        # Wooden supply cart with spoked wheels rolling in background
        cart_x = _lerp(420, 520, _ease_in_out(t))
        d.rectangle((cart_x, 515, cart_x + 125, 565), fill=_rgba("#7d5230", 240), outline=_rgba(prim, 210), width=2)
        for wx in (cart_x + 26, cart_x + 98):
            d.ellipse((wx - 22, 555, wx + 22, 599), outline=_rgba(prim, 235), width=5)
            ang = t * 6.0
            d.line((wx - 18 * math.cos(ang), 577 - 18 * math.sin(ang), wx + 18 * math.cos(ang), 577 + 18 * math.sin(ang)), fill=_rgba(prim, 200), width=2)
        # Fitted polygonal paving stones in foreground
        for si in range(6):
            su = _tl(t, si * 0.11, 0.28, _ease_spring)
            sx = 70 + si * 98
            sy = _lerp(660, 742, su)
            d.rounded_rectangle((sx, sy, sx + 88, sy + 52), radius=8, fill=_rgba("#b89a78", int(245 * su)), outline=_rgba(ink, 210), width=2)
        draw_character_rig(d, "roman_mason", 230, 755, 1.18, t, action="laying_stone", expression="focused", prop="mallet")
        draw_character_rig(d, "marcus_surveyor", 510, 755, 1.05, t, action="explaining", expression="curious", facing=-1, prop="scroll")

    elif kind == "rome_drainage_rain":
        # Crowned stone road shedding animated rain smoothly into twin side drainage ditches!
        # Animated slanted rain streaks
        for rk in range(28):
            ru = (t * 2.5 + rk / 28.0) % 1.0
            rx = 40 + (rk * 27) % 640
            ry = _lerp(220, 560, ru)
            d.line((rx, ry, rx - 8, ry + 24), fill=_rgba(sec, 195), width=3)
        # Crowned road surface
        d.polygon([(85, 600), (360, 540), (635, 600), (635, 760), (85, 760)], fill=_rgba("#b8956a", 245), outline=_rgba(ink, 225))
        # Side drainage channels filling with blue-teal runoff
        d.polygon([(20, 598), (85, 598), (72, 700), (20, 700)], fill=_rgba(sec, 185), outline=_rgba(sec, 240))
        d.polygon([(635, 598), (700, 598), (700, 700), (648, 700)], fill=_rgba(sec, 185), outline=_rgba(sec, 240))
        _arrow(d, 340, 528, 95, 585, _rgba(sec, 245), width=6, head=15)
        _arrow(d, 380, 528, 625, 585, _rgba(sec, 245), width=6, head=15)
        _tag(d, 360, 815, "CAMBERED CROWN & DRAINAGE DITCHES", pal, alpha=235)

    elif kind == "rome_completed_highway":
        # Completed stone Roman Via with carved milestone & Marcus walking briskly along finished road
        _draw_roman_landscape(d, pal, 605, t)
        d.polygon([(125, 920), (595, 920), (435, 605), (285, 605)], fill=_rgba("#baa07e", 245), outline=_rgba(ink, 210))
        # Carved Roman milestone (Miliarium) on right shoulder
        d.rounded_rectangle((535, 595, 588, 715), radius=14, fill=_rgba("#dfd1ba", 245), outline=_rgba(prim, 220), width=3)
        d.text((547, 635), "XII", font=_font(20), fill=_rgba("#382b22", 245))
        mx = _lerp(245, 365, _ease_in_out(t))
        draw_character_rig(d, "marcus_surveyor", mx, 795, 1.18, t, action="walking", expression="amazed", prop="scroll")

    elif kind == "rome_empire_network_map":
        # Aerial Mediterranean / European network expanding from Rome across the empire!
        _draw_world_continents(d, pal, (-420, 95, 920, 1080), alpha=228)
        rome = (355, 515)
        routes = [
            [rome, (285, 445), (210, 390), (145, 335)],   # Gaul & Britannia
            [rome, (255, 540), (155, 545)],               # Hispania
            [rome, (445, 535), (550, 560), (630, 595)],   # Greece & Anatolia
            [rome, (430, 625), (520, 705)],               # Egypt
            [rome, (320, 615), (245, 665)],               # Carthage / North Africa
        ]
        net_u = _tl(t, 0.08, 0.80)
        for rp in routes:
            _poly_prog(d, rp, net_u, _rgba(prim, 240), width=5, arrow=True)
            _glow(d, rp[-1][0], rp[-1][1], 7, sec)
        _glow(d, rome[0], rome[1], 14, acc)
        _tag(d, rome[0], rome[1] - 34, "ROME · 80,000+ KM NETWORK", pal, alpha=238, accent=True)

    elif kind == "rome_quarry_stone_cut":
        # Roman basalt quarry: layered stepped stone cliff + Gaius splitting polygonal paving blocks!
        _draw_roman_landscape(d, pal, 595, t)
        # Stepped basalt cliff face on right
        cliff = [(370, 595), (390, 415), (510, 390), (545, 310), (720, 290), (720, 660), (370, 660)]
        d.polygon(cliff, fill=_rgba("#473d36", 248), outline=_rgba(prim, 210))
        # Cut paving slabs stacked neatly on wooden sled
        for si in range(4):
            su = _tl(t, si * 0.14, 0.30, _ease_spring)
            sx = 120 + (si % 2) * 86
            sy = 690 - (si // 2) * 44
            d.rounded_rectangle((sx, sy, sx + 74, sy + 36), radius=6, fill=_rgba("#8f7e6d", int(245 * su)), outline=_rgba(ink, 215), width=2)
        draw_character_rig(d, "roman_mason", 345, 745, 1.18, t, action="hammering", expression="focused", prop="mallet")
        # Impact chisel sparks on beat
        if math.sin(t * 10.0) > 0.65:
            _glow(d, 415, 650, 9, sec)
        _tag(d, 360, 825, "HAND-FITTED BASALT QUARRY BLOCKS", pal, alpha=230)

    elif kind == "rome_pozzolana_mortar":
        # Hydraulic Roman concrete: Volcanic Ash (Pozzolana) + Lime + Water binding into interlocking crystals!
        cx, cy = 360, 585
        d.rounded_rectangle((115, 455, 605, 735), radius=24, fill=_rgba("#2e241d", 242), outline=_rgba(prim, 230), width=4)
        # Three ingredient streams pouring smoothly into mixing basin
        ings = [
            (190, "VOLCANIC ASH", acc),
            (360, "LIME", ink),
            (530, "WATER", sec),
        ]
        for ii, (ix, ilbl, col) in enumerate(ings):
            iu = _tl(t, ii * 0.14, 0.36)
            _arrow(d, ix, 325, ix, _lerp(360, 485, iu), _rgba(col, 240), width=6, head=14)
            _tag(d, ix, 290, ilbl, pal, alpha=230, accent=(ii == 0))
        # Crystallizing hydraulic matrix glowing inside basin
        mix_u = _tl(t, 0.32, 0.56, _ease_spring)
        for k in range(12):
            kx = 170 + (k % 4) * 125 + 14 * math.sin(t * 4 + k)
            ky = 525 + (k // 4) * 68
            r = 14 * mix_u
            d.polygon([(kx, ky - r), (kx + r, ky), (kx, ky + r), (kx - r, ky)],
                      fill=_rgba(prim if k % 2 == 0 else sec, int(215 * mix_u)), outline=_rgba(ink, int(225 * mix_u)))
        _tag(d, 360, 785, "POZZOLANA HYDRAULIC CONCRETE", pal, alpha=235, accent=True)

    elif kind == "rome_aqueduct_bridge":
        # Multi-arch Roman stone bridge spanning a sparkling river valley with moving cart overhead!
        d.rectangle((0, 685, 720, 920), fill=_rgba("#1d4554", 242))
        for rx in range(40, 680, 95):
            sh = (rx + int(t * 90)) % 720
            d.line((sh, 745, sh + 48, 745), fill=_rgba(sec, 145), width=3)
        # Grand 4-arch stone masonry bridge
        d.rectangle((0, 470, 720, 520), fill=_rgba("#c2a47d", 248), outline=_rgba(ink, 215), width=3)
        for ax in (35, 205, 375, 545):
            d.rectangle((ax, 520, ax + 40, 725), fill=_rgba("#9e8160", 248), outline=_rgba(ink, 190))
            d.arc((ax + 30, 510, ax + 180, 675), 180, 360, fill=_rgba("#c2a47d", 248), width=18)
        # Rolling merchant cart crossing bridge roadway
        cx_c = _lerp(-90, 740, _ease_in_out(t))
        d.rounded_rectangle((cx_c, 420, cx_c + 96, 456), radius=6, fill=_rgba("#7d4f2d", 245), outline=_rgba(prim, 225), width=2)
        for wx in (cx_c + 20, cx_c + 74):
            d.ellipse((wx - 16, 446, wx + 16, 478), outline=_rgba(prim, 240), width=4)
        _tag(d, 360, 825, "STONE ARCH BRIDGES & VIADUCTS", pal, alpha=230)

    elif kind == "rome_road_vs_mud_compare":
        # Split-screen documentary comparison: Left = rutted muddy cart vs Right = fast Roman stone via!
        d.rectangle((36, 295, 348, 795), fill=_rgba("#2b1e17", 242), outline=_rgba(acc, 215), width=3)
        d.rectangle((372, 295, 684, 795), fill=_rgba("#27302c", 242), outline=_rgba(sec, 225), width=3)
        # Left stuck wagon wheel jittering in mud puddles
        j = 4 * math.sin(t * 28.0)
        d.ellipse((145 + j, 535, 245 + j, 635), outline=_rgba(acc, 240), width=8)
        d.rectangle((56, 615, 328, 745), fill=_rgba("#4a3322", 245))
        _tag(d, 192, 340, "UNPAVED MUD TRACK", pal, alpha=230)
        # Right smooth gliding wheel on crowned stone flags
        rx_w = _lerp(420, 620, _ease_in_out(t))
        d.ellipse((rx_w - 42, 525, rx_w + 42, 609), outline=_rgba(sec, 245), width=8)
        d.polygon([(388, 612), (528, 594), (668, 612), (668, 745), (388, 745)], fill=_rgba("#bca07c", 245), outline=_rgba(ink, 210))
        _arrow(d, 420, 480, 635, 480, _rgba(sec, 245), width=5, head=14)
        _tag(d, 528, 340, "ALL-WEATHER ROMAN VIA", pal, alpha=235, accent=True)

    elif kind == "rome_legion_march":
        # Stylized straight stone Roman highway with rhythmic travelers & supply cart marching toward horizon
        _draw_roman_landscape(d, pal, 565, t)
        d.polygon([(140, 920), (580, 920), (405, 565), (315, 565)], fill=_rgba("#bfa480", 248), outline=_rgba(ink, 215))
        # Repeating stone curbing and roadside milestones creating crisp perspective motion
        for mk in range(4):
            mu = (t * 0.9 + mk * 0.25) % 1.0
            my = _lerp(580, 880, mu * mu)
            mx_r = _lerp(425, 615, mu * mu)
            sc = _lerp(0.35, 1.0, mu)
            d.rounded_rectangle((mx_r, my - 46 * sc, mx_r + 22 * sc, my), radius=5, fill=_rgba("#e0d2ba", 240))
        # Marcus and Gaius striding briskly down the straight imperial highway
        draw_character_rig(d, "marcus_surveyor", _lerp(275, 345, t), 775, 1.12, t, action="walking", expression="focused", prop="scroll")
        draw_character_rig(d, "roman_mason", _lerp(435, 485, t), 745, 0.96, t, action="walking", expression="curious", prop="mallet")
        _tag(d, 360, 855, "RAPID TRADE, MESSENGERS & LEGIONS", pal, alpha=230)

    elif kind == "rome_modern_legacy":
        # Split time-lapse cutaway: ancient Roman stone foundation directly underneath a modern European highway!
        _draw_roman_landscape(d, pal, 505, t)
        reveal = _tl(t, 0.14, 0.56, _ease_in_out)
        # Ancient layered stone base (bottom)
        d.rectangle((60, 625, 660, 805), fill=_rgba("#7d654d", 245), outline=_rgba(prim, 230), width=3)
        _tag(d, 360, 715, "2,000-YEAR ROMAN FOUNDATION", pal, alpha=230)
        # Modern asphalt highway overlaid cleanly across top right portion
        split_x = int(_lerp(180, 660, reveal))
        d.rectangle((60, 525, split_x, 625), fill=_rgba("#242b33", 248), outline=_rgba(sec, 235), width=3)
        for dx_l in range(95, max(100, split_x - 30), 75):
            d.rectangle((dx_l, 570, dx_l + 42, 578), fill=_rgba(sec, 230))
        draw_character_rig(d, "marcus_surveyor", 155, 765, 1.05, t, action="looking_up", expression="amazed", prop="scroll")
        _tag(d, 360, 485, "MODERN ROUTES BUILT ON ROMAN ROADS", pal, alpha=235, accent=True)

    # ==================== EPISODE C: TECHNOLOGY — SEMICONDUCTORS ====================
    elif kind == "semi_device_desk":
        # Grounded modern workspace: Leo holding a glowing smartphone that initiates the mystery!
        d.rectangle((0, 710, 720, 960), fill=_rgba("#162534", 245))
        d.line((0, 710, 720, 710), fill=_rgba(prim, 210), width=3)
        # Glowing enlarged phone display hologram rising beside Leo
        hu = _tl(t, 0.14, 0.55, _ease_spring)
        d.rounded_rectangle((355, 315, 625, 665), radius=24, fill=_rgba("#0a1926", 240), outline=_rgba(prim, 235), width=4)
        for bi in range(4):
            by = 365 + bi * 64
            bw = int((185 - bi * 22) * hu)
            d.rounded_rectangle((390, by, 390 + max(18, bw), by + 36), radius=8,
                                fill=_rgba(prim if bi % 2 == 0 else sec, 195))
        draw_character_rig(d, "leo_engineer", 195, 765, 1.22, t, action="holding_phone", expression="curious", prop="smartphone")

    elif kind == "semi_pcb_circuit_zoom":
        # Detailed green/cyan PCB with copper traces, SMD capacitors, and racing electrical packets zooming into CPU!
        cx, cy = 360, 560
        scale = _lerp(0.88, 1.24, _ease_in_out(t))
        # Copper bus traces radiating from central CPU package
        for k in range(10):
            ang = k * (2 * math.pi / 10.0)
            p0 = (cx + math.cos(ang) * 95 * scale, cy + math.sin(ang) * 95 * scale)
            p1 = (cx + math.cos(ang) * 290 * scale, cy + math.sin(ang) * 290 * scale)
            d.line((p0, p1), fill=_rgba(prim if k % 2 == 0 else sec, 175), width=4)
            pu = (t * 1.8 + k * 0.13) % 1.0
            _glow(d, _lerp(p1[0], p0[0], pu), _lerp(p1[1], p0[1], pu), 6, sec if k % 2 else prim)
        # Central silicon processor die
        die = 115 * scale
        d.rounded_rectangle((cx - die, cy - die, cx + die, cy + die), radius=14,
                            fill=_rgba(surf, 245), outline=_rgba(prim, 245), width=4)
        inn = 78 * scale
        d.rounded_rectangle((cx - inn, cy - inn, cx + inn, cy + inn), radius=8,
                            fill=_rgba(pal["bg_top"], 240), outline=_rgba(sec, 230), width=3)
        _tag(d, cx, cy + die + 40, "SILICON PROCESSOR DIE", pal, alpha=230)

    elif kind == "semi_wafer_cleanroom":
        # Cleanroom lab: Leo holding glistening etched silicon wafer with enlarged wafer backdrop!
        wx, wy, wr = 475, 495, 165
        d.ellipse((wx - wr, wy - wr, wx + wr, wy + wr), fill=_rgba("#174961", 242), outline=_rgba(prim, 245), width=4)
        for gx in range(wx - 120, wx + 130, 32):
            d.line((gx, wy - 125, gx, wy + 125), fill=_rgba(prim, 110), width=2)
        for gy in range(wy - 120, wy + 130, 32):
            d.line((wx - 125, gy, wx + 125, gy), fill=_rgba(prim, 110), width=2)
        # Moving specular sheen sweeping across silicon wafer
        sh_x = _lerp(wx - wr, wx + wr, _ease_in_out(t))
        d.line((sh_x - 30, wy - wr, sh_x + 30, wy + wr), fill=_rgba(ink, 95), width=18)
        draw_character_rig(d, "leo_engineer", 185, 785, 1.22, t, action="holding_wafer", expression="focused", prop="wafer")
        _tag(d, wx, wy + wr + 36, "PURE SILICON WAFER", pal, alpha=230)

    elif kind == "semi_band_gap_compare":
        # Scientifically coherent Conductor vs Semiconductor vs Insulator comparison
        cols = [
            (145, "CONDUCTOR", 12, prim),
            (360, "SEMICONDUCTOR", 58, sec),
            (575, "INSULATOR", 135, acc),
        ]
        for ci, (cx_c, lbl, gap, col) in enumerate(cols):
            u = _tl(t, ci * 0.14, 0.42, _ease_spring)
            # Valence band (bottom) & Conduction band (top)
            d.rounded_rectangle((cx_c - 68, 635, cx_c + 68, 745), radius=8, fill=_rgba(surf, int(235 * u)), outline=_rgba(col, 230), width=3)
            c_top = 635 - gap - 105
            d.rounded_rectangle((cx_c - 68, c_top, cx_c + 68, c_top + 105), radius=8, fill=_rgba(col, int(115 * u)), outline=_rgba(col, 240), width=3)
            # Animated jumping electron in conductor & semiconductor (blocked in insulator!)
            if ci < 2 and u > 0.5:
                eu = (t * 1.8 + ci * 0.3) % 1.0
                ey = _lerp(685, c_top + 52, _ease_in_out(eu))
                _glow(d, cx_c, ey, 8, sec)
            _tag(d, cx_c, 785, lbl, pal, alpha=int(230 * u), accent=(ci == 1))

    elif kind in ("semi_pure_lattice", "semi_doping_np"):
        # Clean crystalline silicon lattice + Donor (P, free e-) & Acceptor (B, hole +) doping
        cols_n, rows_n, sp = 4, 4, 126
        pan = _lerp(-20, 20, _ease_in_out(t))
        ox = 360 - (cols_n - 1) * sp / 2 + pan
        oy = 555 - (rows_n - 1) * sp / 2
        bp = _tl(t, 0.0, 0.30)
        for r in range(rows_n):
            for c in range(cols_n):
                x, y = ox + c * sp, oy + r * sp
                if c < cols_n - 1:
                    d.line((x, y - 5, x + sp * bp, y - 5), fill=_rgba(prim, 155), width=3)
                    d.line((x, y + 5, x + sp * bp, y + 5), fill=_rgba(prim, 155), width=3)
                if r < rows_n - 1:
                    d.line((x - 5, y, x - 5, y + sp * bp), fill=_rgba(prim, 155), width=3)
                    d.line((x + 5, y, x + 5, y + sp * bp), fill=_rgba(prim, 155), width=3)
        fa = _font(21)
        is_dope = (kind == "semi_doping_np")
        p_in = _tl(t, 0.18, 0.28, _ease_spring) if is_dope else 0.0
        b_in = _tl(t, 0.32, 0.28, _ease_spring) if is_dope else 0.0
        for r in range(rows_n):
            for c in range(cols_n):
                x, y = ox + c * sp, oy + r * sp
                if is_dope and (r, c) == (1, 2) and p_in > 0.05:
                    dx, dy = _lerp(x + 210, x, _clamp01(p_in)), _lerp(y - 90, y, _clamp01(p_in))
                    d.ellipse((dx - 33, dy - 33, dx + 33, dy + 33), fill=_rgba(sec, 242), outline=_rgba(ink, 245), width=3)
                    d.text((dx - 8, dy - 12), "P", font=fa, fill=_rgba(pal["bg_top"], 255))
                elif is_dope and (r, c) == (2, 1) and b_in > 0.05:
                    dx, dy = _lerp(x - 210, x, _clamp01(b_in)), _lerp(y + 90, y, _clamp01(b_in))
                    d.ellipse((dx - 33, dy - 33, dx + 33, dy + 33), fill=_rgba(acc, 240), outline=_rgba(ink, 245), width=3)
                    d.text((dx - 8, dy - 12), "B", font=fa, fill=_rgba(pal["bg_top"], 255))
                else:
                    d.ellipse((x - 27, y - 27, x + 27, y + 27), fill=_rgba(surf, 242), outline=_rgba(prim, 235), width=3)
                    d.text((x - 11, y - 12), "Si", font=fa, fill=_rgba(ink, 245))
        if is_dope and t > 0.44:
            u = _ease_in_out(_clamp01((t - 0.44) / 0.54))
            _glow(d, ox + 2 * sp + 165 * u, oy + sp + 18 * math.sin(u * 9), 10, sec)
            hx, hy = ox + sp - 105 * u, oy + 2 * sp - 14 * math.sin(u * 6)
            d.ellipse((hx - 14, hy - 14, hx + 14, hy + 14), outline=_rgba(acc, 245), width=4)
            _tag(d, 515, 255, "N-TYPE (DONOR P) · FREE e-", pal, alpha=230, accent=True)
            _tag(d, 215, 845, "P-TYPE (ACCEPTOR B) · HOLE (+)", pal, alpha=225)
        else:
            _tag(d, 360, 265, "SILICON CRYSTAL LATTICE", pal, alpha=230)

    elif kind == "semi_pn_junction":
        # P-N junction with dynamic depletion barrier narrowing under bias
        x0, x1, y0, y1 = 76, 644, 380, 745
        d.rounded_rectangle((x0, y0, 360, y1), radius=12, fill=_rgba("#3c2233", 230), outline=_rgba(acc, 230), width=3)
        d.rounded_rectangle((360, y0, x1, y1), radius=12, fill=_rgba("#16394c", 230), outline=_rgba(prim, 230), width=3)
        dep_w = int(_lerp(72, 20, _ease_in_out(t)))
        d.rectangle((360 - dep_w, y0 + 4, 360 + dep_w, y1 - 4), fill=_rgba(sec, 95), outline=_rgba(sec, 230), width=2)
        for k in range(6):
            u = (t * 1.6 + k / 6.0) % 1.0
            _glow(d, _lerp(x1 - 40, x0 + 40, u), y0 + 55 + (k % 3) * 105, 7, sec)
        _tag(d, 210, y0 - 28, "P-TYPE (HOLES)", pal, alpha=225)
        _tag(d, 510, y0 - 28, "N-TYPE (ELECTRONS)", pal, alpha=225)
        _tag(d, 360, y1 + 36, "P-N JUNCTION DEPLETION REGION", pal, alpha=230, accent=True)

    elif kind in ("semi_mosfet_build", "semi_mosfet_off", "semi_mosfet_on", "semi_mosfet_cycle"):
        # High-precision MOSFET cutaway: Build | OFF (Blocked) | ON (Channel + Electron Flow) | ON->OFF Switch
        x0, x1, sub_top, sub_bot = 74, 646, 515, 855
        if kind == "semi_mosfet_build":
            p_sub, p_w, p_ox, p_g = _tl(t, 0.0, 0.24), _tl(t, 0.22, 0.24), _tl(t, 0.45, 0.22), _tl(t, 0.65, 0.24)
            gate_on = 0.0
        elif kind == "semi_mosfet_off":
            p_sub = p_w = p_ox = p_g = 1.0
            gate_on = 0.0
        elif kind == "semi_mosfet_on":
            p_sub = p_w = p_ox = p_g = 1.0
            gate_on = _tl(t, 0.08, 0.30, _ease_expo_out)
        else:  # semi_mosfet_cycle: visibly turns ON, flows current, then turns OFF!
            p_sub = p_w = p_ox = p_g = 1.0
            gate_on = _tl(t, 0.06, 0.24) if t < 0.62 else (1.0 - _tl(t, 0.62, 0.26))

        sy = min(sub_bot - 16, _lerp(sub_bot, sub_top, p_sub))
        d.rounded_rectangle((x0, sy, x1, sub_bot), radius=14, fill=_rgba(surf, 240), outline=_rgba(prim, 215), width=3)
        if p_sub > 0.7:
            _tag(d, 360, 775, "P-TYPE SILICON SUBSTRATE", pal, alpha=220)
        if p_w > 0.08:
            wh = max(14, int(126 * p_w))
            d.rounded_rectangle((x0 + 24, sub_top, x0 + 184, sub_top + wh), radius=10, fill=_rgba(prim, 185), outline=_rgba(ink, 235), width=3)
            d.rounded_rectangle((x1 - 184, sub_top, x1 - 24, sub_top + wh), radius=10, fill=_rgba(prim, 185), outline=_rgba(ink, 235), width=3)
            if p_w > 0.7:
                _tag(d, x0 + 104, sub_top + 62, "SOURCE (N+)", pal, alpha=230)
                _tag(d, x1 - 104, sub_top + 62, "DRAIN (N+)", pal, alpha=230)
        if p_ox > 0.06:
            ow = int(172 * p_ox)
            d.rectangle((360 - ow, sub_top - 42, 360 + ow, sub_top), fill=_rgba(pal["muted"], 215), outline=_rgba(ink, 210), width=2)
            if p_ox > 0.7:
                _tag(d, 360, sub_top - 21, "OXIDE INSULATOR", pal, alpha=215)
        if p_g > 0.06:
            gy = _lerp(310, sub_top - 102, p_g)
            gcol = _mix(surf, sec, gate_on, 245)
            d.rounded_rectangle((220, gy, 500, gy + 58), radius=8, fill=gcol, outline=_rgba(sec if gate_on > 0.35 else ink, 245), width=3)
            d.line((360, gy - 82, 360, gy), fill=_rgba(sec if gate_on > 0.35 else pal["muted"], 235), width=5)
            _tag(d, 360, gy + 29, "METAL GATE", pal, alpha=240, accent=(gate_on > 0.4))
        if gate_on > 0.06:
            ch_h = int(46 * gate_on)
            d.rectangle((x0 + 184, sub_top + 2, x1 - 184, sub_top + 2 + ch_h), fill=_rgba(sec, int(195 * gate_on)), outline=_rgba(ink, int(225 * gate_on)), width=2)
            for fx in (280, 360, 440):
                _arrow(d, fx, sub_top - 38, fx, sub_top + 14 + ch_h * 0.4, _rgba(sec, int(235 * gate_on)), width=3, head=10)
            for k in range(10):
                u = (t * 2.4 + k / 10.0) % 1.0
                _glow(d, _lerp(x0 + 130, x1 - 130, u), sub_top + 22 + 7 * math.sin(u * 12 + k), 6.0 * gate_on + 2.0, sec)
            _arrow(d, x0 + 165, sub_top + 96, x1 - 165, sub_top + 96, _rgba(sec, int(245 * gate_on)), width=5, head=15)
        elif kind == "semi_mosfet_off":
            # Blocked electrons resting cleanly above Source (N+) label (zero text overlap!)
            for k in range(4):
                _glow(d, x0 + 60 + k * 28, sub_top + 26 + 4 * math.sin(t * 6 + k), 5.0, prim)
        state_txt = (
            "GATE: ON (+V)  ·  CHANNEL OPEN" if gate_on > 0.45
            else ("MOSFET LAYER ASSEMBLY" if kind == "semi_mosfet_build" else "GATE: OFF (0V)  ·  CURRENT BLOCKED")
        )
        _tag(d, 360, 285, state_txt, pal, alpha=238, accent=(gate_on > 0.45))

    elif kind == "semi_ic_pullback":
        # Multi-scale pull-back: 1 transistor -> interconnected logic grid -> complete processor chip -> Leo
        cx, cy = 360, 520
        sc = _lerp(1.38, 0.76, _ease_in_out(t))
        die = 152 * sc
        for i in range(6):
            off = (i - 2.5) * 44 * sc
            d.line((cx + off, cy - die, cx + off, cy - die - 105 * sc), fill=_rgba(prim, 185), width=3)
            d.line((cx + off, cy + die, cx + off, cy + die + 105 * sc), fill=_rgba(sec, 185), width=3)
            d.line((cx - die, cy + off, cx - die - 105 * sc, cy + off), fill=_rgba(sec, 185), width=3)
            d.line((cx + die, cy + off, cx + die + 105 * sc, cy + off), fill=_rgba(prim, 185), width=3)
        d.rounded_rectangle((cx - die, cy - die, cx + die, cy + die), radius=14, fill=_rgba(surf, 240), outline=_rgba(prim, 245), width=4)
        gn = 5
        step = (die * 1.65) / gn
        sx0, sy0 = cx - step * (gn - 1) / 2, cy - step * (gn - 1) / 2
        for r in range(gn):
            for c in range(gn):
                k = r * gn + c
                pulse = 0.5 + 0.5 * math.sin(t * 9.0 + k * 0.7)
                bs = step * 0.34
                bx, by = sx0 + c * step, sy0 + r * step
                d.rounded_rectangle((bx - bs, by - bs, bx + bs, by + bs), radius=4,
                                    fill=_rgba(prim if k % 2 == 0 else sec, int(85 + 150 * pulse)), outline=_rgba(ink, 170), width=1)
        _tag(d, cx, cy + die + 44, "BILLIONS OF TRANSISTORS · INTEGRATED CIRCUIT", pal, alpha=230)
        if t > 0.35:
            draw_character_rig(d, "leo_engineer", 130, 895, 0.92, t, action="looking_up", expression="amazed", prop="smartphone")

    elif kind == "semi_logic_gate_cluster":
        # Interconnected binary logic gates (1s and 0s) driven by transistor switches pulsing across a bus!
        gx, gy = 360, 540
        bit_a = 1 if (int(t * 4) % 2 == 0) else 0
        bit_b = 1 if (t > 0.35) else 0
        out_bit = 1 if (bit_a and bit_b) else 0
        # Input traces A & B
        d.line((75, 445, 255, 445), fill=_rgba(sec if bit_a else pal["muted"], 240), width=6)
        d.line((75, 635, 255, 635), fill=_rgba(sec if bit_b else pal["muted"], 240), width=6)
        # Classic AND logic gate silhouette
        d.rectangle((255, 415, 365, 665), fill=_rgba(surf, 245), outline=_rgba(prim, 245), width=4)
        d.chord((255, 415, 475, 665), 270, 90, fill=_rgba(surf, 245), outline=_rgba(prim, 245), width=4)
        # Output trace
        d.line((475, 540, 645, 540), fill=_rgba(sec if out_bit else pal["muted"], 245), width=7)
        if out_bit:
            _glow(d, _lerp(485, 635, (t * 2.5) % 1.0), 540, 10, sec)
        _tag(d, 130, 405, f"IN A = {bit_a}", pal, alpha=235, accent=bool(bit_a))
        _tag(d, 130, 675, f"IN B = {bit_b}", pal, alpha=235, accent=bool(bit_b))
        _tag(d, 585, 495, f"OUT = {out_bit}", pal, alpha=240, accent=bool(out_bit))
        _tag(d, 360, 775, "TRANSISTORS FORM BINARY LOGIC GATES", pal, alpha=230)

    elif kind == "semi_transistor_grid_zoom":
        # Nanometer FinFET lithography view: violet-cyan UV beam etching microscopic silicon transistor fins!
        base_y = 700
        d.rectangle((55, base_y, 665, 815), fill=_rgba(surf, 245), outline=_rgba(prim, 230), width=3)
        beam_x = _lerp(120, 600, _ease_in_out(t))
        # UV lithography laser beam sweeping across silicon fins
        d.polygon([(beam_x - 36, 260), (beam_x + 36, 260), (beam_x + 12, base_y - 10), (beam_x - 12, base_y - 10)],
                  fill=_rgba(prim, 90), outline=_rgba(ink, 170))
        _glow(d, beam_x, base_y - 12, 14, sec)
        for fi in range(7):
            fx = 110 + fi * 82
            etched = fx <= beam_x + 12
            fh = 128 if etched else 34
            d.rounded_rectangle((fx - 22, base_y - fh, fx + 22, base_y), radius=6,
                                fill=_rgba(sec if etched else pal["muted"], 235), outline=_rgba(ink, 225), width=2)
        _tag(d, 360, 855, "NANOMETER TRANSISTOR LITHOGRAPHY", pal, alpha=235)

    elif kind == "semi_city_digital_outro":
        # Connected twilight digital city powered by silicon chips, with Leo overlooking the skyline!
        _draw_city_skyline(d, pal, 685, t, shake=0.0, night=True)
        # Glowing wireless network arcs linking towers across the night sky
        arc_u = _tl(t, 0.12, 0.72)
        for p0, p1 in (((140, 480), (320, 415)), ((320, 415), (510, 455)), ((510, 455), (650, 485))):
            _poly_prog(d, [p0, ((p0[0] + p1[0]) / 2, min(p0[1], p1[1]) - 42), p1], arc_u, _rgba(prim, 225), width=3)
            _glow(d, p0[0], p0[1], 7, sec)
        draw_character_rig(d, "leo_engineer", 215, 765, 1.15, t, action="explaining", expression="amazed", prop="smartphone")
        _tag(d, 445, 835, "SILICON POWERS THE MODERN WORLD", pal, alpha=235, accent=True)

    # ==================== UNIVERSAL ADAPTIVE DOCUMENTARY SHOTS ====================
    else:
        # Never render an unrelated generic dashboard bar-chart widget on unknown/fallback shots;
        # delegate cleanly to the Illustrated Atlas universal diorama.
        from production.water import atlas_assets
        atlas_assets.draw_universal_atlas_scene(
            d,
            str(shot.get("topic") or shot.get("main_subject") or ""),
            str(shot.get("narration_segment") or ""),
            pal,
            t,
            shot_index=shot_idx,
        )


# ---------------------------------------------------------------------------
# Cinematic 30-Shot Storyboard Planner (28-36 Distinct Main Shots / 60-72 Beats)
# ---------------------------------------------------------------------------

_OFFSHORE_OIL_GAS_ARC: tuple[tuple[str, str, str, str, str, str | None, str | None, str | None], ...] = (
    ("offshore_hero_platform",      "offshore_ocean_day",        "offshore jacket oil platform",    "wide_env",      "pan_right",     "oil_gas_guide",   "introducing",       "industrial_tablet"),
    ("offshore_vs_onshore_map",     "offshore_ocean_day",        "offshore vs onshore fields",      "wide_env",      "pan_left",      "oil_gas_guide",   "comparing",         None),
    ("offshore_drilling_strata",    "subsurface_geology_cutaway","rotary drill bit in rock strata", "cutaway",       "follow_target", None,              None,                None),
    ("offshore_subsea_tree",        "offshore_ocean_day",        "subsea Christmas tree wellhead",  "close_prop",    "push_in",       None,              None,                None),
    ("offshore_pipeline_flow",      "offshore_ocean_day",        "multiphase pipeline flow",        "cutaway",       "follow_target", "oil_gas_guide",   "pointing_up",       None),
    ("offshore_separator_process",  "onshore_facility_day",      "three-phase separator vessel",    "cutaway",       "zoom_detail",   None,              None,                None),
    ("offshore_fpso_vessel",        "offshore_ocean_day",        "FPSO floating production ship",   "wide_env",      "pan_right",     "oil_gas_guide",   "explaining",        "field_clipboard"),
    ("offshore_power_turbine",      "control_room_console",      "gas turbine and generator",       "cutaway",       "push_in",       None,              None,                None),
    ("offshore_worker_console",     "control_room_console",      "control room telemetry monitor",  "medium_char",   "zoom_detail",   "oil_gas_guide",   "holding_tablet",    "industrial_tablet"),
    ("offshore_export_outro",       "offshore_ocean_day",        "integrated offshore-to-grid chain","wide_env",     "pull_back",     "oil_gas_guide",   "thumbs_up",         None),
)

_PETROLEUM_RESERVOIR_ARC: tuple[tuple[str, str, str, str, str, str | None, str | None, str | None], ...] = (
    ("res_surface_horizon",         "onshore_facility_day",      "oilfield over buried reservoir",  "wide_env",      "pan_right",     "geologist_guide", "introducing",       "field_clipboard"),
    ("res_rock_strata_layers",      "subsurface_geology_cutaway","sedimentary layers and caprock",  "cutaway",       "cutaway_reveal",None,              None,                None),
    ("res_porous_sandstone_zoom",   "subsurface_geology_cutaway","porous sandstone hydrocarbon trap","micro_macro",  "zoom_detail",   None,              None,                None),
    ("res_anticline_three_zones",   "subsurface_geology_cutaway","gas cap, crude oil & water zones","cutaway",       "push_in",       "geologist_guide", "pointing_diagram",  "core_tablet"),
    ("res_drilling_penetration",    "subsurface_geology_cutaway","drill string reaching reservoir", "cutaway",       "follow_target", None,              None,                None),
    ("res_drive_mechanisms",        "control_room_console",      "gas drive vs water drive physics","cutaway",       "pan_right",     None,              None,                None),
    ("res_separator_surface",       "onshore_facility_day",      "surface separation of crude",     "cutaway",       "pan_left",      "oil_gas_guide",   "explaining",        "industrial_tablet"),
    ("res_field_summary_outro",     "subsurface_geology_cutaway","reservoir to surface synthesis",  "wide_env",      "pull_back",     "geologist_guide", "thumbs_up",         None),
)

_SPACE_SATELLITE_ARC: tuple[tuple[str, str, str, str, str, str | None, str | None, str | None], ...] = (
    ("sat_01_cosmic_dance",         "earth_orbital_space",       "Earth globe & orbiting metallic satellite", "wide_env",      "follow_target", None, None, None),
    ("sat_02_swing_physics",        "earth_orbital_space",       "pendulum swing push vs orbital free-fall",  "cutaway",       "pan_right",     None, None, None),
    ("sat_03_orbital_velocity",     "earth_orbital_space",       "tangential velocity & gravity vectors",     "cutaway",       "zoom_detail",   None, None, None),
    ("sat_04_angular_momentum",     "earth_orbital_space",       "spinning gyroscope angular momentum ring",  "close_prop",    "push_in",       None, None, None),
    ("sat_05_vacuum_altitude",      "earth_orbital_space",       "atmosphere drag vs space vacuum coasting",  "cutaway",       "pan_left",      None, None, None),
    ("sat_07_solar_hardware",       "earth_orbital_space",       "solar array & reaction wheel hardware",     "close_prop",    "zoom_detail",   None, None, None),
    ("sat_08_gravity_curvature",    "earth_orbital_space",       "contoured gravitational well trajectory",   "cutaway",       "pan_right",     None, None, None),
    ("sat_06_orbital_synthesis",    "earth_orbital_space",       "ORBITAL MOTION multi-satellite synthesis",  "wide_env",      "pull_back",     None, None, None),
)

_EARTHQUAKE_ARC: tuple[tuple[str, str, str, str, str, str | None, str | None, str | None], ...] = (
    # (shot_renderer, environment, main_subject, framing, camera_move, char_id, char_action, prop)
    ("eq_city_morning",             "modern_city_street",     "city skyline and resident",        "wide_env",      "pan_right",   "maya_resident",     "walking",          "coffee_cup"),
    ("eq_descent_underground",      "subsurface_descent",     "layered Earth crust",              "cutaway",       "tilt_down",   "maya_resident",     "looking_up",       None),
    ("eq_mantle_convection",        "deep_mantle_convection", "thermal mantle plumes",            "cutaway",       "push_in",     None,                None,               None),
    ("eq_global_plates_map",        "world_tectonic_map",     "global tectonic plate boundaries", "aerial",        "pan_left",    "geologist_guide",   "pointing",         "field_clipboard"),
    ("eq_plates_locking",           "fault_zone_closeup",     "locked jagged tectonic plates",    "close_prop",    "zoom_detail", None,                None,               None),
    ("eq_illustrated_valley_fault", "seismic_valley_surface", "illustrated fault slip & waves",   "cutaway",       "cutaway_reveal",None,              None,               None),
    ("eq_fault_rupture_snap",       "epicenter_cutaway",      "elastic rebound fault rupture",    "cutaway",       "pull_out",    None,                None,               None),
    ("eq_illustrated_particles",    "seismic_valley_surface", "P-wave vs S-wave rock particles",  "micro_macro",   "pan_right",   None,                None,               None),
    ("eq_p_vs_s_waves",             "wave_physics_chamber",   "P-wave vs S-wave motion",          "micro_macro",   "pan_right",   None,                None,               None),
    ("eq_surface_rolling_waves",    "city_wave_cutaway",      "surface rolling Rayleigh waves",   "cutaway",       "pan_left",    None,                None,               None),
    ("eq_valley_buildings_sway",    "valley_skyline_tremor",  "swaying tall valley buildings",    "wide_env",      "pan_left",    None,                None,               None),
    ("eq_surface_reaction",         "city_tremor_street",     "buildings shaking & human safety", "medium_char",   "track_focus", "maya_resident",     "bracing_tremor",   None),
    ("eq_phone_early_warning",      "early_warning_street",   "early warning seismic alert",      "close_prop",    "push_in",     "maya_resident",     "holding_phone",    "smartphone"),
    ("eq_illustrated_station",      "seismic_valley_surface", "borehole sensor & seismograph",    "medium_char",   "zoom_detail", "geologist_guide",   "holding_tablet",   "core_tablet"),
    ("eq_seismograph_triangulation","seismic_observatory",    "seismograph & epicenter map",      "aerial",        "zoom_detail", None,                None,               None),
    ("eq_magnitude_scale",          "energy_scale_stage",     "logarithmic magnitude energy",     "medium_char",   "pan_right",   "geologist_guide",   "pointing_diagram", "field_clipboard"),
    ("eq_resilient_city_outro",     "resilient_city_sunset",  "base-isolated safe buildings",     "wide_env",      "pull_back",   "geologist_guide",   "thumbs_up",        "field_clipboard"),
)

_ROME_ARC: tuple[tuple[str, str, str, str, str, str | None, str | None, str | None], ...] = (
    ("rome_hills_establishing",     "roman_hills_vista",      "ancient Roman landscape & via",    "wide_env",      "pan_right",   "marcus_surveyor",   "holding_scroll",   "scroll"),
    ("rome_road_vs_mud_compare",    "mud_vs_stone_split",     "unpaved mud vs stone highway",     "cutaway",       "push_in",     None,                None,               None),
    ("rome_groma_survey",           "roman_survey_camp",      "bronze groma line surveying",      "medium_char",   "pan_left",    "marcus_surveyor",   "surveying_groma",  "groma"),
    ("rome_quarry_stone_cut",       "basalt_quarry_cliff",    "quarried basalt paving blocks",    "medium_char",   "track_focus", "roman_mason",       "hammering",        "mallet"),
    ("rome_trench_digging",         "roman_trench_site",      "excavated bedrock roadbed",        "cutaway",       "tilt_down",   "roman_mason",       "hammering",        "mallet"),
    ("rome_pozzolana_mortar",       "volcanic_mortar_basin",  "volcanic pozzolana mortar mix",    "micro_macro",   "zoom_detail", None,                None,               None),
    ("rome_layered_strata",         "road_strata_cutaway",    "four-layer Roman foundation",      "cutaway",       "push_in",     None,                None,               None),
    ("rome_stone_masons",           "roman_paving_site",      "masons fitting basalt pavers",     "medium_char",   "pan_left",    "roman_mason",       "laying_stone",     "mallet"),
    ("rome_drainage_rain",          "crowned_road_drainage",  "cambered stone & rain runoff",     "close_prop",    "pan_right",   None,                None,               None),
    ("rome_aqueduct_bridge",        "roman_river_viaduct",    "stone arch bridge over river",     "wide_env",      "pan_right",   None,                None,               None),
    ("rome_completed_highway",      "via_appia_milestone",    "completed paved Roman highway",    "medium_char",   "track_focus", "marcus_surveyor",   "walking",          "scroll"),
    ("rome_legion_march",           "imperial_via_corridor",  "rapid imperial road transport",    "wide_env",      "push_in",     "marcus_surveyor",   "walking",          "scroll"),
    ("rome_empire_network_map",     "mediterranean_aerial",   "80,000 km Roman road network",     "aerial",        "pull_out",    None,                None,               None),
    ("rome_modern_legacy",          "modern_highway_cutaway", "modern roads atop Roman routes",   "cutaway",       "pull_out",    "marcus_surveyor",   "looking_up",       "scroll"),
)

_SEMICONDUCTOR_ARC: tuple[tuple[str, str, str, str, str, str | None, str | None, str | None], ...] = (
    ("semi_device_desk",            "modern_tech_desk",       "smartphone & engineer",            "medium_char",   "push_in",     "leo_engineer",      "holding_phone",    "smartphone"),
    ("semi_pcb_circuit_zoom",       "pcb_macro_landscape",    "circuit board & processor chip",   "close_prop",    "zoom_detail", None,                None,               None),
    ("semi_wafer_cleanroom",        "silicon_cleanroom",      "pure etched silicon wafer",        "medium_char",   "pan_right",   "leo_engineer",      "holding_wafer",    "wafer"),
    ("semi_pure_lattice",           "atomic_lattice_world",   "silicon covalent crystal lattice", "micro_macro",   "pan_left",    None,                None,               None),
    ("semi_band_gap_compare",       "band_gap_diagram",       "conductor vs semiconductor gap",   "cutaway",       "push_in",     None,                None,               None),
    ("semi_doping_np",              "doped_crystal_lattice",  "phosphorus donor & boron acceptor","micro_macro",   "zoom_detail", None,                None,               None),
    ("semi_pn_junction",            "pn_junction_field",      "P-N junction depletion barrier",   "cutaway",       "pan_right",   None,                None,               None),
    ("semi_mosfet_build",           "mosfet_device_chamber",  "progressive MOSFET layer build",   "cutaway",       "push_in",     None,                None,               None),
    ("semi_mosfet_off",             "mosfet_off_chamber",     "MOSFET OFF blocked state",         "close_prop",    "pan_left",    None,                None,               None),
    ("semi_mosfet_on",              "mosfet_on_chamber",      "MOSFET ON channel electron flow",  "close_prop",    "zoom_detail", None,                None,               None),
    ("semi_mosfet_cycle",           "mosfet_switch_chamber",  "dynamic ON-to-OFF gate switch",    "cutaway",       "track_focus", None,                None,               None),
    ("semi_logic_gate_cluster",     "binary_logic_bus",       "transistors forming binary logic", "micro_macro",   "pan_right",   None,                None,               None),
    ("semi_transistor_grid_zoom",   "nanometer_litho_lab",    "nanometer transistor lithography", "close_prop",    "push_in",     None,                None,               None),
    ("semi_ic_pullback",            "integrated_circuit_scale","billion-transistor IC pull-back", "aerial",        "pull_out",    "leo_engineer",      "looking_up",       "smartphone"),
    ("semi_city_digital_outro",     "connected_twilight_city","silicon powering modern society",  "wide_env",      "pull_out",    "leo_engineer",      "explaining",       "smartphone"),
)

_SHOT_TRANSITIONS = (
    "zoom_through", "whip_pan", "wipe_left", "dip_cut",
    "iris_zoom", "slide_pan", "wipe_up", "camera_push_through",
)

_SHOT_CAMERA_MODES = (
    "push_in", "pan_right", "zoom_detail", "pan_left",
    "track_focus", "pull_back", "pan_down",
)


_TECTONIC_SLAB_PULL_ARC: tuple[tuple[str, str, str, str, str, str | None, str | None, str | None], ...] = (
    ("bolt_01_two_bolts", "bathymetric_ocean_atlas", "two metallic bolts anchored in textured seabed rock", "close_prop", "pull_back", None, None, None),
    ("bolt_02_apart_split", "bathymetric_ocean_atlas", "two opposing plates pulling bolts apart", "wide_env", "push_in", None, None, None),
    ("bolt_03_spreading_ridge", "bathymetric_ocean_atlas", "top-down bathymetric spreading ridge and seamounts", "aerial", "pan_right", None, None, None),
    ("bolt_04_follow_plate_b", "bathymetric_ocean_atlas", "tracking plate B across seafloor toward subduction trench", "aerial", "follow_target", None, None, None),
    ("bolt_05_geological_cutaway", "tectonic_subduction_cutaway", "layered oceanic lithosphere cross-section with attached bolt", "cutaway", "cutaway_reveal", None, None, None),
    ("bolt_06_slab_bending", "tectonic_subduction_cutaway", "dense oceanic plate bending and sinking into mantle", "cutaway", "tilt_down", None, None, None),
    ("bolt_07_slab_pull", "tectonic_subduction_cutaway", "gravity slab-pull tension along descending oceanic slab", "cutaway", "zoom_detail", None, None, None),
    ("bolt_08_offshore_witness", "tectonic_subduction_cutaway", "bolt anchored offshore carried along by moving plate", "close_prop", "pan_right", None, None, None),
    ("bolt_09_final_synthesis", "tectonic_subduction_cutaway", "wide geological synthesis of slab pull mechanism", "wide_env", "pull_back", None, None, None),
)

_WATER_CYCLE_ATLAS_ARC: tuple[tuple[str, str, str, str, str, str | None, str | None, str | None], ...] = (
    ("wc_01_ocean_evaporation", "ocean_surface_atmosphere", "sunlit ocean surface warming into rising water vapor", "wide_env", "push_in", None, None, None),
    ("wc_02_vapor_ascent", "ocean_surface_atmosphere", "rising moist air columns cooling with altitude", "cutaway", "tilt_up", None, None, None),
    ("wc_03_cloud_condensation", "ocean_surface_atmosphere", "sculpted cumulus clouds condensing droplets high in sky", "micro_macro", "zoom_detail", None, None, None),
    ("wc_04_wind_cloud_transport", "coastal_watershed_basin", "wind streamlines carrying cloud banks from ocean to highlands", "wide_env", "pan_right", None, None, None),
    ("wc_05_rainfall_watershed", "coastal_watershed_basin", "nimbus rainfall feeding contoured mountain rivers", "cutaway", "tilt_down", None, None, None),
    ("wc_06_closed_loop", "coastal_watershed_basin", "complete closed ocean-atmosphere-watershed water cycle", "wide_env", "pull_back", None, None, None),
)


def detect_cinematic_family(topic: str) -> str | None:
    """Return dedicated Illustrated Atlas or domain shot family for covered domains."""
    t = str(topic or "").lower()
    if any(k in t for k in ("bolt", "slab pull", "subduction", "spreading ridge", "tectonic plate", "oceanic slab", "lithosphere")):
        return "tectonic_slab_pull"
    if any(k in t for k in ("water cycle", "ocean water rise", "fall back as rain", "evaporat", "condens", "precipitation", "watershed", "rainfall")):
        return "water_cycle"
    if any(k in t for k in ("reservoir", "anticline", "porous", "caprock", "sandstone", "oil trapped", "gas trapped")):
        return "petroleum_reservoir"
    if any(k in t for k in ("offshore", "oil and gas", "oil & gas", "fpso", "subsea", "drilling rig", "wellhead", "separator", "petroleum", "crude oil", "oil production")):
        return "offshore_oil_gas"
    if any(k in t for k in ("satellite", "orbit", "spacecraft")) and "black hole" not in t:
        return "space_satellite"
    if any(k in t for k in ("earthquake", "seismic", "fault", "tectonic")):
        return "earthquakes"
    if any(k in t for k in ("rome", "roman", "road", "via appia")):
        return "roman_roads"
    if any(k in t for k in ("semiconductor", "transistor", "mosfet", "microchip", "silicon")):
        return "semiconductors"
    return None


def _split_narration_into_shots(narration: str, target_shots: int) -> list[str]:
    """Split a scene's verbatim narration cleanly into `target_shots` contiguous spoken segments."""
    words = str(narration or "").split()
    if not words:
        return [""] * max(1, target_shots)
    n = max(1, min(target_shots, max(1, len(words) // 3)))
    out = []
    for i in range(n):
        a = i * len(words) // n
        b = (i + 1) * len(words) // n
        out.append(" ".join(words[a:b]).strip())
    return out


def _score_arc_entry(entry: tuple, clause: str, global_idx: int, total_shots: int, family: str) -> float:
    renderer, env, subj, _framing, _cam, char_id, _act, _prop = entry
    low = clause.lower()
    score = 0.0
    for token in f"{renderer.replace('_', ' ')} {env.replace('_', ' ')} {subj}".split():
        if len(token) >= 4 and token in low:
            score += 2.5
    # Domain-specific narrative keywords
    if family == "earthquakes":
        if renderer == "eq_city_morning" and global_idx == 0:
            score += 9.5
        if renderer == "eq_resilient_city_outro":
            if global_idx >= total_shots - 1:
                score += 9.5
            elif any(k in low for k in ("sway", "violent", "shear", "compress", "rupture", "jolt")):
                score -= 6.0
        if renderer == "eq_p_vs_s_waves" and any(k in low for k in ("p-wave", "s-wave", "compress", "shear", "wave")):
            score += 5.0
        if renderer == "eq_surface_rolling_waves" and any(k in low for k in ("surface", "roll", "rayleigh", "love", "ground", "ripple")):
            score += 5.5
        if renderer == "eq_phone_early_warning" and any(k in low for k in ("alert", "warn", "second", "detect", "before", "arrive", "phone")):
            score += 6.0
        if renderer == "eq_magnitude_scale" and any(k in low for k in ("magnitude", "richter", "scale", "energy", "times", "moment", "larger")):
            score += 6.0
        if renderer == "eq_seismograph_triangulation" and any(k in low for k in ("seismograph", "epicenter", "measure", "record", "station", "locate")):
            score += 5.5
        if renderer == "eq_fault_rupture_snap" and any(k in low for k in ("rupture", "snap", "release", "break", "sudden", "slip")):
            score += 5.0
        if renderer == "eq_valley_buildings_sway" and any(k in low for k in ("sway", "tall building", "oscillat", "violent", "sideways", "valley floor", "buildings begin")):
            score += 9.5
        if renderer == "eq_surface_reaction" and any(k in low for k in ("shak", "towering", "building", "city", "people", "feel", "tremor")):
            score += 6.0
        if renderer == "eq_illustrated_valley_fault" and any(k in low for k in ("fault", "rupture", "city", "crust", "stress")):
            score += 6.2
        if renderer == "eq_illustrated_particles" and any(k in low for k in ("particle", "p-wave", "s-wave", "compress", "shear", "longitudinal")):
            score += 6.5
        if renderer == "eq_illustrated_station" and any(k in low for k in ("station", "sensor", "seismograph", "monitor", "detect", "record")):
            score += 6.2
    elif family == "roman_roads":
        if renderer == "rome_hills_establishing" and global_idx == 0:
            score += 9.5
        if renderer == "rome_modern_legacy" and global_idx >= total_shots - 1:
            score += 9.5
        if renderer == "rome_empire_network_map" and (global_idx >= total_shots - 3 or any(k in low for k in ("empire", "network", "trade", "commerce", "span", "connect"))):
            score += 6.5
        if renderer == "rome_road_vs_mud_compare" and any(k in low for k in ("mud", "weather", "cart", "wheel", "rut", "unpaved", "travel")):
            score += 6.0
        if renderer == "rome_groma_survey" and any(k in low for k in ("straight", "survey", "plan", "route", "align", "groma", "line")):
            score += 6.0
        if renderer == "rome_quarry_stone_cut" and any(k in low for k in ("quarry", "basalt", "cut", "block", "hard", "rock", "slab")):
            score += 6.0
        if renderer == "rome_trench_digging" and any(k in low for k in ("trench", "dig", "ground", "excavat", "bedrock", "base", "deep")):
            score += 5.5
        if renderer == "rome_pozzolana_mortar" and any(k in low for k in ("volcanic", "ash", "pozzolana", "lime", "mortar", "concrete", "bind")):
            score += 6.5
        if renderer == "rome_layered_strata" and any(k in low for k in ("layer", "crushed", "foundation", "statumen", "rudus", "gravel", "sand")):
            score += 5.5
        if renderer == "rome_drainage_rain" and any(k in low for k in ("drain", "water", "rain", "camber", "slope", "ditch", "erosion", "crown")):
            score += 6.5
        if renderer == "rome_aqueduct_bridge" and any(k in low for k in ("bridge", "river", "arch", "valley", "aqueduct", "cross", "viaduct")):
            score += 6.5
        if renderer == "rome_stone_masons" and any(k in low for k in ("stone", "paving", "mason", "worker", "build", "fit", "flagstone")):
            score += 5.0
        if renderer == "rome_legion_march" and any(k in low for k in ("army", "legion", "soldier", "messenger", "supply", "march", "fast", "military")):
            score += 6.0
    elif family == "semiconductors":
        if renderer == "semi_device_desk" and global_idx == 0:
            score += 9.5
        if renderer == "semi_city_digital_outro" and global_idx >= total_shots - 1:
            score += 9.5
        if renderer == "semi_ic_pullback" and (global_idx >= total_shots - 3 or any(k in low for k in ("billion", "integrated", "computer", "processor", "chip"))):
            score += 7.0
        if renderer == "semi_logic_gate_cluster" and any(k in low for k in ("binary", "logic", "zero", "one", "compute", "calculat", "data", "signal")):
            score += 6.5
        if renderer == "semi_transistor_grid_zoom" and any(k in low for k in ("nanometer", "microscop", "tiny", "miniatur", "etch", "litho", "pack", "scale")):
            score += 6.5
        if renderer == "semi_doping_np" and any(k in low for k in ("doping", "dopant", "phosphorus", "boron", "impurit", "donor", "acceptor", "another element", "hole")):
            score += 7.0
        if renderer == "semi_mosfet_on" and any(k in low for k in ("on", "flow", "channel", "open", "conduct", "faucet")):
            score += 4.5
        if renderer == "semi_mosfet_off" and any(k in low for k in ("off", "block", "insulator", "stop", "zero")):
            score += 4.5
        if renderer == "semi_mosfet_cycle" and any(k in low for k in ("switch", "control", "gate", "transistor", "mosfet")):
            score += 5.0
        if renderer == "semi_pure_lattice" and any(k in low for k in ("silicon", "crystal", "lattice", "atom", "bond")):
            score += 5.0
        if renderer == "semi_pn_junction" and any(k in low for k in ("junction", "barrier", "diode", "n-type", "p-type")):
            score += 5.5
    elif family == "offshore_oil_gas":
        if renderer == "offshore_hero_platform" and global_idx == 0:
            score += 10.5
        if renderer == "offshore_export_outro" and global_idx >= total_shots - 1:
            score += 10.5
        if renderer == "offshore_vs_onshore_map" and any(k in low for k in ("offshore", "onshore", "land", "ocean", "sea", "compare", "depth", "coast")):
            score += 6.5
        if renderer == "offshore_drilling_strata" and any(k in low for k in ("drill", "bit", "rock", "strata", "well", "deep", "borehole", "mud")):
            score += 7.5
        if renderer == "offshore_subsea_tree" and any(k in low for k in ("subsea", "seabed", "wellhead", "christmas", "manifold", "floor", "valve")):
            score += 7.5
        if renderer == "offshore_pipeline_flow" and any(k in low for k in ("pipeline", "pipe", "flow", "crude", "travel", "pressure", "valve")):
            score += 7.5
        if renderer == "offshore_separator_process" and any(k in low for k in ("separat", "gas", "water", "process", "clean", "refin", "chamber")):
            score += 8.0
        if renderer == "offshore_fpso_vessel" and any(k in low for k in ("fpso", "ship", "floating", "tanker", "vessel", "riser", "storage")):
            score += 7.5
        if renderer == "offshore_power_turbine" and any(k in low for k in ("power", "turbine", "generator", "energy", "electric", "city", "fuel")):
            score += 7.0
        if renderer == "offshore_worker_console" and any(k in low for k in ("safety", "control", "monitor", "engineer", "worker", "sensor", "operator")):
            score += 6.5
    elif family == "petroleum_reservoir":
        if renderer == "res_surface_horizon" and global_idx == 0:
            score += 10.5
        if renderer == "res_field_summary_outro" and global_idx >= total_shots - 1:
            score += 10.5
        if renderer == "res_rock_strata_layers" and any(k in low for k in ("layer", "sediment", "sandstone", "shale", "caprock", "seal", "buried", "crust")):
            score += 7.0
        if renderer == "res_porous_sandstone_zoom" and any(k in low for k in ("pore", "porous", "grain", "sponge", "microscop", "sandstone", "tiny")):
            score += 8.0
        if renderer == "res_anticline_three_zones" and any(k in low for k in ("anticline", "trap", "gas", "oil", "water", "zone", "dome", "density")):
            score += 8.0
        if renderer == "res_drilling_penetration" and any(k in low for k in ("drill", "bit", "well", "borehole", "extract", "penetrat")):
            score += 7.5
        if renderer == "res_drive_mechanisms" and any(k in low for k in ("drive", "pressure", "push", "expand", "aquifer", "recover")):
            score += 7.5
        if renderer == "res_separator_surface" and any(k in low for k in ("surface", "separat", "refin", "pipeline", "process")):
            score += 6.5
    elif family == "space_satellite":
        if renderer == "sat_01_cosmic_dance" and (global_idx == 0 or any(k in low for k in ("imagine", "watching", "cosmic", "dance"))):
            score += 10.5
        if renderer == "sat_06_orbital_synthesis" and (global_idx >= total_shots - 2 or any(k in low for k in ("neat trick", "fascinating", "years", "sky"))):
            score += 10.5
        if renderer == "sat_02_swing_physics" and any(k in low for k in ("swing", "legs", "push", "physics", "analogy", "like")):
            score += 9.0
        if renderer == "sat_03_orbital_velocity" and any(k in low for k in ("velocity", "speed", "gravity", "pull", "circle", "orbit")):
            score += 9.0
        if renderer == "sat_04_angular_momentum" and any(k in low for k in ("angular", "momentum", "spinning", "top", "spin")):
            score += 9.5
        if renderer == "sat_05_vacuum_altitude" and any(k in low for k in ("fuel", "refuel", "ball", "rolling", "friction", "space", "vacuum", "maintain", "angle")):
            score += 9.5
    return score


def build_cinematic_shotlist(
    episode: dict[str, Any],
    scene_timing: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build a complete 28-34 shot (56-68 beat) documentary storyboard for an episode.

    Each macro scene (voice take) is subdivided into 4-6 distinct visual shots (~2.5-4.0s each)
    with guaranteed non-repeating consecutive shots, varied framing/camera/transitions, consistent
    characters from `CHARACTER_BIBLE`, and all 12 Section 4.2 storyboard fields.
    """
    topic = str(episode.get("topic") or "")
    family = detect_cinematic_family(topic)
    scenes = episode.get("scenes") or []
    if not scenes:
        return []

    arc_pool = {
        "tectonic_slab_pull": _TECTONIC_SLAB_PULL_ARC,
        "water_cycle": _WATER_CYCLE_ATLAS_ARC,
        "offshore_oil_gas": _OFFSHORE_OIL_GAS_ARC,
        "petroleum_reservoir": _PETROLEUM_RESERVOIR_ARC,
        "space_satellite": _SPACE_SATELLITE_ARC,
        "earthquakes": _EARTHQUAKE_ARC,
        "roman_roads": _ROME_ARC,
        "semiconductors": _SEMICONDUCTOR_ARC,
    }.get(family)

    from production.water import atlas_assets as _atlas_mod
    _atlas_mod.plan_topic_visual_concepts(topic, scenes)

    # Compute exact per-scene durations & balanced shot counts for TerraMind's < 90s format
    # (75-85s target lands cleanly in 22-28 distinct shots, 44-56 beats, ~3.2s/shot).
    scene_meta: list[tuple[int, int, float]] = []
    for s_idx, scene in enumerate(scenes):
        timing = (scene_timing[s_idx] if scene_timing and s_idx < len(scene_timing) else (scene.get("timing") or {}))
        sc_start_s = float(timing.get("start_frame", s_idx * 320)) / 24.0 if "start_frame" in timing else float(timing.get("start_seconds", s_idx * 13.3))
        sc_dur_s = float(timing.get("duration_seconds") or scene.get("duration_estimate_seconds") or 13.3)
        sc_frames = int(timing.get("frames") or max(24, round(sc_dur_s * 24.0)))
        sc_start_frame = int(timing.get("start_frame", round(sc_start_s * 24.0)))
        scene_meta.append((sc_start_frame, sc_frames, sc_dur_s))

    total_dur_s = sum(m[2] for m in scene_meta)
    scene_shot_targets: list[int] = []
    for s_idx, (_sf, _fr, sc_dur_s) in enumerate(scene_meta):
        word_cap = max(1, len(str(scenes[s_idx].get("narration") or "").split()) // 3)
        ideal = max(2, min(6, int(round(sc_dur_s / 3.3))))
        if total_dur_s >= 65.0:
            ideal = max(3, min(5, int(round(sc_dur_s / 3.3))))
        scene_shot_targets.append(min(ideal, word_cap) if word_cap >= 2 else 1)

    if total_dur_s >= 65.0:
        min_shots, max_shots, per_scene_floor = 22, 28, 3
    else:
        min_shots, max_shots, per_scene_floor = 0, 0, 2

    if min_shots > 0:
        # Gently rebalance within [min_shots, max_shots] without creating rushed <2.2s shots
        while sum(scene_shot_targets) < min_shots:
            best_i = max(
                range(len(scenes)),
                key=lambda idx: (scene_meta[idx][2] / max(1, scene_shot_targets[idx])) if scene_shot_targets[idx] < 7 else -1.0,
            )
            if scene_shot_targets[best_i] >= 7:
                break
            scene_shot_targets[best_i] += 1
        while sum(scene_shot_targets) > max_shots:
            best_i = min(
                range(len(scenes)),
                key=lambda idx: (scene_meta[idx][2] / max(1, scene_shot_targets[idx])) if scene_shot_targets[idx] > per_scene_floor else 999.0,
            )
            if scene_shot_targets[best_i] <= per_scene_floor:
                break
            scene_shot_targets[best_i] -= 1

    total_target = max(1, sum(scene_shot_targets))
    purposes = ("cold_open", "context", "exploration", "mechanism", "escalation", "resolution", "closing_image")

    from production.water import (
        ai_illustration,
        asset_library as assets_lib,
        camera_engine,
        kinetic_text,
        motion_primitives,
        transition_engine,
        uniqueness,
        visual_style_selector,
    )

    all_shots: list[dict[str, Any]] = []
    global_idx = 0
    prev_renderer = ""
    prev_cam = ""
    prev_cam_dict: dict[str, Any] | None = None
    prev_shot_obj: dict[str, Any] | None = None
    prev_tr = ""
    char_shots_so_far = 0
    used_handcrafted: set[str] = set()
    used_legacy_pairs: set[str] = set()
    used_archetypes: set[str] = set()
    used_env_angles: set[tuple[str, str]] = set()
    used_objects: dict[str, int] = {}
    prim_char, sec_char = assets_lib.select_domain_characters(topic)
    character_style = str(
        (episode.get("presentation_contract") or {}).get("character_style")
        or assets_lib.CHARACTER_STYLE_DEFAULT
    ).strip().lower()

    # For universal topics, collect all single-use domain-relevant Water 3.5 compositors + variants
    # so shots beyond the 18 Layer-2 archetypes stay 100% visually unique without repeating templates.
    from production.water import episode as ep_mod
    allowed_legacy = list(ep_mod._topic_allowed_compositions(topic) or ())
    legacy_pool: list[tuple[str, str]] = []
    _legacy_variants = {
        "fossil_underground_reserves": ("light_switch_to_earth", "extraction_pumpjack", "finite_vs_renewable_horizon"),
        "renewable_wind_solar_grid": ("wind_turbine_emissions", "solar_wind_hybrid", "clean_energy_transition"),
        "global_resource_map": ("energy_distribution", "climate_trade_network"),
        "human_development_index": ("hdi_pillars", "research_patents_diffusion"),
        "seismic_earthquake_fault": ("tectonic_stress_buildup", "fault_rupture_waves", "p_vs_s_wave_mechanics", "seismograph_epicenter"),
        "tectonic_subduction_slab": ("subduction_melt", "mantle_plume", "continental_rift"),
        "geographic_route_map": ("route_tracking", "global_expansion"),
        "magnetosphere_aurora": ("polar_curtain_observer", "solar_wind_funnel", "atmospheric_glow_bands", "magnetic_cusp_stream"),
        "hydrologic_cycle_flow": ("evaporation_rise", "cloud_condensation", "ocean_return"),
        "rayleigh_scattering_atmosphere": ("daytime_dome", "wavelength_split", "sunset_long_path"),
        "optical_refraction_rays": ("virtual_puddle_ray", "gradient_bending", "atmospheric_ducting"),
        "brain_sleep_architecture": ("sleep_onset", "memory_consolidation", "emotion_balance", "sunrise_resilience"),
        "memory_conflict_graph": ("familiarity_loop", "synapse_consolidation"),
        "stress_hormone_regulation": ("cortisol_curve", "recovery_balance"),
        "battery_electrochem": ("ion_shuttle", "thermal_stress", "capacity_fade", "solid_state_compare"),
        "acoustic_wave_medium": ("compression_train", "vacuum_silence"),
        "chip_circuit_zoom": ("chip_opening", "signal_routing", "ic_pullback"),
        "crystal_lattice_doping": ("pure_lattice", "doping_carriers"),
        "mosfet_cross_section": ("construct_layers", "gate_channel_switch"),
        "layered_road_engineering": ("strata_buildup", "paving_drainage", "legacy_cross_section"),
    }
    for lcomp in allowed_legacy:
        if lcomp == "universal_concept_flow":
            continue
        for lvar in _legacy_variants.get(lcomp, ("establishing",)):
            legacy_pool.append((lcomp, lvar))

    for s_idx, scene in enumerate(scenes):
        sc_start_frame, sc_frames, sc_dur_s = scene_meta[s_idx]
        local_n = scene_shot_targets[s_idx]
        scene_cam_intent = camera_engine.parse_camera_intent(scene.get("camera"))
        scene_tr_hint = str(
            scene.get("transition")
            or (scene.get("visual_plan") or {}).get("transition_in")
            or ""
        ).strip()
        scene_motion_intent = str(scene.get("motion") or "").strip()
        scene_visual_hint = str(scene.get("visual_description") or "").strip()
        scene_char_mode = str(scene.get("character_mode") or "none").strip().lower()
        clauses = _split_narration_into_shots(str(scene.get("narration") or ""), local_n)
        while len(clauses) < local_n and clauses:
            longest_i = max(range(len(clauses)), key=lambda ci: len(clauses[ci].split()))
            wds = clauses[longest_i].split()
            if len(wds) < 4:
                break
            mid = len(wds) // 2
            clauses = clauses[:longest_i] + [" ".join(wds[:mid]), " ".join(wds[mid:])] + clauses[longest_i + 1:]

        weights = [max(4, len(c)) for c in clauses]
        w_sum = max(1, sum(weights))

        scene_shots: list[dict[str, Any]] = []
        f_cursor = sc_start_frame
        for k, clause in enumerate(clauses):
            if k == len(clauses) - 1:
                sh_frames = max(12, (sc_start_frame + sc_frames) - f_cursor)
            else:
                sh_frames = max(24, int(round(sc_frames * (weights[k] / w_sum))))
                remaining_min = 24 * (len(clauses) - 1 - k)
                sh_frames = min(sh_frames, max(12, (sc_start_frame + sc_frames) - f_cursor - remaining_min))
            sh_start_s = round(f_cursor / 24.0, 3)
            sh_dur_s = round(sh_frames / 24.0, 3)

            if global_idx == 0:
                purpose = "cold_open"
            elif global_idx == total_target - 1 or (s_idx == len(scenes) - 1 and k == len(clauses) - 1):
                purpose = "closing_image"
            else:
                p_idx = min(len(purposes) - 2, 1 + int((global_idx / max(1, total_target - 1)) * 5))
                purpose = purposes[p_idx]

            # Combine narration clause + CreativeDirector scene visual/motion cue for semantic matching
            match_context = f"{clause} {scene_visual_hint} {scene_motion_intent}".strip()

            # STRICT VISUAL UNIQUENESS & ILLUSTRATED ATLAS FULL-COVERAGE SELECTION:
            # 1) Illustrated Atlas & rich illustrated domains stay 100% inside their dedicated
            #    rich illustrated artwork (never dropping into bare dark geometric cards on odd shots!).
            # 2) Sub-shots progress smoothly across each macro scene (:open -> :mid -> :detail)
            #    with unique shot_renderer/archetype IDs so every composition is 100% distinct.
            use_handcrafted = False
            _full_atlas_families = {
                "tectonic_slab_pull", "water_cycle",
                "offshore_oil_gas", "petroleum_reservoir",
                "space_satellite", "earthquakes",
            }
            if arc_pool:
                unused_arc = [e for e in arc_pool if e[0] not in used_handcrafted]
                stage_tags = ("open", "mid", "detail", "focus", "payoff", "close")
                st_tag = stage_tags[k % len(stage_tags)]
                best_entry = None

                if family in ("tectonic_slab_pull", "water_cycle"):
                    # Chronological beat-locked mapping aligned 1-to-1 with macro story scenes
                    beat_idx = min(len(arc_pool) - 1, s_idx if len(scenes) >= len(arc_pool) else int((s_idx / max(1, len(scenes))) * len(arc_pool)))
                    best_entry = arc_pool[beat_idx]
                    want_handcrafted = True
                elif family in _full_atlas_families:
                    want_handcrafted = True
                    prog_idx = min(len(arc_pool) - 1, int((global_idx / max(1, total_target)) * len(arc_pool)))
                    arc_pos = {e[0]: idx for idx, e in enumerate(arc_pool)}
                    prev_base = str(prev_renderer or "").partition(":")[0]
                    candidates = unused_arc if unused_arc else [
                        e for e in arc_pool if e[0] != prev_base
                    ] or list(arc_pool)
                    # If no unused candidate matches the narration strongly, allow much stronger
                    # non-consecutive semantic matches from the full arc pool (rendered with unique :stage suffix).
                    if unused_arc:
                        best_unused_sem = max(
                            _score_arc_entry(e, clause, global_idx, total_target, family or "")
                            for e in unused_arc
                        )
                        non_consec = [e for e in arc_pool if e[0] != prev_base]
                        semantic_pool = [
                            e for e in non_consec
                            if _score_arc_entry(e, clause, global_idx, total_target, family or "") >= max(5.0, best_unused_sem + 4.5)
                        ]
                        if semantic_pool:
                            candidates = semantic_pool
                    best_score = -1e9
                    for ei, entry in enumerate(candidates):
                        sc_val = _score_arc_entry(entry, clause, global_idx, total_target, family or "")
                        sc_val += max(0.0, 5.2 - abs(arc_pos.get(entry[0], ei) - prog_idx) * 1.15)
                        if sc_val > best_score:
                            best_score = sc_val
                            best_entry = entry
                else:
                    want_handcrafted = bool(unused_arc) and (
                        global_idx == 0
                        or global_idx == total_target - 1
                        or (global_idx % 2 == 0)
                        or len(used_archetypes) >= len(assets_lib.COMPOSITION_ARCHETYPES)
                    )
                    if want_handcrafted:
                        prog_idx = min(len(arc_pool) - 1, int((global_idx / max(1, total_target)) * len(arc_pool)))
                        best_score = -1e9
                        for ei, entry in enumerate(arc_pool):
                            if entry[0] in used_handcrafted:
                                continue
                            sc_val = _score_arc_entry(entry, clause, global_idx, total_target, family or "")
                            sc_val += max(0.0, 5.2 - abs(ei - prog_idx) * 1.15)
                            if sc_val > best_score:
                                best_score = sc_val
                                best_entry = entry

                if want_handcrafted and best_entry is not None:
                    use_handcrafted = True
                    base_rname, env, subj, framing, cam_mode, char_id, char_act, prop = best_entry
                    if family in _full_atlas_families:
                        rname = f"{base_rname}:s{s_idx + 1}_{st_tag}" if (base_rname in used_handcrafted or family in ("tectonic_slab_pull", "water_cycle")) else base_rname
                    else:
                        rname = base_rname
                    used_handcrafted.add(base_rname)
                    use_legacy_comp = None
                    legacy_var = None
                    is_generic_fb = False
                    arch_id = rname
                    layout_id = rname
                    cam_angle = {
                        "wide_env": "wide_eye_level",
                        "close_prop": "macro_closeup",
                        "cutaway": "side_cross_section",
                        "aerial": "top_down_aerial",
                        "medium_char": "over_shoulder_medium",
                        "micro_macro": "macro_closeup",
                    }.get(framing, "wide_eye_level")
                    # Optional guide character placement: omitted on Follow the Bolt / pure atlas shots
                    if char_id and not assets_lib.should_include_character(
                        clause,
                        "character_cutaway_brief",
                        scene_character_mode=scene_char_mode,
                        char_shots_so_far=char_shots_so_far,
                        total_shots=total_target,
                        character_style=character_style,
                        purpose=purpose,
                    ):
                        char_id, char_act, prop = None, None, None
                    char_staging = "left_foreground" if char_id else "none_subject_focus"
                    focal_obj = (
                        "asset_hex_bolt" if base_rname.startswith(("bolt_01", "bolt_02", "bolt_08"))
                        else ("asset_bathymetric_seabed" if base_rname.startswith(("bolt_03", "bolt_04"))
                        else ("asset_oceanic_slab" if base_rname.startswith("bolt_")
                        else ("asset_ocean_evaporation_surface" if base_rname.startswith(("wc_01", "wc_02"))
                        else ("asset_condensation_cumulus_cloud" if base_rname.startswith(("wc_03", "wc_04"))
                        else ("asset_rainfall_watershed_basin" if base_rname.startswith("wc_")
                        else ("offshore_platform" if base_rname.startswith("offshore_hero")
                        else ("offshore_vs_onshore_pan" if "vs_onshore" in base_rname or "export_outro" in base_rname
                        else ("drilling_rig_operation" if "drilling" in base_rname
                        else ("subsea_wellhead_tree" if "subsea_tree" in base_rname
                        else ("subsea_pipeline_flow" if "pipeline" in base_rname
                        else ("oil_gas_separator" if "separator" in base_rname
                        else ("fpso_vessel" if "fpso" in base_rname
                        else ("turbine_generator" if "turbine" in base_rname
                        else ("control_room_comparison" if "console" in base_rname
                        else ("petroleum_reservoir_cutaway" if base_rname.startswith("res_") and "porous" not in base_rname and "drive" not in base_rname and "separator" not in base_rname
                        else ("reservoir_porous_rock_macro" if "porous" in base_rname
                        else ("reservoir_drive_comparison" if "drive" in base_rname
                        else ("illustrated_earth_satellite_orbit" if base_rname.startswith("sat_") and "analogy" not in base_rname and "hardware" not in base_rname and "top" not in base_rname and "vacuum" not in base_rname
                        else ("satellite_closeup_hardware" if "hardware" in base_rname
                        else ("orbital_swing_physics_analogy" if base_rname.startswith("sat_")
                        else assets_lib.select_scientific_object(match_context, topic, fallback_idx=global_idx)))))))))))))))))))))
                    )
                    sec_obj = None
                    lighting = (
                        "space_cosmos" if family == "space_satellite"
                        else ("geology_warm" if family == "petroleum_reservoir"
                        else ("offshore_daylight" if family in ("offshore_oil_gas", "tectonic_slab_pull", "water_cycle")
                        else assets_lib.LIGHTING_PRESETS[global_idx % len(assets_lib.LIGHTING_PRESETS)]))
                    )
                    visual_tag = ""
                    gen_method = "layer1_illustrated_atlas" if family in ("tectonic_slab_pull", "water_cycle") else "layer1_domain_procedural"

            if not use_handcrafted:
                avail_legacy = [(c, v) for (c, v) in legacy_pool if f"{c}:{v}" not in used_legacy_pairs]
                use_legacy_now = (
                    not arc_pool
                    and bool(avail_legacy)
                    and (global_idx % 3 == 2 or len(used_archetypes) >= len(assets_lib.COMPOSITION_ARCHETYPES))
                )
                if use_legacy_now:
                    lcomp, lvar = avail_legacy[0]
                    lkey = f"{lcomp}:{lvar}"
                    used_legacy_pairs.add(lkey)
                    rname = f"legacy:{lcomp}:{lvar}"
                    use_legacy_comp = lcomp
                    legacy_var = lvar
                    env = f"{lcomp}_{lvar}"
                    subj = f"{lcomp.replace('_', ' ')} — {lvar.replace('_', ' ')}"
                    framing = ("cutaway", "aerial", "micro_macro", "wide_env", "close_prop")[global_idx % 5]
                    cam_angle = assets_lib.CAMERA_ANGLES[global_idx % len(assets_lib.CAMERA_ANGLES)]
                    cam_mode = camera_engine.CAMERA_MODE_CYCLE[global_idx % len(camera_engine.CAMERA_MODE_CYCLE)]
                    char_id, char_act, prop = None, None, None
                    char_staging = "none_subject_focus"
                    arch_id = f"legacy_{lcomp}_{lvar}"
                    layout_id = arch_id
                    focal_obj = assets_lib.select_scientific_object(match_context, topic, fallback_idx=global_idx)
                    sec_obj = None
                    lighting = assets_lib.LIGHTING_PRESETS[global_idx % len(assets_lib.LIGHTING_PRESETS)]
                    visual_tag = ""
                    gen_method = "layer1_water35_domain_compositor"
                    is_generic_fb = False
                else:
                    bp = ai_illustration.synthesize_illustration_blueprint(
                        narration=match_context,
                        topic=topic,
                        shot_index=global_idx,
                        used_archetypes=used_archetypes,
                        used_env_angle_pairs=used_env_angles,
                        used_objects=used_objects,
                        allow_ollama=False,
                    )
                    arch_id = bp["archetype"]
                    env = bp["environment"]
                    focal_obj = bp["focal_object"]
                    sec_obj = bp["secondary_object"]
                    cam_angle = bp["camera_angle"]
                    cam_mode = bp["camera_mode"]
                    framing = bp["framing"]
                    layout_id = bp["layout"]
                    lighting = bp["lighting_preset"]
                    char_staging = bp["character_staging"]
                    visual_tag = bp["visual_tag"]
                    gen_method = bp["generation_method"]
                    used_archetypes.add(arch_id)
                    used_env_angles.add((env, cam_angle))
                    used_objects[focal_obj] = used_objects.get(focal_obj, 0) + 1
                    rname = f"composed:{arch_id}:{focal_obj}:s{global_idx + 1}"
                    use_legacy_comp = None
                    legacy_var = None
                    is_generic_fb = False
                    subj = f"{assets_lib.SCIENTIFIC_OBJECTS[focal_obj]['label'].lower()} ({arch_id.replace('_', ' ')})"
                    want_char = assets_lib.should_include_character(
                        clause,
                        arch_id,
                        scene_character_mode=scene_char_mode,
                        char_shots_so_far=char_shots_so_far,
                        total_shots=total_target,
                        character_style=character_style,
                        purpose=purpose,
                    )
                    if want_char and char_staging != "none_subject_focus":
                        char_id = prim_char if (global_idx % 2 == 0) else sec_char
                        acts = ("explaining", "pointing_diagram", "introducing", "comparing", "holding_tablet", "thumbs_up")
                        char_act = acts[global_idx % len(acts)]
                        prop = "industrial_tablet" if char_act == "holding_tablet" else ("scroll" if char_id in ("marcus_surveyor", "historical_guide") else "field_clipboard")
                    else:
                        char_id, char_act, prop = None, None, None
                        char_staging = "none_subject_focus"

            # Zero-Loss CreativeDirector -> Shot Camera Choreography Bridge
            camera_source = "archetype_choreography"
            if k == 0 and scene_cam_intent and scene_cam_intent != prev_cam:
                cam_mode = scene_cam_intent
                camera_source = "creative_director_scene"
            if cam_mode == prev_cam:
                cam_mode = camera_engine.CAMERA_MODE_CYCLE[(global_idx + 2) % len(camera_engine.CAMERA_MODE_CYCLE)]
            cam_dict = camera_engine.build_continuous_camera(
                cam_mode,
                narrative_purpose=purpose,
                prev_cam=prev_cam_dict,
                framing=framing,
                angle=cam_angle,
                camera_source=camera_source,
            )

            char_spec = None
            if char_id and char_id in CHARACTER_BIBLE:
                char_shots_so_far += 1
                expr = "shocked" if char_act == "bracing_tremor" else ("amazed" if purpose in ("resolution", "closing_image") else ("focused" if char_act in ("surveying_groma", "hammering", "laying_stone", "holding_wafer", "inspecting") else "curious"))
                char_spec = {
                    "id": char_id,
                    "name": CHARACTER_BIBLE[char_id]["name"],
                    "role": CHARACTER_BIBLE[char_id]["role"],
                    "action": char_act or "explaining",
                    "expression": expr,
                    "prop": prop,
                }

            beats = [
                {
                    "beat_index": 1,
                    "start_frac": 0.0,
                    "end_frac": 0.48,
                    "event": f"establish {subj} ({framing} / {cam_angle})",
                },
                {
                    "beat_index": 2,
                    "start_frac": 0.48,
                    "end_frac": 1.0,
                    "event": f"animate {char_act or focal_obj} in {env}",
                },
            ]

            draft_for_tr = {
                "camera": cam_dict,
                "focal_object": focal_obj,
                "archetype": arch_id,
                "narrative_purpose": purpose,
                "narration_segment": clause,
            }
            tr_in, tr_reason = transition_engine.select_narrative_transition(
                prev_shot_obj,
                draft_for_tr,
                scene_transition_hint=scene_tr_hint,
                is_scene_boundary=(k == 0),
                prev_transition=prev_tr,
            )
            if prev_shot_obj is not None:
                prev_shot_obj["transition_out"] = tr_in

            motion_desc = (
                f"{cam_mode} [{cam_dict['easing']}] ({cam_angle}) across {env} animating {subj}"
                + (f" — {scene_motion_intent}" if (k == 0 and scene_motion_intent) else "")
                + (f" with {char_spec['name']} {char_spec['action']}" if char_spec else "")
            )

            shot_obj: dict[str, Any] = {
                "shot_id": f"S{s_idx + 1:02d}_{k + 1:02d}",
                "global_shot_number": global_idx + 1,
                "parent_scene_number": s_idx + 1,
                "topic": topic,
                "start_frame": f_cursor,
                "frames": sh_frames,
                "start_seconds": sh_start_s,
                "duration_seconds": sh_dur_s,
                "narration_segment": clause,
                "narrative_purpose": purpose,
                "visual_concept": f"{subj} staged in {env} ({cam_angle})",
                "generation_method": gen_method,
                "shot_renderer": rname,
                "archetype": arch_id,
                "layout": layout_id,
                "environment": env,
                "focal_object": focal_obj,
                "secondary_object": sec_obj,
                "lighting_preset": lighting,
                "visual_tag": visual_tag,
                "kinetic_callout": kinetic_text.extract_kinetic_callout(
                    clause,
                    focal_label=assets_lib.SCIENTIFIC_OBJECTS.get(focal_obj, {}).get("label", ""),
                ),
                "main_subject": subj,
                "character": char_spec,
                "character_staging": char_staging,
                "character_action": char_spec["action"] if char_spec else None,
                "foreground_elements": [
                    f"obj:{focal_obj}",
                    *([f"char:{char_spec['id']}"] if char_spec else []),
                    *([f"prop:{prop}"] if prop else []),
                ],
                "background_elements": [f"env:{env}", f"lighting:{lighting}"],
                "object_animation": f"animate_{focal_obj}_via_{arch_id}",
                "camera_angle": cam_angle,
                "camera": cam_dict,
                "easing": cam_dict["easing"],
                "motion_description": motion_desc,
                "creative_director_trace": {
                    "scene_camera": str(scene.get("camera") or ""),
                    "scene_motion": scene_motion_intent,
                    "scene_transition": scene_tr_hint,
                    "scene_character_mode": scene_char_mode,
                    "camera_source": camera_source,
                    "transition_reason": tr_reason,
                },
                "transition_in": tr_in,
                "transition_reason": tr_reason,
                "transition_out": "dip_to_dark" if purpose == "closing_image" else "match_cut",
                "shot_variant": 0,
                "is_generic_fallback": is_generic_fb,
                "legacy_composition": use_legacy_comp,
                "legacy_variant": legacy_var,
                "required_assets": [
                    f"env:{env}",
                    f"obj:{focal_obj}",
                    *([f"obj:{sec_obj}"] if sec_obj else []),
                    *([f"char:{char_spec['id']}:{char_spec['action']}"] if char_spec else []),
                    *([f"prop:{prop}"] if prop else []),
                ],
                "beats": beats,
                "beat_count": len(beats),
                "atlas_scene_spec": scene.get("atlas_scene_spec"),
            }
            vep = visual_style_selector.build_visual_event_plan(shot_obj, topic)
            shot_obj["visual_event_plan"] = vep
            shot_obj["animation_behavior"] = vep["animation_behavior"]
            shot_obj["render_backend"] = vep["render_backend"]
            shot_obj["composition_fingerprint"] = uniqueness.compute_composition_fingerprint(shot_obj)
            scene_shots.append(shot_obj)
            all_shots.append(shot_obj)

            prev_renderer = rname
            prev_cam = cam_mode
            prev_cam_dict = cam_dict
            prev_shot_obj = shot_obj
            prev_tr = tr_in
            f_cursor += sh_frames
            global_idx += 1

        scene.setdefault("visual_plan", {})["shots"] = scene_shots
        scene["visual_plan"]["shot_count"] = len(scene_shots)
        scene["visual_plan"]["beat_count"] = sum(sh["beat_count"] for sh in scene_shots)

    total_shots = len(all_shots)
    distinct_renderers = len({sh["shot_renderer"] for sh in all_shots})
    generic_count = sum(1 for sh in all_shots if sh.get("is_generic_fallback"))
    char_shots = sum(1 for sh in all_shots if sh.get("character"))
    avg_dur = round(sum(float(sh["duration_seconds"]) for sh in all_shots) / max(1, total_shots), 3)
    motion_craft = motion_primitives.evaluate_motion_craft(all_shots)

    backend_counts: dict[str, int] = {}
    for sh in all_shots:
        b = str(((sh.get("render_backend") or {}).get("active_backend")) or "illustrated_cartoon_2d")
        backend_counts[b] = backend_counts.get(b, 0) + 1

    episode["cinematic_storyboard"] = {
        "version": "storytelling-5.1-atlas",
        "style_identity": _atlas_mod.VISUAL_IDENTITY_ID,
        "golden_reference": _atlas_mod.GOLDEN_REFERENCE_ID,
        "visual_direction": "illustrated_atlas_motion_explainer",
        "character_style": character_style,
        "illustration_detail": "rich_illustrated_assets",
        "animation_style": "story_driven",
        "color_system": "adaptive_palette",
        "creative_direction": "Illustrated Atlas Motion Explainer (V2.1 Follow the Bolt · Rich Editorial Illustration + 2D/2.5D Motion)",
        "domain_family": family or "universal",
        "total_shots": total_shots,
        "total_beats": sum(sh["beat_count"] for sh in all_shots),
        "distinct_shot_visuals": distinct_renderers,
        "unique_shot_renderers": distinct_renderers,
        "repetition_ratio": round(max(0, total_shots - distinct_renderers) / max(1, total_shots), 4),
        "generic_fallback_count": generic_count,
        "generic_fallback_ratio": round(generic_count / max(1, total_shots), 4),
        "avg_shot_duration_seconds": avg_dur,
        "character_shots_count": char_shots,
        "character_presence_ratio": round(char_shots / max(1, total_shots), 4),
        "characters_used": sorted({sh["character"]["id"] for sh in all_shots if sh.get("character")}),
        "render_backends_summary": backend_counts,
        "motion_craft_audit": motion_craft,
        "shots": all_shots,
    }
    # Run immediate metadata-level visual uniqueness enforcement (frame-level audit runs in render.py & creative_qa.py)
    uniqueness.enforce_episode_uniqueness(episode, render_shot_preview=None, max_passes=3)
    return all_shots
