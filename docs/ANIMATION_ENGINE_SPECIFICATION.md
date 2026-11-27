# Animation Engine Specification (`lowpoly_3d.py`, `motion_vocabulary.py`, `planner.py`, `declarative_renderer.py`)

## Visual Mix Standard: 70% 2D Motion Graphics + 30% Genuine Low-Poly 3D
- **70% (`65–75%` of episode duration):** Clean 2D illustrated explainers, semantic diagrams, reusable motion vocabulary (`motion_vocabulary.py`), camera parallax, and time-bounded kinetic typography (`0.04 <= t <= 0.56`).
- **30% (`25–35%` of episode duration):** Genuine CPU-native 3D triangular mesh rendering (`production/water/semantic/lowpoly_3d.py`).

## Genuine 3D Rasterizer Architecture (No Fake Perspective)
`lowpoly_3d.py` renders actual 3D vertex/face triangle meshes via `numpy` + `PIL`:
1. **8 Curated Domain Models:** `lowpoly_earth_globe`, `lowpoly_roman_arch`, `lowpoly_gear_clockwork`, `lowpoly_planet_orbit`, `lowpoly_crystal_lattice`, `lowpoly_mountain_fault`, `lowpoly_lighthouse_lantern`, `lowpoly_brain_prism`.
2. **Real Camera & Projection:** 3D yaw/pitch rotation + dolly zoom + perspective division onto `720×1280` frames.
3. **Shading & Sorting:** Cross-product surface normals, backface culling, directional Lambertian flat shading, painter's Z-depth sort, and ground contact shadow.

## Contextual Asset Intelligence & Disambiguation
- `seed_default_asset_catalog(ai_lib)` populates 28 multi-pillar assets (recurring character Aria, 8 low-poly 3D assets, 17 domain 2D assets, 2 transitions).
- `disambiguate_domain_terms()` blocks polysemous terms such as `"quiet space"` or `"personal space"` from falsely pulling outer-space astronomy visuals.
