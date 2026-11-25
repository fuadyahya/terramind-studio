"""`scripts/sync_jobs_ledger.py` — the SQLite mirror must match the disk.

The job directory is authoritative; the database is a mirror. Jobs produced
before the creative-gate columns existed (or while the database was down) leave
the mirror disagreeing with the website, and the repair tool must fix that from
real artifacts only — never by guessing a status, and never twice.
"""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from database.manager import DatabaseManager  # noqa: E402
import sync_jobs_ledger as ledger  # noqa: E402


def _write_job(jobs: Path, job_id: str, *, topic: str = "Why Do We Dream?",
               pillar: str = "psychology", disk_status: str = "VERIFIED",
               creative: str = "PASSED", dimensions: int = 8,
               approvals: list[dict] | None = None,
               duration: float = 102.25,
               created_at: str = "2026-11-21T06:00:00+00:00",
               finished_at: str = "2026-11-21T06:05:00+00:00",
               error_message: str | None = None,
               write_status: bool = True, write_pillar: bool = True) -> Path:
    """A job directory shaped like a real production run."""
    folder = jobs / job_id
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    if write_status:
        (folder / "status.json").write_text(json.dumps({
            "job_id": job_id,
            "topic": topic,
            "status": disk_status,
            "current_stage": None,
            "mode": {"llm": "demo-builtin-agents (no LLM calls)", "tts": "file",
                     "takes_dir": "delivery/fixture_takes"},
            "stages": [],
            "error": ({"stage": "qa_creative", "type": "CREATIVE_QA_FAILED",
                       "message": error_message} if error_message else None),
            "artifacts": {"film": "film.mp4"},
            "created_at": created_at,
            "updated_at": finished_at,
        }), encoding="utf-8")
    report = {
        "job_id": job_id, "topic": topic, "status": disk_status,
        "duration_seconds": duration, "finished_at": finished_at,
        "creative_qa_status": creative,
        "creative_dimensions_passed": dimensions,
    }
    if write_pillar:
        report["pillar"] = pillar
    (folder / "production_report.json").write_text(json.dumps(report),
                                                   encoding="utf-8")
    (folder / "creative_qa.json").write_text(json.dumps({
        "job_id": job_id, "topic": topic, "standard": "TerraMind V2.1",
        "status": creative, "dimensions_passed": dimensions,
        "dimensions_total": 8, "llm_used": False, "frames_sampled": 18,
        "mandatory_failures": [] if creative == "PASSED" else ["art_direction"],
    }), encoding="utf-8")
    if approvals is not None:
        (folder / "approvals.json").write_text(json.dumps({
            "job_id": job_id, "gates": ["creative_review", "publication"],
            "approvals": approvals,
        }), encoding="utf-8")
    return folder


def _approval(gate, decision, reviewer="Fuady Yahya", notes="Reviewed."):
    return {"gate": gate, "decision": decision, "reviewer": reviewer,
            "notes": notes, "job_status": "VERIFIED",
            "creative_qa_status": "PASSED", "dimensions_passed": 8,
            "dimensions_total": 8, "mandatory_failures": [],
            "film_sha256": "a" * 64,
            "decided_at": "2026-11-21T06:10:00+00:00"}


class LedgerSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ledger-sync-"))
        self.jobs = self.tmp / "jobs"
        self.jobs.mkdir()
        self.db = self.tmp / "terramind.db"
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _manager(self):
        return DatabaseManager(self.db)

    def _run(self, argv):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = ledger.main(argv)
        return code, buffer.getvalue()

    def _rows(self):
        manager = self._manager()
        with manager.transaction() as conn:
            return {row["job_id"]: dict(row) for row in conn.execute(
                "SELECT * FROM production_jobs")}

    # ------------------------------------------------------------------

    def test_check_reports_the_gap_and_repair_closes_it(self):
        _write_job(self.jobs, "20261121T060000Z_why-do-we-dream")
        _write_job(self.jobs, "20261121T070000Z_why-is-the-ocean-salty",
                   topic="Why Is the Ocean Salty?", pillar="science")

        code, out = self._run(["--db", str(self.db), "--jobs", str(self.jobs),
                               "--check"])
        self.assertEqual(code, 1)
        self.assertIn("no production_jobs row", out)
        self.assertEqual(self._rows(), {})

        code, out = self._run(["--db", str(self.db), "--jobs", str(self.jobs)])
        self.assertEqual(code, 0, out)
        self.assertIn("MIRROR CONSISTENT", out)
        rows = self._rows()
        self.assertEqual(sorted(rows), ["20261121T060000Z_why-do-we-dream",
                                        "20261121T070000Z_why-is-the-ocean-salty"])
        dream = rows["20261121T060000Z_why-do-we-dream"]
        self.assertEqual(dream["status"], "COMPLETED")
        self.assertEqual(dream["pillar"], "psychology")
        self.assertEqual(dream["topic"], "Why Do We Dream?")
        self.assertEqual(dream["run_mode"], "demo")
        self.assertEqual(dream["creative_qa_status"], "PASSED")
        self.assertEqual(dream["creative_dimensions_passed"], 8)
        self.assertEqual(dream["approval_status"], "PENDING_HUMAN_REVIEW")
        self.assertEqual(dream["duration_seconds"], 102.25)
        self.assertEqual(dream["created_at"], "2026-11-21T06:00:00+00:00")
        self.assertEqual(dream["completed_at"], "2026-11-21T06:05:00+00:00")
        self.assertEqual(rows["20261121T070000Z_why-is-the-ocean-salty"]["pillar"],
                         "science")

    def test_sync_is_idempotent(self):
        _write_job(self.jobs, "20261121T060000Z_why-do-we-dream",
                   approvals=[_approval("creative_review", "APPROVED")])
        args = ["--db", str(self.db), "--jobs", str(self.jobs)]
        self.assertEqual(self._run(args)[0], 0)
        first = self._rows()

        code, out = self._run(args)
        self.assertEqual(code, 0, out)
        self.assertIn("0 mirrored", out)
        self.assertEqual(self._rows(), first)
        # and the approval row was not duplicated
        manager = self._manager()
        with manager.transaction() as conn:
            count = conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]
        self.assertEqual(count, 1)

    def test_approval_decisions_are_mirrored_with_the_website_vocabulary(self):
        _write_job(self.jobs, "20261121T060000Z_why-do-we-dream", approvals=[
            _approval("creative_review", "APPROVED"),
            _approval("publication", "APPROVED"),
        ])
        _write_job(self.jobs, "20261121T070000Z_held-back", topic="Held Back",
                   approvals=[_approval("creative_review", "APPROVED"),
                              _approval("publication", "REJECTED",
                                        notes="No retrieved sources yet.")])
        _write_job(self.jobs, "20261121T080000Z_rejected-at-creative",
                   topic="Rejected Early", creative="FAILED", dimensions=6,
                   disk_status="FAILED",
                   error_message="TerraMind V2.1 creative validation failed 6/8.",
                   approvals=[_approval("creative_review", "REJECTED",
                                        notes="Abstract panels in five scenes.")])
        _write_job(self.jobs, "20261121T090000Z_blocked-no-decision",
                   topic="Blocked", creative="FAILED", dimensions=6,
                   disk_status="FAILED")

        self.assertEqual(self._run(["--db", str(self.db),
                                    "--jobs", str(self.jobs)])[0], 0)
        rows = self._rows()
        self.assertEqual(rows["20261121T060000Z_why-do-we-dream"]["approval_status"],
                         "PUBLICATION_APPROVED")
        self.assertEqual(rows["20261121T070000Z_held-back"]["approval_status"],
                         "PUBLICATION_REJECTED")
        self.assertEqual(
            rows["20261121T080000Z_rejected-at-creative"]["approval_status"],
            "CREATIVE_REVIEW_REJECTED")
        self.assertEqual(
            rows["20261121T090000Z_blocked-no-decision"]["approval_status"],
            "BLOCKED_CREATIVE_QA_FAILED")
        self.assertEqual(rows["20261121T080000Z_rejected-at-creative"]["status"],
                         "FAILED")
        self.assertIn("creative validation failed",
                      rows["20261121T080000Z_rejected-at-creative"]["error_message"])

        manager = self._manager()
        with manager.transaction() as conn:
            mirrored = [dict(row) for row in conn.execute(
                "SELECT job_id, gate, decision, reviewer, notes, "
                "creative_qa_status, dimensions_passed, evidence_json, "
                "created_at FROM approvals ORDER BY id")]
        self.assertEqual(len(mirrored), 5)
        self.assertEqual([row["gate"] for row in mirrored[:2]],
                         ["creative_review", "publication"])
        self.assertEqual(mirrored[0]["reviewer"], "Fuady Yahya")
        self.assertEqual(mirrored[0]["creative_qa_status"], "PASSED")
        evidence = json.loads(mirrored[0]["evidence_json"])
        self.assertEqual(len(evidence["film_sha256"]), 64)
        self.assertEqual(evidence["decided_at"], "2026-11-21T06:10:00+00:00")
        self.assertEqual(mirrored[0]["created_at"],
                         "2026-11-21T06:10:00+00:00")

    def test_jobs_without_artifacts_are_skipped_not_guessed(self):
        (self.jobs / "20261121T060000Z_no-status").mkdir()
        (self.jobs / "20261121T060000Z_no-status" / "readme.txt").write_text(
            "not a job", encoding="utf-8")
        _write_job(self.jobs, "20261121T070000Z_missing-pillar",
                   write_pillar=False)
        _write_job(self.jobs, "20261121T080000Z_good")

        code, out = self._run(["--db", str(self.db), "--jobs", str(self.jobs)])
        self.assertEqual(code, 0, out)
        self.assertIn("no readable status.json", out)
        self.assertIn("artifacts missing pillar", out)
        self.assertIn("not guessing", out)
        self.assertEqual(sorted(self._rows()), ["20261121T080000Z_good"])

    def test_dry_run_writes_nothing(self):
        _write_job(self.jobs, "20261121T060000Z_why-do-we-dream",
                   approvals=[_approval("creative_review", "APPROVED")])
        code, out = self._run(["--db", str(self.db), "--jobs", str(self.jobs),
                               "--dry-run"])
        self.assertEqual(code, 1)
        self.assertIn("[dry-run]", out)
        self.assertIn("insert production_jobs row", out)
        self.assertIn("mirror approval creative_review/APPROVED", out)
        self.assertEqual(self._rows(), {})

    def test_a_live_run_mode_is_mirrored_from_the_mode_label(self):
        folder = _write_job(self.jobs, "20261121T060000Z_live")
        status = json.loads((folder / "status.json").read_text())
        status["mode"]["llm"] = "hybrid/deploy (no fallback — deploy only)"
        status["mode"]["tts"] = "pocket_tts"
        (folder / "status.json").write_text(json.dumps(status), encoding="utf-8")

        self.assertEqual(self._run(["--db", str(self.db),
                                    "--jobs", str(self.jobs)])[0], 0)
        row = self._rows()["20261121T060000Z_live"]
        self.assertEqual(row["run_mode"],
                         "hybrid/deploy (no fallback — deploy only)")
        self.assertNotIn("demo", row["run_mode"])

    def test_existing_rows_are_corrected_field_by_field(self):
        _write_job(self.jobs, "20261121T060000Z_why-do-we-dream")
        manager = self._manager()
        with manager.transaction() as conn:
            conn.execute(
                "INSERT INTO production_jobs (job_id, topic, pillar, status, "
                "run_mode, job_directory, created_at, approval_status, "
                "creative_qa_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                ("20261121T060000Z_why-do-we-dream", "Why Do We Dream?",
                 "psychology", "COMPLETED", "demo", "delivery/jobs/x",
                 "2026-11-21T06:00:00+00:00", "PENDING_HUMAN_REVIEW",
                 "NOT_RUN"))

        code, out = self._run(["--db", str(self.db), "--jobs", str(self.jobs)])
        self.assertEqual(code, 0, out)
        self.assertIn("creative_qa_status 'NOT_RUN' -> 'PASSED'", out)
        row = self._rows()["20261121T060000Z_why-do-we-dream"]
        self.assertEqual(row["creative_qa_status"], "PASSED")
        self.assertEqual(row["creative_dimensions_passed"], 8)
        # created_at is never rewritten: the original timestamp is the record
        self.assertEqual(row["created_at"], "2026-11-21T06:00:00+00:00")

    def test_a_completed_at_already_in_the_ledger_is_not_rewritten(self):
        """The ledger stamps when the website recorded completion; the report
        stamps when the pipeline finished writing. Both are real, they differ by
        seconds, and a sync must not churn on that."""
        _write_job(self.jobs, "20261121T060000Z_why-do-we-dream")
        manager = self._manager()
        with manager.transaction() as conn:
            conn.execute(
                "INSERT INTO production_jobs (job_id, topic, pillar, status, "
                "run_mode, job_directory, created_at, completed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                ("20261121T060000Z_why-do-we-dream", "Why Do We Dream?",
                 "psychology", "COMPLETED", "demo", "delivery/jobs/x",
                 "2026-11-21T06:00:00+00:00",
                 "2026-11-21T06:05:12.529520+00:00"))

        code, out = self._run(["--db", str(self.db), "--jobs", str(self.jobs)])
        self.assertEqual(code, 0, out)
        self.assertNotIn("completed_at", out)
        self.assertEqual(
            self._rows()["20261121T060000Z_why-do-we-dream"]["completed_at"],
            "2026-11-21T06:05:12.529520+00:00")
        # and the empty one is still filled by the same run
        self.assertEqual(self._run(["--db", str(self.db), "--jobs",
                                    str(self.jobs), "--check"])[0], 0)

    def test_missing_jobs_directory_is_reported(self):
        code, out = self._run(["--db", str(self.db),
                               "--jobs", str(self.tmp / "nope")])
        self.assertEqual(code, 2)
        self.assertIn("No such jobs directory", out)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
