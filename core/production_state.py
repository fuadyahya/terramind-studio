"""Canonical Production State Machine, Job Idempotency & Cross-Entrypoint Locking.

Defines the durable lifecycle for TerraMind jobs across Web UI, CLI, and queue
orchestration so interrupted jobs recover cleanly and concurrent duplicate runs
of the same job are prevented atomically.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.approval_integrity import atomic_write_json

CANONICAL_JOB_STATES: tuple[str, ...] = (
    "CREATED",
    "RESEARCHING",
    "FACT_CHECKING",
    "SCRIPTING",
    "STORYBOARDING",
    "ASSET_PLANNING",
    "ANIMATING",
    "VOICE_GENERATION",
    "RENDERING",
    "TECHNICAL_QA",
    "CREATIVE_QA",
    "SEMANTIC_QA",
    "HUMAN_REVIEW",
    "APPROVED",
    "PUBLISHED",
    "FAILED",
    "BLOCKED",
    "NEEDS_REVIEW",
    "CANCELLED",
    "RECOVERING",
)

TERMINAL_OR_HOLD_STATES: frozenset[str] = frozenset({
    "FAILED",
    "BLOCKED",
    "NEEDS_REVIEW",
    "CANCELLED",
    "RECOVERING",
})

STAGE_TO_CANONICAL_STATE: dict[str, str] = {
    "intake": "CREATED",
    "manager": "CREATED",
    "scout": "CREATED",
    "research": "RESEARCHING",
    "fact_check": "FACT_CHECKING",
    "script": "SCRIPTING",
    "storyboard": "STORYBOARDING",
    "asset_planning": "ASSET_PLANNING",
    "animating": "ANIMATING",
    "voice_plan": "VOICE_GENERATION",
    "takes": "VOICE_GENERATION",
    "episode": "RENDERING",
    "render": "RENDERING",
    "qa": "TECHNICAL_QA",
    "qa_creative": "CREATIVE_QA",
    "qa_semantic": "SEMANTIC_QA",
}

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "CREATED": frozenset({"RESEARCHING", "SCRIPTING", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "RESEARCHING": frozenset({"FACT_CHECKING", "FAILED", "BLOCKED", "NEEDS_REVIEW", "CANCELLED", "RECOVERING"}),
    "FACT_CHECKING": frozenset({"SCRIPTING", "FAILED", "BLOCKED", "NEEDS_REVIEW", "CANCELLED", "RECOVERING"}),
    "SCRIPTING": frozenset({"STORYBOARDING", "VOICE_GENERATION", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "STORYBOARDING": frozenset({"ASSET_PLANNING", "VOICE_GENERATION", "ANIMATING", "RENDERING", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "ASSET_PLANNING": frozenset({"ANIMATING", "VOICE_GENERATION", "RENDERING", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "ANIMATING": frozenset({"VOICE_GENERATION", "RENDERING", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "VOICE_GENERATION": frozenset({"STORYBOARDING", "ANIMATING", "RENDERING", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "RENDERING": frozenset({"TECHNICAL_QA", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "TECHNICAL_QA": frozenset({"CREATIVE_QA", "SEMANTIC_QA", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "CREATIVE_QA": frozenset({"SEMANTIC_QA", "HUMAN_REVIEW", "NEEDS_REVIEW", "STORYBOARDING", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "SEMANTIC_QA": frozenset({"HUMAN_REVIEW", "NEEDS_REVIEW", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING"}),
    "HUMAN_REVIEW": frozenset({"APPROVED", "NEEDS_REVIEW", "FAILED", "BLOCKED", "CANCELLED", "RENDERING", "RECOVERING"}),
    "NEEDS_REVIEW": frozenset({"HUMAN_REVIEW", "APPROVED", "FAILED", "BLOCKED", "CANCELLED", "RECOVERING", "RESEARCHING", "SCRIPTING", "STORYBOARDING", "RENDERING"}),
    "APPROVED": frozenset({"PUBLISHED", "FAILED", "BLOCKED", "CANCELLED", "HUMAN_REVIEW"}),
    "PUBLISHED": frozenset(),
    "FAILED": frozenset({"RECOVERING", "CREATED", "RESEARCHING", "FACT_CHECKING", "SCRIPTING", "STORYBOARDING", "VOICE_GENERATION", "RENDERING", "TECHNICAL_QA", "CREATIVE_QA", "CANCELLED"}),
    "BLOCKED": frozenset({"RECOVERING", "CREATED", "RESEARCHING", "FACT_CHECKING", "SCRIPTING", "CANCELLED"}),
    "CANCELLED": frozenset(),
    "RECOVERING": frozenset({"CREATED", "RESEARCHING", "FACT_CHECKING", "SCRIPTING", "STORYBOARDING", "ASSET_PLANNING", "ANIMATING", "VOICE_GENERATION", "RENDERING", "TECHNICAL_QA", "CREATIVE_QA", "SEMANTIC_QA", "FAILED", "BLOCKED", "CANCELLED"}),
}


def validate_transition(src_state: str, dst_state: str) -> bool:
    """Return True if transitioning from `src_state` to `dst_state` is valid."""
    if src_state not in ALLOWED_TRANSITIONS or dst_state not in ALLOWED_TRANSITIONS:
        return False
    if src_state == dst_state:
        return True
    return dst_state in ALLOWED_TRANSITIONS[src_state]


def resolve_state_for_stage(stage_key: str) -> str:
    return STAGE_TO_CANONICAL_STATE.get(str(stage_key or "").strip().lower(), "CREATED")


def make_job_idempotency_key(topic: str, pillar: str, mode: str = "live") -> str:
    """Deterministic normalized key identifying identical production requests."""
    norm_topic = " ".join(str(topic or "").strip().lower().split())
    norm_pillar = str(pillar or "science").strip().lower()
    norm_mode = str(mode or "live").strip().lower()
    raw = f"{norm_topic}::{norm_pillar}::{norm_mode}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class DuplicateJobExecutionError(RuntimeError):
    """Raised when an active process already holds the exclusive execution lock for a job."""


class JobExecutionLock:
    """Atomic filesystem lock preventing two entrypoints from concurrently running the same job."""

    def __init__(self, job_dir: Path, job_id: str, *, entrypoint: str = "ScreeningRoomPipeline") -> None:
        self.job_dir = Path(job_dir)
        self.job_id = str(job_id)
        self.entrypoint = str(entrypoint or "unknown")
        self.lock_path = self.job_dir / "job.lock"
        self._acquired = False

    def _is_stale_lock(self) -> bool:
        try:
            info = json.loads(self.lock_path.read_text(encoding="utf-8"))
            pid = int(info.get("pid", 0))
        except Exception:
            return False
        if pid <= 1:
            return False
        try:
            os.kill(pid, 0)
            return False
        except ProcessLookupError:
            return True
        except PermissionError:
            return False

    def acquire(self) -> Path:
        self.job_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({
            "job_id": self.job_id,
            "entrypoint": self.entrypoint,
            "pid": os.getpid(),
            "locked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        for attempt in range(2):
            try:
                fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(payload)
                self._acquired = True
                return self.lock_path
            except FileExistsError:
                if attempt == 0 and self._is_stale_lock():
                    try:
                        self.lock_path.unlink()
                        continue
                    except OSError:
                        pass
                raise DuplicateJobExecutionError(
                    f"Job '{self.job_id}' is already locked/running at {self.lock_path}."
                )
        raise DuplicateJobExecutionError(
            f"Job '{self.job_id}' is already locked/running at {self.lock_path}."
        )

    def release(self) -> None:
        if not self._acquired:
            return
        try:
            if self.lock_path.is_file():
                try:
                    info = json.loads(self.lock_path.read_text(encoding="utf-8"))
                    if int(info.get("pid", -1)) == os.getpid():
                        self.lock_path.unlink(missing_ok=True)
                except Exception:
                    self.lock_path.unlink(missing_ok=True)
        finally:
            self._acquired = False

    def __enter__(self) -> Path:
        return self.acquire()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


def write_job_state_snapshot(job_dir: Path, status_data: dict[str, Any]) -> None:
    """Atomically write `status.json` so crash mid-write never leaves truncated state."""
    atomic_write_json(Path(job_dir) / "status.json", status_data)
