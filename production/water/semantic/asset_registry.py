"""Semantic Asset Registry with compatibility scoring and negative exclusions (Stage 2)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from production.water.semantic.contracts import SemanticConcept


@dataclass
class SemanticAsset:
    """Structured metadata for a specialized renderer or universal declarative asset."""

    asset_id: str
    category: str  # specialized_renderer | declarative_template | primitive_object | neutral_diagram
    display_name: str
    description: str
    supported_concepts: tuple[str, ...]
    object_type: str
    domain_compatibility: tuple[str, ...]
    environment_compatibility: tuple[str, ...]
    visual_roles: tuple[str, ...] = ("primary",)
    allowed_actions: tuple[str, ...] = ()
    relationships: tuple[str, ...] = ()
    visual_style: str = "illustrated_atlas"
    source: str = "repository_internal"
    provenance: str = "existing_repository_asset"  # original_illustration | procedurally_generated | licensed_external | existing_repository_asset | human_approved_reference
    validation_status: str = "validated"  # validated | experimental | deprecated | excluded
    negative_concepts: tuple[str, ...] = ()
    negative_object_types: tuple[str, ...] = ()
    negative_domains: tuple[str, ...] = ()
    quality_score: float = 0.90
    renderer_binding: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AssetMatchResult:
    """Ranked semantic retrieval result with explicit compatibility breakdown."""

    asset: SemanticAsset
    score: float
    compatible: bool
    reasons: list[str] = field(default_factory=list)
    rejection_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset.asset_id,
            "category": self.asset.category,
            "score": round(float(self.score), 4),
            "compatible": bool(self.compatible),
            "reasons": list(self.reasons),
            "rejection_reasons": list(self.rejection_reasons),
        }


# Global negative compatibility rules: (asset_object_type, forbidden_requested_entity_or_concept)
GLOBAL_NEGATIVE_RULES: tuple[tuple[str, str, str], ...] = (
    ("coffee_cup", "urban_building", "Coffee cup is not a building"),
    ("coffee_cup", "earthquake_induced_building_oscillation", "Coffee cup cannot depict swaying buildings"),
    ("smartphone", "seismic_wave", "Smartphone is not a seismic wave mechanism"),
    ("satellite", "celestial_planet", "Satellite is not a planet"),
    ("modern_machinery", "historical_road", "Modern machinery is anachronistic in ancient historical scenes"),
    ("modern_machinery", "historical_environment", "Modern machinery is incompatible with ancient historical environments"),
    ("offshore_platform", "historical_environment", "Modern offshore oil platform is anachronistic in historical scenes"),
    ("semiconductor_device", "historical_environment", "Microchips are anachronistic in ancient historical scenes"),
    ("seismic_wave", "water_body", "Seismic P/S rock waves cannot depict ocean currents or hydrological water bodies"),
    ("tectonic_fault", "water_body", "Tectonic crustal fault rupture cannot depict ocean currents or hydrological water bodies"),
    ("urban_building", "water_body", "Urban earthquake building sway cannot depict ocean currents or hydrological water bodies"),
    ("seismic_wave", "acoustic_wave", "Seismic P/S rock waves cannot depict airborne acoustic waves"),
    ("tectonic_fault", "acoustic_wave", "Tectonic fault rupture cannot depict airborne acoustic waves"),
)


class SemanticAssetRegistry:
    """Registry of specialized and universal assets with semantic retrieval & negative exclusions."""

    def __init__(self, assets: list[SemanticAsset] | None = None) -> None:
        self._assets: dict[str, SemanticAsset] = {}
        for a in (assets or []):
            self.register(a)

    def register(self, asset: SemanticAsset) -> None:
        self._assets[asset.asset_id] = asset

    def get(self, asset_id: str) -> SemanticAsset | None:
        return self._assets.get(asset_id)

    def all_assets(self) -> list[SemanticAsset]:
        return list(self._assets.values())

    def check_negative_compatibility(self, asset: SemanticAsset, concept: SemanticConcept) -> list[str]:
        """Return explicit rejection reasons if asset violates negative compatibility."""
        reasons: list[str] = []
        if asset.validation_status in ("deprecated", "excluded"):
            reasons.append(f"Asset '{asset.asset_id}' has status '{asset.validation_status}'")

        req_domain = concept.hierarchy.domain.lower()
        req_entities = set(concept.entity_types())
        req_concept = concept.concept.lower()
        req_env = concept.spatial_context.lower()

        if req_domain in asset.negative_domains:
            reasons.append(f"Domain '{req_domain}' is explicitly excluded for '{asset.asset_id}'")
        if req_concept in asset.negative_concepts:
            reasons.append(f"Concept '{req_concept}' is explicitly excluded for '{asset.asset_id}'")
        for ent in req_entities:
            if ent in asset.negative_object_types and asset.object_type not in req_entities:
                reasons.append(f"Entity '{ent}' is explicitly excluded for '{asset.asset_id}'")

        for obj_type, forbidden, msg in GLOBAL_NEGATIVE_RULES:
            if asset.object_type == obj_type and asset.object_type not in req_entities and (
                forbidden in req_entities or forbidden == req_concept or forbidden == req_env
            ):
                reasons.append(msg)

        # Temporal anachronism guard: modern industrial/electronic assets in historical scenes
        if concept.temporal_context == "historical" and asset.object_type in (
            "modern_machinery", "offshore_platform", "semiconductor_device", "smartphone", "satellite"
        ):
            reasons.append(f"Anachronistic asset '{asset.asset_id}' ({asset.object_type}) in historical context")

        return reasons

    def check_action_compatibility(self, asset: SemanticAsset, concept: SemanticConcept) -> tuple[bool, str]:
        """Reusable asset-action compatibility check supporting multi-actor scenes.

        - Supports multi-actor scenes when the asset genuinely supports the primary action.
        - Rejects contradictory actions (e.g. calm/static asset on primary violent oscillation).
        - Rejects specialized assets whose declared actions have zero overlap with a clear
          non-generic primary action when the concept itself is not in supported_concepts.
        """
        if not concept.actions or not asset.allowed_actions:
            return True, ""
        primary_action = concept.actions[0]
        allowed = set(asset.allowed_actions)
        matched = set(concept.actions) & allowed

        # Primary action directly supported -> valid (including multi-actor scenes!)
        if primary_action in allowed:
            return True, ""

        # Contradictory primary action guard (e.g. calm resilient outro on active building sway)
        if primary_action == "buildings_oscillate_laterally" and "buildings_oscillate_laterally" not in allowed:
            return False, f"Asset '{asset.asset_id}' does not support primary action '{primary_action}'"

        # If any scene action matches or the asset is a declarative/neutral template for this domain, allow
        if matched or asset.category in ("declarative_template", "neutral_diagram"):
            return True, ""

        # If the asset explicitly supports this exact concept, allow
        if concept.concept in asset.supported_concepts:
            return True, ""

        return False, f"Asset '{asset.asset_id}' actions {sorted(allowed)} do not support required {concept.actions}"

    def score_asset(self, asset: SemanticAsset, concept: SemanticConcept) -> AssetMatchResult:
        """Evaluate multi-factor semantic compatibility between an asset and a SemanticConcept."""
        rejections = self.check_negative_compatibility(asset, concept)
        if rejections:
            return AssetMatchResult(asset=asset, score=-10.0, compatible=False, rejection_reasons=rejections)

        score = 0.0
        reasons: list[str] = []
        req_domain = concept.hierarchy.domain.lower()
        req_entities = set(concept.entity_types())
        req_actions = set(concept.actions)
        req_concept = concept.concept.lower()
        req_env = concept.spatial_context.lower()

        # 1. Domain compatibility (prefer exact domain match over universal wildcard)
        if req_domain in asset.domain_compatibility:
            score += 2.5
            reasons.append(f"domain_match:{req_domain}")
        elif "universal" in asset.domain_compatibility:
            score += 1.0
            reasons.append("universal_domain_compatible")
        else:
            return AssetMatchResult(
                asset=asset,
                score=-5.0,
                compatible=False,
                rejection_reasons=[f"Domain mismatch: asset supports {asset.domain_compatibility}, need '{req_domain}'"],
            )

        # 2. Concept compatibility (exclude generic process glue words from partial concept matches)
        _generic_concept_tokens = {
            "and", "or", "of", "the", "in", "to", "vs",
            "wave", "propagation", "process", "system", "flow", "motion", "story", "progression",
        }
        if req_concept in asset.supported_concepts:
            score += 6.0
            reasons.append(f"exact_concept:{req_concept}")
        else:
            concept_tokens = set(req_concept.split("_")) - _generic_concept_tokens
            for sc in asset.supported_concepts:
                overlap = concept_tokens & (set(sc.split("_")) - _generic_concept_tokens)
                if len(overlap) >= 2:
                    score += 3.0
                    reasons.append(f"partial_concept:{sc}")
                    break

        # 3. Object identity compatibility
        if asset.object_type in req_entities:
            score += 4.0
            reasons.append(f"entity_match:{asset.object_type}")

        # 4. Action compatibility
        act_overlap = req_actions & set(asset.allowed_actions)
        if act_overlap:
            score += 3.5
            reasons.append(f"action_match:{','.join(sorted(act_overlap))}")

        # 5. Environment compatibility
        if req_env in asset.environment_compatibility or "universal" in asset.environment_compatibility:
            score += 2.0
            reasons.append(f"env_match:{req_env}")

        # 6. Quality & specialization weighting
        if asset.category == "specialized_renderer":
            score += 1.0 * asset.quality_score
        elif asset.category == "declarative_template":
            score += 0.6 * asset.quality_score
        elif asset.category == "neutral_diagram":
            score += 0.2

        # Require meaningful semantic match (not merely domain coincidence)
        compatible = score >= 4.0 or (asset.category == "neutral_diagram" and score >= 1.2)
        return AssetMatchResult(asset=asset, score=score, compatible=compatible, reasons=reasons)

    def retrieve(
        self,
        concept: SemanticConcept,
        *,
        exclude_ids: set[str] | None = None,
        allow_neutral: bool = True,
        limit: int = 5,
    ) -> list[AssetMatchResult]:
        """Return ranked compatible assets sorted by descending semantic score."""
        excl = exclude_ids or set()
        results: list[AssetMatchResult] = []
        for asset in self._assets.values():
            if asset.asset_id in excl:
                continue
            if not allow_neutral and asset.category == "neutral_diagram":
                continue
            res = self.score_asset(asset, concept)
            if res.compatible:
                results.append(res)
        results.sort(key=lambda r: (r.score, r.asset.quality_score), reverse=True)
        return results[:limit]


def build_default_registry() -> SemanticAssetRegistry:
    """Build the canonical TerraMind Semantic Asset Registry covering existing + universal assets."""
    assets = [
        # --- Geophysics / Seismic ---
        SemanticAsset(
            asset_id="eq_valley_buildings_sway",
            category="specialized_renderer",
            display_name="Valley Skyline Building Sway",
            description="Wide urban valley skyline with multiple tall buildings visibly oscillating under S-wave lateral shear",
            supported_concepts=("earthquake_induced_building_oscillation", "seismic_surface_ground_roll"),
            object_type="urban_building",
            domain_compatibility=("geophysics", "science"),
            environment_compatibility=("urban_valley", "valley_skyline_tremor", "city_tremor_street"),
            allowed_actions=("buildings_oscillate_laterally", "wave_propagation"),
            relationships=("above", "causing_movement_in"),
            renderer_binding="eq_valley_buildings_sway",
            quality_score=0.95,
        ),
        SemanticAsset(
            asset_id="eq_surface_reaction",
            category="specialized_renderer",
            display_name="Street-Level Seismic Tremor",
            description="Street-level shaking buildings, swaying streetlamp, and resident bracing during tremor",
            supported_concepts=("earthquake_induced_building_oscillation",),
            object_type="urban_building",
            domain_compatibility=("geophysics", "science"),
            environment_compatibility=("urban_valley", "city_tremor_street"),
            allowed_actions=("buildings_oscillate_laterally",),
            renderer_binding="eq_surface_reaction",
            quality_score=0.90,
        ),
        SemanticAsset(
            asset_id="eq_fault_rupture_snap",
            category="specialized_renderer",
            display_name="Tectonic Fault Elastic Rupture",
            description="Subsurface fault snap at hypocenter radiating concentric P-waves and S-waves toward city skyline",
            supported_concepts=("tectonic_fault_elastic_rupture", "seismic_p_and_s_wave_propagation"),
            object_type="tectonic_fault",
            domain_compatibility=("geophysics", "geology", "science"),
            environment_compatibility=("subsurface_crust", "epicenter_cutaway", "urban_valley"),
            allowed_actions=("fault_rupture_slip", "wave_propagation"),
            renderer_binding="eq_fault_rupture_snap",
            quality_score=0.94,
        ),
        SemanticAsset(
            asset_id="eq_p_vs_s_waves",
            category="specialized_renderer",
            display_name="P-Wave vs S-Wave Mechanics",
            description="Dual particle-motion cutaway contrasting longitudinal P-wave compression against transverse S-wave shear",
            supported_concepts=("seismic_p_and_s_wave_propagation", "tectonic_fault_elastic_rupture"),
            object_type="seismic_wave",
            domain_compatibility=("geophysics", "science"),
            environment_compatibility=("subsurface_crust", "wave_physics_chamber", "urban_valley"),
            allowed_actions=("wave_propagation", "fault_rupture_slip"),
            renderer_binding="eq_p_vs_s_waves",
            quality_score=0.94,
        ),
        SemanticAsset(
            asset_id="eq_surface_rolling_waves",
            category="specialized_renderer",
            display_name="Surface Rayleigh Ground Roll",
            description="Rolling surface waves deforming valley ground and tilting structures",
            supported_concepts=("seismic_surface_ground_roll", "earthquake_induced_building_oscillation"),
            object_type="seismic_wave",
            domain_compatibility=("geophysics", "science"),
            environment_compatibility=("urban_valley", "city_wave_cutaway"),
            allowed_actions=("wave_propagation", "buildings_oscillate_laterally"),
            renderer_binding="eq_surface_rolling_waves",
            quality_score=0.92,
        ),
        SemanticAsset(
            asset_id="eq_illustrated_station",
            category="specialized_renderer",
            display_name="Seismic Borehole Monitoring Station",
            description="Hillside borehole sensor and live seismograph tracing P-arrival and S-arrival spikes",
            supported_concepts=("seismic_station_wave_detection",),
            object_type="seismograph",
            domain_compatibility=("geophysics", "science"),
            environment_compatibility=("seismic_observatory", "urban_valley", "subsurface_crust"),
            allowed_actions=("sensor_detection",),
            renderer_binding="eq_illustrated_station",
            quality_score=0.93,
        ),
        SemanticAsset(
            asset_id="eq_seismograph_triangulation",
            category="specialized_renderer",
            display_name="Seismograph & Epicenter Triangulation",
            description="Three-station triangulation circles converging on earthquake epicenter with live drum trace",
            supported_concepts=("seismic_station_wave_detection",),
            object_type="seismograph",
            domain_compatibility=("geophysics", "science"),
            environment_compatibility=("seismic_observatory",),
            allowed_actions=("sensor_detection",),
            renderer_binding="eq_seismograph_triangulation",
            quality_score=0.92,
        ),
        SemanticAsset(
            asset_id="eq_phone_early_warning",
            category="specialized_renderer",
            display_name="Seismic Early Warning Smartphone Alert",
            description="Early warning smartphone alert triggered by fast P-wave detection before S-waves arrive",
            supported_concepts=("earthquake_early_warning_alert",),
            object_type="smartphone",
            domain_compatibility=("geophysics", "technology"),
            environment_compatibility=("urban_valley", "early_warning_street"),
            allowed_actions=("sensor_detection",),
            negative_concepts=("seismic_p_and_s_wave_propagation", "earthquake_induced_building_oscillation"),
            negative_object_types=("seismic_wave", "tectonic_fault"),
            renderer_binding="eq_phone_early_warning",
            quality_score=0.88,
        ),
        SemanticAsset(
            asset_id="eq_resilient_city_outro",
            category="specialized_renderer",
            display_name="Base-Isolated Resilient City",
            description="Calm sunset skyline showing base-isolated seismic dampers protecting modern buildings",
            supported_concepts=("seismic_engineering_resilience",),
            object_type="urban_building",
            domain_compatibility=("geophysics",),
            environment_compatibility=("urban_valley", "resilient_city_sunset"),
            allowed_actions=("load_distribution",),
            negative_concepts=("earthquake_induced_building_oscillation", "tectonic_fault_elastic_rupture", "seismic_p_and_s_wave_propagation"),
            renderer_binding="eq_resilient_city_outro",
            quality_score=0.89,
        ),
        # Explicitly deprecated/excluded coffee cup asset so negative-compatibility tests can verify rejection!
        SemanticAsset(
            asset_id="eq_coffee_ripple",
            category="specialized_renderer",
            display_name="Cafe Coffee Mug Ripple (Deprecated)",
            description="Close-up coffee cup on cafe table",
            supported_concepts=("cafe_coffee_precursor",),
            object_type="coffee_cup",
            domain_compatibility=("geophysics",),
            environment_compatibility=("cafe_table_closeup",),
            allowed_actions=(),
            validation_status="deprecated",
            negative_concepts=("earthquake_induced_building_oscillation", "seismic_p_and_s_wave_propagation"),
            negative_object_types=("urban_building", "tectonic_fault", "seismic_wave"),
            renderer_binding="eq_coffee_ripple",
            quality_score=0.20,
        ),
        # --- Science / Water Cycle ---
        SemanticAsset(
            asset_id="wc_01_ocean_evaporation",
            category="specialized_renderer",
            display_name="Ocean Surface Evaporation",
            description="Sunlit ocean warming surface water into rising vapor plumes",
            supported_concepts=("hydrologic_cycle_phase_transport", "water_evaporation"),
            object_type="water_body",
            domain_compatibility=("science",),
            environment_compatibility=("ocean_atmosphere_watershed", "ocean_surface_atmosphere"),
            allowed_actions=("evaporation_condensation",),
            renderer_binding="wc_01_ocean_evaporation",
            quality_score=0.96,
        ),
        SemanticAsset(
            asset_id="wc_05_rainfall_watershed",
            category="specialized_renderer",
            display_name="Rainfall & Mountain Watershed",
            description="Condensing rain clouds feeding highland rivers back toward the ocean",
            supported_concepts=("hydrologic_cycle_phase_transport", "watershed_rainfall"),
            object_type="water_body",
            domain_compatibility=("science",),
            environment_compatibility=("ocean_atmosphere_watershed", "coastal_watershed_basin"),
            allowed_actions=("evaporation_condensation",),
            renderer_binding="wc_05_rainfall_watershed",
            quality_score=0.96,
        ),
        # --- Energy / Offshore Oil & Gas ---
        SemanticAsset(
            asset_id="offshore_drilling_strata",
            category="specialized_renderer",
            display_name="Offshore Rotary Drilling Cutaway",
            description="Rotary drill string and tri-cone drill bit penetrating layered marine strata",
            supported_concepts=("offshore_rotary_drilling_process",),
            object_type="drilling_equipment",
            domain_compatibility=("energy", "geology"),
            environment_compatibility=("marine_industrial_platform", "subsurface_geological_cross_section"),
            allowed_actions=("rotary_drilling",),
            negative_object_types=("structural_bridge", "urban_building", "biological_cell"),
            negative_domains=("history", "engineering", "biology"),
            renderer_binding="offshore_drilling_strata",
            quality_score=0.93,
        ),
        SemanticAsset(
            asset_id="offshore_hero_platform",
            category="specialized_renderer",
            display_name="Offshore Production Platform",
            description="Marine oil and gas production platform with derrick, flare, and subsea risers",
            supported_concepts=("offshore_oil_gas_production", "offshore_rotary_drilling_process"),
            object_type="offshore_platform",
            domain_compatibility=("energy",),
            environment_compatibility=("marine_industrial_platform",),
            allowed_actions=("rotary_drilling",),
            negative_object_types=("structural_bridge", "urban_building", "biological_cell"),
            negative_domains=("history", "engineering", "biology"),
            renderer_binding="offshore_hero_platform",
            quality_score=0.94,
        ),
        # --- Geology / Petroleum Reservoir ---
        SemanticAsset(
            asset_id="res_anticline_three_zones",
            category="specialized_renderer",
            display_name="Anticline Petroleum Reservoir Trap",
            description="Subsurface dome trap separating natural gas, crude oil, and aquifer water beneath caprock",
            supported_concepts=("subsurface_petroleum_reservoir_trap",),
            object_type="petroleum_reservoir",
            domain_compatibility=("geology", "energy"),
            environment_compatibility=("subsurface_geological_cross_section",),
            allowed_actions=("rotary_drilling", "evaporation_condensation"),
            negative_domains=("history",),
            renderer_binding="res_anticline_three_zones",
            quality_score=0.94,
        ),
        # --- Space / Satellite Orbit ---
        SemanticAsset(
            asset_id="sat_03_orbital_velocity",
            category="specialized_renderer",
            display_name="Satellite Orbital Velocity & Gravity Balance",
            description="Earth globe with orbiting satellite showing tangential velocity and inward gravity vector",
            supported_concepts=("satellite_orbital_velocity_balance",),
            object_type="satellite",
            domain_compatibility=("space", "science"),
            environment_compatibility=("earth_orbital_space",),
            allowed_actions=("orbital_motion",),
            negative_object_types=("celestial_planet",),
            negative_domains=("history",),
            renderer_binding="sat_03_orbital_velocity",
            quality_score=0.96,
        ),
        # --- History ---
        SemanticAsset(
            asset_id="rome_layered_strata",
            category="specialized_renderer",
            display_name="Roman Multi-Layer Road Foundation",
            description="Four-layer ancient Roman road cross-section with basalt pavers and pozzolana mortar",
            supported_concepts=("historical_roman_road_engineering", "historical_construction"),
            object_type="historical_road",
            domain_compatibility=("history",),
            environment_compatibility=("historical_environment",),
            allowed_actions=("historical_construction",),
            renderer_binding="rome_layered_strata",
            quality_score=0.92,
        ),
        # --- Universal Declarative Templates (Topic-Independent!) ---
        SemanticAsset(
            asset_id="univ_biological_process",
            category="declarative_template",
            display_name="Universal Biological Process Cutaway",
            description="Declarative layered biological diagram (leaf/cell/organ) with photon, molecule, and transport animation",
            supported_concepts=("photosynthesis_light_energy_conversion", "biological_process", "cellular_transport"),
            object_type="biological_cell",
            domain_compatibility=("biology", "science"),
            environment_compatibility=("biological_cross_section", "general_explanatory_stage", "universal"),
            allowed_actions=("biological_conversion", "evaporation_condensation", "progressive_reveal"),
            negative_domains=("engineering", "geophysics", "history", "space", "energy"),
            provenance="procedurally_generated",
            quality_score=0.90,
        ),
        SemanticAsset(
            asset_id="univ_historical_reconstruction",
            category="declarative_template",
            display_name="Universal Historical Scene Reconstruction",
            description="Declarative period-appropriate historical architecture, landscape, and artifact composition",
            supported_concepts=("historical_reconstruction", "historical_construction"),
            object_type="historical_road",
            domain_compatibility=("history",),
            environment_compatibility=("historical_environment", "universal"),
            allowed_actions=("historical_construction", "progressive_reveal"),
            negative_domains=("engineering", "biology", "geophysics", "space"),
            provenance="procedurally_generated",
            quality_score=0.88,
        ),
        SemanticAsset(
            asset_id="univ_structural_mechanics",
            category="declarative_template",
            display_name="Universal Structural & Mechanical Diagram",
            description="Declarative engineering structure with tension/compression vectors and load animation",
            supported_concepts=("structural_load_distribution", "mechanical_interaction", "structural_engineering"),
            object_type="structural_bridge",
            domain_compatibility=("engineering", "science"),
            environment_compatibility=("structural_diagram", "urban_valley", "universal"),
            allowed_actions=("load_distribution", "buildings_oscillate_laterally", "progressive_reveal"),
            negative_domains=("biology", "history"),
            provenance="procedurally_generated",
            quality_score=0.90,
        ),
        SemanticAsset(
            asset_id="univ_orbital_mechanics",
            category="declarative_template",
            display_name="Universal Orbital Mechanics Visualization",
            description="Declarative celestial body and orbiting spacecraft with velocity and gravity vectors",
            supported_concepts=("satellite_orbital_velocity_balance", "orbital_mechanics"),
            object_type="celestial_planet",
            domain_compatibility=("space", "science"),
            environment_compatibility=("earth_orbital_space", "universal"),
            allowed_actions=("orbital_motion", "progressive_reveal"),
            negative_domains=("biology", "history", "engineering"),
            provenance="procedurally_generated",
            quality_score=0.90,
        ),
        SemanticAsset(
            asset_id="univ_mechanism_cutaway",
            category="declarative_template",
            display_name="Universal Physical Mechanism Cutaway",
            description="Declarative cross-section with animated particles, waves, optical prisms, neural gates, and directional force arrows",
            supported_concepts=("physical_mechanism", "wave_propagation", "optical_refraction", "cognitive_filtering", "energy_conversion", "biological_conversion", "load_distribution", "acoustic_interference"),
            object_type="physical_object",
            domain_compatibility=("science", "phenomena", "psychology", "technology", "geophysics", "geology", "energy", "engineering", "biology", "universal"),
            environment_compatibility=("subsurface_crust", "biological_cross_section", "structural_diagram", "cognitive_neural_stage", "atmospheric_optical_stage", "general_explanatory_stage", "universal"),
            allowed_actions=("wave_propagation", "optical_refraction", "cognitive_filtering", "sensor_detection", "story_progression", "biological_conversion", "evaporation_condensation", "electronic_switching", "load_distribution", "progressive_reveal"),
            provenance="procedurally_generated",
            quality_score=0.85,
        ),
        SemanticAsset(
            asset_id="univ_story_illustration",
            category="declarative_template",
            display_name="Story & Folklore Dramatic Illustration",
            description="Stylized narrative stage supporting atmospheric lighting, symbolic artifacts, and subtle progression",
            supported_concepts=("story_narrative", "historical_reconstruction", "progressive_reveal"),
            object_type="historical_artifact",
            domain_compatibility=("story", "history", "universal"),
            environment_compatibility=("narrative_drama_stage", "historical_environment", "general_explanatory_stage", "universal"),
            allowed_actions=("story_progression", "progressive_reveal", "historical_construction", "sensor_detection"),
            provenance="procedurally_generated",
            quality_score=0.88,
        ),
        SemanticAsset(
            asset_id="univ_neutral_diagram",
            category="neutral_diagram",
            display_name="Approved Neutral Explanatory Diagram",
            description="Conservative, semantically labeled concept-flow visualization for low-confidence or abstract segments",
            supported_concepts=("neutral_explanation",),
            object_type="abstract_concept",
            domain_compatibility=("universal",),
            environment_compatibility=("universal",),
            allowed_actions=("progressive_reveal",),
            provenance="procedurally_generated",
            quality_score=0.70,
        ),
    ]
    return SemanticAssetRegistry(assets)


_DEFAULT_REGISTRY: SemanticAssetRegistry | None = None


def get_default_registry() -> SemanticAssetRegistry:
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None:
        _DEFAULT_REGISTRY = build_default_registry()
    return _DEFAULT_REGISTRY
