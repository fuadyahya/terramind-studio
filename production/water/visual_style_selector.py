"""TerraMind Visual Story Planner, Style Selector & Optional External Renderer Adapters.

Translates narration & storyboard shots into structured Section 4.1 **Visual Events**
(`subject`, `environment`, `primary_object`, `visual_event`, `interaction`,
`secondary_elements`, `character_role`, `camera_plan`, `animation_behavior`,
`render_backend`, `transition_relationship`) and selects the optimal rendering
module cleanly based on scene content and real verified host capabilities.
"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path
from typing import Any

from production.water import gpu_backend, illustrated_assets

# Maps keywords / objects to concrete animation behaviors (Section 3.3E)
_BEHAVIOR_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("drilling", ("drill", "bit", "wellbore", "penetrat", "borehole")),
    ("separating", ("separat", "three-phase", "gas cap", "water drive", "density", "divide")),
    ("transforming", ("particle", "longitudinal", "transverse", "p-wave", "s-wave", "phase", "convert", "transform")),
    ("flowing", ("flow", "pipeline", "travel", "stream", "riser", "pump", "circulat", "migrat", "wave")),
    ("pumping", ("pump", "pressure", "extract", "lift", "compress")),
    ("rotating", ("orbit", "spin", "rotat", "turbine", "angular momentum", "top", "rotor")),
    ("exploding", ("rupture", "snap", "erupt", "blast", "quake", "earthquake")),
    ("opening", ("unfold", "open", "valve", "expand", "cutaway", "reveal")),
    ("walking", ("walk", "deck", "facility", "explore", "arrive")),
    ("pointing", ("point", "show", "compare", "look", "explain", "introduce")),
    ("following", ("track", "follow", "along", "chase", "move across")),
)

_ILLUSTRATED_INDUSTRIAL_AND_SCIENTIFIC = frozenset(illustrated_assets.ILLUSTRATED_ASSET_CATALOG.keys())


def probe_optional_render_adapters() -> dict[str, dict[str, Any]]:
    """Accurately probe host availability of native and optional external render modules."""
    gpu_caps = gpu_backend.probe_gpu_capabilities()
    node_ok = bool(shutil.which("node"))
    chrome_ok = any(shutil.which(b) for b in ("chromium", "chromium-browser", "google-chrome"))
    pw_ok = importlib.util.find_spec("playwright") is not None
    manim_bin = shutil.which("manim")
    manim_pkg = importlib.util.find_spec("manim") is not None

    return {
        "illustrated_cartoon_2d": {
            "available": True,
            "mode": "native",
            "hardware": "cpu_vector_plus_opengl_shader" if gpu_caps["opengl_gpu_available"] else "cpu_vector",
            "license": "TerraMind Native",
        },
        "rough_sketch_2d": {
            "available": True,
            "mode": "native_rough_algorithm",
            "inspired_by": "rough-stuff/rough (MIT)",
            "hardware": "cpu_vector_plus_opengl_shader" if gpu_caps["opengl_gpu_available"] else "cpu_vector",
        },
        "scientific_diagram_2d": {
            "available": True,
            "mode": "native_vector_scientific",
            "hardware": "cpu_vector_plus_opengl_shader" if gpu_caps["opengl_gpu_available"] else "cpu_vector",
        },
        "opengl_gpu_shader": {
            "available": bool(gpu_caps["opengl_gpu_available"]),
            "mode": "mesa_d3d12_egl" if gpu_caps["opengl_gpu_available"] else "unavailable",
            "renderer": gpu_caps.get("gl_renderer"),
            "version": gpu_caps.get("gl_version"),
        },
        "manim_adapter": {
            "available": bool(manim_bin or manim_pkg),
            "mode": "subprocess_export" if (manim_bin or manim_pkg) else "fallback_to_native_2d",
            "binary": manim_bin,
            "license": "MIT",
        },
        "webgl_fluid_adapter": {
            "available": bool(node_ok and (chrome_ok or pw_ok)),
            "mode": "headless_browser_export" if (node_ok and (chrome_ok or pw_ok)) else "fallback_to_native_2d",
            "reason": "node/chromium/playwright not installed" if not (node_ok and (chrome_ok or pw_ok)) else "ready",
            "license": "MIT",
        },
        "three_quarks_adapter": {
            "available": bool(node_ok and (chrome_ok or pw_ok)),
            "mode": "headless_browser_export" if (node_ok and (chrome_ok or pw_ok)) else "fallback_to_native_2d",
            "reason": "node/chromium/playwright not installed" if not (node_ok and (chrome_ok or pw_ok)) else "ready",
            "license": "MIT",
        },
    }


def export_manim_scene_clip(
    script_path: Path,
    scene_class: str,
    out_mp4: Path,
    *,
    quality: str = "l",
) -> tuple[bool, str]:
    """Isolated modular adapter hook for ManimCommunity/manim when installed on host."""
    manim_bin = shutil.which("manim")
    if not manim_bin:
        return False, "manim binary not installed on host; native TerraMind 2D renderer active"
    try:
        proc = subprocess.run(
            [manim_bin, f"-q{quality}", "--format=mp4", "-o", str(out_mp4), str(script_path), scene_class],
            capture_output=True, text=True, timeout=120,
        )
        if proc.returncode == 0 and out_mp4.is_file():
            return True, f"Rendered Manim clip {out_mp4.name}"
        return False, proc.stderr.strip() or f"manim exited rc={proc.returncode}"
    except Exception as exc:
        return False, str(exc)


def select_animation_behavior(shot: dict[str, Any]) -> str:
    """Pick the primary physical animation behavior driving the shot's visual event."""
    text = (
        f"{shot.get('narration_segment') or ''} "
        f"{shot.get('visual_concept') or ''} "
        f"{shot.get('focal_object') or ''} "
        f"{shot.get('object_animation') or ''} "
        f"{shot.get('character_action') or ''}"
    ).lower()
    for behavior, kws in _BEHAVIOR_RULES:
        if any(kw in text for kw in kws):
            return behavior
    if shot.get("character"):
        return "pointing"
    return "flowing"


def select_visual_backend(shot: dict[str, Any], topic: str = "") -> dict[str, Any]:
    """Choose specialized rendering backend driven strictly by scene content (Section 8.1)."""
    adapters = probe_optional_render_adapters()
    rname = str(shot.get("shot_renderer") or "").lower()
    focal = str(shot.get("focal_object") or "").lower()
    text = f"{topic} {shot.get('narration_segment') or ''} {shot.get('visual_concept') or ''}".lower()

    requested = "illustrated_cartoon_2d"
    reason = "Primary Rich Illustrated 2D Cartoon Explainer object/environment scene"

    if focal == "seismic_particle_mechanics_illustrated" or any(k in text for k in ("hand-drawn", "sketch", "whiteboard", "longitudinal", "transverse")):
        requested = "rough_sketch_2d"
        reason = "Hand-drawn Rough-style annotated scientific diagram fits comparative particle mechanics"
    elif "equation" in text or "math" in text or "triangulat" in text:
        requested = "manim_adapter"
        reason = "Mathematical/geometric relation diagram requested"
    elif rname.startswith("legacy:") or (focal and focal not in _ILLUSTRATED_INDUSTRIAL_AND_SCIENTIFIC and not rname.startswith(("offshore_", "res_", "sat_", "eq_"))):
        requested = "scientific_diagram_2d"
        reason = "Complementing story with specialized vector scientific diagram"

    adapter_info = adapters.get(requested) or adapters["illustrated_cartoon_2d"]
    active = requested if adapter_info.get("available") else (
        "illustrated_cartoon_2d" if (focal in _ILLUSTRATED_INDUSTRIAL_AND_SCIENTIFIC or rname.startswith(("offshore_", "res_", "sat_", "eq_"))) else "scientific_diagram_2d"
    )
    fallback_note = None if active == requested else f"{requested} unavailable ({adapter_info.get('reason') or adapter_info.get('mode')}); seamlessly rendered via {active}"

    return {
        "requested_backend": requested,
        "active_backend": active,
        "gpu_postprocess": bool(adapters["opengl_gpu_shader"]["available"]),
        "gpu_renderer": adapters["opengl_gpu_shader"].get("renderer"),
        "reason": reason,
        "fallback_used": fallback_note,
    }


def _describe_interaction(focal: str, behavior: str, env_id: str) -> str:
    pairs = {
        "offshore_platform": "Steel jacket platform stands anchored into ocean floor while hydrocarbons rise up riser column",
        "drilling_rig_operation": "Rotary drill string spins tri-cone bit through sedimentary rock while mud carries cuttings upward",
        "subsea_pipeline_flow": "Cutaway pipeline valve opens and multiphase crude oil & gas slugs travel downstream",
        "oil_gas_separator": "Incoming wellstream enters horizontal drum and separates into distinct gas, oil, and water outlets",
        "fpso_vessel": "Floating FPSO vessel rides ocean waves while lifting hydrocarbons through flexible seabed risers",
        "illustrated_earth_satellite_orbit": "Detailed satellite glides along orbital arc balanced between inward Earth gravity and forward velocity",
        "satellite_closeup_hardware": "Unfolding gridded solar arrays power satellite payload while parabolic dish scans Earth horizon",
        "orbital_swing_physics_analogy": "Visual physics analogy connects everyday motion mechanics to frictionless orbital trajectories",
        "petroleum_reservoir_cutaway": "Trapped gas, crude oil, and water zones stratify under anticlinal caprock and flow up cased wellbore",
        "reservoir_porous_rock_macro": "Oil droplets and gas bubbles squeeze through microscopic sandstone pore channels under reservoir pressure",
        "seismic_fault_rupture_illustrated": "Tectonic stress locks rock strata until elastic snap radiates fast P-waves and shear S-waves to city buildings",
        "seismic_particle_mechanics_illustrated": "Annotated Rough-sketch rock blocks show push-pull P-wave vs sideways S-wave particle motion",
        "seismic_station_seismograph_illustrated": "Borehole sensor detects seismic arrival and traces live P/S spikes across rotating seismograph drum",
    }
    if focal in pairs:
        return pairs[focal]
    return f"{focal.replace('_', ' ')} interacts inside {env_id.replace('_', ' ')} via {behavior} motion"


def build_visual_event_plan(shot: dict[str, Any], topic: str = "") -> dict[str, Any]:
    """Build complete Section 4.1 Story-Driven Visual Event specification for one shot."""
    focal = str(shot.get("focal_object") or "illustrated_asset")
    env_id = str(shot.get("environment") or "illustrated_world")
    sec_obj = shot.get("secondary_object")
    behavior = select_animation_behavior(shot)
    backend = select_visual_backend(shot, topic)
    char = shot.get("character") if isinstance(shot.get("character"), dict) else None
    char_role = (
        f"{char.get('name')} ({char.get('role')} — {char.get('action')}, {char.get('expression')})"
        if char
        else "omitted (pure macro/mechanism clarity)"
    )
    interaction = _describe_interaction(focal, behavior, env_id)
    secondary = [f"env:{env_id}"]
    if sec_obj:
        secondary.append(f"secondary:{sec_obj}")
    if shot.get("kinetic_callout"):
        secondary.append("kinetic_callout")

    return {
        "subject": str(shot.get("main_subject") or topic or focal).strip(),
        "environment": env_id,
        "primary_object": focal,
        "visual_event": interaction,
        "interaction": interaction,
        "secondary_elements": secondary,
        "character_role": char_role,
        "camera_plan": dict(shot.get("camera") or {}),
        "animation_behavior": behavior,
        "render_backend": backend,
        "transition_relationship": {
            "transition_in": shot.get("transition_in"),
            "transition_reason": shot.get("transition_reason"),
            "transition_out": shot.get("transition_out"),
        },
    }
