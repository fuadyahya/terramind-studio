"""Persistent restart-safe local-timezone scheduler for queued TerraMind publications."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any

from publishing.manager import PublishingManager

logger = logging.getLogger(__name__)


class PublicationScheduler:
    """Background polling scheduler executing due `SCHEDULED` rows from SQLite."""

    def __init__(self, manager: PublishingManager, *, poll_interval_seconds: float = 15.0):
        self.manager = manager
        self.poll_interval_seconds = max(0.5, float(poll_interval_seconds))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self, *, now_utc_iso: str | None = None) -> list[dict[str, Any]]:
        """Process every scheduled job whose `scheduled_for_utc <= now`."""
        now_iso = now_utc_iso or datetime.now(timezone.utc).isoformat()
        due = self.manager.db.list_due_scheduled_publications(now_iso)
        executed: list[dict[str, Any]] = []
        for pj in due:
            try:
                res = self.manager.execute_publication_job(pj["pub_job_id"])
                executed.append(res)
            except Exception as exc:
                logger.warning("Scheduled publication %s failed: %s", pj["pub_job_id"], exc)
                self.manager.db.update_publication_job(
                    pj["pub_job_id"], status="FAILED", error_message=str(exc),
                )
                self.manager.db.record_publication_attempt(
                    pj["pub_job_id"], status="FAILED", error_message=str(exc),
                )
        return executed

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="terramind-publication-scheduler", daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:  # pragma: no cover - defensive daemon guard
                logger.warning("PublicationScheduler tick error: %s", exc)
            self._stop.wait(self.poll_interval_seconds)
