#!/usr/bin/env python3
"""TerraMind Phase 2 Real End-to-End Validation Runner.

Executes 3 real end-to-end video productions (Science, History, Story) using
ScreeningRoomPipeline, real Pocket TTS voice synthesis, real CPU 70:30 2D+LowPoly3D
rendering, real FFmpeg H.264/AAC encoding, and all QA checks, without touching live
`database/terramind.db`.

Usage:
  .venv/bin/python scripts/run_phase2_e2e_validation.py [--only science|history|story]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _ffprobe_mp4(mp4_path: Path) -> dict[str, Any]:
    proc = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(mp4_path)],
        capture_output=True, text=True, check=True, timeout=30,
    )
    data = json.loads(proc.stdout or "{}")
    v_streams = [s for s in (data.get("streams") or []) if s.get("codec_type") == "video"]
    a_streams = [s for s in (data.get("streams") or []) if s.get("codec_type") == "audio"]
    fmt = data.get("format") or {}
    v0 = v_streams[0] if v_streams else {}
    a0 = a_streams[0] if a_streams else {}
    fps_raw = str(v0.get("r_frame_rate") or "0/1")
    fps_val = 0.0
    if "/" in fps_raw:
        num, den = fps_raw.split("/", 1)
        fps_val = float(num) / max(1.0, float(den))
    return {
        "width": int(v0.get("width") or 0),
        "height": int(v0.get("height") or 0),
        "fps": round(fps_val, 3),
        "vcodec": v0.get("codec_name"),
        "acodec": a0.get("codec_name"),
        "sample_rate": int(a0.get("sample_rate") or 0),
        "duration_s": round(float(fmt.get("duration") or v0.get("duration") or 0.0), 3),
    }


def _generate_contact_sheet(mp4_path: Path, out_png: Path, duration_s: float) -> bool:
    dur = max(12.0, float(duration_s or 48.0))
    fps_sample = 12.0 / dur
    cmd = [
        "ffmpeg", "-hide_banner", "-y",
        "-i", str(mp4_path),
        "-vf", f"fps={fps_sample:.5f},scale=360:-1,tile=4x3",
        "-frames:v", "1",
        str(out_png),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return proc.returncode == 0 and out_png.is_file() and out_png.stat().st_size > 0


E2E_SCENARIOS: dict[str, dict[str, str]] = {
    "science": {
        "pillar": "science",
        "topic": "How Do Ocean Currents Control Global Weather?",
    },
    "history": {
        "pillar": "history",
        "topic": "Why Did Roman Concrete Last 2,000 Years?",
    },
    "story": {
        "pillar": "story",
        "topic": "The Watchmaker's Letter: A Forgotten Parcel Reaches Harbor 40 Years Late (Original Drama)",
    },
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phase 2 real E2E production validation.")
    parser.add_argument("--only", choices=["science", "history", "story"], default=None)
    parser.add_argument("--demo", action="store_true", help="Run deterministic agent drafts alongside real Pocket TTS & FFmpeg render.")
    parser.add_argument("--resume-job-id", default=None, help="Existing job_id in delivery/phase2_validation/jobs to resume cleanly from episode/render stages.")
    args = parser.parse_args()

    out_root = REPO_ROOT / "delivery" / "phase2_validation"
    out_root.mkdir(parents=True, exist_ok=True)
    # Strict DB isolation: never mutate operational database/terramind.db
    os.environ["TERRAMIND_ASSET_DB_PATH"] = str(out_root / "phase2_e2e_assets.db")
    _load_dotenv(REPO_ROOT / ".env")

    venv_bin = str((REPO_ROOT / ".venv" / "bin").resolve())
    if venv_bin not in os.environ.get("PATH", ""):
        os.environ["PATH"] = f"{venv_bin}:{os.environ.get('PATH', '')}"

    from core.voice_audio_engine import evaluate_audio_qa
    from production.water.pipeline import ScreeningRoomPipeline

    settings = json.loads((REPO_ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    selected_keys = [args.only] if args.only else ["science", "history", "story"]

    summary_path = out_root / "e2e_summary.json"
    summary: dict[str, Any] = {}
    if summary_path.is_file():
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except Exception:
            summary = {}
    summary.setdefault("episodes", {})

    for key in selected_keys:
        sc = E2E_SCENARIOS[key]
        print(f"\n=== [E2E Phase 2] Running pillar={key!r} topic={sc['topic']!r} (demo={args.demo}) ===", flush=True)
        t0 = time.perf_counter()
        pipe = ScreeningRoomPipeline(
            root=REPO_ROOT,
            settings=settings,
            demo=bool(args.demo),
            voice_backend="pocket_tts",
            jobs_root=out_root / "jobs",
        )
        ep_record: dict[str, Any] = {"pillar": key, "topic": sc["topic"], "demo": bool(args.demo)}
        try:
            run_kwargs: dict[str, Any] = {"topic": sc["topic"], "pillar": sc["pillar"]}
            if args.resume_job_id and (args.only == key or len(selected_keys) == 1):
                rj_dir = out_root / "jobs" / args.resume_job_id
                st_path = rj_dir / "status.json"
                if st_path.is_file():
                    st_data = json.loads(st_path.read_text(encoding="utf-8"))
                    st_data["status"] = "RUNNING"
                    st_data["error"] = None
                    for s in st_data.get("stages") or []:
                        if s.get("key") in ("episode", "render", "qa", "qa_creative"):
                            s["state"] = "PENDING"
                            s["detail"] = ""
                    st_path.write_text(json.dumps(st_data, indent=2), encoding="utf-8")
                    run_kwargs["job_id"] = args.resume_job_id
                    run_kwargs["resume"] = True
            res = pipe.run(**run_kwargs)
            elapsed = round(time.perf_counter() - t0, 2)
            job_dir = Path(res["job_directory"])
            film = Path(res["film"])
            probe = _ffprobe_mp4(film)
            audio_qa = evaluate_audio_qa(film)

            dest_mp4 = out_root / f"{key}_film.mp4"
            shutil.copy2(film, dest_mp4)
            sheet_png = out_root / f"{key}_contact_sheet.png"
            _generate_contact_sheet(dest_mp4, sheet_png, probe["duration_s"])

            cqa = json.loads((job_dir / "creative_qa.json").read_text(encoding="utf-8")) if (job_dir / "creative_qa.json").is_file() else {}
            tqa = json.loads((job_dir / "technical_qa.json").read_text(encoding="utf-8")) if (job_dir / "technical_qa.json").is_file() else {}
            sqa_f = job_dir / "semantic_qa.json"
            sem_qa = json.loads(sqa_f.read_text(encoding="utf-8")) if sqa_f.is_file() else {}
            st_qa_f = job_dir / "story_qa.json"
            story_qa = json.loads(st_qa_f.read_text(encoding="utf-8")) if st_qa_f.is_file() else None
            pfc_f = job_dir / "04b_post_script_fact_check.json"
            post_fc = json.loads(pfc_f.read_text(encoding="utf-8")) if pfc_f.is_file() else None
            vmr_f = job_dir / "visual_mode_ratio_report.json"
            vmr = json.loads(vmr_f.read_text(encoding="utf-8")) if vmr_f.is_file() else {}
            st_f = json.loads((job_dir / "status.json").read_text(encoding="utf-8"))

            peak_self_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
            peak_child_mb = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024.0, 1)

            ep_record.update({
                "status": res["status"],
                "job_id": res["job_id"],
                "job_directory": str(job_dir),
                "copied_mp4": str(dest_mp4),
                "contact_sheet_png": str(sheet_png) if sheet_png.is_file() else None,
                "file_size_bytes": dest_mp4.stat().st_size,
                "sha256": _sha256_file(dest_mp4),
                "wall_clock_seconds": elapsed,
                "peak_self_rss_mb": peak_self_mb,
                "peak_child_rss_mb": peak_child_mb,
                "llm_mode": (st_f.get("mode") or {}).get("llm"),
                "ffprobe": probe,
                "visual_mode_ratio": vmr,
                "technical_qa": {"status": tqa.get("status"), "passed": tqa.get("checks_passed"), "total": tqa.get("checks_total")},
                "creative_qa": {
                    "status": cqa.get("status"),
                    "dimensions_passed": cqa.get("dimensions_passed"),
                    "dimensions_total": cqa.get("dimensions_total"),
                    "dimensions": cqa.get("dimensions"),
                },
                "semantic_qa": {"status": sem_qa.get("status"), "blocking_defects": len(sem_qa.get("blocking_defects") or [])},
                "story_qa": story_qa,
                "post_script_fact_check": post_fc,
                "audio_qa": audio_qa,
            })
            print(
                f"PASS {key}: {probe['width']}x{probe['height']}@{probe['fps']}fps dur={probe['duration_s']}s "
                f"ratio=2D:{vmr.get('ratio_2d')} / 3D:{vmr.get('ratio_3d')} "
                f"Creative={cqa.get('dimensions_passed')}/{cqa.get('dimensions_total')} LUFS={audio_qa.get('integrated_lufs')} time={elapsed}s",
                flush=True,
            )
        except Exception as exc:
            elapsed = round(time.perf_counter() - t0, 2)
            ep_record.update({
                "status": "FAILED",
                "wall_clock_seconds": elapsed,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "job_directory": str(pipe.job_dir) if pipe.job_dir else None,
            })
            print(f"FAIL {key} in {elapsed}s: {type(exc).__name__}: {exc}", flush=True)

        summary["episodes"][key] = ep_record
        summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return 0 if all(v.get("status") == "VERIFIED" for v in summary["episodes"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
