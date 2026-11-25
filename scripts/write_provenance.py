#!/usr/bin/env python3
"""Write (or rewrite) `provenance.json` for existing job directories.

New jobs get their production record from the pipeline itself. Jobs produced
before the record existed still have every artifact on disk, so the record can
be **derived** from them — nothing is asserted that the artifacts do not show.

The record states what the job actually consumed and classifies it with the
same rule `scripts/verify_production.py` applies
(`core.production_record.classify_record`), so a demo/fixture episode is
labelled `DEMO` with the reasons listed, and only a genuinely live episode can
ever read `LIVE`.

Usage:
    python scripts/write_provenance.py                       # every job
    python scripts/write_provenance.py delivery/jobs/<id>    # one job
    python scripts/write_provenance.py --check               # derive, don't write
    python scripts/write_provenance.py --force               # overwrite records

Exit codes: 0 written/consistent, 1 a job could not be read, 2 nothing to do.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.production_record import (  # noqa: E402
    RECORD_FILENAME,
    build_record,
    classify_record,
    load_record,
)
from core.utils import load_settings  # noqa: E402


def derive(job_dir: Path, settings: dict) -> dict | None:
    """Rebuild the record from the job's own artifacts."""
    status_path = job_dir / "status.json"
    if not status_path.is_file():
        return None
    try:
        status = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    mode = status.get("mode") if isinstance(status.get("mode"), dict) else {}
    llm_label = str(mode.get("llm") or "")
    backend = str(mode.get("tts") or "pocket_tts")
    takes_dir = mode.get("takes_dir")

    report_path = job_dir / "production_report.json"
    metrics = None
    if report_path.is_file():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            metrics = report.get("llm_metrics_summary")
        except (OSError, ValueError):
            metrics = None

    record = build_record(
        job_dir, settings,
        mode_label=llm_label,
        voice_backend=backend,
        takes_dir=str(takes_dir) if takes_dir else None,
        llm_metrics=metrics,
        demo="demo" in llm_label.lower(),
        readiness=None,          # no pre-flight snapshot existed for this job
    )
    record["recorded_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    record["derived_from_artifacts"] = True
    record["derivation_note"] = (
        "Rebuilt by scripts/write_provenance.py from this job's own artifacts; "
        "no pre-flight snapshot existed when the job ran."
    )
    return record


def register_artifact(job_dir: Path, record: dict) -> None:
    """List the record in `status.json` so the website can serve it.

    The artifact route only serves files the job's own status record names, so a
    derived record has to be registered too. Nothing else in status.json is
    touched — the status, the mode labels and the stage history stay exactly as
    the run wrote them.
    """
    status_path = job_dir / "status.json"
    try:
        status = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    artifacts = status.get("artifacts")
    if not isinstance(artifacts, dict):
        artifacts = {}
    if artifacts.get("provenance") == RECORD_FILENAME:
        return
    artifacts["provenance"] = RECORD_FILENAME
    status["artifacts"] = artifacts
    status_path.write_text(json.dumps(status, indent=2), encoding="utf-8")


def summarise(record: dict) -> str:
    mode, is_real, reasons = classify_record(record)
    line = (f"{mode:<5} real_production={is_real!s:<5} "
            f"llm_calls={record['llm'].get('real_calls_made')} "
            f"sources={record['research'].get('source_count')} "
            f"claims_assessed={record['fact_check'].get('claims_assessed_count')} "
            f"tts={record['audio'].get('backend')} "
            f"creative={record['qa'].get('creative_status')} "
            f"{record['qa'].get('creative_dimensions_passed')}/"
            f"{record['qa'].get('creative_dimensions_total')}")
    if reasons:
        line += f"\n        reasons: {reasons[0]}"
        if len(reasons) > 1:
            line += f" (+{len(reasons) - 1} more)"
    return line


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("job_dir", nargs="?", default=None,
                        help="one job directory (default: every job)")
    parser.add_argument("--settings", default=str(ROOT / "config" / "settings.json"))
    parser.add_argument("--check", action="store_true",
                        help="derive and report; never write")
    parser.add_argument("--force", action="store_true",
                        help="rewrite a record that already exists")
    args = parser.parse_args(argv)

    settings = load_settings(Path(args.settings))
    if args.job_dir:
        targets = [Path(args.job_dir).resolve()]
    else:
        jobs_root = ROOT / "delivery" / "jobs"
        targets = sorted(path for path in jobs_root.iterdir()
                         if path.is_dir()) if jobs_root.is_dir() else []
    if not targets:
        print("No job directories found — nothing to do.")
        return 2

    print(f"{'job':<66} production record")
    print("-" * 110)
    unreadable = written = skipped = 0
    for job_dir in targets:
        record = derive(job_dir, settings)
        if record is None:
            print(f"{job_dir.name:<66} UNREADABLE (no valid status.json)")
            unreadable += 1
            continue
        existing = load_record(job_dir)
        target = job_dir / RECORD_FILENAME
        if existing and not args.force:
            print(f"{job_dir.name:<66} {summarise(existing)}")
            print(f"{'':<66} (already present; use --force to rewrite)")
            skipped += 1
            continue
        if args.check:
            print(f"{job_dir.name:<66} {summarise(record)}")
            print(f"{'':<66} (--check: not written)")
            continue
        target.write_text(json.dumps(record, indent=2), encoding="utf-8")
        register_artifact(job_dir, record)
        print(f"{job_dir.name:<66} {summarise(record)}")
        written += 1

    print("-" * 110)
    action = "derived" if args.check else "written"
    print(f"{len(targets)} job(s): {written} {action}, {skipped} already present, "
          f"{unreadable} unreadable")
    if written:
        print("A DEMO record is not a failure — it is the honest label for a "
              "run that used demo agents or fixture audio. Only "
              "scripts/verify_production.py exiting 0 on a LIVE record counts "
              "as real production.")
    return 1 if unreadable else 0


if __name__ == "__main__":
    raise SystemExit(main())
