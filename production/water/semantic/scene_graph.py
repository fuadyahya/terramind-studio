"""Declarative Scene Graph schema with object relationships and animation specs (Stage 3)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


VALID_RELATIONSHIPS = frozenset({
    "attached_to",
    "connected_to",
    "inside",
    "above",
    "below",
    "moving_toward",
    "moving_away",
    "interacting_with",
    "causing_movement_in",
    "following",
    "surrounding",
    "rotating_around",
})

VALID_ANIMATIONS = frozenset({
    "static",
    "translation",
    "rotation",
    "scaling",
    "oscillation",
    "deformation",
    "morphing",
    "path_following",
    "particle_motion",
    "wave_propagation",
    "progressive_reveal",
    "camera_tracking",
    "parallax",
    "depth_movement",
    "mechanical_interaction",
})

VALID_CAMERA_MOVEMENTS = frozenset({
    "static",
    "pan_left",
    "pan_right",
    "tilt_up",
    "tilt_down",
    "zoom_in",
    "zoom_out",
    "push_in",
    "pull_out",
    "dolly_in",
    "dolly_out",
    "tracking",
    "orbit",
    "dolly",
    "parallax",
    "focus_shift",
    "macro_to_micro",
})

VALID_COMPOSITIONS = frozenset({
    "wide_establishing",
    "medium_subject",
    "macro_detail",
    "cross_sectional_cutaway",
    "environmental_perspective",
    "tracking_shot",
    "overhead_view",
    "side_view",
    "structural_detail",
    "conceptual_diagram",
    "full_scene_synthesis",
})


@dataclass
class ObjectRelationship:
    """Spatial or causal relationship between two objects in a SceneGraph."""

    type: str
    target: str
    strength: float = 1.0

    def validate(self, valid_ids: set[str]) -> list[str]:
        errs: list[str] = []
        if self.type not in VALID_RELATIONSHIPS:
            errs.append(f"Invalid relationship type: {self.type}")
        if self.target not in valid_ids:
            errs.append(f"Relationship target '{self.target}' not found in scene objects")
        return errs

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AnimationSpec:
    """Deterministic time-based animation specification for a SceneObject."""

    type: str = "progressive_reveal"
    amplitude: float = 1.0
    frequency: float = 1.0
    phase: float = 0.0
    direction: tuple[float, float] = (1.0, 0.0)
    easing: str = "ease_in_out"

    def validate(self) -> list[str]:
        errs: list[str] = []
        if self.type not in VALID_ANIMATIONS:
            errs.append(f"Invalid animation type: {self.type}")
        return errs

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["direction"] = list(self.direction)
        return d


@dataclass
class SceneObject:
    """Reusable declarative visual object inside a SceneGraph."""

    id: str
    primitive: str  # buildings | waves | particles | celestial_body | machine | artifact | chloroplast | bridge | arrows | cross_section | paths | neutral_nodes
    object_type: str
    role: str = "primary"  # primary | secondary | background | indicator
    layer: int = 1  # 0=far background, 1=midground, 2=foreground, 3=annotations
    position: tuple[float, float] = (0.5, 0.5)  # normalized (0..1, 0..1)
    scale: float = 1.0
    material: str = "illustrated_matte"
    animation: AnimationSpec = field(default_factory=AnimationSpec)
    relationships: list[ObjectRelationship] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)
    motion_class: str = "stationary"  # stationary | moving

    def validate(self, valid_ids: set[str]) -> list[str]:
        errs: list[str] = []
        if not self.id.strip():
            errs.append("SceneObject.id required")
        if self.motion_class not in ("stationary", "moving"):
            errs.append(f"Invalid motion_class: {self.motion_class}")
        errs.extend(self.animation.validate())
        for rel in self.relationships:
            errs.extend(rel.validate(valid_ids))
        return errs

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "primitive": self.primitive,
            "object_type": self.object_type,
            "role": self.role,
            "layer": self.layer,
            "position": list(self.position),
            "scale": self.scale,
            "material": self.material,
            "motion_class": self.motion_class,
            "animation": self.animation.to_dict(),
            "relationships": [r.to_dict() for r in self.relationships],
            "properties": dict(self.properties),
        }


@dataclass
class SceneCamera:
    """Declarative camera specification with explanatory movement."""

    camera_type: str = "cinematic_orthographic"
    movement: str = "push_in"
    intensity: float = 0.08
    parallax_strength: float = 0.25

    def validate(self) -> list[str]:
        if self.movement not in VALID_CAMERA_MOVEMENTS:
            return [f"Invalid camera movement: {self.movement}"]
        return []

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SceneEnvironment:
    """Environment backdrop, lighting, and domain style context."""

    environment_id: str
    domain: str = "science"
    lighting: str = "editorial_balanced"
    palette_key: str = "seismic_earth"
    layers: list[str] = field(default_factory=lambda: ["sky_backdrop", "midground", "foreground"])

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SceneLabel:
    """Anchored callout or explanatory label inside the scene."""

    text: str
    position: tuple[float, float] = (0.5, 0.72)
    accent: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "position": list(self.position), "accent": bool(self.accent)}


@dataclass
class SceneGraph:
    """Complete declarative description of one animated educational scene."""

    scene_id: str
    segment_id: str
    concept: str
    environment: SceneEnvironment
    camera: SceneCamera = field(default_factory=SceneCamera)
    objects: list[SceneObject] = field(default_factory=list)
    labels: list[SceneLabel] = field(default_factory=list)
    specialized_renderer: str | None = None
    narration: str = ""
    caption: str = ""
    start_time: float = 0.0
    end_time: float = 3.5
    transition_in: str = "cut"
    transition_out: str = "cut"
    audio_cue: str = "ambient_pulse"
    resolution_strategy: str = "composed_primitive"  # specialized_asset | composed_primitive | neutral_diagram | unresolved
    confidence: float = 0.8
    visual_stage: str = "establish"  # establish | zoom_detail | cutaway | force_flow | micro_mechanism | synthesis
    composition_type: str = "wide_establishing"
    persistent_world_id: str = ""
    editorial_kicker: str = ""
    editorial_headline: str = ""
    layout_ownership: str = "scene_editorial"  # opening_title | scene_editorial
    presenter: dict[str, Any] | None = None
    motion_chips: list[str] = field(default_factory=list)
    step_index: int = 0
    total_steps: int = 4
    section_pill: str = ""
    visual_mode: str = "2d_motion"  # 2d_motion | lowpoly_3d
    lowpoly_model: str | None = None

    def validate(self) -> list[str]:
        errs: list[str] = []
        if not self.scene_id.strip():
            errs.append("SceneGraph.scene_id required")
        if not self.concept.strip():
            errs.append("SceneGraph.concept required")
        if self.end_time < self.start_time:
            errs.append("SceneGraph end_time < start_time")
        if self.composition_type not in VALID_COMPOSITIONS:
            errs.append(f"Invalid composition_type: {self.composition_type}")
        errs.extend(self.camera.validate())
        valid_ids = {o.id for o in self.objects}
        for obj in self.objects:
            errs.extend(obj.validate(valid_ids))
        if not self.specialized_renderer and not self.objects and self.resolution_strategy != "unresolved":
            errs.append("SceneGraph must declare either specialized_renderer or at least one SceneObject")
        return errs

    def to_dict(self) -> dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "segment_id": self.segment_id,
            "concept": self.concept,
            "environment": self.environment.to_dict(),
            "camera": self.camera.to_dict(),
            "objects": [o.to_dict() for o in self.objects],
            "labels": [l.to_dict() for l in self.labels],
            "specialized_renderer": self.specialized_renderer,
            "narration": self.narration,
            "caption": self.caption,
            "start_time": round(float(self.start_time), 3),
            "end_time": round(float(self.end_time), 3),
            "transition_in": self.transition_in,
            "transition_out": self.transition_out,
            "audio_cue": self.audio_cue,
            "resolution_strategy": self.resolution_strategy,
            "confidence": round(float(self.confidence), 4),
            "visual_stage": self.visual_stage,
            "composition_type": self.composition_type,
            "persistent_world_id": self.persistent_world_id,
            "editorial_kicker": self.editorial_kicker,
            "editorial_headline": self.editorial_headline,
            "layout_ownership": self.layout_ownership,
            "presenter": dict(self.presenter) if isinstance(self.presenter, dict) else None,
            "motion_chips": list(self.motion_chips),
            "step_index": int(self.step_index),
            "total_steps": int(self.total_steps),
            "section_pill": self.section_pill,
            "visual_mode": str(self.visual_mode or "2d_motion"),
            "lowpoly_model": self.lowpoly_model,
        }
