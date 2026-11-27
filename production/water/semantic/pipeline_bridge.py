"""Production Pipeline Bridge for TerraMind Universal Semantic System (Stages 1, 4, 8).

Connects `render.py` and `pipeline.py` to:
- Semantic concept analysis & narrative alignment (`semantic_alignment.json`)
- Semantic asset selection & SceneGraph generation (`scene_graphs.json`, `asset_selection_report.json`)
- Declarative rendering directly from serialized SceneGraph dicts (multiprocessing-safe)
- Independent 5-level Semantic Visual QA on decoded `film.mp4` frames (`semantic_qa.json`)
- V2.1 Audio Storytelling mixing (`audio_mix_report.json`)
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageStat

from production.water.semantic.analyzer import analyze_episode_semantics
from production.water.semantic.asset_registry import get_default_registry
from production.water.semantic.audio_storytelling import mix_storytelling_audio, read_mono_wav_float
from production.water.semantic.declarative_renderer import render_scene_graph
from production.water.semantic.domain_adapters import validate_episode_with_domain_adapter
from production.water.semantic.planner import plan_episode_scene_graphs
from production.water.semantic.scene_graph import (
    AnimationSpec,
    ObjectRelationship,
    SceneCamera,
    SceneEnvironment,
    SceneGraph,
    SceneLabel,
    SceneObject,
)
from production.water.semantic.semantic_qa import (
    build_animation_qa_report,
    build_semantic_review_pack,
    evaluate_episode_semantic_qa,
    evaluate_five_principles_gate,
    verify_visual_facts,
)


def scene_graph_from_dict(data: dict[str, Any]) -> SceneGraph:
    """Rehydrate a SceneGraph dataclass from its JSON-serialized dict (safe across spawn workers)."""
    env_d = data.get("environment") or {}
    cam_d = data.get("camera") or {}
    objs: list[SceneObject] = []
    for od in data.get("objects") or []:
        an_d = od.get("animation") or {}
        rels = [
            ObjectRelationship(
                type=str(r.get("type") or "attached_to"),
                target=str(r.get("target") or ""),
                strength=float(r.get("strength", 1.0)),
            )
            for r in (od.get("relationships") or [])
        ]
        pos = od.get("position") or [0.5, 0.5]
        an_dir = an_d.get("direction") or [1.0, 0.0]
        objs.append(
            SceneObject(
                id=str(od.get("id") or "obj"),
                primitive=str(od.get("primitive") or "neutral_nodes"),
                object_type=str(od.get("object_type") or "physical_object"),
                role=str(od.get("role") or "primary"),
                layer=int(od.get("layer", 1)),
                position=(float(pos[0]), float(pos[1])),
                scale=float(od.get("scale", 1.0)),
                material=str(od.get("material") or "illustrated_matte"),
                animation=AnimationSpec(
                    type=str(an_d.get("type") or "progressive_reveal"),
                    amplitude=float(an_d.get("amplitude", 1.0)),
                    frequency=float(an_d.get("frequency", 1.0)),
                    phase=float(an_d.get("phase", 0.0)),
                    direction=(float(an_dir[0]), float(an_dir[1])),
                    easing=str(an_d.get("easing") or "ease_in_out"),
                ),
                relationships=rels,
                properties=dict(od.get("properties") or {}),
                motion_class=str(od.get("motion_class") or "stationary"),
            )
        )
    labels = [
        SceneLabel(
            text=str(l.get("text") or ""),
            position=(float((l.get("position") or [0.5, 0.72])[0]), float((l.get("position") or [0.5, 0.72])[1])),
            accent=bool(l.get("accent", False)),
        )
        for l in (data.get("labels") or [])
    ]
    return SceneGraph(
        scene_id=str(data.get("scene_id") or "scene_01"),
        segment_id=str(data.get("segment_id") or "S01_01"),
        concept=str(data.get("concept") or "general_concept"),
        environment=SceneEnvironment(
            environment_id=str(env_d.get("environment_id") or "general_explanatory_stage"),
            domain=str(env_d.get("domain") or "science"),
            lighting=str(env_d.get("lighting") or "editorial_balanced"),
            palette_key=str(env_d.get("palette_key") or "seismic_earth"),
            layers=list(env_d.get("layers") or ["sky_backdrop", "midground", "foreground"]),
        ),
        camera=SceneCamera(
            camera_type=str(cam_d.get("camera_type") or "cinematic_orthographic"),
            movement=str(cam_d.get("movement") or "push_in"),
            intensity=float(cam_d.get("intensity", 0.08)),
            parallax_strength=float(cam_d.get("parallax_strength", 0.25)),
        ),
        objects=objs,
        labels=labels,
        specialized_renderer=data.get("specialized_renderer"),
        narration=str(data.get("narration") or ""),
        caption=str(data.get("caption") or ""),
        start_time=float(data.get("start_time", 0.0)),
        end_time=float(data.get("end_time", 3.5)),
        transition_in=str(data.get("transition_in") or "cut"),
        transition_out=str(data.get("transition_out") or "cut"),
        audio_cue=str(data.get("audio_cue") or "ambient_pulse"),
        resolution_strategy=str(data.get("resolution_strategy") or "composed_primitive"),
        confidence=float(data.get("confidence", 0.8)),
        visual_stage=str(data.get("visual_stage") or "establish"),
        composition_type=str(data.get("composition_type") or "wide_establishing"),
        persistent_world_id=str(data.get("persistent_world_id") or ""),
        editorial_kicker=str(data.get("editorial_kicker") or ""),
        editorial_headline=str(data.get("editorial_headline") or ""),
        layout_ownership=str(data.get("layout_ownership") or "scene_editorial"),
        presenter=dict(data["presenter"]) if isinstance(data.get("presenter"), dict) else None,
        motion_chips=list(data.get("motion_chips") or []),
        step_index=int(data.get("step_index") or 0),
        total_steps=int(data.get("total_steps") or 4),
        section_pill=str(data.get("section_pill") or ""),
        visual_mode=str(data.get("visual_mode") or "2d_motion"),
        lowpoly_model=data.get("lowpoly_model"),
    )


def render_scene_graph_dict(
    sg_dict: dict[str, Any],
    pal: dict[str, str] | None,
    t: float,
    *,
    width: int = 720,
    height: int = 1280,
    shot_idx: int = 0,
    suppress_editorial_header: bool = False,
) -> Image.Image:
    """Render a serialized SceneGraph dict deterministically into an RGBA image."""
    return render_scene_graph(
        scene_graph_from_dict(sg_dict),
        pal,
        t,
        width=width,
        height=height,
        shot_idx=shot_idx,
        suppress_editorial_header=suppress_editorial_header,
    )


def build_research_visual_brief(
    episode: dict[str, Any],
    plan: Any,
    scene_graphs: list[SceneGraph],
) -> dict[str, Any]:
    """Generate structured `research_visual_brief.json` (Section 5 contract)."""
    concepts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for seg, sg in zip(plan.segments, scene_graphs):
        c_name = seg.primary_concept.concept
        if c_name in seen:
            continue
        seen.add(c_name)
        stationary = [o.object_type for o in sg.objects if getattr(o, "motion_class", "stationary") == "stationary"]
        moving = [o.object_type for o in sg.objects if getattr(o, "motion_class", "stationary") == "moving"]
        concepts.append({
            "concept": c_name,
            "domain": seg.primary_concept.hierarchy.domain,
            "explanation": seg.primary_concept.intended_visual_explanation,
            "mechanism": seg.intended_visual_action,
            "scale": seg.primary_concept.properties.get("scale", "meso"),
            "stationary_objects": stationary,
            "moving_objects": moving,
            "misleading_visuals_to_avoid": [
                "Animating stationary structures without explicit physical force",
                "Using off-domain metaphors or figurative idioms as literal imagery",
            ],
        })
    return {
        "schema_version": "terramind.research_visual_brief/1.0",
        "topic": str(episode.get("topic") or plan.topic),
        "inferred_domain": plan.inferred_domain,
        "concepts": concepts,
    }


def build_episode_timeline(
    episode: dict[str, Any],
    plan: Any,
    scene_graphs: list[SceneGraph],
    *,
    render_profile: str = "preview_720p24",
) -> dict[str, Any]:
    """Generate machine-readable `episode_timeline.json` (Section 19 contract)."""
    from production.water.semantic.design_tokens import RENDER_PROFILES

    prof = RENDER_PROFILES.get(render_profile, RENDER_PROFILES["preview_720p24"])
    sub_shots = []
    for seg, sg in zip(plan.segments, scene_graphs):
        sub_shots.append({
            "shot_id": sg.segment_id,
            "scene_id": sg.scene_id,
            "start_time": round(float(sg.start_time), 3),
            "end_time": round(float(sg.end_time), 3),
            "narration": sg.narration,
            "caption": sg.caption,
            "visual_stage": sg.visual_stage,
            "composition_type": sg.composition_type,
            "presenter": sg.presenter,
            "camera": sg.camera.to_dict(),
            "objects": [o.to_dict() for o in sg.objects],
            "motion_chips": list(sg.motion_chips),
            "step_index": sg.step_index,
            "section_pill": sg.section_pill,
            "audio_cue": sg.audio_cue,
            "transition_in": sg.transition_in,
            "transition_out": sg.transition_out,
        })
    return {
        "schema_version": "terramind.episode_timeline/1.0",
        "topic": str(episode.get("topic") or plan.topic),
        "inferred_domain": plan.inferred_domain,
        "video_spec": {
            "render_profile": prof["name"],
            "width": prof["width"],
            "height": prof["height"],
            "fps": prof["fps"],
            "codec": "h264",
            "pix_fmt": "yuv420p",
            "color_space": "bt709",
        },
        "narration_takes": list(episode.get("takes") or []),
        "sub_shots": sub_shots,
    }


def attach_semantic_plan_to_episode(
    episode: dict[str, Any],
    dest_dir: Path | None = None,
) -> dict[str, Any]:
    """Run Universal Semantic Planning on an episode's timed storyboard and persist artifacts.

    - Attaches `semantic_alignment` and `scene_graph` to every shot.
    - For topics without a dedicated Atlas/cinematic_2d family (genuinely new topics like
      Photosynthesis or Suspension Bridges), binds shots directly to `semantic:<scene_id>`
      so the declarative renderer produces topic-authentic animations instead of generic cards.
    - For specialized domains, guards every shot against SemanticAssetRegistry negative
      exclusions so forbidden assets (e.g. `eq_coffee_ripple`) can never pass silently.
    """
    from production.water import cinematic_2d

    sb = episode.get("cinematic_storyboard") if isinstance(episode.get("cinematic_storyboard"), dict) else None
    shots = (sb.get("shots") if isinstance(sb, dict) else None) or []
    topic = str(episode.get("topic") or "")
    specialized_family = cinematic_2d.detect_cinematic_family(topic)
    reg = get_default_registry()

    plan, scene_graphs = plan_episode_scene_graphs(
        episode,
        shots=shots if shots else None,
        registry=reg,
        job_id=dest_dir.name if dest_dir else None,
    )
    if dest_dir is not None and isinstance(episode.get("visual_mode_ratio_report"), dict):
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / "visual_mode_ratio_report.json").write_text(
            json.dumps(episode["visual_mode_ratio_report"], indent=2),
            encoding="utf-8",
        )
    if dest_dir is not None and isinstance(episode.get("asset_intelligence_report"), list):
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / "asset_intelligence_report.json").write_text(
            json.dumps(
                {
                    "job_id": dest_dir.name,
                    "topic": topic,
                    "domain": plan.inferred_domain,
                    "segments_evaluated": len(episode["asset_intelligence_report"]),
                    "records": episode["asset_intelligence_report"],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def _sync_semantic_shot_fields(sh: dict[str, Any], sg: SceneGraph, seg: Any) -> None:
        sh["is_generic_fallback"] = False
        sh["visual_mode"] = str(getattr(sg, "visual_mode", "2d_motion"))
        sh["lowpoly_model"] = getattr(sg, "lowpoly_model", None)
        sh["environment"] = sg.environment.environment_id
        sh["main_subject"] = seg.primary_concept.concept.replace("_", " ")
        sh["focal_object"] = (
            str(sg.objects[0].object_type or sg.objects[0].primitive)
            if sg.objects
            else seg.primary_concept.concept
        )
        sh["visual_concept"] = f"{seg.primary_concept.concept.replace('_', ' ')} ({sg.environment.environment_id})"
        sh["visual_tag"] = seg.primary_concept.concept.replace("_", " ").upper()[:28]
        sh["legacy_composition"] = None

    selection_rows: list[dict[str, Any]] = []
    if shots and len(shots) == len(scene_graphs):
        for sh, seg, sg in zip(shots, plan.segments, scene_graphs):
            orig_r = str(sh.get("shot_renderer") or "")
            base_r = orig_r.partition(":")[0]
            reg_asset = reg.get(base_r)

            # Determine whether to route this shot through the declarative renderer:
            # 1) Genuinely new topic with no dedicated cinematic_2d family -> declarative SceneGraph
            #    (NEVER silently fall through to unvalidated legacy `composed:*` panels!)
            # 2) Existing shot violates SemanticAssetRegistry negative compatibility -> replace!
            neg_violation = (
                reg_asset is not None
                and bool(reg.check_negative_compatibility(reg_asset, seg.primary_concept))
            )
            is_legacy_composed = orig_r.startswith("composed:")
            use_declarative = (
                str(getattr(sg, "visual_mode", "2d_motion")) == "lowpoly_3d"
                or (specialized_family is None and sg.specialized_renderer is None)
                or neg_violation
            )

            if use_declarative:
                sh["shot_renderer"] = f"semantic:{sg.scene_id}"
                sh["generation_method"] = (
                    "lowpoly_3d_declarative"
                    if str(getattr(sg, "visual_mode", "2d_motion")) == "lowpoly_3d"
                    else "universal_semantic_declarative"
                )
                _sync_semantic_shot_fields(sh, sg, seg)
                sh["semantic_override_reason"] = (
                    "negative_compatibility_blocked"
                    if neg_violation
                    else ("legacy_composed_blocked" if is_legacy_composed else "new_topic_declarative_composition")
                )
                sg.specialized_renderer = None
                if sg.resolution_strategy == "specialized_asset":
                    sg.resolution_strategy = "composed_primitive"
            elif sg.specialized_renderer and (specialized_family is None or is_legacy_composed):
                sh["shot_renderer"] = sg.specialized_renderer
                _sync_semantic_shot_fields(sh, sg, seg)
            elif specialized_family is not None and not sg.specialized_renderer:
                if is_legacy_composed:
                    sh["shot_renderer"] = f"semantic:{sg.scene_id}"
                    sh["generation_method"] = "universal_semantic_declarative"
                    _sync_semantic_shot_fields(sh, sg, seg)
                    sg.resolution_strategy = "composed_primitive"
                else:
                    # Specialized topic shot using an Atlas/cinematic_2d renderer outside registry subset:
                    # record its actual renderer binding honestly in the scene graph for QA traceability.
                    sg.specialized_renderer = orig_r
                    sg.resolution_strategy = "specialized_asset"

            sh["semantic_alignment"] = seg.to_dict()
            sh["scene_graph"] = sg.to_dict()
            sh["semantic_confidence"] = round(float(seg.confidence), 4)
            sh["semantic_status"] = seg.semantic_status
            sh["audio_cue"] = sg.audio_cue
            selection_rows.append({
                "shot_id": sh.get("shot_id"),
                "original_renderer": orig_r,
                "final_renderer": sh.get("shot_renderer"),
                "strategy": sg.resolution_strategy,
                "selected_assets": seg.selected_assets,
                "concept": seg.primary_concept.concept,
                "confidence": round(float(seg.confidence), 4),
                "declarative_routed": use_declarative,
                "negative_violation_blocked": neg_violation,
            })

        # Sync updated shot dicts back into per-scene visual_plan['shots']
        by_id = {str(s.get("shot_id") or ""): s for s in shots}
        for sc in episode.get("scenes") or []:
            vp = sc.get("visual_plan") if isinstance(sc, dict) else None
            if isinstance(vp, dict) and isinstance(vp.get("shots"), list):
                vp["shots"] = [by_id.get(str(s.get("shot_id") or ""), s) for s in vp["shots"]]

    alignment_dict = plan.to_dict()
    sg_dicts = [sg.to_dict() for sg in scene_graphs]
    asset_report = {
        "schema_version": "terramind.asset_selection/1.0",
        "topic": topic,
        "inferred_domain": plan.inferred_domain,
        "specialized_family": specialized_family,
        "total_shots": len(selection_rows),
        "declarative_shot_count": sum(1 for r in selection_rows if r["declarative_routed"]),
        "negative_violations_blocked": sum(1 for r in selection_rows if r["negative_violation_blocked"]),
        "selections": selection_rows,
    }

    episode["semantic_alignment"] = alignment_dict
    episode["scene_graphs"] = sg_dicts
    episode["asset_selection_report"] = asset_report

    if dest_dir is not None:
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / "semantic_alignment.json").write_text(json.dumps(alignment_dict, indent=2), encoding="utf-8")
        (dest_dir / "scene_graphs.json").write_text(json.dumps(sg_dicts, indent=2), encoding="utf-8")
        (dest_dir / "asset_selection_report.json").write_text(json.dumps(asset_report, indent=2), encoding="utf-8")
        (dest_dir / "research_visual_brief.json").write_text(
            json.dumps(build_research_visual_brief(episode, plan, scene_graphs), indent=2), encoding="utf-8"
        )
        (dest_dir / "episode_timeline.json").write_text(
            json.dumps(build_episode_timeline(episode, plan, scene_graphs), indent=2), encoding="utf-8"
        )

    return {
        "plan": plan,
        "scene_graphs": scene_graphs,
        "asset_selection_report": asset_report,
    }


def apply_audio_storytelling_to_master(
    master_wav: Path,
    episode: dict[str, Any],
    dest_dir: Path,
) -> tuple[Path, dict[str, Any] | None]:
    """Mix V2.1 procedural Foley, phrase-synced score & 20ms look-ahead voice ducking onto master.wav."""
    sg_list = episode.get("scene_graphs") or []
    if not sg_list or not master_wav.is_file():
        return master_wav, None

    voice, sr = read_mono_wav_float(master_wav)
    if not voice:
        return master_wav, None

    domain = str((episode.get("semantic_alignment") or {}).get("inferred_domain") or "science")
    # Limit Foley density to macro scene transitions / key semantic beats (avoid cluttered cuts)
    cues: list[dict[str, Any]] = []
    last_t = -9.0
    for sg in sg_list:
        t0 = float(sg.get("start_time", 0.0))
        t1 = float(sg.get("end_time", t0 + 3.2))
        if t0 - last_t >= 4.0:
            cues.append({
                "segment_id": sg.get("segment_id"),
                "start_time": t0,
                "end_time": t1,
                "audio_cue": sg.get("audio_cue") or "ambient_pulse",
            })
            last_t = t0

    out_wav = master_wav.parent / "master_storytelling.wav"
    rep_path = dest_dir / "audio_mix_report.json"
    report = mix_storytelling_audio(
        voice,
        cues,
        domain=domain,
        sample_rate=sr,
        out_wav=out_wav,
        out_report=rep_path,
    )
    return out_wav, report


def _sample_decoded_video_motion(film_path: Path, t0: float, t1: float) -> tuple[bool, float]:
    """Independently decode two frames from film.mp4 inside [t0, t1] to verify non-blankness & motion."""
    if not film_path.is_file() or t1 <= t0 + 0.15:
        return False, 0.0
    ta = t0 + (t1 - t0) * 0.22
    tb = t0 + (t1 - t0) * 0.78
    frames: list[Image.Image] = []
    for ts in (ta, tb):
        try:
            raw = subprocess.check_output(
                [
                    "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{ts:.3f}",
                    "-i", str(film_path), "-vf", "scale=720:1280", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
                ],
                timeout=15,
            )
            if len(raw) == 720 * 1280 * 3:
                frames.append(Image.frombytes("RGB", (720, 1280), raw))
        except Exception:
            return False, 0.0
    if len(frames) != 2:
        return False, 0.0
    crop_a = frames[0].crop((0, 180, 720, 960))
    crop_b = frames[1].crop((0, 180, 720, 960))
    non_blank = any(hi > lo + 20 for lo, hi in crop_a.getextrema())
    motion = sum(ImageStat.Stat(ImageChops.difference(crop_a, crop_b)).mean) / 3.0
    return non_blank, round(motion, 3)


def run_production_semantic_qa(
    job_dir: Path,
    episode: dict[str, Any] | None = None,
    *,
    verify_decoded_video: bool = True,
) -> dict[str, Any]:
    """Execute independent Semantic Visual QA + Domain Adapter + Semantic Review Pack on a job_dir."""
    ep = episode
    if ep is None and (job_dir / "episode.json").is_file():
        ep = json.loads((job_dir / "episode.json").read_text(encoding="utf-8"))
    ep = ep or {}

    sb = (
        json.loads((job_dir / "cinematic_storyboard.json").read_text(encoding="utf-8"))
        if (job_dir / "cinematic_storyboard.json").is_file()
        else (ep.get("cinematic_storyboard") or {})
    )
    shots = sb.get("shots") if isinstance(sb, dict) else None
    plan, sgs = plan_episode_scene_graphs(ep, shots=shots)

    # Restore exact persisted selected_assets & scene_graphs if present (so QA audits actual production!)
    if (job_dir / "scene_graphs.json").is_file():
        raw_sgs = json.loads((job_dir / "scene_graphs.json").read_text(encoding="utf-8"))
        if isinstance(raw_sgs, list) and len(raw_sgs) == len(sgs):
            sgs = [scene_graph_from_dict(d) for d in raw_sgs]
    if (job_dir / "semantic_alignment.json").is_file():
        raw_al = json.loads((job_dir / "semantic_alignment.json").read_text(encoding="utf-8"))
        raw_segs = raw_al.get("segments") if isinstance(raw_al, dict) else None
        if isinstance(raw_segs, list) and len(raw_segs) == len(plan.segments):
            for seg_obj, rseg in zip(plan.segments, raw_segs):
                seg_obj.selected_assets = list(rseg.get("selected_assets") or seg_obj.selected_assets)
                seg_obj.scene_id = str(rseg.get("scene_id") or seg_obj.scene_id)
                val = rseg.get("validation") or {}
                if val.get("resolution_strategy"):
                    seg_obj.resolution_strategy = str(val["resolution_strategy"])
                if val.get("semantic_status"):
                    seg_obj.semantic_status = str(val["semantic_status"])

    asset_sel_report = None
    if (job_dir / "asset_selection_report.json").is_file():
        asset_sel_report = json.loads((job_dir / "asset_selection_report.json").read_text(encoding="utf-8"))

    qa_report = evaluate_episode_semantic_qa(
        plan,
        sgs,
        verify_pixels=False,
        asset_selection_report=asset_sel_report,
    )
    dom_val = validate_episode_with_domain_adapter(plan, sgs)
    qa_report["domain_adapter"] = dom_val.to_dict()
    if not dom_val.passed:
        qa_report["status"] = "FAILED"
        qa_report["blocking_defect_count"] += len(dom_val.issues)
        qa_report["overall_score_out_of_5"] = min(float(qa_report.get("overall_score_out_of_5", 5.0)), 3.8)

    anim_qa_report = build_animation_qa_report(plan, sgs, qa_report)
    (job_dir / "animation_qa.json").write_text(json.dumps(anim_qa_report, indent=2), encoding="utf-8")
    qa_report["animation_qa_status"] = anim_qa_report["status"]

    vfact = verify_visual_facts(plan, sgs)
    qa_report["visual_fact_check"] = vfact
    if vfact["status"] == "BLOCKED":
        qa_report["status"] = "FAILED"
        qa_report["blocking_defect_count"] += vfact["issue_count"]
        qa_report["overall_score_out_of_5"] = min(float(qa_report.get("overall_score_out_of_5", 5.0)), 3.8)

    cre_rep = None
    if (job_dir / "creative_qa.json").is_file():
        try:
            cre_rep = json.loads((job_dir / "creative_qa.json").read_text(encoding="utf-8"))
        except Exception:
            cre_rep = None
    five_p = evaluate_five_principles_gate(plan, sgs, qa_report, anim_qa_report, creative_qa_report=cre_rep)
    qa_report["five_principles_gate"] = five_p
    (job_dir / "five_principles_gate.json").write_text(json.dumps(five_p, indent=2), encoding="utf-8")

    # Independent decoded-frame verification on actual film.mp4 (never trust planner metadata alone!)
    film_path = job_dir / "film.mp4"
    decoded_checks = []
    if verify_decoded_video and film_path.is_file() and film_path.stat().st_size >= 4096:
        step = max(1, len(sgs) // 6)
        for idx in range(0, len(sgs), step):
            sg = sgs[idx]
            ok, mot = _sample_decoded_video_motion(film_path, sg.start_time, sg.end_time)
            decoded_checks.append({
                "segment_id": sg.segment_id,
                "non_blank": ok,
                "decoded_motion_energy": mot,
            })
            if not ok:
                qa_report["status"] = "FAILED"
                qa_report["blocking_defect_count"] += 1
    qa_report["independent_decoded_video_checks"] = decoded_checks

    (job_dir / "semantic_qa.json").write_text(json.dumps(qa_report, indent=2), encoding="utf-8")

    # Build enhanced Semantic Review Pack alongside standard review_pack/
    try:
        pack_paths = build_semantic_review_pack(job_dir / "review_pack", plan, sgs, qa_report, max_cards=8)
        qa_report["semantic_review_pack"] = pack_paths
        (job_dir / "semantic_qa.json").write_text(json.dumps(qa_report, indent=2), encoding="utf-8")
    except Exception:
        pass

    return qa_report
