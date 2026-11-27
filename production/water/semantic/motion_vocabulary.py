"""Reusable 2D Motion Graphics Vocabulary for TerraMind Phase 2.

Provides smooth eased motion curves, animated data-comparison bars,
directional vector ribbons, and kinetic reveal cards used by 2D motion shots.
"""
from __future__ import annotations

import math
from PIL import ImageDraw

from production.water.semantic import design_tokens as dtok


def ease_in_out_cubic(t: float) -> float:
    u = max(0.0, min(1.0, float(t)))
    return 4 * u * u * u if u < 0.5 else 1 - pow(-2 * u + 2, 3) / 2


def ease_out_quint(t: float) -> float:
    u = max(0.0, min(1.0, float(t)))
    return 1.0 - pow(1.0 - u, 5)


def draw_kinetic_data_bars(
    d: ImageDraw.ImageDraw,
    x: int,
    y: int,
    w: int,
    h: int,
    bars: list[tuple[str, float]],
    palette: dict[str, str],
    progress: float,
) -> None:
    """Draw animated horizontal data comparison bars (70% 2D clean explainer grammar)."""
    prog = ease_out_quint(progress)
    font = dtok.load_font("semibold", 16)
    row_h = max(24, h // max(1, len(bars)))
    for i, (label, frac) in enumerate(bars[:4]):
        ry = y + i * row_h
        d.text((x, ry), label[:22], font=font, fill=palette.get("ink", "#eef3f8"))
        bar_y = ry + 20
        d.rounded_rectangle((x, bar_y, x + w, bar_y + 10), radius=5, fill=palette.get("surface", "#263447"))
        fw = max(6, int(w * max(0.05, min(1.0, frac)) * prog))
        color = palette.get("secondary" if i % 2 else "primary", "#58a6c8")
        d.rounded_rectangle((x, bar_y, x + fw, bar_y + 10), radius=5, fill=color)


def draw_flow_vector_ribbon(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    amplitude: float,
    width_span: float,
    color: tuple[int, int, int, int],
    t: float,
) -> None:
    """Draw smooth sinusoidal motion vector ribbon with traveling pulse nodes."""
    pts: list[tuple[float, float]] = []
    steps = 18
    for i in range(steps + 1):
        u = i / steps
        px = (cx - width_span * 0.5) + u * width_span
        py = cy + amplitude * math.sin(u * 2.0 * math.pi - t * 6.0)
        pts.append((px, py))
    d.line(pts, fill=color, width=5)
    pulse_u = (t * 0.85) % 1.0
    nx = (cx - width_span * 0.5) + pulse_u * width_span
    ny = cy + amplitude * math.sin(pulse_u * 2.0 * math.pi - t * 6.0)
    d.ellipse((nx - 8, ny - 8, nx + 8, ny + 8), fill=color)
