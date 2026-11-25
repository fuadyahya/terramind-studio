"""TerraMind Reusable Scientific Visualization Modules (CPU-Only Pillow Vector Motion).

Covers all core scientific & educational visualization categories for Cinematic Scientific
Motion Design with dark navy, cyan/turquoise, purple, white, and gold palette hierarchy:
  1. Astronomy & Space        (orbital_planetary_system, gravity_spacetime_well, black_hole_accretion)
  2. Physics Phenomena        (force_vector_dynamics, electromagnetic_wave_field)
  3. Energy Systems           (energy_flow_grid)
  4. Biological Processes     (dna_double_helix, cellular_mitosis_membrane)
  5. Scientific Processes     (molecular_reaction_chain)
  6. Historical Timelines     (cinematic_era_timeline)
  7. Technology Mechanisms    (optical_fiber_waveguide)
  8. Abstract / Causal Models (feedback_loop_equilibrium)

100% deterministic at any progress `t in [0, 1]`, zero dependencies beyond Pillow + stdlib.
"""
from __future__ import annotations

import math
from typing import Any

from PIL import ImageDraw

from production.water.motion_primitives import (
    anticipate_and_settle,
    clamp01,
    ease_in_out_cubic,
    ease_in_out_quart,
    ease_out_cubic,
    ease_out_expo,
    lerp,
    spring_damped,
    spring_overshoot,
    stagger_progress,
    timeline_segment,
)

EXTENDED_SCIENTIFIC_OBJECTS: dict[str, dict[str, Any]] = {
    "orbital_planetary_system": {
        "label": "Orbital Planetary System",
        "keywords": ("orbit", "planet", "solar system", "moon", "satellite", "kepler", "star", "sun", "eclipse", "comet", "asteroid", "galaxy", "space", "cosmos", "universe"),
    },
    "gravity_spacetime_well": {
        "label": "Spacetime Gravity Well",
        "keywords": ("gravity", "spacetime", "relativity", "einstein", "mass", "curvature", "warp", "geodesic", "lensing", "dark matter", "gravitational"),
    },
    "black_hole_accretion": {
        "label": "Black Hole & Accretion Disk",
        "keywords": ("black hole", "event horizon", "singularity", "accretion", "quasar", "pulsar", "neutron star", "supernova", "hawking", "cosmic"),
    },
    "force_vector_dynamics": {
        "label": "Force Vector Mechanics",
        "keywords": ("force", "newton", "momentum", "inertia", "velocity", "acceleration", "friction", "torque", "lift", "drag", "thrust", "physics", "motion"),
    },
    "electromagnetic_wave_field": {
        "label": "Electromagnetic Wave Field",
        "keywords": ("electromagnetic", "photon", "frequency", "wavelength", "radio", "microwave", "infrared", "ultraviolet", "x-ray", "magnetic", "field", "quantum", "radiation"),
    },
    "energy_flow_grid": {
        "label": "Energy Conversion & Grid",
        "keywords": ("energy", "power", "electricity", "turbine", "solar", "renewable", "fusion", "nuclear", "battery", "grid", "generator", "kilowatt", "fuel", "fossil"),
    },
    "dna_double_helix": {
        "label": "DNA Double Helix",
        "keywords": ("dna", "rna", "gene", "genetic", "genome", "mutation", "evolution", "chromosome", "protein", "helix", "heredity", "crispr", "biology"),
    },
    "cellular_mitosis_membrane": {
        "label": "Cellular Process & Membrane",
        "keywords": ("cell", "bacteria", "microbe", "virus", "immune", "mitosis", "organ", "enzyme", "photosynthesis", "blood", "heart", "oxygen", "metabolism", "living", "species"),
    },
    "molecular_reaction_chain": {
        "label": "Molecular Reaction Dynamics",
        "keywords": ("molecule", "chemical", "reaction", "catalyst", "acid", "compound", "bond", "ion", "hydrogen", "carbon", "polymer", "chemistry", "formula", "element"),
    },
    "cinematic_era_timeline": {
        "label": "Historical Era Timeline",
        "keywords": ("century", "ancient", "history", "timeline", "era", "dynasty", "empire", "invention", "printing", "renaissance", "industrial", "civilization", "archaeolog", "years ago"),
    },
    "optical_fiber_waveguide": {
        "label": "Optical Waveguide & Signal",
        "keywords": ("fiber", "laser", "internet", "network", "protocol", "encryption", "algorithm", "satellite", "gps", "radar", "sensor", "data", "bandwidth", "transmit"),
    },
    "feedback_loop_equilibrium": {
        "label": "Causal Feedback Loop",
        "keywords": ("feedback", "cycle", "system", "equilibrium", "balance", "paradox", "cause", "effect", "exponential", "network", "economy", "behavior", "habit", "bias", "decision"),
    },
}


def _hex(h: str) -> tuple[int, int, int]:
    s = str(h or "#22D3EE").lstrip("#")
    if len(s) != 6:
        return (34, 211, 238)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _rgba(h: str, a: int = 255) -> tuple[int, int, int, int]:
    r, g, b = _hex(h)
    return (r, g, b, max(0, min(255, int(a))))


def _glow(d: ImageDraw.ImageDraw, x: float, y: float, r: float, col: str, core: str = "#F8FAFC") -> None:
    d.ellipse((x - r * 2.2, y - r * 2.2, x + r * 2.2, y + r * 2.2), fill=_rgba(col, 42))
    d.ellipse((x - r * 1.35, y - r * 1.35, x + r * 1.35, y + r * 1.35), fill=_rgba(col, 115))
    d.ellipse((x - r, y - r, x + r, y + r), fill=_rgba(col, 240))
    cr = max(1.5, r * 0.42)
    d.ellipse((x - cr, y - cr, x + cr, y + cr), fill=_rgba(core, 245))


def _arrow(
    d: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    col: tuple[int, int, int, int],
    *,
    width: int = 4,
    head: float = 13.0,
) -> None:
    d.line((x0, y0, x1, y1), fill=col, width=width)
    ang = math.atan2(y1 - y0, x1 - x0)
    d.polygon([
        (x1, y1),
        (x1 + head * math.cos(ang + 2.55), y1 + head * math.sin(ang + 2.55)),
        (x1 + head * math.cos(ang - 2.55), y1 + head * math.sin(ang - 2.55)),
    ], fill=col)


def draw_extended_scientific_object(
    d: ImageDraw.ImageDraw,
    obj_id: str,
    cx: float,
    cy: float,
    scale: float,
    pal: dict[str, str],
    t: float,
) -> bool:
    """Draw an extended animated scientific visualization module. Returns True if handled."""
    if obj_id not in EXTENDED_SCIENTIFIC_OBJECTS:
        return False

    s = float(scale)
    t = clamp01(t)
    cyan = pal.get("primary", "#22D3EE")
    gold = pal.get("gold") or pal.get("secondary", "#F5B942")
    purple = pal.get("purple") or pal.get("accent", "#9D7BFF")
    surf = pal.get("surface", "#16294D")
    grid = pal.get("grid", "#213B6B")
    ink = pal.get("ink", "#F8FAFC")
    bg = pal.get("bg_top", "#070E20")

    if obj_id == "orbital_planetary_system":
        # Central luminous star + 3 inclined Keplerian orbits + trailing arcs + velocity vector
        star_r = 26 * s * (0.85 + 0.15 * spring_damped(timeline_segment(t, 0.0, 0.35)))
        _glow(d, cx, cy, star_r, gold, core=ink)
        orbits = [
            (72 * s, 30 * s, 1.35, cyan, 9 * s, 0.3),
            (118 * s, 50 * s, 0.85, purple, 12 * s, 2.1),
            (166 * s, 72 * s, 0.55, gold, 10 * s, 4.4),
        ]
        for idx, (rx, ry, spd, col, pr, phase0) in enumerate(orbits):
            u_in = stagger_progress(t, idx, 3, overlap=0.55)
            alpha_o = int(175 * ease_out_cubic(u_in))
            if alpha_o < 8:
                continue
            d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), outline=_rgba(col, alpha_o), width=max(2, int(2.5 * s)))
            ang = phase0 + t * math.pi * 2.0 * spd
            # Smooth orbital trail arc behind planet
            trail = [
                (cx + rx * math.cos(ang - k * 0.11), cy + ry * math.sin(ang - k * 0.11))
                for k in range(10)
            ]
            d.line(trail, fill=_rgba(col, int(210 * ease_out_cubic(u_in))), width=max(2, int(3.5 * s)))
            px = cx + rx * math.cos(ang)
            py = cy + ry * math.sin(ang)
            _glow(d, px, py, pr * ease_out_expo(u_in), col)
            if idx == 1:
                # Tangential velocity vector arrow explaining orbital mechanics
                tx = -rx * math.sin(ang)
                ty = ry * math.cos(ang)
                tlen = max(1e-4, math.hypot(tx, ty))
                vx = px + (tx / tlen) * 44 * s
                vy = py + (ty / tlen) * 44 * s
                _arrow(d, px, py, vx, vy, _rgba(cyan, 235), width=max(2, int(3 * s)), head=10 * s)
        return True

    if obj_id == "gravity_spacetime_well":
        # Perspective spacetime lattice dynamically warping downward around central massive body
        u_warp = ease_in_out_quart(timeline_segment(t, 0.05, 0.72))
        depth = 105 * s * (0.28 + 0.72 * u_warp)
        cols = 9
        rows = 7
        span_x = 185 * s
        span_y = 74 * s

        def _grid_pt(gx: float, gy: float) -> tuple[float, float]:
            # Normalized [-1, 1] -> perspective sheet with Gaussian gravitational depression
            r2 = gx * gx + gy * gy
            dip = depth * math.exp(-r2 * 2.4)
            px = cx + gx * span_x * (1.0 - 0.12 * gy)
            py = cy - 28 * s + gy * span_y + dip
            return (px, py)

        for r_i in range(rows):
            gy = -1.0 + 2.0 * r_i / (rows - 1)
            pts = [_grid_pt(-1.0 + 2.0 * c_i / 24.0, gy) for c_i in range(25)]
            d.line(pts, fill=_rgba(purple if r_i % 2 == 0 else cyan, 165), width=max(1, int(2 * s)))
        for c_i in range(cols):
            gx = -1.0 + 2.0 * c_i / (cols - 1)
            pts = [_grid_pt(gx, -1.0 + 2.0 * r_i / 20.0) for r_i in range(21)]
            d.line(pts, fill=_rgba(cyan if c_i % 2 == 0 else purple, 155), width=max(1, int(2 * s)))

        # Central mass resting inside well
        mx, my = _grid_pt(0.0, 0.0)
        _glow(d, mx, my - 10 * s, 24 * s, gold, core=ink)

        # Geodesic light ray curving past the gravitational well
        ray_u = ease_out_cubic(timeline_segment(t, 0.18, 0.78))
        ray_pts = []
        for k in range(22):
            f = k / 21.0
            if f > ray_u:
                break
            gx = lerp(-1.05, 1.05, f)
            gy = -0.52 + 0.42 * math.exp(-gx * gx * 3.0) * (0.3 + 0.7 * u_warp)
            ray_pts.append(_grid_pt(gx, gy))
        if len(ray_pts) >= 2:
            d.line(ray_pts, fill=_rgba(gold, 245), width=max(2, int(4 * s)))
            _glow(d, ray_pts[-1][0], ray_pts[-1][1], 6 * s, gold)
        return True

    if obj_id == "black_hole_accretion":
        # Twin polar relativistic jets (Purple)
        jet_h = 155 * s * ease_out_expo(timeline_segment(t, 0.10, 0.55))
        for sign in (-1, 1):
            pts = [
                (cx - 8 * s, cy),
                (cx + 8 * s, cy),
                (cx + 26 * s, cy + sign * jet_h),
                (cx - 26 * s, cy + sign * jet_h),
            ]
            d.polygon(pts, fill=_rgba(purple, 75))
            d.line((cx, cy, cx, cy + sign * jet_h), fill=_rgba(cyan, 210), width=max(2, int(3.5 * s)))
        # Swirling accretion disk rings (back half -> event horizon -> front half)
        for ring_i in range(4):
            rx = (82 + ring_i * 26) * s
            ry = (22 + ring_i * 7) * s
            col = gold if ring_i < 2 else (cyan if ring_i == 2 else purple)
            d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), outline=_rgba(col, 195 - ring_i * 28), width=max(2, int((5 - ring_i * 0.7) * s)))
            # Orbiting hot plasma knots
            for pk in range(3):
                ang = t * (4.2 - ring_i * 0.6) + pk * 2.094 + ring_i
                px = cx + rx * math.cos(ang)
                py = cy + ry * math.sin(ang)
                _glow(d, px, py, (4.5 - ring_i * 0.5) * s, col)
        # Photon ring & obsidian event horizon
        hr = 42 * s
        d.ellipse((cx - hr * 1.18, cy - hr * 1.18, cx + hr * 1.18, cy + hr * 1.18), outline=_rgba(gold, 235), width=max(2, int(4 * s)))
        d.ellipse((cx - hr * 1.07, cy - hr * 1.07, cx + hr * 1.07, cy + hr * 1.07), outline=_rgba(cyan, 220), width=max(2, int(2.5 * s)))
        d.ellipse((cx - hr, cy - hr, cx + hr, cy + hr), fill=_rgba("#030610", 255), outline=_rgba(ink, 180), width=2)
        return True

    if obj_id == "force_vector_dynamics":
        # Animated mass sliding along trajectory driven by resultant force vector F_net
        u_move = anticipate_and_settle(timeline_segment(t, 0.16, 0.76))
        bx = cx - 45 * s + u_move * 95 * s
        by = cy + 12 * s - math.sin(clamp01(u_move) * math.pi) * 18 * s
        # Reference baseline track
        d.line((cx - 175 * s, cy + 54 * s, cx + 175 * s, cy + 54 * s), fill=_rgba(grid, 200), width=max(2, int(3 * s)))
        for tick in range(-3, 4):
            tx = cx + tick * 50 * s
            d.line((tx, cy + 48 * s, tx, cy + 60 * s), fill=_rgba(cyan, 130), width=2)
        # Central body block
        bs = 34 * s
        d.rounded_rectangle((bx - bs, by - bs, bx + bs, by + bs), radius=int(10 * s),
                            fill=_rgba(surf, 242), outline=_rgba(cyan, 240), width=max(2, int(3.5 * s)))
        _glow(d, bx, by, 7 * s, ink)
        # Component force vectors + resultant vector parallelogram
        fx = 105 * s * ease_out_expo(timeline_segment(t, 0.08, 0.45))
        fy = -78 * s * ease_out_expo(timeline_segment(t, 0.18, 0.45))
        _arrow(d, bx, by, bx + fx, by, _rgba(cyan, 240), width=max(2, int(4.5 * s)), head=13 * s)
        _arrow(d, bx, by, bx, by + fy, _rgba(purple, 240), width=max(2, int(4.5 * s)), head=13 * s)
        # Dashed parallelogram guides
        d.line((bx + fx, by, bx + fx, by + fy), fill=_rgba(ink, 110), width=2)
        d.line((bx, by + fy, bx + fx, by + fy), fill=_rgba(ink, 110), width=2)
        # Gold resultant F_net arrow
        _arrow(d, bx, by, bx + fx, by + fy, _rgba(gold, 250), width=max(3, int(5.5 * s)), head=15 * s)
        return True

    if obj_id == "electromagnetic_wave_field":
        # Dual-plane E-field (Cyan vertical) & B-field (Purple oblique) propagating wave
        x0, x1 = cx - 175 * s, cx + 175 * s
        d.line((x0, cy, x1, cy), fill=_rgba(ink, 150), width=2)
        _arrow(d, x1 - 12 * s, cy, x1 + 14 * s, cy, _rgba(gold, 240), width=max(2, int(3 * s)), head=11 * s)
        phase = t * math.pi * 4.0
        amp = 76 * s
        e_pts = []
        b_pts = []
        n_steps = 44
        for i in range(n_steps + 1):
            f = i / float(n_steps)
            x = lerp(x0, x1, f)
            val = math.sin(f * math.pi * 4.0 - phase)
            ey = cy - val * amp
            bx = x + val * 28 * s
            by = cy + val * 36 * s
            e_pts.append((x, ey))
            b_pts.append((bx, by))
            if i % 4 == 0:
                d.line((x, cy, x, ey), fill=_rgba(cyan, 110), width=2)
                d.line((x, cy, bx, by), fill=_rgba(purple, 100), width=2)
        d.line(b_pts, fill=_rgba(purple, 235), width=max(2, int(4 * s)), joint="curve")
        d.line(e_pts, fill=_rgba(cyan, 245), width=max(3, int(4.5 * s)), joint="curve")
        # Gold wavelength crest bracket
        crest_x = lerp(x0, x1, 0.25)
        crest_x2 = lerp(x0, x1, 0.75)
        d.line((crest_x, cy - amp - 24 * s, crest_x2, cy - amp - 24 * s), fill=_rgba(gold, 225), width=3)
        d.line((crest_x, cy - amp - 32 * s, crest_x, cy - amp - 16 * s), fill=_rgba(gold, 225), width=3)
        d.line((crest_x2, cy - amp - 32 * s, crest_x2, cy - amp - 16 * s), fill=_rgba(gold, 225), width=3)
        return True

    if obj_id == "energy_flow_grid":
        # 3-stage energy conversion pipeline: Source Rotor -> Power Core -> Charging Storage Bank
        sx, mx, ex = cx - 132 * s, cx, cx + 132 * s
        # Rotating turbine/source wheel (left)
        rr = 42 * s
        d.ellipse((sx - rr, cy - rr, sx + rr, cy + rr), fill=_rgba(surf, 235), outline=_rgba(cyan, 230), width=3)
        for bi in range(3):
            ang = t * math.pi * 4.0 + bi * (2 * math.pi / 3.0)
            d.line((sx, cy, sx + rr * 0.85 * math.cos(ang), cy + rr * 0.85 * math.sin(ang)),
                   fill=_rgba(cyan, 245), width=max(3, int(5 * s)))
        _glow(d, sx, cy, 8 * s, gold)
        # Central purple transformer core
        d.rounded_rectangle((mx - 40 * s, cy - 46 * s, mx + 40 * s, cy + 46 * s), radius=int(12 * s),
                            fill=_rgba(surf, 245), outline=_rgba(purple, 240), width=3)
        pulse_r = (14 + 7 * math.sin(t * math.pi * 6.0)) * s
        _glow(d, mx, cy, pulse_r, purple, core=cyan)
        # Right storage cell charging dynamically
        d.rounded_rectangle((ex - 36 * s, cy - 56 * s, ex + 36 * s, cy + 56 * s), radius=int(10 * s),
                            fill=_rgba(bg, 240), outline=_rgba(gold, 235), width=3)
        fill_u = ease_out_cubic(timeline_segment(t, 0.12, 0.80))
        fh = max(6 * s, 96 * s * fill_u)
        d.rounded_rectangle((ex - 26 * s, cy + 48 * s - fh, ex + 26 * s, cy + 48 * s), radius=int(6 * s),
                            fill=_rgba(cyan if fill_u < 0.7 else gold, 225))
        # Pulsing energy conduits & moving packets
        d.line((sx + rr, cy, mx - 40 * s, cy), fill=_rgba(cyan, 175), width=4)
        d.line((mx + 40 * s, cy, ex - 36 * s, cy), fill=_rgba(gold, 175), width=4)
        for pk in range(3):
            u_p = (t * 1.8 + pk * 0.33) % 1.0
            _glow(d, lerp(sx + rr, mx - 40 * s, u_p), cy, 5.5 * s, cyan)
            _glow(d, lerp(mx + 40 * s, ex - 36 * s, u_p), cy, 5.5 * s, gold)
        return True

    if obj_id == "dna_double_helix":
        # Smooth rotating 3D-projected double helix (Cyan + Purple strands, Gold/White base pairs)
        top_y, bot_y = cy - 135 * s, cy + 135 * s
        amp_x = 64 * s
        phase = t * math.pi * 3.0
        pts_a, pts_b = [], []
        steps = 30
        for i in range(steps + 1):
            f = i / float(steps)
            y = lerp(top_y, bot_y, f)
            ang = f * math.pi * 3.2 + phase
            xa = cx + amp_x * math.sin(ang)
            xb = cx - amp_x * math.sin(ang)
            pts_a.append((xa, y))
            pts_b.append((xb, y))
            if i % 3 == 0 and 0 < i < steps:
                depth_al = int(120 + 125 * abs(math.cos(ang)))
                mid_x = (xa + xb) * 0.5
                d.line((xa, y, mid_x, y), fill=_rgba(gold, depth_al), width=max(2, int(3.5 * s)))
                d.line((mid_x, y, xb, y), fill=_rgba(ink, depth_al), width=max(2, int(3.5 * s)))
                _glow(d, xa, y, 4.5 * s, cyan)
                _glow(d, xb, y, 4.5 * s, purple)
        d.line(pts_a, fill=_rgba(cyan, 245), width=max(3, int(5 * s)), joint="curve")
        d.line(pts_b, fill=_rgba(purple, 245), width=max(3, int(5 * s)), joint="curve")
        return True

    if obj_id == "cellular_mitosis_membrane":
        # Translucent living cell membrane with pulsing purple nucleus & active transport particles
        u_pulse = 1.0 + 0.05 * math.sin(t * math.pi * 4.0)
        rx, ry = 132 * s * u_pulse, 108 * s / u_pulse
        d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=_rgba(surf, 165), outline=_rgba(cyan, 235), width=max(3, int(4.5 * s)))
        d.ellipse((cx - rx * 0.90, cy - ry * 0.90, cx + rx * 0.90, cy + ry * 0.90), outline=_rgba(purple, 130), width=2)
        # Nucleus + chromatin glow
        nr = 44 * s * (0.94 + 0.08 * math.cos(t * math.pi * 4.0))
        d.ellipse((cx - nr, cy - nr, cx + nr, cy + nr), fill=_rgba(purple, 135), outline=_rgba(purple, 245), width=3)
        _glow(d, cx, cy, 14 * s, gold)
        # Orbiting organelles / active ion transport through membrane
        for k in range(6):
            ang = t * 1.9 + k * (math.pi / 3.0)
            ox = cx + (78 + 14 * math.sin(t * 5 + k)) * s * math.cos(ang)
            oy = cy + (64 + 10 * math.cos(t * 5 + k)) * s * math.sin(ang)
            col = cyan if k % 2 == 0 else gold
            _glow(d, ox, oy, 6.5 * s, col)
        return True

    if obj_id == "molecular_reaction_chain":
        # Two reactant clusters converge -> gold activation flash -> reorganized product molecule
        u_conv = ease_in_out_quart(timeline_segment(t, 0.05, 0.45))
        u_prod = spring_overshoot(timeline_segment(t, 0.48, 0.45))
        sep = lerp(128 * s, 32 * s, u_conv) + lerp(0.0, 26 * s, clamp01(u_prod))
        lx, rx = cx - sep, cx + sep
        # Bonds
        d.line((lx, cy - 35 * s, lx, cy + 35 * s), fill=_rgba(cyan, 210), width=max(2, int(4 * s)))
        d.line((rx, cy - 35 * s, rx, cy + 35 * s), fill=_rgba(purple, 210), width=max(2, int(4 * s)))
        if t >= 0.40:
            bond_al = int(245 * clamp01((t - 0.40) / 0.25))
            d.line((lx, cy - 35 * s, rx, cy - 35 * s), fill=_rgba(gold, bond_al), width=max(3, int(4.5 * s)))
            d.line((lx, cy + 35 * s, rx, cy + 35 * s), fill=_rgba(gold, bond_al), width=max(3, int(4.5 * s)))
        # Activation energy flash at midpoint
        if 0.34 < t < 0.62:
            flash = math.sin(math.pi * (t - 0.34) / 0.28)
            _glow(d, cx, cy, 34 * s * flash, gold, core=ink)
        # Atoms
        for ax, ay, col in (
            (lx, cy - 35 * s, cyan),
            (lx, cy + 35 * s, cyan),
            (rx, cy - 35 * s, purple),
            (rx, cy + 35 * s, purple),
        ):
            _glow(d, ax, ay, 16 * s, col)
        return True

    if obj_id == "cinematic_era_timeline":
        # Sweeping progressive historical timeline spine with staggered milestone nodes
        x0, x1 = cx - 168 * s, cx + 168 * s
        u_line = ease_out_expo(timeline_segment(t, 0.04, 0.62))
        cur_x = lerp(x0, x1, u_line)
        d.line((x0, cy, x1, cy), fill=_rgba(grid, 175), width=max(2, int(4 * s)))
        d.line((x0, cy, cur_x, cy), fill=_rgba(cyan, 245), width=max(3, int(5 * s)))
        for idx in range(4):
            mx = lerp(x0 + 22 * s, x1 - 22 * s, idx / 3.0)
            u_n = stagger_progress(t, idx, 4, overlap=0.50)
            pop = spring_overshoot(u_n)
            if pop <= 0.02:
                continue
            stem_dir = -1 if idx % 2 == 0 else 1
            stem_h = 56 * s * clamp01(pop)
            col = gold if idx == 3 else (cyan if idx % 2 == 0 else purple)
            d.line((mx, cy, mx, cy + stem_dir * stem_h), fill=_rgba(col, 225), width=max(2, int(3 * s)))
            d.rounded_rectangle(
                (mx - 34 * s, cy + stem_dir * stem_h - 18 * s, mx + 34 * s, cy + stem_dir * stem_h + 18 * s),
                radius=int(8 * s),
                fill=_rgba(surf, 240),
                outline=_rgba(col, 235),
                width=2,
            )
            _glow(d, mx, cy, 9 * s * clamp01(pop), col)
        return True

    if obj_id == "optical_fiber_waveguide":
        # Cross-section glass waveguide with total-internal-reflection laser beam bouncing cleanly
        x0, x1 = cx - 175 * s, cx + 175 * s
        core_h = 54 * s
        clad_h = 84 * s
        d.rounded_rectangle((x0, cy - clad_h, x1, cy + clad_h), radius=int(14 * s),
                            fill=_rgba(surf, 175), outline=_rgba(purple, 200), width=3)
        d.rounded_rectangle((x0, cy - core_h, x1, cy + core_h), radius=int(8 * s),
                            fill=_rgba(bg, 225), outline=_rgba(cyan, 220), width=2)
        bounces = [
            (x0 + 10 * s, cy),
            (lerp(x0, x1, 0.22), cy - core_h + 6 * s),
            (lerp(x0, x1, 0.44), cy + core_h - 6 * s),
            (lerp(x0, x1, 0.66), cy - core_h + 6 * s),
            (lerp(x0, x1, 0.88), cy + core_h - 6 * s),
            (x1 - 8 * s, cy - 8 * s),
        ]
        u_beam = ease_out_cubic(timeline_segment(t, 0.05, 0.82))
        seg_count = len(bounces) - 1
        prog = u_beam * seg_count
        drawn = [bounces[0]]
        for bi in range(seg_count):
            if prog >= bi + 1:
                drawn.append(bounces[bi + 1])
                _glow(d, bounces[bi + 1][0], bounces[bi + 1][1], 7 * s, gold)
            elif prog > bi:
                frac = prog - bi
                drawn.append((
                    lerp(bounces[bi][0], bounces[bi + 1][0], frac),
                    lerp(bounces[bi][1], bounces[bi + 1][1], frac),
                ))
                break
        if len(drawn) >= 2:
            d.line(drawn, fill=_rgba(cyan, 248), width=max(3, int(4.5 * s)))
            _glow(d, drawn[-1][0], drawn[-1][1], 8.5 * s, gold, core=ink)
        return True

    if obj_id == "feedback_loop_equilibrium":
        # Interlocking Cyan & Purple causal feedback cycles with circulating energy pulses
        off = 64 * s
        rad = 68 * s
        d.ellipse((cx - off - rad, cy - rad, cx - off + rad, cy + rad), outline=_rgba(cyan, 230), width=max(3, int(4 * s)))
        d.ellipse((cx + off - rad, cy - rad, cx + off + rad, cy + rad), outline=_rgba(purple, 230), width=max(3, int(4 * s)))
        # Center nexus equilibrium glow
        _glow(d, cx, cy, (14 + 5 * math.sin(t * math.pi * 6.0)) * s, gold, core=ink)
        for k in range(3):
            a1 = t * math.pi * 3.0 + k * (2 * math.pi / 3.0)
            a2 = -t * math.pi * 3.0 + k * (2 * math.pi / 3.0) + 0.5
            _glow(d, cx - off + rad * math.cos(a1), cy + rad * math.sin(a1), 7 * s, cyan)
            _glow(d, cx + off + rad * math.cos(a2), cy + rad * math.sin(a2), 7 * s, purple)
        return True

    return False
