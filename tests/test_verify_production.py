"""Tests for scripts/verify_production.py — the real-production acceptance tool.

The tool must PASS only jobs that were produced with a real LLM and real
Pocket TTS takes, and must reject demo-brain / fixture-audio jobs even when
their technical contract is perfect.

Since the production record was introduced, "perfect technical contract" is no
longer enough: the verifier also re-derives `provenance.json` from the job's
own artifacts and requires `classify_record()` to say LIVE. A hand-written
record that claims LIVE while the artifacts contradict it must fail — that is
the whole point of re-deriving instead of trusting.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    "verify_production", ROOT / "scripts" / "verify_production.py")
verify_production = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verify_production)

# The shipped LLM policy: a production host always carries it, and the record
# is derived from settings, so the stub has to match config/settings.json.
SETTINGS = {
    "target_duration_min_seconds": 75,
    "target_duration_max_seconds": 85,
    "max_video_duration_seconds": 90,
    "audio": {"duration_tolerance_seconds": 5, "voice": "alba",
              "language": "English", "speech_rate": 0.92, "target_lufs": -16.0},
    "language": "English",
    "llm": {"provider": "hybrid", "primary": "deploy", "fallback": "ollama",
            "allow_fallback": False,
            "deploy": {"base_url": "https://api-cdn.deploy.com/api/v1",
                       "model": "deepseek-ai/deepseek-v4.1-flash-1017"}},
}
FILM_BYTES = b"fake-film-bytes-for-verification"
TAKE_COUNT = 6
# a live job retrieves real, citable sources; a demo job retrieves none
SOURCE_IDS = [f"openalex:W274180980{i}" for i in range(4)] + \
             ["crossref:10.1038/nature12373"]


def _probe_ok(duration: float = 80.0) -> dict:
    return {
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 720,
             "height": 1280, "avg_frame_rate": "24/1", "nb_frames": "1920",
             "duration": str(duration)},
            {"codec_type": "audio", "codec_name": "aac",
             "duration": str(duration)},
        ],
        "format": {"duration": str(duration)},
    }


def _make_job(tmp: Path, *, llm: str = "hybrid/deploy (no fallback — deploy only)",
              tts: str = "pocket_tts", duration: float = 80.0,
              verdict: str = "PASS_WITH_SOURCES",
              takes_dir: str | None = None,
              llm_calls: int = 6,
              live_research: bool = True,
              claims_assessed: int = 7,
              technical_qa: str = "PASSED",
              creative_qa: str = "PASSED",
              write_record: bool = True,
              lying_record: bool = False) -> Path:
    """A complete job: every artifact the production record is derived from."""
    job = tmp / "job"
    (job / "takes").mkdir(parents=True, exist_ok=True)
    (job / "film.mp4").write_bytes(FILM_BYTES)
    (job / "takes" / "ATTRIBUTION.txt").write_text(
        "Voice: Alba MacKenna (alba) — CC BY 4.0\n")

    takes = []
    for index in range(1, TAKE_COUNT + 1):
        path = job / "takes" / f"take{index}.wav"
        path.write_bytes(b"RIFF" + bytes([index]) * 64)
        takes.append(f"takes/take{index}.wav")

    (job / "status.json").write_text(json.dumps({
        "job_id": job.name, "topic": "Why Do Octopuses Have Three Hearts?",
        "status": "VERIFIED", "error": None,
        "mode": {"llm": llm, "tts": tts, "takes_dir": takes_dir},
    }))
    (job / "episode.json").write_text(json.dumps({
        "title": "Why Do Octopuses Have Three Hearts?",
        "scenes": [{"title": "hook", "narration": "Three hearts."}],
        "takes": takes,
    }))
    (job / "production_report.json").write_text(json.dumps({
        "status": "VERIFIED_TECHNICAL_DELIVERY",
        "technical_qa_status": technical_qa,
        "fact_check_verdict": verdict,
        "editorial_note": "Technical delivery; this tool never publishes.",
        "audio_audit": ["mean_volume: -19.5 dB"],
        "duration_seconds": duration,
        "film_sha256": hashlib.sha256(FILM_BYTES).hexdigest(),
        "resolution": [720, 1280], "fps": "24/1",
        "llm_metrics_summary": {"total_calls": llm_calls, "total_tokens": 4820,
                                "avg_latency_ms": 910.5,
                                "providers_used": ["deploy"] if llm_calls else []},
    }))
    (job / "creative_qa.json").write_text(json.dumps({
        "standard": "TerraMind V2.1", "status": creative_qa,
        "dimensions_passed": 8 if creative_qa == "PASSED" else 6,
        "dimensions_total": 8, "llm_used": False, "frames_sampled": 18,
        "mandatory_failures": [] if creative_qa == "PASSED" else
                              ["informational_motion", "art_direction"],
    }))
    (job / "02_research.json").write_text(json.dumps({
        "scholarly_search_status": "COMPLETED" if live_research else "NOT_RUN_DEMO",
        "source_status": "candidate_not_checked",
        "search_queries_used": ["octopus three hearts circulation"],
        "scholarly_sources": [{"source_id": identifier,
                               "title": f"Study {identifier}",
                               "year": 2019} for identifier in SOURCE_IDS]
                             if live_research else [],
    }))
    (job / "03_fact_check.json").write_text(json.dumps({
        "verdict": verdict,
        "claim_accounting": {
            "research_claim_count": claims_assessed,
            "claims_assessed_count": claims_assessed,
            "claims_verified_count": claims_assessed,
            "evidence_backed_count": claims_assessed if live_research else 0,
        },
        "insufficient_evidence": not live_research,
        "source_review_required": not live_research,
    }))
    (job / "handoff_validation.json").write_text(json.dumps({
        "mode": "llm", "agent_count": 7,
        "blocked_count": 0, "failed_count": 0, "warning_count": 0,
    }))

    if write_record:
        from core.production_record import RECORD_FILENAME, build_record
        if lying_record:
            # every field asserts the opposite of what the artifacts show
            record = {
                "job_id": job.name, "llm": {
                    "mode_label": llm, "demo_agents": False, "primary": "deploy",
                    "allow_fallback": False, "model": "deepseek-ai/deepseek-v4.1-flash-1017",
                    "real_calls_made": 6, "real_llm_call_occurred": True,
                    "providers_used": ["deploy"]},
                "research": {"live_performed": True, "scholarly_search_status": "COMPLETED",
                             "providers": ["openalex"], "source_ids": SOURCE_IDS,
                             "source_count": len(SOURCE_IDS)},
                "fact_check": {"verdict": verdict, "claims_assessed_count": 7,
                               "real_evidence_assessed": True},
                "audio": {"backend": tts, "fixture_audio_used": False,
                          "takes_dir": None, "take_count": TAKE_COUNT,
                          "all_takes_present": True, "takes": []},
                "render": {"exists": True, "sha256": "0" * 64,
                           "hash_matches_report": True},
                "qa": {"technical_status": "PASSED", "creative_status": "PASSED",
                       "creative_dimensions_passed": 8,
                       "creative_dimensions_total": 8},
                "production_mode": "LIVE", "is_real_production": True,
                "not_real_production_because": [],
            }
        else:
            record = build_record(
                job, SETTINGS, mode_label=llm, voice_backend=tts,
                takes_dir=takes_dir,
                llm_metrics={"total_calls": llm_calls, "total_tokens": 4820,
                             "avg_latency_ms": 910.5,
                             "providers_used": ["deploy"] if llm_calls else []},
                demo="demo" in llm.lower())
        (job / RECORD_FILENAME).write_text(json.dumps(record))
    return job


def _run(job: Path, duration: float = 80.0) -> int:
    with patch.object(verify_production, "_probe", return_value=_probe_ok(duration)):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = verify_production.verify(job, SETTINGS)
    _run.output = out.getvalue()
    return code


class VerifyProductionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_real_production_job_passes(self):
        job = _make_job(self.tmp)
        self.assertEqual(_run(job), 0)
        self.assertIn("ALL CHECKS PASSED", _run.output)

    def test_demo_brain_job_rejected(self):
        job = _make_job(self.tmp, llm="demo-builtin-agents (no LLM calls)")
        self.assertEqual(_run(job), 1)
        self.assertIn("REAL LLM production", _run.output)

    def test_fixture_audio_job_rejected(self):
        job = _make_job(self.tmp, tts="file")
        self.assertEqual(_run(job), 1)
        self.assertIn("REAL Pocket TTS takes", _run.output)

    def test_duration_outside_window_rejected(self):
        job = _make_job(self.tmp, duration=140.0)
        self.assertEqual(_run(job, duration=140.0), 1)
        self.assertIn("inside window", _run.output)

    def test_sha_mismatch_rejected(self):
        job = _make_job(self.tmp)
        report = json.loads((job / "production_report.json").read_text())
        report["film_sha256"] = "0" * 64
        (job / "production_report.json").write_text(json.dumps(report))
        self.assertEqual(_run(job), 1)
        self.assertIn("sha256", _run.output)

    def test_blocked_handoff_rejected(self):
        job = _make_job(self.tmp)
        (job / "handoff_validation.json").write_text(json.dumps({
            "blocked_count": 1, "failed_count": 0}))
        self.assertEqual(_run(job), 1)
        self.assertIn("0 blocked", _run.output)


class ProductionRecordTests(unittest.TestCase):
    """The verifier re-derives provenance.json; a record cannot lie."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_live_job_passes_and_says_which_mode_it_was(self):
        job = _make_job(self.tmp)
        self.assertEqual(_run(job), 0, _run.output)
        self.assertIn("ALL CHECKS PASSED", _run.output)
        self.assertIn("production_mode LIVE", _run.output)
        self.assertIn("a real LLM call occurred", _run.output)
        self.assertIn("record source IDs re-derived from 02_research.json",
                      _run.output)

    def test_a_missing_record_is_refused(self):
        job = _make_job(self.tmp, write_record=False)
        self.assertEqual(_run(job), 1)
        self.assertIn("provenance.json exists", _run.output)

    def test_a_demo_record_is_refused_with_its_reasons_listed(self):
        job = _make_job(self.tmp, llm="demo-builtin-agents (no LLM calls)",
                        tts="file", takes_dir="delivery/fixture_takes",
                        llm_calls=0, live_research=False, claims_assessed=0)
        self.assertEqual(_run(job), 1)
        self.assertIn("production record classifies LIVE (actual: DEMO",
                      _run.output)
        self.assertIn("not live: demo agents were used", _run.output)
        self.assertIn("not live: no source IDs were retrieved", _run.output)
        self.assertIn("not live: fixture audio was used", _run.output)
        self.assertIn("NOT a verified real production (production_mode DEMO)",
                      _run.output)

    def test_a_record_claiming_live_is_refused_when_artifacts_disagree(self):
        """No LLM calls, no retrieval, fixture audio — but the record says LIVE."""
        job = _make_job(self.tmp, llm="demo-builtin-agents (no LLM calls)",
                        tts="file", takes_dir="delivery/fixture_takes",
                        llm_calls=0, live_research=False, claims_assessed=0,
                        lying_record=True)
        self.assertEqual(_run(job), 1)
        self.assertIn("record LLM label matches status.json", _run.output)
        self.assertIn("record research liveness re-derived", _run.output)
        self.assertIn("record narration hashes re-derived from disk",
                      _run.output)
        self.assertIn("record master hash re-derived from film.mp4",
                      _run.output)
        for fragment in ("derived: False, record: True",
                         "(derived: 0, record: 5)"):
            self.assertIn(fragment, _run.output)

    def test_no_retrieval_refuses_a_live_label_even_with_llm_calls(self):
        job = _make_job(self.tmp, live_research=False, claims_assessed=0,
                        verdict="NEEDS_HUMAN_SOURCE_REVIEW")
        self.assertEqual(_run(job), 1)
        self.assertIn("live retrieval produced traceable source IDs",
                      _run.output)
        self.assertIn("real evidence was assessed", _run.output)

    def test_zero_llm_calls_refuses_a_live_label(self):
        job = _make_job(self.tmp, llm_calls=0)
        self.assertEqual(_run(job), 1)
        self.assertIn("no real LLM call was made (real_calls_made=0)",
                      _run.output)
        self.assertIn("record call count matches the report's LLM metrics",
                      _run.output)

    def test_a_failed_creative_gate_refuses_a_live_label(self):
        """Both QA gates are part of the record: 6/8 is not production."""
        job = _make_job(self.tmp, creative_qa="FAILED")
        self.assertEqual(_run(job), 1)
        self.assertIn("creative QA is 'FAILED'", _run.output)
        self.assertIn("TerraMind V2.1 creative QA passed (actual: FAILED 6/8)",
                      _run.output)

    def test_a_failed_technical_gate_refuses_a_live_label(self):
        job = _make_job(self.tmp, technical_qa="FAILED")
        self.assertEqual(_run(job), 1)
        self.assertIn("technical QA is 'FAILED'", _run.output)

    def test_allow_fallback_true_refuses_a_live_label(self):
        """A configuration that could silently switch models is not live."""
        job = _make_job(self.tmp)
        record_path = job / "provenance.json"
        record = json.loads(record_path.read_text())
        record["llm"]["allow_fallback"] = True
        record_path.write_text(json.dumps(record))
        self.assertEqual(_run(job), 1)
        self.assertIn("allow_fallback is true", _run.output)


if __name__ == "__main__":
    unittest.main()
