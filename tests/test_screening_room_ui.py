"""Screening-room UI tests: run the real page JavaScript in Node.

The review/approval panel is the operator's quality-control surface, and a
JavaScript error there renders a blank panel while every API test still
passes (this is exactly how a `criteria` string was once iterated as a list of
characters). These tests execute the actual <script> block of
production/water/index.html in Node against payloads produced by the real
Flask endpoints, and assert on the HTML the page generates.

Skipped when Node.js is not installed — nothing here is a substitute for the
API contract tests, which always run.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from production.water import site  # noqa: E402

from production.water.creative_qa import CRITERIA  # noqa: E402

try:  # reuse the job fixture builder instead of duplicating ~80 lines
    from test_screening_room_review import _write_demo_job, _write_job, JOB, TOPIC
except ImportError:  # pragma: no cover - pytest puts tests/ on sys.path
    _write_job = _write_demo_job = None
    JOB = "20261121T060000Z_why-do-we-dream"
    TOPIC = "Why Do We Dream?"

NODE = shutil.which("node")
HARNESS = ROOT / "tests" / "ui" / "render_harness.cjs"
PAGE = ROOT / "production" / "water" / "index.html"

DIMENSIONS = ("hook", "continuity", "camera", "depth", "kinetic_typography",
              "narration_synchronization", "informational_motion",
              "art_direction")


@unittest.skipIf(NODE is None, "node is not installed")
@unittest.skipUnless(_write_job is not None,
                     "test_screening_room_review fixtures unavailable")
class ScreeningRoomUiTests(unittest.TestCase):
    """Page-level rendering of review, approval, stages, history and tabs."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.tmp = tmp
        self.jobs = tmp / "delivery" / "jobs"
        self.jobs.mkdir(parents=True)
        self._patches = [
            patch.object(site, "DELIVERY", tmp / "delivery"),
            patch.object(site, "JOBS", self.jobs),
            patch.object(site, "DB_ENABLED", False),
            patch.object(site, "DB_MANAGER", None),
        ]
        for patcher in self._patches:
            patcher.start()
        site.app.config["TESTING"] = True
        self.client = site.app.test_client()

    def tearDown(self):
        for patcher in self._patches:
            patcher.stop()
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # harness plumbing
    # ------------------------------------------------------------------

    def _json(self, url):
        """The payload the browser would get, keeping a non-200 status."""
        resp = self.client.get(url)
        body = resp.get_json()
        if resp.status_code == 200:
            return body
        return {"__http_status": resp.status_code, "body": body}

    def _routes(self, job_id):
        """Payloads exactly as the browser would receive them."""
        return {
            f"api/episodes/{job_id}/review":
                self._json(f"/api/episodes/{job_id}/review"),
            f"api/episodes/{job_id}/creative-qa":
                self._json(f"/api/episodes/{job_id}/creative-qa"),
            f"api/episodes/{job_id}/artifact/production_report":
                self._json(f"/api/episodes/{job_id}/artifact/production_report"),
            f"api/episodes/{job_id}": self._json(f"/api/episodes/{job_id}"),
            "api/episodes": self._json("/api/episodes"),
            "api/providers": self._json("/api/providers"),
            "api/pillars": self._json("/api/pillars"),
            "api/classify": {"topic": TOPIC, "pillar": "psychology",
                             "series_label": "PSYCHOLOGY STUDIES",
                             "footer_domain": "MIND & BEHAVIOUR",
                             "configured_pillars": ["psychology"],
                             "routed_by": "core.director.StudioDirector._infer_pillar"},
            "status": {"status": "Ready", "preview": False},
        }

    def _calls(self, job_id):
        return [
            {"fn": "loadProviders"},
            {"fn": "loadPillars"},
            {"fn": "classifyTopic"},
            {"fn": "renderStages", "argFrom": f"api/episodes/{job_id}"},
            {"fn": "renderReview", "args": [job_id]},
            {"fn": "showArtifact", "args": ["production_report", job_id]},
            {"fn": "showArtifact", "args": ["creative", job_id]},
            {"fn": "loadHistory"},
        ]

    def _run(self, job_id, setup=None, calls=None):
        spec = {
            "html": str(PAGE),
            "setup": {
                "topic": {"value": TOPIC},
                "pillar": {"value": "auto"},
                "backend": {"value": "file"},
                "takesdir": {"value": "delivery/fixture_takes"},
                "demo": {"checked": True},
                **(setup or {}),
            },
            "routes": self._routes(job_id),
            "calls": calls if calls is not None else self._calls(job_id),
        }
        spec_path = self.tmp / "spec.json"
        out_path = self.tmp / "out.json"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        proc = subprocess.run(
            [NODE, str(HARNESS), str(spec_path), str(out_path)],
            capture_output=True, text=True, timeout=120, cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0,
                         f"node harness crashed\n{proc.stdout}\n{proc.stderr}")
        result = json.loads(out_path.read_text(encoding="utf-8"))
        # the page must not throw anywhere, and must not call routes we did
        # not record (an unstubbed route means the page asked for something
        # the API does not serve)
        self.assertEqual(result["errors"], [], f"page errors: {result['errors']}")
        self.assertEqual(result["unstubbed"], [],
                         f"page requested unstubbed routes: {result['unstubbed']}")
        self.assertEqual(result["alerts"], [])
        self.assertGreaterEqual(result["calls_run"], len(self._calls(job_id)) - 1)
        return result["elements"]

    # ------------------------------------------------------------------
    # rendered output
    # ------------------------------------------------------------------

    def test_review_panel_renders_the_passing_gate_with_full_evidence(self):
        _write_demo_job(self.jobs, JOB, status="VERIFIED", creative="PASSED")
        els = self._run(JOB)
        review = els["review"]["innerHTML"]

        # verdict + standard + the deterministic-LLM statement
        self.assertIn("TerraMind V2.1", review)
        self.assertIn("PASSED", review)
        self.assertIn("8/8 dimensions", review)
        self.assertIn("llm_used: false", review)

        # all eight dimensions, each quoting the validator's own criteria
        # sentence intact (a string iterated as a list renders one character
        # per line and silently destroys this panel)
        for dimension in DIMENSIONS:
            self.assertIn(dimension, review)
            self.assertIn(CRITERIA[dimension], review)
        self.assertIn("The opening must establish curiosity immediately "
                      "(question or hook marker)", review)
        self.assertIn("rather than one generic template", review)

        # identity, provenance and both gates are visible to the reviewer
        self.assertIn("PSYCHOLOGY STUDIES", review)
        self.assertIn("MIND &amp; BEHAVIOUR", review)
        self.assertIn("Demo agents", review)
        self.assertIn("pre-generated takes folder", review)
        self.assertIn("live research performed: NO", review)
        self.assertIn("NEEDS_HUMAN_SOURCE_REVIEW", review)
        self.assertIn("creative_review", review)
        self.assertIn("Approve creative review", review)
        self.assertIn("Reject creative review", review)
        self.assertIn("Approve publication", review)
        self.assertIn("auto-publish allowed: NO", review)
        self.assertIn(f"api/episodes/{JOB}/download", review)
        # narration preview: one playable take per scene, real files only
        self.assertIn("<audio", review)
        self.assertEqual(review.count("scene 1"), 1)

    def test_review_panel_shows_why_a_failed_gate_was_rejected(self):
        _write_job(self.jobs, JOB, status="FAILED", creative="FAILED",
                   failures=("art_direction", "continuity"))
        els = self._run(JOB)
        review = els["review"]["innerHTML"]
        self.assertIn('class="banner FAILED"', review)
        self.assertIn("FAILED", review)
        self.assertIn("6/8 dimensions", review)
        self.assertIn("art_direction", review)
        self.assertIn("continuity", review)
        # the failure reason from the validator itself, not a generic message
        self.assertIn("measured art_direction deficiency", review)
        # stages panel reports the failing stage by its operator-facing label
        stages = els["stages"]["innerHTML"]
        self.assertIn("Creative QA", stages)
        self.assertIn('class="chip FAILED"', stages)
        self.assertIn("3/8 dimensions passed", stages)

    def test_review_panel_handles_a_job_with_no_creative_report(self):
        _write_demo_job(self.jobs, JOB, creative=None)
        calls = self._calls(JOB)
        # the creative-QA tab 404s for this job; the page must explain it
        els = self._run(JOB, calls=calls)
        review = els["review"]["innerHTML"]
        self.assertIn("NOT_RUN", review)
        insp = els["insp"]["innerHTML"]
        self.assertIn("Creative QA has not run", insp)
        self.assertIn("python -m production.water.creative_qa", insp)

    def test_creative_tab_renders_the_dimension_table(self):
        _write_job(self.jobs, JOB)
        els = self._run(JOB)
        insp = els["insp"]["innerHTML"]
        for dimension in DIMENSIONS:
            self.assertIn(dimension, insp)
            self.assertIn(CRITERIA[dimension], insp)
        self.assertIn("TerraMind V2.1", insp)
        self.assertIn("llm_used: false", insp)
        self.assertIn("8/8 dimensions", insp)
        self.assertIn("thresholds", insp)
        # the JSON route sorts keys alphabetically; the page must restore the
        # standard's canonical dimension order for the reviewer
        positions = [insp.index(f"<b>{dimension}</b>") for dimension in DIMENSIONS]
        self.assertEqual(positions, sorted(positions))

    def test_history_card_lists_jobs_with_their_gate_states(self):
        _write_job(self.jobs, JOB, status="VERIFIED", creative="PASSED")
        _write_job(self.jobs, "20261121T070000Z_rejected-job", status="FAILED",
                   creative="FAILED", failures=("continuity",))
        els = self._run(JOB)
        history = els["history"]["innerHTML"]
        self.assertIn(JOB, history)
        self.assertIn("20261121T070000Z_rejected-job", history)
        self.assertIn("PENDING_HUMAN_REVIEW", history)
        self.assertIn("failed: continuity", history)
        self.assertIn("stages 12/12", history)
        # no invented percentage progress anywhere
        self.assertNotIn("%", history)

    def test_pillar_selector_is_populated_from_the_api(self):
        _write_job(self.jobs, JOB)
        els = self._run(JOB)
        pillar_html = els["pillar"]["innerHTML"]
        self.assertIn("auto-classify", pillar_html)
        for pillar in ("science", "history", "technology", "psychology",
                       "phenomena"):
            self.assertIn(pillar, pillar_html)
        self.assertIn("PSYCHOLOGY STUDIES", els["pillarhint"]["innerHTML"])

    def test_stage_panel_lists_both_quality_gates(self):
        _write_job(self.jobs, JOB)
        els = self._run(JOB)
        stages = els["stages"]["innerHTML"]
        self.assertIn("Technical QA", stages)
        self.assertIn("Creative QA", stages)
        self.assertIn("TerraMind V2.1", stages)
        self.assertEqual(stages.count('class="chip PASSED"'), 12)

    def test_page_has_no_publish_or_upload_control(self):
        """The only publication action is recording a human decision."""
        page = PAGE.read_text(encoding="utf-8")
        # no request the page can make ever targets a publish/upload endpoint
        quotes = "".join(chr(code) for code in (96, 39, 34))   # ` ' "
        calls = re.findall("fetch\\(\\s*[" + quotes + "]([^" + quotes
                           + "]+)", page)
        self.assertTrue(calls, "the page should still call its own API")
        for url in calls:
            self.assertNotRegex(url.lower(), "publish|upload|youtube|drive")
        for forbidden in ("api/publish", "/upload", "youtube", "googleapis"):
            self.assertNotIn(forbidden, page.lower())
        # the word "upload" survives only inside the explicit disclaimer
        self.assertEqual(page.lower().count("upload"), 1)
        self.assertIn("no publishing or upload endpoints", page.lower())
        self.assertIn("Approve publication", page)
        self.assertIn("Nothing is published anywhere", page)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
