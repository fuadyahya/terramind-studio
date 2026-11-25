"""TerraMind Reusable Recurring Guide Character Architecture.

Implements professional 2D cartoon explainer characters with:
  - Consistent visual identity sheets (ID, views, palette, clothing, accessories)
  - Topic-appropriate guide characters (Industrial Oil & Gas Engineer, Petroleum/Earth
    Geologist, Aerospace Systems Engineer, General Science Guide, Historical Chronicler)
  - Front, three-quarter, and side views
  - Expressive facial animations (curious, explaining, surprised, concerned, focused,
    satisfied, amazed, shocked) with natural blink & speech animation
  - Articulated poses & actions (introducing, pointing, pointing_diagram, pointing_up,
    thumbs_up, walking, operating_equipment, comparing, holding_tablet, holding_clipboard,
    reacting, bracing_tremor)
  - Clean two-tone cel shading, crisp dark outlines, and strict subtitle-safe framing
"""
from __future__ import annotations

import math
from typing import Any

from PIL import ImageDraw

OUTLINE_DARK = "#142030"

ILLUSTRATED_CHARACTER_REGISTRY: dict[str, dict[str, Any]] = {
    "oil_gas_guide": {
        "id": "oil_gas_guide",
        "name": "Raka",
        "role": "Offshore Operations Engineer",
        "domain": "oil_gas_industrial",
        "views": ["front", "three_quarter", "side"],
        "skin": "#F0C3A0",
        "skin_shadow": "#D69E76",
        "hair": "#252024",
        "hair_style": "short_neat",
        "coat": "#D63F26",         # Industrial hi-vis crimson-orange coverall
        "coat_shadow": "#AD2B17",
        "undershirt": "#1E2D3D",
        "trim": "#FACC15",         # Safety reflector stripe yellow
        "trim_alt": "#E2E8F0",     # Reflective silver strip
        "pants": "#B9321C",
        "shoes": "#2B3440",        # Steel-toe safety boots
        "glasses": True,
        "safety_goggles": True,
        "headgear": "safety_helmet_white",
        "accessories": ["safety_helmet", "protective_eyewear", "hi_vis_stripes", "industrial_tablet"],
        "poses": [
            "introducing", "explaining", "pointing", "pointing_diagram", "pointing_up",
            "thumbs_up", "walking", "operating_equipment", "comparing", "holding_tablet",
            "holding_clipboard", "reacting",
        ],
        "expressions": ["curious", "explaining", "surprised", "concerned", "focused", "satisfied", "amazed"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "geologist_guide": {
        "id": "geologist_guide",
        "name": "Dr. Aria",
        "role": "Petroleum & Earth Geologist",
        "domain": "geology_seismic",
        "views": ["front", "three_quarter", "side"],
        "skin": "#E6B692",
        "skin_shadow": "#C9936D",
        "hair": "#3A261E",
        "hair_style": "bun",
        "coat": "#5F7447",         # Field geology canvas jacket
        "coat_shadow": "#465833",
        "undershirt": "#F3EBDC",
        "trim": "#F59E0B",
        "trim_alt": "#D97706",
        "pants": "#2A3642",
        "shoes": "#3D2B1F",
        "glasses": True,
        "safety_goggles": False,
        "headgear": "safety_helmet_amber",
        "accessories": ["safety_helmet", "protective_glasses", "field_clipboard", "core_tablet"],
        "poses": [
            "introducing", "explaining", "pointing", "pointing_diagram", "pointing_down",
            "walking", "inspecting", "comparing", "holding_clipboard", "reacting", "bracing_tremor",
        ],
        "expressions": ["curious", "explaining", "surprised", "concerned", "focused", "satisfied", "amazed", "shocked"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "aerospace_guide": {
        "id": "aerospace_guide",
        "name": "Leo",
        "role": "Orbital Systems Engineer",
        "domain": "space_technology",
        "views": ["front", "three_quarter", "side"],
        "skin": "#ECC19E",
        "skin_shadow": "#CF9B75",
        "hair": "#1E2533",
        "hair_style": "short_neat",
        "coat": "#235B8C",         # Aerospace flight/mission jacket
        "coat_shadow": "#173F63",
        "undershirt": "#E2E8F0",
        "trim": "#22D3EE",
        "trim_alt": "#F5B942",
        "pants": "#1B2838",
        "shoes": "#131C26",
        "glasses": True,
        "safety_goggles": False,
        "headgear": "comms_headset",
        "accessories": ["comms_headset", "protective_glasses", "mission_patch", "telemetry_tablet"],
        "poses": [
            "introducing", "explaining", "pointing", "pointing_up", "pointing_diagram",
            "looking_up", "comparing", "holding_tablet", "reacting",
        ],
        "expressions": ["curious", "explaining", "surprised", "concerned", "focused", "satisfied", "amazed"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "science_guide": {
        "id": "science_guide",
        "name": "Nova",
        "role": "TerraMind Science Explainer",
        "domain": "general_science",
        "views": ["front", "three_quarter", "side"],
        "skin": "#E8BA97",
        "skin_shadow": "#CB9872",
        "hair": "#252030",
        "hair_style": "bob",
        "coat": "#1D8A82",
        "coat_shadow": "#146560",
        "undershirt": "#F8FAFC",
        "trim": "#F5B942",
        "trim_alt": "#38BDF8",
        "pants": "#1B2E3D",
        "shoes": "#141F29",
        "glasses": False,
        "safety_goggles": False,
        "headgear": None,
        "accessories": ["explainer_tablet", "lapel_badge"],
        "poses": [
            "introducing", "explaining", "pointing", "pointing_diagram", "pointing_up",
            "walking", "comparing", "holding_tablet", "reacting",
        ],
        "expressions": ["curious", "explaining", "surprised", "concerned", "focused", "satisfied", "amazed"],
        "reusable": True,
        "license": "TerraMind Original Procedural Asset",
    },
    "historical_guide": {
        "id": "historical_guide",
        "name": "Marcus",
        "role": "Historical Engineering Chronicler",
        "domain": "history_civilization",
        "views": ["front", "three_quarter", "side"],
        "skin": "#E3B28C",
        "skin_shadow": "#C59069",
        "hair": "#36271F",
        "hair_style": "short_neat",
        "coat": "#E6D9C2",
        "coat_shadow": "#CBB99B",
        "undershirt": "#B94934",
        "trim": "#B94934",
        "trim_alt": "#D97706",
        "pants": "#6B4E37",
        "shoes": "#463120",
        "glasses": False,
        "safety_goggles": False,
        "headgear": "laurel_band",
        "accessories": ["scroll", "groma_rod"],
        "poses": ["introducing", "explaining", "pointing", "walking", "surveying_groma", "holding_scroll"],
        "expressions": ["curious", "explaining", "focused", "satisfied", "amazed"],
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
    t = max(0.0, min(1.0, float(u)))
    r1, g1, b1 = _hex(c1)
    r2, g2, b2 = _hex(c2)
    return (
        int(r1 + (r2 - r1) * t),
        int(g1 + (g2 - g1) * t),
        int(b1 + (b2 - b1) * t),
        max(0, min(255, int(a))),
    )


def select_guide_for_topic(topic: str) -> tuple[str, str]:
    """Choose primary and secondary recurring guide characters appropriate to the topic."""
    low = str(topic or "").lower()
    if any(k in low for k in (
        "offshore", "oil", "gas", "pipeline", "drilling", "rig", "fpso",
        "refinery", "separator", "compressor", "petroleum", "hydrocarbon", "reservoir",
    )):
        if any(k in low for k in ("reservoir", "strata", "geolog", "rock", "anticline", "pore")):
            return ("geologist_guide", "oil_gas_guide")
        return ("oil_gas_guide", "geologist_guide")
    if any(k in low for k in ("earthquake", "seismic", "fault", "volcano", "tectonic", "geolog")):
        return ("geologist_guide", "science_guide")
    if any(k in low for k in (
        "satellite", "orbit", "space", "rocket", "planet", "gravity", "astronomy",
        "semiconductor", "transistor", "chip", "laser", "battery", "turbine",
    )):
        return ("aerospace_guide", "science_guide")
    if any(k in low for k in ("rome", "roman", "ancient", "history", "empire", "silk road", "printing")):
        return ("historical_guide", "science_guide")
    return ("science_guide", "geologist_guide")


def should_include_guide_character(
    narration: str,
    archetype_id: str,
    *,
    scene_character_mode: str = "guide",
    char_shots_so_far: int = 0,
    total_shots: int = 24,
    character_style: str = "recurring_guide",
    purpose: str = "mechanism",
) -> bool:
    """Place recurring guide character naturally when they clarify or guide understanding.

    Never forces a character onto pure microscopic, cutaway-only, or orbital macro shots,
    while using the recurring guide cleanly across intro, explanation, equipment operation,
    comparisons, and concluding summary shots (~35-55% of shots in recurring_guide mode).
    """
    style = str(character_style or "recurring_guide").lower()
    if style == "none":
        return False

    low = str(narration or "").lower()
    arch = str(archetype_id or "").lower()
    pure_macro_no_char = {
        "microscopic_chamber_view",
        "reservoir_porous_rock_macro",
        "radial_wave_emission",
        "seismic_particle_mechanics_illustrated",
        "satellite_closeup_hardware",
        "subsea_pipeline_flow",
        "orbital_trajectory_arc",
    }
    if arch in pure_macro_no_char:
        return False

    if style == "minimal":
        max_char = max(1, int(round(max(1, total_shots) * 0.22)))
        if char_shots_so_far >= max_char:
            return False
        return str(scene_character_mode or "").lower() == "minimal_context"

    # recurring_guide policy: guide appears up to 55% of shots when purposeful
    max_guide_shots = max(2, int(round(max(1, total_shots) * 0.56)))
    if char_shots_so_far >= max_guide_shots:
        return False
    if str(scene_character_mode or "").lower() == "none":
        return False
    if purpose in ("cold_open", "closing_image"):
        return True
    guide_archetypes = {
        "character_cutaway_brief",
        "establishing_horizon_pan",
        "control_room_comparison",
        "foreground_prop_macro",
        "handheld_device_scan",
        "split_versus_compare",
        "lab_instrument_readout",
        "dynamic_action_midground",
        "panoramic_resolution_outro",
    }
    if arch in guide_archetypes:
        return True
    guide_cues = (
        "imagine", "think of", "let's", "watch", "look", "you", "worker", "engineer",
        "operator", "platform", "rig", "drill", "valve", "compare", "contrast",
        "mean", "means", "how", "why", "summary", "now", "protect", "detect", "monitor",
    )
    return any(kw in low for kw in guide_cues)


def _draw_capsule_limb(
    d: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    radius: float,
    fill_col: tuple[int, int, int, int],
    outline_col: tuple[int, int, int, int],
    ow: int,
) -> None:
    d.line((x0, y0, x1, y1), fill=outline_col, width=max(3, int(round(radius * 2 + ow * 2))))
    d.ellipse((x0 - radius - ow, y0 - radius - ow, x0 + radius + ow, y0 + radius + ow), fill=outline_col)
    d.ellipse((x1 - radius - ow, y1 - radius - ow, x1 + radius + ow, y1 + radius + ow), fill=outline_col)
    d.line((x0, y0, x1, y1), fill=fill_col, width=max(2, int(round(radius * 2))))
    d.ellipse((x0 - radius, y0 - radius, x0 + radius, y0 + radius), fill=fill_col)
    d.ellipse((x1 - radius, y1 - radius, x1 + radius, y1 + radius), fill=fill_col)


def _draw_prop_item(
    d: ImageDraw.ImageDraw,
    prop: str | None,
    hx: float,
    hy: float,
    s: float,
    fdir: int,
    t: float,
    alpha: int,
    trim_hex: str,
) -> None:
    if not prop:
        return
    ol = _rgba(OUTLINE_DARK, alpha)
    ow = max(2, int(round(2 * s)))
    if prop in ("industrial_tablet", "core_tablet", "telemetry_tablet", "explainer_tablet", "smartphone"):
        w, h = (26 * s, 34 * s) if "tablet" in prop else (16 * s, 26 * s)
        d.rounded_rectangle((hx - w * 0.5, hy - h * 0.75, hx + w * 0.5, hy + h * 0.25),
                            radius=max(3, int(4 * s)), fill=_rgba("#1E293B", alpha), outline=ol, width=ow)
        d.rounded_rectangle((hx - w * 0.38, hy - h * 0.63, hx + w * 0.38, hy + h * 0.13),
                            radius=max(2, int(2 * s)), fill=_rgba("#38BDF8", alpha))
        d.line((hx - w * 0.24, hy - h * 0.42, hx + w * 0.22, hy - h * 0.42), fill=_rgba("#F8FAFC", alpha), width=max(1, int(2 * s)))
        d.line((hx - w * 0.24, hy - h * 0.22, hx + w * 0.12, hy - h * 0.22), fill=_rgba(trim_hex, alpha), width=max(1, int(2 * s)))
    elif prop in ("field_clipboard", "clipboard"):
        w, h = 24 * s, 32 * s
        d.rounded_rectangle((hx - w * 0.5, hy - h * 0.75, hx + w * 0.5, hy + h * 0.25),
                            radius=max(2, int(3 * s)), fill=_rgba("#C48A47", alpha), outline=ol, width=ow)
        d.rectangle((hx - w * 0.38, hy - h * 0.62, hx + w * 0.38, hy + h * 0.12),
                    fill=_rgba("#F8FAFC", alpha), outline=ol, width=1)
        d.rectangle((hx - 6 * s, hy - h * 0.80, hx + 6 * s, hy - h * 0.65), fill=_rgba("#64748B", alpha), outline=ol, width=1)
        d.line((hx - w * 0.24, hy - h * 0.44, hx + w * 0.24, hy - h * 0.44), fill=_rgba("#2563EB", alpha), width=max(1, int(2 * s)))
        d.line((hx - w * 0.24, hy - h * 0.24, hx + w * 0.18, hy - h * 0.24), fill=_rgba("#0F172A", alpha), width=max(1, int(2 * s)))
    elif prop == "scroll":
        d.rounded_rectangle((hx - 5 * s, hy - 22 * s, hx + 18 * s, hy + 10 * s),
                            radius=max(2, int(3 * s)), fill=_rgba("#F5EBD6", alpha), outline=ol, width=ow)
    elif prop == "valve_wrench":
        d.line((hx, hy, hx + 22 * s * fdir, hy - 18 * s), fill=_rgba("#94A3B8", alpha), width=max(3, int(5 * s)))
        d.ellipse((hx + 16 * s * fdir - 8 * s, hy - 26 * s, hx + 16 * s * fdir + 8 * s, hy - 10 * s),
                  outline=_rgba("#E11D48", alpha), width=max(2, int(3 * s)))


def draw_illustrated_guide(
    d: ImageDraw.ImageDraw,
    char_id: str,
    cx: float,
    anchor_y: float,
    scale: float,
    t: float,
    *,
    framing: str = "bust_foreground",
    view: str = "front",
    action: str = "explaining",
    expression: str = "curious",
    facing: int = 1,
    prop: str | None = None,
    alpha: int = 255,
) -> None:
    """Render a consistent 2D cartoon explainer character with crisp outlines & cel shading.

    Parameters
    ----------
    framing:
        ``"bust_foreground"`` matches crisp lower-foreground explainer framing (terminated
        cleanly at ``anchor_y`` so subtitles stay completely unobstructed).
        ``"full_body"`` draws full torso + legs + safety boots with cast ground shadow.
    view:
        ``"front"``, ``"three_quarter"``, or ``"side"``.
    """
    spec = ILLUSTRATED_CHARACTER_REGISTRY.get(char_id) or ILLUSTRATED_CHARACTER_REGISTRY["oil_gas_guide"]
    s = max(0.35, float(scale))
    fdir = 1 if facing >= 0 else -1
    ol = _rgba(OUTLINE_DARK, alpha)
    ow = max(2, int(round(2.4 * s)))

    coat_col = _rgba(spec["coat"], alpha)
    coat_sh = _rgba(spec["coat_shadow"], alpha)
    under_col = _rgba(spec["undershirt"], alpha)
    trim_col = _rgba(spec["trim"], alpha)
    trim_alt = _rgba(spec.get("trim_alt", "#E2E8F0"), alpha)
    skin_col = _rgba(spec["skin"], alpha)
    skin_sh = _rgba(spec.get("skin_shadow", "#D09872"), alpha)
    hair_col = _rgba(spec["hair"], alpha)
    pants_col = _rgba(spec["pants"], alpha)
    boots_col = _rgba(spec["shoes"], alpha)

    # Subtle breathing & natural expression motion
    breath = math.sin(t * 4.2) * 1.8 * s
    walk_phase = t * 8.5
    is_walking = action == "walking" and framing == "full_body"
    bob = abs(math.cos(walk_phase)) * 4.0 * s if is_walking else breath * 0.6
    stride = math.sin(walk_phase) * 16.0 * s if is_walking else 0.0

    # View offset shifts facial features and perspective cleanly
    view_shift = 0.0
    if view == "three_quarter":
        view_shift = 6.0 * s * fdir
    elif view == "side":
        view_shift = 11.0 * s * fdir

    # Compute torso and head anchors relative to `anchor_y`
    is_bust = (framing == "bust_foreground")
    hip_y = (anchor_y - 6.0 * s) if is_bust else (anchor_y - 64.0 * s + bob)
    shoulder_y = hip_y - (78.0 * s if is_bust else 58.0 * s) + bob * 0.5
    head_cy = shoulder_y - 38.0 * s
    head_r = 28.0 * s if is_bust else 23.0 * s
    shoulder_half = 42.0 * s if is_bust else 31.0 * s
    arm_len_u = 36.0 * s if is_bust else 28.0 * s
    arm_len_l = 32.0 * s if is_bust else 24.0 * s

    # Ground shadow & articulated legs for full_body framing
    if not is_bust:
        d.ellipse((cx - 38 * s, anchor_y - 8 * s, cx + 38 * s, anchor_y + 9 * s),
                  fill=(8, 14, 22, int(alpha * 0.42)))
        leg_thick = 8.5 * s
        lx_hip, rx_hip = cx - 12 * s, cx + 12 * s
        lx_foot, rx_foot = lx_hip - stride * fdir, rx_hip + stride * fdir
        ly_foot = anchor_y - (5 * s if (is_walking and math.sin(walk_phase) < 0) else 0)
        ry_foot = anchor_y - (5 * s if (is_walking and math.sin(walk_phase) > 0) else 0)
        _draw_capsule_limb(d, lx_hip, hip_y, lx_foot, ly_foot - 9 * s, leg_thick, pants_col, ol, ow)
        _draw_capsule_limb(d, rx_hip, hip_y, rx_foot, ry_foot - 9 * s, leg_thick, pants_col, ol, ow)
        for fx, fy in ((lx_foot, ly_foot), (rx_foot, ry_foot)):
            d.rounded_rectangle(
                (fx - 13 * s, fy - 12 * s, fx + 15 * s, fy + 2 * s),
                radius=max(3, int(5 * s)),
                fill=boots_col,
                outline=ol,
                width=ow,
            )
            # Toe cap highlight on safety boot
            d.line((fx - 7 * s, fy - 2 * s, fx + 9 * s, fy - 2 * s), fill=_rgba("#94A3B8", int(alpha * 0.65)), width=max(1, int(2 * s)))

    # Torso jacket / coverall with clean two-tone cel shading, collar, pockets & reflective strips
    torso_poly = [
        (cx - shoulder_half, shoulder_y + 6 * s),
        (cx - shoulder_half * 0.52, shoulder_y - 6 * s),
        (cx + shoulder_half * 0.52, shoulder_y - 6 * s),
        (cx + shoulder_half, shoulder_y + 6 * s),
        (cx + shoulder_half * 0.88, anchor_y if is_bust else hip_y + 10 * s),
        (cx - shoulder_half * 0.88, anchor_y if is_bust else hip_y + 10 * s),
    ]
    d.polygon(torso_poly, fill=coat_col, outline=ol)
    # Cel-shadow right half of torso
    sh_poly = [
        (cx + 4 * s, shoulder_y - 5 * s),
        (cx + shoulder_half * 0.52, shoulder_y - 6 * s),
        (cx + shoulder_half, shoulder_y + 6 * s),
        (cx + shoulder_half * 0.88, anchor_y if is_bust else hip_y + 10 * s),
        (cx + 4 * s, anchor_y if is_bust else hip_y + 10 * s),
    ]
    d.polygon(sh_poly, fill=coat_sh)
    # Re-stroke crisp torso outline so shadow stays inside
    d.polygon(torso_poly, outline=ol, width=ow)

    # Collar V-neck + undershirt
    d.polygon([
        (cx - 14 * s, shoulder_y - 6 * s),
        (cx + 14 * s, shoulder_y - 6 * s),
        (cx, shoulder_y + 17 * s),
    ], fill=under_col, outline=ol)
    # Folded jacket lapels
    d.polygon([
        (cx - 18 * s, shoulder_y - 5 * s),
        (cx - 11 * s, shoulder_y - 5 * s),
        (cx - 2 * s, shoulder_y + 15 * s),
        (cx - 15 * s, shoulder_y + 12 * s),
    ], fill=_mix(spec["coat"], "#ffffff", 0.16, alpha), outline=ol)
    d.polygon([
        (cx + 18 * s, shoulder_y - 5 * s),
        (cx + 11 * s, shoulder_y - 5 * s),
        (cx + 2 * s, shoulder_y + 15 * s),
        (cx + 15 * s, shoulder_y + 12 * s),
    ], fill=_mix(spec["coat"], "#ffffff", 0.08, alpha), outline=ol)
    # Vertical zipper placket seam
    bot_torso_y = anchor_y - 2 * s if is_bust else hip_y + 8 * s
    d.line((cx, shoulder_y + 17 * s, cx, bot_torso_y), fill=ol, width=max(1, int(2 * s)))

    # Industrial hi-vis stripes + chest pockets for industrial / geological guides
    if "hi_vis_stripes" in spec.get("accessories", []):
        for sx in (-shoulder_half * 0.48, shoulder_half * 0.48):
            d.line((cx + sx, shoulder_y + 2 * s, cx + sx, min(bot_torso_y - 4 * s, shoulder_y + 52 * s)),
                   fill=trim_col, width=max(4, int(7 * s)))
            d.line((cx + sx, shoulder_y + 2 * s, cx + sx, min(bot_torso_y - 4 * s, shoulder_y + 52 * s)),
                   fill=trim_alt, width=max(2, int(2.5 * s)))
    # Chest pocket badge
    px_box = cx - shoulder_half * 0.56
    py_box = shoulder_y + 22 * s
    if py_box + 20 * s < bot_torso_y:
        d.rounded_rectangle((px_box, py_box, px_box + 18 * s, py_box + 18 * s), radius=max(2, int(3 * s)),
                            fill=coat_sh, outline=ol, width=max(1, int(1.8 * s)))
        d.line((px_box + 2 * s, py_box + 4 * s, px_box + 16 * s, py_box + 4 * s), fill=trim_col, width=max(1, int(2 * s)))

    # Articulated arms & expressive gesture kinematics
    l_sh = (cx - shoulder_half * 0.82, shoulder_y + 10 * s)
    r_sh = (cx + shoulder_half * 0.82, shoulder_y + 10 * s)
    l_ang, r_ang = 1.48, 1.32
    l_bend, r_bend = 0.25, -0.58
    head_tilt = 0.0

    if action in ("pointing", "pointing_diagram"):
        r_ang = -0.18 if fdir > 0 else (math.pi + 0.18)
        r_bend = -0.15
        l_ang = 1.46
        l_bend = 0.25
        head_tilt = -0.04 * fdir
    elif action == "pointing_up":
        r_ang = -0.82 if fdir > 0 else (math.pi + 0.82)
        r_bend = -0.35
        l_ang = 1.46
        head_tilt = -0.07 * fdir
    elif action == "thumbs_up":
        r_ang = 0.25 if fdir > 0 else (math.pi - 0.25)
        r_bend = -1.15
        l_ang = 1.46
    elif action == "introducing":
        l_ang = 1.25 + 0.08 * math.sin(t * 5.0)
        r_ang = 0.55 - 0.15 * math.sin(t * 5.0)
        l_bend, r_bend = -0.65, -0.82
    elif action == "comparing":
        l_ang = 0.85
        r_ang = 0.45
        l_bend = -0.75 - 0.12 * math.sin(t * 6.0)
        r_bend = -0.75 + 0.12 * math.sin(t * 6.0)
    elif action in ("operating_equipment", "inspecting", "holding_tablet", "holding_clipboard", "holding_scroll"):
        r_ang = 0.86
        r_bend = -0.95
        l_ang = 1.36
        l_bend = -0.45
    elif action == "walking":
        l_ang = 1.52 + 0.30 * math.sin(walk_phase + math.pi)
        r_ang = 1.52 + 0.30 * math.sin(walk_phase)
        l_bend, r_bend = -0.35, -0.38
    elif action in ("reacting", "bracing_tremor"):
        l_ang = 0.72
        r_ang = 0.65
        l_bend, r_bend = -1.10, -1.15
        head_tilt = 0.06 * math.sin(t * 16.0)
    else:
        # "explaining" — lively open hand gesture
        r_ang = 1.04 + 0.16 * math.sin(t * 5.2)
        r_bend = -0.78 - 0.14 * math.sin(t * 6.4)
        l_ang = 1.46
        l_bend = 0.22

    def _clamp_arm_y(y_val: float) -> float:
        return min(anchor_y - 7.0 * s, y_val) if is_bust else y_val

    l_elb = (l_sh[0] - math.cos(l_ang) * arm_len_u * fdir, _clamp_arm_y(l_sh[1] + math.sin(l_ang) * arm_len_u))
    l_hnd = (l_elb[0] - math.cos(l_ang + l_bend) * arm_len_l * fdir, _clamp_arm_y(l_elb[1] + math.sin(l_ang + l_bend) * arm_len_l))
    r_elb = (r_sh[0] + math.cos(r_ang) * arm_len_u * fdir, _clamp_arm_y(r_sh[1] + math.sin(r_ang) * arm_len_u))
    r_hnd = (r_elb[0] + math.cos(r_ang + r_bend) * arm_len_l * fdir, _clamp_arm_y(r_elb[1] + math.sin(r_ang + r_bend) * arm_len_l))

    arm_r = 7.8 * s if is_bust else 6.0 * s
    _draw_capsule_limb(d, l_sh[0], l_sh[1], l_elb[0], l_elb[1], arm_r, coat_sh, ol, ow)
    _draw_capsule_limb(d, l_elb[0], l_elb[1], l_hnd[0], l_hnd[1], arm_r * 0.92, coat_sh, ol, ow)
    _draw_capsule_limb(d, r_sh[0], r_sh[1], r_elb[0], r_elb[1], arm_r, coat_col, ol, ow)
    _draw_capsule_limb(d, r_elb[0], r_elb[1], r_hnd[0], r_hnd[1], arm_r * 0.92, coat_col, ol, ow)

    # Hands + thumbs-up / pointing finger detail
    hr = 7.2 * s if is_bust else 5.8 * s
    for hx, hy in (l_hnd, r_hnd):
        d.ellipse((hx - hr, hy - hr, hx + hr, hy + hr), fill=skin_col, outline=ol, width=ow)
    if action == "thumbs_up":
        d.rounded_rectangle((r_hnd[0] - 3 * s, r_hnd[1] - 16 * s, r_hnd[0] + 4 * s, r_hnd[1] - 2 * s),
                            radius=max(2, int(2.5 * s)), fill=skin_col, outline=ol, width=max(1, int(1.6 * s)))
    elif action in ("pointing", "pointing_diagram", "pointing_up"):
        px_dir = math.cos(r_ang + r_bend) * fdir
        py_dir = math.sin(r_ang + r_bend)
        d.line((r_hnd[0], r_hnd[1], r_hnd[0] + px_dir * 12 * s, r_hnd[1] + py_dir * 12 * s),
               fill=skin_col, width=max(3, int(4.5 * s)))

    if prop:
        _draw_prop_item(d, prop, r_hnd[0], r_hnd[1], s, fdir, t, alpha, spec["trim"])

    # Neck
    neck_w = 10.5 * s
    d.rounded_rectangle((cx - neck_w, shoulder_y - 16 * s, cx + neck_w, shoulder_y + 6 * s),
                        radius=max(2, int(4 * s)), fill=skin_sh, outline=ol, width=ow)

    # Ears
    er = 6.2 * s
    if view != "side":
        d.ellipse((cx - head_r - er * 0.6, head_cy - er, cx - head_r + er * 0.7, head_cy + er * 1.1),
                  fill=skin_sh, outline=ol, width=ow)
    d.ellipse((cx + head_r - er * 0.7, head_cy - er, cx + head_r + er * 0.6, head_cy + er * 1.1),
              fill=skin_col, outline=ol, width=ow)

    # Head base + jaw cel shadow
    h_box = (cx - head_r, head_cy - head_r * 1.06, cx + head_r, head_cy + head_r * 1.06)
    d.ellipse(h_box, fill=skin_col, outline=ol, width=ow)
    # Back hair behind/around face
    if spec["hair_style"] == "bob":
        d.pieslice((cx - head_r * 1.12, head_cy - head_r * 1.18, cx + head_r * 1.12, head_cy + head_r * 0.78),
                   165, 375, fill=hair_col, outline=ol, width=ow)
    elif spec["hair_style"] == "bun":
        d.ellipse((cx - 12 * s - view_shift * 0.5, head_cy - head_r * 1.48,
                   cx + 12 * s - view_shift * 0.5, head_cy - head_r * 0.85),
                  fill=hair_col, outline=ol, width=ow)
        d.pieslice((cx - head_r * 1.05, head_cy - head_r * 1.12, cx + head_r * 1.05, head_cy + head_r * 0.25),
                   180, 360, fill=hair_col, outline=ol, width=ow)
    else:
        d.pieslice((cx - head_r * 1.05, head_cy - head_r * 1.12, cx + head_r * 1.05, head_cy + head_r * 0.22),
                   182, 358, fill=hair_col, outline=ol, width=ow)

    # Eyes, eyebrows, glasses, nose & speaking/expressive mouth
    ex_off = 9.5 * s
    eye_y = head_cy + 1.5 * s + head_tilt * 8 * s
    lex = cx - ex_off + view_shift * 0.6
    rex = cx + ex_off + view_shift * 0.6
    blink = (int(t * 10.0) % 27 == 0)

    # Eyebrows by expression
    brow_dy_l, brow_dy_r = 0.0, 0.0
    if expression in ("surprised", "amazed"):
        brow_dy_l = brow_dy_r = -3.8 * s
    elif expression in ("concerned", "shocked"):
        brow_dy_l, brow_dy_r = -2.2 * s, 1.5 * s
    elif expression == "focused":
        brow_dy_l, brow_dy_r = 1.6 * s, 1.6 * s
    elif expression == "curious":
        brow_dy_l, brow_dy_r = -3.0 * s, 0.4 * s

    d.line((lex - 5.5 * s, eye_y - 9 * s + brow_dy_l, lex + 5.5 * s, eye_y - 9.5 * s + brow_dy_l * 0.4),
           fill=hair_col, width=max(2, int(2.6 * s)))
    if view != "side":
        d.line((rex - 5.5 * s, eye_y - 9.5 * s + brow_dy_r * 0.4, rex + 5.5 * s, eye_y - 9 * s + brow_dy_r),
               fill=hair_col, width=max(2, int(2.6 * s)))

    # Eyes
    eye_centers = (lex,) if view == "side" else (lex, rex)
    for ecx in eye_centers:
        if blink:
            d.line((ecx - 4 * s, eye_y, ecx + 4 * s, eye_y), fill=ol, width=max(2, int(2.2 * s)))
        else:
            d.ellipse((ecx - 3.8 * s, eye_y - 4.2 * s, ecx + 3.8 * s, eye_y + 4.2 * s), fill=_rgba("#FFFFFF", alpha))
            d.ellipse((ecx - 2.4 * s + fdir * 0.6 * s, eye_y - 2.6 * s,
                       ecx + 2.4 * s + fdir * 0.6 * s, eye_y + 2.6 * s), fill=ol)
            d.ellipse((ecx - 0.9 * s, eye_y - 1.8 * s, ecx + 0.9 * s, eye_y), fill=_rgba("#FFFFFF", alpha))

    # Protective eyewear / glasses (Ref Video 1 signature clean rim!)
    if spec.get("glasses"):
        gw, gh = 8.6 * s, 6.2 * s
        frame_w = max(2, int(2.2 * s))
        for ecx in eye_centers:
            d.rounded_rectangle((ecx - gw, eye_y - gh, ecx + gw, eye_y + gh),
                                radius=max(2, int(3.5 * s)), outline=ol, width=frame_w)
            d.line((ecx - gw + 2 * s, eye_y - gh + 2 * s, ecx - gw + 5 * s, eye_y - gh + 4 * s),
                   fill=_rgba("#E0F2FE", int(alpha * 0.72)), width=max(1, int(1.5 * s)))
        if view != "side":
            d.line((lex + gw, eye_y - 1 * s, rex - gw, eye_y - 1 * s), fill=ol, width=frame_w)

    # Nose
    nx = cx + view_shift * 0.75
    d.arc((nx - 3 * s, eye_y + 2 * s, nx + 3 * s, eye_y + 9 * s), 20, 155, fill=skin_sh, width=max(1, int(1.8 * s)))

    # Expressive animated mouth
    my = head_cy + 14.5 * s
    mx = cx + view_shift * 0.62
    talk_open = abs(math.sin(t * 13.0)) if action in ("explaining", "introducing", "pointing_diagram", "comparing") else 0.0
    if expression in ("shocked", "surprised"):
        d.ellipse((mx - 5.5 * s, my - 4.5 * s, mx + 5.5 * s, my + 5.5 * s), fill=_rgba("#6E212B", alpha), outline=ol, width=max(1, int(1.8 * s)))
    elif expression in ("satisfied", "amazed"):
        d.arc((mx - 8 * s, my - 5 * s, mx + 8 * s, my + 6 * s), 10, 170, fill=ol, width=max(2, int(2.4 * s)))
        d.line((mx - 5 * s, my + 1 * s, mx + 5 * s, my + 1 * s), fill=_rgba("#FFFFFF", alpha), width=max(2, int(2.2 * s)))
    elif expression == "concerned":
        d.arc((mx - 7 * s, my, mx + 7 * s, my + 7 * s), 195, 345, fill=ol, width=max(2, int(2.2 * s)))
    else:
        # Crisp explainer talking mouth
        mh = (1.5 + 3.5 * talk_open) * s
        d.chord((mx - 7 * s, my - 2 * s, mx + 7 * s, my + 2 * mh), 0, 180,
                fill=_rgba("#7F1D1D", alpha), outline=ol, width=max(1, int(1.8 * s)))

    # Headgear (Ribbed industrial white/amber safety helmet, comms headset, or laurel band)
    hg = spec.get("headgear")
    if hg in ("safety_helmet_white", "safety_helmet_amber"):
        h_fill = "#F8FAFC" if hg == "safety_helmet_white" else "#F59E0B"
        h_sh = "#CBD5E1" if hg == "safety_helmet_white" else "#D97706"
        rim_y = head_cy - head_r * 0.44
        # Helmet dome
        d.pieslice((cx - head_r * 1.18, head_cy - head_r * 1.56, cx + head_r * 1.18, rim_y + head_r * 0.62),
                   180, 360, fill=_rgba(h_fill, alpha), outline=ol, width=ow)
        # Subtle right-side dome shading
        d.pieslice((cx + 2 * s, head_cy - head_r * 1.54, cx + head_r * 1.16, rim_y + head_r * 0.62),
                   270, 360, fill=_rgba(h_sh, alpha), outline=ol, width=max(1, ow - 1))
        # Ribbed crest lines (exact signature from Reference Video 1)
        for rx_off in (-9 * s, 0.0, 9 * s):
            rx = cx + rx_off + view_shift * 0.35
            d.line((rx, head_cy - head_r * 1.44, rx, rim_y - 2 * s),
                   fill=_rgba("#94A3B8" if hg == "safety_helmet_white" else "#B45309", alpha), width=max(2, int(2.4 * s)))
        # Helmet front visor brim
        d.rounded_rectangle(
            (cx - head_r * 1.26, rim_y - 4.5 * s, cx + head_r * 1.26, rim_y + 4.5 * s),
            radius=max(3, int(4 * s)),
            fill=_rgba(h_fill, alpha),
            outline=ol,
            width=ow,
        )
        # Orange safety emblem on front crest
        d.rounded_rectangle((cx - 5 * s + view_shift * 0.4, rim_y - 14 * s, cx + 5 * s + view_shift * 0.4, rim_y - 6 * s),
                            radius=max(1, int(2 * s)), fill=_rgba("#EA580C", alpha), outline=ol, width=1)
    elif hg == "comms_headset":
        d.arc((cx - head_r * 1.10, head_cy - head_r * 1.20, cx + head_r * 1.10, head_cy + head_r * 0.90),
              185, 355, fill=_rgba("#334155", alpha), width=max(3, int(4 * s)))
        d.ellipse((cx - head_r - 7 * s, head_cy - 8 * s, cx - head_r + 5 * s, head_cy + 8 * s),
                  fill=_rgba("#22D3EE", alpha), outline=ol, width=ow)
        d.line((cx - head_r, head_cy + 4 * s, cx - 8 * s, head_cy + 14 * s), fill=ol, width=max(2, int(2.4 * s)))
    elif hg == "laurel_band":
        d.line((cx - head_r * 0.95, head_cy - 12 * s, cx + head_r * 0.95, head_cy - 12 * s),
               fill=_rgba("#D97706", alpha), width=max(3, int(4 * s)))


def list_reusable_characters() -> list[dict[str, Any]]:
    """Return character metadata sheets suitable for asset reporting."""
    return [dict(v) for v in ILLUSTRATED_CHARACTER_REGISTRY.values()]
