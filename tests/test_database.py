import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import DatabaseManager, DuplicateEpisodeError
from database.schema import CURRENT_SCHEMA_VERSION
from core.director import _persist_agent_metrics
from types import SimpleNamespace


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_terramind.db"
        self.db = DatabaseManager(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_schema_migration_initialization(self):
        with self.db.transaction() as conn:
            cursor = conn.execute("SELECT version FROM schema_migrations;")
            rows = cursor.fetchall()
            versions = [row[0] for row in rows]
            expected_versions = list(range(1, CURRENT_SCHEMA_VERSION + 1))

            self.assertEqual(versions, expected_versions)
            self.assertEqual(versions[-1], CURRENT_SCHEMA_VERSION)

            # Migration v2 must create audio production tracking.
            cursor = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='audio_productions';"
            )
            self.assertIsNotNone(cursor.fetchone())

            cursor = conn.execute("SELECT COUNT(*) FROM platform_status;")
            self.assertEqual(cursor.fetchone()[0], 3)

    def test_episode_creation_and_duplicate_protection(self):
        ep = self.db.create_episode(
            episode_id="TM001",
            title="Why Are There Different Languages?",
            pillar="history",
            target_date="2026-11-15",
            notes="Initial test episode",
        )
        self.assertEqual(ep["episode_id"], "TM001")
        self.assertEqual(ep["status"], "DRAFT")

        # Duplicate protection must raise DuplicateEpisodeError
        with self.assertRaises(DuplicateEpisodeError):
            self.db.create_episode(
                episode_id="TM001",
                title="Duplicate Attempt",
                pillar="history",
            )

    def test_transaction_rollback(self):
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    "INSERT INTO episodes (episode_id, title, pillar, status, created_at, updated_at) "
                    "VALUES ('TM_FAIL', 'Rollback Test', 'science', 'DRAFT', 'now', 'now');"
                )
                raise ValueError("Intentional error for rollback")
        except ValueError:
            pass

        self.assertIsNone(self.db.get_episode("TM_FAIL"))

    def test_job_lifecycle_and_logging(self):
        self.db.start_job(
            job_id="job_001",
            topic="Test Languages",
            pillar="history",
            run_mode="gemini",
            job_directory="outputs/job_001",
            episode_id="TM001",
        )

        ep = self.db.get_episode("TM001")
        self.assertIsNotNone(ep)
        self.assertEqual(ep["status"], "IN_PRODUCTION")

        self.db.log_agent_execution(
            job_id="job_001",
            agent_id="01",
            agent_name="Trend Scout",
            provider="gemini",
            model="gemini-3.8-flash",
            latency_ms=450.0,
            input_tokens=150,
            output_tokens=80,
            status="SUCCESS",
        )

        self.db.complete_job(
            job_id="job_001",
            quality_status="APPROVED_FOR_HUMAN_REVIEW",
            quality_score=92,
            word_count=120,
            duration_seconds=12.5,
        )

        ep = self.db.get_episode("TM001")
        self.assertEqual(ep["status"], "READY_FOR_REVIEW")

        summary = self.db.get_dashboard_summary()
        self.assertEqual(summary["total_episodes"], 1)
        self.assertEqual(summary["total_jobs"], 1)
        self.assertEqual(summary["completed_jobs"], 1)
        self.assertEqual(summary["total_tokens_consumed"], 230)
        self.assertEqual(summary["avg_inference_latency_ms"], 450.0)


    def test_multiple_llm_metrics_are_logged_to_the_correct_agents(self):
        self.db.start_job(
            job_id="job_telemetry",
            topic="Telemetry Test",
            pillar="science",
            run_mode="hybrid",
            job_directory="outputs/job_telemetry",
        )

        metrics = [
            {
                "provider": "ollama",
                "model": "qwen2.5:3b",
                "latency_ms": 100.0,
                "input_tokens": 10,
                "output_tokens": 20,
                "status": "SUCCESS",
            },
            {
                "provider": "ollama",
                "model": "qwen2.5:3b",
                "latency_ms": 200.0,
                "input_tokens": 15,
                "output_tokens": 25,
                "status": "SUCCESS",
            },
        ]

        scriptwriter = SimpleNamespace(
            llm=SimpleNamespace(metrics_history=metrics)
        )

        cursor = _persist_agent_metrics(
            db=self.db,
            job_id="job_telemetry",
            agent_id="04",
            agent_name="Scriptwriter",
            agent_obj=scriptwriter,
            metric_cursor=0,
            demo=False,
            run_mode="hybrid",
            duration_ms=300.0,
        )

        self.assertEqual(cursor, 2)

        metrics.append({
            "provider": "gemini",
            "model": "gemini-test",
            "latency_ms": 300.0,
            "input_tokens": 30,
            "output_tokens": 40,
            "status": "SUCCESS",
        })

        researcher = SimpleNamespace(
            llm=SimpleNamespace(metrics_history=metrics)
        )

        cursor = _persist_agent_metrics(
            db=self.db,
            job_id="job_telemetry",
            agent_id="02",
            agent_name="Researcher",
            agent_obj=researcher,
            metric_cursor=cursor,
            demo=False,
            run_mode="hybrid",
            duration_ms=300.0,
        )

        self.assertEqual(cursor, 3)

        with self.db.transaction() as conn:
            executions = conn.execute(
                "SELECT agent_id, agent_name, provider, model, latency_ms, "
                "input_tokens, output_tokens FROM agent_executions "
                "WHERE job_id = ? ORDER BY id;",
                ("job_telemetry",),
            ).fetchall()

            usage = conn.execute(
                "SELECT agent_name, prompt_tokens, completion_tokens, "
                "total_tokens, latency_ms FROM model_usage "
                "WHERE job_id = ? ORDER BY id;",
                ("job_telemetry",),
            ).fetchall()

        self.assertEqual(len(executions), 3)
        self.assertEqual(len(usage), 3)

        self.assertEqual(
            [(row["agent_id"], row["agent_name"]) for row in executions],
            [
                ("04", "Scriptwriter"),
                ("04", "Scriptwriter"),
                ("02", "Researcher"),
            ],
        )

        self.assertEqual(
            [(row["input_tokens"], row["output_tokens"]) for row in executions],
            [(10, 20), (15, 25), (30, 40)],
        )

        self.assertEqual(
            [row["latency_ms"] for row in executions],
            [100.0, 200.0, 300.0],
        )

        self.assertEqual(
            [row["total_tokens"] for row in usage],
            [30, 40, 70],
        )

    def test_publishing_drafts_creation(self):
        self.db.create_episode("TM001", "Why Languages?", "history")
        self.db.start_job("job_002", "Languages", "history", "demo", "outputs/job_002", episode_id="TM001")
        self.db.create_publishing_drafts("job_002", "TM001", "Why Languages?", "Caption text")
        records = self.db.get_publishing_records("job_002")
        self.assertEqual(len(records), 3)
        platforms = {r["platform"] for r in records}
        self.assertEqual(platforms, {"youtube_shorts", "x", "facebook_reels"})
        for r in records:
            self.assertEqual(r["status"], "DRAFT")

    def test_online_backup(self):
        self.db.create_episode("TM002", "Backup Test", "space")
        backup_path = Path(self.temp_dir.name) / "backup.db"
        created = self.db.backup(backup_path)
        self.assertTrue(created.exists())

        backup_db = DatabaseManager(backup_path)
        ep = backup_db.get_episode("TM002")
        self.assertIsNotNone(ep)
        self.assertEqual(ep["title"], "Backup Test")


if __name__ == "__main__":
    unittest.main()
