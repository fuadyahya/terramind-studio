"""Offline plumbing tests for scripts/live_research_probe.py.

The probe only produces meaningful evidence against LIVE OpenAlex/Crossref
(and, with ``--with-llm``, a configured Deploy provider); its docstring and
docs/REAL_PRODUCTION_RUNBOOK.md say so explicitly. These tests inject a
deterministic fake provider and a fake model purely so the script's stage
functions, reporting, and exit-code contract cannot rot silently.

They are NOT live-source verification and must never be reported as such.
"""
import contextlib
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    "live_research_probe", ROOT / "scripts" / "live_research_probe.py")
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)

from agents.fact_checker import FactChecker  # noqa: E402

TOPIC = "Why Is Space Silent?"

GENERIC_ROW = (
    "10.9999/test-silent-reading",
    "Silent Reading Fluency in Primary School",
    "We measured silent reading fluency and comprehension in fourth grade.",
)
RELEVANT_ROW = (
    "10.9999/test-space-acoustics",
    "Sound propagation in the near-vacuum of interplanetary space",
    "Acoustic pressure waves cannot propagate in the rarefied plasma of "
    "interplanetary space because the particle density is far too low.",
)


def _row_source(doi, title, abstract):
    return {
        "source_id": "doi:" + doi,
        "provider": "OpenAlex",
        "title": title,
        "doi": doi,
        "publication_year": 2024,
        "journal": "Fixture Journal",
        "landing_page": "https://example.org/" + doi,
        "abstract": abstract,
        "abstract_status": "AVAILABLE",
        "retrieval_status": "METADATA_RETRIEVED",
        "evidence_status": "NOT_YET_CHECKED",
    }


def _search_result(query, rows):
    return {
        "query": query,
        "openalex": [_row_source(*row) for row in rows],
        "crossref": [],
        "source_status": "candidate_not_checked",
        "provider_errors": {},
        "warning": "Publication metadata is not proof of support.",
    }


def _fake_search(include_relevant):
    def search(self, query, limit=5):
        rows = [GENERIC_ROW]
        if include_relevant and "vacuum" in str(query).lower():
            rows = rows + [RELEVANT_ROW]
        return _search_result(query, rows)

    return search


def _run_main(argv):
    out = io.StringIO()
    with patch.object(sys, "argv", ["live_research_probe.py"] + argv):
        with contextlib.redirect_stdout(out):
            code = probe.main()
    return code, out.getvalue()


class TestReachabilityStage(unittest.TestCase):
    def test_unreachable_providers_exit_2_and_disclaim_live_verification(self):
        unreachable = {
            name: {"url": entry, "http_status": None, "reachable": False,
                   "error": "URLError: TLS/SSL connection closed"}
            for name, entry in probe.PROVIDERS.items()
        }

        with patch.object(probe, "probe_reachability", return_value=unreachable):
            code, printed = _run_main(["--topic", TOPIC])

        self.assertEqual(code, 2)
        self.assertIn("PROVIDERS_UNREACHABLE", printed)
        self.assertIn("NO live verification was possible", printed)

    def test_http_answer_counts_as_reachable(self):
        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("urllib.request.urlopen", return_value=FakeResponse()):
            results = probe.probe_reachability(timeout=5)

        self.assertTrue(all(entry["reachable"] for entry in results.values()))
        self.assertTrue(
            all(entry["http_status"] == 200 for entry in results.values())
        )


class TestRetrievalStage(unittest.TestCase):
    def test_real_gate_rejects_generic_keyword_matches(self):
        with patch(
            "integrations.research_engine.ResearchEngine.search",
            _fake_search(include_relevant=False),
        ):
            stage = probe.stage_retrieval(TOPIC, timeout=5, mailto=None)

        self.assertFalse(stage["fixtures_used"])
        self.assertFalse(stage["llm_used"])
        self.assertEqual(stage["mode"], "live")
        self.assertEqual(stage["status"], "NO_RELEVANT_SOURCES")
        self.assertEqual(stage["relevant_count"], 0)
        self.assertGreaterEqual(stage["rejected_count"], 1)
        self.assertTrue(stage["queries_used"])
        self.assertEqual(stage["queries_used"][0], TOPIC)
        rejection = stage["rejected_candidates"][0]
        self.assertEqual(rejection["domain_concept_hits"], [])
        self.assertIn("rejection_stage", rejection)

    def test_real_gate_keeps_domain_concept_matches(self):
        with patch(
            "integrations.research_engine.ResearchEngine.search",
            _fake_search(include_relevant=True),
        ):
            stage = probe.stage_retrieval(TOPIC, timeout=5, mailto=None)

        self.assertEqual(stage["status"], "COMPLETED")
        self.assertEqual(stage["relevant_count"], 1)
        kept = stage["relevant_sources"][0]
        self.assertEqual(kept["source_id"], "doi:" + RELEVANT_ROW[0])
        self.assertTrue(kept["domain_concept_hits"])
        self.assertTrue(kept["retrieved_for_queries"])
        self.assertEqual(kept["evidence_status"], "NOT_YET_CHECKED")


class TestGateStage(unittest.TestCase):
    def test_unresolved_research_blocks_the_script_gate_and_produces_nothing(self):
        research = {
            "research_question": TOPIC,
            "key_claims": [{
                "claim": "Sound cannot propagate through interplanetary space.",
                "research_classification": "UNRESOLVED",
                "evidence_source_ids": [],
            }],
            "scholarly_sources": [],
            "source_status": "candidate_not_checked",
            "candidate_coverage": [],
            "source_verification_reports": [],
            "relevant_source_count": 0,
            "scholarly_search_status": "NO_RELEVANT_SOURCES",
        }

        class FakeLLM:
            def chat_json(self, prompt, payload):
                return json.dumps({
                    "claim_assessments": [],
                    "issues": [],
                    "claims_that_must_not_be_used": [],
                    "safe_wording": [],
                })

        stage = probe.stage_gates(TOPIC, research, FakeLLM())

        self.assertEqual(
            stage["fact_check"]["verdict"], "NEEDS_HUMAN_SOURCE_REVIEW"
        )
        self.assertTrue(stage["fact_check"]["insufficient_evidence"])
        self.assertEqual(
            stage["handoff_research_report"]["status"], "BLOCKED"
        )
        self.assertFalse(stage["script_gate"]["opens"])
        self.assertIn(
            "Insufficient verified evidence", stage["script_gate"]["error"]
        )
        self.assertFalse(stage["produced_script"])
        self.assertFalse(stage["produced_episode"])
        self.assertFalse(stage["published"])

    def test_gate_stage_never_invents_a_fact_checker_verdict(self):
        research = {
            "research_question": TOPIC,
            "key_claims": [],
            "scholarly_sources": [],
            "source_status": "candidate_not_checked",
        }
        stage = probe.stage_gates(TOPIC, research, None)

        self.assertNotEqual(stage["fact_check"]["verdict"], "PASS_WITH_SOURCES")
        self.assertTrue(stage["fact_check"]["source_review_required"])


class TestMainExitContract(unittest.TestCase):
    def test_with_llm_without_a_configured_provider_exits_3(self):
        reachable = {
            name: {"url": entry, "http_status": 200, "reachable": True}
            for name, entry in probe.PROVIDERS.items()
        }
        llm_info = {
            "provider_mode": "hybrid",
            "primary": "deploy",
            "allow_fallback": True,
            "deploy_configured": False,
            "deploy_base_url": "https://api-cdn.deploy.com/api/v1",
            "deploy_model": "deepseek-ai/deepseek-v4.1-flash-1017",
        }

        with patch.object(probe, "probe_reachability", return_value=reachable):
            with patch.object(probe, "build_llm", return_value=(None, llm_info)):
                with patch.object(
                    probe, "stage_retrieval",
                    return_value={
                        "stage": "retrieval", "mode": "live",
                        "fixtures_used": False, "llm_used": False,
                        "topic": TOPIC, "query_core": "Space Silent",
                        "requires_domain_concept": True,
                        "domain_concept_terms": ["vacuum"],
                        "phenomenon_concept_terms": ["sound"],
                        "planned_queries": [TOPIC],
                        "queries_used": [TOPIC], "rounds": [],
                        "planner_status": "DETERMINISTIC_LEXICON",
                        "status": "NO_RELEVANT_SOURCES",
                        "provider_errors": {}, "search_errors": [],
                        "relevant_count": 0, "rejected_count": 8,
                        "relevant_sources": [],
                        "rejected_candidates": [],
                    },
                ):
                    code, printed = _run_main(["--topic", TOPIC, "--with-llm"])

        self.assertEqual(code, 3)
        self.assertIn("LLM_NOT_CONFIGURED", printed)
        self.assertIn("MISSING", printed)
        # The allow_fallback discrepancy must be surfaced, not hidden.
        self.assertIn("allow_fallback is true", printed)


if __name__ == "__main__":
    unittest.main()
