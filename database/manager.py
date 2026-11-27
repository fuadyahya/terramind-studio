"""Database Manager for TerraMind Content Factory.
Provides ACID transactions, online backups, migrations, and tracking methods.
"""
from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator

from database.schema import (
    CURRENT_SCHEMA_VERSION,
    DEFAULT_PLATFORMS,
    EVOLUTION_PLATFORMS,
    SCHEMA_V1,
    SCHEMA_V2,
    SCHEMA_V3,
    SCHEMA_V3_ALTERS,
    SCHEMA_V4,
    SCHEMA_V5,
    SCHEMA_V6,
    SCHEMA_V6_ALTERS,
)

logger = logging.getLogger(__name__)


class DatabaseError(RuntimeError):
    """Base exception for database operations."""
    pass


class DuplicateEpisodeError(DatabaseError):
    """Raised when an episode ID already exists."""
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DatabaseManager:
    """SQLite Database Manager for TerraMind AI Content Factory."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def get_connection(self) -> sqlite3.Connection:
        """Returns a connection configured with row factory and WAL mode."""
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0,
            detect_types=sqlite3.PARSE_DECLTYPES,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    @contextlib.contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager providing an explicit atomic transaction."""
        conn = self.get_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        """Run migrations up to current version."""
        with self.transaction() as conn:
            # Check schema version
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, description TEXT);"
            )
            cursor = conn.execute("SELECT MAX(version) FROM schema_migrations;")
            row = cursor.fetchone()
            current_version = row[0] if row and row[0] is not None else 0

            if current_version < 1:
                logger.info("Applying schema migration v1 to %s", self.db_path)
                conn.executescript(SCHEMA_V1)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?);",
                    (1, utc_now(), "Initial TerraMind schema (episodes, jobs, usage, publishing)"),
                )
                for platform, enabled, status, notes in DEFAULT_PLATFORMS:
                    conn.execute(
                        "INSERT OR IGNORE INTO platform_status (platform, is_enabled, auth_status, notes) "
                        "VALUES (?, ?, ?, ?);",
                        (platform, enabled, status, notes),
                    )

            if current_version < 2:
                logger.info("Applying schema migration v2 to %s", self.db_path)
                conn.executescript(SCHEMA_V2)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?);",
                    (2, utc_now(), "Add audio_productions table for audio engine tracking"),
                )

            if current_version < 3:
                logger.info("Applying schema migration v3 to %s", self.db_path)
                conn.executescript(SCHEMA_V3)
                for statement in SCHEMA_V3_ALTERS:
                    try:
                        conn.execute(statement + ";")
                    except sqlite3.OperationalError as exc:
                        # "duplicate column name" — an earlier partial run
                        # already added it. Never lose existing rows.
                        if "duplicate column" not in str(exc).lower():
                            raise
                        logger.info("Migration v3 column already present: %s", exc)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?);",
                    (3, utc_now(),
                     "Add approvals ledger + creative QA columns for the screening room"),
                )

            if current_version < 4:
                logger.info("Applying schema migration v4 to %s", self.db_path)
                conn.executescript(SCHEMA_V4)
                now_v4 = utc_now()
                for plat_key, plat_label in EVOLUTION_PLATFORMS:
                    conn.execute(
                        "INSERT OR IGNORE INTO platform_accounts "
                        "(platform, display_name, connection_status, updated_at) "
                        "VALUES (?, ?, 'DISCONNECTED', ?);",
                        (plat_key, plat_label, now_v4),
                    )
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?);",
                    (4, now_v4,
                     "Water 4.0 Evolution: visual uniqueness audits, topic radar, 5-platform publishing manager & analytics"),
                )

            if current_version < 5:
                logger.info("Applying schema migration v5 to %s", self.db_path)
                conn.executescript(SCHEMA_V5)
                now_v5 = utc_now()
                conn.execute(
                    "INSERT OR IGNORE INTO baseline_versions "
                    "(version_id, parent_version_id, is_active, config_snapshot_json, benchmark_summary_json, "
                    "promoted_by, promotion_reason, created_at) "
                    "VALUES (?, NULL, 1, ?, ?, 'system', ?, ?);",
                    (
                        "v1.4.0-water4-reliability",
                        json.dumps({
                            "renderer": "water-4.0-cinematic-2d",
                            "target_duration_seconds": 80,
                            "hard_duration_limit_seconds": 90,
                            "daily_slots": 3,
                        }),
                        json.dumps({"tests_passed": 1169, "verified_benchmark": "desert_mirage_74.167s"}),
                        "Initial immutable baseline upon Production Readiness & Google AI Ecosystem v5 migration",
                        now_v5,
                    ),
                )
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?);",
                    (5, now_v5,
                     "Production Readiness & Google AI Ecosystem: provider registry/quota monitor, Gemini review, daily queue, rights/monetization, autonomous improvement"),
                )

            if current_version < 6:
                logger.info("Applying schema migration v6 to %s", self.db_path)
                conn.executescript(SCHEMA_V6)
                existing_cols = {
                    row[1] for row in conn.execute("PRAGMA table_info(topic_suggestions);").fetchall()
                }
                for stmt in SCHEMA_V6_ALTERS:
                    if "ADD COLUMN metadata_json" in stmt and "metadata_json" in existing_cols:
                        continue
                    try:
                        conn.execute(stmt)
                    except sqlite3.OperationalError:
                        pass
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?);",
                    (6, utc_now(), "Phase 2 Topic Radar: live discovery refresh requests & rich topic metadata"),
                )

    def backup(self, destination: Path | str | None = None) -> Path:
        """Perform an online, non-blocking snapshot backup of the database."""
        if destination is None:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            backup_dir = self.db_path.parent / "backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            destination = backup_dir / f"terramind_backup_{stamp}.db"
        else:
            destination = Path(destination).resolve()
            destination.parent.mkdir(parents=True, exist_ok=True)

        source_conn = self.get_connection()
        dest_conn = sqlite3.connect(str(destination))
        try:
            source_conn.backup(dest_conn)
            logger.info("Database backup created at %s", destination)
        finally:
            dest_conn.close()
            source_conn.close()

        try:
            import os
            os.chmod(destination, 0o600)
        except OSError:
            pass
        return destination

    # --- Episode Operations ---

    def create_episode(
        self,
        episode_id: str,
        title: str,
        pillar: str,
        target_date: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Creates an episode with duplicate protection."""
        now = utc_now()
        with self.transaction() as conn:
            try:
                conn.execute(
                    "INSERT INTO episodes (episode_id, title, pillar, status, target_date, notes, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'DRAFT', ?, ?, ?, ?);",
                    (episode_id, title, pillar, target_date, notes, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise DuplicateEpisodeError(f"Episode '{episode_id}' already exists.") from exc

        return self.get_episode(episode_id)  # type: ignore

    def get_episode(self, episode_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            cursor = conn.execute("SELECT * FROM episodes WHERE episode_id = ?;", (episode_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def update_episode_status(self, episode_id: str, status: str, notes: str | None = None) -> None:
        now = utc_now()
        with self.transaction() as conn:
            if notes is not None:
                conn.execute(
                    "UPDATE episodes SET status = ?, notes = ?, updated_at = ? WHERE episode_id = ?;",
                    (status, notes, now, episode_id),
                )
            else:
                conn.execute(
                    "UPDATE episodes SET status = ?, updated_at = ? WHERE episode_id = ?;",
                    (status, now, episode_id),
                )

    # --- Production Job Operations ---

    def start_job(
        self,
        job_id: str,
        topic: str,
        pillar: str,
        run_mode: str,
        job_directory: str,
        episode_id: str | None = None,
    ) -> None:
        now = utc_now()
        with self.transaction() as conn:
            # If episode_id was given and doesn't exist, create it automatically
            if episode_id:
                cursor = conn.execute("SELECT episode_id FROM episodes WHERE episode_id = ?;", (episode_id,))
                if not cursor.fetchone():
                    conn.execute(
                        "INSERT INTO episodes (episode_id, title, pillar, status, created_at, updated_at) "
                        "VALUES (?, ?, ?, 'IN_PRODUCTION', ?, ?);",
                        (episode_id, topic, pillar, now, now),
                    )
                else:
                    conn.execute(
                        "UPDATE episodes SET status = 'IN_PRODUCTION', updated_at = ? WHERE episode_id = ?;",
                        (now, episode_id),
                    )

            conn.execute(
                "INSERT INTO production_jobs (job_id, episode_id, topic, pillar, status, run_mode, job_directory, created_at) "
                "VALUES (?, ?, ?, ?, 'STARTED', ?, ?, ?);",
                (job_id, episode_id, topic, pillar, run_mode, job_directory, now),
            )

    def complete_job(
        self,
        job_id: str,
        quality_status: str,
        quality_score: int | None = None,
        word_count: int | None = None,
        duration_seconds: float | None = None,
    ) -> None:
        now = utc_now()
        with self.transaction() as conn:
            conn.execute(
                "UPDATE production_jobs SET status = 'COMPLETED', quality_status = ?, quality_score = ?, "
                "word_count = ?, completed_at = ?, duration_seconds = ? WHERE job_id = ?;",
                (quality_status, quality_score, word_count, now, duration_seconds, job_id),
            )
            # Fetch episode_id to update episode
            cursor = conn.execute("SELECT episode_id FROM production_jobs WHERE job_id = ?;", (job_id,))
            row = cursor.fetchone()
            if row and row["episode_id"]:
                ep_status = "READY_FOR_REVIEW" if quality_status != "BLOCKED" else "FAILED"
                conn.execute(
                    "UPDATE episodes SET status = ?, updated_at = ? WHERE episode_id = ?;",
                    (ep_status, now, row["episode_id"]),
                )

    def fail_job(self, job_id: str, error_message: str, duration_seconds: float | None = None) -> None:
        now = utc_now()
        with self.transaction() as conn:
            conn.execute(
                "UPDATE production_jobs SET status = 'FAILED', error_message = ?, completed_at = ?, duration_seconds = ? "
                "WHERE job_id = ?;",
                (error_message, now, duration_seconds, job_id),
            )
            cursor = conn.execute("SELECT episode_id FROM production_jobs WHERE job_id = ?;", (job_id,))
            row = cursor.fetchone()
            if row and row["episode_id"]:
                conn.execute(
                    "UPDATE episodes SET status = 'FAILED', updated_at = ? WHERE episode_id = ?;",
                    (now, row["episode_id"]),
                )

    # --- Agent Execution & Model Usage Logging ---

    def log_agent_execution(
        self,
        job_id: str,
        agent_id: str,
        agent_name: str,
        provider: str,
        model: str,
        latency_ms: float,
        input_tokens: int = 0,
        output_tokens: int = 0,
        status: str = "SUCCESS",
        error_message: str | None = None,
    ) -> None:
        now = utc_now()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO agent_executions (job_id, agent_id, agent_name, provider, model, latency_ms, "
                "input_tokens, output_tokens, status, error_message, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (job_id, agent_id, agent_name, provider, model, latency_ms, input_tokens, output_tokens, status, error_message, now),
            )
            # Also record in model_usage
            total_tokens = input_tokens + output_tokens
            conn.execute(
                "INSERT INTO model_usage (job_id, agent_name, provider, model, prompt_tokens, completion_tokens, "
                "total_tokens, latency_ms, estimated_cost_usd, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (job_id, agent_name, provider, model, input_tokens, output_tokens, total_tokens, latency_ms, 0.0, now),
            )

    # --- Publishing Records ---

    def create_publishing_drafts(
        self,
        job_id: str,
        episode_id: str | None,
        title: str,
        caption: str,
    ) -> None:
        """Create draft publishing records for YouTube Shorts, X, and Facebook Reels."""
        now = utc_now()
        platforms = ["youtube_shorts", "x", "facebook_reels"]
        with self.transaction() as conn:
            for platform in platforms:
                conn.execute(
                    "INSERT INTO publishing_records (job_id, episode_id, platform, status, title, caption, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'DRAFT', ?, ?, ?, ?);",
                    (job_id, episode_id, platform, title, caption, now, now),
                )

    def get_publishing_records(self, job_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            cursor = conn.execute("SELECT * FROM publishing_records WHERE job_id = ?;", (job_id,))
            return [dict(r) for r in cursor.fetchall()]

    # --- Audio Production Operations ---

    def log_audio_production(
        self,
        episode_id: str | None,
        job_id: str | None,
        provider: str,
        model: str,
        voice: str,
        audio_path_wav: str,
        audio_path_mp3: str,
        sample_rate: int,
        duration_seconds: float,
        generation_time_seconds: float,
        real_time_factor: float,
        peak_dbfs: float | None = None,
        integrated_lufs: float | None = None,
        status: str = "SUCCESS",
        qc_report_json: str | None = None,
        error_message: str | None = None,
    ) -> int:
        now = utc_now()
        with self.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO audio_productions (episode_id, job_id, provider, model, voice, "
                "audio_path_wav, audio_path_mp3, sample_rate, duration_seconds, generation_time_seconds, "
                "real_time_factor, peak_dbfs, integrated_lufs, status, qc_report_json, error_message, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (
                    episode_id, job_id, provider, model, voice, audio_path_wav, audio_path_mp3,
                    sample_rate, duration_seconds, generation_time_seconds, real_time_factor,
                    peak_dbfs, integrated_lufs, status, qc_report_json, error_message, now
                ),
            )
            return cursor.lastrowid

    def get_audio_productions(self, episode_id: str | None = None) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            if episode_id:
                cursor = conn.execute(
                    "SELECT * FROM audio_productions WHERE episode_id = ? ORDER BY created_at DESC;",
                    (episode_id,)
                )
            else:
                cursor = conn.execute("SELECT * FROM audio_productions ORDER BY created_at DESC;")
            return [dict(r) for r in cursor.fetchall()]

    # --- Screening room: creative QA + human approval ledger ---

    APPROVAL_GATES = ("creative_review", "publication")
    APPROVAL_DECISIONS = ("APPROVED", "REJECTED")

    def update_job_creative_qa(
        self,
        job_id: str,
        creative_qa_status: str,
        dimensions_passed: int | None = None,
        approval_status: str | None = None,
    ) -> None:
        """Record the TerraMind V2.1 creative verdict next to the job row."""
        with self.transaction() as conn:
            conn.execute(
                "UPDATE production_jobs SET creative_qa_status = ?, "
                "creative_dimensions_passed = ?, "
                "approval_status = COALESCE(?, approval_status) "
                "WHERE job_id = ?;",
                (creative_qa_status, dimensions_passed, approval_status, job_id),
            )

    def record_approval(
        self,
        job_id: str,
        gate: str,
        decision: str,
        reviewer: str,
        notes: str | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append one immutable approval decision. Rows are never updated or
        deleted, so the approval history survives every later run."""
        gate = str(gate or "").strip().lower()
        decision = str(decision or "").strip().upper()
        reviewer = str(reviewer or "").strip()
        if gate not in self.APPROVAL_GATES:
            raise DatabaseError(
                f"Unknown approval gate '{gate}'; expected one of "
                f"{', '.join(self.APPROVAL_GATES)}"
            )
        if decision not in self.APPROVAL_DECISIONS:
            raise DatabaseError(
                f"Unknown approval decision '{decision}'; expected one of "
                f"{', '.join(self.APPROVAL_DECISIONS)}"
            )
        if not reviewer:
            raise DatabaseError("An approval requires a reviewer name.")
        now = utc_now()
        creative_status = None
        dimensions = None
        if isinstance(evidence, dict):
            creative_status = evidence.get("creative_qa_status")
            dimensions = evidence.get("dimensions_passed")
        with self.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO approvals (job_id, gate, decision, reviewer, notes, "
                "creative_qa_status, dimensions_passed, evidence_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (job_id, gate, decision, reviewer, notes, creative_status,
                 dimensions, json.dumps(evidence or {}), now),
            )
            conn.execute(
                "UPDATE production_jobs SET approval_status = ? WHERE job_id = ?;",
                (f"{gate.upper()}_{decision}", job_id),
            )
            return {
                "id": cursor.lastrowid,
                "job_id": job_id,
                "gate": gate,
                "decision": decision,
                "reviewer": reviewer,
                "notes": notes,
                "creative_qa_status": creative_status,
                "dimensions_passed": dimensions,
                "created_at": now,
            }

    def get_approvals(self, job_id: str | None = None) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            if job_id:
                cursor = conn.execute(
                    "SELECT * FROM approvals WHERE job_id = ? ORDER BY id ASC;",
                    (job_id,),
                )
            else:
                cursor = conn.execute("SELECT * FROM approvals ORDER BY id ASC;")
            rows = []
            for row in cursor.fetchall():
                item = dict(row)
                raw = item.get("evidence_json")
                try:
                    item["evidence"] = json.loads(raw) if raw else {}
                except json.JSONDecodeError:
                    item["evidence"] = {}
                item.pop("evidence_json", None)
                rows.append(item)
            return rows

    # --- Reporting & Queries ---

    def get_dashboard_summary(self) -> dict[str, Any]:
        with self.transaction() as conn:
            episodes_count = conn.execute("SELECT COUNT(*) FROM episodes;").fetchone()[0]
            jobs_count = conn.execute("SELECT COUNT(*) FROM production_jobs;").fetchone()[0]
            completed_jobs = conn.execute("SELECT COUNT(*) FROM production_jobs WHERE status = 'COMPLETED';").fetchone()[0]
            total_tokens = conn.execute("SELECT SUM(total_tokens) FROM model_usage;").fetchone()[0] or 0
            avg_latency = conn.execute("SELECT AVG(latency_ms) FROM model_usage;").fetchone()[0] or 0.0

            recent_jobs = [
                dict(r) for r in conn.execute(
                    "SELECT job_id, episode_id, topic, pillar, status, run_mode, quality_status, created_at "
                    "FROM production_jobs ORDER BY created_at DESC LIMIT 10;"
                ).fetchall()
            ]

            approvals_count = conn.execute("SELECT COUNT(*) FROM approvals;").fetchone()[0]
            approved_jobs = conn.execute(
                "SELECT COUNT(DISTINCT job_id) FROM approvals WHERE decision = 'APPROVED';"
            ).fetchone()[0]

            return {
                "total_episodes": episodes_count,
                "total_jobs": jobs_count,
                "completed_jobs": completed_jobs,
                "total_approvals": approvals_count,
                "jobs_with_approval": approved_jobs,
                "total_tokens_consumed": total_tokens,
                "avg_inference_latency_ms": round(avg_latency, 2),
                "recent_jobs": recent_jobs,
            }

    # --- Water 4.0 Evolution: Visual Uniqueness Audits ---

    def record_scene_composition_audit(self, job_id: str, audit: dict[str, Any]) -> int:
        now = utc_now()
        with self.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO scene_composition_audits "
                "(job_id, audit_status, total_shots, unique_compositions, within_episode_uniqueness, "
                "scene_repetition_count, regeneration_passes, requires_human_review, metrics_json, flagged_pairs_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (
                    job_id,
                    str(audit.get("audit_status") or "UNKNOWN"),
                    int(audit.get("total_shots") or 0),
                    int(audit.get("unique_compositions") or 0),
                    float(audit.get("within_episode_composition_uniqueness") or 0.0),
                    int(audit.get("scene_repetition_count") or 0),
                    int(audit.get("regeneration_passes") or 0),
                    1 if audit.get("requires_human_review") else 0,
                    json.dumps(audit.get("metrics") or {}),
                    json.dumps(audit.get("flagged_pairs") or []),
                    now,
                ),
            )
            return int(cur.lastrowid)

    def get_scene_composition_audits(self, job_id: str | None = None) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            if job_id:
                rows = conn.execute(
                    "SELECT * FROM scene_composition_audits WHERE job_id = ? ORDER BY id DESC;",
                    (job_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM scene_composition_audits ORDER BY id DESC LIMIT 100;").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["metrics"] = json.loads(d.pop("metrics_json", "{}") or "{}")
                d["flagged_pairs"] = json.loads(d.pop("flagged_pairs_json", "[]") or "[]")
                d["requires_human_review"] = bool(d.get("requires_human_review"))
                out.append(d)
            return out

    # --- Water 4.0 Evolution: Topic Radar ---

    def upsert_topic_suggestions(self, suggestions: list[dict[str, Any]]) -> int:
        now = utc_now()
        inserted = 0
        with self.transaction() as conn:
            for item in suggestions:
                sid = str(item["suggestion_id"])
                conn.execute(
                    "INSERT INTO topic_suggestions "
                    "(suggestion_id, batch_id, category, title, normalized_title, hook, synopsis, why_interesting, "
                    "visual_potential, source_availability, source_refs_json, novelty_score, overall_score, "
                    "score_breakdown_json, narrative_angle, trend_status, status, job_id, metadata_json, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(suggestion_id) DO UPDATE SET "
                    "overall_score=excluded.overall_score, score_breakdown_json=excluded.score_breakdown_json, "
                    "metadata_json=excluded.metadata_json, "
                    "status=excluded.status, job_id=COALESCE(excluded.job_id, topic_suggestions.job_id), updated_at=excluded.updated_at;",
                    (
                        sid,
                        str(item.get("batch_id") or "batch_01"),
                        str(item.get("category") or "science"),
                        str(item.get("title") or ""),
                        str(item.get("normalized_title") or ""),
                        str(item.get("hook") or ""),
                        str(item.get("synopsis") or ""),
                        str(item.get("why_interesting") or ""),
                        float(item.get("visual_potential") or 0.0),
                        str(item.get("source_availability") or "CURATED_REFERENCES"),
                        json.dumps(item.get("source_refs") or []),
                        float(item.get("novelty_score") or 0.0),
                        float(item.get("overall_score") or 0.0),
                        json.dumps(item.get("score_breakdown") or {}),
                        str(item.get("narrative_angle") or ""),
                        str(item.get("trend_status") or "UNAVAILABLE"),
                        str(item.get("status") or "SUGGESTED"),
                        item.get("job_id"),
                        json.dumps(item.get("metadata") or {}),
                        str(item.get("created_at") or now),
                        now,
                    ),
                )
                inserted += 1
        return inserted

    @staticmethod
    def _decode_suggestion_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["source_refs"] = json.loads(d.pop("source_refs_json", "[]") or "[]")
        d["score_breakdown"] = json.loads(d.pop("score_breakdown_json", "{}") or "{}")
        raw_meta = d.pop("metadata_json", "{}") if "metadata_json" in d else "{}"
        meta = json.loads(raw_meta or "{}") if isinstance(raw_meta, str) else {}
        if isinstance(meta, dict):
            d["metadata"] = meta
            for k, v in meta.items():
                d.setdefault(k, v)
        else:
            d["metadata"] = {}
        return d

    def list_topic_suggestions(
        self,
        *,
        category: str | None = None,
        status: str | None = None,
        include_archived: bool = False,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if category:
            clauses.append("category = ?")
            params.append(category.lower().strip())
        if status:
            clauses.append("status = ?")
            params.append(status.upper().strip())
        elif not include_archived:
            clauses.append("status != 'ARCHIVED'")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        with self.transaction() as conn:
            rows = conn.execute(
                f"SELECT * FROM topic_suggestions {where} ORDER BY overall_score DESC, created_at DESC LIMIT ?;",
                params,
            ).fetchall()
            return [self._decode_suggestion_row(r) for r in rows]

    def get_topic_suggestion(self, suggestion_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM topic_suggestions WHERE suggestion_id = ?;",
                (suggestion_id,),
            ).fetchone()
            return self._decode_suggestion_row(row) if row else None

    def update_topic_suggestion_status(
        self,
        suggestion_id: str,
        status: str,
        *,
        job_id: str | None = None,
        expected_statuses: tuple[str, ...] | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now()
        status_u = str(status).upper().strip()
        with self.transaction() as conn:
            if expected_statuses:
                placeholders = ",".join("?" for _ in expected_statuses)
                cur = conn.execute(
                    f"UPDATE topic_suggestions SET status = ?, job_id = COALESCE(?, job_id), updated_at = ? "
                    f"WHERE suggestion_id = ? AND status IN ({placeholders});",
                    (status_u, job_id, now, suggestion_id, *[s.upper() for s in expected_statuses]),
                )
                if cur.rowcount == 0:
                    return None
            else:
                conn.execute(
                    "UPDATE topic_suggestions SET status = ?, job_id = COALESCE(?, job_id), updated_at = ? "
                    "WHERE suggestion_id = ?;",
                    (status_u, job_id, now, suggestion_id),
                )
            row = conn.execute(
                "SELECT * FROM topic_suggestions WHERE suggestion_id = ?;",
                (suggestion_id,),
            ).fetchone()
            return self._decode_suggestion_row(row) if row else None

    def archive_unsaved_suggestions(self, category: str | None = None) -> int:
        now = utc_now()
        with self.transaction() as conn:
            if category:
                cur = conn.execute(
                    "UPDATE topic_suggestions SET status = 'ARCHIVED', updated_at = ? "
                    "WHERE status = 'SUGGESTED' AND category = ?;",
                    (now, category.lower().strip()),
                )
            else:
                cur = conn.execute(
                    "UPDATE topic_suggestions SET status = 'ARCHIVED', updated_at = ? "
                    "WHERE status = 'SUGGESTED';",
                    (now,),
                )
            return int(cur.rowcount)

    def record_topic_history(
        self,
        *,
        suggestion_id: str | None,
        normalized_title: str,
        category: str,
        event_type: str,
        job_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> int:
        now = utc_now()
        with self.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO topic_history (suggestion_id, normalized_title, category, event_type, job_id, details_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?);",
                (suggestion_id, normalized_title, category, event_type.upper(), job_id, json.dumps(details or {}), now),
            )
            return int(cur.lastrowid)

    def list_topic_history(self, limit: int = 300) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM topic_history ORDER BY id DESC LIMIT ?;",
                (max(1, int(limit)),),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["details"] = json.loads(d.pop("details_json", "{}") or "{}")
                out.append(d)
            return out

    def record_topic_refresh_request(
        self,
        *,
        refresh_request_id: str,
        category_scope: str,
        strategies: list[str],
        provider_used: str = "live_discovery",
        status: str = "RUNNING",
    ) -> dict[str, Any]:
        now = utc_now()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO topic_refresh_requests "
                "(refresh_request_id, requested_at, category_scope, strategies_json, source_status_json, provider_used, status) "
                "VALUES (?, ?, ?, ?, '{}', ?, ?);",
                (refresh_request_id, now, category_scope, json.dumps(strategies), provider_used, status),
            )
            row = conn.execute(
                "SELECT * FROM topic_refresh_requests WHERE refresh_request_id = ?;",
                (refresh_request_id,),
            ).fetchone()
            return self._decode_refresh_row(row)

    def update_topic_refresh_request(
        self,
        refresh_request_id: str,
        *,
        status: str,
        source_status: dict[str, Any] | None = None,
        provider_used: str | None = None,
        candidates_discovered: int = 0,
        duplicates_filtered: int = 0,
        saved_count: int = 0,
        error_details: str | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now()
        with self.transaction() as conn:
            conn.execute(
                "UPDATE topic_refresh_requests SET "
                "completed_at = ?, status = ?, source_status_json = COALESCE(?, source_status_json), "
                "provider_used = COALESCE(?, provider_used), candidates_discovered = ?, "
                "duplicates_filtered = ?, saved_count = ?, error_details = ? "
                "WHERE refresh_request_id = ?;",
                (
                    now,
                    status,
                    json.dumps(source_status) if source_status is not None else None,
                    provider_used,
                    int(candidates_discovered),
                    int(duplicates_filtered),
                    int(saved_count),
                    error_details,
                    refresh_request_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM topic_refresh_requests WHERE refresh_request_id = ?;",
                (refresh_request_id,),
            ).fetchone()
            return self._decode_refresh_row(row) if row else None

    @staticmethod
    def _decode_refresh_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["strategies"] = json.loads(d.pop("strategies_json", "[]") or "[]")
        d["source_status"] = json.loads(d.pop("source_status_json", "{}") or "{}")
        return d

    def list_topic_refresh_requests(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM topic_refresh_requests ORDER BY requested_at DESC LIMIT ?;",
                (max(1, int(limit)),),
            ).fetchall()
            return [self._decode_refresh_row(r) for r in rows]

    # --- Water 4.0 Evolution: Platform Accounts (Encrypted Credentials Vault) ---

    @staticmethod
    def _decode_account_row(row: sqlite3.Row, *, include_secrets: bool = False) -> dict[str, Any]:
        d = dict(row)
        d["scopes"] = json.loads(d.pop("scopes_json", "[]") or "[]")
        d["capabilities"] = json.loads(d.pop("capabilities_json", "{}") or "{}")
        has_creds = bool(d.get("encrypted_credentials"))
        d["has_credentials"] = has_creds
        if not include_secrets:
            d.pop("encrypted_credentials", None)
        return d

    def list_platform_accounts(self, *, include_secrets: bool = False) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute("SELECT * FROM platform_accounts ORDER BY platform ASC;").fetchall()
            return [self._decode_account_row(r, include_secrets=include_secrets) for r in rows]

    def get_platform_account(self, platform: str, *, include_secrets: bool = False) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM platform_accounts WHERE platform = ?;",
                (platform.lower().strip(),),
            ).fetchone()
            return self._decode_account_row(row, include_secrets=include_secrets) if row else None

    def upsert_platform_account(
        self,
        platform: str,
        *,
        display_name: str | None = None,
        account_id: str | None = None,
        account_handle: str | None = None,
        account_type: str | None = None,
        connection_status: str = "CONNECTED",
        scopes: list[str] | None = None,
        token_expires_at: str | None = None,
        encrypted_credentials: str | None = None,
        capabilities: dict[str, Any] | None = None,
        policy_notes: str | None = None,
        last_checked_at: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        plat = platform.lower().strip()
        existing = self.get_platform_account(plat, include_secrets=True)
        disp = display_name or (existing.get("display_name") if existing else plat)
        enc = encrypted_credentials if encrypted_credentials is not None else (
            existing.get("encrypted_credentials") if existing else None
        )
        conn_at = (existing.get("connected_at") if existing else None) or (now if connection_status == "CONNECTED" else None)
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO platform_accounts "
                "(platform, display_name, account_id, account_handle, account_type, connection_status, "
                "scopes_json, token_expires_at, encrypted_credentials, capabilities_json, policy_notes, "
                "last_checked_at, connected_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(platform) DO UPDATE SET "
                "display_name=excluded.display_name, account_id=excluded.account_id, "
                "account_handle=excluded.account_handle, account_type=excluded.account_type, "
                "connection_status=excluded.connection_status, scopes_json=excluded.scopes_json, "
                "token_expires_at=excluded.token_expires_at, encrypted_credentials=excluded.encrypted_credentials, "
                "capabilities_json=excluded.capabilities_json, policy_notes=excluded.policy_notes, "
                "last_checked_at=excluded.last_checked_at, connected_at=excluded.connected_at, updated_at=excluded.updated_at;",
                (
                    plat, disp, account_id, account_handle, account_type, connection_status.upper(),
                    json.dumps(scopes if scopes is not None else (existing.get("scopes") if existing else [])),
                    token_expires_at, enc,
                    json.dumps(capabilities if capabilities is not None else (existing.get("capabilities") if existing else {})),
                    policy_notes, last_checked_at or now, conn_at, now,
                ),
            )
        return self.get_platform_account(plat, include_secrets=False)  # type: ignore[return-value]

    def disconnect_platform_account(self, platform: str) -> dict[str, Any]:
        now = utc_now()
        plat = platform.lower().strip()
        with self.transaction() as conn:
            conn.execute(
                "UPDATE platform_accounts SET account_id = NULL, account_handle = NULL, account_type = NULL, "
                "connection_status = 'DISCONNECTED', scopes_json = '[]', token_expires_at = NULL, "
                "encrypted_credentials = NULL, last_checked_at = ?, connected_at = NULL, updated_at = ? "
                "WHERE platform = ?;",
                (now, now, plat),
            )
        return self.get_platform_account(plat, include_secrets=False) or {"platform": plat, "connection_status": "DISCONNECTED"}

    # --- Water 4.0 Evolution: Publication Queue, Scheduling & Attempts ---

    @staticmethod
    def _decode_pub_job_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["hashtags"] = json.loads(d.pop("hashtags_json", "[]") or "[]")
        d["platform_options"] = json.loads(d.pop("platform_options_json", "{}") or "{}")
        d["manual_instructions"] = json.loads(d.pop("manual_instructions_json", "{}") or "{}")
        d["cost_acknowledged"] = bool(d.get("cost_acknowledged"))
        return d

    def create_publication_job(self, record: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO publication_jobs "
                "(pub_job_id, job_id, episode_id, platform, idempotency_key, status, mode, human_approved_by, "
                "approval_id, scheduled_for_utc, scheduled_for_local, local_timezone, title, caption, description, "
                "hashtags_json, visibility, platform_options_json, export_file_path, export_profile, "
                "external_post_id, external_post_url, error_message, manual_instructions_json, cost_acknowledged, "
                "published_at, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (
                    str(record["pub_job_id"]),
                    str(record["job_id"]),
                    record.get("episode_id"),
                    str(record["platform"]).lower(),
                    str(record["idempotency_key"]),
                    str(record.get("status") or "AWAITING_REVIEW").upper(),
                    str(record.get("mode") or "NOW").upper(),
                    record.get("human_approved_by"),
                    record.get("approval_id"),
                    record.get("scheduled_for_utc"),
                    record.get("scheduled_for_local"),
                    record.get("local_timezone"),
                    record.get("title"),
                    record.get("caption"),
                    record.get("description"),
                    json.dumps(record.get("hashtags") or []),
                    str(record["visibility"]) if record.get("visibility") is not None else "",
                    json.dumps(record.get("platform_options") or {}),
                    record.get("export_file_path"),
                    record.get("export_profile"),
                    record.get("external_post_id"),
                    record.get("external_post_url"),
                    record.get("error_message"),
                    json.dumps(record.get("manual_instructions") or {}),
                    1 if record.get("cost_acknowledged") else 0,
                    record.get("published_at"),
                    now,
                    now,
                ),
            )
        return self.get_publication_job(str(record["pub_job_id"]))  # type: ignore[return-value]

    def get_publication_job(self, pub_job_id: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM publication_jobs WHERE pub_job_id = ?;", (pub_job_id,)).fetchone()
            return self._decode_pub_job_row(row) if row else None

    def get_publication_job_by_idempotency(self, idempotency_key: str) -> dict[str, Any] | None:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM publication_jobs WHERE idempotency_key = ?;",
                (idempotency_key,),
            ).fetchone()
            return self._decode_pub_job_row(row) if row else None

    def list_publication_jobs(
        self,
        *,
        job_id: str | None = None,
        platform: str | None = None,
        status: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if job_id:
            clauses.append("job_id = ?")
            params.append(job_id)
        if platform:
            clauses.append("platform = ?")
            params.append(platform.lower())
        if status:
            clauses.append("status = ?")
            params.append(status.upper())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        with self.transaction() as conn:
            rows = conn.execute(
                f"SELECT * FROM publication_jobs {where} ORDER BY created_at DESC LIMIT ?;",
                params,
            ).fetchall()
            return [self._decode_pub_job_row(r) for r in rows]

    def list_due_scheduled_publications(self, now_utc_iso: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM publication_jobs WHERE status = 'SCHEDULED' AND scheduled_for_utc IS NOT NULL "
                "AND scheduled_for_utc <= ? ORDER BY scheduled_for_utc ASC;",
                (now_utc_iso,),
            ).fetchall()
            return [self._decode_pub_job_row(r) for r in rows]

    def update_publication_job(self, pub_job_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "status", "mode", "scheduled_for_utc", "scheduled_for_local", "local_timezone",
            "title", "caption", "description", "visibility", "export_file_path", "export_profile",
            "external_post_id", "external_post_url", "error_message", "published_at", "cost_acknowledged",
        }
        sets: list[str] = []
        params: list[Any] = []
        for k, v in fields.items():
            if k == "hashtags":
                sets.append("hashtags_json = ?")
                params.append(json.dumps(v or []))
            elif k == "platform_options":
                sets.append("platform_options_json = ?")
                params.append(json.dumps(v or {}))
            elif k == "manual_instructions":
                sets.append("manual_instructions_json = ?")
                params.append(json.dumps(v or {}))
            elif k in allowed:
                sets.append(f"{k} = ?")
                if k == "cost_acknowledged":
                    params.append(1 if v else 0)
                elif k == "status" and v is not None:
                    params.append(str(v).upper())
                else:
                    params.append(v)
        if not sets:
            return self.get_publication_job(pub_job_id)
        sets.append("updated_at = ?")
        params.append(utc_now())
        params.append(pub_job_id)
        with self.transaction() as conn:
            conn.execute(f"UPDATE publication_jobs SET {', '.join(sets)} WHERE pub_job_id = ?;", params)
        return self.get_publication_job(pub_job_id)

    def record_publication_attempt(
        self,
        pub_job_id: str,
        *,
        status: str,
        http_status: int | None = None,
        response_summary: str | None = None,
        error_message: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self.transaction() as conn:
            prev = conn.execute(
                "SELECT COALESCE(MAX(attempt_number), 0) FROM publication_attempts WHERE pub_job_id = ?;",
                (pub_job_id,),
            ).fetchone()[0]
            attempt_no = int(prev) + 1
            cur = conn.execute(
                "INSERT INTO publication_attempts (pub_job_id, attempt_number, status, http_status, response_summary, error_message, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?);",
                (pub_job_id, attempt_no, status.upper(), http_status, response_summary, error_message, now),
            )
            return {
                "id": int(cur.lastrowid),
                "pub_job_id": pub_job_id,
                "attempt_number": attempt_no,
                "status": status.upper(),
                "http_status": http_status,
                "response_summary": response_summary,
                "error_message": error_message,
                "created_at": now,
            }

    def list_publication_attempts(self, pub_job_id: str) -> list[dict[str, Any]]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM publication_attempts WHERE pub_job_id = ? ORDER BY attempt_number ASC;",
                (pub_job_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Water 4.0 Evolution: Honest Platform Analytics ---

    def record_platform_analytics(self, record: dict[str, Any]) -> int:
        now = utc_now()
        with self.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO platform_analytics "
                "(job_id, pub_job_id, platform, external_post_id, availability_status, views, watch_time_seconds, "
                "average_view_duration, retention_pct, likes, comments, shares, saves, raw_json, notes, collected_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (
                    str(record["job_id"]),
                    record.get("pub_job_id"),
                    str(record["platform"]).lower(),
                    record.get("external_post_id"),
                    str(record.get("availability_status") or "UNAVAILABLE").upper(),
                    record.get("views"),
                    record.get("watch_time_seconds"),
                    record.get("average_view_duration"),
                    record.get("retention_pct"),
                    record.get("likes"),
                    record.get("comments"),
                    record.get("shares"),
                    record.get("saves"),
                    json.dumps(record.get("raw") or {}),
                    record.get("notes"),
                    now,
                ),
            )
            return int(cur.lastrowid)

    def list_platform_analytics(
        self,
        *,
        job_id: str | None = None,
        platform: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if job_id:
            clauses.append("job_id = ?")
            params.append(job_id)
        if platform:
            clauses.append("platform = ?")
            params.append(platform.lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        with self.transaction() as conn:
            rows = conn.execute(
                f"SELECT * FROM platform_analytics {where} ORDER BY collected_at DESC, id DESC LIMIT ?;",
                params,
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["raw"] = json.loads(d.pop("raw_json", "{}") or "{}")
                out.append(d)
            return out
