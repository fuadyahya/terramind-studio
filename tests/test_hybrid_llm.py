import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.llm import (
    GeminiClient,
    GeminiError,
    HybridLLMClient,
    LLMError,
    MockLLMClient,
    OllamaClient,
    OllamaError,
)


class HybridLLMTests(unittest.TestCase):
    def test_mock_llm_client(self):
        client = MockLLMClient(default_response='{"answer": "42"}')
        resp = client.chat_json("Test prompt", {"question": "life"})
        self.assertEqual(json.loads(resp), {"answer": "42"})
        self.assertEqual(client.last_metrics["provider"], "mock")
        self.assertEqual(client.last_metrics["status"], "SUCCESS")
        self.assertEqual(client.last_metrics["total_tokens"], 125)

    def test_mock_failure_mode(self):
        client = MockLLMClient()
        client.should_fail = True
        with self.assertRaises(LLMError):
            client.chat_json("prompt", {})
        self.assertEqual(client.last_metrics["status"], "FAILED")

    def test_ollama_timeout_records_failed_metric(self):
        client = OllamaClient({"timeout_seconds": 2})

        with patch(
            "core.llm.urllib.request.urlopen",
            side_effect=TimeoutError("simulated timeout"),
        ):
            with self.assertRaisesRegex(OllamaError, "timed out"):
                client.chat_json("prompt", {})

        self.assertEqual(client.last_metrics["status"], "FAILED")
        self.assertIn("timed out", client.last_metrics["error"])

    def test_ollama_http_error_is_reported(self):
        client = OllamaClient({})
        http_error = urllib.error.HTTPError(
            "http://localhost:11434/api/chat",
            500,
            "Internal Server Error",
            None,
            None,
        )

        with patch(
            "core.llm.urllib.request.urlopen",
            side_effect=http_error,
        ):
            with self.assertRaisesRegex(OllamaError, "HTTP 500"):
                client.chat_json("prompt", {})

        self.assertEqual(client.last_metrics["status"], "FAILED")
        self.assertIn("HTTP 500", client.last_metrics["error"])

    def test_ollama_malformed_response_is_reported(self):
        client = OllamaClient({})
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b"not valid json"

        with patch(
            "core.llm.urllib.request.urlopen",
            return_value=response,
        ):
            with self.assertRaisesRegex(OllamaError, "malformed"):
                client.chat_json("prompt", {})

        self.assertEqual(client.last_metrics["status"], "FAILED")


    def test_gemini_client_configuration(self):
        # Without API key
        old_key = os.environ.pop("GEMINI_API_KEY", None)
        try:
            client = GeminiClient({})
            self.assertFalse(client.is_configured())
            with self.assertRaises(GeminiError):
                client.chat_json("prompt", {})

            # With API key
            client_configured = GeminiClient({"api_key": "test_key", "model": "gemini-3.8-flash"})
            self.assertTrue(client_configured.is_configured())
            self.assertEqual(client_configured.default_model, "gemini-3.8-flash")
            self.assertEqual(client_configured.lite_model, "gemini-3.5-flash-lite")
        finally:
            if old_key is not None:
                os.environ["GEMINI_API_KEY"] = old_key

    def test_hybrid_llm_mock_routing(self):
        hybrid = HybridLLMClient({"provider": "mock"})
        hybrid.mock.default_response = '{"routing": "mock_success"}'
        res = hybrid.chat_json("system", {"user": "hi"})
        self.assertEqual(json.loads(res), {"routing": "mock_success"})
        self.assertEqual(hybrid.last_metrics["provider"], "mock")

    def test_hybrid_fallback_to_mock_when_gemini_fails(self):
        hybrid = HybridLLMClient({
            "provider": "hybrid",
            "gemini": {"api_key": "dummy_key", "timeout_seconds": 1, "max_retries": 1},
            "allow_fallback": True,
        })
        # Simulate gemini failing by pointing to a mock client that fails, but fallback succeeds
        def failing_gemini(prompt, payload, model=None):
            raise GeminiError(
                "Simulated Gemini network failure",
                category="network",
                retryable=True,
            )

        hybrid.gemini.chat_json = failing_gemini

        # Point ollama to a mock success
        hybrid.ollama.chat_json = lambda prompt, payload, model=None: '{"status": "ollama_fallback_ok"}'
        hybrid.ollama._record_metric("ollama", "qwen2.5:1.5b", 25.0, 50, 50, "SUCCESS")

        res = hybrid.chat_json("system", {"test": "fallback"})
        self.assertEqual(json.loads(res), {"status": "ollama_fallback_ok"})
        self.assertEqual(hybrid.last_metrics["status"], "FALLBACK")

    def test_fallback_when_gemini_not_configured(self):
        # Gemini unavailable, fallback enabled: Ollama must be used.
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            hybrid = HybridLLMClient({
                "provider": "hybrid",
                "allow_fallback": True,
                "gemini": {"api_key": ""},
                "ollama": {"model": "qwen2.5:3b"},
            })

        calls = []
        def fake_ollama(prompt, payload, model=None):
            calls.append((prompt, payload, model))
            hybrid.ollama._record_metric(
                "ollama", "qwen2.5:3b", 20.0, 10, 5, "SUCCESS"
            )
            return '{"status": "fallback_ok"}'

        hybrid.ollama.chat_json = fake_ollama

        result = hybrid.chat_json("system", {"test": True})

        self.assertEqual(json.loads(result), {"status": "fallback_ok"})
        self.assertEqual(len(calls), 1)
        self.assertIsNone(calls[0][2])
        self.assertEqual(hybrid.last_metrics["provider"], "ollama")
        self.assertEqual(hybrid.last_metrics["model"], "qwen2.5:3b")
        self.assertEqual(hybrid.last_metrics["status"], "FALLBACK")

    def test_no_fallback_when_gemini_not_configured_and_disabled(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            hybrid = HybridLLMClient({
                "provider": "hybrid",
                "allow_fallback": False,
                "gemini": {"api_key": ""},
            })

        calls = []
        hybrid.ollama.chat_json = lambda *args, **kwargs: calls.append(args)

        with self.assertRaises(GeminiError):
            hybrid.chat_json("system", {"test": True})

        self.assertEqual(calls, [])

    def test_no_fallback_when_gemini_fails_and_disabled(self):
        hybrid = HybridLLMClient({
            "provider": "hybrid",
            "allow_fallback": False,
            "gemini": {"api_key": "dummy_key"},
        })

        def failing_gemini(prompt, payload, model=None):
            raise GeminiError("Simulated Gemini failure")

        calls = []
        hybrid.gemini.chat_json = failing_gemini
        hybrid.ollama.chat_json = lambda *args, **kwargs: calls.append(args)

        with self.assertRaisesRegex(GeminiError, "Simulated Gemini failure"):
            hybrid.chat_json("system", {"test": True})

        self.assertEqual(calls, [])


    def test_gemini_http_429_is_retryable(self):
        client = GeminiClient({
            "api_key": "test_key",
            "max_retries": 2,
        })

        error = urllib.error.HTTPError(
            "https://example.com",
            429,
            "Too Many Requests",
            None,
            None,
        )

        with patch("core.llm.urllib.request.urlopen", side_effect=error) as mocked:
            with patch("core.llm.time.sleep"):
                with self.assertRaises(GeminiError) as context:
                    client.chat_json("prompt", {})

        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(context.exception.category, "rate_limit")
        self.assertTrue(context.exception.retryable)
        self.assertEqual(context.exception.status_code, 429)
        self.assertEqual(client.last_metrics["status"], "FAILED")

    def test_gemini_http_401_is_not_retryable(self):
        client = GeminiClient({
            "api_key": "test_key",
            "max_retries": 3,
        })

        error = urllib.error.HTTPError(
            "https://example.com",
            401,
            "Unauthorized",
            None,
            None,
        )

        with patch("core.llm.urllib.request.urlopen", side_effect=error) as mocked:
            with self.assertRaises(GeminiError) as context:
                client.chat_json("prompt", {})

        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(context.exception.category, "authentication")
        self.assertFalse(context.exception.retryable)
        self.assertEqual(context.exception.status_code, 401)
        self.assertEqual(client.last_metrics["status"], "FAILED")

    def test_gemini_missing_api_key_is_configuration_error(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            client = GeminiClient({"api_key": ""})

        with self.assertRaises(GeminiError) as context:
            client.chat_json("prompt", {})

        self.assertEqual(context.exception.category, "configuration")
        self.assertFalse(context.exception.retryable)
        self.assertEqual(client.last_metrics["status"], "FAILED")

    def test_hybrid_does_not_fallback_on_authentication_error(self):
        hybrid = HybridLLMClient({
            "provider": "hybrid",
            "allow_fallback": True,
            "gemini": {"api_key": "dummy_key"},
        })

        calls = []

        def failing_gemini(prompt, payload, model=None):
            raise GeminiError(
                "Unauthorized",
                category="authentication",
                retryable=False,
                status_code=401,
            )

        hybrid.gemini.chat_json = failing_gemini
        hybrid.ollama.chat_json = lambda *args, **kwargs: calls.append(args)

        with self.assertRaisesRegex(GeminiError, "Unauthorized"):
            hybrid.chat_json("system", {"test": True})

        self.assertEqual(calls, [])

    def test_hybrid_fallback_preserves_gemini_error_metrics(self):
        hybrid = HybridLLMClient({
            "provider": "hybrid",
            "allow_fallback": True,
            "gemini": {"api_key": "dummy_key"},
            "ollama": {"model": "qwen2.5:3b"},
        })

        def failing_gemini(prompt, payload, model=None):
            raise GeminiError(
                "Gemini service unavailable",
                category="service_unavailable",
                retryable=True,
                status_code=503,
            )

        def successful_ollama(prompt, payload, model=None):
            hybrid.ollama._record_metric(
                "ollama", "qwen2.5:3b", 20.0, 10, 5, "SUCCESS"
            )
            return '{"status": "fallback_ok"}'

        hybrid.gemini.chat_json = failing_gemini
        hybrid.ollama.chat_json = successful_ollama

        result = hybrid.chat_json("system", {"test": True})

        self.assertEqual(json.loads(result), {"status": "fallback_ok"})
        self.assertEqual(hybrid.last_metrics["status"], "FALLBACK")
        self.assertEqual(hybrid.last_metrics["primary_provider"], "gemini")
        self.assertEqual(hybrid.last_metrics["fallback_provider"], "ollama")
        self.assertEqual(
            hybrid.last_metrics["primary_error_category"],
            "service_unavailable",
        )
        self.assertIn("service unavailable", hybrid.last_metrics["primary_error"])
        self.assertEqual(
            hybrid.last_metrics["primary_error_status_code"], 503
        )

    def test_hybrid_fallback_failure_preserves_both_provider_errors(self):
        hybrid = HybridLLMClient({
            "provider": "hybrid",
            "allow_fallback": True,
            "gemini": {"api_key": "dummy_key"},
            "ollama": {"model": "qwen2.5:3b"},
        })

        def failing_gemini(prompt, payload, model=None):
            raise GeminiError(
                "Gemini service unavailable",
                category="service_unavailable",
                retryable=True,
                status_code=503,
            )

        # Seed stale metrics to ensure the failure is explicitly recorded.
        hybrid.ollama._record_metric(
            "ollama", "qwen2.5:3b", 10.0, 5, 5, "SUCCESS"
        )

        def failing_ollama(prompt, payload, model=None):
            raise OllamaError("Ollama connection refused")

        hybrid.gemini.chat_json = failing_gemini
        hybrid.ollama.chat_json = failing_ollama

        history_before = len(hybrid.metrics_history)

        with self.assertRaisesRegex(OllamaError, "connection refused"):
            hybrid.chat_json("system", {"test": True})

        self.assertEqual(hybrid.last_metrics["status"], "FAILED")
        self.assertEqual(hybrid.last_metrics["primary_provider"], "gemini")
        self.assertEqual(hybrid.last_metrics["fallback_provider"], "ollama")
        self.assertEqual(
            hybrid.last_metrics["primary_error_category"],
            "service_unavailable",
        )
        self.assertEqual(
            hybrid.last_metrics["primary_error_status_code"], 503
        )
        self.assertIn(
            "Gemini service unavailable",
            hybrid.last_metrics["primary_error"],
        )
        self.assertIn(
            "Ollama connection refused",
            hybrid.last_metrics["fallback_error"],
        )
        self.assertEqual(
            len(hybrid.metrics_history), history_before + 1
        )
        self.assertEqual(
            hybrid.metrics_history[-1]["status"], "FAILED"
        )

    def test_model_routing_resolution(self):
        hybrid = HybridLLMClient({
            "gemini": {
                "model": "gemini-3.8-flash",
                "lite_model": "gemini-3.5-flash-lite",
                "reasoning_model": "gemini-4-argon",
            },
            "model_routing": {
                "Trend Scout": "lite",
                "SEO & Publisher": "lite",
                "Growth Analyst": "lite",
                "Researcher": "standard",
                "Fact Checker": "standard",
                "Scriptwriter": "standard",
                "Creative Director": "standard",
                "Quality Controller": "standard",
                "Gemini Scientific Reviewer": "reasoning",
            }
        })
        for lite_role in ("Trend Scout", "SEO & Publisher", "Growth Analyst"):
            model, tier = hybrid._resolve_model(lite_role)
            self.assertEqual(model, "gemini-3.5-flash-lite")
            self.assertEqual(tier, "lite")

        for std_role in ("Researcher", "Fact Checker", "Scriptwriter", "Creative Director", "Quality Controller", "Unlisted Agent"):
            model_std, tier_std = hybrid._resolve_model(std_role)
            self.assertEqual(model_std, "gemini-3.8-flash")
            self.assertEqual(tier_std, "standard")

        model_rev, tier_rev = hybrid._resolve_model("Gemini Scientific Reviewer")
        self.assertEqual(model_rev, "gemini-4-argon")
        self.assertEqual(tier_rev, "reasoning")

        # Exact role matching: case/substring variants do NOT match "reasoning" or "lite"
        for non_exact in ("gemini scientific reviewer", "Scientific Reviewer", "trend scout", "", None):
            m_ne, t_ne = hybrid._resolve_model(non_exact)
            self.assertEqual(m_ne, "gemini-3.8-flash")
            self.assertEqual(t_ne, "standard")

    def test_argon_reasoning_tier_execution_and_no_silent_tier_fallback(self):
        hybrid = HybridLLMClient({
            "provider": "hybrid",
            "primary": "gemini",
            "allow_fallback": False,
            "gemini": {
                "api_key": "dummy_key",
                "model": "gemini-3.8-flash",
                "lite_model": "gemini-3.5-flash-lite",
                "reasoning_model": "gemini-4-argon",
            },
            "model_routing": {
                "Gemini Scientific Reviewer": "reasoning",
                "Fact Checker": "standard",
            },
        })
        called_models = []

        def fake_gemini_chat(prompt, payload, model=None):
            called_models.append(model)
            hybrid.gemini._record_metric("gemini", model or "unknown", 42.0, 100, 50, "SUCCESS")
            return '{"overall_verdict": "PASSED"}'

        hybrid.gemini.chat_json = fake_gemini_chat
        hybrid.set_agent_context("Gemini Scientific Reviewer")
        out = hybrid.chat_json("system", {"claim": "test"})
        self.assertEqual(json.loads(out)["overall_verdict"], "PASSED")
        self.assertEqual(called_models, ["gemini-4-argon"])
        self.assertEqual(hybrid.last_metrics["model"], "gemini-4-argon")
        self.assertEqual(hybrid.last_metrics["agent_role"], "Gemini Scientific Reviewer")

        # Verify failure on gemini-4-argon NEVER silently falls back to gemini-3.8-flash or Ollama
        fallback_calls = []
        hybrid.ollama.chat_json = lambda *a, **k: fallback_calls.append(("ollama", a, k))

        def failing_argon(prompt, payload, model=None):
            called_models.append(model)
            raise GeminiError("HTTP 429 limit: 0 for gemini-4-argon", category="rate_limit", retryable=True, status_code=429)

        hybrid.gemini.chat_json = failing_argon
        with self.assertRaises(GeminiError):
            hybrid.chat_json("system", {"claim": "test"})
        self.assertEqual(called_models[-1], "gemini-4-argon")
        self.assertEqual(fallback_calls, [])

    def test_metrics_summary(self):
        hybrid = HybridLLMClient({"provider": "mock"})
        hybrid.chat_json("s1", {})
        hybrid.chat_json("s2", {})
        summary = hybrid.get_summary_metrics()
        self.assertEqual(summary["total_calls"], 2)
        self.assertEqual(summary["total_tokens"], 250)
        self.assertGreater(summary["avg_latency_ms"], 0.0)


if __name__ == "__main__":
    unittest.main()
