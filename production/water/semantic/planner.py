"""Universal Semantic Visual Planner (Stage 5).

Converts NarrativeSegmentAlignments into validated SceneGraphs using a strict
semantic resolution ladder (no forced exhaustion or unrelated fallbacks):
  1. Validated specialized renderer from SemanticAssetRegistry
  2. Declarative primitive SceneGraph composition
  3. Explicitly approved neutral explanatory diagram (low-confidence)
  4. Explicit unresolved status + mandatory human review
"""
from __future__ import annotations

from typing import Any

from production.water.semantic.analyzer import analyze_episode_semantics
from production.water.semantic.asset_registry import SemanticAssetRegistry, get_default_registry
from production.water.semantic.contracts import EpisodeSemanticPlan, NarrativeSegmentAlignment, SemanticConcept
from production.water.semantic.scene_graph import (
    AnimationSpec,
    ObjectRelationship,
    SceneCamera,
    SceneEnvironment,
    SceneGraph,
    SceneLabel,
    SceneObject,
)


def _compose_declarative_objects(concept: SemanticConcept) -> tuple[list[SceneObject], list[SceneLabel], str]:
    """Build domain-independent declarative objects, labels, and camera movement from a SemanticConcept."""
    ent_types = set(concept.entity_types())
    actions = set(concept.actions)
    domain = concept.hierarchy.domain
    objs: list[SceneObject] = []
    labels: list[SceneLabel] = []
    cam_move = "push_in"

    if domain == "biology" or "biological_cell" in ent_types:
        objs.append(
            SceneObject(
                id="primary_chloroplast",
                primitive="chloroplast",
                object_type="biological_cell",
                role="primary",
                layer=1,
                position=(0.5, 0.48),
                motion_class="stationary",
                animation=AnimationSpec(type="static", amplitude=0.0, frequency=1.0),
                properties={"internal_process": "photons_and_molecular_transport"},
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.74), accent=True))
        cam_move = "zoom_in"
    elif domain in ("history", "story") or "historical_road" in ent_types or "story_motif" in ent_types:
        objs.append(
            SceneObject(
                id="historical_structure",
                primitive="artifact",
                object_type="historical_artifact" if domain == "story" else "historical_road",
                role="primary",
                layer=1,
                position=(0.5, 0.50),
                motion_class="stationary",
                animation=AnimationSpec(type="progressive_reveal", amplitude=0.0, frequency=1.0),
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.73), accent=True))
        cam_move = "pan_right"
    elif "structural_bridge" in ent_types or domain == "engineering":
        # Principle 3 (Natural Object Behavior): Bridge towers, deck, and anchorage remain
        # stationary unless narration explicitly describes seismic/storm swaying; dynamism comes
        # from camera motion + moving force/load vectors along the cables and towers.
        explicit_sway = "buildings_oscillate_laterally" in actions
        objs.append(
            SceneObject(
                id="primary_bridge",
                primitive="bridge",
                object_type="structural_bridge",
                role="primary",
                layer=1,
                position=(0.5, 0.48),
                motion_class="moving" if explicit_sway else "stationary",
                animation=(
                    AnimationSpec(type="oscillation", amplitude=0.45, frequency=1.0)
                    if explicit_sway
                    else AnimationSpec(type="static", amplitude=0.0, frequency=1.0)
                ),
            )
        )
        objs.append(
            SceneObject(
                id="load_vector",
                primitive="arrows",
                object_type="force_vector",
                role="indicator",
                layer=2,
                position=(0.5, 0.64),
                motion_class="moving",
                relationships=[ObjectRelationship(type="interacting_with", target="primary_bridge", strength=0.4)],
                animation=AnimationSpec(type="translation", amplitude=0.4, frequency=1.0, direction=(1.0, 0.0)),
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.75), accent=True))
        cam_move = "pan_left"
    elif "urban_building" in ent_types and "buildings_oscillate_laterally" in actions:
        objs.append(
            SceneObject(
                id="ground_wave",
                primitive="waves",
                object_type="seismic_wave",
                role="secondary",
                layer=0,
                position=(0.5, 0.56),
                motion_class="moving",
                animation=AnimationSpec(type="wave_propagation", amplitude=1.2, frequency=1.2),
            )
        )
        objs.append(
            SceneObject(
                id="urban_skyline",
                primitive="buildings",
                object_type="urban_building",
                role="primary",
                layer=1,
                position=(0.5, 0.54),
                motion_class="moving",
                relationships=[ObjectRelationship(type="above", target="ground_wave", strength=0.3)],
                animation=AnimationSpec(type="oscillation", amplitude=1.3, frequency=1.2),
            )
        )
        labels.append(SceneLabel(text="LATERAL SEISMIC OSCILLATION", position=(0.5, 0.75), accent=True))
        cam_move = "pan_left"
    elif "seismograph" in ent_types:
        objs.append(
            SceneObject(
                id="borehole_seismometer_station",
                primitive="seismograph",
                object_type="seismograph",
                role="primary",
                layer=1,
                position=(0.5, 0.49),
                motion_class="stationary",
                animation=AnimationSpec(type="static", amplitude=0.0, frequency=1.0),
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.74), accent=True))
        cam_move = "zoom_in"
    elif "acoustic_wave" in ent_types:
        objs.append(
            SceneObject(
                id="acoustic_interference_wave",
                primitive="wave_front",
                object_type="acoustic_wave",
                role="primary",
                layer=1,
                position=(0.5, 0.50),
                scale=1.05,
                motion_class="moving",
                animation=AnimationSpec(type="wave_propagation", amplitude=1.4, frequency=1.6),
            )
        )
        labels.append(SceneLabel(text="ANTI-PHASE WAVE CANCELLATION", position=(0.5, 0.74), accent=True))
        cam_move = "tracking"
    elif "celestial_planet" in ent_types or "satellite" in ent_types or domain == "space":
        objs.append(
            SceneObject(
                id="orbital_system",
                primitive="celestial_body",
                object_type="satellite",
                role="primary",
                layer=1,
                position=(0.5, 0.46),
                motion_class="moving",
                animation=AnimationSpec(type="rotation", amplitude=1.0, frequency=1.0),
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.74), accent=True))
        cam_move = "tracking"
    elif "wave_propagation" in actions or "seismic_wave" in ent_types:
        objs.append(
            SceneObject(
                id="wave_front",
                primitive="waves",
                object_type="seismic_wave",
                role="primary",
                layer=1,
                position=(0.5, 0.48),
                motion_class="moving",
                animation=AnimationSpec(type="wave_propagation", amplitude=1.0, frequency=1.1),
            )
        )
        objs.append(
            SceneObject(
                id="medium_particles",
                primitive="particles",
                object_type="physical_object",
                role="secondary",
                layer=2,
                position=(0.5, 0.50),
                motion_class="moving",
                relationships=[ObjectRelationship(type="causing_movement_in", target="wave_front", strength=0.5)],
                animation=AnimationSpec(type="particle_motion", amplitude=0.9, frequency=1.0),
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.75), accent=True))
        cam_move = "pan_right"
    elif domain == "psychology" or "cognitive_network" in ent_types:
        objs.append(
            SceneObject(
                id="prefrontal_neural_gate",
                primitive="neural_network",
                object_type="cognitive_network",
                role="primary",
                layer=1,
                position=(0.5, 0.48),
                motion_class="moving",
                animation=AnimationSpec(type="particle_motion", amplitude=0.95, frequency=1.1),
            )
        )
        objs.append(
            SceneObject(
                id="synaptic_signal_stream",
                primitive="waves",
                object_type="physical_object",
                role="secondary",
                layer=2,
                position=(0.5, 0.54),
                motion_class="moving",
                relationships=[ObjectRelationship(type="interacting_with", target="prefrontal_neural_gate", strength=0.4)],
                animation=AnimationSpec(type="wave_propagation", amplitude=0.8, frequency=1.0),
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.74), accent=True))
        cam_move = "push_in"
    elif domain == "phenomena" or "optical_phenomenon" in ent_types:
        objs.append(
            SceneObject(
                id="atmospheric_ice_prism",
                primitive="optical_prism",
                object_type="optical_phenomenon",
                role="primary",
                layer=1,
                position=(0.5, 0.47),
                motion_class="moving",
                animation=AnimationSpec(type="wave_propagation", amplitude=1.0, frequency=1.1),
            )
        )
        objs.append(
            SceneObject(
                id="refracted_light_photons",
                primitive="particles",
                object_type="physical_object",
                role="secondary",
                layer=2,
                position=(0.5, 0.50),
                motion_class="moving",
                relationships=[ObjectRelationship(type="causing_movement_in", target="atmospheric_ice_prism", strength=0.5)],
                animation=AnimationSpec(type="particle_motion", amplitude=0.85, frequency=1.05),
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.74), accent=True))
        cam_move = "tracking"
    elif "water_body" in ent_types or "sensor_detection" in actions or domain in ("oceanography", "hydrology", "climate"):
        objs.append(
            SceneObject(
                id="ocean_current_waves",
                primitive="waves",
                object_type="water_body",
                role="primary",
                layer=1,
                position=(0.5, 0.48),
                motion_class="moving",
                animation=AnimationSpec(type="wave_propagation", amplitude=1.05, frequency=1.0),
            )
        )
        objs.append(
            SceneObject(
                id="thermal_salinity_particles",
                primitive="particles",
                object_type="physical_object",
                role="secondary",
                layer=2,
                position=(0.5, 0.50),
                motion_class="moving",
                relationships=[ObjectRelationship(type="causing_movement_in", target="ocean_current_waves", strength=0.6)],
                animation=AnimationSpec(type="particle_motion", amplitude=0.85, frequency=1.05),
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.75), accent=True))
        cam_move = "tracking"
    else:
        # Neutral explanatory concept diagram
        objs.append(
            SceneObject(
                id="concept_flow_nodes",
                primitive="neutral_nodes",
                object_type="abstract_concept",
                role="primary",
                layer=1,
                position=(0.5, 0.48),
                motion_class="stationary",
                animation=AnimationSpec(type="progressive_reveal", amplitude=0.0, frequency=1.0),
            )
        )
        labels.append(SceneLabel(text=concept.concept.replace("_", " "), position=(0.5, 0.72), accent=False))
        cam_move = "push_in"

    return objs, labels, cam_move


def _audio_cue_for_concept(concept: SemanticConcept) -> str:
    dom = concept.hierarchy.domain
    acts = set(concept.actions)
    if dom == "geophysics":
        if "fault_rupture_slip" in acts:
            return "earth_rupture"
        if "buildings_oscillate_laterally" in acts:
            return "structural_sway"
        if "sensor_detection" in acts:
            return "instrument_ping"
        return "earth_rumble"
    if dom in ("energy", "engineering"):
        return "mechanical_hum"
    if dom == "space":
        return "space_resonance"
    if dom == "history":
        return "historical_ambience"
    if dom == "biology":
        return "organic_pulse"
    if dom == "psychology":
        return "organic_pulse"
    if dom == "phenomena":
        return "ambient_pulse"
    return "ambient_pulse"


def plan_segment_scene(
    alignment: NarrativeSegmentAlignment,
    registry: SemanticAssetRegistry | None = None,
    *,
    prev_asset_id: str | None = None,
    stage_suffix: str = "",
) -> tuple[NarrativeSegmentAlignment, SceneGraph]:
    """Resolve one NarrativeSegmentAlignment into a validated SceneGraph without forced irrelevant fallbacks."""
    reg = registry or get_default_registry()
    concept = alignment.primary_concept
    env = SceneEnvironment(
        environment_id=concept.spatial_context,
        domain=concept.hierarchy.domain,
    )

    # Low-confidence narration -> conservative neutral diagram + mandatory human review
    if concept.uncertain or concept.confidence < 0.45:
        objs, labels, cam_move = _compose_declarative_objects(concept)
        # Force neutral_nodes if uncertain so we never fabricate detailed visuals
        objs = [
            SceneObject(
                id="neutral_concept_diagram",
                primitive="neutral_nodes",
                object_type="abstract_concept",
                role="primary",
                layer=1,
                position=(0.5, 0.48),
                animation=AnimationSpec(type="progressive_reveal"),
            )
        ]
        alignment.scene_id = f"scene_{alignment.segment_id}_neutral"
        alignment.selected_assets = ["univ_neutral_diagram"]
        alignment.visual_relevance_score = round(max(0.35, concept.confidence), 3)
        alignment.semantic_status = "neutral_fallback"
        alignment.resolution_strategy = "neutral_diagram"
        alignment.human_review_required = True
        alignment.issues.append("Low semantic confidence: using conservative neutral diagram; human review required")
        sg = SceneGraph(
            scene_id=alignment.scene_id,
            segment_id=alignment.segment_id,
            concept=concept.concept,
            environment=env,
            camera=SceneCamera(movement=cam_move),
            objects=objs,
            labels=labels,
            narration=alignment.narration,
            caption=alignment.caption,
            start_time=alignment.start_time,
            end_time=alignment.end_time,
            audio_cue=_audio_cue_for_concept(concept),
            resolution_strategy="neutral_diagram",
            confidence=concept.confidence,
        )
        return alignment, sg

    # Step 1: Retrieve ranked compatible assets (excluding consecutive repeat when alternatives exist)
    matches = reg.retrieve(concept, exclude_ids={prev_asset_id} if prev_asset_id else None, allow_neutral=False, limit=5)
    if not matches and prev_asset_id:
        matches = reg.retrieve(concept, allow_neutral=False, limit=5)

    # Filter specialized renderers by strict action compatibility so we never pick an
    # action-mismatched specialized asset (e.g. wave diagram on a sensor_detection segment).
    def _spec_action_ok(m: Any) -> bool:
        ok, _reason = reg.check_action_compatibility(m.asset, concept)
        return ok

    best_spec = next(
        (m for m in matches if m.asset.category == "specialized_renderer" and m.score >= 7.0 and _spec_action_ok(m)),
        None,
    )
    if best_spec is None and prev_asset_id:
        all_matches = reg.retrieve(concept, allow_neutral=False, limit=5)
        best_spec = next(
            (m for m in all_matches if m.asset.category == "specialized_renderer" and m.score >= 7.0 and _spec_action_ok(m)),
            None,
        )
    if best_spec is not None:
        r_bind = best_spec.asset.renderer_binding or best_spec.asset.asset_id
        if stage_suffix and prev_asset_id == best_spec.asset.asset_id:
            r_bind = f"{r_bind}:{stage_suffix}"
        alignment.scene_id = f"scene_{alignment.segment_id}_{best_spec.asset.asset_id}"
        alignment.selected_assets = [best_spec.asset.asset_id]
        alignment.visual_relevance_score = min(1.0, round(best_spec.score / 16.0, 3))
        alignment.semantic_status = "aligned"
        alignment.resolution_strategy = "specialized_asset"
        sg = SceneGraph(
            scene_id=alignment.scene_id,
            segment_id=alignment.segment_id,
            concept=concept.concept,
            environment=env,
            camera=SceneCamera(movement="push_in"),
            objects=[
                SceneObject(
                    id=f"bound_{best_spec.asset.asset_id}",
                    primitive=best_spec.asset.object_type,
                    object_type=best_spec.asset.object_type,
                    role="primary",
                    animation=AnimationSpec(type="oscillation" if "oscillat" in concept.intended_visual_explanation else "progressive_reveal"),
                )
            ],
            specialized_renderer=r_bind,
            narration=alignment.narration,
            caption=alignment.caption,
            start_time=alignment.start_time,
            end_time=alignment.end_time,
            audio_cue=_audio_cue_for_concept(concept),
            resolution_strategy="specialized_asset",
            confidence=concept.confidence,
        )
        return alignment, sg

    # Step 2: Compose directly from validated declarative primitives (generalizes to unseen topics!)
    objs, labels, cam_move = _compose_declarative_objects(concept)
    is_neutral = all(o.primitive == "neutral_nodes" for o in objs)
    action_ok_matches = [m for m in matches if _spec_action_ok(m)]
    if action_ok_matches:
        template_id = action_ok_matches[0].asset.asset_id
    elif is_neutral:
        template_id = "univ_neutral_diagram"
    elif concept.hierarchy.domain == "engineering":
        template_id = "univ_structural_mechanics"
    elif concept.hierarchy.domain == "biology":
        template_id = "univ_biological_process"
    elif concept.hierarchy.domain == "history":
        template_id = "univ_historical_reconstruction"
    elif concept.hierarchy.domain == "story":
        template_id = "univ_story_illustration"
    else:
        template_id = "univ_mechanism_cutaway"

    alignment.scene_id = f"scene_{alignment.segment_id}_{concept.concept[:28]}"
    alignment.selected_assets = [template_id]
    alignment.visual_relevance_score = round(0.84 if not is_neutral else 0.58, 3)
    alignment.semantic_status = "neutral_fallback" if is_neutral else "composed_primitive"
    alignment.resolution_strategy = "neutral_diagram" if is_neutral else "composed_primitive"
    if is_neutral:
        alignment.human_review_required = True
        alignment.issues.append("Composed with neutral diagram; verify visual specificity in human review")

    sg = SceneGraph(
        scene_id=alignment.scene_id,
        segment_id=alignment.segment_id,
        concept=concept.concept,
        environment=env,
        camera=SceneCamera(movement=cam_move),
        objects=objs,
        labels=labels,
        narration=alignment.narration,
        caption=alignment.caption,
        start_time=alignment.start_time,
        end_time=alignment.end_time,
        audio_cue=_audio_cue_for_concept(concept),
        resolution_strategy=alignment.resolution_strategy,
        confidence=concept.confidence,
    )
    return alignment, sg


_VISUAL_STAGE_ARC: tuple[str, ...] = (
    "establish",
    "zoom_detail",
    "cutaway",
    "force_flow",
    "micro_mechanism",
    "synthesis",
)

_CAMERA_BY_STAGE: dict[str, str] = {
    "establish": "push_in",
    "zoom_detail": "zoom_in",
    "cutaway": "pan_right",
    "force_flow": "tracking",
    "micro_mechanism": "pan_left",
    "synthesis": "pull_out",
}


_STAGE_COMPOSITION_PALETTE: dict[str, tuple[str, ...]] = {
    "establish": ("wide_establishing", "environmental_perspective", "medium_subject", "overhead_view"),
    "zoom_detail": ("medium_subject", "macro_detail", "structural_detail", "side_view"),
    "cutaway": ("cross_sectional_cutaway", "structural_detail", "macro_detail", "side_view"),
    "force_flow": ("side_view", "tracking_shot", "cross_sectional_cutaway", "structural_detail"),
    "micro_mechanism": ("macro_detail", "conceptual_diagram", "structural_detail", "cross_sectional_cutaway"),
    "synthesis": ("environmental_perspective", "wide_establishing", "full_scene_synthesis", "full_scene_synthesis"),
}

_COMPOSITION_CAMERA_MAP: dict[str, str] = {
    "wide_establishing": "push_in",
    "environmental_perspective": "pan_right",
    "medium_subject": "dolly_in",
    "macro_detail": "macro_to_micro",
    "cross_sectional_cutaway": "focus_shift",
    "structural_detail": "pan_right",
    "side_view": "pan_left",
    "tracking_shot": "tracking",
    "overhead_view": "dolly_out",
    "conceptual_diagram": "push_in",
    "full_scene_synthesis": "pull_out",
}


def select_composition_type(
    concept: SemanticConcept,
    stage: str,
    sub_index: int,
    prev_composition: str | None = None,
    used_counts: dict[str, int] | None = None,
) -> str:
    """Select a meaningful shot composition based on narrative intent, scale, and stage.

    Maximizes within-episode composition uniqueness across all 11 valid compositions
    while avoiding back-to-back repetition and preserving spatial/character continuity.
    """
    palette = list(_STAGE_COMPOSITION_PALETTE.get(stage, ("wide_establishing", "medium_subject", "macro_detail")))
    narr_low = concept.intended_visual_explanation.lower()
    scale = str(concept.properties.get("scale") or "meso")

    # Build ordered preference list matched to narrative intent & scale
    if scale == "micro" and stage in ("zoom_detail", "cutaway", "micro_mechanism"):
        preferred = ["macro_detail", "cross_sectional_cutaway", "conceptual_diagram", "structural_detail"]
    elif "vertical_transport" in concept.processes and stage in ("establish", "zoom_detail"):
        preferred = ["wide_establishing", "environmental_perspective", "side_view", "tracking_shot"]
    elif "cutaway" in narr_low or "subsurface" in narr_low or "beneath" in narr_low:
        preferred = ["cross_sectional_cutaway", "structural_detail", "side_view", "macro_detail"]
    else:
        preferred = list(palette)

    # Append remaining valid compositions as secondary narrative-safe options to lift uniqueness
    all_candidates: list[str] = []
    for c in preferred + palette + list(_COMPOSITION_CAMERA_MAP.keys()):
        if c not in all_candidates:
            all_candidates.append(c)

    if used_counts is not None:
        # Pick the least-used composition that does not repeat prev_composition (unless synthesis hold).
        # Prioritize stage-appropriate preferred compositions first (preserving domain causal motion)
        # before expanding into secondary valid compositions to maximize episode uniqueness.
        eligible = [c for c in all_candidates if not (prev_composition and c == prev_composition and stage != "synthesis")]
        if not eligible:
            eligible = all_candidates
        primary_unused = [c for c in preferred if c in eligible and used_counts.get(c, 0) == 0]
        if primary_unused:
            return primary_unused[0]
        any_unused = [c for c in eligible if used_counts.get(c, 0) == 0]
        if any_unused:
            return any_unused[0]
        primary_set = set(preferred)
        return min(eligible, key=lambda c: (used_counts.get(c, 0), 0 if c in primary_set else 1, all_candidates.index(c)))

    cand = preferred[sub_index % len(preferred)]
    if prev_composition and cand == prev_composition and stage != "synthesis":
        for alt in all_candidates:
            if alt != prev_composition:
                cand = alt
                break
    return cand


def select_camera_movement(composition_type: str, stage: str, concept: SemanticConcept) -> str:
    """Pair composition type and physical process with purposeful, non-random camera movement."""
    if "vertical_transport" in concept.processes and composition_type in ("side_view", "tracking_shot"):
        return "tilt_up"
    return _COMPOSITION_CAMERA_MAP.get(composition_type, _CAMERA_BY_STAGE.get(stage, "push_in"))


_STAGE_DOMAIN_HEADLINES: dict[tuple[str, str], tuple[str, str]] = {
    ("biology", "establish"): ("Solar capture.", "SUNLIGHT & LEAF CANOPY"),
    ("biology", "zoom_detail"): ("Chloroplasts.", "CHLOROPLAST THYLAKOID STACKS"),
    ("biology", "cutaway"): ("Leaf tissue.", "MESOPHYLL CELLULAR CUTAWAY"),
    ("biology", "force_flow"): ("Light reactions.", "WATER SPLITTING -> O2 & ELECTRONS"),
    ("biology", "micro_mechanism"): ("Carbon fixation.", "MULTI-STEP CALVIN CYCLE -> SUGARS"),
    ("biology", "synthesis"): ("Living energy.", "WHOLE-PLANT ENERGY SYNTHESIS"),
    ("engineering", "establish"): ("Spanning valleys.", "SUSPENSION BRIDGE ARCHITECTURE"),
    ("engineering", "zoom_detail"): ("Cable & saddle.", "MAIN CABLE & TOWER SADDLE"),
    ("engineering", "cutaway"): ("Bedrock anchors.", "SUBSURFACE ANCHORAGE CUTAWAY"),
    ("engineering", "force_flow"): ("Load path.", "DECK -> HANGERS -> MAIN CABLES"),
    ("engineering", "micro_mechanism"): ("Truss stiffness.", "TRIANGULAR STEEL TRUSS BALANCE"),
    ("engineering", "synthesis"): ("Equilibrium.", "TENSION-COMPRESSION EQUILIBRIUM"),
    ("geophysics", "establish"): ("Beneath the city.", "TECTONIC FAULT SYSTEM"),
    ("geophysics", "zoom_detail"): ("Elastic rupture.", "STORED ELASTIC STRAIN RELEASE"),
    ("geophysics", "cutaway"): ("Wave mechanics.", "P-WAVE VS S-WAVE PROPAGATION"),
    ("geophysics", "force_flow"): ("Lateral shear.", "ADJACENT BLOCK LATERAL SHEAR"),
    ("geophysics", "micro_mechanism"): ("Wave detection.", "BOREHOLE SEISMOGRAPH SENSING"),
    ("geophysics", "synthesis"): ("Early warning.", "EPICENTER & ALERT SYSTEM"),
}


def _editorial_headline_for(concept: SemanticConcept, stage: str) -> tuple[str, str, str]:
    """Return domain-grounded (kicker, headline, callout_label) without off-domain lexical leaks."""
    dom = concept.hierarchy.domain.lower()
    kicker = f"{dom.upper()} ATLAS / {stage.replace('_', ' ').upper()}"
    if (dom, stage) in _STAGE_DOMAIN_HEADLINES:
        hl, callout = _STAGE_DOMAIN_HEADLINES[(dom, stage)]
        return kicker, hl, callout
    if concept.uncertain or concept.confidence < 0.55:
        return kicker, f"{dom.capitalize()} overview.", f"{dom.upper()} CONCEPT OVERVIEW"
    clean_words = [
        w for w in concept.concept.replace("_", " ").split()
        if len(w) >= 4 and w not in {"does", "that", "this", "from", "with", "into", "each", "deep"}
    ][:2]
    hl = (" ".join(clean_words).capitalize() + ".") if clean_words else f"{dom.capitalize()} mechanism."
    callout = " ".join(clean_words).upper() if clean_words else f"{dom.upper()} MECHANISM"
    return kicker, hl, callout


def plan_episode_scene_graphs(
    episode: dict[str, Any],
    shots: list[dict[str, Any]] | None = None,
    registry: SemanticAssetRegistry | None = None,
    *,
    job_id: str | None = None,
    asset_db_path: str | None = None,
) -> tuple[EpisodeSemanticPlan, list[SceneGraph]]:
    """Run full narrative semantic analysis + multi-stage scene graph planning for an episode.

    Integrates live Asset Intelligence (`SceneVisualSpec`, `score_visual_relevance`,
    `evaluate_scene_narration_alignment`, and SQLite reuse tracking) into every planned segment.
    """
    from core.asset_intelligence import (
        ASSET_TYPE_RECURRING_CHARACTER,
        ASSET_TYPE_REUSABLE_VISUAL,
        AssetIntelligenceLibrary,
        AssetRecord,
        SceneVisualSpec,
        evaluate_scene_narration_alignment,
        seed_default_asset_catalog,
    )

    plan = analyze_episode_semantics(episode, shots=shots)
    reg = registry or get_default_registry()
    scene_graphs: list[SceneGraph] = []
    prev_asset: str | None = None
    total = max(1, len(plan.segments))
    world_id = f"world_{plan.inferred_domain}"

    # Live Asset Intelligence Library (persists asset decisions & reuse counts in SQLite)
    ai_lib = AssetIntelligenceLibrary(db_path=asset_db_path)
    seed_default_asset_catalog(ai_lib)
    resolved_job_id = str(job_id or episode.get("job_id") or episode.get("topic") or "episode_live")[:80]
    topic_str = str(episode.get("topic") or plan.topic or "")
    # Ensure recurring TerraMind presenter ("Aria") is registered as RECURRING_CHARACTER
    ai_lib.register_asset(AssetRecord(
        asset_id="char_aria_presenter",
        asset_type=ASSET_TYPE_RECURRING_CHARACTER,
        title="Aria TerraMind Presenter",
        description="Consistent original TerraMind science guide presenter.",
        semantic_tags=["presenter", "guide", "character", "aria"],
        scientific_domain="universal",
        related_topics=["all"],
        related_claims=[],
        visual_subject="science_guide",
        creation_job_id="terramind_core",
        source_episode="TerraMind Studio Core",
    ))
    episode_ai_records: list[dict[str, Any]] = []
    episode_used_ids: set[str] = set()
    prev_subject = ""

    prev_comp: str | None = None
    comp_counts: dict[str, int] = {}
    stage_counts: dict[str, int] = {}
    for idx, seg in enumerate(plan.segments):
        stage_idx = min(len(_VISUAL_STAGE_ARC) - 1, int((idx / total) * len(_VISUAL_STAGE_ARC)))
        stage = _VISUAL_STAGE_ARC[stage_idx]
        sub_idx = stage_counts.get(stage, 0)
        stage_counts[stage] = sub_idx + 1

        seg, sg = plan_segment_scene(seg, reg, prev_asset_id=prev_asset, stage_suffix=f"seg{idx + 1}_{stage}")
        sg.visual_stage = stage
        comp = select_composition_type(
            seg.primary_concept,
            stage,
            sub_idx,
            prev_composition=prev_comp,
            used_counts=comp_counts,
        )
        sg.composition_type = comp
        comp_counts[comp] = comp_counts.get(comp, 0) + 1
        prev_comp = comp
        sg.persistent_world_id = world_id
        cam_move = select_camera_movement(comp, stage, seg.primary_concept)
        sg.camera = SceneCamera(movement=cam_move, intensity=0.10, parallax_strength=0.35)
        kicker, headline, callout = _editorial_headline_for(seg.primary_concept, stage)
        sg.editorial_kicker = kicker
        sg.editorial_headline = headline
        is_scene_one = (idx == 0) or (seg.segment_id.startswith("S01_") and seg.start_time < 4.5)
        sg.layout_ownership = "opening_title" if is_scene_one else "scene_editorial"

        # Live Narrative-to-Visual Spec & Asset Intelligence selection (Part 2)
        vis_spec = SceneVisualSpec(
            scene_id=seg.segment_id,
            narration_segment=seg.narration,
            factual_concept=seg.primary_concept.concept,
            visual_subject=seg.primary_concept.intended_visual_explanation or sg.concept,
            visual_action=", ".join(seg.primary_concept.actions) or cam_move,
            environment=sg.environment.environment_id,
            camera_movement=cam_move,
            composition=comp,
            asset_selection=(seg.selected_assets[0] if seg.selected_assets else ""),
            expected_visual_message=f"{headline} {callout}".strip() or seg.primary_concept.intended_visual_explanation,
            scientific_domain=plan.inferred_domain,
            topic=topic_str,
        )
        ai_sel = ai_lib.select_asset_for_scene(
            vis_spec,
            job_id=resolved_job_id,
            prev_scene_subject=prev_subject,
            episode_used_asset_ids=episode_used_ids,
        )
        if ai_sel.get("selected_asset_id"):
            episode_used_ids.add(str(ai_sel["selected_asset_id"]))
        align_ev = evaluate_scene_narration_alignment(vis_spec)
        episode_ai_records.append({
            "segment_id": seg.segment_id,
            "visual_spec": vis_spec.to_dict(),
            "asset_intelligence": ai_sel,
            "narration_alignment": align_ev,
        })
        prev_subject = vis_spec.visual_subject

        # Universal TerraMind Presenter ("Aria") state & motion-graphic UI metadata
        _stage_presenter_map = {
            "establish": ("pointing", "excited", "none", 0.66, 0.08),
            "zoom_detail": ("explaining", "smile", "none", 0.60, 0.12),
            "cutaway": ("showing_diagram", "thinking", "none", 0.56, 0.16),
            "force_flow": ("pointing", "serious", "none", 0.58, 0.14),
            "micro_mechanism": ("holding_object", "thinking", "tablet", 0.56, 0.16),
            "synthesis": ("raising_hand", "smile", "none", 0.64, 0.08),
        }
        p_pose, p_expr, p_prop, p_scale, p_tint = _stage_presenter_map.get(stage, ("explaining", "smile", "none", 0.60, 0.10))
        sg.presenter = {
            "visible": True,
            "pose": p_pose,
            "expression": p_expr,
            "prop": p_prop,
            "scale": min(0.58, p_scale),
            "anchor_x": 0.87,
            "speaking_level": 0.55,
            "lighting_tint": p_tint,
        }
        _stage_step = {"establish": 1, "zoom_detail": 1, "cutaway": 2, "force_flow": 3, "micro_mechanism": 3, "synthesis": 4}.get(stage, 1)
        sg.step_index = _stage_step
        sg.total_steps = 4
        sg.section_pill = f"{_stage_step}/4 · {headline.rstrip('.').upper()}"
        # Concise domain-grounded motion chip (max 1 chip to avoid visual clutter)
        sg.motion_chips = [callout[:28]] if (sub_idx == 0 and not is_scene_one) else []

        # Replace raw concept-slug callout with domain-grounded callout
        if sg.labels:
            sg.labels[0] = SceneLabel(text=callout, position=sg.labels[0].position, accent=sg.labels[0].accent)
        scene_graphs.append(sg)
        if seg.selected_assets:
            prev_asset = seg.selected_assets[0]
    assign_visual_modes_70_30(scene_graphs, default_domain=plan.inferred_domain, episode_topic=topic_str)
    plan.human_review_required = any(s.human_review_required for s in plan.segments) or plan.overall_confidence < 0.60
    episode["asset_intelligence_report"] = episode_ai_records
    episode["visual_mode_ratio_report"] = measure_visual_mode_ratio(scene_graphs)
    return plan, scene_graphs


def assign_visual_modes_70_30(
    scene_graphs: list[SceneGraph],
    *,
    default_domain: str = "science",
    target_3d_ratio: float = 0.30,
    episode_topic: str = "",
) -> dict[str, Any]:
    """Assign 70% 2D (`65–75%`) and 30% Low-Poly 3D (`25–35%`) duration mix across shots."""
    from production.water.semantic.lowpoly_3d import select_lowpoly_model

    n = len(scene_graphs)
    if n == 0:
        return measure_visual_mode_ratio(scene_graphs)

    durations = [max(0.5, float(sg.end_time) - float(sg.start_time)) for sg in scene_graphs]
    total_dur = sum(durations) or 1.0
    target_3d_dur = total_dur * target_3d_ratio

    # Score candidate shots for 3D suitability (hero establish, cutaway, force_flow, micro_mechanism)
    stage_pref = {
        "micro_mechanism": 1.0,
        "cutaway": 0.92,
        "force_flow": 0.85,
        "establish": 0.78,
        "zoom_detail": 0.72,
        "synthesis": 0.65,
    }
    scored_indices = sorted(
        range(n),
        key=lambda idx: (
            stage_pref.get(scene_graphs[idx].visual_stage, 0.7)
            + (0.12 if idx == 0 else 0.0)
            + (0.08 if (idx % 3 == 1) else 0.0)
        ),
        reverse=True,
    )

    for sg in scene_graphs:
        sg.visual_mode = "2d_motion"
        sg.lowpoly_model = None

    chosen_3d: set[int] = set()
    cur_3d_dur = 0.0
    # Greedy pass avoiding consecutive 3D shots first while staying strictly within <= 0.35
    for allow_adj in (False, True):
        for idx in scored_indices:
            if idx in chosen_3d:
                continue
            if not allow_adj and ((idx - 1) in chosen_3d or (idx + 1) in chosen_3d):
                continue
            d_i = durations[idx]
            new_ratio = (cur_3d_dur + d_i) / total_dur
            cur_ratio = cur_3d_dur / total_dur
            if new_ratio <= 0.35 and abs(new_ratio - target_3d_ratio) <= abs(cur_ratio - target_3d_ratio) + 0.03:
                chosen_3d.add(idx)
                cur_3d_dur += d_i
            elif cur_ratio < 0.25 and new_ratio <= 0.35:
                chosen_3d.add(idx)
                cur_3d_dur += d_i
        if 0.25 <= (cur_3d_dur / total_dur) <= 0.35:
            break

    # Deterministic 1-for-1 / bounded refinement so ratio lands strictly inside [0.25, 0.35] when achievable
    if not (0.25 <= (cur_3d_dur / total_dur) <= 0.35) and n >= 3:
        best_set: set[int] = set(chosen_3d)
        best_err = abs((cur_3d_dur / total_dur) - target_3d_ratio) + (0.5 if (cur_3d_dur / total_dur) > 0.35 or (cur_3d_dur / total_dur) < 0.25 else 0.0)
        # Try pairs and triples or single swaps sorted cleanly by duration closeness
        for cand_idx in range(n):
            r1 = durations[cand_idx] / total_dur
            err1 = abs(r1 - target_3d_ratio) + (0.0 if 0.25 <= r1 <= 0.35 else 0.5)
            if err1 < best_err:
                best_err, best_set = err1, {cand_idx}
            for cand2 in range(cand_idx + 1, n):
                r2 = (durations[cand_idx] + durations[cand2]) / total_dur
                adj_pen = 0.02 if (cand2 == cand_idx + 1) else 0.0
                err2 = abs(r2 - target_3d_ratio) + adj_pen + (0.0 if 0.25 <= r2 <= 0.35 else 0.5)
                if err2 < best_err:
                    best_err, best_set = err2, {cand_idx, cand2}
                if not (0.25 <= (sum(durations[k] for k in best_set) / total_dur) <= 0.35) and n >= 6:
                    for cand3 in range(cand2 + 1, n):
                        r3 = (durations[cand_idx] + durations[cand2] + durations[cand3]) / total_dur
                        err3 = abs(r3 - target_3d_ratio) + (0.0 if 0.25 <= r3 <= 0.35 else 0.5)
                        if err3 < best_err:
                            best_err, best_set = err3, {cand_idx, cand2, cand3}
        chosen_3d = best_set

    # Edge fallback if timeline has >= 3 shots and zero 3D selected yet
    if n >= 3 and not chosen_3d:
        best = min(range(n), key=lambda i: abs((durations[i] / total_dur) - target_3d_ratio))
        chosen_3d.add(best)

    for idx in sorted(chosen_3d):
        sg = scene_graphs[idx]
        sg.visual_mode = "lowpoly_3d"
        dom = getattr(sg.environment, "domain", default_domain) or default_domain
        sg.lowpoly_model = select_lowpoly_model(dom, sg.concept, sg.narration, topic=episode_topic)

    return measure_visual_mode_ratio(scene_graphs)


def measure_visual_mode_ratio(scene_graphs: list[SceneGraph]) -> dict[str, Any]:
    """Measure exact duration breakdown between 2D Motion Graphics and Low-Poly 3D."""
    d_2d = 0.0
    d_3d = 0.0
    modes: list[dict[str, Any]] = []
    for sg in scene_graphs:
        dur = max(0.5, float(sg.end_time) - float(sg.start_time))
        vm = str(getattr(sg, "visual_mode", "2d_motion") or "2d_motion")
        if vm == "lowpoly_3d":
            d_3d += dur
        else:
            d_2d += dur
        modes.append({
            "scene_id": sg.scene_id,
            "visual_mode": vm,
            "lowpoly_model": getattr(sg, "lowpoly_model", None),
            "duration_s": round(dur, 3),
        })
    tot = d_2d + d_3d
    r2 = round(d_2d / tot, 4) if tot > 0 else 0.0
    r3 = round(d_3d / tot, 4) if tot > 0 else 0.0
    return {
        "total_duration_s": round(tot, 3),
        "duration_2d_s": round(d_2d, 3),
        "duration_3d_s": round(d_3d, 3),
        "ratio_2d": r2,
        "ratio_3d": r3,
        "within_target_band": (0.65 <= r2 <= 0.75) and (0.25 <= r3 <= 0.35),
        "target_band": {"2d": [0.65, 0.75], "lowpoly_3d": [0.25, 0.35]},
        "shot_count": len(scene_graphs),
        "shots_3d": sum(1 for m in modes if m["visual_mode"] == "lowpoly_3d"),
        "shot_modes": modes,
    }
