"""Multi-level Semantic Visual QA & Enhanced Visual Review Pack (Stage 6).

Evaluates 5 validation levels:
  Level 1 — Structural validation (SceneGraph + Alignment schema)
  Level 2 — Semantic validation (Asset compatibility, negative exclusions, 12 defect categories)
  Level 3 — Visual validation (Rendered pixel richness & motion across start/mid/end frames)
  Level 4 — Temporal validation (Caption sync, interval coverage, no mid-segment drift)
  Level 5 — Human review escalation (mandatory flag for low-confidence or unresolved scenes)
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

from production.water.semantic.asset_registry import SemanticAssetRegistry, get_default_registry
from production.water.semantic.contracts import EpisodeSemanticPlan, NarrativeSegmentAlignment
from production.water.semantic.declarative_renderer import render_scene_graph
from production.water.semantic.scene_graph import SceneGraph


DEFECT_CATEGORIES = frozenset({
    "wrong_domain",
    "wrong_object",
    "wrong_action",
    "wrong_environment",
    "missing_primary_object",
    "contradictory_visual",
    "irrelevant_visual",
    "stale_scene",
    "incorrect_stage_transition",
    "caption_visual_mismatch",
    "incomplete_concept_explanation",
    "repetitive_composition",
    "unjustified_generic_fallback",
    "unjustified_object_motion",
    "unrelated_legacy_renderer",
})

# Naturally stationary object types that must NOT oscillate/rotate/translate unless
# narration explicitly describes a physical force moving them.
STATIONARY_OBJECT_TYPES = frozenset({
    "structural_bridge",
    "urban_building",
    "historical_road",
    "seismograph",
    "biological_cell",
    "mountain",
    "rock_layer",
    "abstract_concept",
})

_DOMAIN_COMPAT_GROUPS: dict[str, frozenset[str]] = {
    "engineering": frozenset({"engineering", "science", "physics"}),
    "biology": frozenset({"biology", "science", "medicine"}),
    "geophysics": frozenset({"geophysics", "geology", "science", "technology"}),
    "geology": frozenset({"geology", "geophysics", "science", "energy"}),
    "energy": frozenset({"energy", "geology", "engineering", "science"}),
    "space": frozenset({"space", "science", "physics"}),
    "history": frozenset({"history"}),
    "story": frozenset({"story", "history"}),
    "psychology": frozenset({"psychology", "biology", "science", "medicine"}),
    "phenomena": frozenset({"phenomena", "science", "geophysics", "geology", "physics", "space"}),
    "science": frozenset({"science", "geophysics", "geology", "biology", "physics", "engineering", "space", "phenomena", "psychology"}),
}


@dataclass
class SemanticDefect:
    category: str
    severity: str  # blocking | warning
    segment_id: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SegmentSemanticQAResult:
    segment_id: str
    scene_id: str
    status: str  # PASSED | NEEDS_HUMAN_REVIEW | FAILED
    score: float
    confidence: float
    level_1_structural_pass: bool
    level_2_semantic_pass: bool
    level_3_visual_pass: bool
    level_4_temporal_pass: bool
    human_review_required: bool
    defects: list[SemanticDefect] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "segment_id": self.segment_id,
            "scene_id": self.scene_id,
            "status": self.status,
            "score": round(float(self.score), 3),
            "confidence": round(float(self.confidence), 3),
            "levels": {
                "L1_structural": self.level_1_structural_pass,
                "L2_semantic": self.level_2_semantic_pass,
                "L3_visual": self.level_3_visual_pass,
                "L4_temporal": self.level_4_temporal_pass,
                "L5_human_review_required": self.human_review_required,
            },
            "defects": [d.to_dict() for d in self.defects],
            "evidence": list(self.evidence),
        }


def evaluate_segment_semantic_qa(
    alignment: NarrativeSegmentAlignment,
    scene_graph: SceneGraph,
    *,
    registry: SemanticAssetRegistry | None = None,
    prev_scene_graph: SceneGraph | None = None,
    verify_pixels: bool = True,
    pal: dict[str, str] | None = None,
    episode_domain: str = "",
    bound_renderer: str = "",
) -> SegmentSemanticQAResult:
    """Run Levels 1–5 & Three Independent QA Gates (A: Semantic, B: Animation/Motion, C: Rendered Visual)."""
    reg = registry or get_default_registry()
    defects: list[SemanticDefect] = []
    evidence: list[str] = []

    # --- Level 1: Structural schema validation ---
    struct_errs = alignment.validate() + scene_graph.validate()
    l1_pass = len(struct_errs) == 0
    for err in struct_errs:
        defects.append(SemanticDefect("incomplete_concept_explanation", "blocking", alignment.segment_id, err))

    # --- Gate A (Level 2): Semantic planning, episode-domain coherence, asset & action checks ---
    concept = alignment.primary_concept
    l2_pass = True
    if not alignment.selected_assets and not scene_graph.objects:
        l2_pass = False
        defects.append(SemanticDefect("missing_primary_object", "blocking", alignment.segment_id, "No selected asset or scene object"))

    # Episode-domain coherence guard: prevent cross-domain hijack (e.g. biology leaf in engineering bridge)
    ep_dom = str(episode_domain or "").lower().strip()
    seg_dom = str(concept.hierarchy.domain or "").lower().strip()
    if ep_dom and seg_dom and ep_dom in _DOMAIN_COMPAT_GROUPS:
        allowed_doms = _DOMAIN_COMPAT_GROUPS[ep_dom]
        if seg_dom not in allowed_doms:
            l2_pass = False
            defects.append(
                SemanticDefect(
                    "wrong_domain",
                    "blocking",
                    alignment.segment_id,
                    f"Segment domain '{seg_dom}' leaks outside episode domain '{ep_dom}'",
                )
            )

    for aid in alignment.selected_assets:
        base_aid = str(aid).partition(":")[0]
        asset = reg.get(base_aid)
        if asset is None:
            continue
        if ep_dom and ep_dom in asset.negative_domains:
            l2_pass = False
            defects.append(
                SemanticDefect(
                    "wrong_domain",
                    "blocking",
                    alignment.segment_id,
                    f"Asset '{base_aid}' explicitly excludes episode domain '{ep_dom}'",
                )
            )
            continue
        match = reg.score_asset(asset, concept)
        if not match.compatible:
            l2_pass = False
            rej_text = "; ".join(match.rejection_reasons) or "Asset incompatible with narration concept"
            # Classify defect precisely
            cat = "wrong_object"
            low_rej = rej_text.lower()
            if "domain" in low_rej or "anachronistic" in low_rej:
                cat = "wrong_environment"
            elif "generic" in low_rej:
                cat = "unjustified_generic_fallback"
            defects.append(SemanticDefect(cat, "blocking", alignment.segment_id, f"{base_aid}: {rej_text}"))
        else:
            evidence.append(f"asset={base_aid} score={match.score:.2f} ({', '.join(match.reasons)})")

            # Reusable asset-action compatibility check (supports multi-actor scenes while rejecting wrong/contradictory actions)
            act_ok, act_reason = reg.check_action_compatibility(asset, concept)
            if not act_ok:
                l2_pass = False
                defects.append(
                    SemanticDefect(
                        "wrong_action",
                        "blocking",
                        alignment.segment_id,
                        act_reason,
                    )
                )

    # --- Gate B: Animation execution & Natural Object Behavior validation (Principle 3) ---
    justified_structural_motion = bool(
        set(concept.actions) & {"buildings_oscillate_laterally", "fault_rupture_slip"}
    )
    for obj in scene_graph.objects:
        if obj.object_type in STATIONARY_OBJECT_TYPES:
            if obj.animation.type in ("oscillation", "rotation", "scaling", "translation") and not justified_structural_motion:
                l2_pass = False
                defects.append(
                    SemanticDefect(
                        "unjustified_object_motion",
                        "blocking",
                        alignment.segment_id,
                        f"Stationary object '{obj.id}' ({obj.object_type}) has unjustified animation '{obj.animation.type}'",
                    )
                )

    # --- Gate C (Renderer Integrity): Block unrouted legacy composed:* panels ---
    effective_renderer = str(bound_renderer or scene_graph.specialized_renderer or "")
    if effective_renderer.startswith("composed:"):
        l2_pass = False
        defects.append(
            SemanticDefect(
                "unrelated_legacy_renderer",
                "blocking",
                alignment.segment_id,
                f"Unvalidated legacy renderer '{effective_renderer}' bypassed semantic declarative routing",
            )
        )

    # Caption vs narration mismatch check
    narr_words = {w for w in alignment.narration.lower().split() if len(w) >= 4}
    cap_words = {w for w in alignment.caption.lower().split() if len(w) >= 4}
    if narr_words and cap_words and len(narr_words & cap_words) / max(1, len(narr_words)) < 0.35:
        l2_pass = False
        defects.append(
            SemanticDefect(
                "caption_visual_mismatch",
                "blocking",
                alignment.segment_id,
                "Caption text diverges significantly from segment narration",
            )
        )

    # Repetitive consecutive composition check
    if prev_scene_graph is not None:
        same_spec = (
            scene_graph.specialized_renderer
            and prev_scene_graph.specialized_renderer
            and scene_graph.specialized_renderer == prev_scene_graph.specialized_renderer
        )
        if same_spec:
            defects.append(
                SemanticDefect(
                    "repetitive_composition",
                    "warning",
                    alignment.segment_id,
                    f"Consecutive identical renderer '{scene_graph.specialized_renderer}'",
                )
            )

    if alignment.resolution_strategy == "unresolved":
        l2_pass = False
        defects.append(SemanticDefect("irrelevant_visual", "blocking", alignment.segment_id, "Scene marked unresolved"))

    # --- Level 3: Visual pixel & motion verification ---
    l3_pass = True
    if verify_pixels and l1_pass:
        try:
            f_start = render_scene_graph(scene_graph, pal, 0.15)
            f_mid = render_scene_graph(scene_graph, pal, 0.50)
            f_end = render_scene_graph(scene_graph, pal, 0.85)
            rgb_mid = f_mid.crop((0, 180, 720, 960)).convert("RGB")
            extrema = rgb_mid.getextrema()
            non_blank = any(hi > lo + 20 for lo, hi in extrema)
            diff_sm = sum(ImageStat.Stat(ImageChops.difference(f_start.convert("RGB"), f_mid.convert("RGB"))).mean) / 3.0
            diff_me = sum(ImageStat.Stat(ImageChops.difference(f_mid.convert("RGB"), f_end.convert("RGB"))).mean) / 3.0
            motion_energy = max(diff_sm, diff_me)
            evidence.append(f"pixel_motion_energy={motion_energy:.2f}")
            if not non_blank:
                l3_pass = False
                defects.append(SemanticDefect("missing_primary_object", "blocking", alignment.segment_id, "Rendered frame is blank"))
            elif motion_energy < 0.08 and scene_graph.resolution_strategy != "neutral_diagram":
                defects.append(SemanticDefect("stale_scene", "warning", alignment.segment_id, f"Low frame motion energy ({motion_energy:.3f})"))
        except Exception as exc:
            l3_pass = False
            defects.append(SemanticDefect("contradictory_visual", "blocking", alignment.segment_id, f"Render exception: {exc}"))

    # --- Level 4: Temporal alignment ---
    l4_pass = True
    dur = scene_graph.end_time - scene_graph.start_time
    if dur <= 0.1 or abs(scene_graph.start_time - alignment.start_time) > 0.25 or abs(scene_graph.end_time - alignment.end_time) > 0.25:
        l4_pass = False
        defects.append(
            SemanticDefect(
                "incorrect_stage_transition",
                "blocking",
                alignment.segment_id,
                f"Temporal misalignment: scene [{scene_graph.start_time:.2f}, {scene_graph.end_time:.2f}] vs narration [{alignment.start_time:.2f}, {alignment.end_time:.2f}]",
            )
        )

    # --- Level 5: Scoring, confidence, and human-review escalation ---
    blocking = [d for d in defects if d.severity == "blocking"]
    warnings = [d for d in defects if d.severity == "warning"]
    human_review = bool(alignment.human_review_required or concept.uncertain or alignment.confidence < 0.60 or len(blocking) > 0)

    base_score = 5.0
    base_score -= 1.4 * len(blocking)
    base_score -= 0.35 * len(warnings)
    if alignment.resolution_strategy == "neutral_diagram":
        base_score = min(base_score, 3.8)
    score = max(0.0, min(5.0, base_score))

    if blocking:
        status = "FAILED"
    elif human_review:
        status = "NEEDS_HUMAN_REVIEW"
    else:
        status = "PASSED"

    return SegmentSemanticQAResult(
        segment_id=alignment.segment_id,
        scene_id=scene_graph.scene_id,
        status=status,
        score=score,
        confidence=alignment.confidence,
        level_1_structural_pass=l1_pass,
        level_2_semantic_pass=l2_pass,
        level_3_visual_pass=l3_pass,
        level_4_temporal_pass=l4_pass,
        human_review_required=human_review,
        defects=defects,
        evidence=evidence,
    )


def evaluate_episode_semantic_qa(
    plan: EpisodeSemanticPlan,
    scene_graphs: list[SceneGraph],
    *,
    registry: SemanticAssetRegistry | None = None,
    verify_pixels: bool = True,
    pal: dict[str, str] | None = None,
    asset_selection_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run full 5-level & 3-gate (A: Semantic, B: Animation/Motion, C: Rendered Visual) QA across all segments."""
    bound_by_id: dict[str, str] = {}
    if isinstance(asset_selection_report, dict):
        for row in asset_selection_report.get("selections") or []:
            if isinstance(row, dict) and row.get("shot_id"):
                bound_by_id[str(row["shot_id"])] = str(row.get("final_renderer") or "")

    results: list[SegmentSemanticQAResult] = []
    prev_sg: SceneGraph | None = None
    for seg, sg in zip(plan.segments, scene_graphs):
        res = evaluate_segment_semantic_qa(
            seg,
            sg,
            registry=registry,
            prev_scene_graph=prev_sg,
            verify_pixels=verify_pixels,
            pal=pal,
            episode_domain=plan.inferred_domain,
            bound_renderer=bound_by_id.get(seg.segment_id, ""),
        )
        results.append(res)
        prev_sg = sg

    failed = [r for r in results if r.status == "FAILED"]
    review_needed = [r for r in results if r.human_review_required]
    blocking_total = sum(1 for r in results for d in r.defects if d.severity == "blocking")
    avg_score = sum(r.score for r in results) / max(1, len(results))
    avg_conf = sum(r.confidence for r in results) / max(1, len(results))

    # Strict rule: a perfect score (or >= 4.0) is IMPOSSIBLE while any blocking defect exists!
    if blocking_total > 0:
        avg_score = min(avg_score, 3.8)

    if failed or blocking_total > 0:
        overall_status = "FAILED"
    elif review_needed:
        overall_status = "NEEDS_HUMAN_REVIEW"
    else:
        overall_status = "PASSED"

    gate_a_defects = [d for r in results for d in r.defects if d.severity == "blocking" and d.category in ("wrong_domain", "wrong_object", "wrong_action", "wrong_environment", "caption_visual_mismatch")]
    gate_b_defects = [d for r in results for d in r.defects if d.severity == "blocking" and d.category in ("unjustified_object_motion", "incorrect_stage_transition")]
    gate_c_defects = [d for r in results for d in r.defects if d.severity == "blocking" and d.category in ("unrelated_legacy_renderer", "missing_primary_object", "contradictory_visual")]

    # General-audience visual comprehension & composition repetition checks
    compositions = [str(getattr(sg, "composition_type", "wide_establishing") or "wide_establishing") for sg in scene_graphs]
    distinct_comps = sorted(set(compositions))
    unnecessary_repeats = 0
    for i in range(1, len(scene_graphs)):
        same_comp = compositions[i] == compositions[i - 1]
        same_stage = scene_graphs[i].visual_stage == scene_graphs[i - 1].visual_stage
        same_cam = scene_graphs[i].camera.movement == scene_graphs[i - 1].camera.movement
        # Intentional synthesis holds are allowed; identical static/same-camera consecutive shots are flagged
        if same_comp and same_stage and same_cam and scene_graphs[i].visual_stage != "synthesis":
            unnecessary_repeats += 1
    abstract_diagram_segs = [
        sg.segment_id for sg in scene_graphs
        if sg.resolution_strategy == "neutral_diagram"
        or (not sg.specialized_renderer and all(o.primitive == "neutral_nodes" for o in sg.objects))
    ]
    comp_diversity = round(len(distinct_comps) / max(1, min(len(scene_graphs), 6)), 3)
    comprehension_ok = len(abstract_diagram_segs) <= max(1, len(scene_graphs) // 10)

    return {
        "standard": "TerraMind Semantic & Animation QA v2.0 (3-Gate)",
        "topic": plan.topic,
        "inferred_domain": plan.inferred_domain,
        "status": overall_status,
        "overall_score_out_of_5": round(avg_score, 3),
        "overall_confidence": round(avg_conf, 3),
        "human_review_required": bool(review_needed or failed or not comprehension_ok),
        "segments_total": len(results),
        "segments_passed": sum(1 for r in results if r.status == "PASSED"),
        "segments_needing_review": [r.segment_id for r in review_needed],
        "segments_failed": [r.segment_id for r in failed],
        "blocking_defect_count": blocking_total,
        "gates": {
            "gate_a_semantic_planning": {"passed": len(gate_a_defects) == 0, "blocking_defects": len(gate_a_defects)},
            "gate_b_animation_execution": {"passed": len(gate_b_defects) == 0, "blocking_defects": len(gate_b_defects)},
            "gate_c_rendered_visual": {"passed": len(gate_c_defects) == 0, "blocking_defects": len(gate_c_defects)},
        },
        "composition_audit": {
            "distinct_compositions": distinct_comps,
            "distinct_count": len(distinct_comps),
            "composition_diversity_ratio": comp_diversity,
            "unnecessary_consecutive_repeats": unnecessary_repeats,
            "passed": unnecessary_repeats == 0,
        },
        "comprehension_audit": {
            "overly_abstract_segments": abstract_diagram_segs,
            "abstract_ratio": round(len(abstract_diagram_segs) / max(1, len(scene_graphs)), 3),
            "passed": comprehension_ok,
        },
        "segments": [r.to_dict() for r in results],
    }


def verify_visual_facts(
    plan: EpisodeSemanticPlan,
    scene_graphs: list[SceneGraph],
) -> dict[str, Any]:
    """Fact-Checker visual mechanism verification (Section 7).

    Returns PASS | NEEDS_REVISION | BLOCKED based on physical mechanism and
    object-behavior alignment against the narration.
    """
    issues: list[dict[str, str]] = []
    for seg, sg in zip(plan.segments, scene_graphs):
        concept = seg.primary_concept
        narr_low = seg.narration.lower()
        justified_sway = bool(set(concept.actions) & {"buildings_oscillate_laterally", "fault_rupture_slip"})
        for obj in sg.objects:
            if obj.object_type in STATIONARY_OBJECT_TYPES and obj.animation.type in ("oscillation", "rotation", "scaling", "translation") and not justified_sway:
                issues.append({
                    "segment_id": seg.segment_id,
                    "severity": "BLOCKED",
                    "detail": f"Stationary object '{obj.object_type}' animated with '{obj.animation.type}' without physical justification",
                })
        # Check for single-step CO2->glucose oversimplification in biology
        if concept.hierarchy.domain == "biology":
            for lbl in sg.labels:
                if "CARBON DIOXIDE -> GLUCOSE" in lbl.text.upper():
                    issues.append({
                        "segment_id": seg.segment_id,
                        "severity": "NEEDS_REVISION",
                        "detail": "Label oversimplifies multi-step Calvin cycle into single-step CO2 -> Glucose",
                    })
        # Check for figurative biological leak inside non-biology narration
        if plan.inferred_domain not in ("biology", "medicine", "science") and any(
            e.canonical_type == "biological_cell" for e in concept.entities
        ):
            issues.append({
                "segment_id": seg.segment_id,
                "severity": "BLOCKED",
                "detail": f"Biological entity extracted in '{plan.inferred_domain}' episode ('{narr_low[:48]}')",
            })

    if any(i["severity"] == "BLOCKED" for i in issues):
        status = "BLOCKED"
    elif issues:
        status = "NEEDS_REVISION"
    else:
        status = "PASS"
    return {
        "standard": "TerraMind Visual Fact-Check Gate v1.0",
        "status": status,
        "issue_count": len(issues),
        "issues": issues,
    }


def evaluate_five_principles_gate(
    plan: EpisodeSemanticPlan,
    scene_graphs: list[SceneGraph],
    semantic_qa_report: dict[str, Any],
    animation_qa_report: dict[str, Any],
    creative_qa_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Mandatory Five-Principle Final Gate (Section 24).

    Every principle is evaluated independently (YES/NO). A high score in one
    principle can never compensate for a NO in another.
    """
    comp_audit = semantic_qa_report.get("comprehension_audit") or {}
    compos_audit = semantic_qa_report.get("composition_audit") or {}
    gates = semantic_qa_report.get("gates") or {}
    cre = creative_qa_report or {}
    cre_dims = cre.get("dimensions") or {}

    p1_comprehension = bool(comp_audit.get("passed", True)) and int(semantic_qa_report.get("blocking_defect_count", 0)) == 0
    p2_alignment = bool((gates.get("gate_a_semantic_planning") or {}).get("passed", False)) and bool((gates.get("gate_c_rendered_visual") or {}).get("passed", False))
    p3_natural_motion = bool((gates.get("gate_b_animation_execution") or {}).get("passed", False)) and animation_qa_report.get("status") == "PASSED"
    p4_cinematography = bool(compos_audit.get("passed", True)) and (
        not cre_dims or (cre_dims.get("camera", {}).get("status") == "PASS" and cre_dims.get("depth", {}).get("status") == "PASS")
    )
    first_narr = (plan.segments[0].narration if plan.segments else "").strip()
    has_hook = ("?" in first_narr) or any(w in first_narr.lower() for w in ("how", "why", "what", "imagine", "ever wondered"))
    p5_curiosity = bool(has_hook) and (not cre_dims or cre_dims.get("hook", {}).get("status") == "PASS")

    principles = {
        "1_general_audience_comprehension": "YES" if p1_comprehension else "NO",
        "2_narration_animation_alignment": "YES" if p2_alignment else "NO",
        "3_natural_object_behavior": "YES" if p3_natural_motion else "NO",
        "4_cinematic_camera_and_editing": "YES" if p4_cinematography else "NO",
        "5_scene_to_scene_curiosity": "YES" if p5_curiosity else "NO",
    }
    all_yes = all(v == "YES" for v in principles.values())
    return {
        "standard": "TerraMind Five-Principle Final Gate v1.0",
        "passed": all_yes,
        "status": "PASSED" if all_yes else "FAILED",
        "principles": principles,
        "human_playback_required": True,
    }


def build_animation_qa_report(
    plan: EpisodeSemanticPlan,
    scene_graphs: list[SceneGraph],
    semantic_qa_report: dict[str, Any],
) -> dict[str, Any]:
    """Build dedicated Gate B Animation Execution & Natural Motion QA report (`animation_qa.json`)."""
    qa_by_id = {s["segment_id"]: s for s in semantic_qa_report.get("segments") or []}
    segment_rows: list[dict[str, Any]] = []
    blocking_count = 0
    for seg, sg in zip(plan.segments, scene_graphs):
        qa_entry = qa_by_id.get(seg.segment_id, {})
        motion_defects = [
            d for d in (qa_entry.get("defects") or [])
            if d.get("category") in ("unjustified_object_motion", "wrong_action", "incorrect_stage_transition")
        ]
        if any(d.get("severity") == "blocking" for d in motion_defects):
            blocking_count += 1
        segment_rows.append({
            "segment_id": seg.segment_id,
            "narration": seg.narration,
            "intended_action": seg.intended_visual_action,
            "camera_movement": sg.camera.movement,
            "objects": [
                {
                    "id": o.id,
                    "object_type": o.object_type,
                    "motion_class": getattr(o, "motion_class", "stationary"),
                    "animation_type": o.animation.type,
                    "amplitude": o.animation.amplitude,
                }
                for o in sg.objects
            ],
            "stationary_objects_respected": not any(d.get("category") == "unjustified_object_motion" for d in motion_defects),
            "defects": motion_defects,
            "status": "FAILED" if any(d.get("severity") == "blocking" for d in motion_defects) else "PASSED",
        })
    return {
        "standard": "TerraMind Animation QA v1.0 (Natural Object Behavior & Sync)",
        "topic": plan.topic,
        "inferred_domain": plan.inferred_domain,
        "status": "FAILED" if blocking_count > 0 else "PASSED",
        "segments_total": len(segment_rows),
        "segments_passed": sum(1 for r in segment_rows if r["status"] == "PASSED"),
        "blocking_defect_count": blocking_count,
        "segments": segment_rows,
    }


def build_semantic_review_pack(
    out_dir: Path,
    plan: EpisodeSemanticPlan,
    scene_graphs: list[SceneGraph],
    semantic_qa_report: dict[str, Any],
    *,
    pal: dict[str, str] | None = None,
    max_cards: int = 8,
) -> dict[str, str]:
    """Generate enhanced Visual Review Pack JSON + annotated visual sheet for human reviewers."""
    out_dir.mkdir(parents=True, exist_ok=True)
    qa_by_id = {s["segment_id"]: s for s in semantic_qa_report.get("segments") or []}

    cards = []
    for seg, sg in zip(plan.segments[:max_cards], scene_graphs[:max_cards]):
        qa_entry = qa_by_id.get(seg.segment_id, {})
        keyframe = render_scene_graph(sg, pal, 0.45).convert("RGB")
        kf_path = out_dir / f"keyframe_{seg.segment_id}.png"
        keyframe.save(kf_path)
        cards.append((seg, sg, qa_entry, keyframe, str(kf_path)))

    # Build annotated review contact sheet (4 columns x N rows)
    cols = min(4, max(1, len(cards)))
    rows = (len(cards) + cols - 1) // cols
    cw, ch = 360, 740
    sheet = Image.new("RGB", (cols * cw + 24, rows * ch + 64), (12, 16, 24))
    draw = ImageDraw.Draw(sheet)
    try:
        font_hdr = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18)
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13)
    except Exception:
        font_hdr = font_sm = ImageFont.load_default()

    draw.text(
        (16, 16),
        f"SEMANTIC REVIEW PACK | {plan.topic[:48]} | QA={semantic_qa_report['status']} ({semantic_qa_report['overall_score_out_of_5']}/5)",
        fill=(235, 242, 250),
        font=font_hdr,
    )
    for idx, (seg, sg, qa_entry, kf, _kfp) in enumerate(cards):
        r, c = divmod(idx, cols)
        x0, y0 = 12 + c * cw, 56 + r * ch
        thumb = kf.resize((336, 597), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (x0 + 6, y0 + 6))
        st = qa_entry.get("status", "UNKNOWN")
        st_col = (110, 235, 160) if st == "PASSED" else ((255, 200, 90) if st == "NEEDS_HUMAN_REVIEW" else (255, 100, 90))
        draw.text((x0 + 8, y0 + 608), f"{seg.segment_id} | {st} | conf={seg.confidence:.2f}", fill=st_col, font=font_sm)
        draw.text((x0 + 8, y0 + 628), f"Concept: {seg.primary_concept.concept[:36]}", fill=(220, 232, 244), font=font_sm)
        draw.text((x0 + 8, y0 + 648), f"Asset: {','.join(seg.selected_assets)[:36]}", fill=(165, 205, 235), font=font_sm)
        draw.text((x0 + 8, y0 + 668), f"Action: {seg.intended_visual_action[:36]}", fill=(230, 210, 150), font=font_sm)
        draw.text((x0 + 8, y0 + 688), f"Cap: {seg.caption[:40]}", fill=(195, 205, 215), font=font_sm)

    sheet_path = out_dir / "semantic_review_sheet.png"
    sheet.save(sheet_path)

    pack_json = {
        "topic": plan.topic,
        "inferred_domain": plan.inferred_domain,
        "semantic_qa": semantic_qa_report,
        "review_sheet_path": str(sheet_path),
        "scenes": [
            {
                "segment_id": seg.segment_id,
                "scene_id": sg.scene_id,
                "narration": seg.narration,
                "caption": seg.caption,
                "primary_concept": seg.primary_concept.concept,
                "intended_action": seg.intended_visual_action,
                "selected_assets": seg.selected_assets,
                "confidence": round(seg.confidence, 3),
                "keyframe_path": kfp,
                "detected_issues": qa_entry.get("defects", []),
                "review_status": qa_entry.get("status", "UNKNOWN"),
            }
            for seg, sg, qa_entry, _kf, kfp in cards
        ],
    }
    json_path = out_dir / "semantic_review_pack.json"
    json_path.write_text(json.dumps(pack_json, indent=2), encoding="utf-8")
    return {"review_pack_json": str(json_path), "review_sheet_png": str(sheet_path)}
