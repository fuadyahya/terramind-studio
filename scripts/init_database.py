#!/usr/bin/env python3
"""Initialise / migrate the jobs ledger, then prove it mirrors the filesystem.

Safe to run on every deployment: migrations are idempotent and never rewrite
existing rows. The filesystem (`delivery/jobs`) stays authoritative — the
database is a mirror the website reads for history, review gates and the
dashboard.

Usage:
    python scripts/init_database.py                # migrate + report
    python scripts/init_database.py --db PATH      # explicit database file
    python scripts/init_database.py --sync         # repair the mirror too
    python scripts/init_database.py --check-only   # never write to the database

Exit codes: 0 initialised/consistent, 1 migration or mirror failure.
"""
from __future__ import annotations

import argparse
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.utils import load_settings  # noqa: E402
from database.schema import CURRENT_SCHEMA_VERSION  # noqa: E402


def configured_db_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    settings = load_settings(ROOT / "config" / "settings.json")
    cfg = settings.get("database") or {}
    return ROOT / str(cfg.get("path", "database/terramind.db"))


def schema_version(db_path: Path) -> int:
    if not db_path.is_file():
        return 0
    with sqlite3.connect(str(db_path)) as conn:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='schema_migrations';").fetchone()
        if not row:
            return 0
        row = conn.execute("SELECT MAX(version) FROM schema_migrations;").fetchone()
    return int(row[0] or 0) if row else 0


def table_report(db_path: Path) -> list[tuple[str, int]]:
    with sqlite3.connect(str(db_path)) as conn:
        names = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name;")]
        return [(name, conn.execute(f"SELECT COUNT(*) FROM {name};").fetchone()[0])
                for name in names]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=None, help="database file to initialise")
    parser.add_argument("--sync", action="store_true",
                        help="also repair the ledger from delivery/jobs")
    parser.add_argument("--check-only", action="store_true",
                        help="report without writing to the database")
    args = parser.parse_args(argv)

    db_path = configured_db_path(args.db).resolve()
    before = schema_version(db_path)
    print("Jobs ledger initialisation")
    print("-" * 66)
    print(f"database          {db_path}")
    print(f"exists            {db_path.is_file()}")
    print(f"schema before     v{before}")
    print(f"schema required   v{CURRENT_SCHEMA_VERSION}")

    if args.check_only:
        if before < CURRENT_SCHEMA_VERSION:
            print(f"\nNOT INITIALISED: v{before} < v{CURRENT_SCHEMA_VERSION}.")
            print("Run without --check-only to apply the pending migrations.")
            return 1
        print("\nSchema is current; nothing written.")
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        # DatabaseManager runs every pending migration in its constructor.
        from database.manager import DatabaseManager
        manager = DatabaseManager(db_path)
        after = schema_version(db_path)
        applied = [row for row in _migrations(db_path)]
        print(f"schema after      v{after}")
        if after < CURRENT_SCHEMA_VERSION:
            print(f"\nMIGRATION INCOMPLETE: still v{after}.")
            return 1
        print(f"\nMigrations applied (v{after}):")
        for version, applied_at, description in applied:
            print(f"  v{version}  {applied_at}  {description}")
        summary = manager.get_dashboard_summary()
        print(f"\nDashboard summary: "
              f"{summary.get('total_jobs')} job(s), "
              f"{summary.get('completed_jobs')} completed, "
              f"{summary.get('pending_review', summary.get('pending_jobs'))} pending review")

    print("\nTables:")
    for name, count in table_report(db_path):
        print(f"  {name:<28} {count:>6} row(s)")

    if not args.check_only:
        (ROOT / "delivery" / "jobs").mkdir(parents=True, exist_ok=True)
    print("\nLedger mirror (the filesystem under delivery/jobs is authoritative):")
    sync = ROOT / "scripts" / "sync_jobs_ledger.py"
    flag = "--check"
    if args.sync:
        flag = "--dry-run" if args.check_only else None
    command = [sys.executable, str(sync)] + ([flag] if flag else [])
    print(f"  $ {' '.join(Path(part).name if part.endswith('.py') else part for part in command)}")
    result = subprocess.run(command, cwd=str(ROOT), text=True)
    if result.returncode != 0:
        if args.sync and not args.check_only:
            print("\nMirror still inconsistent after a repair attempt.")
            return 1
        print("\nMirror is out of sync. Repair it with:")
        print("  python scripts/sync_jobs_ledger.py --dry-run")
        print("  python scripts/sync_jobs_ledger.py")
        return 1

    if args.check_only:
        print("\nSchema is current and the mirror is consistent; nothing written.")
        return 0
    print("\nInitialisation OK.")
    return 0


def _migrations(db_path: Path):
    with sqlite3.connect(str(db_path)) as conn:
        return conn.execute(
            "SELECT version, applied_at, description FROM schema_migrations "
            "ORDER BY version;").fetchall()


if __name__ == "__main__":
    raise SystemExit(main())
