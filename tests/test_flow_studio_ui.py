"""Flask route & upload/export tests for Cinematic Flow Studio UI (/flow-studio)."""
from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from flask import Flask

from production.water.flow_studio_ui import create_flow_blueprint


class TestFlowStudioUI(unittest.TestCase):
    def test_routes_list_export_upload_and_detail(self):
        with tempfile.TemporaryDirectory() as tmp:
            jobs_root = Path(tmp) / "jobs"
            jdir = jobs_root / "episode_test_01"
            jdir.mkdir(parents=True)
            episode = {
                "topic": "Test Sengoku History",
                "scenes": [
                    {"scene_number": 1, "duration_seconds": 3.0, "narration_segment": "Hello world.", "visual_description": "Castle courtyard."},
                ],
            }
            (jdir / "episode.json").write_text(json.dumps(episode), encoding="utf-8")

            app = Flask(__name__)
            app.register_blueprint(create_flow_blueprint(jobs_root))
            client = app.test_client()

            # 1. HTML page loads cleanly
            r_html = client.get("/flow-studio")
            self.assertEqual(r_html.status_code, 200)
            self.assertIn(b"Cinematic Flow Studio", r_html.data)

            # 2. List jobs
            r_list = client.get("/api/flow/jobs")
            self.assertEqual(r_list.status_code, 200)
            jobs = r_list.get_json()["jobs"]
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["job_id"], "episode_test_01")

            # 3. Export Flow Kit via API
            r_exp = client.post("/api/flow/jobs/episode_test_01/export", json={"style": "viral_history_25d"})
            self.assertEqual(r_exp.status_code, 200)
            self.assertEqual(r_exp.get_json()["status"], "FLOW_KIT_EXPORTED")

            # 4. Upload a real tiny MP4 clip
            clip_tmp = Path(tmp) / "tiny.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=360x640:r=24:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip_tmp)],
                check=True,
                capture_output=True,
            )
            r_up = client.post(
                "/api/flow/jobs/episode_test_01/upload-clip",
                data={"files": (io.BytesIO(clip_tmp.read_bytes()), "scene_01.mp4")},
                content_type="multipart/form-data",
            )
            self.assertEqual(r_up.status_code, 200)
            up_json = r_up.get_json()
            self.assertIn("scene_01.mp4", up_json["saved"])
            self.assertTrue(up_json["clips_status"]["complete"])

            # 5. Detail endpoint returns Bible + Prompts + Complete status
            r_det = client.get("/api/flow/jobs/episode_test_01")
            self.assertEqual(r_det.status_code, 200)
            det = r_det.get_json()
            self.assertTrue(det["summary"]["clips_complete"])
            self.assertEqual(det["flow_prompts"]["clip_count"], 1)


if __name__ == "__main__":
    unittest.main()
