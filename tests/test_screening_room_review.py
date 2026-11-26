"""Screening-room review, approval-gate and persistence tests (E1-E5).

Everything here runs against the real Flask app with the real filesystem job
layout and (for the persistence tests) a real temporary SQLite database. No
provider is called and no video is encoded: artifacts are written by the test
so the API contract — not the media pipeline — is what is under test. The
media pipeline itself is covered by tests/test_screening_room_pipeline.py and
the TerraMind V2.1 validator by tests/test_creative_qa.py.
"""
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from production.water import site  # noqa: E402
from production.water.pipeline import STAGE_PLAN, ProductionError  # noqa: E402

JOB = "20261121T060000Z_why-do-we-dream"
TOPIC = "Why Do We Dream?"

from production.water.creative_qa import CRITERIA, DIMENSIONS  # noqa: E402


def _creative_report(status="PASSED", failures=()):
    failures = tuple(failures)
    return {
        "standard": "TerraMind V2.1",
        "validator": "production.water.creative_qa (deterministic, artifact-based)",
        "llm_used": False,
        "job_id": JOB,
        "topic": TOPIC,
        "status": status,
        "dimensions_passed": len(DIMENSIONS) - len(failures),
        "dimensions_total": len(DIMENSIONS),
        "mandatory_failures": list(failures),
        "dimensions": {
            name: {
                "dimension": name,
                "status": "FAIL" if name in failures else "PASS",
                "criteria": CRITERIA[name],
                "evidence": ([f"FAIL reason: measured {name} deficiency"]
                             if name in failures else [f"measured {name} evidence"]),
                "measurements": {"measured": True},
                "measured_from": ["film.mp4 (decoded frames)"],
            } for name in DIMENSIONS
        },
        "frames_sampled": 18,
        "limitations": [],
        "thresholds": {"motion_min_energy": 0.15},
        "generated_at": "2026-11-21T06:05:00+00:00",
    }


def _production_report(status="VERIFIED_TECHNICAL_DELIVERY", creative="PASSED",
                       delivery="VERIFIED_TECHNICAL_AND_CREATIVE"):
    report = {
        "job_id": JOB,
        "topic": TOPIC,
        "pillar": "psychology",
        "status": status,
        "technical_qa_status": "PASSED",
        "creative_qa_status": creative,
        "approval_required": True,
        "approval_status": "PENDING_HUMAN_REVIEW",
        "auto_publish_allowed": False,
        "duration_seconds": 81.25,
        "delivery_window_seconds": [70.0, 90.0],
        "resolution": [720, 1280],
        "fps": "24/1",
        "video_codec": "h264",
        "audio_codec": "aac",
        "audio_sync_delta_seconds": 0.0,
        "frame_count": 1950,
        "film_sha256": "a" * 64,
        "scene_timing": [{"scene_number": 1, "frames": 409}],
    }
    if delivery:
        report["delivery_status"] = delivery
    return report


def _demo_research() -> dict:
    """Exactly what the demo researcher writes: directions, not evidence."""
    return {
        "research_question": "What evidence-based explanations address this "
                             f"topic: {TOPIC}?",
        "source_status": "candidate_not_checked",
        "scholarly_search_status": "NOT_RUN_DEMO",
        "scholarly_sources": [],
        "evidence_map": [],
        "dropped_candidates": [],
        "dropped_claims": [],
        "key_claims": [{
            "claim": "Identify the main factors or mechanisms relevant to "
                     f"{TOPIC}, and determine which are supported by reliable "
                     "evidence.",
            "source_name": "Not assigned — requires source research",
            "source_url": None,
            "verification_needed": "Find reliable sources that explain the "
                                   "main factors or mechanisms.",
        }],
        "uncertainty_notes": [
            "Demo mode does not perform live scholarly searches.",
            "The listed items are research directions, not verified scientific "
            "claims.",
        ],
    }


def _demo_fact_check() -> dict:
    return {
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "insufficient_evidence": True,
        "source_review_required": True,
        "source_status_at_decision": "candidate_not_checked",
        "retrieved_source_count": 0,
        "claim_accounting": {"research_claim_count": 0,
                             "claims_assessed_count": 0,
                             "insufficient_evidence": True},
        "issues": ["Demo mode does not perform independent verification.",
                   "Human review is required before publication."],
        "claims_that_must_not_be_used": [],
    }


DEFAULT_MODE = {"llm": "demo-builtin-agents (no LLM calls)", "tts": "file",
                "takes_dir": "delivery/fixture_takes"}


def _write_job(jobs: Path, job_id: str = JOB, *, status: str = "VERIFIED",
               creative: str | None = "PASSED", failures=(),
               film: bool = True, full_artifacts: bool = True,
               research: str = "live", mode: dict | None = None) -> Path:
    """A job directory shaped exactly like a real production run."""
    folder = jobs / job_id
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stages = []
    for key, label in STAGE_PLAN:
        if status == "VERIFIED":
            state = "PASSED"
        elif key == "qa_creative" and status == "FAILED":
            state = "FAILED"
        else:
            state = "PASSED" if key != "qa_creative" else "PENDING"
        stages.append({
            "key": key, "label": label, "state": state,
            "detail": "" if state != "FAILED" else "3/8 dimensions passed",
            "started_at": "2026-11-21T06:00:00+00:00",
            "ended_at": "2026-11-21T06:05:00+00:00",
            "seconds": 12.5,
        })
    artifacts = {"episode": "episode.json", "film": "film.mp4",
                 "qa_json": "qa.json", "production_report": "production_report.json",
                 "take1": "takes/take1.wav", "take2": "takes/take2.wav",
                 "04_script": "04_script.json", "05_storyboard": "05_storyboard.json",
                 "02_research": "02_research.json",
                 "03_fact_check": "03_fact_check.json"}
    if creative is not None:
        artifacts["creative_qa_json"] = "creative_qa.json"
    error = None
    if status == "FAILED":
        error = {
            "stage": "qa_creative", "type": "CREATIVE_QA_FAILED",
            "message": "TerraMind V2.1 creative validation failed 6/8 dimensions.",
            "issues": [{"dimension": name,
                        "reasons": [f"FAIL reason: measured {name} deficiency"]}
                       for name in failures],
            "failed_at": "2026-11-21T06:05:00+00:00",
        }
    (folder / "status.json").write_text(json.dumps({
        "job_id": job_id, "topic": TOPIC, "status": status,
        "current_stage": None,
        "mode": mode or dict(DEFAULT_MODE),
        "stages": stages, "error": error, "artifacts": artifacts,
        "created_at": "2026-11-21T06:00:00+00:00",
        "updated_at": "2026-11-21T06:05:00+00:00",
    }, indent=2), encoding="utf-8")

    if film:
        (folder / "film.mp4").write_bytes(b"encoded-master-bytes")
    if creative is not None:
        (folder / "creative_qa.json").write_text(
            json.dumps(_creative_report(creative, failures), indent=2))
    (folder / "production_report.json").write_text(json.dumps(
        _production_report(creative=creative or "NOT_RUN",
                           delivery=("VERIFIED_TECHNICAL_AND_CREATIVE"
                                     if creative == "PASSED" else None)), indent=2))
    (folder / "qa.json").write_text(json.dumps({
        "scenes": [{"scene_number": 1, "start_frame": 0, "frames": 409,
                    "duration_seconds": 17.04}],
        "motifs": ["mind"] * 6, "renderer": "water-1.1-dynamic",
        "audio": ["mean_volume: -16.1 dB"],
    }))
    if full_artifacts:
        (folder / "episode.json").write_text(json.dumps({
            "topic": TOPIC, "pillar": "psychology",
            "series_label": "PSYCHOLOGY STUDIES",
            "footer_label": "MIND & BEHAVIOUR   /   EPISODE 01",
            "source": "Agent research brief; human source review required.",
            "scenes": [
                {"scene_number": 1, "title": "Why do we dream?",
                 "subtitle": "Dream sleep memory", "tag": "Dream",
                 "narration": "Why do we dream? The sleeping brain stays busy.",
                 "visual_description": "Dream memory sleep, drawn large."},
                {"scene_number": 2, "title": "Memory sorting",
                 "subtitle": "Dream memory replay", "tag": "Memory",
                 "narration": "Dreams may sort memory during deep sleep.",
                 "visual_description": "Dream memory replay, drawn large."},
            ],
            "takes": [str(folder / "takes" / "take1.wav"),
                      str(folder / "takes" / "take2.wav")],
        }, indent=2))
        (folder / "takes").mkdir(exist_ok=True)
        for index in (1, 2):
            (folder / "takes" / f"take{index}.wav").write_bytes(b"RIFFfake-wav")
        (folder / "04_script.json").write_text(json.dumps({
            "title": "Why Do We Dream?", "narration": "Why do we dream? ...",
            "measured_word_count": 300, "word_count_in_range": True,
        }))
        (folder / "05_storyboard.json").write_text(json.dumps({
            "scenes": [{"scene_number": 1, "duration_seconds": 17.0,
                        "narration_segment": "Why do we dream?",
                        "visual_description": "Dream memory sleep, drawn large.",
                        "camera": "Establishing wide, slow push-in."}],
        }))
        if research == "demo":
            (folder / "02_research.json").write_text(
                json.dumps(_demo_research(), indent=2), encoding="utf-8")
            (folder / "03_fact_check.json").write_text(
                json.dumps(_demo_fact_check(), indent=2), encoding="utf-8")
            return folder
        (folder / "02_research.json").write_text(json.dumps({
            "scholarly_search_status": "COMPLETED",
            "relevant_source_count": 1,
            "search_queries_used": ["dream sleep memory"],
            "retrieval_rounds": [{"round": 1, "queries": ["dream sleep memory"]}],
            "topic_profile": {"planner_status": "DETERMINISTIC_LEXICON"},
            "source_verification_summary": {
                "evidence_verification": "NOT_ESTABLISHED"},
            "scholarly_sources": [{
                "source_id": "SRC-1", "title": "Dreaming and memory consolidation",
                "url": "https://example.org/dream", "year": 2013,
                "type": "journal-article", "coverage": "COVERED",
                "relevance_level": "HIGH",
                "identity_verification_status": "IDENTITY_VERIFIED",
            }],
            "key_claims": [{
                "claim": "Dreaming occurs during REM sleep.",
                "evidence_status": "EVIDENCE_BACKED",
                "primary_source_id": "SRC-1",
                "source_name": "Dreaming and memory consolidation",
            }],
        }))
        (folder / "03_fact_check.json").write_text(json.dumps({
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "claim_accounting": {"research_claim_count": 1, "assessed_count": 1},
        }))
    return folder


def _write_demo_job(jobs: Path, job_id: str = JOB, **kwargs) -> Path:
    """A job that looks exactly like an offline demo run (no live sources)."""
    kwargs.setdefault("research", "demo")
    return _write_job(jobs, job_id, **kwargs)


class _SiteCase(unittest.TestCase):
    """Shared harness: temp delivery root, real database off unless enabled."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.delivery = tmp / "delivery"
        self.jobs = self.delivery / "jobs"
        self.jobs.mkdir(parents=True)
        self.tmp = tmp
        self._patches = [
            patch.object(site, "DELIVERY", self.delivery),
            patch.object(site, "JOBS", self.jobs),
            patch.object(site, "DB_ENABLED", False),
            patch.object(site, "DB_MANAGER", None),
        ]
        for patcher in self._patches:
            patcher.start()
        site.app.config["TESTING"] = True
        self.client = site.app.test_client()
        if site.lock.locked():
            site.lock.release()
        site.status = "Ready"
        site.active_job = None

    def tearDown(self):
        for patcher in self._patches:
            patcher.stop()
        if site.lock.locked():
            site.lock.release()
        self._tmp.cleanup()


class PillarRoutingApiTests(_SiteCase):
    def test_pillars_endpoint_lists_the_configured_pillars(self):
        data = self.client.get("/api/pillars").get_json()
        self.assertEqual(data["pillars"],
                         ["science", "history", "space", "psychology",
                          "phenomena", "story"])
        self.assertTrue(data["auto_classify"])

    def test_classify_routes_by_topic_not_by_a_fixed_list(self):
        for topic, pillar, series in [
            (TOPIC, "psychology", "PSYCHOLOGY STUDIES"),
            ("Why Do Smartphones Overheat?", "technology", "TECHNOLOGY STUDIES"),
            ("How Did the Printing Press Change History?", "history",
             "HISTORY STUDIES"),
            ("Why Does the Aurora Appear?", "phenomena", "PHENOMENA STUDIES"),
            ("How Do Sea Turtles Navigate Oceans?", "science", "SCIENCE STUDIES"),
        ]:
            data = self.client.post("/api/classify", json={"topic": topic}).get_json()
            self.assertEqual(data["pillar"], pillar, topic)
            self.assertEqual(data["series_label"], series, topic)
            self.assertTrue(data["footer_domain"], topic)

    def test_classify_rejects_an_empty_topic(self):
        self.assertEqual(self.client.post("/api/classify", json={}).status_code, 400)

    def test_providers_exposes_gates_and_pillars_without_secrets(self):
        data = self.client.get("/api/providers").get_json()
        self.assertEqual(data["creative_standard"], "TerraMind V2.1")
        self.assertEqual(data["approval_gates"], ["creative_review", "publication"])
        self.assertEqual(data["content_pillars"],
                         ["science", "history", "space", "psychology",
                          "phenomena", "story"])
        self.assertIn("qa_creative", [s["key"] for s in data["stage_plan"]])
        # capability flags only — never a credential or a credential field
        payload = json.dumps(data).lower()
        for forbidden in ("api_key", "apikey", "token", "secret", "password",
                          "authorization", "bearer"):
            self.assertNotIn(forbidden, payload)
        self.assertFalse(data["deploy_configured"])
        self.assertFalse(data["gemini_configured"])


class EpisodeCreationApiTests(_SiteCase):
    def _fake_pipeline(self, calls):
        class FakePipeline:
            def __init__(self, root, settings, **kwargs):
                self.kwargs = kwargs

            def run(self, topic, pillar=None, job_id=None):
                calls.append({"topic": topic, "pillar": pillar, "job_id": job_id})
                folder = _write_job(self.kwargs["jobs_root"], job_id,
                                    status="VERIFIED")
                return {
                    "job_id": job_id, "status": "VERIFIED",
                    "job_directory": str(folder),
                    "duration_seconds": 102.25,
                    "creative_qa_status": "PASSED",
                    "creative_dimensions_passed": 8,
                }

        return FakePipeline

    def test_selected_pillar_is_passed_through(self):
        calls = []
        with patch.object(site, "ScreeningRoomPipeline", self._fake_pipeline(calls)):
            resp = self.client.post("/api/episodes",
                                    json={"topic": TOPIC, "pillar": "psychology",
                                          "demo": True, "voice_backend": "file",
                                          "takes_dir": "/tmp/takes"})
        self.assertEqual(resp.status_code, 202)
        body = resp.get_json()
        self.assertEqual(body["pillar"], "psychology")
        self.assertEqual(body["pillar_source"], "selected")
        self.assertEqual(body["approval_gates"], ["creative_review", "publication"])
        deadline = time.time() + 5
        while site.lock.locked() and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(calls[0]["pillar"], "psychology")

    def test_pillar_auto_classifies_when_omitted_or_auto(self):
        calls = []
        with patch.object(site, "ScreeningRoomPipeline", self._fake_pipeline(calls)):
            first = self.client.post("/api/episodes",
                                     json={"topic": TOPIC, "demo": True,
                                           "voice_backend": "file",
                                           "takes_dir": "/tmp/takes"})
            deadline = time.time() + 5
            while site.lock.locked() and time.time() < deadline:
                time.sleep(0.02)
            second = self.client.post("/api/episodes",
                                      json={"topic": TOPIC, "pillar": "auto",
                                            "demo": True, "voice_backend": "file",
                                            "takes_dir": "/tmp/takes"})
            deadline = time.time() + 5
            while site.lock.locked() and time.time() < deadline:
                time.sleep(0.02)
        self.assertEqual(first.get_json()["pillar"], "psychology")
        self.assertEqual(first.get_json()["pillar_source"], "auto-classified")
        self.assertEqual(second.get_json()["pillar"], "psychology")
        self.assertEqual([call["pillar"] for call in calls],
                         ["psychology", "psychology"])

    def test_unknown_pillar_is_rejected_before_a_job_starts(self):
        resp = self.client.post("/api/episodes",
                                json={"topic": TOPIC, "pillar": "cooking"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("psychology", resp.get_json()["allowed_pillars"])
        self.assertFalse(site.lock.locked())
        self.assertEqual(list(self.jobs.iterdir()), [])


class EpisodeListAndDetailTests(_SiteCase):
    def test_list_reports_real_stage_and_qa_state(self):
        _write_job(self.jobs, JOB, status="VERIFIED", creative="PASSED")
        _write_job(self.jobs, "20261121T070000Z_failed-job", status="FAILED",
                   creative="FAILED", failures=("art_direction", "continuity"))
        jobs = self.client.get("/api/episodes").get_json()["jobs"]
        self.assertEqual(len(jobs), 2)
        by_id = {job["job_id"]: job for job in jobs}

        good = by_id[JOB]
        self.assertEqual(good["status"], "VERIFIED")
        self.assertEqual(good["stages_passed"], len(STAGE_PLAN))
        self.assertEqual(good["stages_total"], len(STAGE_PLAN))
        self.assertEqual(good["technical_qa"], "PASSED")
        self.assertEqual(good["creative_qa"], "PASSED")
        self.assertEqual(good["creative_qa_status"], "PASSED")
        self.assertEqual(good["approval_status"], "PENDING_HUMAN_REVIEW")
        self.assertEqual(good["duration_seconds"], 81.25)
        self.assertEqual(good["pillar"], "psychology")
        self.assertTrue(good["film_preview"])
        # no fabricated progress percentage anywhere in the payload
        self.assertNotIn("percent", json.dumps(good))

        bad = by_id["20261121T070000Z_failed-job"]
        self.assertEqual(bad["status"], "FAILED")
        self.assertEqual(bad["error_type"], "CREATIVE_QA_FAILED")
        self.assertEqual(bad["error_stage"], "qa_creative")
        self.assertIn("creative validation failed", bad["error_message"])
        self.assertEqual(bad["stages_failed"], ["qa_creative"])
        self.assertEqual(bad["creative_mandatory_failures"],
                         ["art_direction", "continuity"])
        self.assertTrue(bad["film_preview"])   # rendered, then rejected by the gate

    def test_detail_includes_approval_state_and_download_url(self):
        _write_job(self.jobs, JOB)
        data = self.client.get(f"/api/episodes/{JOB}").get_json()
        self.assertEqual(data["status"], "VERIFIED")
        self.assertEqual(data["download_url"], f"/api/episodes/{JOB}/download")
        self.assertEqual(data["creative_standard"], "TerraMind V2.1")
        self.assertEqual(data["approval"]["approval_status"], "PENDING_HUMAN_REVIEW")
        self.assertEqual(data["approval"]["creative_dimensions_passed"], 8)
        self.assertFalse(data["approval"]["auto_publish_allowed"])
        self.assertEqual(data["summary"]["creative_qa"], "PASSED")

    def test_survives_a_restart_because_state_lives_on_disk(self):
        """E4/E5: a fresh client (no in-memory state) still sees the job."""
        _write_job(self.jobs, JOB)
        site.active_job = None
        site.status = "Ready"
        restarted = site.app.test_client()
        data = restarted.get(f"/api/episodes/{JOB}").get_json()
        self.assertEqual(data["status"], "VERIFIED")
        self.assertEqual(len(data["stages"]), len(STAGE_PLAN))
        listing = restarted.get("/api/episodes").get_json()["jobs"]
        self.assertEqual([job["job_id"] for job in listing], [JOB])

    def test_unknown_and_traversal_job_ids_are_rejected(self):
        self.assertEqual(self.client.get("/api/episodes/nope").status_code, 404)
        self.assertEqual(
            self.client.get("/api/episodes/..%2f..%2fconfig").status_code, 404)


class ReviewPayloadTests(_SiteCase):
    def test_review_returns_everything_a_human_needs(self):
        _write_job(self.jobs, JOB)
        data = self.client.get(f"/api/episodes/{JOB}/review").get_json()
        self.assertEqual(data["topic"], TOPIC)
        self.assertEqual(data["pillar"], "psychology")
        # script + storyboard
        self.assertEqual(data["script"]["title"], "Why Do We Dream?")
        self.assertTrue(data["storyboard"]["scenes"])
        # research evidence and provenance
        self.assertEqual(data["research"]["relevant_source_count"], 1)
        self.assertEqual(data["research"]["sources"][0]["source_id"], "SRC-1")
        self.assertEqual(data["research"]["sources"][0]["coverage"], "COVERED")
        self.assertEqual(data["research"]["claims"][0]["evidence_status"],
                         "EVIDENCE_BACKED")
        self.assertEqual(
            data["research"]["source_verification_summary"]["evidence_verification"],
            "NOT_ESTABLISHED")
        # fact check
        self.assertEqual(data["fact_check"]["verdict"], "NEEDS_HUMAN_SOURCE_REVIEW")
        # episode identity (art direction) + narration preview
        self.assertEqual(data["episode"]["series_label"], "PSYCHOLOGY STUDIES")
        self.assertEqual(len(data["narration_takes"]), 2)
        self.assertTrue(all(take["exists"] for take in data["narration_takes"]))
        self.assertEqual(data["narration_takes"][0]["url"],
                         f"/api/episodes/{JOB}/artifact/take1")
        # technical QA
        self.assertEqual(data["technical_qa"]["status"], "PASSED")
        self.assertEqual(data["technical_qa"]["resolution"], [720, 1280])
        self.assertEqual(data["technical_qa"]["motifs"], ["mind"] * 6)
        # creative QA: all eight dimensions with evidence and provenance
        self.assertEqual(data["creative_qa"]["standard"], "TerraMind V2.1")
        self.assertEqual(data["creative_qa"]["status"], "PASSED")
        self.assertFalse(data["creative_qa"]["llm_used"])
        self.assertEqual(len(data["creative_qa"]["dimensions"]), 8)
        for dimension in data["creative_qa"]["dimensions"]:
            self.assertTrue(dimension["criteria"])
            self.assertTrue(dimension["evidence"])
            self.assertTrue(dimension["measured_from"])
        self.assertEqual(data["film_url"], f"/api/episodes/{JOB}/film.mp4")
        self.assertEqual(data["approvals"], [])

    def test_review_reports_missing_artifacts_as_null_not_fabricated(self):
        folder = _write_job(self.jobs, JOB, creative=None, film=False,
                            full_artifacts=False)
        (folder / "production_report.json").unlink()
        data = self.client.get(f"/api/episodes/{JOB}/review").get_json()
        self.assertIsNone(data["script"])
        self.assertIsNone(data["storyboard"])
        self.assertIsNone(data["production_report"])
        self.assertIsNone(data["creative_qa"]["status"])
        self.assertIsNone(data["creative_qa"]["dimensions"])
        self.assertEqual(data["research"]["sources"], [])
        self.assertEqual(data["episode"]["scenes"], [])
        self.assertEqual(data["narration_takes"], [])
        self.assertIsNone(data["technical_qa"]["duration_seconds"])

    def test_creative_qa_endpoint_serves_the_report(self):
        _write_job(self.jobs, JOB)
        data = self.client.get(f"/api/episodes/{JOB}/creative-qa").get_json()
        self.assertEqual(data["standard"], "TerraMind V2.1")
        self.assertEqual(sorted(data["dimensions"]), sorted(DIMENSIONS))
        self.assertFalse(data["llm_used"])

    def test_creative_qa_endpoint_explains_an_absent_report(self):
        _write_job(self.jobs, JOB, creative=None)
        resp = self.client.get(f"/api/episodes/{JOB}/creative-qa")
        self.assertEqual(resp.status_code, 404)
        self.assertIn("python -m production.water.creative_qa",
                      resp.get_json()["hint"])

    def test_download_serves_the_master_as_an_attachment(self):
        _write_job(self.jobs, JOB)
        resp = self.client.get(f"/api/episodes/{JOB}/download")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data, b"encoded-master-bytes")
        self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
        self.assertIn(f"{JOB}.mp4", resp.headers.get("Content-Disposition", ""))

    def test_download_404s_when_nothing_was_rendered(self):
        _write_job(self.jobs, JOB, film=False)
        self.assertEqual(self.client.get(f"/api/episodes/{JOB}/download").status_code,
                         404)


class ProvenanceHonestyTests(_SiteCase):
    """The review payload must not look more trustworthy than the run was.

    Demo agents write drafts (no retrieval, no LLM) and file-mode takes are
    pre-generated audio; the API reports both as explicit limitations instead
    of leaving the fields blank.
    """

    def _write_demo_research(self, folder: Path):
        (folder / "02_research.json").write_text(json.dumps({
            "research_question": "What evidence-based explanations address "
                                 "this topic: Why Do We Dream?",
            "source_status": "candidate_not_checked",
            "scholarly_search_status": "NOT_RUN_DEMO",
            "scholarly_sources": [],
            "evidence_map": [],
            "dropped_candidates": [],
            "dropped_claims": [],
            "key_claims": [{
                "claim": "Identify the main factors or mechanisms relevant to "
                         "Why Do We Dream?, and determine which are supported "
                         "by reliable evidence.",
                "source_name": "Not assigned — requires source research",
                "source_url": None,
                "verification_needed": "Find reliable sources that explain the "
                                       "main factors or mechanisms.",
            }],
            "uncertainty_notes": [
                "Demo mode does not perform live scholarly searches.",
                "The listed items are research directions, not verified "
                "scientific claims.",
            ],
        }), encoding="utf-8")
        (folder / "03_fact_check.json").write_text(json.dumps({
            "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
            "insufficient_evidence": True,
            "source_review_required": True,
            "source_status_at_decision": "candidate_not_checked",
            "retrieved_source_count": 0,
            "claim_accounting": {"research_claim_count": 0,
                                 "claims_assessed_count": 0,
                                 "insufficient_evidence": True},
            "issues": ["Demo mode does not perform independent verification.",
                       "Human review is required before publication."],
            "claims_that_must_not_be_used": [],
        }), encoding="utf-8")

    def test_demo_job_reports_its_own_limitations(self):
        folder = _write_job(self.jobs, JOB, full_artifacts=False)
        self._write_demo_research(folder)
        data = self.client.get(f"/api/episodes/{JOB}/review").get_json()

        self.assertTrue(data["provenance"]["demo_agents"])
        self.assertFalse(data["provenance"]["live_research_performed"])
        self.assertEqual(data["provenance"]["voice_source"], "file")
        joined = " ".join(data["provenance"]["limitations"])
        for expected in ("Demo agents", "pre-generated takes folder",
                         "no claim is evidence-backed",
                         "assessed zero claims",
                         "Demo mode does not perform live scholarly searches"):
            self.assertIn(expected, joined)

        self.assertEqual(data["research"]["status"], "NOT_RUN_DEMO")
        self.assertEqual(data["research"]["source_status"], "candidate_not_checked")
        self.assertEqual(data["research"]["sources"], [])
        self.assertEqual(data["research"]["claims"][0]["evidence_status"], None)
        self.assertIn("Find reliable sources",
                      data["research"]["claims"][0]["verification_needed"])
        self.assertTrue(data["research"]["uncertainty_notes"])

        self.assertEqual(data["fact_check"]["verdict"], "NEEDS_HUMAN_SOURCE_REVIEW")
        self.assertTrue(data["fact_check"]["insufficient_evidence"])
        self.assertTrue(data["fact_check"]["issues"])
        self.assertEqual(data["fact_check"]["claim_accounting"]["claims_assessed_count"],
                         0)

    def test_live_run_with_retrieved_evidence_says_so(self):
        # full_artifacts=True writes the live research shape; a live run also
        # needs a non-demo mode, otherwise "live research" would be a claim
        # the run cannot support.
        _write_job(self.jobs, JOB,
                   mode={"llm": "deploy (live LLM calls)", "tts": "pocket_tts",
                         "takes_dir": None})
        data = self.client.get(f"/api/episodes/{JOB}/review").get_json()
        self.assertTrue(data["provenance"]["live_research_performed"])
        self.assertFalse(data["provenance"]["demo_agents"])
        self.assertEqual(data["research"]["sources"][0]["coverage"], "COVERED")
        self.assertEqual(data["research"]["claims"][0]["evidence_status"],
                         "EVIDENCE_BACKED")
        joined = " ".join(data["provenance"]["limitations"])
        self.assertNotIn("Demo agents", joined)
        self.assertNotIn("pre-generated takes folder", joined)
        self.assertNotIn("no claim is evidence-backed", joined)
        self.assertIn("NOT_ESTABLISHED", joined)   # still honest about the rest

    def test_demo_mode_never_claims_live_research(self):
        # research artifact says COMPLETED, but the run was demo: the demo
        # researcher writes drafts, so live retrieval must stay False.
        _write_job(self.jobs, JOB)
        data = self.client.get(f"/api/episodes/{JOB}/review").get_json()
        self.assertTrue(data["provenance"]["demo_agents"])
        self.assertFalse(data["provenance"]["live_research_performed"])


class ApprovalGateTests(_SiteCase):
    def setUp(self):
        super().setUp()
        _write_job(self.jobs, JOB)

    def _post(self, gate="creative_review", decision="APPROVED",
              reviewer="Fuady", notes=""):
        return self.client.post(f"/api/episodes/{JOB}/approvals",
                                json={"gate": gate, "decision": decision,
                                      "reviewer": reviewer, "notes": notes})

    def test_creative_review_approval_is_recorded_with_evidence(self):
        resp = self._post(notes="All eight dimensions verified by hand.")
        self.assertEqual(resp.status_code, 201)
        body = resp.get_json()
        self.assertEqual(body["recorded"]["gate"], "creative_review")
        self.assertEqual(body["recorded"]["creative_qa_status"], "PASSED")
        self.assertEqual(body["recorded"]["dimensions_passed"], 8)
        self.assertEqual(body["recorded"]["film_sha256"], "a" * 64)
        self.assertTrue(body["state"]["creative_review_approved"])
        self.assertEqual(body["state"]["approval_status"],
                         "CREATIVE_REVIEW_APPROVED")
        self.assertFalse(body["auto_publish_allowed"])
        # persisted on disk
        written = json.loads((self.jobs / JOB / "approvals.json").read_text())
        self.assertEqual(len(written["approvals"]), 1)
        self.assertEqual(written["approvals"][0]["reviewer"], "Fuady")

    def test_creative_review_cannot_be_approved_when_qa_failed(self):
        _write_job(self.jobs, JOB, status="FAILED", creative="FAILED",
                   failures=("art_direction", "continuity"))
        resp = self._post(notes="Looks fine to me.")
        self.assertEqual(resp.status_code, 409)
        body = resp.get_json()
        self.assertEqual(body["creative_qa_status"], "FAILED")
        self.assertTrue(any("art_direction" in blocker
                            for blocker in body["blockers"]))
        self.assertEqual(self._approvals_on_disk(), [])

    def test_creative_review_cannot_be_approved_without_a_report(self):
        _write_job(self.jobs, JOB, creative=None)
        resp = self._post()
        self.assertEqual(resp.status_code, 409)
        self.assertIn("NOT_RUN", resp.get_json()["blockers"][0])

    def test_publication_approval_requires_the_creative_gate_first(self):
        resp = self._post(gate="publication", notes="Ship it.")
        self.assertEqual(resp.status_code, 409)
        self.assertTrue(any("creative_review" in blocker
                            for blocker in resp.get_json()["blockers"]))

        self.assertEqual(self._post().status_code, 201)
        resp = self._post(gate="publication", notes="Approved for publication.")
        self.assertEqual(resp.status_code, 201)
        body = resp.get_json()
        self.assertTrue(body["state"]["publication_approved"])
        self.assertEqual(body["state"]["approval_status"], "PUBLICATION_APPROVED")
        self.assertFalse(body["auto_publish_allowed"])
        self.assertIn("never uploads", body["note"])

    def test_publication_approval_requires_a_verified_job(self):
        self.assertEqual(self._post().status_code, 201)
        _write_job(self.jobs, JOB, status="FAILED", creative="FAILED",
                   failures=("continuity",))
        resp = self._post(gate="publication", notes="Ship it anyway.")
        self.assertEqual(resp.status_code, 409)
        blockers = resp.get_json()["blockers"]
        self.assertTrue(any("FAILED" in blocker for blocker in blockers))

    def test_rejection_needs_actionable_notes_and_is_preserved(self):
        self.assertEqual(self._post(decision="REJECTED").status_code, 400)
        resp = self._post(decision="REJECTED",
                          notes="Scene 4 repeats scene 2; rewrite the middle.")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.get_json()["state"]["approval_status"],
                         "CREATIVE_REVIEW_REJECTED")
        # a later decision appends — history is never overwritten
        self.assertEqual(self._post(notes="Fixed and re-reviewed.").status_code, 201)
        history = self.client.get(f"/api/episodes/{JOB}/approvals").get_json()
        self.assertEqual(len(history["approvals"]), 2)
        self.assertEqual([entry["decision"] for entry in history["approvals"]],
                         ["REJECTED", "APPROVED"])
        self.assertEqual(history["state"]["history_count"], 2)

    def test_validation_of_gate_decision_and_reviewer(self):
        self.assertEqual(self._post(gate="youtube_upload").status_code, 400)
        self.assertEqual(self._post(decision="MAYBE").status_code, 400)
        self.assertEqual(self._post(reviewer="").status_code, 400)
        self.assertEqual(self._approvals_on_disk(), [])

    def test_no_publication_endpoint_exists(self):
        """Publishing is out of scope: only the decision is recorded."""
        for path in (f"/api/episodes/{JOB}/publish",
                     f"/api/episodes/{JOB}/upload",
                     "/api/publish", "/api/youtube"):
            self.assertEqual(self.client.post(path, json={}).status_code, 404, path)
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def _approvals_on_disk(self):
        path = self.jobs / JOB / "approvals.json"
        if not path.is_file():
            return []
        return json.loads(path.read_text())["approvals"]


class ApprovalStatusVocabularyTests(_SiteCase):
    """One approval-state vocabulary for the API, the panel and the ledger."""

    def test_every_state_is_gate_qualified(self):
        from production.water.site import APPROVAL_STATUS_LABELS, \
            approval_status_label
        cases = [
            ({}, "PASSED", "PENDING_HUMAN_REVIEW"),
            ({}, "FAILED", "BLOCKED_CREATIVE_QA_FAILED"),
            ({}, "NOT_RUN", "PENDING_HUMAN_REVIEW"),
            ({"creative_review": {"decision": "APPROVED"}}, "PASSED",
             "CREATIVE_REVIEW_APPROVED"),
            ({"creative_review": {"decision": "REJECTED"}}, "PASSED",
             "CREATIVE_REVIEW_REJECTED"),
            ({"creative_review": {"decision": "REJECTED"}}, "FAILED",
             "CREATIVE_REVIEW_REJECTED"),
            ({"creative_review": {"decision": "APPROVED"},
              "publication": {"decision": "APPROVED"}}, "PASSED",
             "PUBLICATION_APPROVED"),
            ({"creative_review": {"decision": "APPROVED"},
              "publication": {"decision": "REJECTED"}}, "PASSED",
             "PUBLICATION_REJECTED"),
        ]
        for latest, creative_status, expected in cases:
            label = approval_status_label(latest, creative_status)
            self.assertEqual(label, expected, f"{latest} / {creative_status}")
            self.assertIn(label, APPROVAL_STATUS_LABELS)
        # the label set is exactly what the UI colours and the DB stores
        self.assertEqual(len(APPROVAL_STATUS_LABELS), 6)

    def test_labels_match_the_strings_the_database_writes(self):
        """`record_approval` stores "<GATE>_<DECISION>"; the API must say the
        same thing so a reviewer reading sqlite sees no second vocabulary."""
        from production.water.site import approval_status_label
        for gate in ("creative_review", "publication"):
            for decision in ("APPROVED", "REJECTED"):
                latest = {gate: {"decision": decision}}
                if gate == "publication":
                    latest["creative_review"] = {"decision": "APPROVED"}
                self.assertEqual(approval_status_label(latest, "PASSED"),
                                 f"{gate.upper()}_{decision}")


class DatabasePersistenceTests(_SiteCase):
    """The SQLite ledger is real: rows survive a restart, and the filesystem
    stays authoritative when the database is unavailable."""

    def _manager(self, path):
        from database.manager import DatabaseManager
        return DatabaseManager(path)

    def test_job_and_approval_rows_persist_across_a_restart(self):
        db_path = self.tmp / "terramind.db"
        manager = self._manager(db_path)
        calls = []

        class FakePipeline:
            def __init__(self, root, settings, **kwargs):
                self.kwargs = kwargs

            def run(self, topic, pillar=None, job_id=None):
                calls.append(job_id)
                folder = _write_job(self.kwargs["jobs_root"], job_id)
                return {"job_id": job_id, "status": "VERIFIED",
                        "job_directory": str(folder),
                        "duration_seconds": 102.25,
                        "creative_qa_status": "PASSED",
                        "creative_dimensions_passed": 8}

        with patch.object(site, "DB_ENABLED", True), \
             patch.object(site, "DB_MANAGER", manager), \
             patch.object(site, "ScreeningRoomPipeline", FakePipeline):
            resp = self.client.post("/api/episodes",
                                    json={"topic": TOPIC, "demo": True,
                                          "voice_backend": "file",
                                          "takes_dir": "/tmp/takes"})
            self.assertEqual(resp.status_code, 202)
            deadline = time.time() + 5
            while site.lock.locked() and time.time() < deadline:
                time.sleep(0.02)
            job_id = calls[0]

            approval = self.client.post(
                f"/api/episodes/{job_id}/approvals",
                json={"gate": "creative_review", "decision": "APPROVED",
                      "reviewer": "Fuady", "notes": "Verified."})
            self.assertEqual(approval.status_code, 201)

        # --- restart: a brand-new manager over the same database file -------
        reopened = self._manager(db_path)
        summary = reopened.get_dashboard_summary()
        self.assertEqual(summary["total_jobs"], 1)
        self.assertEqual(summary["total_approvals"], 1)
        self.assertEqual(summary["jobs_with_approval"], 1)
        rows = reopened.get_approvals(job_id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["gate"], "creative_review")
        self.assertEqual(rows[0]["decision"], "APPROVED")
        self.assertEqual(rows[0]["evidence"]["creative_qa_status"], "PASSED")

        # and the API still serves the job from disk with the same history
        with patch.object(site, "DB_ENABLED", True), \
             patch.object(site, "DB_MANAGER", reopened):
            listing = self.client.get("/api/episodes").get_json()["jobs"]
            self.assertEqual([job["job_id"] for job in listing], [job_id])
            history = self.client.get(
                f"/api/episodes/{job_id}/approvals").get_json()
            self.assertEqual(history["state"]["creative_review_approved"], True)

    def test_a_failed_creative_gate_is_recorded_as_blocked(self):
        db_path = self.tmp / "blocked.db"
        manager = self._manager(db_path)

        class FailingPipeline:
            def __init__(self, root, settings, **kwargs):
                self.kwargs = kwargs

            def run(self, topic, pillar=None, job_id=None):
                _write_job(self.kwargs["jobs_root"], job_id, status="FAILED",
                           creative="FAILED", failures=("art_direction",))
                raise ProductionError(
                    "qa_creative", "TerraMind V2.1 creative validation failed.",
                    error_type="CREATIVE_QA_FAILED",
                    report={"dimensions_passed": 7})

        with patch.object(site, "DB_ENABLED", True), \
             patch.object(site, "DB_MANAGER", manager), \
             patch.object(site, "ScreeningRoomPipeline", FailingPipeline):
            resp = self.client.post("/api/episodes",
                                    json={"topic": TOPIC, "demo": True,
                                          "voice_backend": "file",
                                          "takes_dir": "/tmp/takes"})
            self.assertEqual(resp.status_code, 202)
            deadline = time.time() + 5
            while site.lock.locked() and time.time() < deadline:
                time.sleep(0.02)

        with manager.transaction() as conn:
            row = conn.execute(
                "SELECT status, creative_qa_status, approval_status, error_message "
                "FROM production_jobs").fetchone()
        self.assertEqual(row["status"], "FAILED")
        self.assertEqual(row["creative_qa_status"], "FAILED")
        self.assertEqual(row["approval_status"], "BLOCKED_CREATIVE_QA_FAILED")
        self.assertIn("creative validation failed", row["error_message"])
        self.assertEqual(manager.get_approvals(), [])

    def test_api_and_database_report_the_same_approval_status(self):
        """The website and the SQLite ledger must never disagree about a job."""
        db_path = self.tmp / "labels.db"
        manager = self._manager(db_path)
        calls = []

        class FakePipeline:
            def __init__(self, root, settings, **kwargs):
                self.kwargs = kwargs

            def run(self, topic, pillar=None, job_id=None):
                calls.append(job_id)
                folder = _write_job(self.kwargs["jobs_root"], job_id)
                return {"job_id": job_id, "status": "VERIFIED",
                        "job_directory": str(folder),
                        "duration_seconds": 102.25,
                        "creative_qa_status": "PASSED",
                        "creative_dimensions_passed": 8}

        with patch.object(site, "DB_ENABLED", True), \
             patch.object(site, "DB_MANAGER", manager), \
             patch.object(site, "ScreeningRoomPipeline", FakePipeline):
            self.assertEqual(self.client.post(
                "/api/episodes",
                json={"topic": TOPIC, "demo": True, "voice_backend": "file",
                      "takes_dir": "/tmp/takes"}).status_code, 202)
            deadline = time.time() + 5
            while site.lock.locked() and time.time() < deadline:
                time.sleep(0.02)
            job_id = calls[0]

            def db_label():
                with manager.transaction() as conn:
                    return conn.execute(
                        "SELECT approval_status FROM production_jobs "
                        "WHERE job_id = ?", (job_id,)).fetchone()[0]

            def api_label():
                state = self.client.get(
                    f"/api/episodes/{job_id}/approvals").get_json()["state"]
                return state["approval_status"]

            self.assertEqual(api_label(), "PENDING_HUMAN_REVIEW")
            self.assertEqual(db_label(), "PENDING_HUMAN_REVIEW")

            for gate, decision, expected in (
                ("creative_review", "APPROVED", "CREATIVE_REVIEW_APPROVED"),
                ("publication", "REJECTED", "PUBLICATION_REJECTED"),
            ):
                resp = self.client.post(
                    f"/api/episodes/{job_id}/approvals",
                    json={"gate": gate, "decision": decision,
                          "reviewer": "Fuady Yahya",
                          "notes": "Recorded for the vocabulary test."})
                self.assertEqual(resp.status_code, 201)
                self.assertEqual(resp.get_json()["state"]["approval_status"],
                                 expected)
                self.assertEqual(api_label(), expected)
                self.assertEqual(db_label(), expected,
                                 f"{gate}/{decision}: API and DB disagree")

            # the review panel carries the same label as the ledger
            review = self.client.get(
                f"/api/episodes/{job_id}/review").get_json()
            self.assertEqual(review["approval"]["approval_status"],
                             "PUBLICATION_REJECTED")
            listing = self.client.get("/api/episodes").get_json()["jobs"]
            self.assertEqual([job["approval_status"] for job in listing],
                             ["PUBLICATION_REJECTED"])

    def test_the_api_works_when_the_database_is_unavailable(self):
        _write_job(self.jobs, JOB)

        class BrokenManager:
            def __getattr__(self, name):
                raise RuntimeError("database is locked")

        with patch.object(site, "DB_ENABLED", True), \
             patch.object(site, "DB_MANAGER", BrokenManager()):
            listing = self.client.get("/api/episodes")
            self.assertEqual(listing.status_code, 200)
            self.assertEqual(len(listing.get_json()["jobs"]), 1)
            approval = self.client.post(
                f"/api/episodes/{JOB}/approvals",
                json={"gate": "creative_review", "decision": "APPROVED",
                      "reviewer": "Fuady", "notes": "Verified."})
            self.assertEqual(approval.status_code, 201)
            history = self.client.get(f"/api/episodes/{JOB}/approvals").get_json()
        self.assertEqual(len(history["approvals"]), 1)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
