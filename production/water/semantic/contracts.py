"""Validated semantic contracts and narrative-to-visual alignment schemas (Stage 1)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


VALID_ENTITY_KINDS = frozenset({
    "physical_object",
    "location",
    "phenomenon",
    "organism",
    "machine",
    "structure",
    "celestial_body",
    "historical_artifact",
    "person_role",
    "abstract_concept",
})

VALID_SEMANTIC_STATUSES = frozenset({
    "pending",
    "aligned",
    "composed_primitive",
    "neutral_fallback",
    "unresolved",
    "rejected",
})

VALID_EVIDENCE_EPISTEMIC = frozenset({
    "established_fact",
    "source_supported",
    "interpretation",
    "simplification",
    "uncertain",
})


@dataclass
class ConceptHierarchy:
    """Multi-level concept taxonomy (e.g. Earthquake -> Seismic Waves -> Surface Waves -> Building Sway)."""

    domain: str
    subdomain: str
    phenomenon: str
    specific_concept: str
    kind: str = "mechanism"  # general | specific | physical_object | abstract | process | event | mechanism | historical_period | phenomenon

    def path(self) -> list[str]:
        return [p for p in (self.domain, self.subdomain, self.phenomenon, self.specific_concept) if p]

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "subdomain": self.subdomain,
            "phenomenon": self.phenomenon,
            "specific_concept": self.specific_concept,
            "kind": self.kind,
            "path": self.path(),
        }


@dataclass
class SemanticEntity:
    """An extracted physical object, location, artifact, or concept in a narration segment."""

    name: str
    canonical_type: str
    kind: str = "physical_object"
    role: str = "primary"  # primary | secondary | environment | agent
    properties: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.name.strip():
            errors.append("SemanticEntity.name must be non-empty")
        if not self.canonical_type.strip():
            errors.append("SemanticEntity.canonical_type must be non-empty")
        if self.kind not in VALID_ENTITY_KINDS:
            errors.append(f"Invalid SemanticEntity.kind: {self.kind}")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CausalRelation:
    """Explicit cause-and-effect, spatial, or temporal relation between entities or processes."""

    source: str
    relation: str  # causes | precedes | inside | above | below | interacts_with | transforms_into | moves_toward
    target: str
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SemanticConcept:
    """Structured semantic understanding of a single narration segment."""

    concept: str
    hierarchy: ConceptHierarchy
    entities: list[SemanticEntity] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    processes: list[str] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)
    spatial_context: str = "general_stage"
    temporal_context: str = "present"
    causal_relations: list[CausalRelation] = field(default_factory=list)
    visual_priority: str = "high"  # high | medium | low
    explanation_mode: str = "cinematic_illustration"  # cinematic_illustration | physical_mechanism | scientific_diagram | geographic | historical_reconstruction | industrial_process | space_visualization | data_driven
    confidence: float = 0.0
    source_segment: str = ""
    evidence: list[str] = field(default_factory=list)
    intended_visual_explanation: str = ""
    uncertain: bool = False
    epistemic_status: str = "source_supported"

    def entity_types(self) -> list[str]:
        return [e.canonical_type for e in self.entities]

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.concept.strip():
            errors.append("SemanticConcept.concept must be non-empty")
        if not (0.0 <= float(self.confidence) <= 1.0):
            errors.append(f"SemanticConcept.confidence out of [0,1]: {self.confidence}")
        if self.epistemic_status not in VALID_EVIDENCE_EPISTEMIC:
            errors.append(f"Invalid epistemic_status: {self.epistemic_status}")
        for ent in self.entities:
            errors.extend(ent.validate())
        return errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "concept": self.concept,
            "hierarchy": self.hierarchy.to_dict(),
            "entities": [e.to_dict() for e in self.entities],
            "actions": list(self.actions),
            "processes": list(self.processes),
            "properties": dict(self.properties),
            "spatial_context": self.spatial_context,
            "temporal_context": self.temporal_context,
            "causal_relations": [r.to_dict() for r in self.causal_relations],
            "visual_priority": self.visual_priority,
            "explanation_mode": self.explanation_mode,
            "confidence": round(float(self.confidence), 4),
            "source_segment": self.source_segment,
            "evidence": list(self.evidence),
            "intended_visual_explanation": self.intended_visual_explanation,
            "uncertain": bool(self.uncertain),
            "epistemic_status": self.epistemic_status,
        }


@dataclass
class NarrativeSegmentAlignment:
    """Narrative-to-visual alignment contract for one timed segment."""

    segment_id: str
    narration: str
    start_time: float
    end_time: float
    caption: str
    primary_concept: SemanticConcept
    supporting_concepts: list[str] = field(default_factory=list)
    intended_visual_action: str = ""
    scene_id: str = ""
    selected_assets: list[str] = field(default_factory=list)
    animation_requirements: list[str] = field(default_factory=list)
    visual_relevance_score: float = 0.0
    confidence: float = 0.0
    semantic_status: str = "pending"
    resolution_strategy: str = "pending"  # specialized_asset | composed_primitive | neutral_diagram | unresolved
    human_review_required: bool = False
    issues: list[str] = field(default_factory=list)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.segment_id.strip():
            errors.append("NarrativeSegmentAlignment.segment_id required")
        if self.end_time < self.start_time:
            errors.append(f"Invalid timing: end_time {self.end_time} < start_time {self.start_time}")
        if self.semantic_status not in VALID_SEMANTIC_STATUSES:
            errors.append(f"Invalid semantic_status: {self.semantic_status}")
        errors.extend(self.primary_concept.validate())
        return errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "segment_id": self.segment_id,
            "narration": self.narration,
            "start_time": round(float(self.start_time), 3),
            "end_time": round(float(self.end_time), 3),
            "caption": self.caption,
            "primary_concept": self.primary_concept.to_dict(),
            "supporting_concepts": list(self.supporting_concepts),
            "entities": self.primary_concept.entity_types(),
            "intended_visual_action": self.intended_visual_action,
            "scene_id": self.scene_id,
            "selected_assets": list(self.selected_assets),
            "animation_requirements": list(self.animation_requirements),
            "visual_relevance_score": round(float(self.visual_relevance_score), 4),
            "confidence": round(float(self.confidence), 4),
            "validation": {
                "semantic_status": self.semantic_status,
                "resolution_strategy": self.resolution_strategy,
                "confidence": round(float(self.confidence), 4),
                "human_review_required": bool(self.human_review_required),
                "issues": list(self.issues),
            },
        }


@dataclass
class EpisodeSemanticPlan:
    """Complete episode-level semantic understanding and segment alignments."""

    topic: str
    pillar: str
    inferred_domain: str
    segments: list[NarrativeSegmentAlignment] = field(default_factory=list)
    concept_progression: list[str] = field(default_factory=list)
    overall_confidence: float = 0.0
    human_review_required: bool = False
    schema_version: str = "1.0"

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.topic.strip():
            errors.append("EpisodeSemanticPlan.topic required")
        for seg in self.segments:
            errors.extend(seg.validate())
        return errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "topic": self.topic,
            "pillar": self.pillar,
            "inferred_domain": self.inferred_domain,
            "overall_confidence": round(float(self.overall_confidence), 4),
            "human_review_required": bool(self.human_review_required),
            "concept_progression": list(self.concept_progression),
            "segments": [s.to_dict() for s in self.segments],
        }
