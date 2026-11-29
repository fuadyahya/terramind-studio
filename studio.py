#!/usr/bin/env python3
"""TerraMind AI Content Factory (Curiosity Lab) — entry point."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from core.director import StudioDirector  # noqa: E402
from core.doctor import run_doctor  # noqa: E402
from core.utils import load_settings, print_json  # noqa: E402
from database import DatabaseManager  # noqa: E402


LEGACY_PILLARS = ("space",)   # still accepted for historical jobs


def _pillar_choices() -> list[str]:
    """Content pillars from config/settings.json (+ legacy aliases).

    Read from configuration so the CLI cannot drift from the pillars the
    director, the renderer identity and the creative gate actually use.
    """
    try:
        configured = load_settings(ROOT / "config" / "settings.json").get(
            "content_pillars") or []
        pillars = [str(pillar) for pillar in configured if str(pillar).strip()]
    except Exception:                                   # pragma: no cover
        pillars = []
    for legacy in LEGACY_PILLARS:
        if legacy not in pillars:
            pillars.append(legacy)
    return pillars or ["science", "history", "space"]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="TerraMind AI Content Factory — automated educational Shorts production studio"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    doctor_parser = sub.add_parser(
        "doctor", help="Check the local environment and provider configurations")
    doctor_parser.add_argument(
        "--production", action="store_true",
        help="Exit non-zero unless a real (non-demo) episode can be produced "
             "now: Deploy key, ffmpeg/ffprobe and pocket-tts all present",
    )
    sub.add_parser("status", help="Show recent production jobs and database summary")

    db_parser = sub.add_parser("db", help="Database management commands")
    db_parser.add_argument("action", choices=["status", "backup"], help="Database action (status, backup)")
    db_parser.add_argument("--dest", help="Destination path for backup file")

    tts_parser = sub.add_parser("tts", help="Generate local English narration audio with Pocket TTS")
    tts_parser.add_argument("--input", required=True, help="Approved narration text file")
    tts_parser.add_argument("--output", required=True, help="Destination WAV file")
    tts_parser.add_argument("--voice", default="alba", help="Pocket TTS voice (default: alba)")
    tts_parser.add_argument("--language", default="english_7m_2026-10", help="Pocket TTS preset")

    produce_parser = sub.add_parser(
        "produce",
        help="Screening-room production: topic -> agents -> voice takes -> Water renderer -> verified MP4",
    )
    produce_parser.add_argument("--topic", required=True, help="Topic for the new episode")
    produce_parser.add_argument(
        "--pillar", choices=_pillar_choices(),
        help="Content pillar; omit to classify the topic by its own subject "
             "matter (core/director.py:_infer_pillar)",
    )
    produce_parser.add_argument(
        "--demo", action="store_true",
        help="Use built-in demo agents (no LLM calls); voice takes still required",
    )
    produce_parser.add_argument(
        "--voice-backend", choices=["pocket_tts", "file"], default="pocket_tts",
        help="pocket_tts: automatic per-scene TTS (default). file: use pre-generated takes.",
    )
    produce_parser.add_argument(
        "--takes-dir",
        help="With --voice-backend file: folder holding take1..takeN (.wav/.mp3/...)",
    )
    produce_parser.add_argument(
        "--out", help="Jobs root directory (default: delivery/jobs)",
    )
    produce_parser.add_argument(
        "--skip-network-probe", action="store_true",
        help="Production only: do not probe Deploy/OpenAlex/Crossref before "
             "starting. The job then records network_checked=false and still "
             "fails closed at the research stage if nothing is retrievable.",
    )
    produce_parser.add_argument(
        "--resume-job",
        help="Resume an existing failed/interrupted job_id from its last PASSED stage",
    )

    flow_export_parser = sub.add_parser(
        "flow-export",
        help="Export Google Flow / Gemini Omni Flash Character Bible & 9:16 Shot Sheet for a job",
    )
    flow_export_parser.add_argument(
        "--job", required=True,
        help="Path to job directory containing episode.json (e.g. delivery/jobs/<job_id>)",
    )
    flow_export_parser.add_argument(
        "--style", choices=["viral_history_25d", "rich_illustrated_cartoon"],
        default="viral_history_25d",
        help="Visual direction preset for Character Bible & Flow prompts (default: viral_history_25d)",
    )

    flow_assemble_parser = sub.add_parser(
        "flow-assemble",
        help="Assemble imported Google Flow / Omni clips into 1080x1920 24fps MP4 with whip-pan, ducked BGM & viral captions",
    )
    flow_assemble_parser.add_argument(
        "--job", required=True,
        help="Path to job directory containing episode.json and flow_kit/clips/",
    )
    flow_assemble_parser.add_argument(
        "--clips-dir",
        help="Optional custom folder holding scene_01.mp4 .. scene_NN.mp4 (default: <job>/flow_kit/clips)",
    )
    flow_assemble_parser.add_argument(
        "--bgm",
        help="Optional background orchestral music file (.mp3/.wav) for automatic sidechain ducking",
    )
    flow_assemble_parser.add_argument(
        "--voiceover",
        help="Optional single full-episode voiceover audio file (overrides per-scene takes)",
    )
    flow_assemble_parser.add_argument("--width", type=int, default=1080, help="Output width (default: 1080)")
    flow_assemble_parser.add_argument("--height", type=int, default=1920, help="Output height (default: 1920)")
    flow_assemble_parser.add_argument("--no-whisper", action="store_true", help="Skip faster-whisper and use episode alignment")
    flow_assemble_parser.add_argument("--no-captions", action="store_true", help="Disable burned-in viral ASS captions")

    run_parser = sub.add_parser("run", help="Run the content-production pipeline")
    run_parser.add_argument("--topic", help="A topic for this Short")
    run_parser.add_argument("--pillar", choices=_pillar_choices(),
                            help="Content pillar; omit to classify the topic")
    run_parser.add_argument("--episode-id", help="Episode ID (e.g. TM001)")
    run_parser.add_argument(
        "--demo", action="store_true", help="Use built-in demo agents; no model required"
    )
    run_parser.add_argument(
        "--review", action="store_true", help="Mark the generated package for human review"
    )

    args = parser.parse_args()
    settings = load_settings(ROOT / "config" / "settings.json")

    if args.command == "doctor":
        return run_doctor(settings, ROOT,
                          require_production=bool(args.production))

    if args.command == "tts":
        from integrations.pocket_tts import generate_voiceover
        return generate_voiceover(Path(args.input), Path(args.output), args.voice, args.language)

    director = StudioDirector(ROOT=ROOT, settings=settings)

    if args.command == "db":
        if director.db is None:
            print("ERROR: Database is disabled in settings.", file=sys.stderr)
            return 1
        if args.action == "status":
            print_json(director.db.get_dashboard_summary())
            return 0
        if args.action == "backup":
            path = director.db.backup(args.dest)
            print(f"Database backup saved to: {path}")
            return 0

    if args.command == "status":
        print_json(director.get_status())
        return 0

    if args.command == "produce":
        from production.water.pipeline import (
            CREATIVE_STANDARD,
            ProductionError,
            ScreeningRoomPipeline,
        )

        def on_event(key, state, detail):
            print(f"[{state:<7}] {key:<11} {detail}", flush=True)

        # --------------------------------------------------------------
        # Production pre-flight: refuse BEFORE a job directory, a database
        # row or a single frame exists. Demo runs are checked for the render
        # chain only, and stay labelled demo everywhere.
        # --------------------------------------------------------------
        from core.production_readiness import check_readiness
        readiness = None
        if not args.demo:
            readiness = check_readiness(
                settings, ROOT,
                demo=False,
                voice_backend=args.voice_backend,
                takes_dir=args.takes_dir,
                check_network=not args.skip_network_probe,
            )
            print(readiness.render_text(), flush=True)
        if readiness is not None and not readiness.ready:
            print_json({
                "status": "REFUSED_BEFORE_JOB_CREATION",
                "mode": readiness.mode,
                "topic": args.topic,
                "blockers": readiness.blockers,
                "missing": readiness.missing_keys,
                "network_checked": readiness.network_checked,
                "next_step": (
                    "Fix every blocking requirement above, then rerun. "
                    "Nothing was created: no job directory, no database row, "
                    "no render. Use --demo for an explicitly labelled demo run."
                ),
            })
            return 3
        if args.skip_network_probe and not args.demo:
            print("WARNING: --skip-network-probe — provider reachability was "
                  "not verified; the job records network_checked=false.",
                  flush=True)

        pipeline = ScreeningRoomPipeline(
            ROOT, settings,
            demo=args.demo,
            voice_backend=args.voice_backend,
            takes_dir=args.takes_dir,
            jobs_root=args.out,
            on_event=on_event,
            readiness=readiness.to_dict() if readiness else None,
        )
        try:
            result = pipeline.run(
                args.topic,
                pillar=args.pillar,
                job_id=args.resume_job or None,
                resume=bool(args.resume_job),
            )
        except ProductionError as exc:
            failure = {
                "status": "FAILED",
                "stage": exc.stage,
                "error_type": exc.error_type,
                "error": str(exc),
            }
            if exc.error_type == "CREATIVE_QA_FAILED":
                report = exc.report or {}
                failure["creative_standard"] = CREATIVE_STANDARD
                failure["creative_dimensions_passed"] = report.get(
                    "dimensions_passed")
                failure["creative_dimensions_total"] = report.get(
                    "dimensions_total")
                failure["failed_dimensions"] = [
                    {
                        "dimension": issue.get("dimension"),
                        "criteria": issue.get("criteria"),
                        "reasons": issue.get("reasons"),
                    }
                    for issue in report.get("issues", [])
                ]
                failure["next_step"] = (
                    "Read creative_qa.json in the job directory: every FAIL "
                    "reason carries its measured value and limit. Fix the "
                    "content, not the threshold."
                )
            print_json(failure)
            return 1
        report = result.get("report") or {}
        print_json({
            "status": result["status"],
            "job_id": result["job_id"],
            "job_directory": result["job_directory"],
            "film": result["film"],
            "duration_seconds": result["duration_seconds"],
            "film_sha256": result["film_sha256"],
            "technical_qa_status": report.get("technical_qa_status"),
            "creative_standard": result.get("creative_standard"),
            "creative_qa_status": result.get("creative_qa_status"),
            "creative_dimensions_passed": result.get("creative_dimensions_passed"),
            "creative_dimensions_total": report.get(
                "creative_qa", {}).get("dimensions_total"),
            "creative_qa_report": result.get("creative_qa_report"),
            "delivery_status": report.get("delivery_status"),
            "approval_required": report.get("approval_required"),
            "approval_status": report.get("approval_status"),
            "auto_publish_allowed": report.get("auto_publish_allowed"),
        })
        return 0 if result["status"] == "VERIFIED" else 1

    if args.command == "flow-export":
        from production.water.omni_flow_studio import export_flow_kit
        jdir = Path(args.job)
        ep_path = jdir / "episode.json"
        if not ep_path.is_file():
            print(f"ERROR: episode.json not found in {jdir}", file=sys.stderr)
            return 2
        episode = json.loads(ep_path.read_text(encoding="utf-8"))
        kit = export_flow_kit(jdir, episode, style_preset=args.style)
        print_json({"status": "FLOW_KIT_EXPORTED", **kit})
        return 0

    if args.command == "flow-assemble":
        from production.water.cinematic_assembler import AssemblyConfig, assemble_cinematic_episode
        cfg = AssemblyConfig(
            width=int(args.width),
            height=int(args.height),
            prefer_whisper=not bool(args.no_whisper),
            burn_captions=not bool(args.no_captions),
        )
        res = assemble_cinematic_episode(
            Path(args.job),
            clips_dir=Path(args.clips_dir) if args.clips_dir else None,
            bgm_path=Path(args.bgm) if args.bgm else None,
            voiceover_path=Path(args.voiceover) if args.voiceover else None,
            config=cfg,
        )
        print_json(res)
        return 0

    if args.command == "run":
        result = director.run(
            topic=args.topic,
            pillar=args.pillar,
            demo=args.demo,
            force_review=args.review,
            episode_id=args.episode_id,
        )
        print_json(result)
        valid_statuses = {
            "DRAFT_READY_FOR_REVIEW",
            "DRAFT_READY_FOR_HUMAN_REVIEW",
            "DEMO_COMPLETE",
            "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO"
        }
        return 0 if result.get("package", {}).get("status") in valid_statuses else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
