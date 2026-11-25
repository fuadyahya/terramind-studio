"""Job-admission ownership tests for the Screening Room (production/water/site.py).

Regression target: the old module-global ``threading.Lock`` was acquired on the
HTTP request thread and released by the spawned job thread. A failure between
acquire and thread start leaked it permanently, and a repeated release raised
``RuntimeError: release unlocked lock``.

All failures are injected with mocks; the real database is never touched.
"""
from __future__ import annotations

import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from production.water import site

ROOT = Path(__file__).resolve().parents[1]


class FakePipeline:
    """Stands in for ScreeningRoomPipeline; run() blocks until released."""

    gate = threading.Event()
    fail_init: Exception | None = None

    def __init__(self, *args, **kwargs):
        if FakePipeline.fail_init is not None:
            raise FakePipeline.fail_init

    def run(self, topic, **kwargs):
        FakePipeline.gate.wait(timeout=10)
        return {"duration_seconds": 70.0, "creative_qa_status": "PASSED",
                "creative_dimensions_passed": 8}


class JobAdmissionUnitTests(unittest.TestCase):
    def test_admit_blocks_second_and_release_frees(self):
        adm = site.JobAdmission()
        t1 = adm.try_admit()
        self.assertIsNotNone(t1)
        self.assertTrue(adm.locked())
        self.assertIsNone(adm.try_admit())
        self.assertTrue(adm.release(t1))
        self.assertFalse(adm.locked())
        self.assertIsNotNone(adm.try_admit())

    def test_double_release_is_a_noop_and_never_raises(self):
        adm = site.JobAdmission()
        t1 = adm.try_admit()
        self.assertTrue(adm.release(t1))
        self.assertFalse(adm.release(t1))          # second release: no error
        self.assertFalse(adm.release())            # force release of free slot

    def test_stale_token_cannot_free_a_newer_admission(self):
        adm = site.JobAdmission()
        old = adm.try_admit()
        adm.release(old)
        new = adm.try_admit()
        self.assertFalse(adm.release(old))         # old job's late release
        self.assertTrue(adm.locked())              # new job still protected
        self.assertTrue(adm.release(new))

    def test_exactly_one_of_many_concurrent_admissions_wins(self):
        adm = site.JobAdmission()
        winners, barrier = [], threading.Barrier(24)

        def attempt():
            barrier.wait()
            tok = adm.try_admit()
            if tok is not None:
                winners.append(tok)

        threads = [threading.Thread(target=attempt) for _ in range(24)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(winners), 1)

    def test_release_from_another_thread_with_token_is_safe(self):
        adm = site.JobAdmission()
        tok = adm.try_admit()
        errors = []

        def release_elsewhere():
            try:
                adm.release(tok)
                adm.release(tok)                   # repeated, other thread
            except Exception as exc:               # pragma: no cover
                errors.append(exc)

        t = threading.Thread(target=release_elsewhere)
        t.start()
        t.join()
        self.assertEqual(errors, [])
        self.assertFalse(adm.locked())


class ProduceEndpointAdmissionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.jobs = tmp / "jobs"
        self.jobs.mkdir()
        (tmp / "config").mkdir()
        shutil.copyfile(ROOT / "config" / "settings.json", tmp / "config" / "settings.json")
        FakePipeline.gate = threading.Event()
        FakePipeline.fail_init = None
        self._patches = [
            patch.object(site, "ROOT", tmp),
            patch.object(site, "DELIVERY", tmp / "delivery"),
            patch.object(site, "JOBS", self.jobs),
            patch.object(site, "DB_ENABLED", False),
            patch.object(site, "DB_MANAGER", None),
            patch.object(site, "ScreeningRoomPipeline", FakePipeline),
        ]
        for p in self._patches:
            p.start()
        self._old_cfg = (site.app.config.get("TESTING"), site.app.config.get("PROPAGATE_EXCEPTIONS"))
        site.app.config["TESTING"] = True
        site.app.config["PROPAGATE_EXCEPTIONS"] = False     # behave like production: 500, no raise
        self.client = site.app.test_client()
        site.lock.release()
        site.status = "Ready"
        site.active_job = None
        # capture any exception raised inside job threads
        self.thread_errors = []
        self._old_hook = threading.excepthook
        threading.excepthook = lambda args: self.thread_errors.append(args.exc_value)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        FakePipeline.gate.set()
        self._wait_free()
        threading.excepthook = self._old_hook
        for p in reversed(self._patches):
            p.stop()
        site.app.config["TESTING"], site.app.config["PROPAGATE_EXCEPTIONS"] = self._old_cfg
        site.lock.release()
        self._tmp.cleanup()

    def _wait_free(self, timeout=10.0):
        deadline = time.time() + timeout
        while site.lock.locked() and time.time() < deadline:
            time.sleep(0.02)
        return not site.lock.locked()

    def _post(self, topic="Why do octopuses have three hearts?"):
        return self.client.post("/api/episodes", json={"topic": topic, "demo": True})

    # 1. normal submission -------------------------------------------------
    def test_normal_submission_runs_and_releases(self):
        FakePipeline.gate.set()
        resp = self._post()
        self.assertEqual(resp.status_code, 202)
        body = resp.get_json()
        self.assertEqual(body["status"], "RUNNING")
        self.assertIn("job_id", body)
        self.assertTrue(self._wait_free())
        self.assertIsNone(site.active_job)
        self.assertEqual(site.status, "Verified")
        self.assertEqual(self.thread_errors, [])           # 8. no RuntimeError

    # 2. initialisation exception ------------------------------------------
    def test_initialisation_exception_releases_admission(self):
        FakePipeline.fail_init = RuntimeError("boom during pipeline init")
        resp = self._post()
        self.assertEqual(resp.status_code, 500)
        self.assertFalse(site.lock.locked())
        self.assertIsNone(site.active_job)
        self.assertIn("boom during pipeline init", site.status)  # error not hidden

    # 3. database startup failure ------------------------------------------
    def test_database_start_failure_releases_admission(self):
        def flaky(name, *a, **k):
            if name == "start_job":
                raise OSError("database is locked")
        with patch.object(site, "_db_call", side_effect=flaky):
            resp = self._post()
        self.assertEqual(resp.status_code, 500)
        self.assertFalse(site.lock.locked())
        self.assertIsNone(site.active_job)
        self.assertIn("database is locked", site.status)

    # 4. slug generation failure -------------------------------------------
    def test_slug_failure_releases_admission(self):
        with patch("core.utils.slugify", side_effect=ValueError("bad slug")):
            resp = self._post()
        self.assertEqual(resp.status_code, 500)
        self.assertFalse(site.lock.locked())
        self.assertIn("bad slug", site.status)

    # 5. concurrent request rejection --------------------------------------
    def test_concurrent_request_is_rejected_with_409(self):
        first = self._post("First topic about tides")
        self.assertEqual(first.status_code, 202)
        self.assertTrue(site.lock.locked())
        second = self._post("Second topic about volcanoes")
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.get_json()["active_job"], first.get_json()["job_id"])
        FakePipeline.gate.set()
        self.assertTrue(self._wait_free())

    # 6/7. release after failed init, then success -------------------------
    def test_successful_submission_after_a_failed_submission(self):
        FakePipeline.fail_init = RuntimeError("first attempt fails")
        self.assertEqual(self._post().status_code, 500)
        self.assertFalse(site.lock.locked())
        FakePipeline.fail_init = None
        FakePipeline.gate.set()
        again = self._post("Recovery topic about glaciers")
        self.assertEqual(again.status_code, 202)
        self.assertTrue(self._wait_free())
        self.assertEqual(site.status, "Verified")

    # 8. no double release --------------------------------------------------
    def test_no_double_release_after_job_finishes(self):
        FakePipeline.gate.set()
        self.assertEqual(self._post().status_code, 202)
        self.assertTrue(self._wait_free())
        new_token = site.lock.try_admit()                  # a newer admission
        self.assertIsNotNone(new_token)
        # nothing from the finished job may free the newer admission
        time.sleep(0.1)
        self.assertTrue(site.lock.locked())
        site.lock.release(new_token)
        self.assertEqual(self.thread_errors, [])

    def test_value_error_from_pipeline_returns_400_and_releases(self):
        FakePipeline.fail_init = ValueError("invalid configuration")
        resp = self._post()
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(site.lock.locked())


if __name__ == "__main__":
    unittest.main()
