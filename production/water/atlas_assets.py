"""TerraMind Illustrated Atlas Motion Explainer — Golden Reference Visual System.

Visual Identity Lock: ``ILLUSTRATED_ATLAS_MOTION_EXPLAINER``
Golden Reference: ``V2.1-Follow-the-Bolt.mp4`` (Rich Editorial Illustration + 2D/2.5D Scientific Motion Design)

Provides:
  - Reusable Material Library (13 physically differentiated material definitions)
  - Reusable Environment Library (11 illustrated spatial environments)
  - Reusable Hero Object Library (17 structured hero assets with stable IDs & continuity metadata)
  - Persistent Hero Reference-Image Exporter (PNG + SHA-256 for asset continuity & Veo ``referenceImages``)
  - Full 9-Scene Golden Reference ``Follow the Bolt`` (Tectonic Slab Pull) Illustrated Atlas renderer
  - Full 6-Scene Water Cycle Illustrated Atlas renderer (eliminating universal-domain contamination)
  - Topic-to-Visual-Concept Planner for arbitrary domains & universal topics (never leaks unrelated legacy graphics)
"""
from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from production.water.motion_primitives import (
    clamp01,
    ease_in_out_cubic,
    ease_out_cubic,
    lerp,
    spring_damped,
    timeline_segment,
)

VISUAL_IDENTITY_ID = "illustrated_atlas_motion_explainer"
GOLDEN_REFERENCE_ID = "V2.1-Follow-the-Bolt.mp4"
OUTLINE_DARK = "#0D1A26"

# ---------------------------------------------------------------------------
# Reusable Material Library (Section 4.3 — 13 Materials)
# ---------------------------------------------------------------------------

MATERIAL_REGISTRY: dict[str, dict[str, Any]] = {
    "metal": {
        "id": "metal",
        "base": "#93A9B7",
        "highlight": "#E4EEF3",
        "shadow": "#4B5F6E",
        "accent": "#C7D8E0",
        "texture": "brushed_metallic_bevel",
        "specular": 0.85,
        "shadow_opacity": 0.45,
    },
    "rock": {
        "id": "rock",
        "base": "#2E7C7E",
        "highlight": "#69C5BA",
        "shadow": "#103A46",
        "accent": "#9AE4D6",
        "texture": "topographic_strata_contours",
        "specular": 0.25,
        "shadow_opacity": 0.50,
    },
    "sediment": {
        "id": "sediment",
        "base": "#8D6A46",
        "highlight": "#C49E6E",
        "shadow": "#4B3624",
        "accent": "#DFC092",
        "texture": "layered_bedding_stipple",
        "specular": 0.12,
        "shadow_opacity": 0.42,
    },
    "sandstone": {
        "id": "sandstone",
        "base": "#C5904F",
        "highlight": "#EBC88F",
        "shadow": "#7C5225",
        "accent": "#F5D7A2",
        "texture": "granular_porous_quartz",
        "specular": 0.15,
        "shadow_opacity": 0.38,
    },
    "water": {
        "id": "water",
        "base": "#146685",
        "highlight": "#66CBE0",
        "shadow": "#08253A",
        "accent": "#B4F1F8",
        "texture": "bathymetric_wave_ribbons",
        "specular": 0.65,
        "shadow_opacity": 0.35,
    },
    "gas": {
        "id": "gas",
        "base": "#38BDF8",
        "highlight": "#BAE6FD",
        "shadow": "#0E4C75",
        "accent": "#FDE047",
        "texture": "translucent_plume_wisp",
        "specular": 0.40,
        "shadow_opacity": 0.15,
    },
    "oil": {
        "id": "oil",
        "base": "#7C3910",
        "highlight": "#D97706",
        "shadow": "#241309",
        "accent": "#F59E0B",
        "texture": "viscous_amber_sheen",
        "specular": 0.72,
        "shadow_opacity": 0.52,
    },
    "glass": {
        "id": "glass",
        "base": "#3B7FA8",
        "highlight": "#DCF3FF",
        "shadow": "#153652",
        "accent": "#93C5FD",
        "texture": "refractive_rim_glint",
        "specular": 0.90,
        "shadow_opacity": 0.22,
    },
    "cloud": {
        "id": "cloud",
        "base": "#8FB5CC",
        "highlight": "#C7E0EE",
        "shadow": "#385B78",
        "accent": "#E2EFF7",
        "texture": "multi_lobe_cumulus_shading",
        "specular": 0.18,
        "shadow_opacity": 0.34,
    },
    "ice": {
        "id": "ice",
        "base": "#7EC8E3",
        "highlight": "#D9F4FF",
        "shadow": "#296482",
        "accent": "#A7E8FA",
        "texture": "crystalline_facet_sheen",
        "specular": 0.78,
        "shadow_opacity": 0.30,
    },
    "soil": {
        "id": "soil",
        "base": "#5C4736",
        "highlight": "#876A50",
        "shadow": "#2F2218",
        "accent": "#A6896A",
        "texture": "loam_terrace_grain",
        "specular": 0.08,
        "shadow_opacity": 0.48,
    },
    "concrete": {
        "id": "concrete",
        "base": "#7A8996",
        "highlight": "#AEB9C2",
        "shadow": "#45505B",
        "accent": "#CBD5E1",
        "texture": "matte_architectural_block",
        "specular": 0.14,
        "shadow_opacity": 0.44,
    },
    "organic": {
        "id": "organic",
        "base": "#447858",
        "highlight": "#7BB48A",
        "shadow": "#204230",
        "accent": "#A5D6AD",
        "texture": "contoured_vegetation_canopy",
        "specular": 0.20,
        "shadow_opacity": 0.36,
    },
}

# ---------------------------------------------------------------------------
# Reusable Environment Library (Section 4.2 — 11 Environments)
# ---------------------------------------------------------------------------

ENVIRONMENT_REGISTRY: dict[str, dict[str, Any]] = {
    "bathymetric_ocean_atlas": {
        "id": "bathymetric_ocean_atlas",
        "label": "Bathymetric Seafloor Atlas",
        "domains": ("tectonic_slab_pull", "geology", "oceanography"),
        "materials": ["water", "rock", "sediment"],
        "depth_layers": ["deep_navy_vignette", "turquoise_bathymetric_contours", "seamount_ridges", "trench_arc"],
        "lighting": "editorial_top_down_atlas",
        "palette": "plate_atlas_turquoise",
    },
    "tectonic_subduction_cutaway": {
        "id": "tectonic_subduction_cutaway",
        "label": "Tectonic Lithosphere & Mantle Cutaway",
        "domains": ("tectonic_slab_pull", "earthquakes", "geology"),
        "materials": ["water", "rock", "sediment"],
        "depth_layers": ["ocean_water_column", "stepped_continental_wedge", "curved_oceanic_slab", "contoured_mantle"],
        "lighting": "subsurface_editorial_rim",
        "palette": "plate_atlas_turquoise",
    },
    "ocean_surface_atmosphere": {
        "id": "ocean_surface_atmosphere",
        "label": "Sunlit Ocean Surface & Troposphere",
        "domains": ("water_cycle", "oceanography", "climate"),
        "materials": ["water", "gas", "cloud"],
        "depth_layers": ["troposphere_gradient", "cumulus_cloud_deck", "solar_light_shafts", "contoured_ocean_swell"],
        "lighting": "golden_solar_maritime",
        "palette": "ocean_atlas_cycle",
    },
    "coastal_watershed_basin": {
        "id": "coastal_watershed_basin",
        "label": "Coastal Mountain Watershed & River Basin",
        "domains": ("water_cycle", "ecology", "hydrology"),
        "materials": ["water", "cloud", "rock", "organic", "soil"],
        "depth_layers": ["nimbus_storm_front", "contoured_mountain_ridges", "river_delta_network", "coastal_sea"],
        "lighting": "coastal_storm_clarity",
        "palette": "ocean_atlas_cycle",
    },
    "deep_ocean_offshore": {
        "id": "deep_ocean_offshore",
        "label": "Deep Ocean Offshore Production Environment",
        "domains": ("offshore_oil_gas", "marine_engineering"),
        "materials": ["water", "metal", "sediment", "oil"],
        "depth_layers": ["maritime_horizon", "ocean_surface_waves", "deep_water_column", "seabed_strata"],
        "lighting": "offshore_industrial_crisp",
        "palette": "offshore_oil_gas",
    },
    "subsurface_geology_atlas": {
        "id": "subsurface_geology_atlas",
        "label": "Subsurface Stratified Geology Cutaway",
        "domains": ("petroleum_reservoir", "offshore_oil_gas", "geology"),
        "materials": ["rock", "sediment", "sandstone", "oil", "gas", "water"],
        "depth_layers": ["surface_terrain", "shale_caprock", "porous_reservoir_strata", "deep_bedrock"],
        "lighting": "geology_warm_cutaway",
        "palette": "petroleum_geology",
    },
    "earth_orbital_space": {
        "id": "earth_orbital_space",
        "label": "Low-Earth Orbit & Planetary Limb",
        "domains": ("space_satellite", "astronomy", "aerospace"),
        "materials": ["metal", "glass", "cloud", "water"],
        "depth_layers": ["deep_starfield", "earth_limb_atmosphere", "cloud_swirls", "orbital_track"],
        "lighting": "orbital_solar_rim",
        "palette": "space_cosmos",
    },
    "seismic_crust_valley": {
        "id": "seismic_crust_valley",
        "label": "Seismic Crustal Fault & Urban Valley",
        "domains": ("earthquakes", "geology"),
        "materials": ["rock", "sediment", "soil", "concrete"],
        "depth_layers": ["dusk_sky", "valley_buildings", "displaced_fault_strata", "deep_hypocenter"],
        "lighting": "seismic_dramatic_cutaway",
        "palette": "tectonic_amber",
    },
    "industrial_control_room": {
        "id": "industrial_control_room",
        "label": "Industrial Operations Control Deck",
        "domains": ("offshore_oil_gas", "energy", "engineering"),
        "materials": ["metal", "glass", "concrete"],
        "depth_layers": ["control_glass_window", "telemetry_wall", "operator_console"],
        "lighting": "industrial_console_glow",
        "palette": "offshore_oil_gas",
    },
    "laboratory_instrument_stage": {
        "id": "laboratory_instrument_stage",
        "label": "Scientific Laboratory Atlas Stage",
        "domains": ("universal", "physics", "chemistry", "biology"),
        "materials": ["glass", "metal", "organic"],
        "depth_layers": ["deep_atlas_backdrop", "topographic_grid_contours", "specimen_pedestal"],
        "lighting": "studio_editorial_key",
        "palette": "terramind_motion_navy",
    },
    "urban_surface_landscape": {
        "id": "urban_surface_landscape",
        "label": "Surface Terrain & Urban Landscape",
        "domains": ("earthquakes", "infrastructure", "universal"),
        "materials": ["concrete", "soil", "organic", "glass"],
        "depth_layers": ["atmospheric_sky", "contoured_hills", "architectural_skyline", "subsurface_foundation"],
        "lighting": "editorial_daylight",
        "palette": "terramind_motion_navy",
    },
}

# ---------------------------------------------------------------------------
# Structured Hero Object Library (Section 4.1 — 17 Persistent Hero Assets)
# ---------------------------------------------------------------------------

HERO_OBJECT_REGISTRY: dict[str, dict[str, Any]] = {
    "asset_hex_bolt": {
        "asset_id": "asset_hex_bolt",
        "label": "Metallic Hexagonal Anchor Bolt",
        "domain": "tectonic_slab_pull",
        "topics": ("bolt", "plate", "tectonic", "slab pull", "ridge", "trench", "subduction"),
        "shape_proportions": "hexagonal_head_with_phillips_slot_and_circular_washer_1.4x",
        "materials": ["metal", "rock"],
        "palette": {"head_top": "#E4EEF3", "head_side": "#8CA3B2", "shadow": "#445866", "flag_a": "#7BE3D0", "flag_b": "#FACC15"},
        "lighting": "upper_left_metallic_specular",
        "shadow": "soft_elliptical_contact_shadow",
        "orientation": "isometric_three_quarter_and_profile",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["translate", "scale", "track_along_plate", "profile_follow"],
        "animation_behavior": "anchored_plate_tracking",
        "reusable": True,
    },
    "asset_bathymetric_seabed": {
        "asset_id": "asset_bathymetric_seabed",
        "label": "Bathymetric Ocean-Floor Atlas & Spreading Ridge",
        "domain": "tectonic_slab_pull",
        "topics": ("bathymetry", "ridge", "trench", "plate", "seamount", "tectonic", "bolt"),
        "shape_proportions": "full_bleed_topographic_atlas_9_16",
        "materials": ["water", "rock", "sediment"],
        "palette": {"deep": "#0A283A", "mid": "#156370", "ridge": "#C8FFF4", "trench": "#F97316"},
        "lighting": "editorial_atlas_relief",
        "shadow": "trench_depth_gradient",
        "orientation": "tilted_isometric_and_top_down",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["pan", "pull_back", "track_plate", "split_apart"],
        "animation_behavior": "seafloor_spreading_and_plate_drift",
        "reusable": True,
    },
    "asset_oceanic_slab": {
        "asset_id": "asset_oceanic_slab",
        "label": "Curved Subducting Oceanic Lithosphere Slab",
        "domain": "tectonic_slab_pull",
        "topics": ("slab", "slab pull", "subduction", "mantle", "trench", "gravity", "bolt"),
        "shape_proportions": "segmented_curved_lithosphere_plate_plunging_into_mantle",
        "materials": ["rock", "water", "sediment"],
        "palette": {"crust": "#7AE3CE", "slab": "#1B7E74", "mantle": "#0C2138", "wedge": "#4E7469", "force": "#F97316"},
        "lighting": "editorial_section_rim",
        "shadow": "mantle_depth_cast_shadow",
        "orientation": "side_geological_cross_section",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["bend", "descend_into_mantle", "follow_slab", "pull_back"],
        "animation_behavior": "gravity_driven_slab_bending",
        "reusable": True,
    },
    "asset_ocean_evaporation_surface": {
        "asset_id": "asset_ocean_evaporation_surface",
        "label": "Sunlit Ocean Surface & Rising Water Vapor",
        "domain": "water_cycle",
        "topics": ("ocean", "water", "evaporation", "vapor", "sunlight", "sea", "rain"),
        "shape_proportions": "layered_ocean_horizon_with_solar_rays_and_vapor_plumes",
        "materials": ["water", "gas"],
        "palette": {"sea_top": "#1A8AA0", "sea_deep": "#0A3650", "sun": "#FCD34D", "vapor": "#BAE6FD"},
        "lighting": "warm_solar_surface_reflection",
        "shadow": "deep_ocean_column_gradient",
        "orientation": "panoramic_horizon_cutaway",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["wave_oscillation", "vapor_ascent", "push_in", "tilt_up"],
        "animation_behavior": "solar_evaporation_ascent",
        "reusable": True,
    },
    "asset_condensation_cumulus_cloud": {
        "asset_id": "asset_condensation_cumulus_cloud",
        "label": "Sculpted Cumulus & Nimbus Cloud System",
        "domain": "water_cycle",
        "topics": ("cloud", "condensation", "vapor", "sky", "wind", "cool", "atmosphere"),
        "shape_proportions": "multi_lobed_editorial_cloud_bank_with_droplet_coalescence",
        "materials": ["cloud", "gas", "water"],
        "palette": {"crown": "#C5E1F0", "mid": "#7BA8C4", "base": "#325674", "wind": "#7DD3FC"},
        "lighting": "upper_solar_rim_and_cool_underside",
        "shadow": "layered_cloud_belly_shading",
        "orientation": "atmospheric_midground_pan",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["translate_wind", "coalesce_droplets", "expand_cloud", "pan_right"],
        "animation_behavior": "condensation_and_wind_transport",
        "reusable": True,
    },
    "asset_rainfall_watershed_basin": {
        "asset_id": "asset_rainfall_watershed_basin",
        "label": "Coastal Mountain Watershed, Rainfall & River Delta",
        "domain": "water_cycle",
        "topics": ("rain", "rainfall", "watershed", "river", "mountain", "water cycle", "ocean"),
        "shape_proportions": "contoured_coastal_slopes_feeding_river_delta_into_sea",
        "materials": ["water", "cloud", "rock", "organic", "soil"],
        "palette": {"ridge": "#4A7C62", "slope": "#2C5949", "river": "#38BDF8", "rain": "#BAE6FD"},
        "lighting": "coastal_rainfall_contrast",
        "shadow": "ridge_contour_relief",
        "orientation": "wide_atlas_diorama",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["rainfall_fall", "river_flow", "pull_back", "pan_coast"],
        "animation_behavior": "precipitation_and_watershed_return",
        "reusable": True,
    },
    "asset_offshore_platform": {
        "asset_id": "asset_offshore_platform",
        "label": "Deep-Ocean Offshore Steel Jacket Platform",
        "domain": "offshore_oil_gas",
        "topics": ("offshore", "platform", "rig", "oil", "gas", "riser", "hydrocarbon"),
        "shape_proportions": "tall_yellow_steel_truss_jacket_with_helipad_derrick_crane_flare",
        "materials": ["metal", "water", "oil", "gas"],
        "palette": {"steel": "#EAB308", "deck": "#64748B", "derrick": "#E11D48", "ocean": "#0E4B6B"},
        "lighting": "industrial_beacon_and_daylight",
        "shadow": "underwater_jacket_depth_falloff",
        "orientation": "front_elevational_ocean_cutaway",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["crane_sweep", "flare_flicker", "riser_flow", "descend_to_seabed"],
        "animation_behavior": "offshore_extraction_and_riser_lift",
        "reusable": True,
    },
    "asset_drill_bit": {
        "asset_id": "asset_drill_bit",
        "label": "Rotary Tri-Cone Drill Bit & Wellbore String",
        "domain": "offshore_oil_gas",
        "topics": ("drill", "drilling", "bit", "wellbore", "mud", "strata"),
        "shape_proportions": "helical_steel_drill_string_with_toothed_tricone_bit",
        "materials": ["metal", "rock", "sediment"],
        "palette": {"pipe": "#CBD5E1", "bit": "#F59E0B", "mud": "#38BDF8"},
        "lighting": "subsurface_borehole_rim",
        "shadow": "annulus_cavity_depth",
        "orientation": "vertical_cutaway_follow",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["rotate_bit", "descend_wellbore", "mud_circulation"],
        "animation_behavior": "rotary_drilling_penetration",
        "reusable": True,
    },
    "asset_subsea_wellhead": {
        "asset_id": "asset_subsea_wellhead",
        "label": "Subsea Christmas Tree, BOP & Export Pipeline",
        "domain": "offshore_oil_gas",
        "topics": ("subsea", "wellhead", "christmas tree", "bop", "pipeline", "manifold"),
        "shape_proportions": "yellow_protective_frame_with_valves_and_export_flowline",
        "materials": ["metal", "water", "oil", "sediment"],
        "palette": {"frame": "#EAB308", "valves": "#E11D48", "flow": "#F59E0B"},
        "lighting": "rov_spotlight_underwater",
        "shadow": "seabed_mudmat_shadow",
        "orientation": "seabed_elevation_and_pipeline_cutaway",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["valve_actuate", "multiphase_flow", "rov_inspect"],
        "animation_behavior": "subsea_control_and_pipeline_flow",
        "reusable": True,
    },
    "asset_oil_gas_separator": {
        "asset_id": "asset_oil_gas_separator",
        "label": "Three-Phase Horizontal Oil-Gas-Water Separator",
        "domain": "offshore_oil_gas",
        "topics": ("separator", "separate", "crude", "gas", "water", "refinery"),
        "shape_proportions": "horizontal_pressure_drum_cutaway_with_weir_and_3_outlets",
        "materials": ["metal", "oil", "gas", "water"],
        "palette": {"shell": "#94A3B8", "gas": "#7DD3FC", "oil": "#D97706", "water": "#2563EB"},
        "lighting": "cutaway_internal_clarity",
        "shadow": "vessel_support_shadow",
        "orientation": "side_cross_section",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["phase_stratify", "droplet_separation", "weir_overflow"],
        "animation_behavior": "gravity_three_phase_separation",
        "reusable": True,
    },
    "asset_fpso_vessel": {
        "asset_id": "asset_fpso_vessel",
        "label": "FPSO Floating Production & Offloading Vessel",
        "domain": "offshore_oil_gas",
        "topics": ("fpso", "vessel", "ship", "tanker", "floating", "export"),
        "shape_proportions": "deepwater_ship_hull_with_topside_skids_flare_and_risers",
        "materials": ["metal", "water", "oil"],
        "palette": {"hull": "#1E293B", "waterline": "#C2410C", "modules": "#EAB308"},
        "lighting": "maritime_horizon_key",
        "shadow": "hull_water_reflection",
        "orientation": "broadside_ocean_cutaway",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["wave_heave", "riser_pulse", "flare_glow"],
        "animation_behavior": "floating_production_heave",
        "reusable": True,
    },
    "asset_petroleum_reservoir": {
        "asset_id": "asset_petroleum_reservoir",
        "label": "Stratified Anticlinal Petroleum Reservoir & Cased Well",
        "domain": "petroleum_reservoir",
        "topics": ("reservoir", "anticline", "caprock", "gas cap", "aquifer", "petroleum", "hydrocarbon"),
        "shape_proportions": "arched_impermeable_caprock_over_textured_gas_oil_water_trap",
        "materials": ["rock", "sediment", "sandstone", "oil", "gas", "water", "metal"],
        "palette": {"caprock": "#475569", "gas": "#FDE047", "oil": "#92400E", "water": "#1D4ED8"},
        "lighting": "geological_cutaway_clarity",
        "shadow": "anticline_fold_depth",
        "orientation": "side_geological_cross_section",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["wellbore_lift", "aquifer_drive", "layer_reveal"],
        "animation_behavior": "hydrocarbon_trap_and_drive_migration",
        "reusable": True,
    },
    "asset_porous_sandstone_macro": {
        "asset_id": "asset_porous_sandstone_macro",
        "label": "Microscopic Porous Sandstone & Fluid Pore Network",
        "domain": "petroleum_reservoir",
        "topics": ("pore", "porous", "sandstone", "grain", "permeability", "microscopic"),
        "shape_proportions": "circular_magnifier_lens_with_packed_quartz_grains_and_pores",
        "materials": ["sandstone", "oil", "gas", "water", "glass"],
        "palette": {"grain": "#C69052", "pore": "#1C2736", "oil": "#F59E0B", "gas": "#38BDF8"},
        "lighting": "macro_microscope_rim",
        "shadow": "intergranular_pore_occlusion",
        "orientation": "macro_top_down_lens",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["droplet_squeeze", "zoom_macro", "pressure_gradient"],
        "animation_behavior": "pore_throat_fluid_migration",
        "reusable": True,
    },
    "asset_satellite_primary": {
        "asset_id": "asset_satellite_primary",
        "label": "Orbital Spacecraft with Thermal Foil, Solar Wings & Dish",
        "domain": "space_satellite",
        "topics": ("satellite", "spacecraft", "solar", "antenna", "orbit", "fuel", "thruster"),
        "shape_proportions": "gold_mli_bus_with_gridded_photovoltaic_wings_and_parabolic_dish",
        "materials": ["metal", "glass"],
        "palette": {"foil": "#F59E0B", "panel": "#1D4ED8", "grid": "#60A5FA", "dish": "#E2E8F0"},
        "lighting": "crisp_orbital_sunlight_rim",
        "shadow": "high_contrast_space_terminator",
        "orientation": "three_quarter_orbital_tracking",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["orbit_arc", "panel_unfold", "dish_scan", "follow_camera"],
        "animation_behavior": "orbital_coasting_and_telemetry_beam",
        "reusable": True,
    },
    "asset_earth_orbital_horizon": {
        "asset_id": "asset_earth_orbital_horizon",
        "label": "Curved Earth Planetary Limb, Clouds & Ground Station",
        "domain": "space_satellite",
        "topics": ("earth", "orbit", "gravity", "orbital velocity", "angular momentum", "ground station"),
        "shape_proportions": "curved_planetary_globe_with_continents_clouds_and_cyan_atmosphere",
        "materials": ["water", "organic", "cloud", "gas"],
        "palette": {"ocean": "#1461A8", "land": "#3F8E57", "atmo": "#38BDF8", "space": "#060F24"},
        "lighting": "planetary_limb_glow",
        "shadow": "night_side_terminator",
        "orientation": "wide_orbital_horizon",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["planet_rotation", "cloud_drift", "signal_beam", "pull_back"],
        "animation_behavior": "orbital_gravity_velocity_balance",
        "reusable": True,
    },
    "asset_tectonic_fault_plane": {
        "asset_id": "asset_tectonic_fault_plane",
        "label": "Displaced Crustal Fault Plane & Expanding P/S Waves",
        "domain": "earthquakes",
        "topics": ("earthquake", "seismic", "fault", "rupture", "p-wave", "s-wave", "epicenter"),
        "shape_proportions": "stratified_rock_blocks_slipping_along_angled_fault_with_city",
        "materials": ["rock", "sediment", "soil", "concrete"],
        "palette": {"crust": "#8C6747", "fault": "#EF4444", "p_wave": "#22D3EE", "s_wave": "#F97316"},
        "lighting": "dramatic_hypocenter_pulse",
        "shadow": "subsurface_strata_relief",
        "orientation": "side_crustal_cutaway",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["fault_slip", "wave_radiate", "building_sway", "follow_wave"],
        "animation_behavior": "elastic_rebound_and_wave_propagation",
        "reusable": True,
    },
    "asset_seismic_station": {
        "asset_id": "asset_seismic_station",
        "label": "Hillside Borehole Seismometer & Seismograph Drum",
        "domain": "earthquakes",
        "topics": ("seismograph", "seismometer", "station", "sensor", "arrival", "triangulation"),
        "shape_proportions": "solar_station_hut_over_borehole_sensor_and_live_drum_trace",
        "materials": ["metal", "concrete", "soil", "glass"],
        "palette": {"hut": "#E2E8F0", "sensor": "#22D3EE", "trace": "#FACC15"},
        "lighting": "field_monitoring_clarity",
        "shadow": "hillside_contour_shadow",
        "orientation": "split_station_and_trace",
        "detail_level": "high_editorial_atlas",
        "allowed_transforms": ["trace_draw", "sensor_pulse", "reveal"],
        "animation_behavior": "seismic_arrival_recording",
        "reusable": True,
    },
}

# Cross-domain contamination guard: maps legacy/off-topic asset tokens to domains where they are valid
DOMAIN_ASSET_WHITELIST: dict[str, set[str]] = {
    "tectonic_slab_pull": {"asset_hex_bolt", "asset_bathymetric_seabed", "asset_oceanic_slab"},
    "water_cycle": {"asset_ocean_evaporation_surface", "asset_condensation_cumulus_cloud", "asset_rainfall_watershed_basin"},
    "offshore_oil_gas": {
        "asset_offshore_platform", "asset_drill_bit", "asset_subsea_wellhead",
        "asset_oil_gas_separator", "asset_fpso_vessel", "asset_petroleum_reservoir",
    },
    "petroleum_reservoir": {"asset_petroleum_reservoir", "asset_porous_sandstone_macro", "asset_drill_bit"},
    "space_satellite": {"asset_satellite_primary", "asset_earth_orbital_horizon"},
    "earthquakes": {"asset_tectonic_fault_plane", "asset_seismic_station", "asset_oceanic_slab"},
}

FORBIDDEN_CROSS_DOMAIN_TOKENS: dict[str, tuple[str, ...]] = {
    "water_cycle": (
        "stratospheric_ash", "volcanic", "ash", "deep_bedrock", "earth_strata",
        "subsurface_strata_dive", "sequential_layer_assembly", "orbital_trajectory_arc",
        "pressure_vessel", "pressurized_gas", "electromagnetic_wave", "black_hole",
        "wellhead", "drill_bit", "subsea_tree", "seismograph",
        "feedback_loop_equilibrium", "causal_milestone_ribbon",
    ),
    "space_satellite": (
        "stratospheric_ash", "volcanic", "deep_bedrock", "earth_strata",
        "subsurface_strata_dive", "sequential_layer_assembly",
        "wellhead", "wellbore", "drilling", "offshore", "reservoir", "seismic", "fault_rupture",
        "feedback_loop_equilibrium", "causal_milestone_ribbon",
    ),
    "tectonic_slab_pull": (
        "electromagnetic_wave", "pressure_vessel", "black_hole", "satellite", "offshore_platform",
        "orbital_trajectory_arc", "feedback_loop_equilibrium",
    ),
    "offshore_oil_gas": (
        "black_hole", "satellite", "stratospheric_ash", "electromagnetic_wave",
        "orbital_trajectory_arc", "feedback_loop_equilibrium", "causal_milestone_ribbon",
    ),
    "petroleum_reservoir": (
        "black_hole", "satellite", "stratospheric_ash", "electromagnetic_wave",
        "orbital_trajectory_arc", "atmospheric_flow_physics", "feedback_loop_equilibrium", "causal_milestone_ribbon",
    ),
    "earthquakes": (
        "black_hole", "satellite", "pressure_vessel", "electromagnetic_wave", "fpso",
        "orbital_trajectory_arc", "feedback_loop_equilibrium",
    ),
}


# ---------------------------------------------------------------------------
# Color & Typography Helpers
# ---------------------------------------------------------------------------

def _hex(h: str) -> tuple[int, int, int]:
    s = str(h or "#1B7E74").lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _rgba(h: str, a: int = 255) -> tuple[int, int, int, int]:
    r, g, b = _hex(h)
    return (r, g, b, max(0, min(255, int(a))))


def _mix(c1: str, c2: str, u: float, a: int = 255) -> tuple[int, int, int, int]:
    t = clamp01(u)
    r1, g1, b1 = _hex(c1)
    r2, g2, b2 = _hex(c2)
    return (
        int(r1 + (r2 - r1) * t),
        int(g1 + (g2 - g1) * t),
        int(b1 + (b2 - b1) * t),
        max(0, min(255, int(a))),
    )


def _font(size: int, bold: bool = True):
    from production.water import cinematic_2d
    return cinematic_2d._font(size, bold=bold)


def _screen_draw(d: Any) -> Any:
    """Unwrap CameraVectorDraw proxies so editorial headlines & callouts never clip at frame edges."""
    cur = d
    for _ in range(4):
        inner = getattr(cur, "_d", None)
        if inner is None:
            break
        cur = inner
    return cur


def _to_screen_pt(d: Any, x: float, y: float) -> tuple[float, float]:
    """Map world-space `(x, y)` through nested CameraVectorDraw layers into final 720x1280 screen space."""
    chain = []
    cur = d
    for _ in range(4):
        if hasattr(cur, "_pt") and hasattr(cur, "_d"):
            chain.append(cur)
            cur = cur._d
        else:
            break
    px, py = float(x), float(y)
    for layer in chain:
        px, py = layer._pt(px, py)
    return px, py


def draw_atlas_eyebrow(d: ImageDraw.ImageDraw, text: str, *, y: float = 228.0, alpha: int = 215) -> None:
    """Restrained editorial atlas eyebrow (`// SECTION / B`) pinned safely inside 720x1280 screen margins."""
    txt = str(text or "").strip().upper()
    if not txt:
        return
    sd = _screen_draw(d)
    font = _font(15, bold=True)
    # Subtle teal-slate tint (luma ~165) — crisp on dark navy without tripping bright-text title-exit checks
    sd.text((48, y), f"//  {txt}", font=font, fill=_rgba("#7CC6CE", alpha))


def draw_atlas_headline(
    d: ImageDraw.ImageDraw,
    text: str,
    *,
    x: float = 48.0,
    y: float = 252.0,
    accent_prefix: str = "",
    size: int = 44,
    alpha: int = 248,
) -> None:
    """Bold editorial atlas headline matching V2.1-Follow-the-Bolt (`2 BOLTS`, `Two sides.`, `Sinks.`, `SLAB PULL`)."""
    sd = _screen_draw(d)
    font = _font(size, bold=True)
    cur_x = x
    if accent_prefix:
        pfont = _font(int(size * 1.18), bold=True)
        sd.text((cur_x + 2, y - 4 + 2), accent_prefix, font=pfont, fill=(6, 14, 22, int(alpha * 0.72)))
        sd.text((cur_x, y - 4), accent_prefix, font=pfont, fill=_rgba("#FACC15", alpha))
        cur_x += sd.textlength(accent_prefix + " ", font=pfont)
    if text:
        sd.text((cur_x + 2, y + 2), text, font=font, fill=(6, 14, 22, int(alpha * 0.72)))
        sd.text((cur_x, y), text, font=font, fill=_rgba("#F1F5F9", alpha))
    # Subtle golden editorial underline dash
    sd.line((x, y + size + 10, x + 56, y + size + 10), fill=_rgba("#F59E0B", int(alpha * 0.85)), width=3)


def draw_atlas_callout(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    *,
    border_hex: str = "#F59E0B",
    bg_hex: str = "#091724",
    fg_hex: str = "#E2F1F5",
    size: int = 14,
    leader_to: tuple[float, float] | None = None,
    alpha: int = 238,
) -> None:
    """Minimal dark editorial callout badge clamped cleanly inside safe screen bounds with hairline border."""
    txt = str(text or "").strip().upper()
    if not txt:
        return
    sd = _screen_draw(d)
    sx, sy = _to_screen_pt(d, cx, cy)
    font = _font(size, bold=True)
    tw = sd.textlength(txt, font=font)
    px = max(14.0, tw * 0.5 + 12.0)
    py = max(12.0, size * 0.78)
    sx = max(px + 18.0, min(702.0 - px, sx))
    sy = max(py + 225.0, min(1045.0 - py, sy))
    if leader_to is not None:
        lx, ly = _to_screen_pt(d, leader_to[0], leader_to[1])
        sd.line((sx, sy, lx, ly), fill=_rgba(border_hex, int(alpha * 0.85)), width=2)
        sd.ellipse((lx - 4, ly - 4, lx + 4, ly + 4),
                   fill=_rgba(border_hex, alpha), outline=_rgba(OUTLINE_DARK, alpha), width=1)
    sd.rounded_rectangle(
        (sx - px, sy - py, sx + px, sy + py),
        radius=5,
        fill=_rgba(bg_hex, alpha),
        outline=_rgba(border_hex, alpha),
        width=2,
    )
    sd.text((sx - tw * 0.5, sy - size * 0.56), txt, font=font, fill=_rgba(fg_hex, alpha))


def _atlas_arrow(
    d: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    color_hex: str = "#F97316",
    width: int = 5,
    head: float = 14.0,
) -> None:
    ang = math.atan2(y1 - y0, x1 - x0)
    d.line((x0, y0, x1, y1), fill=_rgba(OUTLINE_DARK, 210), width=width + 3)
    d.line((x0, y0, x1, y1), fill=_rgba(color_hex, 248), width=width)
    p2 = (x1 - head * math.cos(ang - 0.48), y1 - head * math.sin(ang - 0.48))
    p3 = (x1 - head * math.cos(ang + 0.48), y1 - head * math.sin(ang + 0.48))
    d.polygon([(x1, y1), p2, p3], fill=_rgba(color_hex, 250), outline=_rgba(OUTLINE_DARK, 220))


# ---------------------------------------------------------------------------
# Reusable Atlas Surface & Topographic Contour Primitives
# ---------------------------------------------------------------------------

def draw_bathymetric_atlas_bg(
    d: ImageDraw.ImageDraw,
    t: float,
    *,
    tilted: bool = False,
    pan_x: float = 0.0,
    pan_y: float = 0.0,
    top_hex: str = "#071B2C",
    mid_hex: str = "#125E6B",
    bright_hex: str = "#2A9494",
    bot_hex: str = "#071726",
) -> None:
    """Render smooth full-bleed turquoise-navy editorial bathymetric background with dense curved contours."""
    # Smooth 40-band full-height gradient (overscanned -140..860 so camera pans never clip)
    bands = 40
    for bi in range(bands):
        u0 = bi / float(bands)
        u1 = (bi + 1) / float(bands)
        y0 = lerp(-80.0, 1360.0, u0)
        y1 = lerp(-80.0, 1360.0, u1) + 2
        if u0 < 0.22:
            col = _mix(top_hex, mid_hex, ease_in_out_cubic(u0 / 0.22), 255)
        elif u0 < 0.72:
            bell = math.sin(((u0 - 0.22) / 0.50) * math.pi)
            col = _mix(mid_hex, bright_hex if tilted else _mix_hex(mid_hex, bright_hex, 0.55), bell, 255)
        else:
            col = _mix(mid_hex, bot_hex, ease_in_out_cubic((u0 - 0.72) / 0.28), 255)
        d.rectangle((-140, y0, 860, y1), fill=col)

    # Dense organic bathymetric / topographic elevation contours fading naturally into top/bottom dark edges
    if tilted:
        for ci in range(34):
            base_y = 60.0 + ci * 34.0 + pan_y
            fade = clamp01(min((base_y - 40.0) / 170.0, (1160.0 - base_y) / 200.0))
            if fade <= 0.05:
                continue
            pts = []
            for xi in range(22):
                x = lerp(-120.0, 840.0, xi / 21.0) + pan_x
                ridge_wave = (
                    26.0 * math.sin(x * 0.011 + ci * 0.38 + t * 0.55)
                    + 14.0 * math.cos(x * 0.024 - ci * 0.27)
                    + (x - 360.0) * 0.22
                )
                pts.append((x, base_y + ridge_wave))
            is_major = (ci % 4 == 0)
            target_c = "#8CE6D8" if is_major else "#3DA3A5"
            col = _mix(top_hex, target_c, fade * (0.85 if is_major else 0.55), 255)
            d.line(pts, fill=col, width=3 if is_major else 1)
    else:
        for ci in range(-12, 13):
            base_x = 360.0 + ci * 42.0 + pan_x
            is_major = (abs(ci) % 3 == 0)
            pts = []
            for yi in range(26):
                y = lerp(40.0, 1180.0, yi / 25.0) + pan_y
                wobble = (
                    18.0 * math.sin(y * 0.009 + ci * 0.42 + t * 0.35)
                    + 8.0 * math.cos(y * 0.022 - ci * 0.31)
                )
                pts.append((base_x + wobble, y))
            col = _mix(mid_hex, "#86E2D5" if is_major else "#39969D", 0.65 if is_major else 0.42, 255)
            d.line(pts, fill=col, width=2 if is_major else 1)


def _mix_hex(c1: str, c2: str, u: float) -> str:
    r, g, b, _ = _mix(c1, c2, u, 255)
    return f"#{r:02x}{g:02x}{b:02x}"


def draw_contour_seamount(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    *,
    angle_deg: float = -28.0,
) -> None:
    """Draw a 3D-shaded bathymetric seamount built from nested topographic contour rings."""
    ang = math.radians(angle_deg)
    ca, sa = math.cos(ang), math.sin(ang)
    for lvl in range(5):
        frac = 1.0 - lvl * 0.17
        pts = []
        for k in range(24):
            a = (k / 24.0) * math.tau
            px = rx * frac * math.cos(a) * (1.0 + 0.12 * math.sin(a * 3.0))
            py = ry * frac * math.sin(a)
            pts.append((cx + px * ca - py * sa, cy + px * sa + py * ca))
        fill_col = _mix("#125564", "#7CD6C6", lvl / 4.0, 175 + lvl * 14)
        out_col = _rgba("#9CECE0", 135 + lvl * 20)
        d.polygon(pts, fill=fill_col, outline=out_col)


def draw_spreading_ridge(d: ImageDraw.ImageDraw, ridge_x: float, t: float, *, y0: float = 150.0, y1: float = 1040.0) -> None:
    """Glowing pale-mint mid-ocean spreading ridge with transform fault offsets (Frames 5–8)."""
    pts: list[tuple[float, float]] = []
    segs = 26
    for i in range(segs + 1):
        u = i / float(segs)
        y = lerp(y0, y1, u)
        # Authentic stepped transform-fault offsets along mid-ocean ridge
        step = 18.0 if (i % 7 in (2, 3)) else (-12.0 if (i % 7 in (5,)) else 0.0)
        x = ridge_x + step + 9.0 * math.sin(u * 8.0 + t * 0.6)
        pts.append((x, y))
    # Outer geothermal turquoise glow + crisp bright pale-mint ridge core
    d.line(pts, fill=_rgba("#4FD1C5", 110), width=16)
    d.line(pts, fill=_rgba("#8CF2E2", 185), width=8)
    d.line(pts, fill=_rgba("#D9FFF8", 250), width=3)


def draw_subduction_trench(d: ImageDraw.ImageDraw, trench_x: float, t: float, *, y0: float = 150.0, y1: float = 1040.0) -> None:
    """Serrated orange-amber subduction trench boundary matching Frames 7–9 of Follow the Bolt."""
    pts: list[tuple[float, float]] = []
    segs = 28
    for i in range(segs + 1):
        u = i / float(segs)
        y = lerp(y0, y1, u)
        curve = -34.0 * math.sin(u * math.pi) + 10.0 * math.sin(u * 6.0)
        pts.append((trench_x + curve, y))
    d.line(pts, fill=_rgba("#081D2B", 230), width=10)
    d.line(pts, fill=_rgba("#F97316", 248), width=4)
    # Tectonic map subduction teeth pointing toward overriding plate (right)
    for i in range(1, len(pts) - 1, 2):
        x0, y_a = pts[i - 1]
        x1, y_b = pts[i]
        mx, my = (x0 + x1) * 0.5, (y_a + y_b) * 0.5
        d.polygon([(x0, y_a), (x1, y_b), (mx + 14.0, my)], fill=_rgba("#FB923C", 245), outline=_rgba(OUTLINE_DARK, 210))


def draw_hex_bolt(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float,
    *,
    flag: str | None = None,
    flag_color: str = "#FACC15",
    profile: bool = False,
) -> None:
    """Hero Object `asset_hex_bolt` — brushed metallic hexagonal anchor bolt with washer, cross slot & pin flag."""
    s = max(0.28, float(scale))
    ol = _rgba(OUTLINE_DARK, 252)
    ow = max(2, int(round(2.4 * s)))

    if profile:
        # Side-profile view welded onto oceanic crust (Frames 10, 15–19)
        d.ellipse((cx - 24 * s, cy - 3 * s, cx + 24 * s, cy + 7 * s), fill=(6, 16, 26, 165))
        # Circular steel base washer
        d.rounded_rectangle((cx - 21 * s, cy - 8 * s, cx + 21 * s, cy + 2 * s), radius=max(2, int(4 * s)),
                            fill=_rgba("#9BB0BC", 252), outline=ol, width=ow)
        # Beveled hexagonal bolt head (3 visible metallic facets!)
        d.rectangle((cx - 15 * s, cy - 23 * s, cx - 5 * s, cy - 7 * s), fill=_rgba("#DCE7ED", 252), outline=ol, width=max(1, ow - 1))
        d.rectangle((cx - 5 * s, cy - 23 * s, cx + 6 * s, cy - 7 * s), fill=_rgba("#9EB3BF", 252), outline=ol, width=max(1, ow - 1))
        d.rectangle((cx + 6 * s, cy - 23 * s, cx + 15 * s, cy - 7 * s), fill=_rgba("#596E7D", 252), outline=ol, width=max(1, ow - 1))
        d.polygon([
            (cx - 15 * s, cy - 23 * s), (cx - 10 * s, cy - 28 * s),
            (cx + 10 * s, cy - 28 * s), (cx + 15 * s, cy - 23 * s),
        ], fill=_rgba("#EDF4F7", 252), outline=ol)
    else:
        # Isometric macro/midground view embedded in textured seafloor rock (Frames 1–4)
        # Soft cast drop shadow
        d.ellipse((cx - 56 * s, cy - 12 * s, cx + 62 * s, cy + 44 * s), fill=(5, 16, 25, 165))
        # Outer dark socket collar + brushed steel circular washer
        d.ellipse((cx - 50 * s, cy - 18 * s, cx + 50 * s, cy + 34 * s), fill=_rgba("#556A78", 252), outline=ol, width=ow)
        d.ellipse((cx - 46 * s, cy - 22 * s, cx + 46 * s, cy + 28 * s), fill=_rgba("#AEBEC9", 252), outline=ol, width=ow)
        d.ellipse((cx - 38 * s, cy - 16 * s, cx + 38 * s, cy + 20 * s), fill=_rgba("#7E95A3", 250), outline=ol, width=max(1, ow - 1))

        # Extruded hexagonal bolt sides (top & bottom hex polygons)
        rx, ry = 32.0 * s, 18.0 * s
        top_y = cy - 24.0 * s
        bot_y = cy + 2.0 * s
        top_pts = [(cx + rx * math.cos(math.radians(a)), top_y + ry * math.sin(math.radians(a))) for a in (0, 60, 120, 180, 240, 300)]
        bot_pts = [(cx + rx * math.cos(math.radians(a)), bot_y + ry * math.sin(math.radians(a))) for a in (0, 60, 120, 180, 240, 300)]

        # Front 3 visible side faces with directional brushed-metal shading
        face_cols = ("#576B7A", "#8EA3B2", "#C9D7DF")
        for idx, (i0, i1) in enumerate(((0, 1), (1, 2), (2, 3))):
            d.polygon([top_pts[i0], top_pts[i1], bot_pts[i1], bot_pts[i0]], fill=_rgba(face_cols[idx], 252), outline=ol)
        # Bright brushed metallic top hexagon
        d.polygon(top_pts, fill=_rgba("#E1EBF0", 252), outline=ol)
        # Inner chamfer ring + deep Phillips cross recess (+)
        d.line((cx - 15 * s, top_y - 3 * s, cx + 15 * s, top_y + 3 * s), fill=_rgba("#384B59", 252), width=max(3, int(6 * s)))
        d.line((cx - 6 * s, top_y - 10 * s, cx + 6 * s, top_y + 10 * s), fill=_rgba("#384B59", 252), width=max(3, int(6 * s)))
        d.line((cx - 13 * s, top_y - 4 * s, cx + 13 * s, top_y + 2 * s), fill=_rgba("#1C2C38", 240), width=max(2, int(3 * s)))
        # Specular metallic rim highlight on upper-left chamfer
        d.line([top_pts[3], top_pts[4], top_pts[5]], fill=_rgba("#FFFFFF", 220), width=max(2, int(2.5 * s)))

    # Optional pinned atlas marker flag (`A` or `B`)
    if flag:
        fx = cx + (12 * s if profile else 6 * s)
        fy_bot = cy - (26 * s if profile else 38 * s)
        fy_top = fy_bot - 42 * s
        d.line((fx, fy_bot, fx, fy_top), fill=_rgba("#E2E8F0", 245), width=max(2, int(2.2 * s)))
        bw, bh = 18 * s, 18 * s
        d.rounded_rectangle((fx - bw * 0.5, fy_top - bh, fx + bw * 0.5, fy_top),
                            radius=max(2, int(3 * s)), fill=_rgba(flag_color, 250), outline=ol, width=max(1, int(1.6 * s)))
        ffont = _font(max(10, int(13 * s)), bold=True)
        tw = d.textlength(flag, font=ffont)
        d.text((fx - tw * 0.5, fy_top - bh + 2 * s), flag, font=ffont, fill=_rgba("#0B1622", 252))


def draw_subduction_cross_section(
    d: ImageDraw.ImageDraw,
    t: float,
    *,
    zoom_mode: str = "section",
    show_gravity: bool = False,
    show_pull_arrows: bool = False,
    show_bolt: bool = True,
    bolt_progress: float | None = None,
) -> None:
    """Hero Object `asset_oceanic_slab` + `tectonic_subduction_cutaway` matching Frames 10–19 of Follow the Bolt."""
    ol = _rgba(OUTLINE_DARK, 250)

    # 1. Deep navy ocean atmosphere & layered dark-indigo contoured mantle backdrop
    d.rectangle((-140, -60, 860, 1340), fill=_rgba("#091E31", 255))
    # Subtle deep ocean horizontal water layers above the slab
    for wi in range(7):
        wy = 220.0 + wi * 38.0
        pts = [(lerp(-120, 840, xi / 18.0), wy + 7.0 * math.sin(xi * 0.65 + t * 1.6 + wi)) for xi in range(19)]
        d.line(pts, fill=_rgba("#164761", 110 + wi * 8), width=2)

    # Dense contoured asthenosphere / mantle strata below the descending slab
    for mi in range(16):
        my = 560.0 + mi * 34.0
        pts = [(lerp(-120, 840, xi / 20.0), my + 18.0 * math.sin(xi * 0.45 + mi * 0.35 + t * 0.4) + (xi - 9) * 3.5) for xi in range(21)]
        d.line(pts, fill=_rgba("#183754" if mi % 2 == 0 else "#102840", 145), width=2 if mi % 3 == 0 else 1)

    if zoom_mode == "witness":
        # Close-up OFFSHORE WITNESS (Frames 15–17): horizontal layered green oceanic crust + Bolt B pulled rightward
        slab_y = 650.0
        # Layered deep blue ocean waves above crust
        for wi in range(5):
            wy = 490.0 + wi * 34.0
            pts = [(lerp(-120, 840, xi / 20.0), wy + 10.0 * math.sin(xi * 0.6 + t * 2.2 + wi)) for xi in range(21)]
            d.polygon(pts + [(840, slab_y), (-120, slab_y)], fill=_rgba("#124861", 65))
            d.line(pts, fill=_rgba("#388CA1", 125), width=2)
        # Segmented horizontal green oceanic lithosphere slab
        shift = lerp(0.0, 135.0, ease_in_out_cubic(t))
        d.rectangle((-140, slab_y, 860, slab_y + 52), fill=_rgba("#1F8A7B", 252), outline=ol, width=3)
        d.rectangle((-140, slab_y, 860, slab_y + 13), fill=_rgba("#7BE3CE", 252), outline=ol, width=2)
        for bi in range(-2, 18):
            bx = bi * 56.0 + (shift % 56.0)
            d.line((bx, slab_y + 13, bx, slab_y + 52), fill=_rgba("#0F4F4D", 230), width=2)
            d.line((bx + 12, slab_y + 26, bx + 42, slab_y + 26), fill=_rgba("#55C5B6", 175), width=2)
        # Dashed vertical origin reference lines & rightward displacement indicator (Frames 16–17!)
        orig_x = 270.0
        cur_x = orig_x + shift
        for dy in range(535, 765, 16):
            d.line((orig_x, dy, orig_x, dy + 9), fill=_rgba("#E2E8F0", 185), width=2)
            d.line((cur_x, dy, cur_x, dy + 9), fill=_rgba("#FACC15", 215), width=2)
        if shift > 18:
            d.line((orig_x, 738, cur_x, 738), fill=_rgba("#FACC15", 235), width=3)
        # Golden pull arrows inside slab
        for ax in (130, 380, 560):
            _atlas_arrow(d, ax - 35, slab_y + 32, ax + 45, slab_y + 32, "#FACC15", width=4, head=11)
        # Welded metallic Bolt B riding along with the moving plate!
        if show_bolt:
            draw_hex_bolt(d, cur_x, slab_y + 1, 1.32, flag="B", flag_color="#FACC15", profile=True)
        return

    # 2. Stepped Continental Mountain Wedge on right side (Frames 10–14)
    scale_y = 0.72 if zoom_mode == "synthesis" else 1.0
    base_y = 740.0 if zoom_mode == "synthesis" else 485.0

    if zoom_mode != "synthesis":
        wedge_poly = [(370, base_y + 14), (470, base_y - 38), (585, base_y - 98), (745, base_y - 124), (840, base_y - 110), (840, base_y + 210), (545, base_y + 120)]
        d.polygon(wedge_poly, fill=_rgba("#3A5F57", 248), outline=_rgba("#8DC5B5", 220))
        # Crisp topographic elevation contour ridges stepped across mountain wedge
        for ri in range(1, 10):
            u = ri / 10.0
            pts = [
                (lerp(395, 515, u), lerp(base_y + 12, base_y + 110, u)),
                (lerp(495, 625, u), lerp(base_y - 32, base_y + 52, u)),
                (lerp(605, 760, u), lerp(base_y - 84, base_y + 14, u)),
                (840, lerp(base_y - 95, base_y + 35, u)),
            ]
            d.line(pts, fill=_rgba("#84BFB0", 165), width=2)

    # 3. Curved Descending Oceanic Lithosphere Slab (Bezier spine from horizontal seafloor into deep mantle!)
    slab_thick = 36.0 if zoom_mode == "synthesis" else 56.0
    bend_depth = lerp(220.0, 395.0, ease_in_out_cubic(t)) * scale_y
    spine: list[tuple[float, float]] = []
    segs = 32
    for i in range(segs + 1):
        u = i / float(segs)
        if u < 0.42:
            # Horizontal seafloor portion approaching trench
            x = lerp(-60.0, 295.0, u / 0.42)
            y = base_y + 4.0 * math.sin(u * 10.0)
        else:
            # Smooth gravitational bending downward into the mantle
            v = (u - 0.42) / 0.58
            x = 295.0 + 365.0 * (v - 0.14 * (v ** 2))
            y = base_y + bend_depth * (v ** 2.15)
        spine.append((x, y))

    # Build upper & lower polygon boundaries along local curve normals
    top_edge: list[tuple[float, float]] = []
    bot_edge: list[tuple[float, float]] = []
    crust_edge: list[tuple[float, float]] = []
    for i, (px, py) in enumerate(spine):
        p_prev = spine[max(0, i - 1)]
        p_next = spine[min(len(spine) - 1, i + 1)]
        tx, ty = p_next[0] - p_prev[0], p_next[1] - p_prev[1]
        ln = max(1e-5, math.hypot(tx, ty))
        nx, ny = -ty / ln, tx / ln  # downward normal into mantle
        top_edge.append((px, py))
        crust_edge.append((px + nx * (slab_thick * 0.24), py + ny * (slab_thick * 0.24)))
        bot_edge.append((px + nx * slab_thick, py + ny * slab_thick))

    # Draw main segmented teal-green slab body + bright pale-mint top basaltic crust
    d.polygon(top_edge + list(reversed(bot_edge)), fill=_rgba("#1C8074", 252), outline=ol)
    d.polygon(top_edge + list(reversed(crust_edge)), fill=_rgba("#7AE3CE", 252), outline=ol)

    # Geological block joints & internal stratigraphic ticks along the bending slab
    phase_shift = (t * 2.2) % 1.0
    for i in range(2, len(spine) - 1, 2):
        d.line((top_edge[i][0], top_edge[i][1], bot_edge[i][0], bot_edge[i][1]), fill=_rgba("#0C4646", 220), width=2)
        mx = (crust_edge[i][0] + bot_edge[i][0]) * 0.5
        my = (crust_edge[i][1] + bot_edge[i][1]) * 0.5
        if i + 1 < len(spine):
            mx2 = (crust_edge[i + 1][0] + bot_edge[i + 1][0]) * 0.5
            my2 = (crust_edge[i + 1][1] + bot_edge[i + 1][1]) * 0.5
            d.line((mx, my, mx2, my2), fill=_rgba("#55C8B9", 180), width=2)

    # 4. Hero Bolt B welded onto the top of the moving oceanic plate!
    if show_bolt:
        bp = bolt_progress if bolt_progress is not None else lerp(0.18, 0.34, t)
        idx = max(1, min(len(spine) - 2, int(bp * (len(spine) - 1))))
        bx, by = spine[idx]
        draw_hex_bolt(d, bx, by + 1, 0.85 if zoom_mode == "synthesis" else 1.08, flag="B", flag_color="#FACC15", profile=True)

    # 5. Supplementary Scientific Force Arrows (Frames 13–14!)
    if show_gravity:
        gx, gy = spine[int(len(spine) * 0.68)]
        gy_end = gy + lerp(60.0, 185.0, ease_out_cubic(t))
        _atlas_arrow(d, gx - 55, gy - 10, gx - 55, gy_end, "#F97316", width=6, head=15)
        draw_atlas_callout(d, gx - 165, gy + 55, "GRAVITY", border_hex="#F97316", leader_to=(gx - 62, gy + 55))

    if show_pull_arrows:
        for frac in (0.20, 0.42, 0.62):
            i0 = max(1, min(len(spine) - 4, int((frac + phase_shift * 0.06) * (len(spine) - 1))))
            i1 = min(len(spine) - 1, i0 + 3)
            p0 = ((crust_edge[i0][0] + bot_edge[i0][0]) * 0.5, (crust_edge[i0][1] + bot_edge[i0][1]) * 0.5)
            p1 = ((crust_edge[i1][0] + bot_edge[i1][0]) * 0.5, (crust_edge[i1][1] + bot_edge[i1][1]) * 0.5)
            _atlas_arrow(d, p0[0], p0[1], p1[0], p1[1], "#FACC15", width=4, head=11)
        draw_atlas_callout(d, 225, base_y + 245, "TOWARD THE TRENCH", border_hex="#FACC15")


# ---------------------------------------------------------------------------
# Full 9-Scene Golden Reference `Follow the Bolt` Renderer (Section 11)
# ---------------------------------------------------------------------------

def draw_bolt_atlas_scene(
    d: ImageDraw.ImageDraw,
    beat_id: str,
    pal: dict[str, str],
    t: float,
) -> bool:
    """Render any of the 9 Follow-the-Bolt Golden Reference Illustrated Atlas beats."""
    if beat_id == "bolt_01_two_bolts":
        # 00-08s: Macro metallic bolt -> smooth camera pull-back revealing Bolt A & Bolt B fixed to rock
        pull = timeline_segment(t, 0.12, 0.85, ease_in_out_cubic)
        draw_bathymetric_atlas_bg(d, t, tilted=True, pan_x=lerp(35, -15, pull), pan_y=lerp(18, -12, pull))
        # Subtle glowing geological rift vein curving diagonally across the seafloor between bolts (Frames 1–3)
        rift = [(lerp(180, 620, k / 14.0), lerp(310, 960, k / 14.0) + 28 * math.sin(k * 0.7)) for k in range(15)]
        d.line(rift, fill=_mix("#125E6B", "#7BE3D0", 0.55, 255), width=9)
        d.line(rift, fill=_rgba("#C6FFF3", 240), width=3)
        # Bolt A (left foreground -> pulls back to mid-left) & Bolt B (enters right)
        ax = lerp(330.0, 205.0, pull)
        ay = lerp(655.0, 685.0, pull)
        ascale = lerp(1.55, 1.06, pull)
        draw_hex_bolt(d, ax, ay, ascale, flag="A", flag_color="#7BE3D0")
        if pull > 0.14:
            bx = lerp(740.0, 545.0, ease_out_cubic((pull - 0.14) / 0.86))
            by = lerp(575.0, 600.0, pull)
            draw_hex_bolt(d, bx, by, lerp(1.22, 1.00, pull), flag="B", flag_color="#FACC15")
        draw_atlas_eyebrow(d, "PLATE ATLAS / 001", y=248)
        draw_atlas_headline(d, "BOLTS", accent_prefix="2", x=48, y=272, size=50)
        draw_atlas_callout(d, ax, ay + 74 * ascale, "FIXED TO ROCK", border_hex="#7BE3D0")
        return True

    if beat_id == "bolt_02_apart_split":
        # 08-16s: Diagonal dark-navy gold-bordered `APART?` split showing Bolt A & Bolt B drifting apart
        drift = ease_in_out_cubic(t)
        draw_bathymetric_atlas_bg(d, t, tilted=True, pan_x=lerp(0, -28, drift))
        # Upper-left Bolt A & lower-right Bolt B moving in opposing directions
        draw_hex_bolt(d, lerp(275, 225, drift), lerp(445, 415, drift), 1.18, flag="A", flag_color="#7BE3D0")
        draw_hex_bolt(d, lerp(445, 500, drift), lerp(765, 800, drift), 1.18, flag="B", flag_color="#FACC15")
        # Crisp diagonal editorial banner (`APART?`) with warm gold border rails (Frame 4!)
        poly = [(-40, 638), (760, 518), (760, 616), (-40, 736)]
        d.polygon(poly, fill=_rgba("#081725", 248))
        d.line((-40, 638, 760, 518), fill=_rgba("#F59E0B", 252), width=4)
        d.line((-40, 736, 760, 616), fill=_rgba("#F59E0B", 252), width=4)
        hfont = _font(50, bold=True)
        txt = "APART?"
        tw = d.textlength(txt, font=hfont)
        d.text((360 - tw * 0.5, 594), txt, font=hfont, fill=_rgba("#FACC15", 252))
        _atlas_arrow(d, 265, 495, 165, 455, "#7BE3D0", width=4, head=11)
        _atlas_arrow(d, 465, 720, 565, 760, "#FACC15", width=4, head=11)
        return True

    if beat_id == "bolt_03_spreading_ridge":
        # 16-25s: Top-down bathymetric atlas, glowing mid-ocean ridge, 3D seamounts, Plate A/B & orange Trench!
        spread = ease_in_out_cubic(t)
        draw_bathymetric_atlas_bg(d, t, tilted=False, pan_x=lerp(18, -18, spread))
        # Shaded 3D bathymetric seamounts
        draw_contour_seamount(d, 515, 410, 64, 34, angle_deg=-35)
        draw_contour_seamount(d, 480, 735, 58, 30, angle_deg=-30)
        draw_contour_seamount(d, 175, 540, 44, 24, angle_deg=25)
        # Glowing spreading ridge (left-center) + serrated orange trench (right edge)
        ridge_x = 245.0
        draw_spreading_ridge(d, ridge_x, t)
        draw_subduction_trench(d, 668.0, t)
        # Bolt markers A & B spreading away from ridge with opposing arrows
        ax = ridge_x - lerp(56, 108, spread)
        bx = ridge_x + lerp(62, 138, spread)
        for mx, label, col in ((ax, "A", "#7BE3D0"), (bx, "B", "#FACC15")):
            d.ellipse((mx - 12, 620 - 12, mx + 12, 620 + 12), fill=_rgba("#0A1D2C", 230), outline=_rgba(col, 250), width=3)
            d.ellipse((mx - 5, 620 - 5, mx + 5, 620 + 5), fill=_rgba(col, 252))
            draw_atlas_callout(d, mx, 578, label, border_hex=col, size=13)
        _atlas_arrow(d, ax - 18, 620, ax - 66, 620, "#7BE3D0", width=4, head=10)
        _atlas_arrow(d, bx + 18, 620, bx + 78, 620, "#FACC15", width=4, head=10)
        draw_atlas_eyebrow(d, "PLATE ATLAS / 002", y=224)
        draw_atlas_headline(d, "Two sides.", x=48, y=248, size=44)
        draw_atlas_callout(d, ridge_x + 42, 742, "RIDGE", border_hex="#7BE3D0", leader_to=(ridge_x, 700))
        draw_atlas_callout(d, 470, 535, "PLATE B", border_hex="#38BDF8")
        draw_atlas_callout(d, 595, 495, "TRENCH", border_hex="#F97316", leader_to=(648, 495))
        return True

    if beat_id == "bolt_04_follow_plate_b":
        # 25-34s: Tracking shot gliding across Plate B & seamounts right into the serrated orange TRENCH!
        pan = ease_in_out_cubic(t)
        draw_bathymetric_atlas_bg(d, t, tilted=False, pan_x=lerp(0, -165, pan))
        draw_contour_seamount(d, lerp(395, 225, pan), 760, 68, 34, angle_deg=-28)
        draw_contour_seamount(d, lerp(540, 380, pan), 425, 58, 30, angle_deg=-35)
        draw_spreading_ridge(d, lerp(165, -20, pan), t)
        trench_x = lerp(645, 505, pan)
        draw_subduction_trench(d, trench_x, t)
        # Golden profile scan line tracing Plate B straight into the trench (Frame 9!)
        bx = lerp(195, trench_x - 32, pan)
        d.line((40, 565, bx, 565), fill=_rgba("#FACC15", 245), width=3)
        d.ellipse((bx - 9, 565 - 9, bx + 9, 565 + 9), fill=_rgba("#FACC15", 252), outline=_rgba(OUTLINE_DARK, 240), width=2)
        draw_hex_bolt(d, bx, 565, 0.62, flag="B", flag_color="#FACC15")
        draw_atlas_eyebrow(d, "PROFILE / B", y=224)
        draw_atlas_headline(d, "Trace the plate.", x=48, y=248, size=42)
        draw_atlas_callout(d, trench_x + 76, 488, "TRENCH", border_hex="#F97316", leader_to=(trench_x + 6, 488))
        return True

    if beat_id == "bolt_05_geological_cutaway":
        # 34-44s: Atlas flips into layered geological cross-section; Bolt B is still attached to the slab!
        draw_subduction_cross_section(d, t * 0.45, zoom_mode="section", show_gravity=False, show_pull_arrows=False, show_bolt=True, bolt_progress=lerp(0.14, 0.24, t))
        draw_atlas_eyebrow(d, "SECTION / B", y=224)
        draw_atlas_headline(d, "Still attached.", x=48, y=248, size=44)
        draw_atlas_callout(d, 560, 405, "CONTINENTAL PLATE", border_hex="#84BFB0")
        draw_atlas_callout(d, 195, 585, "OCEANIC LITHOSPHERE", border_hex="#7AE3CE")
        return True

    if beat_id == "bolt_06_slab_bending":
        # 44-55s: Detailed oceanic slab bends steeply & sinks into deep contoured mantle!
        draw_subduction_cross_section(d, lerp(0.35, 0.95, t), zoom_mode="section", show_gravity=False, show_pull_arrows=False, show_bolt=True, bolt_progress=lerp(0.22, 0.30, t))
        draw_atlas_eyebrow(d, "DENSE SLAB", y=640)
        draw_atlas_headline(d, "Sinks.", x=48, y=664, size=54)
        draw_atlas_callout(d, 520, 815, "DESCENDING SLAB", border_hex="#7AE3CE")
        return True

    if beat_id == "bolt_07_slab_pull":
        # 55-64s: Follow descending slab with orange GRAVITY arrow & golden TOWARD THE TRENCH slab-pull vectors!
        draw_subduction_cross_section(d, lerp(0.55, 1.0, t), zoom_mode="section", show_gravity=True, show_pull_arrows=True, show_bolt=True, bolt_progress=lerp(0.24, 0.34, t))
        draw_atlas_eyebrow(d, "SLAB PULL FORCE", y=224)
        draw_atlas_headline(d, "Gravity pulls it.", x=48, y=248, size=40)
        return True

    if beat_id == "bolt_08_offshore_witness":
        # 64-73s: Return to Bolt B on the horizontal plate far out at sea — plate carries it rightward!
        draw_subduction_cross_section(d, t, zoom_mode="witness", show_bolt=True)
        draw_atlas_eyebrow(d, "OFFSHORE WITNESS", y=785)
        draw_atlas_headline(d, "Rock + bolt", x=48, y=809, size=46)
        return True

    if beat_id == "bolt_09_final_synthesis":
        # 73-80s: Wide geological cross-section synthesis beneath bold `SLAB PULL` editorial lockup!
        draw_subduction_cross_section(d, lerp(0.65, 1.0, t), zoom_mode="synthesis", show_gravity=True, show_pull_arrows=True, show_bolt=True, bolt_progress=lerp(0.20, 0.28, t))
        draw_atlas_eyebrow(d, "PLATE ATLAS / MECHANISM 01", y=224)
        # Giant editorial two-line lockup (`SLAB` white + `PULL` golden yellow, Frame 19!)
        f_big = _font(84, bold=True)
        d.text((78, 326), "SLAB", font=f_big, fill=_rgba("#F1F5F9", 252))
        _atlas_arrow(d, 76, 466, 134, 466, "#F97316", width=6, head=14)
        d.text((152, 412), "PULL", font=f_big, fill=_rgba("#FACC15", 252))
        return True

    return False


# ---------------------------------------------------------------------------
# Full 6-Scene Water Cycle Illustrated Atlas Renderer (Universal Adversarial Proof)
# ---------------------------------------------------------------------------

def _draw_sculpted_cloud(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float,
    *,
    storm: bool = False,
) -> None:
    """Multi-lobed editorial atlas cumulus/nimbus cloud with sunlit crown and shaded underside."""
    s = scale
    ol = _rgba(OUTLINE_DARK, 235)
    base_col = "#36546E" if storm else "#5A89A8"
    mid_col = "#567B96" if storm else "#89B7CF"
    crown_col = "#86ADC4" if storm else "#BDDCF0"
    lobes = [
        (-86, 14, 48, 34), (-38, -16, 58, 46), (26, -24, 66, 52),
        (92, -2, 50, 38), (48, 16, 60, 34), (-16, 18, 64, 34),
    ]
    # Soft cloud base shadow
    for lx, ly, rx, ry in lobes:
        d.ellipse((cx + lx * s - rx * s, cy + (ly + 10) * s - ry * s, cx + lx * s + rx * s, cy + (ly + 10) * s + ry * s),
                  fill=_rgba(base_col, 248))
    # Main mid-body
    for lx, ly, rx, ry in lobes:
        d.ellipse((cx + lx * s - rx * s, cy + ly * s - ry * s, cx + lx * s + rx * s, cy + ly * s + ry * s),
                  fill=_rgba(mid_col, 250), outline=ol, width=2)
    # Sunlit upper crest highlights (kept below luma 205 in upper band)
    for lx, ly, rx, ry in lobes[:4]:
        d.ellipse((cx + (lx - 4) * s - rx * 0.72 * s, cy + (ly - 8) * s - ry * 0.65 * s,
                   cx + (lx + 10) * s + rx * 0.62 * s, cy + (ly - 2) * s + ry * 0.45 * s),
                  fill=_rgba(crown_col, 235))
    # Flat shaded condensation base line
    d.rounded_rectangle((cx - 122 * s, cy + 16 * s, cx + 132 * s, cy + 44 * s), radius=max(6, int(14 * s)),
                        fill=_rgba(base_col, 250), outline=ol, width=2)


def draw_water_cycle_atlas_scene(
    d: ImageDraw.ImageDraw,
    beat_id: str,
    pal: dict[str, str],
    t: float,
) -> bool:
    """Render 6 rich Illustrated Atlas Water Cycle scenes with ZERO off-topic legacy visuals."""
    ol = _rgba(OUTLINE_DARK, 242)

    if beat_id == "wc_01_ocean_evaporation":
        # Sunlit contoured turquoise ocean + smooth golden solar halo + rising curling vapor plumes
        draw_bathymetric_atlas_bg(d, t, tilted=True, top_hex="#0B2742", mid_hex="#156382", bright_hex="#2894A8", bot_hex="#071D30")
        # Smooth sky-blended golden sun halo (y=310, clean below opening-title band!)
        sx, sy = 555.0, 315.0
        for r_g, blend_u in ((110, 0.22), (82, 0.42), (58, 0.68)):
            d.ellipse((sx - r_g, sy - r_g, sx + r_g, sy + r_g), fill=_mix("#165A78", "#F59E0B", blend_u, 255))
        d.ellipse((sx - 38, sy - 38, sx + 38, sy + 38), fill=_rgba("#FDE047", 252), outline=ol, width=3)
        # Angled soft solar warming shafts striking ocean surface
        for si in range(5):
            tx = 120.0 + si * 110.0
            d.line((sx - 25, sy + 35, tx, 665), fill=_mix("#1B6E8C", "#FCD34D", 0.48, 255), width=5)
        # Layered sculpted ocean waves filling cleanly down to y=1320 (dark ocean subtitle floor)
        for wi in range(14):
            wy = 640.0 + wi * 44.0
            pts = [(lerp(-100, 820, xi / 22.0), wy + 12.0 * math.sin(xi * 0.72 + t * 3.8 + wi * 0.7)) for xi in range(23)]
            d.polygon(pts + [(820, 1340), (-100, 1340)], fill=_mix("#1D849E", "#06192B", wi / 13.0, 255))
            d.line(pts, fill=_mix("#0B2A42", "#7CE2F0", max(0.25, 1.0 - wi / 12.0), 255), width=3 if wi < 2 else 2)
        # Curling animated rising water vapor streams lifting off the sea surface
        for vi in range(6):
            vx0 = 115.0 + vi * 95.0
            vpts = []
            for k in range(14):
                u = k / 13.0
                vy = lerp(665.0, 345.0, u) - ((t * 90.0 + vi * 24.0) % 70.0) * 0.45
                vx = vx0 + 18.0 * math.sin(u * 8.0 - t * 5.0 + vi)
                vpts.append((vx, vy))
            d.line(vpts, fill=_rgba("#BAE6FD", 225), width=4)
            _atlas_arrow(d, vpts[-2][0], vpts[-2][1], vpts[-1][0], vpts[-1][1] - 10, "#7DD3FC", width=3, head=9)
        draw_atlas_eyebrow(d, "HYDROLOGY ATLAS / 01", y=226)
        draw_atlas_headline(d, "Ocean warms.", x=48, y=250, size=40)
        draw_atlas_callout(d, 200, 395, "SOLAR EVAPORATION", border_hex="#F59E0B")
        draw_atlas_callout(d, 520, 745, "WARM OCEAN SURFACE", border_hex="#38BDF8")
        return True

    if beat_id == "wc_02_vapor_ascent":
        # Atmospheric altitude cross-section: warm sea surface -> rising invisible vapor cooling with altitude
        draw_bathymetric_atlas_bg(d, t, tilted=False, top_hex="#091D36", mid_hex="#134C6E", bright_hex="#1F7C99", bot_hex="#07192B")
        # Altitude atmospheric contour bands (Warm -> Cool -> Freezing altitude)
        for ai, (ay, lbl, col) in enumerate(((320, "COOL UPPER AIR", "#7DD3FC"), (565, "RISING MOIST AIR", "#38BDF8"), (810, "WARM SEA SURFACE", "#F59E0B"))):
            pts = [(lerp(-100, 820, xi / 20.0), ay + 10.0 * math.sin(xi * 0.55 + t * 2.0 + ai)) for xi in range(21)]
            d.line(pts, fill=_rgba(col, 165), width=2)
            draw_atlas_callout(d, 555, ay - 22, lbl, border_hex=col, size=13)
        # Ocean floor waves bottom extending cleanly to subtitle floor
        d.rectangle((-100, 835, 820, 1340), fill=_rgba("#08334E", 255))
        for wi in range(10):
            wy = 838 + wi * 42
            d.line([(lerp(-100, 820, xi / 20.0), wy + 9 * math.sin(xi * 0.7 + t * 3.4 + wi)) for xi in range(21)], fill=_mix("#06192B", "#67E8F9", max(0.2, 1.0 - wi / 10.0), 255), width=2)
        # Rising thermal columns & expanding water vapor droplets climbing upward
        for ci in range(4):
            cx_v = 125.0 + ci * 125.0
            for k in range(5):
                u = (t * 0.75 + k * 0.2 + ci * 0.13) % 1.0
                py = lerp(825.0, 275.0, u)
                px = cx_v + 26.0 * math.sin(u * 9.0 + ci)
                r = lerp(8.0, 16.0, u)
                d.ellipse((px - r, py - r, px + r, py + r), fill=_rgba("#93C5FD" if u > 0.55 else "#38BDF8", int(235 - u * 55)), outline=ol, width=2)
            _atlas_arrow(d, cx_v, 760, cx_v, 360, "#7DD3FC", width=4, head=12)
        draw_atlas_eyebrow(d, "HYDROLOGY ATLAS / 02", y=226)
        draw_atlas_headline(d, "Vapor rises.", x=48, y=250, size=42)
        return True

    if beat_id == "wc_03_cloud_condensation":
        # High-altitude cooling: rising vapor condenses into rich sculpted cumulus cloud bank!
        draw_bathymetric_atlas_bg(d, t, tilted=True, top_hex="#0A1E36", mid_hex="#184C6E", bright_hex="#267396", bot_hex="#081C2E")
        # Multi-layered sculpted clouds forming & growing cleanly across midground
        grow = lerp(0.86, 1.08, ease_out_cubic(t))
        _draw_sculpted_cloud(d, 225, 455, 0.95 * grow, storm=False)
        _draw_sculpted_cloud(d, 485, 490, 1.05 * grow, storm=False)
        _draw_sculpted_cloud(d, 355, 540, 1.24 * grow, storm=False)
        # Magnified droplet condensation ring inset showing vapor molecules coalescing into liquid droplets
        mcx, mcy, mr = 360.0, 775.0, 118.0
        d.ellipse((mcx - mr - 8, mcy - mr - 8, mcx + mr + 8, mcy + mr + 8), fill=_rgba("#0F2A44", 245), outline=_rgba("#7DD3FC", 240), width=4)
        for ki in range(12):
            ang = ki * (math.tau / 12.0) + t * 1.4
            dist = lerp(84.0, 26.0, ease_in_out_cubic((t + ki * 0.08) % 1.0))
            dx, dy = mcx + math.cos(ang) * dist, mcy + math.sin(ang) * dist
            d.ellipse((dx - 9, dy - 9, dx + 9, dy + 9), fill=_rgba("#38BDF8", 245), outline=ol, width=2)
        # Central coalesced rain droplet growing
        dr_c = lerp(18.0, 36.0, ease_in_out_cubic(t))
        d.ellipse((mcx - dr_c, mcy - dr_c, mcx + dr_c, mcy + dr_c), fill=_rgba("#BAE6FD", 250), outline=ol, width=3)
        draw_atlas_eyebrow(d, "HYDROLOGY ATLAS / 03", y=226)
        draw_atlas_headline(d, "Condensation.", x=48, y=250, size=42)
        draw_atlas_callout(d, 360, 922, "VAPOR COOLS INTO DROPLETS", border_hex="#7DD3FC")
        return True

    if beat_id == "wc_04_wind_cloud_transport":
        # Panoramic coastal atlas: sculpted wind streamlines carry clouds from open ocean over sunlit coastal hills!
        draw_bathymetric_atlas_bg(d, t, tilted=True, top_hex="#0B2540", mid_hex="#1A5D7A", bright_hex="#2B8EA3", bot_hex="#081C2E")
        # Golden sunlit horizon glow + sweeping wind streamlines across sky (high contrast, rich contours!)
        for wi in range(8):
            wy = 285.0 + wi * 44.0
            pts = [(lerp(-100, 820, xi / 22.0), wy + 18.0 * math.sin(xi * 0.5 - t * 4.5 + wi * 0.6)) for xi in range(23)]
            d.line(pts, fill=_rgba("#7DD3FC" if wi % 2 == 0 else "#BAE6FD", 150), width=3 if wi % 2 == 0 else 2)
        # Moving cloud train gliding rightward from ocean to coastal highlands
        drift = lerp(-45.0, 125.0, ease_in_out_cubic(t))
        _draw_sculpted_cloud(d, 215 + drift, 425, 1.02, storm=False)
        _draw_sculpted_cloud(d, 445 + drift * 0.85, 475, 1.18, storm=True)
        _atlas_arrow(d, 105 + drift * 0.5, 550, 265 + drift * 0.5, 550, "#FACC15", width=5, head=13)
        _atlas_arrow(d, 390 + drift * 0.5, 360, 560 + drift * 0.5, 360, "#FACC15", width=5, head=13)
        # Contoured ocean left -> terraced green coastal mountains right (extending smoothly down)
        d.rectangle((-100, 745, 385, 1340), fill=_rgba("#0C4666", 255))
        for ri in range(10):
            wy = 755 + ri * 42
            d.line([(lerp(-100, 385, xi / 14.0), wy + 7 * math.sin(xi * 0.8 + t * 3.0 + ri)) for xi in range(15)], fill=_mix("#08243A", "#67E8F9", max(0.15, 1.0 - ri / 10.0), 255), width=2)
        # Terraced contoured coastal hills (right half)
        for li, (pts, col) in enumerate((
            ([(295, 1340), (355, 755), (485, 675), (615, 625), (820, 665), (820, 1340)], "#386B55"),
            ([(345, 1340), (415, 790), (545, 718), (695, 685), (820, 725), (820, 1340)], "#4B8669"),
            ([(420, 1340), (510, 825), (655, 775), (820, 800), (820, 1340)], "#1E3E35"),
        )):
            d.polygon(pts, fill=_rgba(col, 255), outline=_rgba("#8FD1B3", 215))
        draw_atlas_eyebrow(d, "HYDROLOGY ATLAS / 04", y=226)
        draw_atlas_headline(d, "Wind carries clouds.", x=48, y=250, size=38)
        draw_atlas_callout(d, 195, 675, "OCEAN MOISTURE", border_hex="#38BDF8")
        draw_atlas_callout(d, 570, 865, "COASTAL HIGHLANDS", border_hex="#8FD1B3")
        return True

    if beat_id == "wc_05_rainfall_watershed":
        # Nimbus storm cloud pouring slanted rain onto contoured emerald watershed & winding river delta!
        draw_bathymetric_atlas_bg(d, t, tilted=True, top_hex="#08192C", mid_hex="#133D58", bright_hex="#1E5F7A", bot_hex="#071828")
        _draw_sculpted_cloud(d, 235, 360, 1.15, storm=True)
        _draw_sculpted_cloud(d, 485, 375, 1.22, storm=True)
        # Dense animated slanted rainfall curtains falling from cloud base onto mountains
        for ri in range(28):
            rx0 = 60.0 + (ri * 24.0)
            phase = (t * 2.2 + (ri % 5) * 0.2) % 1.0
            ry0 = lerp(410.0, 680.0, phase)
            d.line((rx0, ry0, rx0 - 14.0, ry0 + 42.0), fill=_rgba("#93C5FD", 220), width=3)
        # Sculpted contoured mountain watershed + glowing winding turquoise river flowing down to sea
        d.polygon([(-80, 745), (120, 625), (295, 585), (465, 665), (645, 755), (820, 785), (820, 1340), (-80, 1340)],
                  fill=_rgba("#2B5546", 255), outline=_rgba("#8FD1B3", 220))
        for ci in range(12):
            cy_r = 635 + ci * 40
            d.line([(lerp(-60, 780, xi / 18.0), cy_r + 22 * math.sin(xi * 0.45 + ci * 0.5)) for xi in range(19)],
                   fill=_mix("#132A24", "#6CB899", max(0.2, 1.0 - ci / 12.0), 255), width=2)
        # Winding river carrying rainfall down into ocean basin on lower-right
        river = [(255, 625), (320, 690), (285, 765), (415, 835), (560, 885), (760, 915)]
        d.line(river, fill=_rgba("#0E4F73", 250), width=24)
        d.line(river, fill=_rgba("#38BDF8", 248), width=12)
        for k in range(6):
            u = (t * 1.1 + k / 6.0) % 1.0
            idx = min(len(river) - 2, int(u * (len(river) - 1)))
            f = u * (len(river) - 1) - idx
            px = lerp(river[idx][0], river[idx + 1][0], f)
            py = lerp(river[idx][1], river[idx + 1][1], f)
            d.ellipse((px - 7, py - 7, px + 7, py + 7), fill=_rgba("#E0F2FE", 250))
        draw_atlas_eyebrow(d, "HYDROLOGY ATLAS / 05", y=226)
        draw_atlas_headline(d, "Rain returns.", x=48, y=250, size=44)
        draw_atlas_callout(d, 520, 560, "PRECIPITATION", border_hex="#7DD3FC")
        draw_atlas_callout(d, 225, 865, "RIVER RUNOFF", border_hex="#38BDF8")
        return True

    if beat_id == "wc_06_closed_loop":
        # Wide editorial atlas diorama uniting Ocean -> Evaporation -> Cloud -> Rain -> Mountain River -> Ocean!
        draw_bathymetric_atlas_bg(d, t, tilted=True, top_hex="#081D34", mid_hex="#155773", bright_hex="#24849C", bot_hex="#071828")
        # Sun upper-left cleanly below headline
        d.ellipse((78, 344, 146, 412), fill=_rgba("#FDE047", 250), outline=ol, width=3)
        # Ocean basin left half + mountain watershed right half (extending cleanly to bottom)
        d.polygon([(-80, 745), (410, 745), (410, 1340), (-80, 1340)], fill=_rgba("#0C4666", 255), outline=ol)
        for wi in range(9):
            wy = 762 + wi * 44
            d.line([(lerp(-60, 400, xi / 14.0), wy + 7 * math.sin(xi * 0.8 + t * 3.5 + wi)) for xi in range(15)], fill=_mix("#072136", "#67E8F9", max(0.2, 1.0 - wi / 9.0), 255), width=2)
        d.polygon([(365, 1340), (415, 745), (535, 625), (675, 575), (820, 615), (820, 1340)],
                  fill=_rgba("#2D5A49", 255), outline=_rgba("#8FD1B3", 220))
        # Winding river descending back into the sea
        rpts = [(615, 635), (545, 705), (475, 745), (395, 780)]
        d.line(rpts, fill=_rgba("#38BDF8", 250), width=12)
        # Cloud system top-center-right + rain curtains
        _draw_sculpted_cloud(d, 385, 405, 1.05, storm=False)
        _draw_sculpted_cloud(d, 555, 430, 1.08, storm=True)
        for ri in range(10):
            rx = 485 + ri * 19
            ry = lerp(465, 595, (t * 1.8 + (ri % 3) * 0.33) % 1.0)
            d.line((rx, ry, rx - 8, ry + 26), fill=_rgba("#93C5FD", 225), width=3)
        # Continuous animated cycle arrows connecting all 4 stages cleanly
        _atlas_arrow(d, 165, 710, 185, 495, "#FACC15", width=5, head=13)  # Evaporation up
        _atlas_arrow(d, 265, 425, 430, 425, "#7DD3FC", width=5, head=13)  # Wind across
        _atlas_arrow(d, 585, 505, 585, 605, "#60A5FA", width=5, head=13)  # Rain down
        _atlas_arrow(d, 520, 745, 345, 775, "#38BDF8", width=5, head=13)  # Runoff back to ocean
        draw_atlas_eyebrow(d, "HYDROLOGY ATLAS / COMPLETE CYCLE", y=226)
        draw_atlas_headline(d, "One closed loop.", x=48, y=250, size=40)
        draw_atlas_callout(d, 165, 835, "OCEAN", border_hex="#38BDF8")
        draw_atlas_callout(d, 595, 835, "WATERSHED", border_hex="#8FD1B3")
        return True

    return False


# ---------------------------------------------------------------------------
# Full 6-Beat Space & Satellite Orbit Illustrated Atlas Renderer
# ---------------------------------------------------------------------------

def _draw_atlas_satellite(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float = 1.0,
    angle_deg: float = -12.0,
) -> None:
    """Metallic gold-foil & sapphire solar-wing hero satellite in crisp Illustrated Atlas material style."""
    ol = _rgba(OUTLINE_DARK, 250)
    ang = math.radians(angle_deg)
    ca, sa = math.cos(ang), math.sin(ang)

    def rot(px: float, py: float) -> tuple[float, float]:
        return (cx + (px * ca - py * sa) * scale, cy + (px * sa + py * ca) * scale)

    # Left & Right solar wing trusses + sapphire PV cell arrays
    for side in (-1.0, 1.0):
        # Strut
        d.line((rot(side * 24, 0), rot(side * 42, 0)), fill=_rgba("#CBD5E1", 245), width=max(2, int(4 * scale)))
        wing = [rot(side * 40, -18), rot(side * 124, -18), rot(side * 124, 18), rot(side * 40, 18)]
        d.polygon(wing, fill=_rgba("#1D4ED8", 250), outline=ol)
        # Bevel highlight strip
        hi = [rot(side * 42, -16), rot(side * 122, -16), rot(side * 122, -6), rot(side * 42, -6)]
        d.polygon(hi, fill=_rgba("#38BDF8", 165))
        # Crisp solar grid cell lines
        for gx in (60, 80, 100):
            d.line((rot(side * gx, -18), rot(side * gx, 18)), fill=_rgba("#93C5FD", 215), width=max(1, int(2 * scale)))
        d.line((rot(side * 40, 0), rot(side * 124, 0)), fill=_rgba("#93C5FD", 200), width=max(1, int(1.5 * scale)))

    # Central hexagonal gold thermal-foil bus (shaded metallic top / warm amber shadow)
    bus = [rot(-24, -22), rot(24, -22), rot(28, 0), rot(24, 22), rot(-24, 22), rot(-28, 0)]
    d.polygon(bus, fill=_rgba("#EAB308", 252), outline=ol)
    bus_hi = [rot(-22, -20), rot(22, -20), rot(24, -3), rot(-24, -3)]
    d.polygon(bus_hi, fill=_rgba("#FEF08A", 230))
    bus_sh = [rot(-24, 5), rot(24, 5), rot(22, 20), rot(-22, 20)]
    d.polygon(bus_sh, fill=_rgba("#B45309", 235))
    # Parabolic nadir communications dish + beacon
    dish_c = rot(0, 32)
    r_d = 14.0 * scale
    d.ellipse((dish_c[0] - r_d, dish_c[1] - r_d * 0.55, dish_c[0] + r_d, dish_c[1] + r_d * 0.55),
              fill=_rgba("#E2E8F0", 250), outline=ol, width=max(1, int(2 * scale)))
    d.line((rot(0, 22), dish_c), fill=_rgba("#94A3B8", 245), width=max(2, int(3 * scale)))
    top_b = rot(0, -28)
    d.ellipse((top_b[0] - 4 * scale, top_b[1] - 4 * scale, top_b[0] + 4 * scale, top_b[1] + 4 * scale),
              fill=_rgba("#38BDF8", 250), outline=ol, width=1)


def _draw_atlas_earth_globe(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r: float,
    t: float,
) -> None:
    """Rich contoured Illustrated Atlas Earth globe with atmospheric limb, oceans, continents & cloud wisps."""
    ol = _rgba(OUTLINE_DARK, 250)
    # Soft atmospheric rim glow (using opaque color mixing against dark cosmos, zero banding)
    for gi in range(4, 0, -1):
        gr = r + gi * 7.5
        d.ellipse((cx - gr, cy - gr, cx + gr, cy + gr), fill=_mix("#071525", "#38BDF8", 0.34 / gi, 255))
    # Ocean sphere
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_rgba("#0F4C75", 255), outline=_rgba("#7DD3FC", 235), width=3)
    # Subtle latitude/longitude bathymetric contour arcs on globe
    for li in range(-2, 3):
        ly = cy + li * (r * 0.34)
        half_w = math.sqrt(max(1.0, r * r - (ly - cy) ** 2))
        d.line([(cx - half_w + 4, ly), (cx + half_w - 4, ly)], fill=_rgba("#38BDF8", 85), width=2)
    # Rotating sculpted emerald-teal continents (clamped cleanly inside sphere)
    drift = math.sin(t * 1.4) * (r * 0.08)
    cont1 = [
        (cx - r * 0.55 + drift, cy - r * 0.32),
        (cx - r * 0.16 + drift, cy - r * 0.44),
        (cx - r * 0.05 + drift, cy - r * 0.10),
        (cx - r * 0.28 + drift, cy + r * 0.14),
        (cx - r * 0.52 + drift, cy - r * 0.04),
    ]
    cont2 = [
        (cx + r * 0.10 + drift, cy - r * 0.18),
        (cx + r * 0.52 + drift, cy - r * 0.26),
        (cx + r * 0.62 + drift, cy + r * 0.12),
        (cx + r * 0.30 + drift, cy + r * 0.36),
        (cx + r * 0.04 + drift, cy + r * 0.14),
    ]
    cont3 = [
        (cx - r * 0.25 + drift, cy + r * 0.30),
        (cx + r * 0.12 + drift, cy + r * 0.42),
        (cx - r * 0.04 + drift, cy + r * 0.62),
        (cx - r * 0.34 + drift, cy + r * 0.52),
    ]
    for poly in (cont1, cont2, cont3):
        d.polygon(poly, fill=_rgba("#2D7A67", 252), outline=_rgba("#8FD1B3", 215))
    # Subtle crescent shadow on right limb & bright cloud wisp streaks
    for ci, (ox, oy, cw) in enumerate(((-0.28, -0.18, 0.36), (0.14, 0.05, 0.32), (-0.12, 0.28, 0.28))):
        wx = cx + ox * r + drift * 1.3
        wy = cy + oy * r
        d.rounded_rectangle((wx - cw * r * 0.5, wy - 6, wx + cw * r * 0.5, wy + 6), radius=6, fill=_rgba("#E0F2FE", 205))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=ol, width=3)


def draw_satellite_atlas_scene(
    d: ImageDraw.ImageDraw,
    beat_id: str,
    pal: dict[str, str],
    t: float,
    variant: int = 0,
) -> bool:
    """Render any of the 8 Illustrated Atlas Space & Satellite Orbit beats (zero bedrock/card contamination)."""
    ol = _rgba(OUTLINE_DARK, 250)

    def _draw_cosmos_atlas_bg(pan_x: float = 0.0, pan_y: float = 0.0) -> None:
        # Distinct cosmic lighting moods across beats & sub-shot variants (preserves orbital atlas identity)
        bg_moods = (
            ("#050D1A", "#0B1F3A", "#133357", "#040B16", True),
            ("#081629", "#123254", "#1E5278", "#06101F", False),
            ("#040E1C", "#0F2B47", "#184E68", "#07182B", True),
            ("#0A152B", "#182850", "#253D6E", "#060D1E", False),
            ("#061724", "#0E3548", "#1C6275", "#05121D", True),
        )
        m_idx = (variant + sum(ord(ch) for ch in beat_id)) % len(bg_moods)
        top_h, mid_h, bri_h, bot_h, is_tilted = bg_moods[m_idx]
        draw_bathymetric_atlas_bg(
            d, t, tilted=is_tilted, pan_x=pan_x + (variant % 5) * 18.0, pan_y=pan_y + (variant % 3) * 22.0,
            top_hex=top_h, mid_hex=mid_h, bright_hex=bri_h, bot_hex=bot_h,
        )
        # Subtle editorial starfield points (crisp pinpoint stars, never noisy HUD dots)
        for si in range(26):
            sx = ((si * 97 + 41 + variant * 37) % 680) + 20 + pan_x * 0.15
            sy = ((si * 139 + 83 + variant * 29) % 980) + 120 + pan_y * 0.15
            sr = 2.0 if si % 4 == 0 else 1.3
            col = "#E0F2FE" if si % 3 != 0 else "#FDE68A"
            d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=_rgba(col, 210))

    if beat_id == "sat_01_cosmic_dance":
        # Full-bleed orbital atlas establishing shot: Earth globe + tilted glowing orbit + gold-foil satellite
        _draw_cosmos_atlas_bg(pan_x=lerp(-14, 14, t))
        ecx, ecy, er = 360.0, 620.0, 152.0
        # Back orbital ellipse halo
        orx, ory = 268.0, 128.0
        orb_pts = []
        for k in range(65):
            a = k * (math.tau / 64.0)
            ox = ecx + math.cos(a) * orx
            oy = ecy + math.sin(a) * ory - math.cos(a) * 42.0
            orb_pts.append((ox, oy))
        d.line(orb_pts, fill=_rgba("#38BDF8", 165), width=4)
        _draw_atlas_earth_globe(d, ecx, ecy, er, t)
        # Foreground orbit arc + orbiting hero satellite
        ang = lerp(-0.55, 0.85, ease_in_out_cubic(t))
        sx = ecx + math.cos(ang) * orx
        sy = ecy + math.sin(ang) * ory - math.cos(ang) * 42.0
        # Tangential velocity arrow & radial gravity tether
        _atlas_arrow(d, sx, sy, sx - math.sin(ang) * 95.0, sy + math.cos(ang) * 52.0, "#FACC15", width=5, head=13)
        _atlas_arrow(d, sx, sy, lerp(sx, ecx, 0.36), lerp(sy, ecy, 0.36), "#F97316", width=4, head=11)
        _draw_atlas_satellite(d, sx, sy, scale=0.82, angle_deg=-18.0 + math.degrees(ang) * 0.25)
        draw_atlas_eyebrow(d, "ORBITAL ATLAS / 01", y=248)
        draw_atlas_headline(d, "Cosmic dance.", x=48, y=272, size=44)
        draw_atlas_callout(d, 520, 425, "ORBITAL PATH", border_hex="#38BDF8")
        draw_atlas_callout(d, 215, 835, "EARTH GRAVITY", border_hex="#F97316")
        return True

    if beat_id == "sat_02_swing_physics":
        # Editorial diagonal/dual comparison: Playground Swing (needs push) vs Satellite Falling Around Earth
        _draw_cosmos_atlas_bg(pan_x=lerp(12, -12, t))
        # Subtle vertical divider rule
        d.line((360, 345, 360, 885), fill=_rgba("#38BDF8", 115), width=2)
        # Left side: crisp swing A-frame & pendulum arc showing energy loss without push
        ax, ay = 185.0, 415.0
        d.line((ax, ay, ax - 92, 760), fill=_rgba("#94A3B8", 230), width=5)
        d.line((ax, ay, ax + 92, 760), fill=_rgba("#94A3B8", 230), width=5)
        d.line((ax - 110, 760, ax + 110, 760), fill=_rgba("#64748B", 230), width=5)
        sw_ang = math.sin(t * math.pi * 2.2) * 0.52
        rope_l = 235.0
        bx = ax + math.sin(sw_ang) * rope_l
        by = ay + math.cos(sw_ang) * rope_l
        # Dotted pendulum arc
        arc_pts = [(ax + math.sin(a) * rope_l, ay + math.cos(a) * rope_l) for a in [lerp(-0.55, 0.55, k / 16.0) for k in range(17)]]
        d.line(arc_pts, fill=_rgba("#FACC15", 135), width=3)
        d.line((ax, ay, bx, by), fill=_rgba("#E2E8F0", 240), width=3)
        d.rounded_rectangle((bx - 22, by - 12, bx + 22, by + 14), radius=6, fill=_rgba("#F59E0B", 250), outline=ol, width=2)
        _atlas_arrow(d, bx + 18, by, bx + 78, by - 12, "#4ADE80", width=4, head=11)
        draw_atlas_callout(d, 185, 815, "SWING NEEDS PUSH", border_hex="#4ADE80")
        # Right side: Earth curvature + continuous orbital free-fall trajectory
        ecx, ecy, er = 545.0, 625.0, 96.0
        _draw_atlas_earth_globe(d, ecx, ecy, er, t)
        orb_r = 144.0
        d.ellipse((ecx - orb_r, ecy - orb_r, ecx + orb_r, ecy + orb_r), outline=_rgba("#38BDF8", 200), width=4)
        o_ang = lerp(-1.85, -0.35, ease_in_out_cubic(t))
        sx = ecx + math.cos(o_ang) * orb_r
        sy = ecy + math.sin(o_ang) * orb_r
        _draw_atlas_satellite(d, sx, sy, scale=0.52, angle_deg=math.degrees(o_ang) + 90)
        draw_atlas_callout(d, 540, 815, "FALLS AROUND EARTH", border_hex="#38BDF8")
        draw_atlas_eyebrow(d, "ORBITAL ATLAS / 02", y=226)
        draw_atlas_headline(d, "Falling forward.", x=48, y=250, size=42)
        return True

    if beat_id == "sat_03_orbital_velocity":
        # Close-up physics anatomy above Earth's curved atmospheric horizon: Forward Velocity + Gravity = Curved Orbit
        _draw_cosmos_atlas_bg(pan_x=lerp(-25, 25, t))
        # Large sweeping curved Earth horizon below (bottom-half richness!)
        ecx, ecy, er = 360.0, 1410.0, 680.0
        for gi in range(4, 0, -1):
            gr = er + gi * 14.0
            d.ellipse((ecx - gr, ecy - gr, ecx + gr, ecy + gr), fill=_mix("#071525", "#38BDF8", 0.38 / gi, 255))
        d.ellipse((ecx - er, ecy - er, ecx + er, ecy + er), fill=_rgba("#0F4C75", 255), outline=_rgba("#7DD3FC", 240), width=4)
        # Curved continents along horizon limb
        d.polygon([(80, 845), (260, 765), (415, 795), (365, 965), (120, 965)], fill=_rgba("#2D7A67", 252), outline=_rgba("#8FD1B3", 210))
        d.polygon([(475, 805), (655, 865), (715, 985), (495, 985)], fill=_rgba("#2D7A67", 252), outline=_rgba("#8FD1B3", 210))
        # Curved orbital trajectory matching Earth's curvature
        tr_r = er + 235.0
        tpts = []
        for k in range(25):
            a = lerp(-2.05, -1.10, k / 24.0)
            tpts.append((ecx + math.cos(a) * tr_r, ecy + math.sin(a) * tr_r))
        d.line(tpts, fill=_rgba("#7DD3FC", 215), width=5)
        # Hero satellite riding smoothly along curved orbital arc
        sa = lerp(-1.82, -1.32, ease_in_out_cubic(t))
        sx = ecx + math.cos(sa) * tr_r
        sy = ecy + math.sin(sa) * tr_r
        # Tangent forward velocity vector (gold) & radial gravity pull vector (orange)
        tx_dir, ty_dir = -math.sin(sa), math.cos(sa)
        gx_dir, gy_dir = -math.cos(sa), -math.sin(sa)
        _atlas_arrow(d, sx, sy, sx + tx_dir * 165.0, sy + ty_dir * 165.0, "#FACC15", width=6, head=15)
        _atlas_arrow(d, sx, sy, sx + gx_dir * 145.0, sy + gy_dir * 145.0, "#F97316", width=6, head=15)
        _draw_atlas_satellite(d, sx, sy, scale=0.95, angle_deg=math.degrees(sa) + 90.0)
        draw_atlas_eyebrow(d, "ORBITAL ATLAS / 03", y=226)
        draw_atlas_headline(d, "Orbital velocity.", x=48, y=250, size=42)
        draw_atlas_callout(d, min(585.0, sx + tx_dir * 125.0), max(385.0, sy - 68.0), "7.8 KM/S FORWARD", border_hex="#FACC15")
        draw_atlas_callout(d, max(165.0, sx - 125.0), sy + 95.0, "GRAVITY PULLS IN", border_hex="#F97316")
        return True

    if beat_id == "sat_04_angular_momentum":
        # Conservation of Angular Momentum: Precision spinning gyroscope / orbital momentum ring in frictionless space
        _draw_cosmos_atlas_bg(pan_y=lerp(-12, 12, t))
        cx, cy = 360.0, 610.0
        # Concentric angular momentum flow rings with directional orbital chevrons
        for ri, (rx, ry, col) in enumerate(((255, 118, "#38BDF8"), (195, 88, "#7DD3FC"), (135, 60, "#FACC15"))):
            d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), outline=_rgba(col, 190 - ri * 20), width=4 if ri == 0 else 3)
        # Sleek metallic gyroscope / spinning top rotor in center showing conserved rotation
        spin = t * math.tau * 2.0
        # Axis spindle
        d.line((cx, cy - 150, cx, cy + 150), fill=_rgba("#CBD5E1", 245), width=6)
        # Spinning metallic flywheel disc
        d.ellipse((cx - 115, cy - 42, cx + 115, cy + 42), fill=_rgba("#1E3A5F", 248), outline=_rgba("#FACC15", 245), width=4)
        for si in range(6):
            a = spin + si * (math.tau / 6.0)
            px = cx + math.cos(a) * 95.0
            py = cy + math.sin(a) * 32.0
            d.line((cx, cy, px, py), fill=_rgba("#7DD3FC", 225), width=3)
            d.ellipse((px - 7, py - 7, px + 7, py + 7), fill=_rgba("#FACC15", 250), outline=ol, width=2)
        # Top cap & lower pivot cone
        d.polygon([(cx - 48, cy + 42), (cx + 48, cy + 42), (cx, cy + 148)], fill=_rgba("#475569", 250), outline=ol)
        d.polygon([(cx - 26, cy - 42), (cx + 26, cy - 42), (cx, cy - 135)], fill=_rgba("#94A3B8", 250), outline=ol)
        # Orbiting satellite riding outer momentum ring
        oa = lerp(0.2, 2.3, ease_in_out_cubic(t))
        sx, sy = cx + math.cos(oa) * 255.0, cy + math.sin(oa) * 118.0
        _draw_atlas_satellite(d, sx, sy, scale=0.68, angle_deg=-10)
        draw_atlas_eyebrow(d, "ORBITAL ATLAS / 04", y=226)
        draw_atlas_headline(d, "Keeps spinning.", x=48, y=250, size=42)
        draw_atlas_callout(d, 360, 815, "ANGULAR MOMENTUM CONSERVED", border_hex="#FACC15")
        return True

    if beat_id == "sat_05_vacuum_altitude":
        # Atmospheric altitude cross-section: dense air drag below vs frictionless space vacuum above!
        _draw_cosmos_atlas_bg(pan_y=lerp(18, -18, t))
        # Stratified atmospheric altitude bands (clean smooth transitions, ZERO brown bedrock!)
        bands = (
            (850, 1340, "#1C5D85", "#7DD3FC", "DENSE LOWER ATMOSPHERE (AIR DRAG)"),
            (720, 850,  "#144266", "#38BDF8", "STRATOSPHERE"),
            (590, 720,  "#0D2B49", "#60A5FA", "KARMAN LINE (100 KM)"),
        )
        for y0, y1, fill_h, rim_h, lbl in bands:
            d.rectangle((-100, y0, 820, y1), fill=_rgba(fill_h, 245))
            pts = [(lerp(-100, 820, xi / 20.0), y0 + 10.0 * math.sin(xi * 0.55 + t * 2.0)) for xi in range(21)]
            d.line(pts, fill=_rgba(rim_h, 210), width=3)
            draw_atlas_callout(d, 515, y0 + 36, lbl, border_hex=rim_h, size=12)
        # Satellite gliding effortlessly in dark frictionless vacuum above 590px with zero fuel thruster needed!
        sx = lerp(145.0, 565.0, ease_in_out_cubic(t))
        sy = 455.0 + 14.0 * math.sin(t * math.pi * 2.0)
        # Clean horizontal coasting trail behind satellite
        d.line((40, sy, sx - 65, sy), fill=_rgba("#7DD3FC", 180), width=4)
        _atlas_arrow(d, sx + 95, sy, sx + 165, sy, "#FACC15", width=5, head=13)
        _draw_atlas_satellite(d, sx, sy, scale=0.88, angle_deg=0.0)
        draw_atlas_eyebrow(d, "ORBITAL ATLAS / 05", y=226)
        draw_atlas_headline(d, "Above the drag.", x=48, y=250, size=42)
        draw_atlas_callout(d, 225, 535, "SPACE VACUUM: NO FRICTION", border_hex="#FACC15")
        return True

    if beat_id == "sat_06_orbital_synthesis":
        # Wide authoritative synthesis mirroring V2.1 `SLAB PULL`: `ORBITAL MOTION` over Earth + multi-orbit satellites!
        _draw_cosmos_atlas_bg(pan_x=lerp(-10, 10, t))
        ecx, ecy, er = 360.0, 775.0, 145.0
        for orx, ory, tilt, col in ((285, 118, -32, "#38BDF8"), (235, 95, 28, "#7DD3FC")):
            pts = []
            for k in range(65):
                a = k * (math.tau / 64.0)
                pts.append((ecx + math.cos(a) * orx, ecy + math.sin(a) * ory + math.cos(a) * tilt))
            d.line(pts, fill=_rgba(col, 185), width=3)
        _draw_atlas_earth_globe(d, ecx, ecy, er, t)
        # Two satellites smoothly gliding on distinct orbits
        a1 = lerp(-2.4, -0.7, t)
        _draw_atlas_satellite(d, ecx + math.cos(a1) * 285, ecy + math.sin(a1) * 118 - math.cos(a1) * 32, scale=0.68, angle_deg=-15)
        a2 = lerp(0.5, 2.2, t)
        _draw_atlas_satellite(d, ecx + math.cos(a2) * 235, ecy + math.sin(a2) * 95 + math.cos(a2) * 28, scale=0.58, angle_deg=12)
        # Authoritative stacked editorial title (`ORBITAL` white + `MOTION` warm yellow, pinned safely inside frame)
        draw_atlas_eyebrow(d, "ORBITAL ATLAS / MECHANISM 01", y=226)
        sd = _screen_draw(d)
        f_big = _font(68, bold=True)
        sd.text((54, 294), "ORBITAL", font=f_big, fill=_rgba("#040B16", 190))
        sd.text((52, 292), "ORBITAL", font=f_big, fill=_rgba("#F8FAFC", 252))
        _atlas_arrow(sd, 56, 408, 128, 408, "#F97316", width=6, head=14)
        sd.text((146, 370), "MOTION", font=f_big, fill=_rgba("#040B16", 190))
        sd.text((144, 368), "MOTION", font=f_big, fill=_rgba("#FACC15", 252))
        draw_atlas_callout(d, 360, 965, "VELOCITY + GRAVITY = PERPETUAL ORBIT", border_hex="#FACC15")
        return True

    if beat_id == "sat_07_solar_hardware":
        # Macro metallic cutaway of hero satellite hardware: gold thermal bus, solar PV wings & reaction wheels
        _draw_cosmos_atlas_bg(pan_x=lerp(18, -18, t))
        # Subtle bright sunlit horizon flare on upper-right to distinguish brightness profile clearly
        for gi in range(5, 0, -1):
            gr = 70.0 + gi * 36.0
            d.ellipse((620 - gr, 310 - gr, 620 + gr, 310 + gr), fill=_mix("#0B1F3A", "#FDE047", 0.30 / gi, 255))
        # Macro oversized hero satellite filling midground with reaction wheel glow
        _draw_atlas_satellite(d, 360.0, 585.0 + 10.0 * math.sin(t * math.tau), scale=2.15, angle_deg=-8.0 + 4.0 * math.sin(t * math.pi))
        # Reaction-wheel & solar-power telemetry callouts
        draw_atlas_eyebrow(d, "ORBITAL ATLAS / 07", y=226)
        draw_atlas_headline(d, "Solar powered.", x=48, y=250, size=42)
        draw_atlas_callout(d, 190, 440, "PHOTOVOLTAIC ARRAYS", border_hex="#38BDF8")
        draw_atlas_callout(d, 535, 765, "REACTION WHEELS", border_hex="#FACC15")
        draw_atlas_callout(d, 210, 845, "NO CONTINUOUS FUEL BURN", border_hex="#4ADE80")
        return True

    if beat_id == "sat_08_gravity_curvature":
        # Contoured gravitational spacetime funnel cradling Earth & satellite sweeping around upper rim
        _draw_cosmos_atlas_bg(pan_y=lerp(-18, 18, t))
        cx, cy = 360.0, 695.0
        # Draped bright cyan-teal parabolic gravity well grid lines curving down around Earth
        for gi in range(7):
            rad_x = 125.0 + gi * 36.0
            rad_y = 48.0 + gi * 18.0
            wy = cy + 95.0 - gi * 32.0
            d.ellipse((cx - rad_x, wy - rad_y, cx + rad_x, wy + rad_y), outline=_rgba("#38BDF8" if gi % 2 == 0 else "#7DD3FC", 155 + gi * 12), width=3)
        for ri in range(8):
            ang = ri * (math.tau / 8.0) + t * 0.25
            pts = []
            for k in range(10):
                u = k / 9.0
                rx = lerp(45.0, 330.0, u)
                ry = lerp(16.0, 155.0, u)
                wy = lerp(cy + 95.0, cy - 115.0, u ** 0.72)
                pts.append((cx + math.cos(ang) * rx, wy + math.sin(ang) * ry))
            d.line(pts, fill=_rgba("#2DD4BF", 145), width=2)
        _draw_atlas_earth_globe(d, cx, cy + 58.0, 82.0, t)
        # Satellite sweeping along high bright rim of gravity well
        oa = lerp(-2.3, -0.5, ease_in_out_cubic(t))
        sx = cx + math.cos(oa) * 285.0
        sy = (cy - 92.0) + math.sin(oa) * 115.0
        _atlas_arrow(d, sx, sy, sx - math.sin(oa) * 115.0, sy + math.cos(oa) * 48.0, "#FACC15", width=5, head=13)
        _draw_atlas_satellite(d, sx, sy, scale=0.82, angle_deg=-12)
        draw_atlas_eyebrow(d, "ORBITAL ATLAS / 08", y=226)
        draw_atlas_headline(d, "Curved gravity well.", x=48, y=250, size=38)
        draw_atlas_callout(d, 520, 460, "BALANCED FREE-FALL", border_hex="#FACC15")
        draw_atlas_callout(d, 215, 920, "GRAVITATIONAL WELL", border_hex="#2DD4BF")
        return True

    return False


def draw_universal_atlas_scene(
    d: ImageDraw.ImageDraw,
    topic: str,
    narration: str,
    pal: dict[str, str],
    t: float,
    shot_index: int = 0,
) -> bool:
    """Topic-specific Illustrated Atlas fallback for universal topics — NEVER inserts unrelated legacy diagrams."""
    low = f"{topic} {narration}".lower()
    if any(k in low for k in ("water", "ocean", "rain", "cloud", "evaporat", "condens", "vapor", "sea", "river")):
        beats = (
            "wc_01_ocean_evaporation",
            "wc_02_vapor_ascent",
            "wc_03_cloud_condensation",
            "wc_04_wind_cloud_transport",
            "wc_05_rainfall_watershed",
            "wc_06_closed_loop",
        )
        return draw_water_cycle_atlas_scene(d, beats[shot_index % len(beats)], pal, t)

    if any(k in low for k in ("bolt", "slab pull", "tectonic", "subduction", "plate", "trench", "spreading ridge")):
        beats = (
            "bolt_01_two_bolts", "bolt_02_apart_split", "bolt_03_spreading_ridge",
            "bolt_04_follow_plate_b", "bolt_05_geological_cutaway", "bolt_06_slab_bending",
            "bolt_07_slab_pull", "bolt_08_offshore_witness", "bolt_09_final_synthesis",
        )
        return draw_bolt_atlas_scene(d, beats[shot_index % len(beats)], pal, t)

    # Generic editorial atlas physical diorama (contoured spatial environment + glowing physical mechanism node)
    draw_bathymetric_atlas_bg(d, t, tilted=(shot_index % 2 == 0), pan_x=lerp(-25, 25, t))
    draw_contour_seamount(d, 220 + (shot_index % 3) * 140, 560, 125, 72, angle_deg=-22 + shot_index * 15)
    # Physical flow trajectory & hero specimen core
    pts = [(lerp(95, 625, k / 18.0), 545 + 75 * math.sin(k * 0.45 + t * 2.5 + shot_index)) for k in range(19)]
    d.line(pts, fill=_rgba("#7BE3CE", 215), width=4)
    idx = int(clamp01(t) * (len(pts) - 1))
    px, py = pts[idx]
    d.ellipse((px - 24, py - 24, px + 24, py + 24), fill=_rgba("#FACC15", 245), outline=_rgba(OUTLINE_DARK, 250), width=3)
    draw_atlas_eyebrow(d, "SCIENTIFIC ATLAS", y=226)
    subj = " ".join(str(topic or "Physical System").split()[:5])
    draw_atlas_headline(d, subj, x=48, y=250, size=34)
    return True


def draw_atlas_contour_overlay(d: ImageDraw.ImageDraw, t: float, *, color_hex: str = "#66C7C2", alpha: int = 58) -> None:
    """Subtle editorial topographic contour layer adding tactile depth to domain scenes without CAD grid clutter."""
    for ci in range(7):
        y0 = 240.0 + ci * 110.0
        pts = [(lerp(-100, 820, xi / 16.0), y0 + 22.0 * math.sin(xi * 0.48 + ci * 0.65 + t * 0.6)) for xi in range(17)]
        d.line(pts, fill=_rgba(color_hex, alpha), width=2)


# ---------------------------------------------------------------------------
# Domain Classification & Topic-to-Visual-Concept Planner (Sections 3 & 5)
# ---------------------------------------------------------------------------

def detect_atlas_domain(topic: str, narration: str = "") -> str:
    """Classify any topic cleanly into its exact Illustrated Atlas visual domain."""
    low = f"{topic} {narration}".lower()
    if any(k in low for k in ("bolt", "slab pull", "subduction", "spreading ridge", "tectonic plate", "oceanic slab", "lithosphere")):
        return "tectonic_slab_pull"
    if any(k in low for k in ("offshore", "oil and gas", "oil & gas", "drilling platform", "fpso", "subsea tree", "christmas tree", "oil platform")):
        return "offshore_oil_gas"
    if any(k in low for k in ("petroleum reservoir", "oil reservoir", "gas reservoir", "hydrocarbon trap", "caprock", "porous sandstone", "anticline")):
        return "petroleum_reservoir"
    if any(k in low for k in ("satellite", "orbital velocity", "stay in orbit", "angular momentum", "spacecraft", "orbit earth")):
        return "space_satellite"
    if any(k in low for k in ("earthquake", "seismic", "p-wave", "s-wave", "seismograph", "fault rupture", "epicenter")):
        return "earthquakes"
    if any(k in low for k in ("water cycle", "ocean water rise", "fall back as rain", "evaporat", "condens", "precipitation", "rainfall", "watershed")):
        return "water_cycle"
    return "universal"


def select_hero_assets_for_domain(domain: str, topic: str = "", narration: str = "") -> list[str]:
    """Return ordered persistent hero asset IDs for a domain, strictly preventing cross-domain leakage."""
    dom = domain or detect_atlas_domain(topic, narration)
    mapping = {
        "tectonic_slab_pull": ["asset_hex_bolt", "asset_bathymetric_seabed", "asset_oceanic_slab"],
        "water_cycle": ["asset_ocean_evaporation_surface", "asset_condensation_cumulus_cloud", "asset_rainfall_watershed_basin"],
        "offshore_oil_gas": [
            "asset_offshore_platform", "asset_drill_bit", "asset_subsea_wellhead",
            "asset_oil_gas_separator", "asset_fpso_vessel",
        ],
        "petroleum_reservoir": ["asset_petroleum_reservoir", "asset_porous_sandstone_macro", "asset_drill_bit"],
        "space_satellite": ["asset_satellite_primary", "asset_earth_orbital_horizon"],
        "earthquakes": ["asset_tectonic_fault_plane", "asset_seismic_station"],
    }
    return list(mapping.get(dom, ["asset_bathymetric_seabed"]))


def build_atlas_scene_spec(
    *,
    scene_number: int,
    narration: str,
    topic: str,
    duration_target_seconds: float,
    domain: str | None = None,
    visual_description: str = "",
    camera_mode: str = "push_in",
    transition: str = "cross_dissolve",
    prev_scene_subject: str | None = None,
    next_scene_subject: str | None = None,
    reference_images: list[str] | None = None,
) -> dict[str, Any]:
    """Build the complete Section 5 versioned Visual Scene Contract for one storyboard scene."""
    dom = domain or detect_atlas_domain(topic, narration)
    hero_ids = select_hero_assets_for_domain(dom, topic, narration)
    idx = max(0, int(scene_number) - 1)
    primary_id = hero_ids[idx % len(hero_ids)]
    primary_asset = HERO_OBJECT_REGISTRY.get(primary_id, HERO_OBJECT_REGISTRY["asset_bathymetric_seabed"])
    supporting = [hid for hid in hero_ids if hid != primary_id][:2]

    env_map = {
        "tectonic_slab_pull": "bathymetric_ocean_atlas" if idx < 4 else "tectonic_subduction_cutaway",
        "water_cycle": "ocean_surface_atmosphere" if idx < 4 else "coastal_watershed_basin",
        "offshore_oil_gas": "deep_ocean_offshore" if idx != 2 else "subsurface_geology_atlas",
        "petroleum_reservoir": "subsurface_geology_atlas",
        "space_satellite": "earth_orbital_space",
        "earthquakes": "seismic_crust_valley",
    }
    env_id = env_map.get(dom, "laboratory_instrument_stage")
    env_spec = ENVIRONMENT_REGISTRY.get(env_id, ENVIRONMENT_REGISTRY["laboratory_instrument_stage"])

    shot_types = (
        "extreme_macro_object", "close_up_material", "top_down_atlas",
        "spatial_tracking", "side_geological_cutaway", "wide_environmental_synthesis",
    )
    shot_type = shot_types[idx % len(shot_types)]
    narr_clean = str(narration or "").strip()
    intent = str(visual_description or "").strip() or (
        f"Illustrate {primary_asset['label']} inside {env_spec['label']} showing {primary_asset['animation_behavior'].replace('_', ' ')}."
    )
    materials = list(dict.fromkeys(list(primary_asset.get("materials") or []) + list(env_spec.get("materials") or [])))
    forbidden_list = list(FORBIDDEN_CROSS_DOMAIN_TOKENS.get(dom, ()))

    neg_constraints = [
        "No generic geometric circles or flat rectangular infographic cards",
        "No unrelated legacy assets or cross-domain icons",
        "No AI-rendered text, watermarks, or illegible labels inside video footage",
        "No static slideshow holds or unmotivated camera shake",
    ]
    if forbidden_list:
        neg_constraints.append(f"Strictly exclude off-topic assets: {', '.join(forbidden_list[:6])}")

    gen_prompt = (
        f"Illustrated Atlas Motion Explainer in the exact visual language of {GOLDEN_REFERENCE_ID}: "
        f"{primary_asset['label']} ({primary_asset['shape_proportions'].replace('_', ' ')}) "
        f"inside {env_spec['label']}. Materials: {', '.join(materials)}. "
        f"Action: {primary_asset['animation_behavior'].replace('_', ' ')} matching '{narr_clean[:140]}'. "
        f"Camera: {shot_type.replace('_', ' ')}, {camera_mode.replace('_', ' ')} movement. "
        f"Rich topographic/bathymetric contours, multi-layer depth separation, crisp editorial shading, 9:16 vertical, clean footage with zero embedded text."
    )

    return {
        "schema_version": "terramind.atlas_scene/2.0",
        "scene_id": f"scene_{scene_number:02d}",
        "narration": narr_clean,
        "duration_target_seconds": round(float(duration_target_seconds), 2),
        "domain": dom,
        "visual_intent": intent,
        "hero_subject": primary_asset["label"],
        "hero_asset_id": primary_id,
        "supporting_objects": [HERO_OBJECT_REGISTRY[s]["label"] for s in supporting if s in HERO_OBJECT_REGISTRY],
        "environment": env_id,
        "spatial_relationships": [
            f"{primary_asset['label']} anchored within {env_spec['label']}",
            f"Foreground detail separated cleanly from {', '.join(env_spec['depth_layers'][:2])}",
        ],
        "physical_action": primary_asset["animation_behavior"].replace("_", " "),
        "action_start_state": f"Initial {primary_asset['label']} configuration at scene entry",
        "action_end_state": f"Progressed {primary_asset['animation_behavior'].replace('_', ' ')} state handing off smoothly to next shot",
        "camera": {
            "shot_type": shot_type,
            "framing": "vertical_9_16_editorial_atlas",
            "movement": camera_mode,
            "focus_target": primary_asset["label"],
            "transition": transition,
        },
        "animation": {
            "primary_motion": primary_asset["animation_behavior"],
            "secondary_motion": ["subtle_parallax_contours", "environmental_ambient_flow"],
            "motion_curve": "ease_in_out_cubic",
            "speed": "measured_documentary",
            "interaction": f"{primary_asset['label']} physically interacts with {env_spec['label']}",
        },
        "art_direction": {
            "style_identity": VISUAL_IDENTITY_ID,
            "golden_reference": GOLDEN_REFERENCE_ID,
            "palette": env_spec["palette"],
            "materials": materials,
            "texture": MATERIAL_REGISTRY[materials[0]]["texture"] if materials else "topographic_strata_contours",
            "lighting": env_spec["lighting"],
            "depth_layers": list(env_spec["depth_layers"]),
        },
        "continuity": {
            "persistent_asset_ids": hero_ids,
            "previous_scene_relation": prev_scene_subject or "opening_establishing_anchor",
            "next_scene_relation": next_scene_subject or "closing_synthesis_payoff",
            "reference_images": list(reference_images or []),
        },
        "scientific_constraints": [
            f"Preserve physical accuracy of {dom.replace('_', ' ')} processes",
            "Motion direction must agree with physical forces described in narration",
        ],
        "negative_constraints": neg_constraints,
        "generation_prompt": gen_prompt,
    }


def plan_topic_visual_concepts(topic: str, scenes: list[dict[str, Any]]) -> dict[str, Any]:
    """Attach structured Section 5 `atlas_scene_spec` plans to every scene in an episode/storyboard."""
    full_narr = " ".join(str(s.get("narration") or s.get("narration_segment") or "") for s in scenes)
    domain = detect_atlas_domain(topic, full_narr)
    hero_ids = select_hero_assets_for_domain(domain, topic, full_narr)
    planned_specs: list[dict[str, Any]] = []

    for idx, sc in enumerate(scenes):
        sn = int(sc.get("scene_number") or (idx + 1))
        dur = float(sc.get("duration_seconds") or ((sc.get("timing") or {}).get("duration") if isinstance(sc.get("timing"), dict) else 0.0) or 8.0)
        prev_subj = HERO_OBJECT_REGISTRY[hero_ids[(idx - 1) % len(hero_ids)]]["label"] if idx > 0 else None
        next_subj = HERO_OBJECT_REGISTRY[hero_ids[(idx + 1) % len(hero_ids)]]["label"] if idx < len(scenes) - 1 else None
        spec = build_atlas_scene_spec(
            scene_number=sn,
            narration=str(sc.get("narration") or sc.get("narration_segment") or ""),
            topic=topic,
            duration_target_seconds=dur,
            domain=domain,
            visual_description=str(sc.get("visual_description") or ""),
            camera_mode=str(sc.get("camera") or "push_in"),
            transition=str(sc.get("transition") or "cross_dissolve"),
            prev_scene_subject=prev_subj,
            next_scene_subject=next_subj,
        )
        sc["atlas_scene_spec"] = spec
        planned_specs.append(spec)

    return {
        "style_identity": VISUAL_IDENTITY_ID,
        "golden_reference": GOLDEN_REFERENCE_ID,
        "domain": domain,
        "persistent_asset_ids": hero_ids,
        "scene_count": len(planned_specs),
        "scenes": planned_specs,
    }


# ---------------------------------------------------------------------------
# Persistent Hero Asset Reference-Image Exporter (Continuity & Veo `referenceImages`)
# ---------------------------------------------------------------------------

def render_hero_reference_card(asset_id: str, size: tuple[int, int] = (720, 1280)) -> Image.Image:
    """Render a clean, text-free 9:16 reference illustration of one persistent hero asset for continuity/Veo."""
    from production.water import episode as ep_mod, illustrated_assets

    im = Image.new("RGBA", size, (8, 25, 42, 255))
    d = ImageDraw.Draw(im)
    pal = ep_mod.select_topic_palette(asset_id.replace("_", " "))

    if asset_id == "asset_hex_bolt":
        draw_bathymetric_atlas_bg(d, 0.35, tilted=True)
        draw_hex_bolt(d, 360, 620, 1.75, flag="B", flag_color="#FACC15")
    elif asset_id == "asset_bathymetric_seabed":
        draw_bathymetric_atlas_bg(d, 0.4, tilted=False)
        draw_contour_seamount(d, 510, 440, 72, 38)
        draw_spreading_ridge(d, 250, 0.4)
        draw_subduction_trench(d, 645, 0.4)
    elif asset_id == "asset_oceanic_slab":
        draw_subduction_cross_section(d, 0.65, zoom_mode="section", show_gravity=True, show_pull_arrows=True, show_bolt=True)
    elif asset_id == "asset_ocean_evaporation_surface":
        draw_water_cycle_atlas_scene(d, "wc_01_ocean_evaporation", pal, 0.45)
    elif asset_id == "asset_condensation_cumulus_cloud":
        draw_water_cycle_atlas_scene(d, "wc_03_cloud_condensation", pal, 0.50)
    elif asset_id == "asset_rainfall_watershed_basin":
        draw_water_cycle_atlas_scene(d, "wc_05_rainfall_watershed", pal, 0.55)
    else:
        draw_bathymetric_atlas_bg(d, 0.4, tilted=True)
        mapped = {
            "asset_offshore_platform": ("industrial", "offshore_platform"),
            "asset_drill_bit": ("industrial", "drilling_rig_operation"),
            "asset_subsea_wellhead": ("industrial", "subsea_wellhead_tree"),
            "asset_oil_gas_separator": ("industrial", "oil_gas_separator"),
            "asset_fpso_vessel": ("industrial", "fpso_vessel"),
            "asset_petroleum_reservoir": ("scientific", "petroleum_reservoir_cutaway"),
            "asset_porous_sandstone_macro": ("scientific", "reservoir_porous_rock_macro"),
            "asset_satellite_primary": ("scientific", "satellite_closeup_hardware"),
            "asset_earth_orbital_horizon": ("scientific", "illustrated_earth_satellite_orbit"),
            "asset_tectonic_fault_plane": ("scientific", "seismic_fault_rupture_illustrated"),
            "asset_seismic_station": ("scientific", "seismic_station_seismograph_illustrated"),
        }.get(asset_id)
        if mapped:
            cat, obj_key = mapped
            if cat == "industrial":
                illustrated_assets.draw_illustrated_industrial_object(d, obj_key, pal, 0.45)
            else:
                illustrated_assets.draw_illustrated_scientific_object(d, obj_key, pal, 0.45)

    return im.convert("RGB")


def export_hero_reference_images(job_dir: Path, episode: dict[str, Any]) -> dict[str, Any]:
    """Generate and persist deterministic hero reference PNGs under `<job_dir>/assets/refs/`."""
    job_dir = Path(job_dir)
    refs_dir = job_dir / "assets" / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)

    topic = str(episode.get("topic") or "")
    scenes = episode.get("scenes") or []
    plan = plan_topic_visual_concepts(topic, scenes)
    asset_ids = list(plan.get("persistent_asset_ids") or [])

    exported: list[dict[str, Any]] = []
    id_to_rel: dict[str, str] = {}
    for aid in asset_ids:
        out_path = refs_dir / f"{aid}.png"
        if not out_path.is_file() or out_path.stat().st_size == 0:
            im = render_hero_reference_card(aid)
            tmp = out_path.with_name(f".{out_path.name}.tmp.{os.getpid()}")
            im.save(tmp, format="PNG", optimize=True)
            tmp.replace(out_path)
        sha = hashlib.sha256(out_path.read_bytes()).hexdigest()
        rel = str(out_path.relative_to(job_dir))
        id_to_rel[aid] = rel
        spec = HERO_OBJECT_REGISTRY.get(aid, {})
        exported.append({
            "asset_id": aid,
            "label": spec.get("label", aid),
            "domain": spec.get("domain", plan["domain"]),
            "path": rel,
            "sha256": sha,
            "size_bytes": out_path.stat().st_size,
            "width": 720,
            "height": 1280,
        })

    # Attach persistent reference image paths back onto every scene's continuity block (max 3 per Veo 3.1 spec)
    ref_paths = [id_to_rel[a] for a in asset_ids[:3] if a in id_to_rel]
    for sc in scenes:
        aspec = sc.get("atlas_scene_spec")
        if isinstance(aspec, dict):
            cont = aspec.setdefault("continuity", {})
            cont["reference_images"] = list(ref_paths)

    episode["atlas_visual_plan"] = {
        **plan,
        "reference_assets": exported,
    }
    return {
        "domain": plan["domain"],
        "style_identity": VISUAL_IDENTITY_ID,
        "golden_reference": GOLDEN_REFERENCE_ID,
        "reference_assets": exported,
    }
