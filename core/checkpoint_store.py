"""Persistent Stage Checkpointing & Crash Recovery Store (Phase 4).

Stores per-stage checkpoints in SQLite (`stage_checkpoints` table) so transient
provider outages or application restarts never lose completed stage work.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.provider_manager import redact_secrets

VALID_CHECKPOINT_STATES = frozenset({
    "PENDING",
    "RUNNING",
    "RETRYING",
    "FAILOVER",
    "PASSED",
    "FAILED",
    "BLOCKED",
    "PAUSED_FOR_CREDENTIALS",
    "WAITING_FOR_PROVIDER",
    "RECOVERABLE",
})

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS stage_checkpoints (
    job_id TEXT NOT NULL,
    stage_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    output_artifact_path TEXT DEFAULT '',
    output_hash TEXT DEFAULT '',
    provider TEXT DEFAULT '',
    model TEXT DEFAULT '',
    attempt_count INTEGER DEFAULT 0,
    start_time TEXT DEFAULT '',
    completion_time TEXT DEFAULT '',
    validation_result TEXT DEFAULT '',
    error_details TEXT DEFAULT '',
    status TEXT NOT NULL,
    failover_events_json TEXT DEFAULT '[]',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (job_id, stage_id)
);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compute_payload_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def compute_file_hash(path: Path) -> str:
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class CheckpointStore:
    """SQLite-backed idempotent stage checkpoint & crash recovery manager."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        env_db = str(os.environ.get("TERRAMIND_DB_PATH") or "").strip()
        default_db = Path(env_db) if env_db else (Path(__file__).resolve().parents[1] / "database" / "terramind.db")
        self.db_path = Path(db_path) if db_path is not None else default_db
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=30000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)

    def save_checkpoint(
        self,
        *,
        job_id: str,
        stage_id: str,
        agent_name: str,
        status: str,
        input_hash: str = "",
        output_artifact_path: str = "",
        output_hash: str = "",
        provider: str = "",
        model: str = "",
        attempt_count: int = 1,
        start_time: str = "",
        completion_time: str = "",
        validation_result: str = "",
        error_details: str = "",
        failover_events: list[str] | None = None,
    ) -> dict[str, Any]:
        if status not in VALID_CHECKPOINT_STATES:
            raise ValueError(f"Invalid checkpoint status: {status!r}")
        now = _utc_now()
        safe_err = redact_secrets(error_details)
        safe_events = [redact_secrets(e) for e in (failover_events or [])]
        if output_artifact_path and not output_hash:
            output_hash = compute_file_hash(Path(output_artifact_path))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO stage_checkpoints (
                    job_id, stage_id, agent_name, input_hash, output_artifact_path,
                    output_hash, provider, model, attempt_count, start_time,
                    completion_time, validation_result, error_details, status,
                    failover_events_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, stage_id) DO UPDATE SET
                    agent_name=excluded.agent_name,
                    input_hash=excluded.input_hash,
                    output_artifact_path=excluded.output_artifact_path,
                    output_hash=excluded.output_hash,
                    provider=excluded.provider,
                    model=excluded.model,
                    attempt_count=excluded.attempt_count,
                    start_time=CASE WHEN excluded.start_time != '' THEN excluded.start_time ELSE stage_checkpoints.start_time END,
                    completion_time=excluded.completion_time,
                    validation_result=excluded.validation_result,
                    error_details=excluded.error_details,
                    status=excluded.status,
                    failover_events_json=excluded.failover_events_json,
                    updated_at=excluded.updated_at
                """,
                (
                    job_id, stage_id, agent_name, input_hash, str(output_artifact_path or ""),
                    output_hash, provider, model, int(attempt_count), start_time or now,
                    completion_time, validation_result, safe_err, status,
                    json.dumps(safe_events), now,
                ),
            )
        return self.get_checkpoint(job_id, stage_id) or {}

    def get_checkpoint(self, job_id: str, stage_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM stage_checkpoints WHERE job_id = ? AND stage_id = ?",
                (job_id, stage_id),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["failover_events"] = json.loads(d.pop("failover_events_json") or "[]")
        return d

    def list_job_checkpoints(self, job_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM stage_checkpoints WHERE job_id = ? ORDER BY stage_id ASC",
                (job_id,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["failover_events"] = json.loads(d.pop("failover_events_json") or "[]")
            out.append(d)
        return out

    def can_reuse_checkpoint(self, job_id: str, stage_id: str, input_hash: str) -> bool:
        """Return True only when stage PASSED with identical input hash and intact output file."""
        cp = self.get_checkpoint(job_id, stage_id)
        if not cp or cp["status"] != "PASSED":
            return False
        if cp["input_hash"] != input_hash:
            return False
        out_p = Path(cp["output_artifact_path"]) if cp["output_artifact_path"] else None
        if out_p is not None and cp["output_artifact_path"]:
            if not out_p.is_file():
                return False
            if cp["output_hash"] and compute_file_hash(out_p) != cp["output_hash"]:
                return False
        return True

    def recover_interrupted_running_stages(self, job_id: str | None = None) -> int:
        """Convert interrupted RUNNING/RETRYING stages after restart into RECOVERABLE."""
        now = _utc_now()
        with self._connect() as conn:
            if job_id:
                cur = conn.execute(
                    """
                    UPDATE stage_checkpoints
                    SET status = 'RECOVERABLE',
                        error_details = COALESCE(NULLIF(error_details, ''), 'Recovered interrupted stage after restart'),
                        updated_at = ?
                    WHERE job_id = ? AND status IN ('RUNNING', 'RETRYING', 'FAILOVER')
                    """,
                    (now, job_id),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE stage_checkpoints
                    SET status = 'RECOVERABLE',
                        error_details = COALESCE(NULLIF(error_details, ''), 'Recovered interrupted stage after restart'),
                        updated_at = ?
                    WHERE status IN ('RUNNING', 'RETRYING', 'FAILOVER')
                    """,
                    (now,),
                )
            return int(cur.rowcount or 0)

    def mark_waiting_for_provider(
        self,
        *,
        job_id: str,
        stage_id: str,
        agent_name: str,
        input_hash: str,
        error_details: str,
        failover_events: list[str] | None = None,
    ) -> dict[str, Any]:
        return self.save_checkpoint(
            job_id=job_id,
            stage_id=stage_id,
            agent_name=agent_name,
            status="WAITING_FOR_PROVIDER",
            input_hash=input_hash,
            error_details=error_details,
            failover_events=failover_events,
        )

    def verify_checkpoint_integrity(
        self,
        job_id: str,
        *,
        mark_corrupted_recoverable: bool = True,
    ) -> dict[str, Any]:
        """Verify every PASSED checkpoint artifact exists, matches SHA-256, and parses if JSON."""
        checkpoints = self.list_job_checkpoints(job_id)
        valid_stages: list[str] = []
        corrupted_stages: list[dict[str, str]] = []

        for cp in checkpoints:
            stage_id = str(cp.get("stage_id") or "")
            if cp.get("status") != "PASSED":
                continue
            out_raw = str(cp.get("output_artifact_path") or "").strip()
            if not out_raw:
                valid_stages.append(stage_id)
                continue
            out_p = Path(out_raw)
            reason = ""
            if not out_p.is_file() or out_p.stat().st_size == 0:
                reason = "output artifact missing or empty"
            elif cp.get("output_hash") and compute_file_hash(out_p) != cp["output_hash"]:
                reason = "output SHA-256 mismatch (corrupt or modified intermediate file)"
            elif out_p.suffix.lower() == ".json":
                try:
                    json.loads(out_p.read_text(encoding="utf-8"))
                except Exception as exc:
                    reason = f"corrupt JSON artifact: {exc}"

            if reason:
                corrupted_stages.append({"stage_id": stage_id, "reason": reason})
                if mark_corrupted_recoverable:
                    self.save_checkpoint(
                        job_id=job_id,
                        stage_id=stage_id,
                        agent_name=str(cp.get("agent_name") or "unknown"),
                        status="RECOVERABLE",
                        input_hash=str(cp.get("input_hash") or ""),
                        output_artifact_path=out_raw,
                        output_hash="",
                        provider=str(cp.get("provider") or ""),
                        model=str(cp.get("model") or ""),
                        attempt_count=int(cp.get("attempt_count") or 1),
                        start_time=str(cp.get("start_time") or ""),
                        error_details=f"Integrity check flagged {stage_id}: {reason}",
                        failover_events=cp.get("failover_events"),
                    )
            else:
                valid_stages.append(stage_id)

        return {
            "job_id": job_id,
            "integrity_ok": len(corrupted_stages) == 0,
            "valid_stages": valid_stages,
            "corrupted_stages": corrupted_stages,
        }

    def get_resume_plan(self, job_id: str) -> dict[str, Any]:
        """Convert interrupted RUNNING stages to RECOVERABLE, verify artifacts, and pick resume point."""
        recovered_running = self.recover_interrupted_running_stages(job_id)
        integrity = self.verify_checkpoint_integrity(job_id, mark_corrupted_recoverable=True)
        all_cps = self.list_job_checkpoints(job_id)
        reusable = [cp["stage_id"] for cp in all_cps if cp.get("status") == "PASSED"]
        next_stage = next((cp["stage_id"] for cp in all_cps if cp.get("status") != "PASSED"), None)
        return {
            "job_id": job_id,
            "recovered_running_count": recovered_running,
            "reusable_stages": reusable,
            "corrupted_stages": integrity["corrupted_stages"],
            "resume_from_stage": next_stage,
        }
