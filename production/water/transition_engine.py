"""TerraMind Narrative-Driven Transition Engine (CPU-Only Pillow).

Replaces blind round-robin transition cycling with semantic, cause-driven transition
selection based on the visual, spatial, and narrative relationship between consecutive
shots — plus distinct, smooth, GPU-free Pillow pixel implementations for:
  - zoom_through / camera_push_through
  - match_cut (geometric focal anchor lock)
  - mask_reveal (diagonal/geometric veil with glowing cyan-purple edge)
  - morph_dissolve (convergent geometric morph + dissolve, never plain blend alone)
  - object_based_transition (expanding hexagonal focal aperture carry-over)
  - whip_pan (directional motion blur + cyan streak)
  - wipe_left / wipe_up (dual-accent precision wipe)
  - dip_to_dark / dip_cut (deep dark navy dip)
  - slide_pan / iris_zoom / dissolve
"""
from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from production.water.motion_primitives import (
    clamp01,
    ease_in_out_cubic,
    ease_in_out_quart,
    ease_out_expo,
    ease_power3_in,
)

SUPPORTED_TRANSITIONS: frozenset[str] = frozenset({
    "fade_in",
    "zoom_through",
    "camera_push_through",
    "match_cut",
    "mask_reveal",
    "whip_pan",
    "wipe_left",
    "wipe_up",
    "morph_dissolve",
    "dip_to_dark",
    "dip_cut",
    "object_based_transition",
    "slide_pan",
    "iris_zoom",
    "dissolve",
})

_FALLBACK_VARIETY_ORDER: tuple[str, ...] = (
    "zoom_through",
    "match_cut",
    "mask_reveal",
    "whip_pan",
    "morph_dissolve",
    "wipe_left",
    "object_based_transition",
    "dip_to_dark",
    "wipe_up",
)


def _hex_rgb(code: str) -> tuple[int, int, int]:
    s = str(code or "#22D3EE").lstrip("#")
    if len(s) != 6:
        return (34, 211, 238)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _normalize_transition_name(raw: str | None) -> str:
    clean = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "dip_to_black": "dip_to_dark",
        "dip": "dip_to_dark",
        "morph": "morph_dissolve",
        "zoom": "zoom_through",
        "zoom_in": "zoom_through",
        "wipe": "wipe_left",
        "mask": "mask_reveal",
        "match": "match_cut",
        "object_transition": "object_based_transition",
        "object_cut": "object_based_transition",
        "whip": "whip_pan",
        "cross_dissolve": "dissolve",
        "fade": "dissolve",
    }
    clean = aliases.get(clean, clean)
    return clean if clean in SUPPORTED_TRANSITIONS else ""


def select_narrative_transition(
    prev_shot: dict[str, Any] | None,
    cur_shot: dict[str, Any],
    *,
    scene_transition_hint: str = "",
    is_scene_boundary: bool = False,
    prev_transition: str = "",
) -> tuple[str, str]:
    """Select `(transition_name, narrative_reason)` from the relationship of two consecutive shots."""
    if prev_shot is None:
        return ("fade_in", "opening_establish")

    prev_tr = _normalize_transition_name(prev_transition)
    candidates: list[tuple[str, str]] = []

    # 1. Explicit CreativeDirector scene-boundary directive gets highest priority
    if is_scene_boundary:
        hint = _normalize_transition_name(scene_transition_hint)
        if hint and hint != "fade_in":
            candidates.append((hint, "creative_director_scene_cue"))

    prev_fr = str((prev_shot.get("camera") or {}).get("framing") or "")
    cur_fr = str((cur_shot.get("camera") or {}).get("framing") or "")
    prev_obj = str(prev_shot.get("focal_object") or "")
    cur_obj = str(cur_shot.get("focal_object") or "")
    cur_arch = str(cur_shot.get("archetype") or "")
    cur_purpose = str(cur_shot.get("narrative_purpose") or "")
    cur_narr = str(cur_shot.get("narration_segment") or "").lower()
    cur_cam = str((cur_shot.get("camera") or {}).get("mode") or "")

    # 2. Macro -> Micro scale dive
    if prev_fr in ("wide_env", "aerial", "medium_char") and cur_fr in ("micro_macro", "close_prop", "cutaway"):
        candidates.append(("zoom_through", "scale_dive_macro_to_micro"))

    # 3. Micro -> Macro scale expansion / focal carry-over
    if prev_fr in ("micro_macro", "close_prop", "cutaway") and cur_fr in ("aerial", "wide_env"):
        candidates.append(("object_based_transition", "scale_expansion_object_carry"))

    # 4. Contrast / comparison narrative
    if cur_arch in ("split_versus_compare", "balance_fulcrum_scale", "dual_elevation_terrain") or any(
        k in cur_narr for k in ("unlike", "versus", "whereas", "instead", "contrast", "compare", "while", "however", "but")
    ):
        candidates.append(("wipe_left", "narrative_contrast_comparison"))

    # 5. Internal layer / hidden mechanism unveiling
    if cur_arch in ("subsurface_strata_dive", "sequential_layer_assembly", "cutaway_dome_interior", "floating_callout_anatomy") or any(
        k in cur_narr for k in ("inside", "beneath", "underneath", "layer", "hidden", "reveal", "secret", "core", "within")
    ):
        candidates.append(("mask_reveal", "layered_mechanism_unveil"))

    # 6. Structural visual parallel / shared object from new angle
    if (prev_obj and cur_obj and prev_obj == cur_obj) or any(
        k in cur_narr for k in ("same", "similar", "just like", "mirror", "connect", "pattern", "link")
    ):
        candidates.append(("match_cut", "structural_visual_match"))

    # 7. Continuous physical transformation / process step
    if any(k in cur_narr for k in ("transform", "become", "turns into", "convert", "evolve", "react", "change", "shift", "flow", "grow")):
        candidates.append(("morph_dissolve", "continuous_process_transformation"))

    # 8. Major act / time / closing shift
    if cur_purpose in ("resolution", "closing_image") or any(
        k in cur_narr for k in ("century", "million years", "billion", "eventually", "finally", "today", "future", "next time")
    ):
        candidates.append(("dip_to_dark", "narrative_act_or_era_shift"))

    # 9. Rapid spatial / directional shift
    if cur_cam in ("pan_right", "pan_left", "whip_pan_cam") or prev_fr != cur_fr:
        candidates.append(("whip_pan", "spatial_perspective_shift"))

    # Pick first candidate that does not repeat the immediately preceding transition
    for tr, reason in candidates:
        if tr != prev_tr:
            return (tr, reason)

    if candidates:
        # Avoid back-to-back repetition by selecting a semantically fresh neighbor
        for alt in _FALLBACK_VARIETY_ORDER:
            if alt != prev_tr:
                return (alt, f"{candidates[0][1]}_varied")

    for alt in _FALLBACK_VARIETY_ORDER:
        if alt != prev_tr:
            return (alt, "narrative_flow_progression")
    return ("match_cut", "narrative_flow_progression")


def render_transition_frame(
    prev_im: Image.Image,
    cur_im: Image.Image,
    alpha: float,
    kind: str,
    *,
    accent_hex: str = "#22D3EE",
    purple_hex: str = "#9D7BFF",
    gold_hex: str = "#F5B942",
    dark_hex: str = "#070E20",
) -> Image.Image:
    """Render one smooth transition frame at progress `alpha in [0, 1]` (100% CPU Pillow)."""
    a = clamp01(alpha)
    u = ease_in_out_quart(a)
    W, H = cur_im.size
    clean_kind = _normalize_transition_name(kind) or "dissolve"
    c_cyan = _hex_rgb(accent_hex)
    c_purple = _hex_rgb(purple_hex)
    c_gold = _hex_rgb(gold_hex)
    c_dark = _hex_rgb(dark_hex)

    if clean_kind == "wipe_left":
        split = int(round(W * u))
        out = prev_im.copy()
        if split > 0:
            out.paste(cur_im.crop((0, 0, split, H)), (0, 0))
            d = ImageDraw.Draw(out)
            d.line((split, 0, split, H), fill=c_purple, width=8)
            d.line((split, 0, split, H), fill=c_cyan, width=3)
        return out

    if clean_kind == "wipe_up":
        split = int(round(H * (1.0 - u)))
        out = prev_im.copy()
        if split < H:
            out.paste(cur_im.crop((0, split, W, H)), (0, split))
            d = ImageDraw.Draw(out)
            d.line((0, split, W, split), fill=c_purple, width=8)
            d.line((0, split, W, split), fill=c_cyan, width=3)
        return out

    if clean_kind == "slide_pan":
        dx = int(round(W * u))
        out = Image.new("RGB", (W, H), c_dark)
        out.paste(prev_im, (-dx, 0))
        out.paste(cur_im, (W - dx, 0))
        return out

    if clean_kind == "whip_pan":
        dx = int(round(W * ease_out_expo(a)))
        out = Image.new("RGB", (W, H), c_dark)
        out.paste(prev_im, (-dx, 0))
        out.paste(cur_im, (W - dx, 0))
        blur_r = 6.5 * math.sin(math.pi * a)
        if blur_r > 0.8:
            out = out.filter(ImageFilter.GaussianBlur(radius=blur_r))
        # Crisp subtle cyan kinetic streak across seam
        seam_x = W - dx
        if 4 < seam_x < W - 4:
            d = ImageDraw.Draw(out)
            d.line((seam_x, 0, seam_x, H), fill=c_cyan, width=3)
        return out

    if clean_kind == "dip_to_dark":
        # Sleek cinematic dip into TerraMind Dark Navy with luminous cyan horizon pulse
        # (never crushes to solid black so blackdetect & depth continuity stay clean)
        dark_bg = Image.new("RGB", (W, H), c_dark)
        if a < 0.5:
            fac = ease_in_out_cubic(a / 0.5)
            out = Image.blend(prev_im, dark_bg, fac * 0.56)
        else:
            fac = ease_in_out_cubic((a - 0.5) / 0.5)
            out = Image.blend(dark_bg, cur_im, 0.44 + 0.56 * fac)
        pulse = math.sin(math.pi * a)
        if pulse > 0.15:
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            od = ImageDraw.Draw(ov)
            half_w = int(W * 0.44 * pulse)
            cy = int(H * 0.46)
            od.line((W // 2 - half_w, cy, W // 2 + half_w, cy), fill=(*c_cyan, int(190 * pulse)), width=4)
            od.line((W // 2 - int(half_w * 0.6), cy + 5, W // 2 + int(half_w * 0.6), cy + 5), fill=(*c_purple, int(145 * pulse)), width=2)
            out = Image.alpha_composite(out.convert("RGBA"), ov).convert("RGB")
        return out

    if clean_kind == "dip_cut":
        dark_bg = Image.new("RGB", (W, H), c_dark)
        if a < 0.5:
            return Image.blend(prev_im, dark_bg, 0.60 * (a / 0.5))
        return Image.blend(dark_bg, cur_im, 0.40 + 0.60 * ((a - 0.5) / 0.5))

    if clean_kind == "iris_zoom":
        mask = Image.new("L", (W, H), 0)
        md = ImageDraw.Draw(mask)
        rad = int(math.hypot(W, H) * 0.56 * u)
        md.ellipse((W // 2 - rad, H // 2 - rad, W // 2 + rad, H // 2 + rad), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=12))
        return Image.composite(cur_im, prev_im, mask)

    if clean_kind == "mask_reveal":
        # Diagonal geometric curtain reveal with glowing Cyan -> Purple precision beam
        slant = int(W * 0.28)
        lead_x = int(round((W + slant) * u))
        mask = Image.new("L", (W, H), 0)
        md = ImageDraw.Draw(mask)
        poly = [(0, 0), (lead_x, 0), (lead_x - slant, H), (0, H)]
        md.polygon(poly, fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=4))
        out = Image.composite(cur_im, prev_im, mask)
        d = ImageDraw.Draw(out)
        d.line([(lead_x, 0), (lead_x - slant, H)], fill=c_purple, width=8)
        d.line([(lead_x, 0), (lead_x - slant, H)], fill=c_cyan, width=3)
        return out

    if clean_kind == "object_based_transition":
        # Expanding geometric hexagonal aperture centered on focal canvas (360, 540)
        cx, cy = W // 2, int(H * 0.44)
        max_r = math.hypot(W, H) * 0.64
        rad = max(2.0, max_r * u)
        pts = [
            (cx + rad * math.cos(math.radians(60 * i - 30)), cy + rad * math.sin(math.radians(60 * i - 30)))
            for i in range(6)
        ]
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).polygon(pts, fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=6))
        out = Image.composite(cur_im, prev_im, mask)
        if 0.06 < a < 0.94:
            d = ImageDraw.Draw(out)
            d.polygon(pts, outline=c_cyan, width=4)
            inner_r = max(1.0, rad * 0.96)
            inner_pts = [
                (cx + inner_r * math.cos(math.radians(60 * i - 30)), cy + inner_r * math.sin(math.radians(60 * i - 30)))
                for i in range(6)
            ]
            d.polygon(inner_pts, outline=c_purple, width=2)
        return out

    if clean_kind == "match_cut":
        # Geometric focal lock: outgoing pulls subtly while incoming snaps to matching scale,
        # linked by a precision cyan/gold alignment reticle pulsing cleanly at midpoint.
        cx, cy = W // 2, int(H * 0.44)
        z_out = 1.0 + 0.10 * ease_in_out_cubic(a)
        z_in = 1.10 - 0.10 * ease_out_expo(a)

        cw1, ch1 = max(1, int(W / z_out)), max(1, int(H / z_out))
        x1, y1 = max(0, (W - cw1) // 2), max(0, min(H - ch1, cy - ch1 // 2))
        prev_scaled = prev_im.crop((x1, y1, x1 + cw1, y1 + ch1)).resize((W, H), Image.Resampling.BILINEAR)

        cw2, ch2 = max(1, int(W / z_in)), max(1, int(H / z_in))
        x2, y2 = max(0, (W - cw2) // 2), max(0, min(H - ch2, cy - ch2 // 2))
        cur_scaled = cur_im.crop((x2, y2, x2 + cw2, y2 + ch2)).resize((W, H), Image.Resampling.BILINEAR)

        out = Image.blend(prev_scaled, cur_scaled, u)
        pulse = math.sin(math.pi * a)
        if pulse > 0.12:
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            od = ImageDraw.Draw(ov)
            r_ring = int(95 + 115 * (1.0 - pulse))
            al = int(205 * pulse)
            od.ellipse((cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring), outline=(*c_cyan, al), width=3)
            r_in = max(24, int(r_ring * 0.72))
            od.ellipse((cx - r_in, cy - r_in, cx + r_in, cy + r_in), outline=(*c_gold, int(al * 0.85)), width=2)
            out = Image.alpha_composite(out.convert("RGBA"), ov).convert("RGB")
        return out

    if clean_kind == "morph_dissolve":
        # Convergent scale morph + radial harmonic energy bridge (distinct from plain cross-dissolve)
        cx, cy = W // 2, int(H * 0.44)
        z_out = 1.0 + 0.14 * (u ** 1.4)
        z_in = 1.14 - 0.14 * ease_out_expo(a)

        cw1, ch1 = max(1, int(W / z_out)), max(1, int(H / z_out))
        prev_m = prev_im.crop(((W - cw1) // 2, (H - ch1) // 2, (W + cw1) // 2, (H + ch1) // 2)).resize((W, H), Image.Resampling.BILINEAR)
        cw2, ch2 = max(1, int(W / z_in)), max(1, int(H / z_in))
        cur_m = cur_im.crop(((W - cw2) // 2, (H - ch2) // 2, (W + cw2) // 2, (H + ch2) // 2)).resize((W, H), Image.Resampling.BILINEAR)

        # Radial soft spatial wave mask so morph spreads outward from focal center
        mask = Image.new("L", (W, H), 0)
        md = ImageDraw.Draw(mask)
        rad = int(math.hypot(W, H) * 0.65 * u)
        md.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=38))
        out = Image.composite(cur_m, prev_m, mask)
        out = Image.blend(out, Image.blend(prev_m, cur_m, u), 0.35)
        pulse = math.sin(math.pi * a)
        if pulse > 0.18:
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            od = ImageDraw.Draw(ov)
            wr = max(20, int(rad * 0.88))
            od.ellipse((cx - wr, cy - wr, cx + wr, cy + wr), outline=(*c_purple, int(140 * pulse)), width=4)
            out = Image.alpha_composite(out.convert("RGBA"), ov).convert("RGB")
        return out

    if clean_kind in ("camera_push_through", "zoom_through"):
        z_out = 1.0 + (0.36 if clean_kind == "zoom_through" else 0.18) * ease_power3_in(a)
        cw, ch = max(1, int(W / z_out)), max(1, int(H / z_out))
        x0, y0 = (W - cw) // 2, (H - ch) // 2
        zoomed_prev = prev_im.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.Resampling.BILINEAR)
        # Incoming frame subtly settles from slight push into 1.00
        z_in = 1.0 + 0.10 * (1.0 - ease_out_expo(a))
        cw2, ch2 = max(1, int(W / z_in)), max(1, int(H / z_in))
        x2, y2 = (W - cw2) // 2, (H - ch2) // 2
        settled_cur = cur_im.crop((x2, y2, x2 + cw2, y2 + ch2)).resize((W, H), Image.Resampling.BILINEAR)
        return Image.blend(zoomed_prev, settled_cur, u)

    return Image.blend(prev_im, cur_im, u)
