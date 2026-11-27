"""Continuous Production Orchestration, 3-Slot Daily Queue & Checkpoint Recovery (Sections 5 & 6).

Design guarantees:
  - Exactly 3 fixed daily production slots per local day (default Asia/Jakarta).
  - Mandatory human editorial approval for every queued topic (`approved_by` required).
  - Never autonomously replaces rejected, failed, or unfinished topics with unapproved candidates.
  - Strictly 1 active render at a time; concurrent research/prep gated by local host RAM/CPU.
  - Durable SQLite state with checkpoint tracking, bounded retries, exponential backoff,
    idempotent restart recovery, and structured failure classification:
      TRANSIENT | RECOVERABLE | REVISION_REQUIRED | NONRECOVERABLE
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from core.approval_integrity import is_valid_human_reviewer
from core.google_quota import DEFAULT_TIMEZONE, read_local_host_resources, utc_now_iso
from database import DatabaseManager

MAX_DAILY_SLOTS = 3

FAILURE_CLASSES: frozenset[str] = frozenset({
    "TRANSIENT",
    "RECOVERABLE",
    "REVISION_REQUIRED",
    "NONRECOVERABLE",
})

# Exact Section 5 editorial weights (sum = 1.00; advisory only — evidence eligibility is a separate gate!)
EDITORIAL_WEIGHTS: dict[str, float] = {
    "audience_interest": 0.20,
    "educational_value": 0.20,
    "evidence_availability": 0.25,
    "storytelling_potential": 0.15,
    "visual_potential": 0.10,
    "production_feasibility": 0.10,
}


def local_today_str(tz_name: str = DEFAULT_TIMEZONE) -> str:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo(DEFAULT_TIMEZONE)
    return datetime.now(tz).strftime("%Y-%m-%d")


def score_editorial_candidate(metrics: dict[str, Any]) -> dict[str, Any]:
    """Compute exact Section 5 weighted advisory editorial score (separate from evidence gate)."""
    vals: dict[str, float] = {}
    for dim in EDITORIAL_WEIGHTS:
        raw = metrics.get(dim)
        val = float(raw) if raw is not None else 70.0
        vals[dim] = round(max(0.0, min(100.0, val)), 1)

    total = round(sum(vals[k] * w for k, w in EDITORIAL_WEIGHTS.items()), 2)
    evidence_eligible = bool(metrics.get("evidence_eligible", vals["evidence_availability"] >= 65.0))
    return {
        "editorial_score": total,
        "weights": dict(EDITORIAL_WEIGHTS),
        "dimensions": vals,
        "advisory_only": True,
        "evidence_eligibility_gate": "ELIGIBLE" if evidence_eligible else "NEEDS_EVIDENCE_CHECK",
    }


def classify_failure(error_type: str | None, message: str | None = "") -> dict[str, Any]:
    """Classify a failure deterministically into TRANSIENT, RECOVERABLE, REVISION_REQUIRED, or NONRECOVERABLE."""
    et = str(error_type or "").upper().strip()
    msg = str(message or "").lower()

    if any(k in et for k in ("TIMEOUT", "CONNECTION", "TRANSIENT", "RATE_LIMIT", "BUSY")) or any(
        k in msg for k in ("timed out", "timeout", "database is locked", "503", "502", "connection refused", "temporarily unavailable")
    ):
        return {
            "failure_class": "TRANSIENT",
            "retryable": True,
            "recommended_backoff_seconds": 30,
            "reason": "Transient network, provider, or lock error; safe for bounded exponential retry.",
        }

    if any(k in et for k in ("WAITING_FOR_GEMINI", "AUTH_REQUIRED", "QUOTA_EXHAUSTED", "CRASH", "INTERRUPTED")) or any(
        k in msg for k in ("waiting_for_gemini", "gemini_api_key", "quota", "interrupted", "restart", "checkpoint")
    ):
        return {
            "failure_class": "RECOVERABLE",
            "retryable": True,
            "recommended_backoff_seconds": 120,
            "reason": "Recoverable pause or interruption; resume from durable checkpoint once dependency clears.",
        }

    if any(k in et for k in ("QUALITY", "CREATIVE_QA", "TECHNICAL_QA", "DURATION", "SCRIPT", "INSUFFICIENT_EVIDENCE", "MONETIZATION", "RIGHTS")) or any(
        k in msg for k in ("fact checker", "insufficient verified evidence", "duration", "creative qa", "technical media qa", "revision")
    ):
        return {
            "failure_class": "REVISION_REQUIRED",
            "retryable": False,
            "recommended_backoff_seconds": 0,
            "reason": "Content, evidence, duration, or QA revision required; never force-completed.",
        }

    return {
        "failure_class": "NONRECOVERABLE",
        "retryable": False,
        "recommended_backoff_seconds": 0,
        "reason": "Configuration, missing binary, or hard contract error requiring operator inspection.",
    }


class ProductionOrchestrator:
    """Manages the 3-slot Daily Production Queue, Render Slot Lock, Checkpoints & Recovery."""

    _render_lock = threading.Lock()

    def __init__(
        self,
        db: DatabaseManager,
        *,
        jobs_dir: Path,
        timezone_name: str = DEFAULT_TIMEZONE,
    ) -> None:
        self.db = db
        self.jobs_dir = Path(jobs_dir)
        self.timezone_name = timezone_name or DEFAULT_TIMEZONE

    def enqueue_approved_topic(
        self,
        *,
        topic: str,
        pillar: str,
        approved_by: str,
        suggestion_id: str | None = None,
        queue_date: str | None = None,
        slot_number: int | None = None,
    ) -> dict[str, Any]:
        """Add a human-approved topic to one of the 3 fixed daily production slots."""
        clean_topic = str(topic or "").strip()
        clean_pillar = str(pillar or "science").strip().lower()
        clean_approver = str(approved_by or "").strip()
        if not clean_topic:
            raise ValueError("A non-empty topic is required.")
        if not clean_approver or not is_valid_human_reviewer(clean_approver):
            raise ValueError("Mandatory human topic approval requires a valid human 'approved_by' reviewer name (automated/placeholder identities rejected).")

        qdate = str(queue_date or local_today_str(self.timezone_name)).strip()
        now = utc_now_iso()

        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT slot_number, topic, status FROM daily_production_queue WHERE queue_date = ? ORDER BY slot_number ASC;",
                (qdate,),
            ).fetchall()

            # Block duplicate topic on the same day
            for row in existing:
                if str(row["topic"]).strip().lower() == clean_topic.lower() and row["status"] not in ("CANCELLED",):
                    raise ValueError(f"Topic '{clean_topic}' is already scheduled in slot {row['slot_number']} for {qdate}.")

            used_slots = {int(row["slot_number"]) for row in existing if row["status"] != "CANCELLED"}
            if slot_number is not None:
                slot = int(slot_number)
                if not 1 <= slot <= MAX_DAILY_SLOTS:
                    raise ValueError(f"slot_number must be between 1 and {MAX_DAILY_SLOTS}.")
                if slot in used_slots:
                    raise ValueError(f"Daily slot {slot} for {qdate} is already occupied.")
            else:
                free = [s for s in range(1, MAX_DAILY_SLOTS + 1) if s not in used_slots]
                if not free:
                    raise ValueError(
                        f"All {MAX_DAILY_SLOTS} fixed daily production slots for {qdate} are occupied. "
                        "Quality takes priority over throughput."
                    )
                slot = free[0]

            qid = f"dq_{qdate.replace('-', '')}_s{slot}_{hashlib.sha1(f'{clean_topic}:{now}'.encode('utf-8')).hexdigest()[:6]}"
            conn.execute(
                """
                INSERT INTO daily_production_queue (
                    queue_id, queue_date, slot_number, topic, pillar, suggestion_id,
                    approved_by, status, retry_count, max_retries, checkpoint_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'QUEUED', 0, 2, '{}', ?, ?);
                """,
                (qid, qdate, slot, clean_topic, clean_pillar, suggestion_id, clean_approver, now, now),
            )
        return self.get_queue_item(qid)

    def get_queue_item(self, queue_id: str) -> dict[str, Any]:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM daily_production_queue WHERE queue_id = ?;",
                (queue_id,),
            ).fetchone()
        if not row:
            raise KeyError(f"Queue item not found: {queue_id}")
        d = dict(row)
        d["checkpoint"] = json.loads(d.pop("checkpoint_json", "{}") or "{}")
        return d

    def get_daily_board(self, queue_date: str | None = None) -> dict[str, Any]:
        """Return the 3 fixed daily production slots + carryover + resource availability."""
        qdate = str(queue_date or local_today_str(self.timezone_name)).strip()
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM daily_production_queue WHERE queue_date = ? ORDER BY slot_number ASC, created_at DESC;",
                (qdate,),
            ).fetchall()
            carryover_rows = conn.execute(
                "SELECT * FROM daily_production_queue WHERE queue_date < ? "
                "AND status IN ('QUEUED', 'WAITING_FOR_GEMINI', 'RECOVERABLE', 'CARRYOVER') "
                "ORDER BY queue_date DESC, slot_number ASC LIMIT 12;",
                (qdate,),
            ).fetchall()

        by_slot: dict[int, dict[str, Any]] = {}
        for r in rows:
            d = dict(r)
            d["checkpoint"] = json.loads(d.pop("checkpoint_json", "{}") or "{}")
            slot = int(d["slot_number"])
            if slot not in by_slot or d["status"] != "CANCELLED":
                by_slot[slot] = d

        slots = []
        for s in range(1, MAX_DAILY_SLOTS + 1):
            slots.append(by_slot.get(s) or {
                "slot_number": s,
                "queue_date": qdate,
                "status": "EMPTY_AWAITING_HUMAN_TOPIC",
                "topic": None,
                "approved_by": None,
            })

        carryover = []
        for r in carryover_rows:
            d = dict(r)
            d["checkpoint"] = json.loads(d.pop("checkpoint_json", "{}") or "{}")
            carryover.append(d)

        active_renders = sum(1 for item in by_slot.values() if item.get("status") == "RENDERING")
        completed_today = sum(1 for item in by_slot.values() if item.get("status") == "COMPLETED")
        host = read_local_host_resources(self.jobs_dir)

        return {
            "queue_date": qdate,
            "timezone": self.timezone_name,
            "daily_target": MAX_DAILY_SLOTS,
            "completed_today": completed_today,
            "active_renders": active_renders,
            "render_slot_available": active_renders == 0 and host["resource_pressure"] != "HIGH",
            "slots": slots,
            "carryover": carryover,
            "carryover_count": len(carryover),
            "autonomous_replacement_allowed": False,
            "host_resources": host,
        }

    def update_checkpoint(
        self,
        queue_id: str,
        *,
        status: str,
        job_id: str | None = None,
        checkpoint_stage: str | None = None,
        checkpoint_data: dict[str, Any] | None = None,
        error_type: str | None = None,
        error_message: str | None = None,
    ) -> dict[str, Any]:
        """Atomically persist stage checkpoint & failure classification."""
        item = self.get_queue_item(queue_id)
        now = utc_now_iso()
        new_status = str(status).upper().strip()
        # Enforce 1 active renderer invariant
        if new_status == "RENDERING":
            with self.db.transaction() as conn:
                other = conn.execute(
                    "SELECT queue_id FROM daily_production_queue WHERE status = 'RENDERING' AND queue_id != ?;",
                    (queue_id,),
                ).fetchone()
                if other:
                    raise RuntimeError(
                        f"Render slot busy: queue item {other['queue_id']} is already rendering (max 1 active render)."
                    )

        failure_class = item.get("failure_class")
        retry_count = int(item.get("retry_count") or 0)
        if error_type or error_message:
            classified = classify_failure(error_type, error_message)
            failure_class = classified["failure_class"]
            if classified["retryable"] and new_status in ("FAILED", "RECOVERABLE"):
                retry_count += 1
                if retry_count > int(item.get("max_retries") or 2):
                    new_status = "FAILED"
                    failure_class = "NONRECOVERABLE"

        merged_cp = dict(item.get("checkpoint") or {})
        if checkpoint_data:
            merged_cp.update(checkpoint_data)
        if checkpoint_stage:
            merged_cp["last_stage"] = checkpoint_stage
            merged_cp["updated_at"] = now

        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE daily_production_queue
                SET status = ?, job_id = COALESCE(?, job_id),
                    checkpoint_stage = COALESCE(?, checkpoint_stage),
                    checkpoint_json = ?, retry_count = ?, failure_class = ?,
                    last_error = ?, updated_at = ?
                WHERE queue_id = ?;
                """,
                (
                    new_status, job_id, checkpoint_stage, json.dumps(merged_cp),
                    retry_count, failure_class, error_message, now, queue_id,
                ),
            )
        return self.get_queue_item(queue_id)

    def recover_after_restart(self) -> dict[str, Any]:
        """Scan interrupted jobs after crash/WSL restart and move them safely to RECOVERABLE."""
        recovered: list[dict[str, Any]] = []
        now = utc_now_iso()
        with self.db.transaction() as conn:
            interrupted = conn.execute(
                "SELECT * FROM daily_production_queue WHERE status IN ('RESEARCHING', 'RENDERING');"
            ).fetchall()
            for row in interrupted:
                qid = row["queue_id"]
                jid = row["job_id"]
                last_valid = row["checkpoint_stage"]
                if jid and (self.jobs_dir / jid / "status.json").is_file():
                    try:
                        st = json.loads((self.jobs_dir / jid / "status.json").read_text(encoding="utf-8"))
                        passed_stages = [s["key"] for s in (st.get("stages") or []) if s.get("state") == "PASSED"]
                        if passed_stages:
                            last_valid = passed_stages[-1]
                    except Exception:
                        pass
                conn.execute(
                    """
                    UPDATE daily_production_queue
                    SET status = 'RECOVERABLE', failure_class = 'RECOVERABLE',
                        checkpoint_stage = ?, last_error = ?, updated_at = ?
                    WHERE queue_id = ?;
                    """,
                    (
                        last_valid,
                        "Process interrupted or service restarted; ready for idempotent checkpoint resume.",
                        now, qid,
                    ),
                )
                recovered.append({"queue_id": qid, "job_id": jid, "last_valid_stage": last_valid})

        return {
            "recovered_count": len(recovered),
            "recovered_items": recovered,
            "checked_at": now,
        }

    def remove_or_cancel_slot(self, queue_id: str, *, reason: str = "Cancelled by operator") -> dict[str, Any]:
        """Cancel a queued slot without autonomously replacing it with an unapproved topic."""
        return self.update_checkpoint(queue_id, status="CANCELLED", error_message=reason)
