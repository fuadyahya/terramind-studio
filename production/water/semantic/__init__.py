"""TerraMind Universal Semantic Visual Production System.

Layered, domain-independent semantic understanding, alignment, asset registry,
declarative scene graph, universal animation/camera rendering, semantic QA,
domain adapters, and procedural audio storytelling.
"""
from __future__ import annotations

from production.water.semantic.contracts import (
    CausalRelation,
    ConceptHierarchy,
    EpisodeSemanticPlan,
    NarrativeSegmentAlignment,
    SemanticConcept,
    SemanticEntity,
)
from production.water.semantic.analyzer import (
    analyze_episode_semantics,
    analyze_narration_segment,
)
from production.water.semantic.asset_registry import (
    AssetMatchResult,
    SemanticAsset,
    SemanticAssetRegistry,
    get_default_registry,
)
from production.water.semantic.scene_graph import (
    AnimationSpec,
    ObjectRelationship,
    SceneCamera,
    SceneEnvironment,
    SceneGraph,
    SceneLabel,
    SceneObject,
)
from production.water.semantic.declarative_renderer import render_scene_graph
from production.water.semantic.planner import plan_episode_scene_graphs, plan_segment_scene
from production.water.semantic.semantic_qa import (
    build_semantic_review_pack,
    evaluate_episode_semantic_qa,
    evaluate_segment_semantic_qa,
)
from production.water.semantic.audio_storytelling import (
    mix_storytelling_audio,
    synthesize_semantic_foley,
)
from production.water.semantic.domain_adapters import validate_episode_with_domain_adapter

__all__ = [
    "AnimationSpec",
    "AssetMatchResult",
    "CausalRelation",
    "ConceptHierarchy",
    "EpisodeSemanticPlan",
    "NarrativeSegmentAlignment",
    "ObjectRelationship",
    "SceneCamera",
    "SceneEnvironment",
    "SceneGraph",
    "SceneLabel",
    "SceneObject",
    "SemanticAsset",
    "SemanticAssetRegistry",
    "SemanticConcept",
    "SemanticEntity",
    "analyze_episode_semantics",
    "analyze_narration_segment",
    "build_semantic_review_pack",
    "evaluate_episode_semantic_qa",
    "evaluate_segment_semantic_qa",
    "get_default_registry",
    "mix_storytelling_audio",
    "plan_episode_scene_graphs",
    "plan_segment_scene",
    "render_scene_graph",
    "synthesize_semantic_foley",
    "validate_episode_with_domain_adapter",
]
