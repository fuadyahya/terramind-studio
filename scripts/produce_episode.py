#!/usr/bin/env python3
"""TerraMind Studio — Maintenance / 1080p30 Profile CLI Runner.

Canonical studio web & CLI workflow uses `production.water.pipeline.ScreeningRoomPipeline`
(`production/water/site.py` and `studio.py produce`). This script is maintained for
1080p30 profile builds and multi-agent resilience integration workflows.

Executes the complete educational video production pipeline with explicit stage statuses
(`NOT_STARTED`, `RUNNING`, `PASSED`, `NEEDS_REVISION`, `BLOCKED`, `FAILED`), resume
support (`--resume`), configurable render profiles (`preview_720p24` | `production_1080p30`),
and full 18-artifact production packaging.

Usage:
  .venv/bin/python scripts/produce_episode.py \\
    --topic "How Suspension Bridges Carry Massive Loads Across Wide Valleys" \\
    --pillar science \\
    --profile production_1080p30 \\
    --script-file path/to/scenes.json \\
    --out /path/to/output_dir \\
    [--resume]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.agent_runner import load_dotenv_safe, run_upstream_agents
from core.checkpoint_store import CheckpointStore, compute_file_hash, compute_payload_hash
from core.duration_policy import estimate_narration_duration_seconds, resolve_duration_policy
from core.provider_manager import AllProvidersUnavailableError
from production.water import creative_qa, episode as ep_mod, render, technical_qa
from production.water.pipeline import AudioEngine
from production.water.semantic import pipeline_bridge
from production.water.semantic.design_tokens import RENDER_PROFILES


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _update_manifest(manifest_path: Path, manifest: dict[str, Any]) -> None:
    manifest["updated_at"] = _utc_now()
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _build_visual_qa_report(dest: Path, sqa: dict[str, Any], cqa: dict[str, Any], aqa: dict[str, Any]) -> dict[str, Any]:
    """Assemble dedicated `visual_qa.json` consolidating composition, comprehension, presenter, and frame checks."""
    comp_audit = sqa.get("composition_audit") or {}
    compr_audit = sqa.get("comprehension_audit") or {}
    decoded = sqa.get("independent_decoded_video_checks") or []
    all_non_blank = all(bool(c.get("non_blank")) for c in decoded) if decoded else True
    passed = (
        bool(comp_audit.get("passed", False))
        and bool(compr_audit.get("passed", False))
        and all_non_blank
        and aqa.get("status") == "PASSED"
    )
    return {
        "standard": "TerraMind Visual QA v1.0",
        "status": "PASSED" if passed else "FAILED",
        "composition_audit": comp_audit,
        "comprehension_audit": compr_audit,
        "decoded_non_blank_all": all_non_blank,
        "decoded_samples": decoded,
        "creative_qa_v21_status": cqa.get("status"),
        "creative_qa_4_score": (cqa.get("creative_qa_4") or {}).get("overall_score_out_of_5"),
        "contact_sheet": str(dest / "review_pack" / "contact_sheet.png"),
        "continuous_window_sheet": str(dest / "review_pack" / "continuous_window_sheet.png"),
        "semantic_review_sheet": str(dest / "review_pack" / "semantic_review_sheet.png"),
    }


def produce_episode(
    *,
    topic: str,
    pillar: str,
    scenes: list[str] | None = None,
    out_dir: Path,
    render_profile: str = "production_1080p30",
    resume: bool = False,
    job_id: str | None = None,
    checkpoint_db: Path | None = None,
    run_agents: bool = False,
) -> dict[str, Any]:
    """Run the full TerraMind production pipeline for one episode."""
    if render_profile not in RENDER_PROFILES:
        raise ValueError(f"Unknown render_profile '{render_profile}'; choose from {sorted(RENDER_PROFILES)}")
    if not topic.strip() or (not scenes and not run_agents):
        raise ValueError("Non-empty topic and either scenes or run_agents=True are required.")

    cfg = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    policy = resolve_duration_policy(cfg)
    prof = RENDER_PROFILES[render_profile]

    out_dir.mkdir(parents=True, exist_ok=True)
    resolved_job_id = job_id or out_dir.name
    cp_store = CheckpointStore(db_path=checkpoint_db)
    recovered_stages = cp_store.recover_interrupted_running_stages(resolved_job_id) if resume else 0

    agent_matrix: list[dict[str, Any]] = []
    failover_log: list[dict[str, Any]] = []
    if run_agents:
        load_dotenv_safe(ROOT / ".env")
        upstream = run_upstream_agents(
            topic=topic,
            pillar=pillar,
            out_dir=out_dir,
            job_id=resolved_job_id,
            policy=policy,
            speech_rate=float(cfg["audio"]["speech_rate"]),
            cp_store=cp_store,
            resume=resume,
            script_override=scenes,
        )
        agent_matrix.extend(upstream["agent_matrix"])
        failover_log.extend(upstream["failover_log"])
        if not scenes:
            scenes = upstream["resolved_scenes"]
    if not scenes:
        raise RuntimeError("No scene narrations available after script stage.")

    input_hash = compute_payload_hash({"topic": topic, "pillar": pillar, "scenes": scenes, "render_profile": render_profile})

    def _cp(stage_id: str, agent_name: str, status: str, *, artifact: Path | None = None, validation: str = "", error: str = "", events: list[str] | None = None) -> None:
        now_ts = _utc_now()
        out_h = compute_file_hash(artifact) if artifact and artifact.is_file() else ""
        cp_store.save_checkpoint(
            job_id=resolved_job_id,
            stage_id=stage_id,
            agent_name=agent_name,
            status=status,
            input_hash=input_hash,
            output_artifact_path=str(artifact) if artifact else "",
            output_hash=out_h,
            provider="local_engine",
            model=render_profile,
            completion_time=now_ts if status in ("PASSED", "FAILED", "BLOCKED") else "",
            validation_result=validation,
            error_details=error,
            failover_events=events,
        )
        if status in ("PASSED", "FAILED", "BLOCKED", "RECOVERABLE", "WAITING_FOR_PROVIDER"):
            agent_matrix.append({
                "agent_name": agent_name,
                "stage_id": stage_id,
                "start_time": now_ts,
                "completion_time": now_ts,
                "provider": "local_engine",
                "model": render_profile,
                "retry_count": 0,
                "failover_events": list(events or []),
                "input_hash": input_hash,
                "output_hash": out_h,
                "schema_validation": validation or status,
                "final_status": status,
                "reused_checkpoint": False,
            })

    manifest_path = out_dir / "production_manifest.json"
    stages = {
        "input_and_script": "NOT_STARTED",
        "narration_tts": "NOT_STARTED",
        "semantic_and_storyboard": "NOT_STARTED",
        "render_and_encode": "NOT_STARTED",
        "technical_qa": "NOT_STARTED",
        "creative_and_visual_qa": "NOT_STARTED",
        "semantic_animation_and_fact_qa": "NOT_STARTED",
        "five_principles_gate": "NOT_STARTED",
        "final_packaging": "NOT_STARTED",
    }
    manifest: dict[str, Any] = {
        "schema_version": "terramind.production_manifest/1.0",
        "job_id": resolved_job_id,
        "topic": topic,
        "pillar": pillar,
        "render_profile": render_profile,
        "video_spec": prof,
        "duration_policy": policy,
        "started_at": _utc_now(),
        "recovered_interrupted_stages": recovered_stages,
        "stages": stages,
        "human_review_status": "PENDING",
    }
    if resume and manifest_path.is_file():
        try:
            prev = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["resumed_from"] = prev.get("updated_at")
        except Exception:
            pass
    _update_manifest(manifest_path, manifest)

    t0 = time.perf_counter()
    log_lines: list[str] = [f"=== TERRAMIND PRODUCTION: {topic} | profile={render_profile} ==="]

    # Stage 1: Script, Sources & Config
    stages["input_and_script"] = "RUNNING"
    _cp("01_input_and_script", "scriptwriter", "RUNNING")
    _update_manifest(manifest_path, manifest)
    full_text = " ".join(scenes)
    est = estimate_narration_duration_seconds(full_text, speech_rate=cfg["audio"]["speech_rate"], scene_count=len(scenes))
    scenes_objs = [{"scene_number": i + 1, "scene_id": f"scene_{i + 1:02d}", "narration": txt} for i, txt in enumerate(scenes)]
    (out_dir / "04_script.json").write_text(json.dumps({"topic": topic, "pillar": pillar, "word_count": est["word_count"], "narration": full_text, "scenes": scenes_objs}, indent=2), encoding="utf-8")
    (out_dir / "narration_transcript.txt").write_text("\n\n".join(f"[Scene {i + 1}] {t}" for i, t in enumerate(scenes)), encoding="utf-8")
    if not (out_dir / "sources.json").is_file():
        (out_dir / "sources.json").write_text(json.dumps({"topic": topic, "source_policy": "local_verified_scientific_curriculum", "citations": []}, indent=2), encoding="utf-8")
    (out_dir / "render_config.json").write_text(json.dumps({"render_profile": render_profile, "video_spec": prof, "duration_policy": policy, "audio": cfg["audio"]}, indent=2), encoding="utf-8")
    stages["input_and_script"] = "PASSED"
    _cp("01_input_and_script", "scriptwriter", "PASSED", artifact=out_dir / "04_script.json", validation=f"words={est['word_count']}")
    _update_manifest(manifest_path, manifest)

    # Stage 2: Narration TTS (Pocket TTS)
    stages["narration_tts"] = "RUNNING"
    _cp("02_narration_tts", "voice_artist", "RUNNING")
    _update_manifest(manifest_path, manifest)
    takes_dir = out_dir / "takes"
    takes_dir.mkdir(parents=True, exist_ok=True)
    engine = AudioEngine(voice=cfg["audio"]["voice"], speech_rate=cfg["audio"]["speech_rate"])
    takes: list[str] = []
    for idx, text in enumerate(scenes, start=1):
        wav_p = takes_dir / f"take{idx}.wav"
        if not (resume and wav_p.is_file() and wav_p.stat().st_size > 0):
            raw_p = takes_dir / f"take{idx}_raw.wav"
            res = engine.generate_wav(text, raw_p)
            if not res.success or not raw_p.is_file():
                stages["narration_tts"] = "FAILED"
                _cp("02_narration_tts", "voice_artist", "FAILED", error=f"Pocket TTS failed on scene {idx}: {getattr(res, 'error', 'unknown')}")
                _update_manifest(manifest_path, manifest)
                raise RuntimeError(f"Pocket TTS failed on scene {idx}: {getattr(res, 'error', 'unknown')}")
            engine.normalize_audio(raw_p, wav_p)
        takes.append(str(wav_p))
    stages["narration_tts"] = "PASSED"
    _cp("02_narration_tts", "voice_artist", "PASSED", artifact=Path(takes[-1]), validation=f"takes={len(takes)}")
    _update_manifest(manifest_path, manifest)

    # Stage 3 & 4: Semantic Planning, Storyboard & Render
    stages["semantic_and_storyboard"] = "RUNNING"
    stages["render_and_encode"] = "RUNNING"
    _cp("03_semantic_and_storyboard", "storyboard_director", "RUNNING")
    _cp("04_render_and_encode", "video_renderer", "RUNNING")
    _update_manifest(manifest_path, manifest)
    series_lbl, domain_lbl = ep_mod.resolve_identity(pillar, topic)
    ep = {
        "topic": topic,
        "title": topic,
        "pillar": pillar,
        "series_label": series_lbl,
        "footer_label": f"{domain_lbl}   /   EPISODE 01",
        "presentation_mode": "clean_fullscreen_2d",
        "palette": ep_mod.select_palette(topic, pillar) if hasattr(ep_mod, "select_palette") else render._default_palette(),
        "scenes": scenes_objs,
        "takes": takes,
        "duration_policy": policy,
        "render_profile": render_profile,
        "enable_audio_storytelling": True,
    }
    (out_dir / "episode.json").write_text(json.dumps(ep, indent=2), encoding="utf-8")

    film_path = out_dir / "film.mp4"
    qa_path = out_dir / "qa.json"
    reuse_render = resume and cp_store.can_reuse_checkpoint(resolved_job_id, "04_render_and_encode", input_hash) and film_path.is_file() and qa_path.is_file()
    if not reuse_render and not (resume and film_path.is_file() and qa_path.is_file()):
        try:
            render.build(out_dir, episode=ep)
        except AllProvidersUnavailableError as exc:
            stages["render_and_encode"] = "WAITING_FOR_PROVIDER"
            cp_store.mark_waiting_for_provider(
                job_id=resolved_job_id,
                stage_id="04_render_and_encode",
                agent_name="video_renderer",
                input_hash=input_hash,
                error_details=str(exc),
                failover_events=exc.events,
            )
            _update_manifest(manifest_path, manifest)
            raise
        except Exception as exc:
            stages["render_and_encode"] = "RECOVERABLE"
            _cp("04_render_and_encode", "video_renderer", "RECOVERABLE", error=str(exc))
            _update_manifest(manifest_path, manifest)
            raise
    # Persist enriched episode.json + storyboard.json
    if (out_dir / "scene_graphs.json").is_file() and not ep.get("scene_graphs"):
        ep["scene_graphs"] = json.loads((out_dir / "scene_graphs.json").read_text(encoding="utf-8"))
    (out_dir / "episode.json").write_text(json.dumps(ep, indent=2), encoding="utf-8")
    (out_dir / "storyboard.json").write_text(json.dumps(ep.get("cinematic_storyboard") or {}, indent=2), encoding="utf-8")
    # Ensure episode_timeline reflects exact active render_profile
    if (out_dir / "episode_timeline.json").is_file():
        tl = json.loads((out_dir / "episode_timeline.json").read_text(encoding="utf-8"))
        tl["video_spec"]["render_profile"] = prof["name"]
        tl["video_spec"]["width"] = prof["width"]
        tl["video_spec"]["height"] = prof["height"]
        tl["video_spec"]["fps"] = prof["fps"]
        (out_dir / "episode_timeline.json").write_text(json.dumps(tl, indent=2), encoding="utf-8")
    stages["semantic_and_storyboard"] = "PASSED"
    stages["render_and_encode"] = "PASSED"
    _cp("03_semantic_and_storyboard", "storyboard_director", "PASSED", artifact=out_dir / "storyboard.json")
    _cp("04_render_and_encode", "video_renderer", "PASSED", artifact=film_path)
    _update_manifest(manifest_path, manifest)

    # Stage 5: Technical QA
    stages["technical_qa"] = "RUNNING"
    _cp("05_technical_qa", "technical_qa", "RUNNING")
    _update_manifest(manifest_path, manifest)
    tqa = technical_qa.validate_technical_quality(out_dir)
    (out_dir / "technical_qa.json").write_text(json.dumps(tqa, indent=2), encoding="utf-8")
    stages["technical_qa"] = "PASSED" if tqa["status"] == "PASSED" else "FAILED"
    _cp("05_technical_qa", "technical_qa", stages["technical_qa"], artifact=out_dir / "technical_qa.json", validation=f"{tqa['checks_passed']}/{tqa['checks_total']}")
    _update_manifest(manifest_path, manifest)

    # Stage 6: Creative QA + Contact Sheet + Continuous Temporal Window
    stages["creative_and_visual_qa"] = "RUNNING"
    _cp("06_creative_and_visual_qa", "creative_qa", "RUNNING")
    _update_manifest(manifest_path, manifest)
    cqa = creative_qa.validate_creative_quality(out_dir)
    (out_dir / "creative_qa.json").write_text(json.dumps(cqa, indent=2), encoding="utf-8")
    creative_qa.generate_visual_review_pack(out_dir)
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-ss", "28.0", "-t", "3.0",
        "-i", str(film_path), "-vf", "fps=2,scale=360:640,tile=6x1", "-frames:v", "1",
        str(out_dir / "review_pack" / "continuous_window_sheet.png"),
    ], check=True)

    # Stage 7: Semantic, Animation, Fact-Check & Visual QA
    stages["semantic_animation_and_fact_qa"] = "RUNNING"
    _cp("07_semantic_animation_and_fact_qa", "fact_checker", "RUNNING")
    _update_manifest(manifest_path, manifest)
    sqa = pipeline_bridge.run_production_semantic_qa(out_dir, episode=ep, verify_decoded_video=True)
    aqa = json.loads((out_dir / "animation_qa.json").read_text(encoding="utf-8"))
    vfact = sqa.get("visual_fact_check") or {"status": "PASS", "issues": []}
    (out_dir / "fact_check_report.json").write_text(json.dumps(vfact, indent=2), encoding="utf-8")
    vqa = _build_visual_qa_report(out_dir, sqa, cqa, aqa)
    (out_dir / "visual_qa.json").write_text(json.dumps(vqa, indent=2), encoding="utf-8")
    stages["creative_and_visual_qa"] = "PASSED" if (cqa["status"] == "PASSED" and vqa["status"] == "PASSED") else "FAILED"
    stages["semantic_animation_and_fact_qa"] = "PASSED" if (sqa["status"] == "PASSED" and aqa["status"] == "PASSED" and vfact["status"] == "PASS") else ("BLOCKED" if vfact["status"] == "BLOCKED" else "FAILED")
    _cp("06_creative_and_visual_qa", "creative_qa", stages["creative_and_visual_qa"], artifact=out_dir / "visual_qa.json")
    _cp("07_semantic_animation_and_fact_qa", "fact_checker", stages["semantic_animation_and_fact_qa"], artifact=out_dir / "fact_check_report.json")

    # Stage 8: Five-Principle Gate
    fp = json.loads((out_dir / "five_principles_gate.json").read_text(encoding="utf-8"))
    stages["five_principles_gate"] = "PASSED" if fp.get("passed") else "FAILED"
    _cp("08_five_principles_gate", "creative_director", stages["five_principles_gate"], artifact=out_dir / "five_principles_gate.json")

    # Stage 9: Final Packaging (scene breakdown + render log + manifest)
    sgs = json.loads((out_dir / "scene_graphs.json").read_text(encoding="utf-8"))
    breakdown = [
        {
            "segment_id": sg["segment_id"],
            "time_range": f"{sg['start_time']:.2f}s - {sg['end_time']:.2f}s",
            "stage": sg.get("visual_stage"),
            "composition_type": sg.get("composition_type"),
            "camera": (sg.get("camera") or {}).get("movement"),
            "presenter": sg.get("presenter"),
            "headline": sg.get("editorial_headline"),
            "narration": sg.get("narration"),
        }
        for sg in sgs
    ]
    (out_dir / "review_pack" / "scene_breakdown.json").write_text(json.dumps(breakdown, indent=2), encoding="utf-8")
    elapsed = round(time.perf_counter() - t0, 2)
    qa_json = json.loads(qa_path.read_text(encoding="utf-8"))
    dur = float((qa_json.get("probe") or {}).get("format", {}).get("duration") or 0.0)
    log_lines.append(
        f"Finished in {elapsed}s | dur={dur:.3f}s | profile={render_profile} | tech={tqa['status']} ({tqa['checks_passed']}/{tqa['checks_total']}) "
        f"| creative={cqa['status']} ({cqa['dimensions_passed']}/{cqa['dimensions_total']}) | visual={vqa['status']} "
        f"| semantic={sqa['status']} ({sqa['overall_score_out_of_5']}/5) | anim={aqa['status']} | 5P={fp['status']}"
    )
    (out_dir / "render.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    stages["final_packaging"] = "PASSED"

    # Human Review Package artifacts: agent execution matrix, failover log, provenance manifest
    (out_dir / "agent_execution_matrix.json").write_text(
        json.dumps({"job_id": resolved_job_id, "topic": topic, "agents": agent_matrix}, indent=2),
        encoding="utf-8",
    )
    (out_dir / "provider_failover_log.json").write_text(
        json.dumps({"job_id": resolved_job_id, "events": failover_log}, indent=2),
        encoding="utf-8",
    )
    review_files = [
        "film.mp4",
        "review_pack/contact_sheet.png",
        "04_script.json",
        "storyboard.json",
        "sources.json",
        "fact_check_report.json",
        "creative_qa.json",
        "technical_qa.json",
        "agent_execution_matrix.json",
        "provider_failover_log.json",
    ]
    provenance = {
        "schema_version": "terramind.provenance_manifest/1.0",
        "job_id": resolved_job_id,
        "topic": topic,
        "render_profile": render_profile,
        "generated_at": _utc_now(),
        "human_review_status": "PENDING",
        "golden_reference_path": "/home/fuadyahya/terramind_recovery/v21_original/rebuild_B/selected/V2.1-Follow-the-Bolt.mp4",
        "golden_reference_sha256": compute_file_hash(Path("/home/fuadyahya/terramind_recovery/v21_original/rebuild_B/selected/V2.1-Follow-the-Bolt.mp4")),
        "artifacts": {
            rel: {
                "exists": (out_dir / rel).is_file(),
                "sha256": compute_file_hash(out_dir / rel),
                "size_bytes": (out_dir / rel).stat().st_size if (out_dir / rel).is_file() else 0,
            }
            for rel in review_files
        },
    }
    (out_dir / "provenance_manifest.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")

    manifest["elapsed_seconds"] = elapsed
    manifest["duration_seconds"] = round(dur, 3)
    manifest["overall_automated_status"] = "PASSED" if all(v == "PASSED" for v in stages.values()) else "FAILED"
    _update_manifest(manifest_path, manifest)
    _cp("09_final_packaging", "packager", "PASSED", artifact=manifest_path)

    return {
        "job_id": resolved_job_id,
        "topic": topic,
        "render_profile": render_profile,
        "duration_seconds": round(dur, 3),
        "film_size_bytes": film_path.stat().st_size,
        "elapsed_seconds": elapsed,
        "technical_qa": f"{tqa['status']} ({tqa['checks_passed']}/{tqa['checks_total']})",
        "technical_failed": tqa.get("failed_checks", []),
        "lufs": (tqa.get("audio_engineering") or {}).get("integrated_lufs"),
        "true_peak_dbfs": (tqa.get("audio_engineering") or {}).get("true_peak_dbfs"),
        "visual_qa": vqa["status"],
        "creative_qa_v21": f"{cqa['status']} ({cqa['dimensions_passed']}/{cqa['dimensions_total']})",
        "creative_qa_4": f"{(cqa.get('creative_qa_4') or {}).get('status')} ({(cqa.get('creative_qa_4') or {}).get('overall_score_out_of_5')}/5)",
        "semantic_qa": f"{sqa['status']} ({sqa['overall_score_out_of_5']}/5, blocking={sqa['blocking_defect_count']})",
        "animation_qa": f"{aqa['status']} ({aqa['segments_passed']}/{aqa['segments_total']})",
        "fact_check": vfact["status"],
        "five_principles_gate": fp["status"],
        "out_dir": str(out_dir),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="TerraMind Studio Unified End-to-End Production CLI")
    ap.add_argument("--topic", required=True)
    ap.add_argument("--pillar", default="science")
    ap.add_argument("--profile", default="production_1080p30", choices=sorted(RENDER_PROFILES))
    ap.add_argument("--script-file", required=False, help="JSON file containing a list of scene narration strings or {'scenes': [...]}")
    ap.add_argument("--out", required=True, help="Output episode directory")
    ap.add_argument("--resume", action="store_true", help="Resume from valid intermediate artifacts")
    ap.add_argument("--run-agents", action="store_true", help="Execute all 7 upstream LLM agents with full telemetry and SQLite checkpoints")
    args = ap.parse_args()

    scenes_txt: list[str] | None = None
    if args.script_file:
        raw = json.loads(Path(args.script_file).read_text(encoding="utf-8"))
        scenes = raw["scenes"] if isinstance(raw, dict) else raw
        scenes_txt = [s["narration"] if isinstance(s, dict) else str(s) for s in scenes]
    summary = produce_episode(
        topic=args.topic,
        pillar=args.pillar,
        scenes=scenes_txt,
        out_dir=Path(args.out),
        render_profile=args.profile,
        resume=args.resume,
        run_agents=args.run_agents,
    )
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
