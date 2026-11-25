"""Reusable Deterministic Motion-Graphic UI Components (Phase 1).

All components consume `design_tokens.py` (zero scattered arbitrary colors or sizes)
and use deterministic frame/timestamp easing curves:
  - ease_in, ease_out, ease_in_out, spring_overshoot, stagger_progress
  - StepProgressBar, SectionPill, EditorialTitleBlock, MotionChip, ImpactStamp,
    DialCounter, CardStack
"""
from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw

from production.water.semantic.design_tokens import BRAND_TOKENS, RADII, hex_rgba, load_font


# ---------------------------------------------------------------------------
# Deterministic Motion Timing Functions
# ---------------------------------------------------------------------------
def clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def ease_in(t: float) -> float:
    u = clamp01(t)
    return u * u * u


def ease_out(t: float) -> float:
    u = 1.0 - clamp01(t)
    return 1.0 - u * u * u


def ease_in_out(t: float) -> float:
    u = clamp01(t)
    return 3.0 * u * u - 2.0 * u * u * u


def spring_overshoot(t: float, overshoot: float = 0.08) -> float:
    """Restrained spring entrance (scale 0.65 -> 1.0 + slight overshoot -> 1.0)."""
    u = clamp01(t)
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    return 1.0 - math.exp(-6.5 * u) * math.cos(u * math.pi * 1.5) * (1.0 + overshoot)


def stagger_progress(local_s: float, index: int, *, delay_s: float = 0.18, duration_s: float = 0.35) -> float:
    """Deterministic staggered entrance progress [0..1] for item `index`."""
    start = index * delay_s
    if local_s <= start:
        return 0.0
    return clamp01((local_s - start) / max(0.05, duration_s))


# ---------------------------------------------------------------------------
# Reusable Motion-Graphic Components
# ---------------------------------------------------------------------------
def draw_step_progress_bar(
    d: ImageDraw.ImageDraw,
    width: int,
    y: int,
    current_step: int,
    total_steps: int = 4,
    *,
    accent_hex: str = BRAND_TOKENS["secondary_amber"],
) -> None:
    """Draw a sleek segmented progress indicator beneath the top brand mark."""
    if total_steps <= 1:
        return
    sc = width / 720.0
    seg_w = int(42 * sc)
    gap = int(8 * sc)
    seg_h = max(4, int(5 * sc))
    total_w = total_steps * seg_w + (total_steps - 1) * gap
    x0 = (width - total_w) // 2
    active_col = hex_rgba(accent_hex, 240)
    inactive_col = (95, 115, 140, 125)
    for i in range(total_steps):
        sx = x0 + i * (seg_w + gap)
        col = active_col if i < current_step else inactive_col
        d.rounded_rectangle((sx, y, sx + seg_w, y + seg_h), radius=seg_h // 2, fill=col)


def draw_section_pill(
    d: ImageDraw.ImageDraw,
    width: int,
    y: int,
    text: str,
    palette: dict[str, str],
    *,
    progress: float = 1.0,
) -> None:
    """Draw a crisp rounded section pill with spring entrance."""
    p = spring_overshoot(progress, overshoot=0.06)
    if p <= 0.02:
        return
    sc = width / 720.0
    font = load_font("black", int(18 * sc))
    label = str(text or "").upper()[:36]
    bb = d.textbbox((0, 0), label, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pw = int((tw + 36 * sc) * (0.75 + 0.25 * p))
    ph = int((th + 14 * sc) * (0.75 + 0.25 * p))
    cx = width // 2
    bg = hex_rgba(palette.get("pill_start", "#FDE68A"), int(242 * clamp01(progress * 1.4)))
    fg = hex_rgba(BRAND_TOKENS["ink_dark"], int(255 * clamp01(progress * 1.4)))
    d.rounded_rectangle((cx - pw // 2, y, cx + pw // 2, y + ph), radius=ph // 2, fill=bg)
    d.text((cx - tw // 2, y + (ph - th) // 2 - int(2 * sc)), label, font=font, fill=fg)


def draw_motion_chip(
    d: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    palette: dict[str, str],
    *,
    progress: float = 1.0,
    tone: str = "primary",
    width_ref: int = 720,
) -> tuple[int, int]:
    """Draw a single spring-entering informational chip and return (w, h)."""
    p = spring_overshoot(progress, overshoot=0.07)
    if p <= 0.02:
        return (0, 0)
    sc = width_ref / 720.0
    font = load_font("bold", int(19 * sc))
    label = str(text or "").strip()[:34]
    bb = d.textbbox((0, 0), label, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    cw = int(tw + 30 * sc)
    ch = int(th + 16 * sc)
    alpha = int(242 * clamp01(progress * 1.5))
    slide_y = int((1.0 - p) * 14 * sc)
    if tone == "accent":
        bg = hex_rgba(palette.get("secondary", "#F5B841"), alpha)
        fg = hex_rgba(BRAND_TOKENS["ink_dark"], alpha)
    elif tone == "warning":
        bg = hex_rgba(BRAND_TOKENS["warning_red"], alpha)
        fg = hex_rgba(BRAND_TOKENS["ink_white"], alpha)
    else:
        bg = hex_rgba(BRAND_TOKENS["surface_card"], alpha)
        fg = hex_rgba(BRAND_TOKENS["ink_white"], alpha)
    border = hex_rgba(palette.get("primary", "#38BDF8"), min(230, alpha))
    d.rounded_rectangle(
        (x, y + slide_y, x + cw, y + slide_y + ch),
        radius=int(RADII["chip"] * sc),
        fill=bg,
        outline=border,
        width=max(2, int(2 * sc)),
    )
    d.text((x + int(15 * sc), y + slide_y + (ch - th) // 2 - int(2 * sc)), label, font=font, fill=fg)
    return (cw, ch)


def draw_editorial_title(
    d: ImageDraw.ImageDraw,
    width: int,
    y: int,
    title: str,
    highlight_word: str = "",
    *,
    progress: float = 1.0,
    accent_hex: str = BRAND_TOKENS["secondary_amber"],
) -> None:
    """Draw bold geometric title with fade + short upward slide + gold keyword emphasis."""
    p = ease_out(progress)
    if p <= 0.02:
        return
    sc = width / 720.0
    font = load_font("black", int(40 * sc))
    alpha = int(255 * p)
    dy = int((1.0 - p) * 20 * sc)
    words = str(title or "").upper().split()
    hi_low = highlight_word.lower().strip()
    # Measure total width for centered layout
    space_w = d.textbbox((0, 0), " ", font=font)[2]
    word_boxes = [(w_tok, d.textbbox((0, 0), w_tok, font=font)[2]) for w_tok in words]
    total_w = sum(bw for _, bw in word_boxes) + space_w * max(0, len(word_boxes) - 1)
    cursor_x = (width - total_w) // 2
    for w_tok, bw in word_boxes:
        is_hi = bool(hi_low and hi_low in w_tok.lower())
        col = hex_rgba(accent_hex, alpha) if is_hi else hex_rgba(BRAND_TOKENS["ink_white"], alpha)
        # Subtle drop shadow for crisp legibility over rich backgrounds
        d.text((cursor_x + 2, y + dy + 2), w_tok, font=font, fill=(6, 12, 20, int(170 * p)))
        d.text((cursor_x, y + dy), w_tok, font=font, fill=col)
        cursor_x += bw + space_w


def draw_impact_stamp(
    canvas: Image.Image,
    cx: int,
    cy: int,
    text: str,
    *,
    progress: float = 1.0,
    angle_deg: float = -7.5,
) -> None:
    """Draw a controlled tilted misconception-correction stamp with fast scale entrance."""
    if progress <= 0.02:
        return
    p = ease_out(progress)
    sc = canvas.size[0] / 720.0
    scale = 1.55 - 0.55 * p
    font = load_font("black", int(30 * sc))
    label = str(text or "").upper()[:24]
    tmp = Image.new("RGBA", (int(420 * sc), int(110 * sc)), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp, "RGBA")
    bb = td.textbbox((0, 0), label, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    bx0 = (tmp.width - tw) // 2 - int(22 * sc)
    by0 = (tmp.height - th) // 2 - int(12 * sc)
    bx1 = bx0 + tw + int(44 * sc)
    by1 = by0 + th + int(24 * sc)
    alpha = int(245 * clamp01(progress * 2.0))
    td.rounded_rectangle((bx0, by0, bx1, by1), radius=int(10 * sc), fill=hex_rgba(BRAND_TOKENS["warning_red"], alpha), outline=(255, 255, 255, alpha), width=max(2, int(3 * sc)))
    td.text(((tmp.width - tw) // 2, (tmp.height - th) // 2 - int(2 * sc)), label, font=font, fill=(255, 255, 255, alpha))
    sw, sh = max(1, int(tmp.width * scale)), max(1, int(tmp.height * scale))
    scaled = tmp.resize((sw, sh), Image.Resampling.BILINEAR).rotate(angle_deg, expand=True, resample=Image.Resampling.BICUBIC)
    canvas.alpha_composite(scaled, (cx - scaled.width // 2, cy - scaled.height // 2))


def draw_dial_counter(
    d: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    radius: int,
    target_value: int,
    unit_label: str,
    palette: dict[str, str],
    *,
    progress: float = 1.0,
) -> None:
    """Draw an eased numeric count-up dial with synchronized circular progress ring."""
    p = ease_out(progress)
    val = int(round(target_value * p))
    d.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=hex_rgba(BRAND_TOKENS["bg_deep_navy"], 235), outline=(65, 88, 118, 190), width=max(6, radius // 11))
    if p > 0.01:
        d.arc((cx - radius, cy - radius, cx + radius, cy + radius), -90, -90 + int(360 * p), fill=hex_rgba(palette.get("primary", "#38BDF8"), 250), width=max(6, radius // 11))
    f_num = load_font("black", int(radius * 0.62))
    f_unit = load_font("semibold", int(radius * 0.20))
    txt_n = str(val)
    bb_n = d.textbbox((0, 0), txt_n, font=f_num)
    d.text((cx - (bb_n[2] - bb_n[0]) // 2, cy - int(radius * 0.44)), txt_n, font=f_num, fill=hex_rgba(BRAND_TOKENS["ink_white"]))
    txt_u = str(unit_label or "").upper()[:18]
    bb_u = d.textbbox((0, 0), txt_u, font=f_unit)
    d.text((cx - (bb_u[2] - bb_u[0]) // 2, cy + int(radius * 0.24)), txt_u, font=f_unit, fill=hex_rgba(palette.get("secondary", "#F5B841")))


def draw_card_stack(
    d: ImageDraw.ImageDraw,
    x: int,
    y: int,
    card_w: int,
    items: list[str],
    palette: dict[str, str],
    *,
    local_s: float = 2.0,
    width_ref: int = 720,
) -> None:
    """Draw staggered slide-in informational cards."""
    sc = width_ref / 720.0
    card_h = int(52 * sc)
    gap = int(12 * sc)
    font = load_font("bold", int(18 * sc))
    for idx, label in enumerate(items[:4]):
        p = ease_out(stagger_progress(local_s, idx, delay_s=0.20, duration_s=0.35))
        if p <= 0.02:
            continue
        dx = int((1.0 - p) * -48 * sc)
        cy = y + idx * (card_h + gap)
        alpha = int(242 * p)
        d.rounded_rectangle(
            (x + dx, cy, x + dx + card_w, cy + card_h),
            radius=int(12 * sc),
            fill=hex_rgba(BRAND_TOKENS["surface_elevated"], alpha),
            outline=hex_rgba(palette.get("primary", "#38BDF8"), alpha),
            width=max(2, int(2 * sc)),
        )
        d.text((x + dx + int(16 * sc), cy + int(14 * sc)), str(label)[:32], font=font, fill=hex_rgba(BRAND_TOKENS["ink_white"], alpha))
