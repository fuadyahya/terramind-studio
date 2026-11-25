"""Phase 1 AI Core regression and contract tests.

Covers:
  - Explicit multi-provider selection (Gemini Free Tier, DeepSeek Deploy, Ollama)
  - Zero silent provider switching & fail-closed invalid provider handling
  - GeminiClient hardening (MAX_TOKENS -> GeminiTruncatedError, safety block,
    thought-part filtering, credential redaction, maxOutputTokens, list_models,
    check_health)
  - OllamaClient nested config & env handling + health diagnostics
  - Cross-provider truncation recovery in Scriptwriter (Gemini + Deploy + Ollama)
  - Multi-provider readiness & production record classification
  - Agent provenance traceability across StudioDirector handoffs
  - Robust JSON response parsing (fenced blocks in prose, trailing braces)
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.scriptwriter import Scriptwriter  # noqa: E402
from core import production_readiness as readiness  # noqa: E402
from core.director import StudioDirector  # noqa: E402
from core.llm import (  # noqa: E402
    DeployClient,
    DeployTruncatedError,
    GeminiClient,
    GeminiError,
    GeminiTruncatedError,
    HybridLLMClient,
    LLMError,
    LLMTruncatedError,
    OllamaClient,
    TruncatedResponseError,
    resolve_llm_selection,
)
from core.production_record import DEMO, LIVE, classify_record, llm_record  # noqa: E402
from core.utils import load_settings, parse_json_response  # noqa: E402


def _mock_http_json(payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.__enter__.return_value = resp
    resp.status = 200
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    return resp


class ExplicitProviderSelectionTests(unittest.TestCase):
    def test_explicit_provider_gemini_overrides_primary_deploy(self):
        """Regression: provider='gemini' must NEVER silently route to deploy."""
        with patch.dict(os.environ, {"GEMINI_API_KEY": "g-key", "DEPLOY_API_KEY": "d-key"}, clear=False):
            client = HybridLLMClient({
                "provider": "gemini",
                "primary": "deploy",
                "allow_fallback": False,
            })
        primary, label = client._select_primary()
        self.assertEqual(label, "gemini")
        self.assertIsInstance(primary, GeminiClient)
        self.assertEqual(client.active_provider, "gemini")

    def test_explicit_provider_deploy_overrides_primary_gemini(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "g-key", "DEPLOY_API_KEY": "d-key"}, clear=False):
            client = HybridLLMClient({
                "provider": "deploy",
                "primary": "gemini",
                "allow_fallback": False,
            })
        primary, label = client._select_primary()
        self.assertEqual(label, "deploy")
        self.assertIsInstance(primary, DeployClient)
        self.assertEqual(client.active_provider, "deploy")

    def test_env_override_selects_provider_explicitly(self):
        cfg = load_settings(ROOT / "config" / "settings.json")["llm"]
        sel_ollama = resolve_llm_selection(cfg, env={"TERRAMIND_LLM_PROVIDER": "ollama"})
        self.assertEqual(sel_ollama["active_provider"], "ollama")
        self.assertEqual(sel_ollama["selected_via"], "env")
        self.assertEqual(sel_ollama["model"], "qwen2.5:3b")

        sel_deploy = resolve_llm_selection(
            cfg, env={"TERRAMIND_LLM_PROVIDER": "deploy", "DEPLOY_API_KEY": "secret-test"}
        )
        self.assertEqual(sel_deploy["active_provider"], "deploy")
        self.assertTrue(sel_deploy["api_key_present"])
        self.assertEqual(sel_deploy["model"], "deepseek-ai/deepseek-v4.1-flash-1017")

    def test_invalid_provider_or_primary_fails_closed(self):
        with self.assertRaises(LLMError):
            resolve_llm_selection({"provider": "unknown_cloud"}, env={})
        with self.assertRaises(LLMError):
            resolve_llm_selection({"provider": "hybrid", "primary": "mystery"}, env={})
        with self.assertRaises(LLMError):
            resolve_llm_selection({"provider": "hybrid"}, env={"TERRAMIND_LLM_PROVIDER": "bogus"})

    def test_ollama_client_handles_outer_llm_config_dict(self):
        """Regression: passing outer llm dict must preserve ollama sub-config."""
        llm_cfg = load_settings(ROOT / "config" / "settings.json")["llm"]
        with patch.dict(os.environ, {"OLLAMA_MODEL": "", "OLLAMA_BASE_URL": ""}, clear=False):
            client = OllamaClient(llm_cfg)
        self.assertEqual(client.model, "qwen2.5:3b")
        self.assertEqual(client.timeout, 900)
        self.assertEqual(client.num_predict, 1600)
        self.assertIn("Scriptwriter", client.generation_limits)
        self.assertEqual(client.generation_limits["Scriptwriter"]["num_predict"], 2304)


class GeminiHardeningTests(unittest.TestCase):
    def test_max_tokens_raises_gemini_truncated_error(self):
        client = GeminiClient({"api_key": "test-g-key", "max_retries": 3})
        payload = {
            "candidates": [{
                "finishReason": "MAX_TOKENS",
                "content": {"parts": [{"text": '{"incomplete": '}]},
            }],
            "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 100},
        }
        with patch("core.llm.urllib.request.urlopen", return_value=_mock_http_json(payload)) as m:
            with self.assertRaises(GeminiTruncatedError) as ctx:
                client.chat_json("sys", {"a": 1})
        self.assertEqual(m.call_count, 1, "Truncated generation must not be retried unchanged")
        self.assertIsInstance(ctx.exception, TruncatedResponseError)
        self.assertEqual(ctx.exception.category, "truncated")
        self.assertFalse(ctx.exception.retryable)

    def test_safety_block_raises_non_retryable_gemini_error(self):
        client = GeminiClient({"api_key": "test-g-key", "max_retries": 3})
        payload = {"promptFeedback": {"blockReason": "SAFETY"}, "candidates": []}
        with patch("core.llm.urllib.request.urlopen", return_value=_mock_http_json(payload)) as m:
            with self.assertRaises(GeminiError) as ctx:
                client.chat_json("sys", {"a": 1})
        self.assertEqual(m.call_count, 1)
        self.assertEqual(ctx.exception.category, "safety_blocked")
        self.assertFalse(ctx.exception.retryable)

    def test_multipart_response_skips_thought_parts_and_tracks_identity(self):
        client = GeminiClient({"api_key": "test-g-key", "max_tokens": 512})
        client.set_agent_context("Fact Checker")
        payload = {
            "candidates": [{
                "finishReason": "STOP",
                "content": {
                    "parts": [
                        {"thought": True, "text": "internal reasoning"},
                        {"text": '{"verdict": '},
                        {"text": '"PASS_WITH_SOURCES"}'},
                    ]
                },
            }],
            "usageMetadata": {"promptTokenCount": 80, "candidatesTokenCount": 25},
        }
        captured_req = {}

        def fake_open(req, timeout=None):
            captured_req["body"] = json.loads(req.data.decode("utf-8"))
            captured_req["headers"] = dict(req.header_items())
            return _mock_http_json(payload)

        with patch("core.llm.urllib.request.urlopen", side_effect=fake_open):
            out = client.chat_json("sys", {"claim": "water boils"})

        self.assertEqual(json.loads(out), {"verdict": "PASS_WITH_SOURCES"})
        self.assertEqual(captured_req["body"]["generationConfig"]["maxOutputTokens"], 512)
        self.assertEqual(client.last_metrics["provider"], "gemini")
        self.assertEqual(client.last_metrics["agent_role"], "Fact Checker")
        self.assertEqual(client.last_metrics["finish_reason"], "STOP")
        self.assertEqual(client.get_summary_metrics()["models_used"], [client.default_model])

    def test_gemini_api_key_is_redacted_from_errors(self):
        secret = "AIza" + "SyDummyKeyNeverLeak" + "123456"
        client = GeminiClient({"api_key": secret, "max_retries": 1})
        err = urllib.error.HTTPError(
            f"https://example.test?key={secret}",
            403,
            "Forbidden",
            None,
            io.BytesIO(f"bad key {secret}".encode("utf-8")),
        )
        with patch("core.llm.urllib.request.urlopen", side_effect=err):
            with self.assertRaises(GeminiError) as ctx:
                client.chat_json("sys", {"x": 1})
        self.assertNotIn(secret, str(ctx.exception))
        self.assertNotIn(secret, str(client.last_metrics.get("error", "")))

    def test_gemini_list_models_and_health_check(self):
        client = GeminiClient({"api_key": "test-g-key", "model": "gemini-3.8-flash"})
        catalog = {
            "models": [
                {"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
            ]
        }
        with patch("core.llm.urllib.request.urlopen", return_value=_mock_http_json(catalog)):
            health = client.check_health(verify_model=True)
        self.assertTrue(health["healthy"])
        self.assertTrue(health["model_available"])
        self.assertTrue(health["lite_model_available"])
        self.assertEqual(health["available_models_count"], 2)


class CrossProviderTruncationRecoveryTests(unittest.TestCase):
    def _valid_script_json(self) -> str:
        narration = " ".join(["space"] * 120 + ["vacuum"] * 120 + ["sound"] * 50)
        return json.dumps({
            "title": "Why Is Space Silent?",
            "hook": "In space, no sound wave can travel.",
            "narration": narration,
            "closing_line": "Space stays silent because sound needs matter.",
            "word_count": 290,
            "pronunciation_notes": [],
        })

    def test_scriptwriter_recovers_from_gemini_and_deploy_truncation(self):
        for exc_cls in (GeminiTruncatedError, DeployTruncatedError, LLMTruncatedError):
            with self.subTest(error=exc_cls.__name__):
                calls = []
                valid = self._valid_script_json()

                class FakeLLM:
                    def set_agent_context(self, _role):
                        pass

                    def chat_json(self, _sys, _payload, model=None):
                        calls.append(1)
                        if len(calls) == 1:
                            raise exc_cls("cut off at token limit")
                        return valid

                writer = Scriptwriter(FakeLLM(), demo=False)
                out = writer.execute({
                    "topic": "Why Is Space Silent?",
                    "idea": {"topic": "Why Is Space Silent?"},
                    "research": {
                        "key_claims": [{
                            "claim": "Sound waves require a material medium to propagate.",
                            "research_classification": "EVIDENCE_BACKED",
                            "evidence_source_ids": ["openalex:W1"],
                        }]
                    },
                    "fact_check": {"verdict": "PASS_WITH_SOURCES", "claim_assessments": []},
                })
                self.assertEqual(len(calls), 2)
                self.assertTrue(out.get("truncation_recovery"))


class MultiProviderReadinessAndRecordTests(unittest.TestCase):
    def test_readiness_supports_explicit_ollama_and_deploy_selection(self):
        settings = load_settings(ROOT / "config" / "settings.json")
        binaries = {"ffmpeg": "/usr/bin/ffmpeg", "ffprobe": "/usr/bin/ffprobe",
                    "pocket-tts": "/usr/local/bin/pocket-tts"}
        probes = {
            "ollama": (True, "reachable (HTTP 200)"),
            "deploy": (True, "reachable (HTTP 200)"),
            "openalex": (True, "reachable (HTTP 200)"),
            "crossref": (True, "reachable (HTTP 200)"),
            "hf_hub": (True, "reachable (HTTP 200)"),
        }
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(readiness.shutil, "which", side_effect=lambda n: binaries.get(n)), \
             patch.object(readiness, "_probe_all", side_effect=lambda urls, _t: {k: probes[k] for k in urls}):
            r_ollama = readiness.check_readiness(
                settings, Path(tmp), env={"TERRAMIND_LLM_PROVIDER": "ollama"}
            )
            self.assertTrue(r_ollama.ready, r_ollama.blockers)
            self.assertIn("ollama_model", r_ollama.satisfied_keys)
            self.assertIn("ollama_endpoint", r_ollama.satisfied_keys)

            r_deploy = readiness.check_readiness(
                settings, Path(tmp),
                env={"TERRAMIND_LLM_PROVIDER": "deploy", "DEPLOY_API_KEY": "fake-deploy-key"},
            )
            self.assertTrue(r_deploy.ready, r_deploy.blockers)
            self.assertIn("deploy_api_key", r_deploy.satisfied_keys)
            self.assertIn("deploy_endpoint", r_deploy.satisfied_keys)

    def test_classify_record_accepts_gemini_and_ollama_when_consistent(self):
        for provider in ("gemini", "deploy", "ollama"):
            record = {
                "llm": {
                    "demo_agents": False,
                    "real_llm_call_occurred": True,
                    "real_calls_made": 5,
                    "active_provider": provider,
                    "primary": provider,
                    "providers_used": [provider],
                    "allow_fallback": False,
                },
                "research": {"live_performed": True, "source_ids": ["openalex:W1"]},
                "fact_check": {"real_evidence_assessed": True, "claims_assessed_count": 3},
                "audio": {"backend": "pocket_tts", "fixture_audio_used": False, "all_takes_present": True},
                "render": {"exists": True, "hash_matches_report": True},
                "qa": {"technical_status": "PASSED", "creative_status": "PASSED"},
            }
            mode, is_real, reasons = classify_record(record)
            self.assertEqual(mode, LIVE, f"{provider}: {reasons}")
            self.assertTrue(is_real)


class AgentProvenanceHandoffTests(unittest.TestCase):
    def test_studio_director_records_agent_provenance_on_every_handoff(self):
        settings = load_settings(ROOT / "config" / "settings.json")
        settings["database"] = {"enabled": False}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "logs").mkdir()
            (root / "outputs").mkdir()
            director = StudioDirector(ROOT=root, settings=settings, db=None)
            result = director.run(topic="Why is space silent?", pillar="science", demo=True)
            job_dir = Path(result.get("job_dir") or result.get("job_directory") or next((root / "outputs").iterdir()))
            handoff = json.loads((job_dir / "handoff_validation.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(handoff["reports"]), 6)
            for rep in handoff["reports"]:
                prov = rep.get("provenance")
                self.assertIsInstance(prov, dict, f"Missing provenance on stage {rep.get('stage')}")
                self.assertTrue(prov.get("agent_id"))
                self.assertTrue(prov.get("agent_role"))
                self.assertTrue(prov.get("agent_class"))
                self.assertEqual(prov.get("provider"), "demo")
                self.assertTrue(prov.get("executed_at"))


class RobustJsonParsingTests(unittest.TestCase):
    def test_parses_fenced_json_inside_prose(self):
        raw = 'Here is your structured output:\n```json\n{"ok": true, "count": 2}\n```\nNote: {extra text}'
        self.assertEqual(parse_json_response(raw), {"ok": True, "count": 2})

    def test_parses_json_followed_by_prose_with_braces(self):
        raw = '{"verdict": "PASS"} (see {notes} for details)'
        self.assertEqual(parse_json_response(raw), {"verdict": "PASS"})

    def test_rejects_truncated_json(self):
        with self.assertRaises(ValueError):
            parse_json_response('{"verdict": "PASS", "items": [1, 2')


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
