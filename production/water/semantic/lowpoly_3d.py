"""Genuine CPU-Native Low-Poly 3D Triangular Mesh Rasterizer for TerraMind Phase 2.

Renders true 3D vertex/face geometry with:
- 3D rigid camera transforms (orbit yaw, tilt pitch, zoom/dolly)
- Perspective projection onto the 9:16 720x1280 frame
- Exact cross-product face normals & backface culling
- Directional + ambient flat-shaded Lambertian lighting
- Painter's algorithm Z-depth sorting & subtle facet edge highlights
- Projected ellipse contact shadow beneath the 3D mesh

Runs cleanly on CPU with `numpy` + `PIL` without requiring Blender or a GPU.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
from PIL import Image, ImageDraw


def _hex_rgb(hx: str, fallback: tuple[int, int, int] = (90, 165, 200)) -> tuple[int, int, int]:
    h = str(hx or "").lstrip("#")
    if len(h) != 6:
        return fallback
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return fallback


def _shade_color(rgb: tuple[int, int, int], shade: float, alpha: int = 248) -> tuple[int, int, int, int]:
    s = max(0.28, min(1.32, float(shade)))
    return (
        max(0, min(255, int(rgb[0] * s))),
        max(0, min(255, int(rgb[1] * s))),
        max(0, min(255, int(rgb[2] * s))),
        alpha,
    )


def _merge_parts(parts: list[tuple[np.ndarray, np.ndarray, str]]) -> dict[str, Any]:
    verts_list: list[np.ndarray] = []
    faces_list: list[np.ndarray] = []
    roles: list[str] = []
    offset = 0
    for v, f, role in parts:
        verts_list.append(v.astype(np.float64))
        faces_list.append(f.astype(np.int32) + offset)
        roles.extend([role] * len(f))
        offset += len(v)
    return {
        "vertices": np.vstack(verts_list),
        "faces": np.vstack(faces_list),
        "face_roles": roles,
    }


def _make_box(cx: float, cy: float, cz: float, sx: float, sy: float, sz: float) -> tuple[np.ndarray, np.ndarray]:
    hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
    v = np.array([
        [cx - hx, cy - hy, cz - hz],
        [cx + hx, cy - hy, cz - hz],
        [cx + hx, cy + hy, cz - hz],
        [cx - hx, cy + hy, cz - hz],
        [cx - hx, cy - hy, cz + hz],
        [cx + hx, cy - hy, cz + hz],
        [cx + hx, cy + hy, cz + hz],
        [cx - hx, cy + hy, cz + hz],
    ], dtype=np.float64)
    f = np.array([
        [0, 3, 2], [0, 2, 1],
        [4, 5, 6], [4, 6, 7],
        [0, 1, 5], [0, 5, 4],
        [2, 3, 7], [2, 7, 6],
        [1, 2, 6], [1, 6, 5],
        [3, 0, 4], [3, 4, 7],
    ], dtype=np.int32)
    return v, f


def _make_prism(
    cx: float, cy: float, cz: float, r_bot: float, r_top: float, height: float, sides: int = 8,
) -> tuple[np.ndarray, np.ndarray]:
    half_h = height * 0.5
    verts: list[list[float]] = []
    for k in range(sides):
        ang = 2.0 * math.pi * k / sides
        verts.append([cx + r_bot * math.cos(ang), cy - half_h, cz + r_bot * math.sin(ang)])
    for k in range(sides):
        ang = 2.0 * math.pi * k / sides
        verts.append([cx + r_top * math.cos(ang), cy + half_h, cz + r_top * math.sin(ang)])
    bot_c = len(verts)
    verts.append([cx, cy - half_h, cz])
    top_c = len(verts)
    verts.append([cx, cy + half_h, cz])

    faces: list[list[int]] = []
    for k in range(sides):
        nxt = (k + 1) % sides
        b0, b1 = k, nxt
        t0, t1 = sides + k, sides + nxt
        faces.append([b0, t0, t1])
        faces.append([b0, t1, b1])
        faces.append([bot_c, b0, b1])
        faces.append([top_c, t1, t0])
    return np.array(verts, dtype=np.float64), np.array(faces, dtype=np.int32)


def _make_icosphere(radius: float = 0.85, subdivisions: int = 1, center: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> tuple[np.ndarray, np.ndarray]:
    phi = (1.0 + math.sqrt(5.0)) / 2.0
    base_v = [
        (-1, phi, 0), (1, phi, 0), (-1, -phi, 0), (1, -phi, 0),
        (0, -1, phi), (0, 1, phi), (0, -1, -phi), (0, 1, -phi),
        (phi, 0, -1), (phi, 0, 1), (-phi, 0, -1), (-phi, 0, 1),
    ]
    verts = []
    for x, y, z in base_v:
        ln = math.sqrt(x * x + y * y + z * z)
        verts.append([x / ln, y / ln, z / ln])
    faces = [
        [0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11],
        [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
        [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9],
        [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1],
    ]
    for _ in range(max(0, subdivisions)):
        cache: dict[tuple[int, int], int] = {}
        new_faces: list[list[int]] = []

        def midpoint(a: int, b: int) -> int:
            key = (min(a, b), max(a, b))
            if key in cache:
                return cache[key]
            va, vb = verts[a], verts[b]
            mx, my, mz = (va[0] + vb[0]) * 0.5, (va[1] + vb[1]) * 0.5, (va[2] + vb[2]) * 0.5
            ln = math.sqrt(mx * mx + my * my + mz * mz) or 1.0
            idx = len(verts)
            verts.append([mx / ln, my / ln, mz / ln])
            cache[key] = idx
            return idx

        for i0, i1, i2 in faces:
            a = midpoint(i0, i1)
            b = midpoint(i1, i2)
            c = midpoint(i2, i0)
            new_faces.extend([[i0, a, c], [i1, b, a], [i2, c, b], [a, b, c]])
        faces = new_faces

    arr_v = np.array(verts, dtype=np.float64) * radius
    arr_v[:, 0] += center[0]
    arr_v[:, 1] += center[1]
    arr_v[:, 2] += center[2]
    return arr_v, np.array(faces, dtype=np.int32)


def _make_torus_ring(major_r: float = 1.25, tube_r: float = 0.08, segs: int = 16, tilt_rad: float = 0.42) -> tuple[np.ndarray, np.ndarray]:
    verts: list[list[float]] = []
    faces: list[list[int]] = []
    sides = 4
    cos_t, sin_t = math.cos(tilt_rad), math.sin(tilt_rad)
    for i in range(segs):
        theta = 2.0 * math.pi * i / segs
        ct, st = math.cos(theta), math.sin(theta)
        for j in range(sides):
            phi = 2.0 * math.pi * j / sides
            x = (major_r + tube_r * math.cos(phi)) * ct
            y = tube_r * math.sin(phi)
            z = (major_r + tube_r * math.cos(phi)) * st
            yr = y * cos_t - z * sin_t
            zr = y * sin_t + z * cos_t
            verts.append([x, yr, zr])
    for i in range(segs):
        ni = (i + 1) % segs
        for j in range(sides):
            nj = (j + 1) % sides
            a = i * sides + j
            b = ni * sides + j
            c = ni * sides + nj
            d = i * sides + nj
            faces.append([a, b, c])
            faces.append([a, c, d])
    return np.array(verts, dtype=np.float64), np.array(faces, dtype=np.int32)


def _build_earth_globe() -> dict[str, Any]:
    gv, gf = _make_icosphere(radius=0.82, subdivisions=1)
    rv, rf = _make_torus_ring(major_r=1.08, tube_r=0.055, segs=18, tilt_rad=0.22)
    m = _merge_parts([(gv, gf, "primary"), (rv, rf, "secondary")])
    # Color upper-northern facets asymmetrically for low-poly continent vs ocean variation
    roles = list(m["face_roles"])
    for idx, f in enumerate(gf):
        cy = float(gv[f, 1].mean())
        cx = float(gv[f, 0].mean())
        if (cx * cy > 0.08) and abs(cy) < 0.65:
            roles[idx] = "surface"
    m["face_roles"] = roles
    return m


def _build_roman_arch() -> dict[str, Any]:
    parts: list[tuple[np.ndarray, np.ndarray, str]] = [
        (*_make_box(0.0, -0.82, 0.0, 2.05, 0.18, 0.72), "surface"),
        (*_make_box(-0.62, -0.22, 0.0, 0.36, 1.02, 0.48), "surface"),
        (*_make_box(0.62, -0.22, 0.0, 0.36, 1.02, 0.48), "surface"),
        (*_make_box(-0.62, 0.32, 0.0, 0.44, 0.14, 0.56), "secondary"),
        (*_make_box(0.62, 0.32, 0.0, 0.44, 0.14, 0.56), "secondary"),
    ]
    # 7 arch voussoir wedge blocks along upper semicircular span
    for k in range(7):
        ang = math.pi * (0.12 + 0.76 * (k / 6.0))
        vx = -0.56 * math.cos(ang)
        vy = 0.36 + 0.56 * math.sin(ang)
        role = "accent" if k == 3 else "secondary"
        parts.append((*_make_box(vx, vy, 0.0, 0.24, 0.24, 0.44), role))
    return _merge_parts(parts)


def _build_gear_clockwork() -> dict[str, Any]:
    parts: list[tuple[np.ndarray, np.ndarray, str]] = [
        (*_make_prism(0.0, 0.0, 0.0, 0.68, 0.68, 0.24, sides=10), "secondary"),
        (*_make_prism(0.0, 0.0, 0.0, 0.24, 0.24, 0.34, sides=8), "accent"),
    ]
    # Rotate gear upright around X axis
    for k in range(10):
        ang = 2.0 * math.pi * k / 10.0
        parts.append((*_make_box(0.76 * math.cos(ang), 0.0, 0.76 * math.sin(ang), 0.22, 0.22, 0.22), "primary"))
    m = _merge_parts(parts)
    # Tilt gear so teeth silhouette is unmistakable from 3/4 view
    rx = math.radians(65.0)
    cx, sx = math.cos(rx), math.sin(rx)
    v = m["vertices"].copy()
    y_old, z_old = v[:, 1].copy(), v[:, 2].copy()
    v[:, 1] = y_old * cx - z_old * sx
    v[:, 2] = y_old * sx + z_old * cx
    m["vertices"] = v
    return m


def _build_planet_orbit() -> dict[str, Any]:
    pv, pf = _make_icosphere(radius=0.64, subdivisions=1, center=(0.0, 0.05, 0.0))
    rv, rf = _make_torus_ring(major_r=1.18, tube_r=0.075, segs=18, tilt_rad=0.45)
    mv, mf = _make_icosphere(radius=0.16, subdivisions=0, center=(1.05, 0.38, -0.35))
    return _merge_parts([(pv, pf, "primary"), (rv, rf, "secondary"), (mv, mf, "accent")])


def _build_crystal_lattice() -> dict[str, Any]:
    parts: list[tuple[np.ndarray, np.ndarray, str]] = [
        (*_make_prism(0.0, 0.0, 0.0, 0.42, 0.06, 1.38, sides=6), "primary"),
        (*_make_prism(-0.46, -0.20, 0.22, 0.30, 0.05, 0.92, sides=6), "secondary"),
        (*_make_prism(0.46, -0.25, -0.18, 0.28, 0.05, 0.84, sides=6), "accent"),
        (*_make_prism(0.0, -0.68, 0.0, 0.86, 0.92, 0.20, sides=6), "surface"),
    ]
    return _merge_parts(parts)


def _build_mountain_fault() -> dict[str, Any]:
    parts: list[tuple[np.ndarray, np.ndarray, str]] = [
        (*_make_box(-0.54, -0.35, 0.0, 0.88, 0.56, 0.92), "surface"),
        (*_make_box(0.48, -0.15, 0.0, 0.88, 0.72, 0.92), "primary"),
        (*_make_prism(0.42, 0.46, 0.05, 0.58, 0.06, 0.62, sides=5), "secondary"),
        (*_make_prism(-0.48, 0.22, -0.10, 0.50, 0.08, 0.52, sides=5), "surface"),
        (*_make_box(-0.03, -0.46, 0.02, 0.16, 0.76, 0.88), "accent"),
    ]
    return _merge_parts(parts)


def _build_lighthouse_lantern() -> dict[str, Any]:
    parts: list[tuple[np.ndarray, np.ndarray, str]] = [
        (*_make_prism(0.0, -0.86, 0.0, 0.72, 0.60, 0.24, sides=8), "surface"),
        (*_make_prism(0.0, -0.16, 0.0, 0.42, 0.28, 1.18, sides=8), "ink"),
        (*_make_prism(0.0, 0.48, 0.0, 0.40, 0.40, 0.12, sides=8), "primary"),
        (*_make_prism(0.0, 0.68, 0.0, 0.24, 0.24, 0.28, sides=8), "secondary"),
        (*_make_prism(0.0, 0.92, 0.0, 0.30, 0.02, 0.24, sides=8), "accent"),
    ]
    return _merge_parts(parts)


def _build_brain_prism() -> dict[str, Any]:
    lv, lf = _make_icosphere(radius=0.52, subdivisions=1, center=(-0.34, 0.05, 0.0))
    rv, rf = _make_icosphere(radius=0.52, subdivisions=1, center=(0.34, 0.05, 0.0))
    lv[:, 2] *= 1.25
    rv[:, 2] *= 1.25
    bv, bf = _make_box(0.0, 0.02, 0.0, 0.42, 0.26, 0.52)
    sv, sf = _make_prism(0.0, -0.52, -0.12, 0.24, 0.16, 0.56, sides=6)
    return _merge_parts([(lv, lf, "primary"), (rv, rf, "secondary"), (bv, bf, "accent"), (sv, sf, "surface")])


LOWPOLY_3D_MODELS: dict[str, dict[str, Any]] = {
    "lowpoly_earth_globe": _build_earth_globe(),
    "lowpoly_roman_arch": _build_roman_arch(),
    "lowpoly_gear_clockwork": _build_gear_clockwork(),
    "lowpoly_planet_orbit": _build_planet_orbit(),
    "lowpoly_crystal_lattice": _build_crystal_lattice(),
    "lowpoly_mountain_fault": _build_mountain_fault(),
    "lowpoly_lighthouse_lantern": _build_lighthouse_lantern(),
    "lowpoly_brain_prism": _build_brain_prism(),
}


def select_lowpoly_model(domain: str = "science", concept: str = "", narration: str = "", topic: str = "") -> str:
    """Deterministically choose the best semantic 3D mesh for a scene concept & episode topic."""
    dom = str(domain or "science").lower()
    primary_blob = f"{dom} {topic} {concept}".lower()
    full_blob = f"{primary_blob} {narration}".lower()

    def _pick(blob: str) -> str | None:
        if any(k in blob for k in ("ocean", "current", "climate", "weather", "coriolis", "thermohaline")):
            return "lowpoly_earth_globe"
        if any(k in blob for k in ("watchmaker", "clockmaker", "clock", "gear", "cog", "escapement")):
            return "lowpoly_gear_clockwork"
        if any(k in blob for k in ("lighthouse", "beacon", "lantern", "fog", "folklore", "skiff")):
            return "lowpoly_lighthouse_lantern"
        if any(k in blob for k in ("roman", "concrete", "arch", "aqueduct", "colosseum", "pozzolan", "pompeii")):
            return "lowpoly_roman_arch"
        if any(k in blob for k in ("planet", "orbit", "solar", "galaxy", "comet", "exoplanet", "telescope")):
            return "lowpoly_planet_orbit"
        if any(k in blob for k in ("crystal", "ice", "lattice", "molecule", "hydrogen", "mineral")):
            return "lowpoly_crystal_lattice"
        if any(k in blob for k in ("fault", "seismic", "earthquake", "tectonic", "volcano", "crust")):
            return "lowpoly_mountain_fault"
        if any(k in blob for k in ("brain", "neuron", "cognitive", "psychology", "bias", "perception", "memory")):
            return "lowpoly_brain_prism"
        if "history" in blob or "architecture" in blob:
            return "lowpoly_roman_arch"
        if "story" in blob or "letter" in blob or "harbor" in blob:
            return "lowpoly_gear_clockwork"
        return None

    chosen = _pick(primary_blob) or _pick(full_blob)
    if chosen:
        return chosen
    defaults = {
        "history": "lowpoly_roman_arch",
        "space": "lowpoly_planet_orbit",
        "story": "lowpoly_gear_clockwork",
        "psychology": "lowpoly_brain_prism",
        "phenomena": "lowpoly_mountain_fault",
        "geophysics": "lowpoly_mountain_fault",
        "oceanography": "lowpoly_earth_globe",
    }
    return defaults.get(dom, "lowpoly_earth_globe")


def render_lowpoly_3d_scene(
    im: Image.Image,
    model_name: str,
    palette: dict[str, str],
    t: float,
    *,
    camera_movement: str = "orbit",
    visual_stage: str = "establish",
    width: int = 720,
    height: int = 1280,
) -> dict[str, Any]:
    """Project & rasterize a faceted 3D low-poly model into `im` with stage-specific 3D camera framing."""
    mesh = LOWPOLY_3D_MODELS.get(model_name) or LOWPOLY_3D_MODELS["lowpoly_earth_globe"]
    verts = mesh["vertices"]
    faces = mesh["faces"]
    roles = mesh["face_roles"]

    u = max(0.0, min(1.0, float(t)))
    ease_u = u * u * (3.0 - 2.0 * u)

    # Stage-specific 3D framing (distance, pitch, yaw offset) so cutaway vs micro_mechanism
    # vs establish produce genuinely distinct 3D perspective & scale even on spherical meshes.
    stage_framing: dict[str, tuple[float, float, float]] = {
        "establish": (4.05, 15.0, 0.0),
        "zoom_detail": (3.25, 22.0, 28.0),
        "cutaway": (3.85, 38.0, -36.0),
        "force_flow": (3.45, 9.0, 48.0),
        "micro_mechanism": (2.55, -18.0, 84.0),
        "synthesis": (4.20, 26.0, 118.0),
    }
    base_dist, base_pitch, yaw_off = stage_framing.get(str(visual_stage or "establish"), (3.65, 17.0, 0.0))

    # True 3D camera orientation & dolly animation
    mv = str(camera_movement or "orbit").lower()
    if "pan_right" in mv:
        yaw_deg = yaw_off - 26.0 + 52.0 * ease_u
        pitch_deg = base_pitch + 4.0 * math.sin(ease_u * math.pi)
        dist = base_dist
    elif "push" in mv or "zoom" in mv:
        yaw_deg = yaw_off + 22.0 + 38.0 * ease_u
        pitch_deg = base_pitch + 6.0 * ease_u
        dist = max(2.2, base_dist - 0.65 * ease_u)
    else:
        yaw_deg = yaw_off + 18.0 + 68.0 * ease_u
        pitch_deg = base_pitch + 5.0 * math.sin(ease_u * math.pi)
        dist = max(2.2, base_dist - 0.22 * math.sin(ease_u * math.pi))

    ry = math.radians(yaw_deg)
    rx = math.radians(pitch_deg)
    cy, sy = math.cos(ry), math.sin(ry)
    cx, sx = math.cos(rx), math.sin(rx)

    # Rotate Y (yaw), then X (pitch)
    x1 = verts[:, 0] * cy + verts[:, 2] * sy
    y1 = verts[:, 1]
    z1 = -verts[:, 0] * sy + verts[:, 2] * cy

    x2 = x1
    y2 = y1 * cx - z1 * sx
    z2 = y1 * sx + z1 * cx

    z_cam = z2 + dist
    focal = min(width, height) * 0.92
    cx_px = width * 0.50
    cy_px = height * 0.49

    inv_z = focal / np.maximum(0.4, z_cam)
    sx_px = cx_px + x2 * inv_z
    sy_px = cy_px - y2 * inv_z  # +Y is up in world space, down on screen

    draw = ImageDraw.Draw(im, "RGBA")
    # Ground contact shadow ellipse underneath 3D subject
    sh_rx = int(width * (0.24 + 0.02 * math.sin(ease_u * math.pi)))
    sh_ry = int(height * 0.028)
    sh_cy = int(height * 0.65)
    draw.ellipse((cx_px - sh_rx, sh_cy - sh_ry, cx_px + sh_rx, sh_cy + sh_ry), fill=(5, 10, 18, 120))

    light_dir = np.array([0.48, 0.68, 0.55], dtype=np.float64)
    light_dir /= np.linalg.norm(light_dir)

    cam_verts = np.stack([x2, y2, z_cam], axis=1)
    tri_items: list[tuple[float, list[tuple[float, float]], tuple[int, int, int, int]]] = []
    for f_idx, tri in enumerate(faces):
        v0, v1, v2 = cam_verts[tri[0]], cam_verts[tri[1]], cam_verts[tri[2]]
        e1 = v1 - v0
        e2 = v2 - v0
        n = np.cross(e1, e2)
        n_len = float(np.linalg.norm(n))
        if n_len < 1e-8:
            continue
        n /= n_len
        # Backface cull: camera looks down +Z (camera at origin looking at z_cam > 0);
        # keep faces pointing toward camera or visible double-sided silhouettes if needed
        view_vec = -v0
        if float(np.dot(n, view_vec)) < -0.18 * float(np.linalg.norm(view_vec)):
            continue
        if float(np.dot(n, view_vec)) < 0:
            n = -n

        lambert = max(0.0, float(np.dot(n, light_dir)))
        shade = 0.42 + 0.78 * lambert
        role = roles[f_idx] if f_idx < len(roles) else "primary"
        base_rgb = _hex_rgb(palette.get(role, palette.get("primary", "#58a6c8")))
        fill_rgba = _shade_color(base_rgb, shade, alpha=250)
        z_avg = float((v0[2] + v1[2] + v2[2]) / 3.0)
        pts = [
            (float(sx_px[tri[0]]), float(sy_px[tri[0]])),
            (float(sx_px[tri[1]]), float(sy_px[tri[1]])),
            (float(sx_px[tri[2]]), float(sy_px[tri[2]])),
        ]
        tri_items.append((z_avg, pts, fill_rgba))

    # Painter's sort far-to-near
    tri_items.sort(key=lambda item: item[0], reverse=True)
    ink_rgba = (*_hex_rgb(palette.get("bg_top", "#0f1722")), 115)
    for _z, pts, fill_rgba in tri_items:
        draw.polygon(pts, fill=fill_rgba, outline=ink_rgba)

    return {
        "rendered_3d": True,
        "model_name": model_name,
        "vertices": int(len(verts)),
        "faces_total": int(len(faces)),
        "faces_drawn": int(len(tri_items)),
        "camera_yaw_deg": round(yaw_deg, 2),
        "camera_pitch_deg": round(pitch_deg, 2),
    }
