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
})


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
) -> SegmentSemanticQAResult:
    """Run Levels 1–5 Semantic Visual QA on a single (alignment, scene_graph) pair."""
    reg = registry or get_default_registry()
    defects: list[SemanticDefect] = []
    evidence: list[str] = []

    # --- Level 1: Structural schema validation ---
    struct_errs = alignment.validate() + scene_graph.validate()
    l1_pass = len(struct_errs) == 0
    for err in struct_errs:
        defects.append(SemanticDefect("incomplete_concept_explanation", "blocking", alignment.segment_id, err))

    # --- Level 2: Semantic compatibility, negative exclusions, caption & action checks ---
    concept = alignment.primary_concept
    l2_pass = True
    if not alignment.selected_assets and not scene_graph.objects:
        l2_pass = False
        defects.append(SemanticDefect("missing_primary_object", "blocking", alignment.segment_id, "No selected asset or scene object"))

    for aid in alignment.selected_assets:
        base_aid = str(aid).partition(":")[0]
        asset = reg.get(base_aid)
        if asset is None:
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

            # Action check: if concept expects lateral oscillation, reject calm/static outro assets
            if "buildings_oscillate_laterally" in concept.actions and asset.allowed_actions and "buildings_oscillate_laterally" not in asset.allowed_actions:
                l2_pass = False
                defects.append(
                    SemanticDefect(
                        "wrong_action",
                        "blocking",
                        alignment.segment_id,
                        f"Asset '{base_aid}' does not support required action 'buildings_oscillate_laterally'",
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
) -> dict[str, Any]:
    """Run full 5-level Semantic Visual QA across all episode segments."""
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
        )
        results.append(res)
        prev_sg = sg

    failed = [r for r in results if r.status == "FAILED"]
    review_needed = [r for r in results if r.human_review_required]
    avg_score = sum(r.score for r in results) / max(1, len(results))
    avg_conf = sum(r.confidence for r in results) / max(1, len(results))

    # Never hide low-confidence or failed scenes behind a high overall score!
    if failed:
        overall_status = "FAILED"
    elif review_needed:
        overall_status = "NEEDS_HUMAN_REVIEW"
    else:
        overall_status = "PASSED"

    return {
        "standard": "TerraMind Semantic Visual QA v1.0",
        "topic": plan.topic,
        "inferred_domain": plan.inferred_domain,
        "status": overall_status,
        "overall_score_out_of_5": round(avg_score, 3),
        "overall_confidence": round(avg_conf, 3),
        "human_review_required": bool(review_needed or failed),
        "segments_total": len(results),
        "segments_passed": sum(1 for r in results if r.status == "PASSED"),
        "segments_needing_review": [r.segment_id for r in review_needed],
        "segments_failed": [r.segment_id for r in failed],
        "blocking_defect_count": sum(1 for r in results for d in r.defects if d.severity == "blocking"),
        "segments": [r.to_dict() for r in results],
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
