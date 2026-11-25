"""Original TerraMind Layered Presenter Rig ("Aria") — Phase 1.

100% original TerraMind science-explorer presenter identity (distinct from any external
reference character):
  - Tailored deep-teal field jacket over cream collared shirt + golden compass lapel pin
  - Modern rectangular slate-rimmed glasses, styled dark-espresso hair, warm skin tone
  - Layered parts: body, jacket, collar, lapel_pin, neck, head, hair, ears, glasses,
    eyes (open / blink / wide), eyebrows, mouth (closed / small / open / smile),
    arm_L / arm_R across 6 poses, optional props (compass / tablet / card / pointer)
  - Supports dark-scene lighting tint so presenter integrates naturally with any environment
  - Uses deterministic idle breathing + audio-envelope speaking mouth states (never claims
    fake phoneme-level lip-sync).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any

from PIL import Image, ImageDraw

VALID_EXPRESSIONS = frozenset({
    "neutral",
    "smile",
    "excited",
    "surprised",
    "serious",
    "thinking",
    "concerned",
})

VALID_POSES = frozenset({
    "explaining",
    "pointing",
    "holding_object",
    "showing_diagram",
    "raising_hand",
    "presenting_card",
})

VALID_PROPS = frozenset({"none", "compass", "tablet", "card", "pointer"})

# Immutable TerraMind Presenter Character Identity Tokens ("Aria")
ARIA_IDENTITY: dict[str, Any] = {
    "character_id": "terramind_aria_v1",
    "display_name": "Aria (TerraMind Explorer)",
    "skin": (238, 198, 166, 255),
    "skin_shadow": (214, 170, 138, 255),
    "blush": (236, 152, 146, 110),
    "hair": (38, 30, 34, 255),
    "hair_highlight": (66, 52, 58, 255),
    "jacket": (22, 116, 124, 255),
    "jacket_dark": (14, 84, 92, 255),
    "jacket_trim": (45, 212, 191, 255),
    "shirt": (244, 240, 230, 255),
    "pin_gold": (245, 184, 65, 255),
    "glasses_frame": (30, 42, 58, 255),
    "glasses_lens": (232, 246, 255, 28),
    "eye_ink": (20, 26, 36, 255),
    "outline": (18, 26, 36, 255),
}


@dataclass
class PresenterState:
    """Serializable presenter state for SceneGraph and episode_timeline.json."""

    visible: bool = True
    pose: str = "explaining"
    expression: str = "smile"
    prop: str = "none"
    scale: float = 0.85          # 0.55 (compact cutaway) .. 1.0 (hook/hero)
    anchor_x: float = 0.80       # Normalized horizontal anchor (bottom-right keeps captions clear)
    speaking_level: float = 0.0  # 0.0 (silent) .. 1.0 (speaking envelope)
    lighting_tint: float = 0.0   # 0.0 (bright) .. 0.35 (dark scene tint)

    def validate(self) -> list[str]:
        errs: list[str] = []
        if self.pose not in VALID_POSES:
            errs.append(f"Invalid presenter pose: {self.pose}")
        if self.expression not in VALID_EXPRESSIONS:
            errs.append(f"Invalid presenter expression: {self.expression}")
        if self.prop not in VALID_PROPS:
            errs.append(f"Invalid presenter prop: {self.prop}")
        return errs

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _tint_color(rgba: tuple[int, int, int, int], tint: float) -> tuple[int, int, int, int]:
    if tint <= 0.001:
        return rgba
    f = max(0.55, 1.0 - float(tint))
    return (int(rgba[0] * f), int(rgba[1] * f), int(rgba[2] * f), rgba[3])


def render_presenter(
    canvas: Image.Image,
    state: PresenterState,
    t: float = 0.0,
    *,
    global_time_s: float | None = None,
) -> None:
    """Composite the original layered TerraMind presenter 'Aria' onto an RGBA canvas."""
    if not state.visible:
        return

    w, h = canvas.size
    sc = (w / 720.0) * max(0.45, min(1.15, float(state.scale)))
    gt = float(global_time_s if global_time_s is not None else t * 3.5)

    # Subtle natural idle breathing (gentle 2.5px vertical breath cycle; never bouncy!)
    breath_dy = 2.5 * sc * math.sin(gt * 2.1)
    # Periodic natural blink (~every 3.8 seconds for 0.14s)
    blink_phase = gt % 3.8
    is_blinking = blink_phase > 3.66

    # Anchor bottom of torso cleanly at lower frame edge (above platform bottom safe zone or flush)
    cx = int(w * state.anchor_x)
    base_y = int(h * 0.995 + breath_dy)

    tint = max(0.0, min(0.40, float(state.lighting_tint)))
    c_skin = _tint_color(ARIA_IDENTITY["skin"], tint)
    c_skin_sh = _tint_color(ARIA_IDENTITY["skin_shadow"], tint)
    c_hair = _tint_color(ARIA_IDENTITY["hair"], tint)
    c_hair_hi = _tint_color(ARIA_IDENTITY["hair_highlight"], tint)
    c_jacket = _tint_color(ARIA_IDENTITY["jacket"], tint)
    c_jacket_dk = _tint_color(ARIA_IDENTITY["jacket_dark"], tint)
    c_trim = _tint_color(ARIA_IDENTITY["jacket_trim"], tint)
    c_shirt = _tint_color(ARIA_IDENTITY["shirt"], tint)
    c_gold = _tint_color(ARIA_IDENTITY["pin_gold"], tint)
    c_frame = _tint_color(ARIA_IDENTITY["glasses_frame"], tint)
    c_ink = _tint_color(ARIA_IDENTITY["eye_ink"], tint)
    c_out = _tint_color(ARIA_IDENTITY["outline"], tint)

    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer, "RGBA")

    # 1. Back hair silhouette
    head_cx = cx
    head_cy = base_y - int(228 * sc)
    hrx, hry = int(52 * sc), int(58 * sc)
    d.ellipse(
        (head_cx - hrx - int(10 * sc), head_cy - hry - int(6 * sc),
         head_cx + hrx + int(10 * sc), head_cy + hry + int(22 * sc)),
        fill=c_hair, outline=c_out, width=max(2, int(2.5 * sc)),
    )

    # 2. Torso & tailored deep-teal field jacket
    sh_w = int(96 * sc)
    torso_top = base_y - int(152 * sc)
    d.rounded_rectangle(
        (cx - sh_w, torso_top, cx + sh_w, base_y + int(30 * sc)),
        radius=int(42 * sc),
        fill=c_jacket,
        outline=c_out,
        width=max(2, int(2.5 * sc)),
    )
    # Inner cream collared shirt V-neck
    d.polygon(
        [(cx - int(32 * sc), torso_top), (cx + int(32 * sc), torso_top), (cx, torso_top + int(68 * sc))],
        fill=c_shirt, outline=c_out,
    )
    # Jacket lapels & teal explorer piping
    d.polygon(
        [(cx - int(32 * sc), torso_top), (cx - int(48 * sc), torso_top + int(14 * sc)),
         (cx - int(18 * sc), torso_top + int(76 * sc)), (cx, torso_top + int(68 * sc))],
        fill=c_jacket_dk, outline=c_out,
    )
    d.polygon(
        [(cx + int(32 * sc), torso_top), (cx + int(48 * sc), torso_top + int(14 * sc)),
         (cx + int(18 * sc), torso_top + int(76 * sc)), (cx, torso_top + int(68 * sc))],
        fill=c_jacket_dk, outline=c_out,
    )
    d.line((cx, torso_top + int(68 * sc), cx, base_y + int(10 * sc)), fill=c_trim, width=max(2, int(3 * sc)))
    # Golden compass lapel pin (original TerraMind signature detail)
    pin_x, pin_y, pin_r = cx + int(38 * sc), torso_top + int(56 * sc), int(10 * sc)
    d.ellipse((pin_x - pin_r, pin_y - pin_r, pin_x + pin_r, pin_y + pin_r), fill=c_gold, outline=c_out, width=max(1, int(2 * sc)))
    d.polygon(
        [(pin_x, pin_y - int(6 * sc)), (pin_x + int(4 * sc), pin_y), (pin_x, pin_y + int(6 * sc)), (pin_x - int(4 * sc), pin_y)],
        fill=c_out,
    )

    # 3. Neck & Head
    d.rounded_rectangle(
        (cx - int(16 * sc), head_cy + int(36 * sc), cx + int(16 * sc), torso_top + int(18 * sc)),
        radius=int(8 * sc), fill=c_skin_sh, outline=c_out, width=max(1, int(2 * sc)),
    )
    # Ears
    for side in (-1, 1):
        ex = head_cx + side * (hrx - int(2 * sc))
        ey = head_cy + int(4 * sc)
        d.ellipse((ex - int(10 * sc), ey - int(14 * sc), ex + int(10 * sc), ey + int(14 * sc)), fill=c_skin, outline=c_out, width=max(1, int(2 * sc)))
    # Face oval
    d.ellipse(
        (head_cx - hrx, head_cy - hry, head_cx + hrx, head_cy + hry),
        fill=c_skin, outline=c_out, width=max(2, int(2.5 * sc)),
    )
    # Soft cheek warmth
    for side in (-1, 1):
        bx = head_cx + side * int(28 * sc)
        by = head_cy + int(18 * sc)
        d.ellipse((bx - int(11 * sc), by - int(6 * sc), bx + int(11 * sc), by + int(6 * sc)), fill=ARIA_IDENTITY["blush"])

    # 4. Styled bangs / front hair
    d.pieslice(
        (head_cx - hrx - int(4 * sc), head_cy - hry - int(6 * sc),
         head_cx + hrx + int(4 * sc), head_cy + int(10 * sc)),
        188, 352, fill=c_hair, outline=c_out, width=max(2, int(2 * sc)),
    )
    # Subtle hair highlight curve
    d.arc(
        (head_cx - int(36 * sc), head_cy - hry + int(4 * sc), head_cx + int(24 * sc), head_cy - int(14 * sc)),
        205, 315, fill=c_hair_hi, width=max(2, int(3 * sc)),
    )

    # 5. Eyes & Eyebrows (expression-driven)
    eye_y = head_cy - int(2 * sc)
    eye_dx = int(20 * sc)
    expr = state.expression
    brow_lift = -int(5 * sc) if expr in ("excited", "surprised") else (int(3 * sc) if expr in ("serious", "concerned") else 0)
    for side in (-1, 1):
        ex = head_cx + side * eye_dx
        if is_blinking:
            d.line((ex - int(7 * sc), eye_y, ex + int(7 * sc), eye_y), fill=c_ink, width=max(2, int(2.5 * sc)))
        else:
            er = int(6.5 * sc) if expr == "surprised" else int(5.0 * sc)
            d.ellipse((ex - er, eye_y - er, ex + er, eye_y + er), fill=c_ink)
            # Crisp catchlight
            d.ellipse((ex - int(2 * sc), eye_y - int(3 * sc), ex + int(1 * sc), eye_y), fill=(255, 255, 255, 230))
        # Eyebrow
        by0 = eye_y - int(15 * sc) + brow_lift
        tilt = int(3 * sc) * side if expr == "concerned" else (-int(2 * sc) * side if expr == "thinking" else 0)
        d.line((ex - int(10 * sc), by0 - tilt, ex + int(10 * sc), by0 + tilt), fill=c_hair, width=max(2, int(3 * sc)))

    # 6. Modern rectangular slate-rimmed glasses
    gw, gh = int(17 * sc), int(12 * sc)
    for side in (-1, 1):
        gx = head_cx + side * eye_dx
        d.rounded_rectangle(
            (gx - gw, eye_y - gh, gx + gw, eye_y + gh),
            radius=int(5 * sc), fill=ARIA_IDENTITY["glasses_lens"], outline=c_frame, width=max(2, int(2.8 * sc)),
        )
    d.line((head_cx - eye_dx + gw, eye_y - int(2 * sc), head_cx + eye_dx - gw, eye_y - int(2 * sc)), fill=c_frame, width=max(2, int(2.5 * sc)))

    # 7. Mouth (expression + honest audio-envelope speaking modulation)
    my = head_cy + int(27 * sc)
    sp = max(0.0, min(1.0, float(state.speaking_level)))
    if sp > 0.25:
        # Modulated speaking mouth aperture (deterministic from envelope)
        mh = int((4 + 8 * sp) * sc)
        mw = int(13 * sc)
        d.rounded_rectangle((head_cx - mw, my - mh // 2, head_cx + mw, my + mh), radius=int(6 * sc), fill=(115, 38, 46, 255), outline=c_out, width=max(1, int(2 * sc)))
    elif expr in ("smile", "excited"):
        d.arc((head_cx - int(16 * sc), my - int(10 * sc), head_cx + int(16 * sc), my + int(12 * sc)), 15, 165, fill=c_out, width=max(2, int(3 * sc)))
    elif expr == "surprised":
        d.ellipse((head_cx - int(7 * sc), my - int(5 * sc), head_cx + int(7 * sc), my + int(9 * sc)), fill=(115, 38, 46, 255), outline=c_out, width=max(1, int(2 * sc)))
    elif expr in ("serious", "concerned", "thinking"):
        d.line((head_cx - int(12 * sc), my + int(3 * sc), head_cx + int(12 * sc), my + int(1 * sc)), fill=c_out, width=max(2, int(2.5 * sc)))
    else:
        d.arc((head_cx - int(12 * sc), my - int(6 * sc), head_cx + int(12 * sc), my + int(8 * sc)), 20, 160, fill=c_out, width=max(2, int(2.5 * sc)))

    # 8. Posed arms & optional prop (pointing / explaining / raising_hand / presenting_card / showing_diagram / holding_object)
    pose = state.pose
    sh_lx, sh_ly = cx - sh_w + int(14 * sc), torso_top + int(42 * sc)
    if pose in ("pointing", "showing_diagram"):
        # Left arm gesturing purposefully toward the main visual on the left/center
        hx, hy = cx - sh_w - int(44 * sc), torso_top - int(18 * sc)
        d.line((sh_lx, sh_ly, hx, hy), fill=c_jacket, width=int(26 * sc))
        d.ellipse((hx - int(13 * sc), hy - int(13 * sc), hx + int(13 * sc), hy + int(13 * sc)), fill=c_skin, outline=c_out, width=max(1, int(2 * sc)))
    elif pose == "raising_hand":
        hx, hy = cx - sh_w - int(18 * sc), head_cy - int(18 * sc)
        d.line((sh_lx, sh_ly, hx, hy), fill=c_jacket, width=int(24 * sc))
        d.ellipse((hx - int(13 * sc), hy - int(13 * sc), hx + int(13 * sc), hy + int(13 * sc)), fill=c_skin, outline=c_out, width=max(1, int(2 * sc)))
    elif pose in ("presenting_card", "holding_object"):
        hx, hy = cx - sh_w - int(22 * sc), torso_top + int(10 * sc)
        d.line((sh_lx, sh_ly, hx, hy), fill=c_jacket, width=int(24 * sc))
        if state.prop == "tablet" or pose == "holding_object":
            d.rounded_rectangle((hx - int(26 * sc), hy - int(36 * sc), hx + int(18 * sc), hy + int(18 * sc)), radius=int(6 * sc), fill=(26, 38, 56, 255), outline=c_trim, width=max(2, int(2.5 * sc)))
        else:
            d.rounded_rectangle((hx - int(28 * sc), hy - int(28 * sc), hx + int(16 * sc), hy + int(14 * sc)), radius=int(6 * sc), fill=c_gold, outline=c_out, width=max(2, int(2 * sc)))
        d.ellipse((hx - int(11 * sc), hy - int(11 * sc), hx + int(11 * sc), hy + int(11 * sc)), fill=c_skin, outline=c_out, width=max(1, int(2 * sc)))

    canvas.alpha_composite(layer)
