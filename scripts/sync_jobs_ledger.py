#!/usr/bin/env python3
"""Mirror every on-disk production job into the SQLite ledger. Idempotent.

The job directory under ``delivery/jobs/<job_id>/`` is authoritative;
``database/terramind.db`` is a mirror used by the dashboard summary and by
anyone reading the approval ledger with ``sqlite3``. Jobs produced before the
creative-gate columns existed — or while the database was unavailable — can be
missing rows, which makes the mirror disagree with the website.

This script repairs that **from the real artifacts only**. Every value it
writes is read from ``status.json``, ``production_report.json``,
``creative_qa.json`` or ``approvals.json``; nothing is inferred, defaulted to a
pass, or invented. A job whose artifacts are missing is reported and skipped
instead of being written as a guess.

Usage:
    python scripts/sync_jobs_ledger.py                 # repair, then verify
    python scripts/sync_jobs_ledger.py --check         # verify only (no writes)
    python scripts/sync_jobs_ledger.py --dry-run       # show the planned writes
    python scripts/sync_jobs_ledger.py --db database/terramind.db \
        --jobs delivery/jobs

Exit codes: 0 mirror consistent (or repaired), 1 inconsistency left, 2 a job
could not be read.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database.manager import DatabaseManager  # noqa: E402
from production.water.site import approval_status_label  # noqa: E402

DEFAULT_DB = ROOT / "database" / "terramind.db"
DEFAULT_JOBS = ROOT / "delivery" / "jobs"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_approvals(folder: Path) -> list[dict[str, Any]]:
    data = _read_json(folder / "approvals.json")
    entries = data.get("approvals")
    return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []


def read_job(folder: Path) -> dict[str, Any] | None:
    """Everything the ledger needs, read from the job's own artifacts."""
    status = _read_json(folder / "status.json")
    if not status:
        return None
    report = _read_json(folder / "production_report.json")
    creative = _read_json(folder / "creative_qa.json")
    approvals = _read_approvals(folder)

    job_id = str(status.get("job_id") or folder.name)
    topic = str(status.get("topic") or report.get("topic") or "").strip()
    pillar = str(report.get("pillar") or "").strip()
    if not pillar:
        episode = _read_json(folder / "episode.json")
        pillar = str(episode.get("pillar") or "").strip()
    if not topic or not pillar:
        return {"job_id": job_id, "incomplete": True,
                "missing": [name for name, value in (("topic", topic),
                                                     ("pillar", pillar))
                            if not value]}

    mode = status.get("mode") if isinstance(status.get("mode"), dict) else {}
    llm_mode = str(mode.get("llm") or report.get("mode", {}).get("llm") or "")
    run_mode = "demo" if "demo" in llm_mode.lower() else (llm_mode or "unknown")

    disk_status = str(status.get("status") or "UNKNOWN").upper()
    completed = disk_status in ("VERIFIED", "COMPLETED", "VERIFIED_TECHNICAL_DELIVERY")
    error = status.get("error") if isinstance(status.get("error"), dict) else {}

    creative_status = str(creative.get("status")
                          or report.get("creative_qa_status") or "NOT_RUN")
    dimensions = creative.get("dimensions_passed")
    if dimensions is None:
        dimensions = report.get("creative_dimensions_passed")

    latest: dict[str, dict] = {}
    for entry in approvals:
        gate = str(entry.get("gate") or "")
        if gate:
            latest[gate] = entry
    approval_status = approval_status_label(latest, creative_status)

    return {
        "job_id": job_id,
        "topic": topic,
        "pillar": pillar,
        "run_mode": run_mode,
        "job_directory": str(folder),
        "status": "COMPLETED" if completed else "FAILED",
        "quality_status": "APPROVED_FOR_HUMAN_REVIEW" if completed else None,
        "error_message": (str(error.get("message"))[:2000] if error else None),
        "created_at": str(status.get("created_at") or ""),
        "completed_at": str(report.get("finished_at") or status.get("updated_at") or "") or None,
        "duration_seconds": report.get("duration_seconds"),
        "creative_qa_status": creative_status,
        "creative_dimensions_passed": dimensions,
        "approval_status": approval_status,
        "approvals": approvals,
        "incomplete": False,
    }


def collect_jobs(jobs_root: Path) -> tuple[list[tuple[Path, dict[str, Any] | None]],
                                             list[tuple[Path, str]]]:
    """Resolve exactly one authoritative folder per ledger ``job_id``.

    A folder such as ``<job_id>_repaired`` can carry a ``status.json`` that
    still names the *original* ``job_id``. Mirroring both folders onto the
    same row made one sync run write the canonical values and then overwrite
    them with the copy's values (FAILED -> COMPLETED -> FAILED), so the
    mirror never converged. The canonical folder is the one whose directory
    name equals the claimed ``job_id``; any other folder claiming that id is an
    alias copy that is reported (never silently dropped) but not written. When
    no canonical folder exists, the lexicographically first claimant is used so
    the choice stays deterministic.

    Returns ``(jobs, aliases)`` where ``jobs`` is ``[(folder, read_job(...))]``
    in sorted folder order and ``aliases`` is ``[(alias_folder, job_id)]``.
    """
    folders = sorted(path for path in jobs_root.iterdir() if path.is_dir()) \
        if jobs_root.is_dir() else []
    read = [(folder, read_job(folder)) for folder in folders]
    claimants: dict[str, list[Path]] = {}
    for folder, job in read:
        if job is not None:
            claimants.setdefault(job["job_id"], []).append(folder)
    authoritative: dict[str, Path] = {}
    for job_id, owners in claimants.items():
        exact = [folder for folder in owners if folder.name == job_id]
        authoritative[job_id] = exact[0] if exact else owners[0]
    jobs: list[tuple[Path, dict[str, Any] | None]] = []
    aliases: list[tuple[Path, str]] = []
    for folder, job in read:
        if job is not None and authoritative[job["job_id"]] != folder:
            aliases.append((folder, job["job_id"]))
            continue
        jobs.append((folder, job))
    return jobs, aliases


def _report_aliases(aliases: list[tuple[Path, str]]) -> None:
    for folder, job_id in aliases:
        status = _read_json(folder / "status.json")
        error = status.get("error") if isinstance(status.get("error"), dict) else {}
        detail = f", error: {str(error.get('message'))[:160]}" if error else ""
        print(f"[alias] {folder.name}: claims job_id {job_id} "
              f"(status {str(status.get('status') or 'UNKNOWN').upper()}{detail}) "
              f"— preserved on disk, not mirrored over the canonical folder")


def ledger_row(manager: DatabaseManager, job_id: str) -> dict[str, Any] | None:
    with manager.transaction() as conn:
        # every mirrored column must be selected: a column left out here looks
        # like NULL and would be "repaired" on every run (not idempotent)
        row = conn.execute(
            "SELECT job_id, topic, pillar, status, run_mode, job_directory, "
            "quality_status, created_at, completed_at, duration_seconds, "
            "creative_qa_status, creative_dimensions_passed, approval_status, "
            "error_message FROM production_jobs WHERE job_id = ?;",
            (job_id,)).fetchone()
    return dict(row) if row else None


def approval_signatures(manager: DatabaseManager, job_id: str) -> set[tuple]:
    with manager.transaction() as conn:
        rows = conn.execute(
            "SELECT gate, decision, reviewer, notes FROM approvals "
            "WHERE job_id = ?;", (job_id,)).fetchall()
    return {(str(r["gate"]), str(r["decision"]), str(r["reviewer"] or ""),
             str(r["notes"] or "")) for r in rows}


def sync(manager: DatabaseManager, jobs_root: Path, *, dry_run: bool) -> int:
    """Write missing rows/values. Returns the number of jobs left inconsistent."""
    jobs, aliases = collect_jobs(jobs_root)
    folders = [folder for folder, _job in jobs] + [folder for folder, _ in aliases]
    if not folders:
        print(f"No job directories under {jobs_root}")
        return 2
    _report_aliases(aliases)

    written = skipped = inconsistent = 0
    for folder, job in jobs:
        if job is None:
            print(f"[skip] {folder.name}: no readable status.json")
            skipped += 1
            continue
        if job.get("incomplete"):
            print(f"[skip] {job['job_id']}: artifacts missing "
                  f"{', '.join(job['missing'])} — not guessing")
            skipped += 1
            continue

        row = ledger_row(manager, job["job_id"])
        fields = {key: job[key] for key in
                  ("topic", "pillar", "status", "run_mode", "quality_status",
                   "created_at", "completed_at", "duration_seconds",
                   "creative_qa_status", "creative_dimensions_passed",
                   "approval_status", "error_message")}
        # job_directory stays as recorded at insert time (the website may store
        # a relative path); it is never rewritten by a later sync
        def _needs_repair(key: str, value: Any) -> bool:
            if key == "created_at":
                return False          # the original timestamp is the record
            if key == "completed_at":
                # the ledger stamps when the website recorded completion, the
                # report stamps when the pipeline finished writing: both are
                # real and they differ by seconds. Only fill it when empty.
                return not row.get(key) and bool(value)
            return row.get(key) != value

        changes = {} if row is None else {
            key: (row.get(key), value) for key, value in fields.items()
            if _needs_repair(key, value)
        }
        missing_row = row is None

        have = approval_signatures(manager, job["job_id"])
        new_approvals = [entry for entry in job["approvals"]
                         if (str(entry.get("gate")), str(entry.get("decision")),
                             str(entry.get("reviewer") or ""),
                             str(entry.get("notes") or "")) not in have]

        label = ("dry-run" if dry_run else "sync")
        if missing_row:
            print(f"[{label}] {job['job_id']}: insert production_jobs row "
                  f"({job['status']}, creative {job['creative_qa_status']} "
                  f"{job['creative_dimensions_passed']}/8, "
                  f"{job['approval_status']})")
        for key, (old, new) in changes.items():
            print(f"[{label}] {job['job_id']}: {key} {old!r} -> {new!r}")
        for entry in new_approvals:
            print(f"[{label}] {job['job_id']}: mirror approval "
                  f"{entry.get('gate')}/{entry.get('decision')} "
                  f"({entry.get('reviewer')})")

        if not dry_run and (missing_row or changes or new_approvals):
            with manager.transaction() as conn:
                if missing_row:
                    conn.execute(
                        "INSERT INTO production_jobs (job_id, episode_id, topic, "
                        "pillar, status, run_mode, job_directory, quality_status, "
                        "created_at, completed_at, duration_seconds, "
                        "creative_qa_status, creative_dimensions_passed, "
                        "approval_status, error_message) "
                        "VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
                        (job["job_id"], job["topic"], job["pillar"],
                         job["status"], job["run_mode"], job["job_directory"],
                         job["quality_status"], job["created_at"],
                         job["completed_at"], job["duration_seconds"],
                         job["creative_qa_status"],
                         job["creative_dimensions_passed"],
                         job["approval_status"], job["error_message"]),
                    )
                elif changes:
                    assignments = ", ".join(f"{key} = ?" for key in changes)
                    conn.execute(
                        f"UPDATE production_jobs SET {assignments} "
                        "WHERE job_id = ?;",
                        (*[value for _old, value in changes.values()],
                         job["job_id"]),
                    )
                for entry in new_approvals:
                    evidence = {
                        "creative_qa_status": entry.get("creative_qa_status"),
                        "dimensions_passed": entry.get("dimensions_passed"),
                        "dimensions_total": entry.get("dimensions_total"),
                        "job_status": entry.get("job_status"),
                        "mandatory_failures": entry.get("mandatory_failures"),
                        "film_sha256": entry.get("film_sha256"),
                        "decided_at": entry.get("decided_at"),
                    }
                    conn.execute(
                        "INSERT INTO approvals (job_id, gate, decision, reviewer, "
                        "notes, creative_qa_status, dimensions_passed, "
                        "evidence_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                        (job["job_id"], str(entry.get("gate")),
                         str(entry.get("decision")), str(entry.get("reviewer") or ""),
                         entry.get("notes"), entry.get("creative_qa_status"),
                         entry.get("dimensions_passed"), json.dumps(evidence),
                         str(entry.get("decided_at") or job["created_at"])),
                    )
            written += 1
        elif missing_row or changes or new_approvals:
            inconsistent += 1

    print(f"\n{len(folders)} job directories · {written} mirrored"
          f"{' (planned)' if dry_run else ''} · {skipped} skipped")
    return inconsistent


def check(manager: DatabaseManager, jobs_root: Path) -> int:
    """Verify the mirror matches the disk. Returns the number of mismatches."""
    mismatches = 0
    jobs, aliases = collect_jobs(jobs_root)
    _report_aliases(aliases)
    for _folder, job in jobs:
        if job is None or job.get("incomplete"):
            continue
        row = ledger_row(manager, job["job_id"])
        if row is None:
            print(f"[missing] {job['job_id']}: no production_jobs row")
            mismatches += 1
            continue
        for key in ("topic", "pillar", "status", "run_mode", "quality_status",
                    "duration_seconds", "creative_qa_status",
                    "creative_dimensions_passed", "approval_status",
                    "error_message"):
            if row.get(key) != job[key]:
                print(f"[mismatch] {job['job_id']}: {key} ledger={row.get(key)!r} "
                      f"disk={job[key]!r}")
                mismatches += 1
        # completed_at: presence only (see _needs_repair — the two clocks differ)
        if bool(row.get("completed_at")) != bool(job["completed_at"]):
            print(f"[mismatch] {job['job_id']}: completed_at "
                  f"ledger={row.get('completed_at')!r} disk={job['completed_at']!r}")
            mismatches += 1
        have = approval_signatures(manager, job["job_id"])
        for entry in job["approvals"]:
            signature = (str(entry.get("gate")), str(entry.get("decision")),
                         str(entry.get("reviewer") or ""),
                         str(entry.get("notes") or ""))
            if signature not in have:
                print(f"[missing] {job['job_id']}: approval {signature[0]}/"
                      f"{signature[1]} not in the ledger")
                mismatches += 1
    summary = manager.get_dashboard_summary()
    print(f"\nledger: {summary['total_jobs']} jobs, "
          f"{summary['completed_jobs']} completed, "
          f"{summary['total_approvals']} approval rows, "
          f"{summary['jobs_with_approval']} jobs with an APPROVED decision")
    print("MIRROR CONSISTENT" if not mismatches
          else f"{mismatches} MIRROR MISMATCH(ES)")
    return mismatches


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--db", default=str(DEFAULT_DB),
                        help="SQLite ledger path (default: database/terramind.db)")
    parser.add_argument("--jobs", default=str(DEFAULT_JOBS),
                        help="job directories (default: delivery/jobs)")
    parser.add_argument("--check", action="store_true",
                        help="verify only; never write")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the writes that --check would require")
    args = parser.parse_args(argv)

    db_path = Path(args.db)
    jobs_root = Path(args.jobs)
    if not jobs_root.is_dir():
        print(f"No such jobs directory: {jobs_root}")
        return 2
    manager = DatabaseManager(db_path)
    print(f"ledger {db_path} · jobs {jobs_root}\n" + "=" * 60)

    if args.check:
        return 1 if check(manager, jobs_root) else 0

    planned = sync(manager, jobs_root, dry_run=args.dry_run)
    if args.dry_run:
        return 1 if planned else 0
    print("\n--- verification ---")
    return 1 if check(manager, jobs_root) else 0


if __name__ == "__main__":
    raise SystemExit(main())
