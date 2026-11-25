"""TerraMind Water 4.0 Evolution — Layer 2 Reusable Visual Asset Library & 18 Compositional Archetypes.

Separates reusable visual assets (environments, characters, scientific objects, props, lighting
presets, textures) from finished scene compositions so an episode can reuse consistent characters
and domain props across 30+ shots while keeping 100% unique scene compositions.

Zero external dependencies beyond Pillow + Python stdlib; 100% deterministic at any frame t.
"""
from __future__ import annotations

import math
from typing import Any

from PIL import ImageDraw

from production.water import illustrated_assets, illustrated_characters, scientific_visuals
from production.water.cinematic_2d import (
    CHARACTER_BIBLE,
    _arrow,
    _clamp01,
    _draw_city_skyline,
    _draw_roman_landscape,
    _draw_world_continents,
    _ease_expo_out,
    _ease_in_out,
    _ease_spring,
    _font,
    _glow,
    _hex,
    _lerp,
    _mix,
    _poly_prog,
    _rgba,
    _tag,
    _tl,
    draw_character_rig,
)

# ---------------------------------------------------------------------------
# Organized Reusable Asset Catalog (Layer 2)
# ---------------------------------------------------------------------------

ENVIRONMENT_ASSETS: dict[str, dict[str, Any]] = {
    "city_skyline_day":      {"label": "Modern City Street (Day)",      "mood": "urban",       "domains": ("earthquakes", "semiconductors", "universal")},
    "city_skyline_twilight": {"label": "Connected Twilight City",       "mood": "twilight",    "domains": ("semiconductors", "earthquakes", "universal")},
    "roman_hills":           {"label": "Mediterranean Hills & Aqueduct","mood": "historical",  "domains": ("roman_roads", "history")},
    "volcanic_ridge":        {"label": "Volcanic Mountain & Caldera",   "mood": "geological",  "domains": ("volcanoes", "earthquakes", "science")},
    "ocean_coast_abyss":     {"label": "Coastal Shelf & Deep Ocean",    "mood": "marine",      "domains": ("oceans", "volcanoes", "earthquakes", "science")},
    "science_lab_interior":  {"label": "Research Laboratory Bench",     "mood": "analytical",  "domains": ("semiconductors", "science", "technology", "psychology")},
    "cleanroom_fab":         {"label": "Semiconductor Cleanroom Fab",   "mood": "technical",   "domains": ("semiconductors", "technology")},
    "geology_canyon":        {"label": "Stratified Canyon Cutaway",     "mood": "geological",  "domains": ("earthquakes", "volcanoes", "roman_roads", "science")},
    "arctic_aurora_peaks":   {"label": "Polar Mountain Observatory",    "mood": "atmospheric", "domains": ("phenomena", "science")},
    "desert_dunes_horizon":  {"label": "Sunlit Desert Horizon",         "mood": "arid",        "domains": ("phenomena", "history", "science")},
    "forest_canopy":         {"label": "Temperate Forest Ecosystem",    "mood": "biological",  "domains": ("science", "phenomena")},
    "observatory_dome":      {"label": "Hilltop Science Observatory",   "mood": "cosmic",      "domains": ("science", "phenomena", "technology")},
    "neural_sanctuary":      {"label": "Calm Cognitive Space",          "mood": "mind",        "domains": ("psychology",)},
    "ancient_agora":         {"label": "Ancient Stone Plaza",           "mood": "historical",  "domains": ("roman_roads", "history")},
    "offshore_ocean_day":    {"label": "Offshore Ocean & Rig Sky",      "mood": "marine",      "domains": ("offshore_oil_gas", "energy")},
    "onshore_facility_day":  {"label": "Onshore Refinery & Plain",      "mood": "industrial",  "domains": ("offshore_oil_gas", "energy")},
    "subsurface_geology_cutaway": {"label": "Subsurface Rock Strata Cutaway", "mood": "geological", "domains": ("petroleum_reservoir", "earthquakes", "science")},
    "deep_space_earth_horizon":   {"label": "Deep Space & Earth Horizon",     "mood": "cosmic",     "domains": ("space_satellite", "space", "science")},
    "seismic_valley_surface":     {"label": "City Over Tectonic Crust",       "mood": "seismic",    "domains": ("earthquakes", "geology")},
    "control_room_console":       {"label": "Industrial Control Console",     "mood": "technical",  "domains": ("offshore_oil_gas", "energy", "technology")},
}

SCIENTIFIC_OBJECTS: dict[str, dict[str, Any]] = {
    "magma_chamber":     {"label": "Magma Chamber & Vent",       "keywords": ("magma", "lava", "volcano", "eruption", "mantle", "plume", "crater", "ash")},
    "tectonic_slab":     {"label": "Subducting Tectonic Slab",   "keywords": ("tectonic", "plate", "subduction", "crust", "fault", "earthquake", "rift")},
    "seismograph_drum":  {"label": "Seismograph Needle Drum",    "keywords": ("seismograph", "sensor", "measure", "wave", "tremor", "monitor", "detect", "predict")},
    "pressure_vessel":   {"label": "Pressurized Gas Chamber",    "keywords": ("pressure", "gas", "steam", "bubble", "dissolved", "expand", "explosive", "viscosity")},
    "crystal_lattice":   {"label": "Atomic Crystal Lattice",     "keywords": ("atom", "crystal", "silicon", "lattice", "mineral", "bond", "molecule", "electron")},
    "microchip_die":     {"label": "Processor Silicon Die",      "keywords": ("chip", "transistor", "circuit", "semiconductor", "switch", "processor", "logic")},
    "stone_strata":      {"label": "Engineered Stone Layers",    "keywords": ("stone", "layer", "road", "mortar", "concrete", "foundation", "basalt", "arch")},
    "groma_instrument":  {"label": "Surveying Groma & Compass",  "keywords": ("survey", "straight", "route", "map", "compass", "align", "navigate")},
    "ocean_trench":      {"label": "Mid-Ocean Ridge & Trench",   "keywords": ("ocean", "sea", "water", "trench", "hydrothermal", "island", "tsunami", "current")},
    "atmosphere_plume":  {"label": "Stratospheric Ash & Sky",    "keywords": ("volcanic", "ash", "aerosol", "stratospher", "eruption", "sulfur", "plume")},
    "neural_network":    {"label": "Cortical Synapse Web",       "keywords": ("brain", "neuron", "dream", "memory", "sleep", "emotion", "mind", "perception")},
    "prism_wave":        {"label": "Optical Wave & Spectrum",    "keywords": ("light", "wave", "spectrum", "color", "energy", "radiation", "heat", "thermal")},
    "soil_ecosystem":    {"label": "Fertile Volcanic Soil",      "keywords": ("soil", "fertile", "plant", "life", "forest", "farm", "ecosystem", "renew", "nutrient")},
    "city_resilience":   {"label": "Monitoring & Safety Grid",   "keywords": ("city", "people", "warning", "evacuat", "safe", "engineer", "modern", "protect", "alert")},
    **illustrated_assets.ILLUSTRATED_ASSET_CATALOG,
    **scientific_visuals.EXTENDED_SCIENTIFIC_OBJECTS,
}

try:
    from production.water import atlas_assets as _atlas_assets
    for _aid, _aspec in _atlas_assets.HERO_OBJECT_REGISTRY.items():
        SCIENTIFIC_OBJECTS[_aid] = {
            "label": _aspec["label"],
            "keywords": tuple(_aspec.get("topics") or ()),
            "domain": _aspec.get("domain"),
            "materials": list(_aspec.get("materials") or []),
            "reusable": True,
        }
except Exception:
    pass

CAMERA_ANGLES: tuple[str, ...] = (
    "wide_eye_level",
    "low_angle_hero",
    "high_angle_overview",
    "macro_closeup",
    "side_cross_section",
    "top_down_aerial",
    "over_shoulder_medium",
    "tilted_isometric_25d",
)

CHARACTER_STAGINGS: tuple[str, ...] = (
    "left_foreground",
    "right_foreground",
    "center_midground",
    "dual_dialogue",
    "observer_corner",
    "none_subject_focus",
)

LIGHTING_PRESETS: tuple[str, ...] = (
    "daylight_crisp",
    "golden_hour_warm",
    "subsurface_ember",
    "lab_cyan_glow",
    "twilight_cool",
    "storm_dramatic",
)

CHARACTER_STYLE_DEFAULT: str = "recurring_guide"

# Explicit human-story context signals that genuinely warrant a minimal silhouette character.
_HUMAN_CONTEXT_KEYWORDS: tuple[str, ...] = (
    "people", "person", "resident", "human", "humans", "engineer", "scientist",
    "observer", "viewer", "builder", "mason", "surveyor", "astronaut", "doctor",
    "patient", "traveler", "walk", "city street", "phone", "alert", "evacuat",
    "roman", "legion", "emperor", "soldier", "civilization", "worker",
)

# 32 Genuinely Distinct Cinematic Motion Composition Archetypes
# Rich Illustrated Explainer supports character-led, industrial, geological & cutaway scenes.
COMPOSITION_ARCHETYPES: tuple[dict[str, Any], ...] = (
    {"id": "establishing_horizon_pan",    "framing": "wide_env",    "angle": "wide_eye_level",       "cam": "pan_right",   "layout": "3plane_horizon",     "char_pref": True},
    {"id": "foreground_prop_macro",       "framing": "close_prop",  "angle": "macro_closeup",        "cam": "push_in",     "layout": "tabletop_focal",     "char_pref": False},
    {"id": "subsurface_strata_dive",      "framing": "cutaway",     "angle": "side_cross_section",   "cam": "tilt_down",   "layout": "vertical_strata",    "char_pref": False},
    {"id": "split_versus_compare",        "framing": "cutaway",     "angle": "wide_eye_level",       "cam": "push_in",     "layout": "dual_split_panel",   "char_pref": False},
    {"id": "character_cutaway_brief",     "framing": "medium_char", "angle": "over_shoulder_medium", "cam": "pan_left",    "layout": "char_plus_board",    "char_pref": True},
    {"id": "aerial_regional_map",         "framing": "aerial",      "angle": "top_down_aerial",      "cam": "pull_out",    "layout": "world_map_routes",   "char_pref": False},
    {"id": "microscopic_chamber_view",    "framing": "micro_macro", "angle": "macro_closeup",        "cam": "zoom_detail", "layout": "circular_lens",      "char_pref": False},
    {"id": "lab_instrument_readout",      "framing": "medium_char", "angle": "over_shoulder_medium", "cam": "track_focus", "layout": "console_waveform",   "char_pref": False},
    {"id": "proportional_scale_spheres",  "framing": "cutaway",     "angle": "high_angle_overview",  "cam": "pan_right",   "layout": "scale_orbs",         "char_pref": False},
    {"id": "sequential_layer_assembly",   "framing": "cutaway",     "angle": "side_cross_section",   "cam": "push_in",     "layout": "4tier_stack",        "char_pref": False},
    {"id": "isometric_25d_mechanism",     "framing": "cutaway",     "angle": "tilted_isometric_25d", "cam": "zoom_detail", "layout": "iso_block_vectors",  "char_pref": False},
    {"id": "causal_milestone_ribbon",     "framing": "aerial",      "angle": "high_angle_overview",  "cam": "pan_left",    "layout": "winding_ribbon",     "char_pref": False},
    {"id": "dynamic_action_midground",    "framing": "medium_char", "angle": "low_angle_hero",       "cam": "track_focus", "layout": "action_stage",       "char_pref": False},
    {"id": "atmospheric_flow_physics",    "framing": "wide_env",    "angle": "low_angle_hero",       "cam": "pan_right",   "layout": "sky_currents",       "char_pref": False},
    {"id": "radial_wave_emission",        "framing": "cutaway",     "angle": "top_down_aerial",      "cam": "pull_out",    "layout": "concentric_rings",   "char_pref": False},
    {"id": "handheld_device_scan",        "framing": "close_prop",  "angle": "over_shoulder_medium", "cam": "push_in",     "layout": "device_telemetry",   "char_pref": True},
    {"id": "perspective_corridor_travel", "framing": "wide_env",    "angle": "low_angle_hero",       "cam": "push_in",     "layout": "1pt_corridor",       "char_pref": False},
    {"id": "panoramic_resolution_outro",  "framing": "wide_env",    "angle": "high_angle_overview",  "cam": "pull_back",   "layout": "twilight_ensemble",  "char_pref": False},
    # Extended 14 Motion Compositions (19..32)
    {"id": "vertical_timeline_ladder",    "framing": "cutaway",     "angle": "wide_eye_level",       "cam": "tilt_down",   "layout": "spine_milestones",   "char_pref": False},
    {"id": "quadrant_matrix_4up",         "framing": "cutaway",     "angle": "top_down_aerial",      "cam": "zoom_detail", "layout": "four_cell_grid",     "char_pref": False},
    {"id": "orbital_trajectory_arc",      "framing": "aerial",      "angle": "high_angle_overview",  "cam": "pull_out",    "layout": "parabolic_arc",      "char_pref": False},
    {"id": "cutaway_dome_interior",       "framing": "cutaway",     "angle": "side_cross_section",   "cam": "push_in",     "layout": "hemisphere_shell",   "char_pref": False},
    {"id": "balance_fulcrum_scale",       "framing": "cutaway",     "angle": "wide_eye_level",       "cam": "pan_left",    "layout": "lever_equilibrium",  "char_pref": False},
    {"id": "energy_bar_spectrum",         "framing": "cutaway",     "angle": "high_angle_overview",  "cam": "pan_right",   "layout": "vertical_columns",   "char_pref": False},
    {"id": "funnel_convergence_flow",     "framing": "cutaway",     "angle": "side_cross_section",   "cam": "tilt_down",   "layout": "converging_chute",   "char_pref": False},
    {"id": "branching_decision_tree",     "framing": "aerial",      "angle": "top_down_aerial",      "cam": "pull_out",    "layout": "bifurcated_paths",   "char_pref": False},
    {"id": "dual_elevation_terrain",      "framing": "wide_env",    "angle": "side_cross_section",   "cam": "pan_right",   "layout": "high_low_profile",   "char_pref": False},
    {"id": "floating_callout_anatomy",    "framing": "micro_macro", "angle": "tilted_isometric_25d", "cam": "zoom_detail", "layout": "exploded_callouts",  "char_pref": False},
    {"id": "clockwork_cycle_wheel",       "framing": "cutaway",     "angle": "top_down_aerial",      "cam": "track_focus", "layout": "rotary_feedback",    "char_pref": False},
    {"id": "layered_radar_sweep",         "framing": "aerial",      "angle": "top_down_aerial",      "cam": "zoom_detail", "layout": "polar_radar_scope",  "char_pref": False},
    {"id": "spotlight_silhouette_stage",  "framing": "medium_char", "angle": "low_angle_hero",       "cam": "push_in",     "layout": "dramatic_cone",      "char_pref": True},
    {"id": "ribbon_wave_oscilloscope",    "framing": "cutaway",     "angle": "wide_eye_level",       "cam": "pan_left",    "layout": "tri_band_wave",      "char_pref": False},
)

ARCHETYPE_BY_ID: dict[str, dict[str, Any]] = {a["id"]: a for a in COMPOSITION_ARCHETYPES}


def should_include_character(
    narration: str,
    archetype_id: str,
    *,
    scene_character_mode: str = "none",
    char_shots_so_far: int = 0,
    total_shots: int = 24,
    character_style: str = CHARACTER_STYLE_DEFAULT,
    purpose: str = "mechanism",
) -> bool:
    """Decide whether a shot benefits from a recurring guide character or minimal context.

    Supports both ``recurring_guide`` (narrative guide when helpful, omitted on macro shots)
    and ``minimal`` (contextual silhouette <= 22%).
    """
    style = str(character_style or CHARACTER_STYLE_DEFAULT).lower()
    if style == "none":
        return False
    if style == "recurring_guide":
        return illustrated_characters.should_include_guide_character(
            narration,
            archetype_id,
            scene_character_mode=scene_character_mode,
            char_shots_so_far=char_shots_so_far,
            total_shots=total_shots,
            character_style=style,
            purpose=purpose,
        )
    max_char_shots = max(1, int(round(max(1, total_shots) * 0.22)))
    if char_shots_so_far >= max_char_shots:
        return False
    arch = ARCHETYPE_BY_ID.get(archetype_id) or {}
    low = str(narration or "").lower()
    has_human_cue = any(kw in low for kw in _HUMAN_CONTEXT_KEYWORDS)
    if str(scene_character_mode or "").lower() == "minimal_context" and (arch.get("char_pref") or has_human_cue):
        return True
    return bool(arch.get("char_pref") and has_human_cue)


def select_environment_for_topic(topic: str, narration: str, index: int = 0) -> str:
    """Pick a domain-appropriate reusable environment asset with zero cross-domain leakage."""
    top_low = str(topic or "").lower()
    low = f"{topic} {narration}".lower()
    if any(k in top_low for k in ("reservoir", "anticline", "porous", "caprock", "sandstone", "oil trapped")):
        pool = ("subsurface_geology_cutaway", "onshore_facility_day", "offshore_ocean_day", "control_room_console")
    elif any(k in top_low for k in ("offshore", "oil and gas", "oil & gas", "fpso", "subsea", "drilling", "wellhead", "separator", "petroleum", "pipeline")):
        pool = ("offshore_ocean_day", "onshore_facility_day", "subsurface_geology_cutaway", "control_room_console")
    elif any(k in top_low for k in ("satellite", "orbit", "space", "star", "planet", "galaxy", "black hole", "gravity", "cosmos", "astronomy", "rocket")):
        pool = ("deep_space_earth_horizon", "observatory_dome", "science_lab_interior")
    elif any(k in low for k in ("volcano", "volcanic", "magma", "lava", "eruption", "caldera")):
        pool = ("volcanic_ridge", "geology_canyon", "ocean_coast_abyss", "science_lab_interior", "observatory_dome", "city_skyline_twilight")
    elif any(k in low for k in ("earthquake", "seismic", "fault", "tectonic")):
        pool = ("seismic_valley_surface", "subsurface_geology_cutaway", "city_skyline_day", "geology_canyon", "science_lab_interior")
    elif any(k in low for k in ("rome", "roman", "ancient", "road", "empire", "via")):
        pool = ("roman_hills", "ancient_agora", "geology_canyon", "desert_dunes_horizon")
    elif any(k in low for k in ("semiconductor", "transistor", "silicon", "chip", "mosfet")):
        pool = ("cleanroom_fab", "science_lab_interior", "city_skyline_twilight", "city_skyline_day")
    elif any(k in low for k in ("ocean", "sea", "marine", "coral", "whale", "tide")):
        pool = ("ocean_coast_abyss", "offshore_ocean_day", "volcanic_ridge", "science_lab_interior", "arctic_aurora_peaks")
    elif any(k in low for k in ("dream", "sleep", "brain", "memory", "psycholog", "mind")):
        pool = ("neural_sanctuary", "science_lab_interior", "city_skyline_twilight", "forest_canopy")
    elif any(k in low for k in ("aurora", "sky", "space", "star", "planet", "galaxy", "black hole", "orbit", "satellite")):
        pool = ("deep_space_earth_horizon", "observatory_dome", "arctic_aurora_peaks", "science_lab_interior")
    else:
        pool = ("science_lab_interior", "forest_canopy", "city_skyline_day", "observatory_dome", "geology_canyon")
    return pool[index % len(pool)]


def select_domain_objects(topic: str) -> tuple[str, ...]:
    """Return ONLY domain-coherent scientific/industrial object assets for a given topic."""
    low = str(topic or "").lower()
    if any(k in low for k in ("bolt", "slab pull", "subduction", "spreading ridge", "tectonic plate", "oceanic slab")):
        return ("asset_hex_bolt", "asset_bathymetric_seabed", "asset_oceanic_slab")
    if any(k in low for k in ("water cycle", "ocean water", "fall back as rain", "evaporat", "condens", "rainfall", "watershed", "precipitation")):
        return (
            "asset_ocean_evaporation_surface",
            "asset_condensation_cumulus_cloud",
            "asset_rainfall_watershed_basin",
        )
    if any(k in low for k in ("reservoir", "anticline", "porous", "caprock", "oil trapped", "petroleum geology")):
        return (
            "petroleum_reservoir_cutaway", "reservoir_porous_rock_macro", "reservoir_drive_comparison",
            "drilling_rig_operation", "subsea_pipeline_flow", "oil_gas_separator", "control_room_comparison",
        )
    if any(k in low for k in ("offshore", "oil and gas", "oil & gas", "fpso", "subsea", "drilling", "wellhead", "separator", "petroleum", "pipeline")):
        return (
            "offshore_platform", "offshore_vs_onshore_pan", "drilling_rig_operation", "fpso_vessel",
            "subsea_wellhead_tree", "subsea_pipeline_flow", "oil_gas_separator", "turbine_generator", "control_room_comparison",
        )
    if any(k in low for k in ("satellite", "orbit", "space", "star", "planet", "galaxy", "cosmos", "universe", "black hole", "gravity", "relativity", "astronomy", "solar system", "eclipse", "moon", "mars", "comet", "supernova", "night sky", "rocket")):
        if "black hole" in low:
            return (
                "black_hole_accretion", "gravity_spacetime_well", "orbital_planetary_system",
                "illustrated_earth_satellite_orbit", "electromagnetic_wave_field", "force_vector_dynamics",
            )
        return (
            "illustrated_earth_satellite_orbit", "satellite_closeup_hardware", "orbital_swing_physics_analogy",
            "orbital_planetary_system", "gravity_spacetime_well", "force_vector_dynamics", "feedback_loop_equilibrium",
        )
    if any(k in low for k in ("dna", "rna", "gene", "cell", "evolution", "bacteria", "virus", "immune", "biology", "organism", "photosynthesis", "ecosystem", "species", "heart", "blood", "metabolism", "body")):
        return (
            "dna_double_helix", "cellular_mitosis_membrane", "molecular_reaction_chain",
            "soil_ecosystem", "neural_network", "feedback_loop_equilibrium",
        )
    if any(k in low for k in ("energy", "renewable", "solar", "wind", "fossil", "coal", "nuclear", "fusion", "power grid", "electricity", "turbine", "fuel")):
        return (
            "energy_flow_grid", "turbine_generator", "pressure_vessel", "electromagnetic_wave_field",
            "atmosphere_plume", "city_resilience", "feedback_loop_equilibrium",
        )
    if any(k in low for k in ("earthquake", "seismic", "tectonic", "fault")):
        return (
            "seismic_fault_rupture_illustrated", "seismic_particle_mechanics_illustrated",
            "seismic_station_seismograph_illustrated", "tectonic_slab", "seismograph_drum",
            "stone_strata", "city_resilience",
        )
    if any(k in low for k in ("volcano", "volcanic", "magma", "lava", "eruption", "caldera", "geolog")):
        return (
            "magma_chamber", "pressure_vessel", "tectonic_slab", "seismograph_drum",
            "stone_strata", "atmosphere_plume", "ocean_trench", "soil_ecosystem", "city_resilience",
        )
    if any(k in low for k in ("rome", "roman", "ancient", "road", "empire", "pyramid", "aqueduct", "history", "silk road", "printing", "century", "civilization", "renaissance", "dynasty")):
        return (
            "cinematic_era_timeline", "stone_strata", "groma_instrument", "city_resilience",
            "soil_ecosystem", "ocean_trench", "feedback_loop_equilibrium",
        )
    if any(k in low for k in ("semiconductor", "transistor", "silicon", "chip", "mosfet", "computer", "battery", "laser", "gps", "fiber", "encrypt", "artificial intelligence", "machine learning", "technology", "internet", "algorithm")):
        return (
            "microchip_die", "crystal_lattice", "optical_fiber_waveguide", "energy_flow_grid",
            "electromagnetic_wave_field", "prism_wave", "seismograph_drum", "city_resilience",
        )
    if any(k in low for k in ("physics", "force", "newton", "quantum", "magnet", "electric", "wave", "sound", "light", "photon", "chemistry", "molecule", "chemical", "reaction", "atom", "acid")):
        return (
            "force_vector_dynamics", "electromagnetic_wave_field", "molecular_reaction_chain",
            "crystal_lattice", "prism_wave", "gravity_spacetime_well", "energy_flow_grid",
        )
    if any(k in low for k in ("brain", "dream", "sleep", "memory", "deja vu", "mind", "psycholog", "yawn", "habit", "placebo", "emotion", "neuron", "bias", "decision")):
        return (
            "neural_network", "feedback_loop_equilibrium", "prism_wave", "seismograph_drum",
            "city_resilience", "crystal_lattice",
        )
    if any(k in low for k in ("ocean", "sea", "coral", "ice", "aurora", "mirage", "rainbow", "lightning", "storm", "weather", "climate", "cloud")):
        return (
            "atmosphere_plume", "ocean_trench", "prism_wave", "electromagnetic_wave_field",
            "pressure_vessel", "soil_ecosystem", "feedback_loop_equilibrium",
        )
    return (
        "feedback_loop_equilibrium", "force_vector_dynamics", "molecular_reaction_chain",
        "crystal_lattice", "prism_wave", "energy_flow_grid", "cinematic_era_timeline",
    )


def select_scientific_object(narration: str, topic: str, fallback_idx: int = 0) -> str:
    """Match a narration segment's concrete meaning to a domain-coherent scientific object asset."""
    domain_pool = select_domain_objects(topic)
    low = f"{narration} {topic}".lower()
    best_id = None
    best_score = 0
    for obj_id in domain_pool:
        spec = SCIENTIFIC_OBJECTS.get(obj_id) or {}
        hits = sum(2 if kw in narration.lower() else (1 if kw in low else 0) for kw in spec.get("keywords", ()))
        if hits > best_score:
            best_score = hits
            best_id = obj_id
    if best_id:
        return best_id
    return domain_pool[fallback_idx % len(domain_pool)]


def select_domain_characters(topic: str) -> tuple[str, str]:
    """Return primary & secondary recurring characters from CHARACTER_BIBLE / registry for any topic."""
    low = str(topic or "").lower()
    if any(k in low for k in ("offshore", "oil", "gas", "petroleum", "reservoir", "drilling", "pipeline", "fpso", "separator")):
        return illustrated_characters.select_guide_for_topic(topic)
    if any(k in low for k in ("satellite", "orbit", "space", "planet", "gravity", "astronomy", "rocket")):
        return ("aerospace_guide", "science_guide")
    if any(k in low for k in ("rome", "roman", "ancient", "empire", "egypt", "history")):
        return ("historical_guide", "roman_mason")
    if any(k in low for k in ("semiconductor", "transistor", "chip", "silicon", "computer", "battery", "ai")):
        return ("aerospace_guide", "geologist_guide")
    if any(k in low for k in ("earthquake", "volcano", "seismic", "tectonic", "geolog", "ocean", "climate")):
        return ("geologist_guide", "science_guide")
    return ("science_guide", "geologist_guide")


# ---------------------------------------------------------------------------
# Reusable Environment Layer Drawing
# ---------------------------------------------------------------------------

def draw_environment_layer(
    d: ImageDraw.ImageDraw,
    env_id: str,
    pal: dict[str, str],
    horizon_y: float,
    t: float,
    lighting: str = "daylight_crisp",
) -> None:
    """Draw a rich 3-plane illustrated environment from the Layer 2 Asset Library."""
    if env_id in (
        "offshore_ocean_day",
        "onshore_facility_day",
        "subsurface_geology_cutaway",
        "deep_space_earth_horizon",
        "seismic_valley_surface",
        "control_room_console",
    ):
        illustrated_assets.draw_illustrated_environment(d, env_id, pal, horizon_y, t, lighting)
        return
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    if env_id == "city_skyline_day":
        _draw_city_skyline(d, pal, horizon_y, t, shake=0.0, night=False)
    elif env_id == "city_skyline_twilight":
        _draw_city_skyline(d, pal, horizon_y, t, shake=0.0, night=True)
    elif env_id == "roman_hills":
        _draw_roman_landscape(d, pal, horizon_y, t)
    elif env_id == "volcanic_ridge":
        # Distant volcanic mountain silhouette + glowing summit crater + basalt foothills
        # Warm crater backlight halo
        _glow(d, 360, horizon_y - 210, 46, acc if lighting == "subsurface_ember" else sec)
        # Far volcanic cone
        cone = [
            (0, horizon_y), (110, horizon_y - 95), (295, horizon_y - 220),
            (330, horizon_y - 225), (360, horizon_y - 208), (390, horizon_y - 225),
            (425, horizon_y - 220), (610, horizon_y - 88), (720, horizon_y - 40),
            (720, horizon_y + 40), (0, horizon_y + 40),
        ]
        d.polygon(cone, fill=_mix(surf, "#1c1418", 0.45, 240), outline=_rgba(acc, 165))
        # Glowing lava rim & rising ash puffs
        d.ellipse((326, horizon_y - 228, 394, horizon_y - 204), fill=_rgba(acc, 235), outline=_rgba(sec, 230), width=2)
        for pk in range(5):
            pu = (t * 0.75 + pk * 0.2) % 1.0
            px = 360 + 44 * math.sin(pu * 4.0 + pk) + pu * 65
            py = horizon_y - 225 - pu * 140
            pr = 14 + pu * 28
            d.ellipse((px - pr, py - pr * 0.75, px + pr, py + pr * 0.75), fill=_rgba(pal["muted"], int(115 * (1.0 - pu))))
        # Basalt rocky foreground plane
        d.rectangle((0, horizon_y, 720, 960), fill=_rgba("#241c1d", 248))
        d.line((0, horizon_y, 720, horizon_y), fill=_rgba(acc, 175), width=3)
    elif env_id == "ocean_coast_abyss":
        # Sky glow + undulating ocean waves + deep trench water column
        _glow(d, 540, max(210, horizon_y - 160), 30, sec)
        d.rectangle((0, horizon_y, 720, 960), fill=_rgba("#0d2a3a", 245))
        for wl in range(4):
            wy = horizon_y + wl * 56
            pts = [(x, wy + (10 - wl * 1.5) * math.sin(x / 52.0 + t * (5.0 - wl) + wl)) for x in range(0, 740, 20)]
            d.line(pts, fill=_rgba(prim if wl % 2 == 0 else sec, 175 - wl * 28), width=3)
    elif env_id in ("science_lab_interior", "cleanroom_fab"):
        # Clean studio lab wall panels + glass observation window + grounded lab bench
        d.rectangle((48, 225, 672, horizon_y), fill=_mix(pal["bg_bot"], surf, 0.45, 220), outline=_rgba(prim, 150), width=2)
        for wx in range(120, 650, 140):
            d.line((wx, 225, wx, horizon_y), fill=_rgba(pal["grid"], 110), width=2)
        # Lab bench surface
        d.rectangle((0, horizon_y, 720, horizon_y + 34), fill=_mix(surf, ink, 0.18, 245))
        d.rectangle((0, horizon_y + 34, 720, 960), fill=_mix(pal["bg_top"], surf, 0.35, 248))
        d.line((0, horizon_y, 720, horizon_y), fill=_rgba(prim, 210), width=3)
    elif env_id == "geology_canyon":
        # Layered red-ochre canyon walls + sunlit sky + foreground sediment shelf
        canyon = [(0, horizon_y - 155), (175, horizon_y - 135), (245, horizon_y - 45),
                  (475, horizon_y - 45), (545, horizon_y - 150), (720, horizon_y - 165),
                  (720, horizon_y + 30), (0, horizon_y + 30)]
        d.polygon(canyon, fill=_mix(surf, "#452920", 0.55, 238), outline=_rgba(sec, 155))
        d.rectangle((0, horizon_y, 720, 960), fill=_rgba("#2c201c", 246))
        for sy in range(int(horizon_y + 50), 920, 70):
            d.line((0, sy, 720, sy), fill=_rgba(sec, 95), width=2)
    elif env_id == "arctic_aurora_peaks":
        # Shimmering aurora ribbons + jagged snow peaks
        for rk in range(3):
            pts = [(x, 275 + rk * 42 + 28 * math.sin(x / 85.0 + t * 4.0 + rk)) for x in range(20, 700, 18)]
            d.line(pts, fill=_rgba(prim if rk != 1 else acc, 165), width=8)
        peaks = [(0, horizon_y), (140, horizon_y - 145), (275, horizon_y - 65), (440, horizon_y - 175),
                 (595, horizon_y - 80), (720, horizon_y - 130), (720, horizon_y + 30), (0, horizon_y + 30)]
        d.polygon(peaks, fill=_mix(surf, ink, 0.25, 238), outline=_rgba(ink, 175))
        d.rectangle((0, horizon_y, 720, 960), fill=_rgba("#162533", 246))
    elif env_id == "observatory_dome":
        # Starry twilight ridge + science observatory dome with telescope slit
        for sj in range(24):
            sx = (sj * 97 + 41) % 690 + 15
            sy = 215 + (sj * 53) % int(max(60, horizon_y - 270))
            d.ellipse((sx - 2, sy - 2, sx + 2, sy + 2), fill=_rgba(ink, 175))
        dx, dy = 520, horizon_y
        d.chord((dx - 88, dy - 140, dx + 88, dy + 28), 180, 360, fill=_rgba(surf, 242), outline=_rgba(prim, 220), width=3)
        d.line((dx + 12, dy - 122, dx + 58, dy - 178), fill=_rgba(sec, 230), width=8)
        d.rectangle((0, horizon_y, 720, 960), fill=_rgba("#151c28", 246))
    elif env_id == "forest_canopy":
        # Layered pine silhouettes & meadow soil
        for tx, th in ((65, 130), (145, 155), (225, 115), (505, 145), (585, 165), (655, 125)):
            d.polygon([(tx, horizon_y - th), (tx - 38, horizon_y), (tx + 38, horizon_y)],
                      fill=_mix("#1a3b2e", surf, 0.35, 238), outline=_rgba(prim, 140))
        d.rectangle((0, horizon_y, 720, 960), fill=_rgba("#1e2d24", 246))
    else:
        # Sunlit desert / ancient agora / neural sanctuary fallback
        _glow(d, 560, max(225, horizon_y - 165), 26, sec)
        hills = [(0, horizon_y), (180, horizon_y - 95), (390, horizon_y - 50),
                 (580, horizon_y - 115), (720, horizon_y - 60), (720, horizon_y + 30), (0, horizon_y + 30)]
        d.polygon(hills, fill=_mix(pal["bg_bot"], surf, 0.65, 235))
        d.rectangle((0, horizon_y, 720, 960), fill=_mix(pal["bg_top"], surf, 0.45, 246))
        d.line((0, horizon_y, 720, horizon_y), fill=_rgba(prim, 185), width=3)


# ---------------------------------------------------------------------------
# Reusable Scientific Object Asset Renderer
# ---------------------------------------------------------------------------

def _draw_guide_or_rig(
    d: ImageDraw.ImageDraw,
    char_id: str,
    cx: float,
    foot_y: float,
    scale: float,
    t: float,
    *,
    action: str = "explaining",
    expression: str = "curious",
    facing: int = 1,
    prop: str | None = None,
    framing: str = "full_body",
) -> None:
    if char_id in illustrated_characters.ILLUSTRATED_CHARACTER_REGISTRY:
        illustrated_characters.draw_illustrated_guide(
            d, char_id, cx, foot_y, scale, t,
            framing=framing, view="three_quarter" if framing == "full_body" else "front",
            action=action, expression=expression, facing=facing, prop=prop,
        )
    else:
        draw_character_rig(
            d, char_id, cx, foot_y, scale, t,
            action=action, expression=expression, facing=facing, prop=prop,
        )


def draw_scientific_object(
    d: ImageDraw.ImageDraw,
    obj_id: str,
    cx: float,
    cy: float,
    scale: float,
    pal: dict[str, str],
    t: float,
    variant: str = "default",
) -> None:
    """Draw a recognizable illustrated or scientific object centered at (cx, cy)."""
    if obj_id in illustrated_assets.ILLUSTRATED_ASSET_CATALOG:
        from production.water import camera_engine
        target_draw = d
        if abs(cx - 360.0) > 20.0 or abs(cy - 540.0) > 20.0 or abs(scale - 1.0) > 0.12:
            target_draw = camera_engine.CameraVectorDraw(
                d, zoom=max(0.35, float(scale) * 0.72), dx=cx - 360.0, dy=cy - 540.0, cx=360.0, cy=540.0,
            )
        if illustrated_assets.draw_illustrated_industrial_object(target_draw, obj_id, pal, t, variant, cx=360.0, cy=540.0, scale=1.0):
            return
        if illustrated_assets.draw_illustrated_scientific_object(target_draw, obj_id, pal, t, variant, cx=360.0, cy=540.0, scale=1.0):
            return
    if scientific_visuals.draw_extended_scientific_object(d, obj_id, cx, cy, scale, pal, t):
        return
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    s = scale
    if obj_id == "magma_chamber":
        # Layered volcanic cutaway cone with rising magma conduit and glowing chamber
        d.polygon([(cx - 140 * s, cy + 80 * s), (cx - 28 * s, cy - 110 * s),
                   (cx + 28 * s, cy - 110 * s), (cx + 140 * s, cy + 80 * s)],
                  fill=_rgba("#38282b", 242), outline=_rgba(prim, 210))
        # Magma reservoir + rising conduit
        d.ellipse((cx - 88 * s, cy + 35 * s, cx + 88 * s, cy + 125 * s), fill=_rgba(acc, 238), outline=_rgba(sec, 230), width=3)
        rise_y = _lerp(cy + 45 * s, cy - 112 * s, _tl(t, 0.08, 0.72))
        d.rectangle((cx - 16 * s, rise_y, cx + 16 * s, cy + 60 * s), fill=_rgba(acc, 242))
        for k in range(5):
            bu = (t * 1.6 + k * 0.2) % 1.0
            _glow(d, cx + 8 * s * math.sin(bu * 9 + k), _lerp(cy + 65 * s, cy - 115 * s, bu), 6 * s, sec)
    elif obj_id == "pressure_vessel":
        # Pressurized magma/gas pocket showing dissolved gas bubbles expanding rapidly!
        d.rounded_rectangle((cx - 110 * s, cy - 105 * s, cx + 110 * s, cy + 105 * s), radius=22,
                            fill=_rgba("#3b1c22", 240), outline=_rgba(acc, 235), width=4)
        for k in range(8):
            bu = (t * 1.4 + k * 0.13) % 1.0
            bx = cx + ((k % 4) - 1.5) * 44 * s + 10 * math.sin(bu * 6 + k)
            by = _lerp(cy + 75 * s, cy - 75 * s, bu)
            br = (6 + 16 * bu) * s
            d.ellipse((bx - br, by - br, bx + br, by + br), fill=_rgba(sec, 130), outline=_rgba(ink, 225), width=2)
        _arrow(d, cx, cy - 108 * s, cx, cy - 155 * s, _rgba(acc, 245), width=6, head=14)
    elif obj_id == "tectonic_slab":
        # Angled subducting oceanic plate diving beneath continental plate melting into magma
        slide = 24 * s * _ease_in_out(t)
        d.polygon([(cx - 150 * s, cy - 45 * s), (cx - 10 * s + slide, cy - 45 * s),
                   (cx + 80 * s + slide, cy + 95 * s), (cx - 150 * s, cy + 45 * s)],
                  fill=_rgba("#1f4d63", 242), outline=_rgba(prim, 230))
        d.polygon([(cx - 10 * s, cy - 60 * s), (cx + 150 * s, cy - 60 * s),
                   (cx + 150 * s, cy + 35 * s), (cx + 35 * s, cy + 35 * s)],
                  fill=_rgba("#4a3a30", 242), outline=_rgba(sec, 225))
        _glow(d, cx + 48 * s, cy + 45 * s, 18 * s, acc)
        _arrow(d, cx - 115 * s, cy - 12 * s, cx - 25 * s, cy - 12 * s, _rgba(prim, 245), width=5, head=13)
    elif obj_id == "seismograph_drum":
        # Rotating seismograph cylinder + active red needle drawing live wave trace
        d.rounded_rectangle((cx - 130 * s, cy - 72 * s, cx + 130 * s, cy + 72 * s), radius=16,
                            fill=_rgba("#111b26", 245), outline=_rgba(prim, 235), width=3)
        pts = [(cx - 112 * s + k * (224 * s / 44), cy + (42 * s if 16 < k < 34 else 8 * s) * math.sin(k * 1.1 - t * 14.0)) for k in range(45)]
        tip = _poly_prog(d, pts, _tl(t, 0.05, 0.88, _ease_in_out), _rgba(sec, 245), width=3)
        if tip:
            _glow(d, tip[0], tip[1], 7 * s, acc)
    elif obj_id == "crystal_lattice":
        sp = 58 * s
        for r in range(-1, 2):
            for c in range(-1, 2):
                x, y = cx + c * sp, cy + r * sp
                if c < 1:
                    d.line((x, y, x + sp, y), fill=_rgba(prim, 180), width=3)
                if r < 1:
                    d.line((x, y, x, y + sp), fill=_rgba(prim, 180), width=3)
                d.ellipse((x - 14 * s, y - 14 * s, x + 14 * s, y + 14 * s),
                          fill=_rgba(sec if (r, c) == (0, 0) else surf, 240), outline=_rgba(ink, 225), width=2)
        _glow(d, cx + 72 * s * math.cos(t * 5.0), cy + 52 * s * math.sin(t * 5.0), 8 * s, sec)
    elif obj_id == "microchip_die":
        r = 88 * s
        for k in range(-2, 3):
            off = k * 30 * s
            d.line((cx + off, cy - r, cx + off, cy - r - 38 * s), fill=_rgba(prim, 200), width=3)
            d.line((cx + off, cy + r, cx + off, cy + r + 38 * s), fill=_rgba(sec, 200), width=3)
        d.rounded_rectangle((cx - r, cy - r, cx + r, cy + r), radius=12, fill=_rgba(surf, 245), outline=_rgba(prim, 240), width=4)
        p = 0.5 + 0.5 * math.sin(t * 10.0)
        d.rounded_rectangle((cx - r * 0.52, cy - r * 0.52, cx + r * 0.52, cy + r * 0.52), radius=6,
                            fill=_rgba(sec, int(110 + 115 * p)), outline=_rgba(ink, 225), width=2)
    elif obj_id == "atmosphere_plume":
        # Stratospheric eruption ash/aerosol umbrella spreading horizontally and deflecting sun rays!
        d.rectangle((cx - 18 * s, cy - 55 * s, cx + 18 * s, cy + 100 * s), fill=_rgba("#6a646b", 235))
        spread = _lerp(55 * s, 165 * s, _ease_in_out(t))
        d.ellipse((cx - spread, cy - 105 * s, cx + spread, cy - 35 * s), fill=_rgba("#8c838a", 225), outline=_rgba(ink, 190), width=2)
        for rx in (-85 * s, 0, 85 * s):
            _arrow(d, cx + rx, cy - 155 * s, cx + rx, cy - 105 * s, _rgba(sec, 235), width=4, head=10)
            _arrow(d, cx + rx, cy - 105 * s, cx + rx + 36 * s, cy - 145 * s, _rgba(prim, 215), width=3, head=9)
    elif obj_id == "soil_ecosystem":
        # Rich dark mineral soil nurturing vibrant sprouting plants
        d.rounded_rectangle((cx - 145 * s, cy + 25 * s, cx + 145 * s, cy + 110 * s), radius=12,
                            fill=_rgba("#3c2a1e", 245), outline=_rgba(sec, 200), width=3)
        grow = _tl(t, 0.08, 0.72, _ease_spring)
        for px in (-80 * s, 0, 80 * s):
            stem_h = 105 * s * grow
            d.line((cx + px, cy + 28 * s, cx + px, cy + 28 * s - stem_h), fill=_rgba("#4de0b2", 240), width=5)
            if grow > 0.35:
                lr = 22 * s * grow
                d.ellipse((cx + px - lr * 1.4, cy + 28 * s - stem_h - lr * 0.5, cx + px, cy + 28 * s - stem_h + lr * 0.5), fill=_rgba("#4de0b2", 230))
                d.ellipse((cx + px, cy + 28 * s - stem_h - lr * 0.9, cx + px + lr * 1.4, cy + 28 * s - stem_h + lr * 0.1), fill=_rgba(prim, 230))
    elif obj_id == "neural_network":
        nodes = [(cx - 95 * s, cy - 55 * s), (cx + 85 * s, cy - 65 * s), (cx, cy), (cx - 80 * s, cy + 68 * s), (cx + 92 * s, cy + 58 * s)]
        for i, n0 in enumerate(nodes):
            for n1 in nodes[i + 1:]:
                d.line((n0, n1), fill=_rgba(prim, 145), width=3)
        for ni, (nx, ny) in enumerate(nodes):
            _glow(d, nx, ny, (10 + 4 * math.sin(t * 7 + ni)) * s, sec if ni == 2 else prim)
    elif obj_id == "ocean_trench":
        d.polygon([(cx - 155 * s, cy - 25 * s), (cx - 42 * s, cy - 25 * s), (cx - 10 * s, cy + 95 * s), (cx - 155 * s, cy + 95 * s)],
                  fill=_rgba("#243b4a", 242), outline=_rgba(prim, 220))
        d.polygon([(cx + 42 * s, cy - 25 * s), (cx + 155 * s, cy - 25 * s), (cx + 155 * s, cy + 95 * s), (cx + 10 * s, cy + 95 * s)],
                  fill=_rgba("#243b4a", 242), outline=_rgba(prim, 220))
        _glow(d, cx, cy + 65 * s, 16 * s, acc)
        for k in range(4):
            bu = (t * 1.5 + k * 0.25) % 1.0
            _glow(d, cx + 14 * s * math.sin(bu * 8 + k), _lerp(cy + 65 * s, cy - 85 * s, bu), 6 * s, sec)
    else:
        # Clean stylized analytical lens & animated directional process prism
        r = 85 * s
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_rgba(surf, 235), outline=_rgba(prim, 235), width=4)
        for k in range(3):
            ang = t * 4.5 + k * (2 * math.pi / 3.0)
            _glow(d, cx + r * 0.55 * math.cos(ang), cy + r * 0.55 * math.sin(ang), 8 * s, sec if k == 0 else prim)
        _glow(d, cx, cy, 14 * s, acc)


# ---------------------------------------------------------------------------
# 18 Genuinely Distinct Compositional Archetype Renderer
# ---------------------------------------------------------------------------

def render_composed_archetype_shot(
    d: ImageDraw.ImageDraw,
    shot: dict[str, Any],
    pal: dict[str, str],
    t: float,
    shot_idx: int,
) -> None:
    """Render one unique narration-driven shot composed dynamically from Layer 2 assets."""
    arch = str(shot.get("archetype") or "establishing_horizon_pan")
    env_id = str(shot.get("environment") or "science_lab_interior")
    obj_id = str(shot.get("focal_object") or "magma_chamber")
    sec_obj_id = str(shot.get("secondary_object") or "seismograph_drum")
    lighting = str(shot.get("lighting_preset") or "daylight_crisp")
    staging = str(shot.get("character_staging") or "left_foreground")
    char = shot.get("character") or {}
    cid = str(char.get("id") or "")
    cact = str(char.get("action") or "explaining")
    cexpr = str(char.get("expression") or "curious")
    cprop = char.get("prop")
    tag_lbl = str(shot.get("visual_tag") or "").upper()[:32]

    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]

    if arch == "establishing_horizon_pan":
        draw_environment_layer(d, env_id, pal, 560, t, lighting)
        draw_scientific_object(d, obj_id, 385, 515, 0.92, pal, t)
        if cid:
            cx_c = _lerp(135, 195, t) if staging != "right_foreground" else _lerp(575, 515, t)
            _draw_guide_or_rig(d, cid, cx_c, 995, 1.08, t, action="introducing", expression=cexpr,
                               facing=1 if staging != "right_foreground" else -1, prop=cprop, framing="bust_foreground")

    elif arch == "foreground_prop_macro":
        # Intimate close-up tabletop / foreground stage with oversized focal illustrated object + guide
        draw_environment_layer(d, env_id, pal, 580, t, lighting)
        draw_scientific_object(d, obj_id, 420, 520, 1.08, pal, t)
        if cid:
            _draw_guide_or_rig(d, cid, 145, 995, 1.08, t, action="pointing_up", expression=cexpr, prop=cprop, framing="bust_foreground")
        if tag_lbl:
            _tag(d, 430, 815, tag_lbl, pal, alpha=230, accent=True)

    elif arch == "subsurface_strata_dive":
        # Rich geological or industrial subsurface cutaway (adapts to object/topic!)
        if obj_id in ("petroleum_reservoir_cutaway", "drilling_rig_operation", "subsea_wellhead_tree", "seismic_fault_rupture_illustrated"):
            draw_environment_layer(d, "subsurface_geology_cutaway" if env_id == "forest_canopy" else env_id, pal, 285, t, lighting)
            draw_scientific_object(d, obj_id, 360, 550, 0.96, pal, t)
        else:
            shift = _ease_in_out(t) * 110.0
            sy = 430 - shift
            draw_environment_layer(d, env_id, pal, sy, t, lighting)
            bands = [
                (0, 125, "#3a2c24", "SURFACE LAYER"),
                (125, 285, "#2b232a", "INTERMEDIATE ZONE"),
                (285, 455, "#241b26", "DEEP BEDROCK"),
                (455, 650, "#4c1d1c", "ACTIVE CORE SOURCE"),
            ]
            for b0, b1, col_h, blbl in bands:
                y0, y1 = sy + 20 + b0, sy + 20 + b1
                if y1 > 220 and y0 < 960:
                    d.rectangle((0, max(220, y0), 720, min(960, y1)), fill=_rgba(col_h, 245))
                    d.line((0, y0, 720, y0), fill=_rgba(sec, 135), width=2)
                    if 260 < (y0 + y1) / 2 < 860:
                        _tag(d, 535, (y0 + y1) / 2, blbl, pal, alpha=215)
            _poly_prog(d, [(320, sy + 600), (355, sy + 410), (310, sy + 230), (355, sy + 35)],
                       _tl(t, 0.10, 0.78), _rgba(acc, 245), width=10, arrow=True)
            _glow(d, 320, min(860, sy + 560), 22, acc)

    elif arch == "split_versus_compare":
        # Bold split-screen documentary contrast: Left state vs Right state
        d.rounded_rectangle((34, 280, 348, 835), radius=16, fill=_mix(pal["bg_top"], surf, 0.45, 240), outline=_rgba(prim, 225), width=3)
        d.rounded_rectangle((372, 280, 686, 835), radius=16, fill=_mix(pal["bg_top"], "#3d1f24", 0.50, 240), outline=_rgba(acc, 225), width=3)
        draw_scientific_object(d, obj_id, 191, 560, 0.84, pal, t)
        draw_scientific_object(d, sec_obj_id, 529, 560, 0.84, pal, t)
        _tag(d, 191, 325, obj_id.replace("_", " ").upper(), pal, alpha=230)
        _tag(d, 529, 325, sec_obj_id.replace("_", " ").upper(), pal, alpha=235, accent=True)

    elif arch == "character_cutaway_brief":
        # Recurring guide pointing clearly to a large framed technical cutaway or rich environment
        draw_environment_layer(d, env_id, pal, 580, t, lighting)
        char_left = (staging != "right_foreground")
        bx0, bx1 = (245, 682) if char_left else (38, 475)
        d.rounded_rectangle((bx0, 255, bx1, 745), radius=18, fill=_rgba(pal["bg_top"], 235), outline=_rgba(prim, 225), width=3)
        draw_scientific_object(d, obj_id, (bx0 + bx1) / 2, 505, 0.88, pal, t)
        if cid:
            cx_c = 138 if char_left else 582
            _draw_guide_or_rig(d, cid, cx_c, 995, 1.08, t, action="pointing_diagram", expression=cexpr,
                               facing=1 if char_left else -1, prop=cprop, framing="bust_foreground")
        if tag_lbl:
            _tag(d, (bx0 + bx1) / 2, 790, tag_lbl, pal, alpha=230)

    elif arch == "aerial_regional_map":
        # Top-down continental map with progressive arcs and glowing regional hotspots
        _draw_world_continents(d, pal, (24, 250, 696, 785), alpha=228)
        arcs = [
            [(135, 360), (205, 495), (250, 680)],
            [(555, 320), (620, 460), (615, 635)],
            [(345, 305), (365, 505), (355, 720)],
        ]
        prog = _tl(t, 0.08, 0.78)
        for ap in arcs:
            _poly_prog(d, ap, prog, _rgba(acc, 240), width=5, arrow=True)
            for px, py in ap:
                _glow(d, px, py, 7, sec)
        if tag_lbl:
            _tag(d, 360, 840, tag_lbl, pal, alpha=235, accent=True)

    elif arch == "microscopic_chamber_view":
        # Circular optical/microscope viewport focusing on animated atomic/micro physics
        cx, cy, rad = 360, 540, 245
        d.ellipse((cx - rad - 12, cy - rad - 12, cx + rad + 12, cy + rad + 12), fill=_rgba(surf, 185), outline=_rgba(prim, 235), width=5)
        d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=_rgba(pal["bg_top"], 245), outline=_rgba(sec, 180), width=2)
        draw_scientific_object(d, obj_id, cx, cy, 1.25, pal, t)
        # Subtle optical reticle ticks around rim
        for a_deg in range(0, 360, 45):
            a = math.radians(a_deg)
            d.line((cx + (rad - 18) * math.cos(a), cy + (rad - 18) * math.sin(a),
                    cx + rad * math.cos(a), cy + rad * math.sin(a)), fill=_rgba(prim, 200), width=3)
        if tag_lbl:
            _tag(d, 360, 840, tag_lbl, pal, alpha=230)

    elif arch == "lab_instrument_readout":
        # Scientific console screen + real-time rising telemetry curve + character monitoring
        d.rounded_rectangle((62, 260, 658, 560), radius=16, fill=_rgba("#0b1620", 245), outline=_rgba(prim, 230), width=3)
        for gy in (340, 410, 480):
            d.line((84, gy, 636, gy), fill=_rgba(pal["grid"], 120), width=1)
        pts = [(88 + k * 6.4, 410 + (62 * math.exp(-((k - 52) / 14.0) ** 2) + 12) * math.sin(k * 0.65 - t * 8.0)) for k in range(86)]
        tip = _poly_prog(d, pts, _tl(t, 0.04, 0.88, _ease_in_out), _rgba(sec, 248), width=4)
        if tip:
            _glow(d, tip[0], tip[1], 8, acc)
        # Lower indicator bars
        for bi in range(4):
            bw = int(95 * (0.45 + 0.5 * math.sin(t * 5.0 + bi)))
            d.rounded_rectangle((285, 610 + bi * 46, 285 + max(24, bw * 3), 638 + bi * 46), radius=6,
                                fill=_rgba(prim if bi % 2 == 0 else sec, 225))
        if cid:
            _draw_guide_or_rig(d, cid, 155, 840, 1.12, t, action="inspecting", expression="focused", prop=cprop or "clipboard")

    elif arch == "proportional_scale_spheres":
        # 3 progressive magnitude comparison spheres with crisp spacing
        base_y = 755
        d.line((170, base_y, 675, base_y), fill=_rgba(ink, 210), width=3)
        specs = [(230, 34, "MINOR", prim), (370, 74, "MAJOR", sec), (555, 128, "EXTREME", acc)]
        for si, (mx, mr, mlbl, col) in enumerate(specs):
            su = _tl(t, si * 0.18, 0.36, _ease_spring)
            r = max(10.0, mr * su)
            d.ellipse((mx - r, base_y - 34 - 2 * r, mx + r, base_y - 34), fill=_rgba(col, 160), outline=_rgba(ink, 230), width=3)
            _glow(d, mx, base_y - 34 - r, max(5.0, r * 0.18), col)
            _tag(d, mx, base_y + 30, mlbl, pal, alpha=int(235 * su), accent=(si == 2))
        if cid:
            _draw_guide_or_rig(d, cid, 98, 865, 0.96, t, action="pointing_diagram", expression="focused", prop=cprop or "clipboard")

    elif arch == "sequential_layer_assembly":
        # 4-tier progressive architectural / geological cutaway stack springing into place
        tiers = [
            (725, 815, "#4a3b34", "BASE LAYER"),
            (630, 725, "#634d42", "STRUCTURAL CORE"),
            (535, 630, "#7c6252", "ACTIVE INTERFACE"),
            (445, 535, "#9e8166", "SURFACE CROWN"),
        ]
        for li, (y0, y1, col_h, llbl) in enumerate(tiers):
            lu = _tl(t, li * 0.18, 0.32, _ease_spring)
            if lu < 0.05:
                continue
            dy = (1.0 - lu) * 65.0
            d.rounded_rectangle((82, y0 + dy, 638, y1 + dy), radius=10, fill=_rgba(col_h, 242), outline=_rgba(prim if li < 3 else sec, 230), width=3)
            _tag(d, 360, (y0 + y1) / 2 + dy, llbl, pal, alpha=int(235 * lu), accent=(li == 3))

    elif arch == "isometric_25d_mechanism":
        # 2.5D tilted isometric cutaway slab with live directional force/flow arrows
        cx, cy = 360, 560
        # Top diamond face + left/right depth walls
        top = [(cx, cy - 145), (cx + 235, cy - 35), (cx, cy + 75), (cx - 235, cy - 35)]
        left_w = [(cx - 235, cy - 35), (cx, cy + 75), (cx, cy + 205), (cx - 235, cy + 95)]
        right_w = [(cx + 235, cy - 35), (cx, cy + 75), (cx, cy + 205), (cx + 235, cy + 95)]
        d.polygon(left_w, fill=_mix(surf, "#000000", 0.30, 242), outline=_rgba(prim, 210))
        d.polygon(right_w, fill=_mix(surf, "#000000", 0.12, 242), outline=_rgba(sec, 210))
        d.polygon(top, fill=_rgba(surf, 245), outline=_rgba(ink, 230))
        draw_scientific_object(d, obj_id, cx, cy - 35, 0.82, pal, t)
        # Animated isometric force vectors
        _arrow(d, cx - 180, cy - 95, cx - 75, cy - 45, _rgba(acc, 245), width=6, head=14)
        _arrow(d, cx + 180, cy - 95, cx + 75, cy - 45, _rgba(sec, 245), width=6, head=14)
        if tag_lbl:
            _tag(d, cx, cy + 245, tag_lbl, pal, alpha=230, accent=True)

    elif arch == "causal_milestone_ribbon":
        # S-curve documentary causal sequence connecting 3 distinct progressive stages
        pts = [(145, 315), (545, 445), (175, 615), (555, 765)]
        tip = _poly_prog(d, pts, _tl(t, 0.05, 0.85), _rgba(prim, 240), width=6, arrow=True)
        labels = ("TRIGGER", "BUILDUP", "RELEASE", "IMPACT")
        for mi, ((mx, my), mlbl) in enumerate(zip(pts, labels)):
            mu = _tl(t, mi * 0.18, 0.28, _ease_spring)
            if mu > 0.05:
                r = 34 * mu
                d.ellipse((mx - r, my - r, mx + r, my + r), fill=_rgba(surf, 245), outline=_rgba(sec if mi == 2 else prim, 240), width=4)
                _glow(d, mx, my, 9 * mu, acc if mi == 2 else sec)
                _tag(d, mx, my + 50, mlbl, pal, alpha=int(230 * mu), accent=(mi == 2))
        if tip:
            _glow(d, tip[0], tip[1], 10, sec)

    elif arch == "dynamic_action_midground":
        # Dramatic midground action scene with consistent character actively interacting with environment
        draw_environment_layer(d, env_id, pal, 710, t, lighting)
        draw_scientific_object(d, obj_id, 505, 535, 0.92, pal, t)
        if cid:
            _draw_guide_or_rig(d, cid, 215, 745, 1.24, t, action=cact, expression=cexpr, prop=cprop)

    elif arch == "atmospheric_flow_physics":
        # Sky/atmosphere dynamics: sweeping streamlines, thermal plumes, or precipitation over terrain
        draw_environment_layer(d, env_id, pal, 735, t, lighting)
        for sl in range(6):
            sy_l = 275 + sl * 66
            pts = [(x, sy_l + 24 * math.sin(x / 72.0 - t * 6.5 + sl)) for x in range(30, 690, 20)]
            d.line(pts, fill=_rgba(prim if sl % 2 == 0 else sec, 195), width=4)
            pu = (t * 1.4 + sl * 0.17) % 1.0
            px = _lerp(50, 670, pu)
            py = sy_l + 24 * math.sin(px / 72.0 - t * 6.5 + sl)
            _glow(d, px, py, 7, sec if sl % 2 else prim)
        if tag_lbl:
            _tag(d, 360, 825, tag_lbl, pal, alpha=230)

    elif arch == "radial_wave_emission":
        # Top-down / cutaway radial wave emission with fast primary & slow secondary wavefronts
        cx, cy = 360, 560
        for rk in range(4):
            ru = (t * 1.25 + rk * 0.25) % 1.0
            r = 25 + ru * 310
            d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=_rgba(prim, int(235 * (1.0 - ru))), width=4)
        sr = 30 + _ease_in_out(t) * 235
        d.ellipse((cx - sr, cy - sr, cx + sr, cy + sr), outline=_rgba(acc, 235), width=7)
        draw_scientific_object(d, obj_id, cx, cy, 0.72, pal, t)
        if tag_lbl:
            _tag(d, 360, 275, tag_lbl, pal, alpha=235, accent=True)

    elif arch == "handheld_device_scan":
        # Close-up glowing tablet/field-scanner displaying live subject readout beside character
        draw_environment_layer(d, env_id, pal, 745, t, "twilight_cool")
        d.rounded_rectangle((285, 290, 635, 745), radius=28, fill=_rgba("#0c1622", 248), outline=_rgba(prim, 240), width=5)
        d.rounded_rectangle((305, 315, 615, 715), radius=18, fill=_rgba("#132233", 245))
        draw_scientific_object(d, obj_id, 460, 515, 0.85, pal, t)
        if tag_lbl:
            _tag(d, 460, 355, tag_lbl, pal, alpha=235, accent=True)
        if cid:
            _draw_guide_or_rig(d, cid, 145, 795, 1.18, t, action="holding_tablet", expression=cexpr, prop=cprop or "industrial_tablet")

    elif arch == "perspective_corridor_travel":
        # 1-point receding perspective path/corridor pulling the viewer forward into the landscape
        draw_environment_layer(d, env_id, pal, 565, t, lighting)
        d.polygon([(125, 920), (595, 920), (410, 565), (310, 565)], fill=_mix(surf, ink, 0.25, 245), outline=_rgba(prim, 225))
        for mk in range(5):
            mu = (t * 0.95 + mk * 0.20) % 1.0
            my = _lerp(575, 900, mu * mu)
            hw = _lerp(52, 235, mu * mu)
            d.line((360 - hw, my, 360 + hw, my), fill=_rgba(sec, int(190 * mu)), width=max(2, int(5 * mu)))
        if cid:
            _draw_guide_or_rig(d, cid, _lerp(280, 355, t), 785, 1.12, t, action="walking", expression=cexpr, prop=cprop)

    elif arch == "vertical_timeline_ladder":
        # Vertical glowing milestone ladder down left spine with alternating callout cards + animated focal object
        d.line((150, 245, 150, 865), fill=_rgba(prim, 225), width=6)
        prog_y = _lerp(245, 865, _ease_in_out(t))
        d.line((150, 245, 150, prog_y), fill=_rgba(sec, 248), width=8)
        _glow(d, 150, prog_y, 11, acc)
        milestones = [(285, "PHASE I", prim), (470, "PHASE II", sec), (655, "PHASE III", acc), (820, "OUTCOME", prim)]
        for mi, (my, mlbl, mcol) in enumerate(milestones):
            mu = _tl(t, mi * 0.16, 0.28, _ease_spring)
            d.ellipse((132, my - 18, 168, my + 18), fill=_rgba(mcol, 245), outline=_rgba(ink, 240), width=3)
            card_w = int(420 * max(0.2, mu))
            d.rounded_rectangle((196, my - 38, 196 + card_w, my + 38), radius=12,
                                fill=_mix(pal["bg_top"], surf, 0.52, 235), outline=_rgba(mcol, 220), width=3)
            if mu > 0.45:
                _tag(d, 196 + card_w // 2, my, mlbl, pal, alpha=int(235 * mu), accent=(mi == 2))
        draw_scientific_object(d, obj_id, 525, 470, 0.65, pal, t)

    elif arch == "quadrant_matrix_4up":
        # Crisp 2x2 comparative documentary quadrant matrix with animated highlight cursor
        cells = [
            (46, 255, 344, 535, obj_id, prim, "STATE A"),
            (376, 255, 674, 535, sec_obj_id, sec, "STATE B"),
            (46, 565, 344, 845, sec_obj_id, acc, "PROCESS"),
            (376, 565, 674, 845, obj_id, prim, "RESULT"),
        ]
        active_ci = int(t * 3.99) % 4
        for ci, (x0, y0, x1, y1, cid_obj, ccol, clbl) in enumerate(cells):
            is_act = (ci == active_ci)
            d.rounded_rectangle(
                (x0, y0, x1, y1), radius=16,
                fill=_mix(pal["bg_top"], surf, 0.58 if is_act else 0.30, 242),
                outline=_rgba(sec if is_act else ccol, 248 if is_act else 185),
                width=5 if is_act else 2,
            )
            draw_scientific_object(d, cid_obj, (x0 + x1) / 2, (y0 + y1) / 2 + 12, 0.62, pal, (t + ci * 0.25) % 1.0)
            _tag(d, (x0 + x1) / 2, y0 + 28, clbl, pal, alpha=235, accent=is_act)

    elif arch == "orbital_trajectory_arc":
        # Sweeping curved planetary/ballistic horizon arc with live moving body + tangent velocity vector
        d.ellipse((-180, 620, 900, 1480), fill=_mix(surf, pal["bg_top"], 0.42, 245), outline=_rgba(prim, 235), width=5)
        for st_i in range(18):
            sx = (st_i * 73 + shot_idx * 31) % 660 + 30
            sy = 220 + (st_i * 47) % 360
            d.ellipse((sx - 3, sy - 3, sx + 3, sy + 3), fill=_rgba(ink, 175))
        arc_pts = [(80 + k * 28, 560 - 255 * math.sin(math.pi * k / 20.0)) for k in range(21)]
        tip = _poly_prog(d, arc_pts, _tl(t, 0.04, 0.88), _rgba(sec, 248), width=6, arrow=True)
        if tip:
            _glow(d, tip[0], tip[1], 18, acc)
            draw_scientific_object(d, obj_id, tip[0], tip[1], 0.54, pal, t)
        if tag_lbl:
            _tag(d, 360, 815, tag_lbl, pal, alpha=235, accent=True)

    elif arch == "cutaway_dome_interior":
        # Architectural/scientific dome cutaway shell exposing live internal mechanism + character presenter
        d.chord((70, 260, 650, 860), start=180, end=360, fill=_mix(pal["bg_top"], surf, 0.55, 245), outline=_rgba(prim, 240), width=6)
        d.rectangle((70, 558, 650, 815), fill=_mix(pal["bg_top"], "#142030", 0.55, 246), outline=_rgba(prim, 235), width=4)
        draw_scientific_object(d, obj_id, 385, 565, 1.02, pal, t)
        if cid:
            _draw_guide_or_rig(d, cid, 165, 795, 1.08, t, action="looking_up", expression=cexpr, prop=cprop)
        if tag_lbl:
            _tag(d, 360, 855, tag_lbl, pal, alpha=235)

    elif arch == "balance_fulcrum_scale":
        # Dynamic equilibrium beam tilting smoothly with opposing force/mass spheres on left & right pans
        cx, cy = 360, 610
        tilt = 0.24 * math.sin(t * math.pi * 2.0 - 0.5)
        d.polygon([(cx, cy), (cx - 72, cy + 160), (cx + 72, cy + 160)], fill=_rgba(surf, 245), outline=_rgba(prim, 240), width=4)
        lx, ly = cx - 235 * math.cos(tilt), cy - 235 * math.sin(tilt)
        rx, ry = cx + 235 * math.cos(tilt), cy + 235 * math.sin(tilt)
        d.line((lx, ly, rx, ry), fill=_rgba(sec, 250), width=10)
        d.ellipse((cx - 18, cy - 18, cx + 18, cy + 18), fill=_rgba(acc, 248))
        draw_scientific_object(d, obj_id, lx, ly - 88, 0.68, pal, t)
        draw_scientific_object(d, sec_obj_id, rx, ry - 88, 0.68, pal, t)
        _tag(d, lx, ly + 42, "FORCE A", pal, alpha=230)
        _tag(d, rx, ry + 42, "FORCE B", pal, alpha=230, accent=True)
        if cid:
            _draw_guide_or_rig(d, cid, 585, 835, 0.96, t, action="explaining", expression=cexpr, facing=-1, prop=cprop)

    elif arch == "energy_bar_spectrum":
        # Bold vertical rising documentary data columns with glowing peak indicator & horizontal baseline
        base_y = 800
        d.line((68, base_y, 652, base_y), fill=_rgba(ink, 235), width=4)
        heights = [175, 290, 420, 345, 490, 260]
        cols = [prim, sec, acc, prim, acc, sec]
        for bi, (bh_max, bcol) in enumerate(zip(heights, cols)):
            bu = _tl(t, bi * 0.10, 0.42, _ease_spring)
            bh = max(24.0, bh_max * bu)
            bx0 = 86 + bi * 92
            d.rounded_rectangle((bx0, base_y - bh, bx0 + 64, base_y - 2), radius=8,
                                fill=_rgba(bcol, 228), outline=_rgba(ink, 225), width=2)
            _glow(d, bx0 + 32, base_y - bh, 8, bcol)
        draw_scientific_object(d, obj_id, 215, 345, 0.62, pal, t)
        if tag_lbl:
            _tag(d, 360, 848, tag_lbl, pal, alpha=235, accent=True)

    elif arch == "funnel_convergence_flow":
        # Converging funnel channel focusing dispersed inputs down into one intense concentrated output beam
        d.polygon([(85, 290), (635, 290), (420, 610), (300, 610)], fill=_mix(surf, pal["bg_top"], 0.42, 240), outline=_rgba(prim, 235), width=4)
        d.rectangle((300, 610, 420, 835), fill=_mix(pal["bg_top"], acc, 0.32, 245), outline=_rgba(acc, 240), width=4)
        for pi in range(9):
            pu = (t * 1.35 + pi * 0.11) % 1.0
            sx = _lerp(135 + (pi % 5) * 110, 360, _ease_in_out(min(1.0, pu * 1.4)))
            sy = _lerp(295, 815, pu)
            _glow(d, sx, sy, 9 if pu > 0.6 else 7, acc if pu > 0.6 else sec)
        draw_scientific_object(d, obj_id, 360, 425, 0.68, pal, t)
        if tag_lbl:
            _tag(d, 360, 868, tag_lbl, pal, alpha=235, accent=True)

    elif arch == "branching_decision_tree":
        # Bifurcating causal tree branching upward/downward from single root to 4 distinct outcome nodes
        root = (360, 315)
        mids = [(195, 525), (525, 525)]
        leaves = [(105, 745), (285, 745), (435, 745), (615, 745)]
        p1 = _tl(t, 0.04, 0.36)
        p2 = _tl(t, 0.34, 0.42)
        for m in mids:
            _poly_prog(d, [root, m], p1, _rgba(prim, 240), width=6, arrow=True)
        for idx_l, lv in enumerate(leaves):
            _poly_prog(d, [mids[idx_l // 2], lv], p2, _rgba(sec if idx_l % 2 else acc, 240), width=5, arrow=True)
            d.ellipse((lv[0] - 28, lv[1] - 28, lv[0] + 28, lv[1] + 28), fill=_rgba(surf, 245), outline=_rgba(sec, 235), width=3)
        draw_scientific_object(d, obj_id, root[0], root[1], 0.60, pal, t)
        for m in mids:
            d.ellipse((m[0] - 24, m[1] - 24, m[0] + 24, m[1] + 24), fill=_rgba(prim, 240), outline=_rgba(ink, 235), width=3)
        if tag_lbl:
            _tag(d, 360, 835, tag_lbl, pal, alpha=235)

    elif arch == "dual_elevation_terrain":
        # Split top/bottom elevation profile: high altitude / atmosphere above + deep basin below
        draw_environment_layer(d, env_id, pal, 535, t, lighting)
        d.rectangle((0, 535, 720, 920), fill=_mix(pal["bg_top"], "#0b1a2a", 0.65, 245))
        d.line((0, 535, 720, 535), fill=_rgba(sec, 245), width=5)
        draw_scientific_object(d, obj_id, 470, 385, 0.78, pal, t)
        draw_scientific_object(d, sec_obj_id, 260, 710, 0.80, pal, t)
        _arrow(d, 440, 470, 300, 635, _rgba(acc, 245), width=6, head=14)
        if cid:
            _draw_guide_or_rig(d, cid, 125, 520, 0.94, t, action="pointing_down", expression=cexpr, prop=cprop)

    elif arch == "floating_callout_anatomy":
        # Exploded central focal object with 4 radial leader lines & annotated technical callout badges
        cx, cy = 360, 555
        draw_scientific_object(d, obj_id, cx, cy, 1.18, pal, t)
        callouts = [
            (130, 315, cx - 72, cy - 68, "CORE"),
            (590, 315, cx + 72, cy - 68, "BOUNDARY"),
            (130, 795, cx - 72, cy + 68, "INPUT"),
            (590, 795, cx + 72, cy + 68, "OUTPUT"),
        ]
        for ci, (tx, ty, ax, ay, clbl) in enumerate(callouts):
            cu = _tl(t, ci * 0.14, 0.30)
            if cu > 0.05:
                _poly_prog(d, [(ax, ay), (tx, ty)], cu, _rgba(sec if ci % 2 else prim, 235), width=3)
                _glow(d, ax, ay, 6, acc)
                _tag(d, tx, ty, clbl, pal, alpha=int(235 * cu), accent=(ci == 3))

    elif arch == "clockwork_cycle_wheel":
        # Continuous 360-degree cyclic feedback ring with 4 rotating phase medallions
        cx, cy, R = 360, 555, 195
        d.ellipse((cx - R, cy - R, cx + R, cy + R), outline=_rgba(prim, 225), width=8)
        d.ellipse((cx - R + 28, cy - R + 28, cx + R - 28, cy + R - 28), outline=_rgba(pal["grid"], 165), width=2)
        draw_scientific_object(d, obj_id, cx, cy, 0.72, pal, t)
        for ni in range(4):
            ang = ni * (math.pi / 2.0) + t * 1.35
            nx, ny = cx + R * math.cos(ang), cy + R * math.sin(ang)
            d.ellipse((nx - 34, ny - 34, nx + 34, ny + 34), fill=_rgba(surf, 248), outline=_rgba(sec if ni % 2 else acc, 245), width=4)
            _glow(d, nx, ny, 9, sec if ni % 2 else acc)
        if tag_lbl:
            _tag(d, cx, cy + R + 68, tag_lbl, pal, alpha=235, accent=True)

    elif arch == "layered_radar_sweep":
        # Circular polar radar / sonar scope with rotating translucent sweep sector & tracked targets
        cx, cy, R = 360, 520, 235
        d.ellipse((cx - R, cy - R, cx + R, cy + R), fill=_rgba("#081722", 248), outline=_rgba(prim, 240), width=5)
        for frac in (0.33, 0.66):
            rr = int(R * frac)
            d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=_rgba(prim, 145), width=2)
        d.line((cx - R, cy, cx + R, cy), fill=_rgba(prim, 120), width=2)
        d.line((cx, cy - R, cx, cy + R), fill=_rgba(prim, 120), width=2)
        sweep_deg = int((t * 360.0 + shot_idx * 45) % 360)
        d.pieslice((cx - R, cy - R, cx + R, cy + R), start=sweep_deg - 42, end=sweep_deg, fill=_rgba(sec, 85))
        for ti in range(4):
            ta = math.radians(ti * 85 + 35)
            tr = R * (0.35 + 0.14 * ti)
            _glow(d, cx + tr * math.cos(ta), cy + tr * math.sin(ta), 9, acc if ti == 1 else sec)
        if cid:
            _draw_guide_or_rig(d, cid, 145, 835, 1.06, t, action="inspecting", expression="focused", prop=cprop or "clipboard")
        if tag_lbl:
            _tag(d, 445, 830, tag_lbl, pal, alpha=235, accent=True)

    elif arch == "spotlight_silhouette_stage":
        # Focused hero stage spotlighting illustrated object + recurring guide
        draw_environment_layer(d, env_id, pal, 580, t, lighting)
        draw_scientific_object(d, obj_id, 425, 520, 1.00, pal, t)
        if cid:
            _draw_guide_or_rig(d, cid, 175, 995, 1.08, t, action="pointing_up", expression=cexpr, prop=cprop, framing="bust_foreground")
        if tag_lbl:
            _tag(d, 360, 275, tag_lbl, pal, alpha=240, accent=True)

    elif arch == "ribbon_wave_oscilloscope":
        # Three stacked horizontal spectral wave ribbons oscillating at distinct frequencies + focal badge
        colors = (prim, sec, acc)
        labels = ("PRIMARY SIGNAL", "HARMONIC SHIFT", "RESONANCE PEAK")
        for wi in range(3):
            wy = 345 + wi * 185
            d.rounded_rectangle((44, wy - 68, 676, wy + 68), radius=14,
                                fill=_mix(pal["bg_top"], surf, 0.36 + wi * 0.08, 240),
                                outline=_rgba(colors[wi], 225), width=3)
            pts = [
                (66 + k * 12, wy + (36 - wi * 5) * math.sin(k * (0.35 + wi * 0.22) - t * (5.5 + wi * 2.5)))
                for k in range(50)
            ]
            d.line(pts, fill=_rgba(colors[wi], 248), width=5)
            _tag(d, 175, wy - 44, labels[wi], pal, alpha=225, accent=(wi == 2))
        draw_scientific_object(d, obj_id, 575, 530, 0.56, pal, t)

    else:  # panoramic_resolution_outro
        # Wide closing illustrated synthesis against domain environment with recurring guide
        draw_environment_layer(d, env_id, pal, 595, t, "daylight_crisp")
        draw_scientific_object(d, obj_id, 395, 495, 0.94, pal, t)
        if cid:
            _draw_guide_or_rig(d, cid, 155, 995, 1.10, t, action="thumbs_up", expression="satisfied", prop=cprop, framing="bust_foreground")
        if tag_lbl:
            _tag(d, 435, 835, tag_lbl, pal, alpha=230, accent=True)
