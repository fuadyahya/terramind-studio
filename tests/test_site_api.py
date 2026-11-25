"""Screening-room website API tests (Flask test client, no server needed).

Covers: preserved fixture endpoints, provider flags without secrets, dynamic
episode start/validation, restart-safe status reads, artifact whitelist and
path-traversal rejection, single-job lock (409), and MP4 preview routes.
"""
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from production.water import site  # noqa: E402


def _write_status(job_dir: Path, status: str = "VERIFIED", topic: str = "T",
                  artifacts: dict | None = None):
    job_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "job_id": job_dir.name,
        "topic": topic,
        "status": status,
        "current_stage": None,
        "mode": {"llm": "demo-builtin-agents (no LLM calls)", "tts": "file",
                 "takes_dir": None},
        "stages": [{"key": key, "label": label,
                    "state": "PASSED" if status == "VERIFIED" else "PENDING",
                    "detail": "", "started_at": None, "ended_at": None,
                    "seconds": None}
                   for key, label in site.STAGE_PLAN],
        "error": None if status == "VERIFIED" else {
            "stage": "takes", "type": "DurationGate", "message": "too short",
            "issues": [], "failed_at": "2026-11-20T00:00:00+00:00"},
        "artifacts": artifacts or {},
        "created_at": "2026-11-20T00:00:00+00:00",
        "updated_at": "2026-11-20T00:00:00+00:00",
    }
    (job_dir / "status.json").write_text(json.dumps(data), encoding="utf-8")
    return data


class SiteApiTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.delivery = tmp / "delivery"
        self.jobs = self.delivery / "jobs"
        self.jobs.mkdir(parents=True)
        self._patches = [
            patch.object(site, "DELIVERY", self.delivery),
            patch.object(site, "JOBS", self.jobs),
            # Never write test jobs into the repository's real database: the
            # filesystem is authoritative and the DB ledger is exercised
            # separately against a temporary database.
            patch.object(site, "DB_ENABLED", False),
            patch.object(site, "DB_MANAGER", None),
        ]
        for p in self._patches:
            p.start()
        site.app.config["TESTING"] = True
        self.client = site.app.test_client()
        # ensure the encoder lock starts free
        if site.lock.locked():
            site.lock.release()
        site.status = "Ready"
        site.active_job = None

    def tearDown(self):
        for p in self._patches:
            p.stop()
        if site.lock.locked():
            site.lock.release()
        self._tmp.cleanup()

    # ---------------- fixture endpoints (preserved) ----------------

    def test_home_serves_screening_room(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Screening room", resp.data)
        self.assertIn(b"Produce a new episode", resp.data)

    def test_fixture_status_shape(self):
        resp = self.client.get("/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "Ready")
        self.assertFalse(data["preview"])

    def test_fixture_film_404_before_render(self):
        self.assertEqual(self.client.get("/film.mp4").status_code, 404)
        self.assertEqual(self.client.get("/qa.json").status_code, 404)

    def test_fixture_film_served_after_render(self):
        self.delivery.mkdir(parents=True, exist_ok=True)
        (self.delivery / "film.mp4").write_bytes(b"movie")
        resp = self.client.get("/film.mp4")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data, b"movie")

    # ---------------- providers ----------------

    def test_provider_flags_never_leak_the_key(self):
        with patch.dict("os.environ", {"DEPLOY_API_KEY": "SUPER-SECRET-XYZ"},
                        clear=False):
            resp = self.client.get("/api/providers")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["deploy_configured"])
        self.assertEqual(data["deploy_model"], "deepseek-ai/deepseek-v4.1-flash-1017")
        self.assertNotIn("SUPER-SECRET-XYZ", resp.get_data(as_text=True))
        self.assertEqual(len(data["stage_plan"]), len(site.STAGE_PLAN))

    # ---------------- dynamic episode validation ----------------

    def test_produce_requires_topic(self):
        resp = self.client.post("/api/episodes", json={})
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/episodes", json={"topic": "   "})
        self.assertEqual(resp.status_code, 400)

    def test_produce_rejects_unknown_backend(self):
        resp = self.client.post("/api/episodes",
                                json={"topic": "x", "voice_backend": "cloud"})
        self.assertEqual(resp.status_code, 400)

    def test_produce_rejects_overlapping_jobs_with_409(self):
        site.lock.acquire()
        try:
            resp = self.client.post("/api/episodes", json={"topic": "x"})
            self.assertEqual(resp.status_code, 409)
        finally:
            site.lock.release()

    def test_produce_rejects_invalid_pipeline_config(self):
        # a production request only reaches the pipeline constructor once the
        # dependency pre-flight is satisfied (see test_production_readiness.py)
        from core.production_readiness import ReadinessReport
        ready = ReadinessReport(mode="production", ready=True, requirements=(),
                                checked_at="2026-11-21T08:00:00+00:00",
                                network_checked=False, configuration={})
        with patch.object(site, "check_readiness", return_value=ready), \
             patch.object(site, "ScreeningRoomPipeline",
                          side_effect=ValueError("bad backend")):
            resp = self.client.post("/api/episodes", json={"topic": "x"})
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(site.lock.locked())  # lock released on config error

    # ---------------- dynamic episode lifecycle ----------------

    def _fake_pipeline(self, outcome: str = "VERIFIED"):
        class FakePipeline:
            def __init__(self, root, settings, **kwargs):
                self.kwargs = kwargs

            def run(self, topic, pillar=None, job_id=None):
                job_dir = self.kwargs["jobs_root"] / job_id
                if outcome == "FAILED":
                    from production.water.pipeline import ProductionError
                    _write_status(job_dir, "FAILED", topic=topic)
                    raise ProductionError("takes", "Narration too short.",
                                          error_type="DurationGate")
                _write_status(job_dir, "VERIFIED", topic=topic,
                              artifacts={"episode": "episode.json"})
                (job_dir / "film.mp4").write_bytes(b"dynamic-master")
                (job_dir / "episode.json").write_text(json.dumps({"ok": True}))
                return {"job_id": job_id, "status": "VERIFIED"}

        return FakePipeline

    def test_full_dynamic_flow(self):
        with patch.object(site, "ScreeningRoomPipeline",
                          self._fake_pipeline("VERIFIED")):
            resp = self.client.post("/api/episodes",
                                    json={"topic": "Why is the night sky dark?",
                                          "demo": True, "voice_backend": "file",
                                          "takes_dir": "/tmp/takes"})
            self.assertEqual(resp.status_code, 202)
            job_id = resp.get_json()["job_id"]
            self.assertIn("why-is-the-night-sky-dark", job_id)

            # wait for the worker thread to finish
            deadline = time.time() + 5
            while site.lock.locked() and time.time() < deadline:
                time.sleep(0.02)

            status_resp = self.client.get(f"/api/episodes/{job_id}")
            self.assertEqual(status_resp.status_code, 200)
            data = status_resp.get_json()
            self.assertEqual(data["status"], "VERIFIED")
            self.assertTrue(data["film_preview"])
            self.assertEqual(len(data["stages"]), len(site.STAGE_PLAN))

            listing = self.client.get("/api/episodes").get_json()["jobs"]
            self.assertEqual(len(listing), 1)
            self.assertEqual(listing[0]["job_id"], job_id)

            film = self.client.get(f"/api/episodes/{job_id}/film.mp4")
            self.assertEqual(film.status_code, 200)
            self.assertEqual(film.data, b"dynamic-master")

            artifact = self.client.get(f"/api/episodes/{job_id}/artifact/episode")
            self.assertEqual(artifact.status_code, 200)
            self.assertEqual(artifact.get_json(), {"ok": True})

            missing = self.client.get(f"/api/episodes/{job_id}/artifact/nope")
            self.assertEqual(missing.status_code, 404)

    def test_failed_job_reports_useful_error(self):
        with patch.object(site, "ScreeningRoomPipeline",
                          self._fake_pipeline("FAILED")):
            resp = self.client.post("/api/episodes",
                                    json={"topic": "Too short topic",
                                          "demo": True, "voice_backend": "file",
                                          "takes_dir": "/tmp/empty"})
            job_id = resp.get_json()["job_id"]
            deadline = time.time() + 5
            while site.lock.locked() and time.time() < deadline:
                time.sleep(0.02)
            data = self.client.get(f"/api/episodes/{job_id}").get_json()
            self.assertEqual(data["status"], "FAILED")
            self.assertEqual(data["error"]["stage"], "takes")
            self.assertEqual(data["error"]["type"], "DurationGate")
            self.assertFalse(data["film_preview"])
            self.assertEqual(
                self.client.get(f"/api/episodes/{job_id}/film.mp4").status_code, 404)

    # ---------------- traversal / unknown ids ----------------

    def test_unknown_job_404s(self):
        self.assertEqual(self.client.get("/api/episodes/nope").status_code, 404)
        self.assertEqual(
            self.client.get("/api/episodes/nope/film.mp4").status_code, 404)

    def test_job_id_traversal_rejected(self):
        for bad in ("..", "../delivery", "a/../b", "%2e%2e"):
            resp = self.client.get(f"/api/episodes/{bad}")
            self.assertIn(resp.status_code, (400, 404), msg=bad)

    def test_artifact_path_escape_rejected(self):
        job_dir = self.jobs / "job_escape"
        data = _write_status(job_dir, artifacts={"secret": "../../qa.json"})
        resp = self.client.get("/api/episodes/job_escape/artifact/secret")
        self.assertEqual(resp.status_code, 400)

    def test_listing_skips_corrupt_status(self):
        bad = self.jobs / "corrupt"
        bad.mkdir()
        (bad / "status.json").write_text("{not json")
        _write_status(self.jobs / "good")
        jobs = self.client.get("/api/episodes").get_json()["jobs"]
        self.assertEqual([j["job_id"] for j in jobs], ["good"])


if __name__ == "__main__":
    unittest.main()
