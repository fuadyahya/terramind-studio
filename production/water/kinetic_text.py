"""TerraMind Kinetic Typography Layer (CPU-Only Pillow, Clean MP4 Safe).

Provides:
  - Staggered word-by-word kinetic opening title with Cyan->Gold rule (`ease_out_expo` / `spring_overshoot`)
  - Narration-anchored animated scientific metric count-ups & concept callouts
    strictly positioned in the upper safe telemetry band (y: 92-172), never overlapping
    the opening title or lower subtitle safe box (y: 1045-1190), and strictly filtering
    all forbidden internal production labels (HOOK, PART 1..4, SCENE 01, etc.)
"""
from __future__ import annotations

import re
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from production.water.motion_primitives import (
    anticipate_and_settle,
    clamp01,
    ease_out_cubic,
    ease_out_expo,
    ease_power3_in,
    spring_overshoot,
    stagger_progress,
    timeline_segment,
)

_FORBIDDEN_TERMS: frozenset[str] = frozenset({
    "hook", "setup", "mechanism", "evidence", "implication", "resolution",
    "introduction", "part", "scene", "chapter", "field", "journal", "fig",
    "watermark", "episode", "series", "section", "outro", "intro",
})

_STOPWORDS: frozenset[str] = frozenset({
    "about", "after", "again", "also", "because", "before", "between", "could",
    "every", "first", "from", "have", "into", "just", "like", "many", "more",
    "most", "much", "never", "only", "other", "over", "really", "same", "should",
    "since", "some", "still", "such", "than", "that", "their", "them", "then",
    "there", "these", "they", "thing", "things", "this", "those", "through",
    "under", "very", "what", "when", "where", "which", "while", "with", "would",
    "your", "actually", "almost", "around", "being", "happens", "makes", "means",
})

_METRIC_RE = re.compile(
    r"(?P<num>\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*"
    r"(?P<unit>km/s|m/s|°c|°f|%|percent|km|miles|meters|metres|billion|million|thousand|years|seconds|minutes|hours|degrees|times|ghz|mhz|khz|hz|nm|gw|mw|kw|x)?(?=\s|[.,!?;:]|$)",
    re.IGNORECASE,
)


def _hex(h: str) -> tuple[int, int, int]:
    s = str(h or "#F8FAFC").lstrip("#")
    if len(s) != 6:
        return (248, 250, 252)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _rgba(h: str, a: int = 255) -> tuple[int, int, int, int]:
    r, g, b = _hex(h)
    return (r, g, b, max(0, min(255, int(a))))


def _font(size: int, *, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = (
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")
        if bold else
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def extract_kinetic_callout(narration_segment: str, *, focal_label: str = "") -> dict[str, Any] | None:
    """Extract at most ONE clean spoken metric or salient scientific term for kinetic emphasis."""
    text = " ".join(str(narration_segment or "").split()).strip()
    if not text:
        return None

    # 1. Concrete spoken numeric metric (highest educational value — enables animated count-up!)
    m = _METRIC_RE.search(text)
    if m:
        raw_num = m.group("num")
        unit = (m.group("unit") or "").strip()
        try:
            val = float(raw_num.replace(",", ""))
        except ValueError:
            val = 0.0
        if val > 0 and (unit or val >= 10.0):
            has_comma = "," in raw_num
            decimals = len(raw_num.split(".")[1]) if "." in raw_num else 0
            # Derive clean short context label from focal_label or surrounding noun
            label = str(focal_label or "").strip().upper()[:22]
            if not label or any(b in label.lower() for b in _FORBIDDEN_TERMS):
                label = "MEASURED SCALE"
            return {
                "kind": "metric",
                "target_value": val,
                "decimals": decimals,
                "has_comma": has_comma,
                "unit": unit,
                "label": label,
            }

    # 2. Salient scientific concept word spoken verbatim in this shot
    best_word = ""
    for raw in text.split():
        clean = raw.strip(".,!?;:\"'()[]{}")
        low = clean.lower()
        if (
            len(clean) >= 7
            and clean.isalpha()
            and low not in _STOPWORDS
            and low not in _FORBIDDEN_TERMS
            and len(clean) > len(best_word)
        ):
            best_word = clean
    if best_word:
        return {
            "kind": "concept",
            "term": best_word.upper()[:20],
        }
    return None


def _format_metric(val: float, decimals: int, has_comma: bool, unit: str) -> str:
    if decimals > 0:
        num_s = f"{val:,.{decimals}f}" if has_comma else f"{val:.{decimals}f}"
    else:
        num_s = f"{int(round(val)):,}" if has_comma else f"{int(round(val))}"
    if not unit:
        return num_s
    if unit in ("%", "x", "°C", "°F", "°c", "°f"):
        return f"{num_s}{unit.upper() if '°' in unit else unit}"
    return f"{num_s} {unit}"


def _layout_opening_title(
    td: ImageDraw.ImageDraw,
    topic_title: str,
    *,
    max_width: float = 608.0,
    max_lines: int = 3,
) -> tuple[ImageFont.FreeTypeFont, list[list[str]], int]:
    """Responsive opening title layout guaranteeing safe horizontal margins on 720x1280.

    Preserves 44px single/two-line hierarchy for short titles, wraps gracefully to 2 or 3
    balanced lines, and scales font size down only when needed so text never clips.
    """
    words = [w for w in str(topic_title or "").split() if w]
    if not words:
        return _font(44, bold=True), [], 44

    def _greedy_wrap(font: ImageFont.FreeTypeFont, limit: int) -> list[list[str]] | None:
        wrapped: list[list[str]] = []
        cur: list[str] = []
        for w in words:
            cand = " ".join(cur + [w])
            if not cur or td.textlength(cand, font=font) <= max_width:
                cur.append(w)
            else:
                wrapped.append(cur)
                cur = [w]
        if cur:
            wrapped.append(cur)
        if len(wrapped) <= limit and all(td.textlength(" ".join(ln), font=font) <= max_width for ln in wrapped):
            return wrapped
        return None

    def _best_two_line(font: ImageFont.FreeTypeFont) -> list[list[str]] | None:
        if len(words) < 2:
            return None
        best: tuple[float, list[list[str]]] | None = None
        for split_i in range(1, len(words)):
            l1, l2 = words[:split_i], words[split_i:]
            w1 = td.textlength(" ".join(l1), font=font)
            w2 = td.textlength(" ".join(l2), font=font)
            if w1 <= max_width and w2 <= max_width:
                imbalance = abs(w1 - w2)
                if best is None or imbalance < best[0]:
                    best = (imbalance, [l1, l2])
        return best[1] if best is not None else None

    # 1. Prefer crisp 1-line or balanced 2-line layout at standard sizes (unchanged for short titles)
    for sz in (44, 38, 34, 30, 27):
        f = _font(sz, bold=True)
        if td.textlength(" ".join(words), font=f) <= max_width:
            return f, [words], sz
        two = _best_two_line(f)
        if two is not None:
            return f, two, sz

    # 2. For long titles (e.g. 10-14 words), wrap cleanly into up to 3 lines with controlled reduction
    for sz in (30, 27, 24, 22, 20, 18):
        f = _font(sz, bold=True)
        wrapped = _greedy_wrap(f, max_lines)
        if wrapped is not None:
            return f, wrapped, sz

    # 3. Last-resort safe fallback at 18px: guarantee every line stays inside max_width
    f = _font(18, bold=True)
    wrapped = _greedy_wrap(f, max_lines + 1) or [words]
    return f, wrapped[:max_lines], 18


def render_kinetic_opening_title(
    base_rgba: Image.Image,
    topic_title: str,
    local_s: float,
    palette: dict[str, str],
) -> Image.Image:
    """Render staggered kinetic opening title (0.15s - 2.75s of Scene 1) with Cyan->Gold rule."""
    if not topic_title or not (0.15 <= local_s <= 2.75):
        return base_rgba

    if local_s < 0.85:
        enter_t = clamp01((local_s - 0.15) / 0.70)
        exit_alpha = 1.0
        exit_lift = 0.0
    elif local_s > 2.35:
        enter_t = 1.0
        u_ex = ease_power3_in((local_s - 2.35) / 0.40)
        exit_alpha = 1.0 - u_ex
        exit_lift = -14.0 * u_ex
    else:
        enter_t = 1.0
        exit_alpha = 1.0
        exit_lift = 0.0

    if exit_alpha <= 0.03:
        return base_rgba

    ov = Image.new("RGBA", base_rgba.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(ov)

    # Responsive layout with guaranteed safe horizontal margins (never clips at 720px)
    safe_margin_w = max(320.0, float(base_rgba.size[0]) - 112.0)
    t_font, lines, chosen_sz = _layout_opening_title(td, topic_title, max_width=safe_margin_w, max_lines=3)
    if not lines:
        return base_rgba

    cyan = palette.get("primary", "#22D3EE")
    gold = palette.get("gold") or palette.get("secondary", "#F5B942")
    ink = palette.get("ink", "#F8FAFC")

    total_words = max(1, sum(len(ln) for ln in lines))
    if len(lines) <= 1:
        line_step = 52
        base_y = 108.0 + exit_lift
    elif len(lines) == 2:
        line_step = max(36, int(round(chosen_sz * 1.24)))
        base_y = 104.0 + exit_lift
    else:
        line_step = max(30, int(round(chosen_sz * 1.22)))
        base_y = 86.0 + exit_lift
    word_idx = 0

    for li, ln_words in enumerate(lines):
        line_str = " ".join(ln_words)
        lw = td.textlength(line_str, font=t_font)
        cx = (720.0 - lw) / 2.0
        for wi, w in enumerate(ln_words):
            tok = w if wi == len(ln_words) - 1 else (w + " ")
            wu = ease_out_expo(stagger_progress(enter_t, word_idx, total_words, overlap=0.62))
            al = int(250 * clamp01(wu * exit_alpha))
            dy = (1.0 - wu) * 18.0
            if al > 6:
                wy = int(round(base_y + li * line_step + dy))
                td.text((cx + 2, wy + 3), tok, font=t_font, fill=(3, 8, 18, int(al * 0.80)))
                # Subtle gold highlight on final emphatic word if question/short title
                col = gold if (word_idx == total_words - 1 and total_words >= 3) else ink
                td.text((cx, wy), tok, font=t_font, fill=_rgba(col, al))
            cx += td.textlength(tok, font=t_font)
            word_idx += 1

    # Expanding dual-tone Cyan -> Gold precision kinetic bar
    bar_u = clamp01(spring_overshoot(timeline_segment(enter_t, 0.25, 0.75)))
    bar_al = int(242 * clamp01(bar_u * exit_alpha))
    if bar_al > 8:
        half_w = int(round(66 * bar_u))
        ry = int(round(base_y + len(lines) * line_step + 10))
        td.rectangle((360 - half_w, ry, 360, ry + 4), fill=_rgba(cyan, bar_al))
        td.rectangle((360, ry, 360 + half_w, ry + 4), fill=_rgba(gold, bar_al))

    return Image.alpha_composite(base_rgba, ov)


def render_kinetic_shot_callout(
    base_rgba: Image.Image,
    shot: dict[str, Any] | None,
    shot_t: float,
    palette: dict[str, str],
    *,
    suppress_opening: bool = False,
) -> Image.Image:
    """Render a clean animated metric count-up or concept emphasis pill in upper safe zone."""
    if suppress_opening or not isinstance(shot, dict):
        return base_rgba

    callout = shot.get("kinetic_callout")
    if callout is None:
        focal = str(shot.get("focal_object") or "").replace("_", " ")
        callout = extract_kinetic_callout(str(shot.get("narration_segment") or ""), focal_label=focal)
    if not isinstance(callout, dict):
        return base_rgba

    t = clamp01(shot_t)
    if t < 0.08 or t > 0.96:
        return base_rgba

    # Smooth anticipation arrival -> hold -> crisp fade out
    if t < 0.30:
        u_in = anticipate_and_settle((t - 0.08) / 0.22, pullback=0.05)
        alpha = clamp01((t - 0.08) / 0.16)
        slide_y = (1.0 - clamp01(u_in)) * 14.0
    elif t > 0.84:
        alpha = 1.0 - ease_power3_in((t - 0.84) / 0.12)
        slide_y = -6.0 * (1.0 - alpha)
    else:
        alpha = 1.0
        slide_y = 0.0

    al_i = int(238 * clamp01(alpha))
    if al_i < 10:
        return base_rgba

    ov = Image.new("RGBA", base_rgba.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    bg_top = palette.get("bg_top", "#070E20")
    cyan = palette.get("primary", "#22D3EE")
    purple = palette.get("purple") or palette.get("accent", "#9D7BFF")
    gold = palette.get("gold") or palette.get("secondary", "#F5B942")
    ink = palette.get("ink", "#F8FAFC")

    if callout.get("kind") == "metric":
        count_u = 1.0 if t >= 0.46 else ease_out_cubic(timeline_segment(t, 0.10, 0.36))
        cur_val = float(callout.get("target_value") or 0.0) * count_u
        val_txt = _format_metric(
            cur_val,
            int(callout.get("decimals") or 0),
            bool(callout.get("has_comma")),
            str(callout.get("unit") or ""),
        )
        lbl_txt = str(callout.get("label") or "")
        f_val = _font(27, bold=True)
        f_lbl = _font(12, bold=True)
        vw = d.textlength(val_txt, font=f_val)
        lw = d.textlength(lbl_txt, font=f_lbl)
        pw = int(max(vw, lw) + 48)
        ph = 60
        x0 = max(24, 684 - pw)
        y0 = int(round(92 + slide_y))
        d.rounded_rectangle((x0, y0, x0 + pw, y0 + ph), radius=14,
                            fill=_rgba(bg_top, int(al_i * 0.86)),
                            outline=_rgba(cyan, int(al_i * 0.90)), width=2)
        d.rectangle((x0 + 12, y0 + 10, x0 + 16, y0 + ph - 10), fill=_rgba(gold, al_i))
        d.text((x0 + 24, y0 + 8), val_txt, font=f_val, fill=_rgba(gold, al_i))
        d.text((x0 + 24, y0 + 40), lbl_txt, font=f_lbl, fill=_rgba(ink, int(al_i * 0.82)))
    else:
        term = str(callout.get("term") or "").strip()
        if not term:
            return base_rgba
        f_term = _font(17, bold=True)
        tw = d.textlength(term, font=f_term)
        pw = int(tw + 38)
        ph = 34
        x0 = 684 - pw
        y0 = int(round(98 + slide_y))
        d.rounded_rectangle((x0, y0, x0 + pw, y0 + ph), radius=17,
                            fill=_rgba(bg_top, int(al_i * 0.82)),
                            outline=_rgba(purple, int(al_i * 0.88)), width=2)
        d.ellipse((x0 + 12, y0 + 12, x0 + 21, y0 + 21), fill=_rgba(cyan, al_i))
        d.text((x0 + 28, y0 + 7), term, font=f_term, fill=_rgba(ink, al_i))

    return Image.alpha_composite(base_rgba, ov)
