"""Tests for the production record — `core/production_record.py`.

A job's status says whether the render succeeded. The production record says
what the job ACTUALLY consumed, and `classify_record()` is the single rule that
decides LIVE vs DEMO. These tests pin that rule from both directions:

* a fully live job is LIVE, with every field derived from artifacts;
* each individual shortcut (demo agents, no LLM call, no retrieval, no assessed
  evidence, fixture audio, missing takes, hash mismatch, a failed gate,
  fallback enabled) is enough on its own to make it DEMO — and names itself in
  `not_real_production_because`, so a refusal is always actionable.

No credential value is ever recorded: only its presence and length.
"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.production_record import (  # noqa: E402
    DEMO,
    LIVE,
    RECORD_FILENAME,
    audio_record,
    build_record,
    classify_record,
    fact_check_record,
    llm_record,
    load_record,
    qa_record,
    render_record,
    research_record,
)

FAKE_KEY = "record-test-key-not-a-credential"
FILM = b"not-a-real-mp4-but-hashed-the-same-way"
SOURCE_IDS = ["openalex:W2741809807", "openalex:W2123345361",
              "crossref:10.1038/nature12373"]

SETTINGS = {
    "target_duration_min_seconds": 75,
    "target_duration_max_seconds": 85,
    "max_video_duration_seconds": 90,
    "language": "English",
    "audio": {"voice": "alba", "language": "English", "speech_rate": 0.925,
              "target_lufs": -16.0},
    "llm": {"provider": "hybrid", "primary": "deploy", "fallback": "ollama",
            "allow_fallback": False,
            "deploy": {"base_url": "https://api-cdn.deploy.com/api/v1",
                       "model": "deepseek-ai/deepseek-v4.1-flash-1017"}},
}
LIVE_LABEL = "hybrid/deploy (no fallback — deploy only)"
DEMO_LABEL = "demo-builtin-agents (no LLM calls)"
LIVE_METRICS = {"total_calls": 6, "total_tokens": 4820, "avg_latency_ms": 910.5,
                "providers_used": ["deploy"]}


class ProductionRecordTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.job = Path(self._tmp.name) / "20261121T090000Z_why-do-octopuses"
        (self.job / "takes").mkdir(parents=True)
        self.addCleanup(self._tmp.cleanup)
        self._write_live_job()

    # ---------------- fixture builders ----------------
    def _write_live_job(self):
        self.takes = []
        for index in range(1, 7):
            path = self.job / "takes" / f"take{index}.wav"
            path.write_bytes(b"RIFF" + bytes([index]) * 128)
            self.takes.append(f"takes/take{index}.wav")
        (self.job / "takes" / "ATTRIBUTION.txt").write_text(
            "Voice: Alba MacKenna (alba) — CC BY 4.0\n", encoding="utf-8")
        (self.job / "film.mp4").write_bytes(FILM)
        self.film_sha = hashlib.sha256(FILM).hexdigest()

        self._write("status.json", {
            "job_id": self.job.name,
            "topic": "Why Do Octopuses Have Three Hearts?",
            "pillar": "science", "status": "VERIFIED", "error": None,
            "mode": {"llm": LIVE_LABEL, "tts": "pocket_tts", "takes_dir": None},
            "artifacts": {"episode": "episode.json"},
        })
        self._write("episode.json", {
            "title": "Why Do Octopuses Have Three Hearts?",
            "series_label": "SCIENCE STUDIES / MARINE BIOLOGY EP01",
            "scenes": [{"title": "hook", "narration": "Three hearts, blue blood."}],
            "takes": self.takes,
        })
        self._write("production_report.json", {
            "status": "VERIFIED_TECHNICAL_DELIVERY",
            "technical_qa_status": "PASSED",
            "delivery_status": "VERIFIED_TECHNICAL_AND_CREATIVE",
            "pillar": "science", "duration_seconds": 102.25,
            "resolution": [720, 1280], "fps": "24/1", "frame_count": 2454,
            "video_codec": "h264", "audio_codec": "aac",
            "audio_sync_delta_seconds": 0.0,
            "film_sha256": self.film_sha,
            "fact_check_verdict": "PASS_WITH_SOURCES",
            "llm_metrics_summary": LIVE_METRICS,
            "audio_audit": ["mean_volume: -14.3 dB"],
            "approval_required": True, "auto_publish_allowed": False,
        })
        self._write("creative_qa.json", {
            "standard": "TerraMind V2.1", "status": "PASSED",
            "dimensions_passed": 8, "dimensions_total": 8,
            "mandatory_failures": [], "llm_used": False, "frames_sampled": 18,
        })
        self._write("02_research.json", {
            "scholarly_search_status": "COMPLETED",
            "source_status": "candidate_not_checked",
            "search_queries_used": ["octopus three hearts systemic branchial"],
            "relevant_source_count": 3, "retrieved_source_count": 3,
            "scholarly_sources": [
                {"source_id": identifier, "title": f"Study {identifier}",
                 "year": 2019, "provider": identifier.split(":")[0]}
                for identifier in SOURCE_IDS],
        })
        self._write("03_fact_check.json", {
            "verdict": "PASS_WITH_SOURCES",
            "claim_accounting": {"research_claim_count": 7,
                                 "claims_assessed_count": 7,
                                 "claims_verified_count": 6,
                                 "evidence_backed_count": 6},
            "insufficient_evidence": False, "source_review_required": False,
        })
        self._write("handoff_validation.json", {
            "mode": "llm", "agent_count": 7, "blocked_count": 0,
            "failed_count": 0, "warning_count": 0})

    def _write(self, name: str, payload: dict) -> Path:
        path = self.job / name
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return path

    def _build(self, **overrides) -> dict:
        kwargs = dict(mode_label=LIVE_LABEL, voice_backend="pocket_tts",
                      takes_dir=None, llm_metrics=LIVE_METRICS, demo=False,
                      readiness={"mode": "production", "ready": True,
                                 "missing_keys": []})
        kwargs.update(overrides)
        kwargs.setdefault("env", {"DEPLOY_API_KEY": FAKE_KEY})
        return build_record(self.job, SETTINGS, **kwargs)

    # ---------------- the live path ----------------
    def test_a_fully_live_job_classifies_as_live(self):
        record = self._build()
        mode, is_real, reasons = classify_record(record)
        self.assertEqual(mode, LIVE)
        self.assertTrue(is_real)
        self.assertEqual(reasons, [], reasons)
        self.assertTrue(record["is_real_production"])
        self.assertEqual(record["production_mode"], LIVE)

    def test_every_required_field_is_recorded(self):
        """The mandate's list: provider, model, real call, research provider +
        source IDs, assessed evidence, TTS backend, audio artifacts, MP4 hash,
        technical + creative QA."""
        record = self._build()
        self.assertEqual(record["llm"]["provider"], "hybrid")
        self.assertEqual(record["llm"]["primary"], "deploy")
        self.assertEqual(record["llm"]["model"],
                         "deepseek-ai/deepseek-v4.1-flash-1017")
        self.assertIs(record["llm"]["allow_fallback"], False)
        self.assertIs(record["llm"]["real_llm_call_occurred"], True)
        self.assertEqual(record["llm"]["real_calls_made"], 6)
        self.assertEqual(record["llm"]["providers_used"], ["deploy"])

        self.assertIs(record["research"]["live_performed"], True)
        self.assertEqual(record["research"]["providers"],
                         ["crossref", "openalex"])
        self.assertEqual(record["research"]["source_ids"], SOURCE_IDS)
        self.assertEqual(record["research"]["source_count"], 3)
        self.assertEqual(record["research"]["queries_used"],
                         ["octopus three hearts systemic branchial"])

        self.assertIs(record["fact_check"]["real_evidence_assessed"], True)
        self.assertEqual(record["fact_check"]["claims_assessed_count"], 7)

        self.assertEqual(record["audio"]["backend"], "pocket_tts")
        self.assertIs(record["audio"]["fixture_audio_used"], False)
        self.assertEqual(record["audio"]["take_count"], 6)
        self.assertIs(record["audio"]["all_takes_present"], True)
        self.assertEqual(len(record["audio"]["takes"]), 6)
        for take in record["audio"]["takes"]:
            self.assertTrue(take["exists"])
            self.assertEqual(len(take["sha256"]), 64)
            self.assertEqual(take["size_bytes"], 132)
        self.assertEqual(record["audio"]["voice"], "alba")

        self.assertEqual(record["render"]["sha256"], self.film_sha)
        self.assertIs(record["render"]["hash_matches_report"], True)
        self.assertEqual(record["render"]["resolution"], [720, 1280])
        self.assertEqual(record["render"]["duration_seconds"], 102.25)

        self.assertEqual(record["qa"]["technical_status"], "PASSED")
        self.assertEqual(record["qa"]["creative_status"], "PASSED")
        self.assertEqual(record["qa"]["creative_dimensions_passed"], 8)
        self.assertEqual(record["qa"]["creative_standard"], "TerraMind V2.1")
        self.assertIs(record["qa"]["auto_publish_allowed"], False)

        self.assertEqual(record["handoff"]["blocked_count"], 0)
        self.assertEqual(record["job_status"], "VERIFIED")
        self.assertEqual(record["pillar"], "science")

    def test_no_credential_value_is_ever_recorded(self):
        payload = json.dumps(self._build())
        self.assertNotIn(FAKE_KEY, payload)
        self.assertIn('"api_key_present": true', payload)
        self.assertNotIn('"api_key":', payload)
        self.assertNotIn("DEPLOY_API_KEY=", payload)

    def test_the_pre_flight_snapshot_travels_with_the_job(self):
        record = self._build()
        self.assertEqual(record["readiness_at_start"]["ready"], True)
        self.assertEqual(record["readiness_at_start"]["mode"], "production")

    # ---------------- each shortcut is DEMO, and says so ----------------
    def _demote(self, label: str, **overrides) -> dict:
        record = self._build(**overrides)
        mode, is_real, reasons = classify_record(record)
        self.assertEqual(mode, DEMO, f"{label}: expected DEMO, got {mode}")
        self.assertFalse(is_real, label)
        self.assertTrue(reasons, f"{label}: DEMO without a reason is not actionable")
        return record

    def test_demo_agents_are_never_live(self):
        record = self._demote("demo agents", mode_label=DEMO_LABEL, demo=True,
                              llm_metrics=None)
        self.assertTrue(record["llm"]["demo_agents"])
        self.assertIn("demo agents were used",
                      " ".join(record["not_real_production_because"]))

    def test_no_real_llm_call_is_never_live(self):
        record = self._demote("no LLM call", llm_metrics={"total_calls": 0})
        self.assertEqual(record["llm"]["real_calls_made"], 0)
        self.assertIs(record["llm"]["real_llm_call_occurred"], False)

    def test_no_live_retrieval_is_never_live(self):
        research = json.loads((self.job / "02_research.json").read_text())
        research["scholarly_search_status"] = "NOT_RUN_DEMO"
        research["scholarly_sources"] = []
        self._write("02_research.json", research)
        record = self._demote("no retrieval")
        self.assertIs(record["research"]["live_performed"], False)
        self.assertEqual(record["research"]["source_ids"], [])

    def test_retrieval_without_source_ids_is_never_live(self):
        """A 'COMPLETED' search that returned nothing traceable is not evidence."""
        research = json.loads((self.job / "02_research.json").read_text())
        research["scholarly_sources"] = [{"title": "no id"}]
        self._write("02_research.json", research)
        record = self._demote("no source ids")
        self.assertIs(record["research"]["live_performed"], True)
        self.assertEqual(record["research"]["source_count"], 0)
        self.assertIn("no source IDs were retrieved",
                      " ".join(record["not_real_production_because"]))

    def test_unassessed_evidence_is_never_live(self):
        fact_check = json.loads((self.job / "03_fact_check.json").read_text())
        fact_check["claim_accounting"] = {
            "research_claim_count": 7, "claims_assessed_count": 0,
            "claims_verified_count": 0, "evidence_backed_count": 0}
        fact_check["verdict"] = "NEEDS_HUMAN_SOURCE_REVIEW"
        self._write("03_fact_check.json", fact_check)
        record = self._demote("no evidence assessed")
        self.assertIs(record["fact_check"]["real_evidence_assessed"], False)

    def test_fixture_audio_is_never_live(self):
        record = self._demote("fixture audio", voice_backend="file",
                              takes_dir="delivery/fixture_takes")
        self.assertIs(record["audio"]["fixture_audio_used"], True)
        self.assertEqual(record["audio"]["takes_dir"], "delivery/fixture_takes")
        self.assertIsNone(record["audio"]["synthesised_by"])

    def test_missing_takes_are_never_live(self):
        (self.job / "takes" / "take3.wav").unlink()
        record = self._demote("missing take")
        self.assertIs(record["audio"]["all_takes_present"], False)
        # the episode declares six takes; one is gone from disk and is named
        self.assertEqual(record["audio"]["declared_take_count"], 6)
        self.assertEqual(record["audio"]["take_count"], 5)
        self.assertEqual(len(record["audio"]["missing_takes"]), 1)
        self.assertIn("take3.wav", record["audio"]["missing_takes"][0])
        self.assertIn("not every narration take exists on disk",
                      " ".join(record["not_real_production_because"]))

    def test_a_master_hash_that_disagrees_with_the_report_is_never_live(self):
        report = json.loads((self.job / "production_report.json").read_text())
        report["film_sha256"] = "0" * 64
        self._write("production_report.json", report)
        record = self._demote("hash mismatch")
        self.assertIs(record["render"]["hash_matches_report"], False)
        self.assertEqual(record["render"]["sha256"], self.film_sha)

    def test_a_missing_master_is_never_live(self):
        (self.job / "film.mp4").unlink()
        record = self._demote("no master")
        self.assertIs(record["render"]["exists"], False)
        self.assertIsNone(record["render"]["sha256"])

    def test_a_failed_creative_gate_is_never_live(self):
        self._write("creative_qa.json", {
            "standard": "TerraMind V2.1", "status": "FAILED",
            "dimensions_passed": 6, "dimensions_total": 8,
            "mandatory_failures": ["informational_motion", "art_direction"],
            "llm_used": False, "frames_sampled": 18})
        record = self._demote("creative failed")
        self.assertEqual(record["qa"]["creative_dimensions_passed"], 6)
        self.assertIn("informational_motion",
                      record["qa"]["creative_mandatory_failures"])

    def test_a_failed_technical_gate_is_never_live(self):
        report = json.loads((self.job / "production_report.json").read_text())
        report["technical_qa_status"] = "FAILED"
        self._write("production_report.json", report)
        self._demote("technical failed")

    def test_fallback_enabled_is_never_live(self):
        settings = json.loads(json.dumps(SETTINGS))
        settings["llm"]["allow_fallback"] = True
        record = build_record(self.job, settings, mode_label=LIVE_LABEL,
                              voice_backend="pocket_tts", takes_dir=None,
                              llm_metrics=LIVE_METRICS, demo=False,
                              env={"DEPLOY_API_KEY": FAKE_KEY})
        mode, _, reasons = classify_record(record)
        self.assertEqual(mode, DEMO)
        self.assertIn("allow_fallback is true", " ".join(reasons))

    def test_provider_mismatch_or_mock_provider_is_never_live(self):
        settings = json.loads(json.dumps(SETTINGS))
        settings["llm"]["primary"] = "ollama"
        record = build_record(self.job, settings, mode_label=LIVE_LABEL,
                              voice_backend="pocket_tts", takes_dir=None,
                              llm_metrics=LIVE_METRICS, demo=False,
                              env={"DEPLOY_API_KEY": FAKE_KEY})
        mode, _, reasons = classify_record(record)
        self.assertEqual(mode, DEMO)
        self.assertIn("provider mismatch", " ".join(reasons).lower())

        mock_settings = json.loads(json.dumps(SETTINGS))
        mock_settings["llm"]["provider"] = "mock"
        mock_record = build_record(self.job, mock_settings, mode_label=LIVE_LABEL,
                                   voice_backend="pocket_tts", takes_dir=None,
                                   llm_metrics={"total_calls": 6, "providers_used": ["mock"]},
                                   demo=False, env={})
        mock_mode, _, mock_reasons = classify_record(mock_record)
        self.assertEqual(mock_mode, DEMO)
        self.assertTrue(any("not an approved real provider" in r or "non-production" in r for r in mock_reasons))

    def test_a_failed_job_still_records_why_it_is_not_production(self):
        self._write("status.json", {
            "job_id": self.job.name, "topic": "Why Do Octopuses…",
            "status": "FAILED",
            "mode": {"llm": LIVE_LABEL, "tts": "pocket_tts", "takes_dir": None},
            "error": {"stage": "qa_creative", "type": "CREATIVE_QA_FAILED",
                      "message": "6/8 dimensions", "issues": []},
            "artifacts": {}})
        self._write("creative_qa.json", {
            "standard": "TerraMind V2.1", "status": "FAILED",
            "dimensions_passed": 6, "dimensions_total": 8,
            "mandatory_failures": ["informational_motion", "art_direction"],
            "llm_used": False})
        record = self._build()
        self.assertEqual(record["job_status"], "FAILED")
        self.assertEqual(record["error"]["type"], "CREATIVE_QA_FAILED")
        self.assertEqual(record["production_mode"], DEMO)
        # a real LLM call did happen; the gate is what stopped delivery
        self.assertIs(record["llm"]["real_llm_call_occurred"], True)
        self.assertIn("creative QA is 'FAILED'",
                      " ".join(record["not_real_production_because"]))

    # ---------------- section-level behaviour ----------------
    def test_llm_record_resolves_the_model_like_the_client_does(self):
        settings = json.loads(json.dumps(SETTINGS))
        # environment wins over configuration
        env_record = llm_record(settings, LIVE_METRICS, LIVE_LABEL,
                                env={"DEPLOY_API_KEY": FAKE_KEY,
                                     "DEPLOY_MODEL": "env/model-override",
                                     "DEPLOY_BASE_URL": "https://example.test/v1"})
        self.assertEqual(env_record["model"], "env/model-override")
        self.assertEqual(env_record["base_url"], "https://example.test/v1")
        # then configuration, then the client default
        cfg_record = llm_record(settings, LIVE_METRICS, LIVE_LABEL,
                                env={"DEPLOY_API_KEY": FAKE_KEY})
        self.assertEqual(cfg_record["model"],
                         "deepseek-ai/deepseek-v4.1-flash-1017")
        self.assertEqual(cfg_record["base_url"],
                         "https://api-cdn.deploy.com/api/v1")
        bare = llm_record({}, None, LIVE_LABEL, env={})
        self.assertEqual(bare["active_provider"], "gemini")
        self.assertEqual(bare["model"], "gemini-3.8-flash")
        self.assertIs(bare["api_key_present"], False)
        self.assertEqual(bare["real_calls_made"], 0)

    def test_research_record_reads_the_provider_from_the_source_id(self):
        artifact = {"scholarly_search_status": "COMPLETED",
                    "scholarly_sources": [{"source_id": "openalex:W1"},
                                          {"source_id": "crossref:10.1/x"}]}
        record = research_record(artifact, demo=False)
        self.assertEqual(record["providers"], ["crossref", "openalex"])
        self.assertTrue(record["live_performed"])
        self.assertEqual(record["source_count"], 2)

    def test_research_record_accepts_the_alternate_source_keys(self):
        for key in ("relevant_sources", "sources"):
            record = research_record(
                {"scholarly_search_status": "COMPLETED",
                 key: [{"source_id": "openalex:W9"}]}, demo=False)
            self.assertEqual(record["source_ids"], ["openalex:W9"], key)

    def test_research_record_never_copies_source_text(self):
        artifact = {"scholarly_search_status": "COMPLETED",
                    "scholarly_sources": [
                        {"source_id": "openalex:W1", "title": "A Title",
                         "abstract": "full abstract text that must not be copied",
                         "url": "https://example.test/paper"}]}
        payload = json.dumps(research_record(artifact, demo=False))
        self.assertNotIn("full abstract text", payload)
        self.assertNotIn("A Title", payload)
        self.assertIn("openalex:W1", payload)

    def test_non_live_statuses_are_all_treated_as_no_retrieval(self):
        for status in ("NOT_RUN_DEMO", "SKIPPED_DEMO", "NOT_RUN", "DISABLED",
                       "", None):
            record = research_record({"scholarly_search_status": status,
                                      "scholarly_sources": []}, demo=False)
            self.assertIs(record["live_performed"], False, status)

    def test_audio_record_falls_back_to_scanning_the_takes_folder(self):
        record = audio_record(self.job, {}, SETTINGS, "pocket_tts", None)
        self.assertEqual(record["take_count"], 6)
        self.assertTrue(record["all_takes_present"])
        self.assertEqual(record["takes"][0]["take"], "take1")

    def test_audio_record_names_the_synthesiser_when_it_exists(self):
        record = audio_record(self.job, {"takes": self.takes}, SETTINGS,
                              "pocket_tts", None)
        self.assertIn("synthesised_by", record)
        fixture = audio_record(self.job, {"takes": self.takes}, SETTINGS,
                               "file", "delivery/fixture_takes")
        self.assertIsNone(fixture["synthesised_by"])
        self.assertTrue(fixture["fixture_audio_used"])

    def test_render_record_survives_a_missing_master(self):
        (self.job / "film.mp4").unlink()
        record = render_record(self.job, {"film_sha256": self.film_sha})
        self.assertIs(record["exists"], False)
        self.assertIsNone(record["sha256"])
        self.assertIs(record["hash_matches_report"], False)

    def test_qa_record_prefers_the_artifacts_over_the_report_summary(self):
        creative = {"standard": "TerraMind V2.1", "status": "FAILED",
                    "dimensions_passed": 6, "dimensions_total": 8}
        report = {"creative_qa": {"status": "PASSED", "dimensions_passed": 8,
                                  "dimensions_total": 8},
                  "technical_qa_status": "PASSED"}
        record = qa_record(report, creative)
        self.assertEqual(record["creative_status"], "FAILED")
        self.assertEqual(record["creative_dimensions_passed"], 6)

    def test_qa_record_falls_back_to_the_report_when_the_artifact_is_absent(self):
        record = qa_record({"technical_qa_status": "PASSED",
                            "creative_qa": {"status": "PASSED",
                                            "dimensions_passed": 8,
                                            "dimensions_total": 8}}, {})
        self.assertEqual(record["creative_status"], "PASSED")

    # ---------------- persistence ----------------
    def test_build_record_survives_a_job_with_only_a_status_file(self):
        bare = Path(self._tmp.name) / "bare_job"
        bare.mkdir()
        (bare / "status.json").write_text(json.dumps({
            "job_id": "bare_job", "topic": "T", "status": "FAILED",
            "mode": {"llm": DEMO_LABEL, "tts": "file", "takes_dir": None}}),
            encoding="utf-8")
        record = build_record(bare, SETTINGS, mode_label=DEMO_LABEL,
                              voice_backend="file", takes_dir=None,
                              llm_metrics=None, demo=True,
                              env={"DEPLOY_API_KEY": ""})
        self.assertEqual(record["production_mode"], DEMO)
        self.assertTrue(len(record["not_real_production_because"]) >= 5)
        self.assertIn("no rendered master", " ".join(
            record["not_real_production_because"]))

    def test_load_record_reads_what_was_written(self):
        record = self._build()
        path = self.job / RECORD_FILENAME
        path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        self.assertEqual(load_record(self.job)["production_mode"], LIVE)
        self.assertEqual(load_record(self.job / "nope"), {})

    def test_the_record_names_its_own_classifier(self):
        record = self._build()
        self.assertEqual(record["classifier"],
                         "core.production_record.classify_record")
        self.assertIn("scripts/verify_production.py", record["note"])
        self.assertEqual(record["record_version"], 1)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
