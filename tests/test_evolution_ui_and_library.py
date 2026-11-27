"""Integration tests for Water 4.0 Evolution Flask APIs, Production Library, and UI assets (Part 11.5)."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from database import DatabaseManager
from production.water import site


class TestEvolutionAPIAndLibrary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.jobs = self.root / "jobs"
        self.jobs.mkdir(parents=True, exist_ok=True)
        self.db = DatabaseManager(self.root / "terramind.db")

        self._orig_jobs = site.JOBS
        self._orig_db_enabled = site.DB_ENABLED
        self._orig_db_mgr = site.DB_MANAGER
        self._orig_pub_mgr = site.PUB_MANAGER

        site.JOBS = self.jobs
        site.DB_ENABLED = True
        site.DB_MANAGER = self.db
        site.PUB_MANAGER = None

        self.job_id = "20261123T020000Z_why-do-volcanoes-erupt"
        self._seed_verified_job(self.job_id, "Why Do Volcanoes Erupt?", "science")
        self.client = site.app.test_client()

    def tearDown(self):
        site.JOBS = self._orig_jobs
        site.DB_ENABLED = self._orig_db_enabled
        site.DB_MANAGER = self._orig_db_mgr
        site.PUB_MANAGER = self._orig_pub_mgr
        self.tmp.cleanup()

    def _seed_verified_job(self, job_id: str, topic: str, pillar: str):
        jdir = self.jobs / job_id
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "film.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"MP4DATA" * 40)
        (jdir / "status.json").write_text(json.dumps({
            "job_id": job_id,
            "topic": topic,
            "pillar": pillar,
            "status": "VERIFIED",
            "mode": {"llm": "ollama", "tts": "pocket_tts"},
            "stages": [{"key": "qa", "state": "PASSED"}, {"key": "qa_creative", "state": "PASSED"}],
            "artifacts": {},
        }), encoding="utf-8")
        (jdir / "episode.json").write_text(json.dumps({
            "topic": topic,
            "pillar": pillar,
            "source": "USGS Volcano Hazards Program",
            "scenes": [{"title": "Opening", "narration": "Why do quiet mountains erupt with molten magma?"}],
        }), encoding="utf-8")
        (jdir / "production_report.json").write_text(json.dumps({
            "topic": topic, "pillar": pillar, "duration_seconds": 82.0, "delivery_status": "VERIFIED",
        }), encoding="utf-8")
        (jdir / "qa.json").write_text(json.dumps({"renderer": "water-4.0-cinematic-2d"}), encoding="utf-8")
        (jdir / "creative_qa.json").write_text(json.dumps({
            "status": "PASSED", "dimensions_passed": 8, "dimensions_total": 8, "mandatory_failures": [],
        }), encoding="utf-8")
        (jdir / "visual_uniqueness_audit.json").write_text(json.dumps({
            "audit_status": "PASSED",
            "total_shots": 30,
            "unique_compositions": 30,
            "within_episode_composition_uniqueness": 1.0,
            "scene_repetition_count": 0,
            "regeneration_passes": 1,
            "verified_on_encoded_mp4": True,
        }), encoding="utf-8")
        self.db.start_job(job_id, topic, pillar, "live", str(jdir), job_id)
        self.db.complete_job(job_id, "APPROVED_FOR_HUMAN_REVIEW", 95, 220, 82.0)

    def test_static_evolution_assets_serve_and_js_parses_cleanly(self):
        r_css = self.client.get("/static/studio_evolution.css")
        self.assertEqual(r_css.status_code, 200)
        self.assertIn(b".tm-nav-bar", r_css.data)

        r_js = self.client.get("/static/studio_evolution.js")
        self.assertEqual(r_js.status_code, 200)
        self.assertIn(b"Topic Radar", r_js.data)
        self.assertIn(b"Publishing Manager", r_js.data)

        node = shutil.which("node")
        if node:
            js_path = Path(site.__file__).resolve().parent / "static" / "studio_evolution.js"
            chk = subprocess.run([node, "--check", str(js_path)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, f"JS syntax error: {chk.stderr}")

    def test_legacy_publish_probe_routes_still_404(self):
        for path in (f"/api/episodes/{self.job_id}/publish", f"/api/episodes/{self.job_id}/upload", "/api/publish", "/api/youtube"):
            self.assertEqual(self.client.post(path).status_code, 404, f"Expected 404 on {path}")

    def test_dashboard_library_and_review_expose_uniqueness_and_filters(self):
        dash = self.client.get("/api/evolution/dashboard")
        self.assertEqual(dash.status_code, 200)
        d = dash.get_json()
        self.assertFalse(d["auto_publish_allowed"])
        self.assertEqual(d["counts"]["total_episodes"], 1)
        self.assertEqual(d["counts"]["unique_100pct_episodes"], 1)
        self.assertEqual(d["radar"]["total_active"], 30)

        lib = self.client.get("/api/library/episodes?q=volcano&pillar=science&production_status=VERIFIED")
        self.assertEqual(lib.status_code, 200)
        ld = lib.get_json()
        self.assertEqual(ld["total"], 1)
        self.assertEqual(ld["episodes"][0]["within_episode_composition_uniqueness"], 1.0)
        self.assertEqual(ld["episodes"][0]["scene_repetition_count"], 0)

        lib_miss = self.client.get("/api/library/episodes?pillar=history")
        self.assertEqual(lib_miss.get_json()["total"], 0)

        rev = self.client.get(f"/api/episodes/{self.job_id}/review")
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(rev.get_json()["visual_uniqueness_audit"]["audit_status"], "PASSED")

    def test_topic_radar_endpoints_list_refresh_save_reject(self):
        r1 = self.client.get("/api/radar/suggestions")
        self.assertEqual(r1.status_code, 200)
        d1 = r1.get_json()
        self.assertEqual(d1["total"], 30)
        self.assertEqual(d1["trend_signal_status"], "UNAVAILABLE")
        self.assertFalse(d1["auto_publish_allowed"])

        sid = d1["suggestions"][0]["suggestion_id"]
        rs = self.client.post(f"/api/radar/suggestions/{sid}/status", json={"status": "SAVED"})
        self.assertEqual(rs.status_code, 200)
        self.assertEqual(rs.get_json()["suggestion"]["status"], "SAVED")

        rr = self.client.post("/api/radar/refresh", json={"category": "history"})
        self.assertEqual(rr.status_code, 200)
        self.assertEqual(rr.get_json()["generated_count"], 5)

    def test_distribution_enforces_human_approval_and_supports_manual_schedule_cancel_and_analytics(self):
        # 1. Before approval -> dispatch MUST return 403!
        r_blk = self.client.post("/api/distribution/dispatch", json={
            "job_id": self.job_id,
            "reviewer": "Fuad",
            "mode": "MANUAL",
            "platforms": ["youtube_shorts"],
        })
        self.assertEqual(r_blk.status_code, 403)
        self.assertEqual(r_blk.get_json()["error_type"], "HUMAN_APPROVAL_REQUIRED")

        # 2. Approve creative_review & publication gates via normal Screening Room API
        r_cr = self.client.post(f"/api/episodes/{self.job_id}/approvals", json={
            "gate": "creative_review", "decision": "APPROVED", "reviewer": "Fuad", "notes": "Verified",
        })
        self.assertEqual(r_cr.status_code, 201)
        r_pub = self.client.post(f"/api/episodes/{self.job_id}/approvals", json={
            "gate": "publication", "decision": "APPROVED", "reviewer": "Fuad", "notes": "Ready",
        })
        self.assertEqual(r_pub.status_code, 201)

        # 3. Prepare returns 5 platforms with human_publication_approved = True
        prep = self.client.get(f"/api/distribution/prepare/{self.job_id}")
        self.assertEqual(prep.status_code, 200)
        pd = prep.get_json()
        self.assertTrue(pd["human_publication_approved"])
        self.assertEqual(set(pd["platforms"].keys()), {"youtube_shorts", "tiktok", "facebook_reels", "instagram_reels", "x"})

        # 4. Schedule future local post + cancel it + prepare manual + confirm manually published!
        fut = (datetime.now().astimezone() + timedelta(hours=2)).isoformat()
        r_sch = self.client.post("/api/distribution/dispatch", json={
            "job_id": self.job_id,
            "reviewer": "Fuad",
            "mode": "SCHEDULED",
            "platforms": ["youtube_shorts"],
            "scheduled_for_local": fut,
        })
        self.assertEqual(r_sch.status_code, 200)
        sch_id = r_sch.get_json()["results"]["youtube_shorts"]["pub_job_id"]
        self.assertEqual(r_sch.get_json()["results"]["youtube_shorts"]["status"], "SCHEDULED")

        r_can = self.client.post(f"/api/distribution/jobs/{sch_id}/cancel")
        self.assertEqual(r_can.status_code, 200)
        self.assertEqual(r_can.get_json()["job"]["status"], "CANCELLED")

        r_man = self.client.post("/api/distribution/dispatch", json={
            "job_id": self.job_id,
            "reviewer": "Fuad",
            "mode": "MANUAL",
            "platforms": ["tiktok"],
        })
        self.assertEqual(r_man.status_code, 200)
        tt_id = r_man.get_json()["results"]["tiktok"]["pub_job_id"]
        self.assertEqual(r_man.get_json()["results"]["tiktok"]["status"], "REQUIRES_MANUAL_ACTION")

        r_done = self.client.post(f"/api/distribution/jobs/{tt_id}/manual-complete", json={
            "external_post_url": "https://www.tiktok.com/@terramind/video/999",
            "notes": "Uploaded cleanly",
        })
        self.assertEqual(r_done.status_code, 200)
        self.assertEqual(r_done.get_json()["job"]["status"], "PUBLISHED")

        # 5. Honest analytics reports NOT_CONNECTED with None (never fake 0!)
        r_an = self.client.get("/api/distribution/analytics")
        self.assertEqual(r_an.status_code, 200)
        an = r_an.get_json()
        self.assertEqual(an["platforms"]["tiktok"]["availability_status"], "NOT_CONNECTED")
        self.assertIsNone(an["platforms"]["tiktok"]["total_views"])


if __name__ == "__main__":
    unittest.main()
