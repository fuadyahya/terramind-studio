"""Regression: a `<job_id>_repaired` copy must not make the ledger oscillate.

Real incident: `delivery/jobs/<id>_repaired/status.json` still claimed the
original `job_id`. One sync wrote the canonical folder's COMPLETED values and
then overwrote them with the copy's FAILED values, so `--check` always found
mismatches (FAILED -> COMPLETED -> FAILED) and startup never converged.
"""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import sync_jobs_ledger as ledger  # noqa: E402
from test_ledger_sync import LedgerSyncTests, _approval, _write_job  # noqa: E402

JOB = "20261126T012249Z_how-do-ocean-currents-control-global-weather"
FIELDS = ("status", "pillar", "run_mode", "quality_status", "error_message",
          "creative_qa_status", "creative_dimensions_passed", "approval_status")


def _write_alias_copy(jobs: Path, claimed: str, suffix: str = "_repaired",
                      message: str = "creative validation failed 7/8") -> Path:
    folder = _write_job(jobs, claimed + suffix, topic="Ocean Currents",
                        pillar="science", disk_status="FAILED",
                        creative="FAILED", dimensions=7, error_message=message)
    status = json.loads((folder / "status.json").read_text())
    status["job_id"] = claimed
    status["mode"] = {"llm": "hybrid/gemini -> gemini [auto-failover]"}
    (folder / "status.json").write_text(json.dumps(status))
    report = json.loads((folder / "production_report.json").read_text())
    report["job_id"] = claimed
    (folder / "production_report.json").write_text(json.dumps(report))
    return folder


class AliasIdempotencyTests(LedgerSyncTests):
    """Inherits the fixtures of the existing ledger suite; adds alias cases."""

    def _sync(self):
        return self._run(["--db", str(self.db), "--jobs", str(self.jobs)])

    def _check(self):
        return self._run(["--db", str(self.db), "--jobs", str(self.jobs), "--check"])

    def _snapshot(self):
        return {jid: {k: row[k] for k in FIELDS} for jid, row in self._rows().items()}

    def setUp(self):
        super().setUp()
        _write_job(self.jobs, JOB, topic="Ocean Currents", pillar="science")
        _write_alias_copy(self.jobs, JOB)

    def test_three_consecutive_syncs_have_zero_mismatches_and_no_oscillation(self):
        snapshots = []
        for _ in range(3):
            code, out = self._sync()
            self.assertEqual(code, 0, out)
            self.assertIn("MIRROR CONSISTENT", out)
            self.assertNotIn("[mismatch]", out)
            code, out = self._check()
            self.assertEqual(code, 0, out)
            snapshots.append(self._snapshot())
        self.assertEqual(snapshots[0], snapshots[1])
        self.assertEqual(snapshots[1], snapshots[2])
        # 2nd and 3rd runs write nothing at all
        self.assertIn("0 mirrored", self._sync()[1])

    def test_canonical_folder_is_authoritative_and_alias_is_reported(self):
        code, out = self._sync()
        self.assertEqual(code, 0, out)
        row = self._rows()[JOB]
        self.assertEqual(row["status"], "COMPLETED")
        self.assertEqual(row["creative_qa_status"], "PASSED")
        self.assertIsNone(row["error_message"])
        self.assertEqual(sorted(self._rows()), [JOB])   # no row invented for the copy
        self.assertIn(f"[alias] {JOB}_repaired", out)
        self.assertIn("creative validation failed 7/8", out)  # history stays visible
        self.assertTrue((self.jobs / f"{JOB}_repaired" / "status.json").is_file())

    def test_folder_order_does_not_change_the_result(self):
        # an alias whose name sorts *before* the canonical folder must not win
        early = _write_alias_copy(self.jobs, JOB, suffix="")   # canonical-named
        early.rename(self.jobs / "20261126T000000Z_aaa-copy")
        _write_job(self.jobs, JOB, topic="Ocean Currents", pillar="science")
        for _ in range(3):
            code, out = self._sync()
            self.assertEqual(code, 0, out)
        self.assertEqual(self._rows()[JOB]["status"], "COMPLETED")
        self.assertIn("[alias] 20261126T000000Z_aaa-copy", out)
        self.assertEqual(self._check()[0], 0)

    def test_qa_failure_remains_visible_without_a_canonical_success(self):
        failed = "20261127T000000Z_failed-qa-job"
        _write_job(self.jobs, failed, disk_status="FAILED", creative="FAILED",
                   dimensions=7, error_message="SEMANTIC_QA_FAILED: 5 defects")
        for _ in range(3):
            self.assertEqual(self._sync()[0], 0)
        row = self._rows()[failed]
        self.assertEqual(row["status"], "FAILED")
        self.assertEqual(row["creative_qa_status"], "FAILED")
        self.assertIsNone(row["quality_status"])
        self.assertIn("SEMANTIC_QA_FAILED", row["error_message"])

    def test_completion_never_fabricates_human_approval(self):
        for _ in range(3):
            self.assertEqual(self._sync()[0], 0)
        row = self._rows()[JOB]
        self.assertEqual(row["status"], "COMPLETED")
        self.assertEqual(row["approval_status"], "PENDING_HUMAN_REVIEW")
        manager = self._manager()
        with manager.transaction() as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM approvals").fetchone()[0], 0)

    def test_real_approvals_still_mirror_once(self):
        _write_job(self.jobs, JOB, topic="Ocean Currents", pillar="science",
                   approvals=[_approval("creative_review", "APPROVED")])
        for _ in range(3):
            self.assertEqual(self._sync()[0], 0)
        manager = self._manager()
        with manager.transaction() as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM approvals").fetchone()[0], 1)


# do not re-run the inherited base-suite tests twice
for _name in [n for n in dir(LedgerSyncTests) if n.startswith("test_")]:
    if _name not in AliasIdempotencyTests.__dict__:
        setattr(AliasIdempotencyTests, _name, None)


if __name__ == "__main__":
    unittest.main()
