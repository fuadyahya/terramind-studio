"""TerraMind Camera Choreography, Continuity & Vector Transform Engine (CPU-Only).

Provides:
  - Purposeful camera move presets with non-linear easing from `motion_primitives`
  - Natural-language parsing of CreativeDirector camera instructions
  - Shot-to-shot camera continuity (preserving visual momentum across cuts)
  - Multi-plane parallax viewport sampling for 900x1600 world backdrops
  - `CameraVectorDraw`: zero-blur vector-space coordinate transform proxy for
    Pillow `ImageDraw`, eliminating blurry `BILINEAR` upscaling on focal diagrams
"""
from __future__ import annotations

import math
from typing import Any

from PIL import Image, ImageDraw

from production.water.motion_primitives import (
    clamp01,
    lerp,
    resolve_easing,
    select_easing_for_purpose,
)

# (zoom_start, zoom_end, pan_x_start, pan_x_end, pan_y_start, pan_y_end, default_easing)
CAMERA_PRESETS: dict[str, tuple[float, float, float, float, float, float, str]] = {
    "push_in":          (1.00, 1.15,  0.00,  0.00,  0.00, -0.015, "ease_out_cubic"),
    "pull_out":         (1.18, 1.00,  0.00,  0.00, -0.01,  0.015, "ease_in_out_quart"),
    "pull_back":        (1.18, 1.00,  0.00,  0.00, -0.01,  0.015, "ease_in_out_quart"),
    "pan_right":        (1.07, 1.12, -0.055, 0.055, 0.00,  0.00,  "ease_in_out_quart"),
    "pan_left":         (1.07, 1.12,  0.055,-0.055, 0.00,  0.00,  "ease_in_out_quart"),
    "tilt_down":        (1.06, 1.13,  0.00,  0.00, -0.045, 0.050, "ease_in_out_cubic"),
    "pan_down":         (1.06, 1.13,  0.00,  0.00, -0.045, 0.050, "ease_in_out_cubic"),
    "tilt_up":          (1.06, 1.13,  0.00,  0.00,  0.045,-0.045, "ease_in_out_cubic"),
    "zoom_detail":      (1.02, 1.20,  0.01, -0.01,  0.00, -0.01,  "ease_out_expo"),
    "track_focus":      (1.05, 1.15, -0.035, 0.040,-0.012, 0.012, "ease_out_cubic"),
    "zoom_through_cam": (1.00, 1.24,  0.00,  0.00,  0.00, -0.01,  "ease_out_expo"),
    "whip_pan_cam":     (1.08, 1.11, -0.070, 0.070, 0.00,  0.00,  "ease_out_expo"),
    "depth_drift":      (1.03, 1.11, -0.025, 0.025, 0.015,-0.015, "ease_in_out_quart"),
    "follow_target":    (1.06, 1.17, -0.050, 0.055,-0.020, 0.020, "ease_in_out_cubic"),
    "cutaway_reveal":   (1.01, 1.16,  0.00,  0.00, -0.030, 0.045, "ease_out_cubic"),
}

CAMERA_MODE_CYCLE: tuple[str, ...] = (
    "push_in",
    "pan_right",
    "follow_target",
    "zoom_detail",
    "cutaway_reveal",
    "tilt_down",
    "pan_left",
    "track_focus",
    "depth_drift",
    "pull_back",
)


def parse_camera_intent(camera_text: str | None) -> str | None:
    """Translate a CreativeDirector camera directive into a concrete camera mode."""
    text = str(camera_text or "").strip().lower()
    if not text or "static" in text:
        return None
    if any(k in text for k in ("zoom through", "zoom-through", "dive into", "fly through")):
        return "zoom_through_cam"
    if any(k in text for k in ("whip pan", "whip-pan", "snap pan")):
        return "whip_pan_cam"
    if any(k in text for k in ("pull back", "pull-back", "pull out", "pull-out", "zoom out", "zoom-out", "resolve", "reveal wide")):
        return "pull_back"
    if any(k in text for k in ("cutaway", "cross-section", "cross section", "reveal interior", "underground")):
        return "cutaway_reveal"
    if any(k in text for k in ("follow camera", "follow-camera", "follow ", "tracking flow", "track moving")):
        return "follow_target"
    if any(k in text for k in ("tilt down", "tilt-down", "pan down", "descend", "sink", "into crust")):
        return "tilt_down"
    if any(k in text for k in ("tilt up", "tilt-up", "rise up", "pan up", "ascend")):
        return "tilt_up"
    if any(k in text for k in ("macro", "close-up", "closeup", "zoom detail", "zoom-detail", "detail push", "micro")):
        return "zoom_detail"
    if any(k in text for k in ("pan right", "track right", "sweep right", "horizontal tracking")):
        return "pan_right"
    if any(k in text for k in ("pan left", "track left", "sweep left")):
        return "pan_left"
    if any(k in text for k in ("track", "elevated", "aerial")):
        return "track_focus"
    if any(k in text for k in ("drift", "parallax", "float", "depth")):
        return "depth_drift"
    if any(k in text for k in ("push in", "push-in", "zoom in", "zoom-in", "dolly in", "into")):
        return "push_in"
    return None


def build_continuous_camera(
    mode: str,
    *,
    narrative_purpose: str = "mechanism",
    prev_cam: dict[str, Any] | None = None,
    framing: str = "cutaway",
    angle: str = "wide_eye_level",
    camera_source: str = "archetype_choreography",
) -> dict[str, Any]:
    """Construct an easing-aware camera plan with shot-to-shot visual continuity."""
    clean_mode = mode if mode in CAMERA_PRESETS else "push_in"
    zs, ze, px0, px1, py0, py1, default_ease = CAMERA_PRESETS[clean_mode]
    easing = select_easing_for_purpose(narrative_purpose, clean_mode) or default_ease

    # Gentle shot-to-shot momentum continuity: blend incoming start slightly (28%)
    # toward outgoing shot's ending zoom/pan so cuts flow without sudden jumps,
    # while preserving >= 70% of the new shot's travel span for clear motion energy.
    continuity_linked = False
    if isinstance(prev_cam, dict):
        prev_ze = float(prev_cam.get("zoom_end", 1.06))
        prev_px = float(prev_cam.get("pan_x_end", 0.0))
        prev_py = float(prev_cam.get("pan_y_end", 0.0))
        blended_zs = zs * 0.72 + prev_ze * 0.28
        # Ensure minimum zoom travel if this is a zoom move
        if abs(ze - zs) >= 0.08 and abs(ze - blended_zs) < 0.07:
            blended_zs = zs
        zs = max(1.00, min(1.22, blended_zs))
        px0 = max(-0.08, min(0.08, px0 * 0.78 + prev_px * 0.22))
        py0 = max(-0.06, min(0.06, py0 * 0.78 + prev_py * 0.22))
        continuity_linked = True

    return {
        "framing": framing,
        "angle": angle,
        "mode": clean_mode,
        "easing": easing,
        "camera_source": camera_source,
        "continuity_linked": continuity_linked,
        "zoom_start": round(zs, 4),
        "zoom_end": round(ze, 4),
        "pan_x_start": round(px0, 4),
        "pan_x_end": round(px1, 4),
        "pan_y_start": round(py0, 4),
        "pan_y_end": round(py1, 4),
    }


def sample_camera(cam_plan: dict[str, Any] | None, t: float) -> tuple[float, float, float]:
    """Evaluate eased `(zoom, pan_x, pan_y)` at normalized shot time `t in [0, 1]`."""
    plan = cam_plan if isinstance(cam_plan, dict) else {}
    ease_fn = resolve_easing(plan.get("easing") or "ease_in_out_quart")
    u = ease_fn(clamp01(t))
    zoom = lerp(float(plan.get("zoom_start", 1.02)), float(plan.get("zoom_end", 1.14)), u)
    px = lerp(float(plan.get("pan_x_start", 0.0)), float(plan.get("pan_x_end", 0.0)), u)
    py = lerp(float(plan.get("pan_y_start", 0.0)), float(plan.get("pan_y_end", 0.0)), u)
    return (max(1.0, zoom), px, py)


def render_camera_backdrop(
    backdrop: Image.Image,
    cam_plan: dict[str, Any] | None,
    t: float,
    *,
    depth_ratio: float = 1.0,
    out_size: tuple[int, int] = (720, 1280),
) -> Image.Image:
    """Apply smooth eased 2D camera zoom + pan on the 900x1600 world canvas -> out_size."""
    zoom, px, py = sample_camera(cam_plan, t)
    eff_zoom = 1.0 + (zoom - 1.0) * max(0.15, float(depth_ratio))
    eff_px = px * max(0.15, float(depth_ratio))
    eff_py = py * max(0.15, float(depth_ratio))

    W, H = backdrop.size
    vw = W / max(1.0, eff_zoom)
    vh = H / max(1.0, eff_zoom)
    cx = W * 0.5 + eff_px * W
    cy = H * 0.5 + eff_py * H
    x0 = max(0.0, min(W - vw, cx - vw * 0.5))
    y0 = max(0.0, min(H - vh, cy - vh * 0.5))
    crop = backdrop.crop((int(round(x0)), int(round(y0)), int(round(x0 + vw)), int(round(y0 + vh))))
    return crop.resize(out_size, Image.Resampling.BILINEAR)


class CameraVectorDraw:
    """Zero-blur vector-space camera transform wrapper around `PIL.ImageDraw.ImageDraw`.

    Applies camera zoom & pan directly to vector coordinates (lines, polygons, ellipses,
    rectangles, arcs, text anchors) BEFORE rasterization, keeping scientific diagrams
    and labels razor-sharp without `BILINEAR` bitmap upscaling blur.
    """

    def __init__(
        self,
        draw: ImageDraw.ImageDraw,
        *,
        zoom: float = 1.0,
        dx: float = 0.0,
        dy: float = 0.0,
        cx: float = 360.0,
        cy: float = 540.0,
    ) -> None:
        self._d = draw
        self.zoom = max(0.5, float(zoom))
        self.dx = float(dx)
        self.dy = float(dy)
        self.cx = float(cx)
        self.cy = float(cy)

    def _pt(self, x: float, y: float) -> tuple[float, float]:
        return (
            self.cx + (float(x) - self.cx) * self.zoom + self.dx,
            self.cy + (float(y) - self.cy) * self.zoom + self.dy,
        )

    def _box(self, xy: Any) -> tuple[float, float, float, float]:
        if len(xy) == 2 and isinstance(xy[0], (tuple, list)):
            x0, y0 = self._pt(xy[0][0], xy[0][1])
            x1, y1 = self._pt(xy[1][0], xy[1][1])
        else:
            x0, y0 = self._pt(xy[0], xy[1])
            x1, y1 = self._pt(xy[2], xy[3])
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))

    def _pts(self, xy: Any) -> list[tuple[float, float]]:
        if not xy:
            return []
        if isinstance(xy[0], (tuple, list)):
            return [self._pt(p[0], p[1]) for p in xy]
        # Flat sequence [x0, y0, x1, y1, ...]
        out: list[tuple[float, float]] = []
        for i in range(0, len(xy) - 1, 2):
            out.append(self._pt(xy[i], xy[i + 1]))
        return out

    def _scale_w(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        if "width" in kwargs and kwargs["width"] is not None:
            kw = dict(kwargs)
            kw["width"] = max(1, int(round(float(kw["width"]) * self.zoom)))
            return kw
        return kwargs

    def line(self, xy: Any, **kwargs: Any) -> None:
        self._d.line(self._pts(xy), **self._scale_w(kwargs))

    def polygon(self, xy: Any, **kwargs: Any) -> None:
        self._d.polygon(self._pts(xy), **self._scale_w(kwargs))

    def rectangle(self, xy: Any, **kwargs: Any) -> None:
        self._d.rectangle(self._box(xy), **self._scale_w(kwargs))

    def rounded_rectangle(self, xy: Any, **kwargs: Any) -> None:
        kw = self._scale_w(kwargs)
        if "radius" in kw and kw["radius"] is not None:
            kw = dict(kw)
            kw["radius"] = max(1, int(round(float(kw["radius"]) * self.zoom)))
        self._d.rounded_rectangle(self._box(xy), **kw)

    def ellipse(self, xy: Any, **kwargs: Any) -> None:
        self._d.ellipse(self._box(xy), **self._scale_w(kwargs))

    def arc(self, xy: Any, start: float, end: float, **kwargs: Any) -> None:
        self._d.arc(self._box(xy), start, end, **self._scale_w(kwargs))

    def pieslice(self, xy: Any, start: float, end: float, **kwargs: Any) -> None:
        self._d.pieslice(self._box(xy), start, end, **self._scale_w(kwargs))

    def chord(self, xy: Any, start: float, end: float, **kwargs: Any) -> None:
        self._d.chord(self._box(xy), start, end, **self._scale_w(kwargs))

    def regular_polygon(self, bounding_circle: tuple[float, float, float], n_sides: int, **kwargs: Any) -> None:
        bx, by, br = bounding_circle
        tx, ty = self._pt(bx, by)
        self._d.regular_polygon((tx, ty, float(br) * self.zoom), n_sides, **self._scale_w(kwargs))

    def text(self, xy: tuple[float, float], text: str, **kwargs: Any) -> None:
        self._d.text(self._pt(xy[0], xy[1]), text, **kwargs)

    def textlength(self, text: str, **kwargs: Any) -> float:
        return float(self._d.textlength(text, **kwargs))

    def textbbox(self, xy: tuple[float, float], text: str, **kwargs: Any) -> tuple[int, int, int, int]:
        return self._d.textbbox(self._pt(xy[0], xy[1]), text, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._d, name)
