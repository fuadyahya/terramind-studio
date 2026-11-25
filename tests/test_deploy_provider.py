"""P0 regression tests: Deploy Models (DeepSeek V4.1 Flash) provider.

Covers the OpenAI-compatible DeployClient contract (request shape, env-driven
configuration, credential redaction, token metrics, retry/timeout handling,
truncation rejection) and HybridLLMClient routing with deploy as the
configurable primary provider and Ollama as fallback.

All HTTP is mocked; no live API calls are made and no real key is required.
"""
import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.llm import (  # noqa: E402
    DeployClient,
    DeployError,
    DeployTruncatedError,
    GeminiError,
    HybridLLMClient,
)

TEST_KEY = "dk-test-SECRET-VALUE-123"


def _ok_response(content='{"ok": true}', *, prompt_tokens=11, completion_tokens=7,
                 finish_reason="stop", usage=True):
    body = {
        "choices": [
            {"message": {"role": "assistant", "content": content},
             "finish_reason": finish_reason}
        ],
    }
    if usage:
        body["usage"] = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        }
    raw = json.dumps(body).encode("utf-8")

    class _Resp:
        status = 200

        def read(self):
            return raw

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    return _Resp()


def _http_error(code, reason="Error", body=b""):
    return urllib.error.HTTPError(
        "https://api-cdn.deploy.com/api/v1/chat/completions",
        code, reason, None, io.BytesIO(body),
    )


class _Recorder:
    """Fake urlopen: records requests, replays queued outcomes."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []
        self.timeouts = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _deploy_env(**extra):
    env = {"DEPLOY_API_KEY": TEST_KEY}
    env.update(extra)
    return patch.dict(os.environ, env, clear=False)


class DeployClientConfigTests(unittest.TestCase):
    def test_defaults_match_mission_contract(self):
        with patch.dict(os.environ, {"DEPLOY_API_KEY": ""}, clear=False):
            client = DeployClient({})
        self.assertEqual(client.base_url, "https://api-cdn.deploy.com/api/v1")
        self.assertEqual(client.default_model, "deepseek-ai/deepseek-v4.1-flash-1017")
        self.assertEqual(client.lite_model, client.default_model)
        self.assertFalse(client.is_configured())

    def test_env_overrides_win_over_config(self):
        with patch.dict(os.environ, {
            "DEPLOY_API_KEY": TEST_KEY,
            "DEPLOY_BASE_URL": "https://example.test/api/v1/",
            "DEPLOY_MODEL": "deepseek-ai/custom-model",
            "DEPLOY_LITE_MODEL": "deepseek-ai/lite-model",
        }, clear=False):
            client = DeployClient({
                "base_url": "https://config.invalid/v1",
                "model": "config-model",
                "lite_model": "config-lite",
            })
        self.assertEqual(client.base_url, "https://example.test/api/v1")  # trailing slash stripped
        self.assertEqual(client.default_model, "deepseek-ai/custom-model")
        self.assertEqual(client.lite_model, "deepseek-ai/lite-model")
        self.assertTrue(client.is_configured())

    def test_config_used_when_env_absent(self):
        with patch.dict(os.environ, {
            "DEPLOY_API_KEY": TEST_KEY,
            "DEPLOY_BASE_URL": "",
            "DEPLOY_MODEL": "",
        }, clear=False):
            client = DeployClient({
                "base_url": "https://config.example/api/v1",
                "model": "config-model",
            })
        self.assertEqual(client.base_url, "https://config.example/api/v1")
        self.assertEqual(client.default_model, "config-model")

    def test_api_key_never_read_from_config(self):
        # Credential must come only from the environment; a committed
        # settings file can never smuggle a key into the client.
        with patch.dict(os.environ, {"DEPLOY_API_KEY": ""}, clear=False):
            client = DeployClient({"api_key": "leaked-in-config"})
        self.assertFalse(client.is_configured())

    def test_unconfigured_call_fails_closed_with_metric(self):
        with patch.dict(os.environ, {"DEPLOY_API_KEY": ""}, clear=False):
            client = DeployClient({})
            with self.assertRaises(DeployError) as ctx:
                client.chat_json("prompt", {})
        self.assertEqual(ctx.exception.category, "configuration")
        self.assertFalse(ctx.exception.retryable)
        self.assertEqual(client.last_metrics["status"], "FAILED")
        self.assertEqual(client.last_metrics["provider"], "deploy")


class DeployClientRequestTests(unittest.TestCase):
    def test_request_shape_is_openai_compatible(self):
        recorder = _Recorder([_ok_response('{"answer": 42}')])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({"temperature": 0.4, "timeout_seconds": 33})
            out = client.chat_json("SYS PROMPT", {"question": "life"}, model=None)

        self.assertEqual(json.loads(out), {"answer": 42})
        req = recorder.requests[0]
        self.assertEqual(req.full_url, "https://api-cdn.deploy.com/api/v1/chat/completions")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.get_header("Authorization"), f"Bearer {TEST_KEY}")
        self.assertNotIn(TEST_KEY, req.full_url)
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["model"], "deepseek-ai/deepseek-v4.1-flash-1017")
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertFalse(body["stream"])
        self.assertEqual(body["temperature"], 0.4)
        self.assertEqual(body["messages"][0], {"role": "system", "content": "SYS PROMPT"})
        self.assertEqual(body["messages"][1]["role"], "user")
        self.assertEqual(json.loads(body["messages"][1]["content"]), {"question": "life"})
        self.assertNotIn("max_tokens", body)
        self.assertEqual(recorder.timeouts[0], 33)

    def test_explicit_model_and_max_tokens(self):
        recorder = _Recorder([_ok_response()])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({"max_tokens": 2048})
            client.chat_json("s", {}, model="deepseek-ai/other")
        body = json.loads(recorder.requests[0].data.decode("utf-8"))
        self.assertEqual(body["model"], "deepseek-ai/other")
        self.assertEqual(body["max_tokens"], 2048)

    def test_success_records_token_metrics(self):
        recorder = _Recorder([_ok_response(prompt_tokens=120, completion_tokens=45)])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({})
            client.chat_json("s", {})
        m = client.last_metrics
        self.assertEqual(m["provider"], "deploy")
        self.assertEqual(m["model"], "deepseek-ai/deepseek-v4.1-flash-1017")
        self.assertEqual(m["status"], "SUCCESS")
        self.assertEqual(m["input_tokens"], 120)
        self.assertEqual(m["output_tokens"], 45)
        self.assertEqual(m["total_tokens"], 165)
        self.assertIsNone(m["error"])

    def test_missing_usage_is_tolerated(self):
        recorder = _Recorder([_ok_response(usage=False)])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({})
            client.chat_json("s", {})
        self.assertEqual(client.last_metrics["status"], "SUCCESS")
        self.assertEqual(client.last_metrics["total_tokens"], 0)


class DeployClientFailureTests(unittest.TestCase):
    def test_rate_limit_retries_with_backoff_then_succeeds(self):
        recorder = _Recorder([
            _http_error(429, "Too Many Requests", b'{"error":"slow down"}'),
            _ok_response('{"ok": true}'),
        ])
        sleeps = []
        with _deploy_env(), \
                patch("core.llm.urllib.request.urlopen", recorder), \
                patch("core.llm.time.sleep", sleeps.append):
            client = DeployClient({"max_retries": 3})
            out = client.chat_json("s", {})
        self.assertEqual(json.loads(out), {"ok": True})
        self.assertEqual(len(recorder.requests), 2)
        self.assertEqual(sleeps, [1.0])
        self.assertEqual(client.last_metrics["status"], "SUCCESS")

    def test_service_unavailable_exhausts_retries(self):
        recorder = _Recorder([_http_error(503, "Service Unavailable")])
        sleeps = []
        with _deploy_env(), \
                patch("core.llm.urllib.request.urlopen", recorder), \
                patch("core.llm.time.sleep", sleeps.append):
            client = DeployClient({"max_retries": 3})
            with self.assertRaises(DeployError) as ctx:
                client.chat_json("s", {})
        self.assertEqual(len(recorder.requests), 3)
        self.assertEqual(sleeps, [1.0, 2.0])  # exponential backoff
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(ctx.exception.category, "service_unavailable")
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(client.last_metrics["status"], "FAILED")

    def test_authentication_error_is_not_retried(self):
        recorder = _Recorder([_http_error(401, "Unauthorized", b"invalid key")])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({"max_retries": 3})
            with self.assertRaises(DeployError) as ctx:
                client.chat_json("s", {})
        self.assertEqual(len(recorder.requests), 1)
        self.assertFalse(ctx.exception.retryable)
        self.assertEqual(ctx.exception.category, "authentication")

    def test_model_not_found_category(self):
        recorder = _Recorder([_http_error(404, "Not Found")])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({})
            with self.assertRaises(DeployError) as ctx:
                client.chat_json("s", {})
        self.assertEqual(ctx.exception.category, "model_not_found")

    def test_timeout_is_retryable_network_error(self):
        recorder = _Recorder([TimeoutError("timed out")])
        sleeps = []
        with _deploy_env(), \
                patch("core.llm.urllib.request.urlopen", recorder), \
                patch("core.llm.time.sleep", sleeps.append):
            client = DeployClient({"max_retries": 2})
            with self.assertRaises(DeployError) as ctx:
                client.chat_json("s", {})
        self.assertEqual(len(recorder.requests), 2)
        self.assertEqual(ctx.exception.category, "network")
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(client.last_metrics["status"], "FAILED")

    def test_finish_reason_length_rejects_incomplete_generation(self):
        recorder = _Recorder([_ok_response('{"ok": tru', finish_reason="length")])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({"max_retries": 3})
            with self.assertRaises(DeployTruncatedError) as ctx:
                client.chat_json("s", {})
        self.assertEqual(len(recorder.requests), 1)  # never retried unchanged
        self.assertEqual(ctx.exception.category, "truncated")
        self.assertFalse(ctx.exception.retryable)
        self.assertEqual(client.last_metrics["status"], "FAILED")

    def test_empty_content_rejected(self):
        recorder = _Recorder([_ok_response("   ")])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({})
            with self.assertRaises(DeployError) as ctx:
                client.chat_json("s", {})
        self.assertEqual(ctx.exception.category, "empty_response")

    def test_no_choices_rejected(self):
        class _Resp:
            def read(self):
                return b'{"choices": []}'

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        recorder = _Recorder([_Resp()])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({})
            with self.assertRaises(DeployError) as ctx:
                client.chat_json("s", {})
        self.assertEqual(ctx.exception.category, "empty_response")

    def test_malformed_json_body_rejected(self):
        class _Resp:
            def read(self):
                return b"not json at all"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        recorder = _Recorder([_Resp()])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({})
            with self.assertRaises(DeployError) as ctx:
                client.chat_json("s", {})
        self.assertEqual(ctx.exception.category, "unexpected")
        self.assertFalse(ctx.exception.retryable)

    def test_api_key_is_redacted_from_errors_and_metrics(self):
        leaky_body = json.dumps({
            "error": {"message": f"bad request for key {TEST_KEY}"}
        }).encode("utf-8")
        recorder = _Recorder([_http_error(400, "Bad Request", leaky_body)])
        with _deploy_env(), patch("core.llm.urllib.request.urlopen", recorder):
            client = DeployClient({})
            with self.assertRaises(DeployError) as ctx:
                client.chat_json("s", {})
        self.assertNotIn(TEST_KEY, str(ctx.exception))
        self.assertIn("***REDACTED***", str(ctx.exception))
        self.assertNotIn(TEST_KEY, str(client.last_metrics.get("error", "")))


class HybridDeployRoutingTests(unittest.TestCase):
    def _hybrid(self, env_key=TEST_KEY, **overrides):
        cfg = {
            "provider": "deploy",
            "allow_fallback": True,
            "deploy": {"max_retries": 1},
            "ollama": {"model": "qwen2.5:3b"},
        }
        cfg.update(overrides)
        with patch.dict(os.environ, {"DEPLOY_API_KEY": env_key}, clear=False):
            return HybridLLMClient(cfg)

    def test_deploy_mode_uses_deploy_primary(self):
        hybrid = self._hybrid()
        calls = []
        hybrid.deploy.chat_json = lambda s, p, model=None: (
            calls.append(model) or '{"via": "deploy"}'
        )
        hybrid.deploy._record_metric("deploy", "m", 5, 5, 5, "SUCCESS")
        hybrid.gemini.chat_json = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("gemini must not be called"))
        out = hybrid.chat_json("s", {})
        self.assertEqual(json.loads(out), {"via": "deploy"})
        self.assertEqual(hybrid.last_metrics["provider"], "deploy")
        self.assertEqual(hybrid.last_metrics["status"], "SUCCESS")
        self.assertEqual(calls[0], "deepseek-ai/deepseek-v4.1-flash-1017")

    def test_hybrid_mode_honours_primary_deploy(self):
        hybrid = self._hybrid(provider="hybrid", primary="deploy")
        self.assertEqual(hybrid._select_primary()[1], "deploy")

    def test_hybrid_mode_defaults_to_gemini_primary(self):
        hybrid = self._hybrid(provider="hybrid")
        primary, label = hybrid._select_primary()
        self.assertEqual(label, "gemini")
        self.assertIs(primary, hybrid.gemini)

    def test_retryable_deploy_failure_falls_back_to_ollama(self):
        hybrid = self._hybrid()

        def failing_deploy(prompt, payload, model=None):
            raise DeployError(
                "Deploy API HTTP 503: service unavailable",
                category="service_unavailable", retryable=True, status_code=503,
            )

        hybrid.deploy.chat_json = failing_deploy
        hybrid.ollama.chat_json = lambda prompt, payload, model=None: '{"via": "ollama"}'
        hybrid.ollama._record_metric("ollama", "qwen2.5:3b", 25.0, 50, 50, "SUCCESS")

        out = hybrid.chat_json("s", {})
        self.assertEqual(json.loads(out), {"via": "ollama"})
        self.assertEqual(hybrid.last_metrics["status"], "FALLBACK")
        self.assertEqual(hybrid.last_metrics["primary_provider"], "deploy")
        self.assertEqual(hybrid.last_metrics["fallback_provider"], "ollama")
        self.assertEqual(hybrid.last_metrics["primary_error_category"], "service_unavailable")
        self.assertEqual(hybrid.last_metrics["primary_error_status_code"], 503)

    def test_authentication_failure_does_not_fall_back(self):
        hybrid = self._hybrid()

        def auth_failure(prompt, payload, model=None):
            raise DeployError("Deploy API HTTP 401", category="authentication",
                              retryable=False, status_code=401)

        hybrid.deploy.chat_json = auth_failure
        hybrid.ollama.chat_json = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("ollama must not be called on auth failure"))
        with self.assertRaises(DeployError):
            hybrid.chat_json("s", {})

    def test_fallback_disabled_raises_deploy_error(self):
        hybrid = self._hybrid(allow_fallback=False)

        def failing(prompt, payload, model=None):
            raise DeployError("boom", category="service_unavailable",
                              retryable=True, status_code=503)

        hybrid.deploy.chat_json = failing
        with self.assertRaises(DeployError):
            hybrid.chat_json("s", {})

    def test_unconfigured_deploy_falls_back_to_ollama(self):
        hybrid = self._hybrid(env_key="")
        hybrid.ollama.chat_json = lambda prompt, payload, model=None: '{"via": "ollama"}'
        hybrid.ollama._record_metric("ollama", "qwen2.5:3b", 20.0, 10, 5, "SUCCESS")
        out = hybrid.chat_json("s", {})
        self.assertEqual(json.loads(out), {"via": "ollama"})
        self.assertEqual(hybrid.last_metrics["status"], "FALLBACK")
        self.assertEqual(hybrid.last_metrics["primary_provider"], "deploy")
        self.assertEqual(hybrid.last_metrics["primary_error_category"], "configuration")

    def test_unconfigured_deploy_without_fallback_fails_closed(self):
        hybrid = self._hybrid(env_key="", allow_fallback=False)
        with self.assertRaises(DeployError) as ctx:
            hybrid.chat_json("s", {})
        self.assertEqual(ctx.exception.category, "configuration")

    def test_failed_fallback_preserves_both_errors(self):
        hybrid = self._hybrid()

        def failing(prompt, payload, model=None):
            raise DeployError("deploy down", category="network", retryable=True)

        hybrid.deploy.chat_json = failing
        hybrid.ollama.last_metrics = {}

        def failing_ollama(prompt, payload, model=None):
            hybrid.ollama._record_metric("ollama", "qwen2.5:3b", 5, 0, 0, "FAILED", "ollama down")
            raise RuntimeError("ollama down")

        hybrid.ollama.chat_json = failing_ollama
        with self.assertRaises(RuntimeError):
            hybrid.chat_json("s", {})
        self.assertEqual(hybrid.last_metrics["status"], "FAILED")
        self.assertEqual(hybrid.last_metrics["primary_provider"], "deploy")
        self.assertEqual(hybrid.last_metrics["primary_error"], "deploy down")
        self.assertEqual(hybrid.last_metrics["fallback_error"], "ollama down")

    def test_lite_routing_uses_deploy_lite_model(self):
        with patch.dict(os.environ, {"DEPLOY_LITE_MODEL": "deepseek-ai/lite"}, clear=False):
            hybrid = self._hybrid(model_routing={"Trend Scout": "lite"})
            captured = []
            hybrid.deploy.chat_json = lambda s, p, model=None: (
                captured.append(model) or '{"ok": true}'
            )
            hybrid.deploy._record_metric("deploy", "m", 5, 5, 5, "SUCCESS")
            hybrid.set_agent_context("Trend Scout")
            hybrid.chat_json("s", {})
            hybrid.set_agent_context("Scriptwriter")
            hybrid.chat_json("s", {})
        self.assertEqual(captured[0], "deepseek-ai/lite")
        self.assertEqual(captured[1], "deepseek-ai/deepseek-v4.1-flash-1017")

    def test_mock_env_override_precedes_deploy(self):
        hybrid = self._hybrid()
        hybrid.deploy.chat_json = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("deploy must not be called in mock mode"))
        with patch.dict(os.environ, {"MOCK_LLM": "1"}, clear=False):
            out = hybrid.chat_json("s", {})
        self.assertEqual(json.loads(out), {"status": "mock_ok"})
        self.assertEqual(hybrid.last_metrics["provider"], "mock")

    def test_summary_metrics_include_deploy_provider(self):
        hybrid = self._hybrid()
        hybrid.deploy.chat_json = lambda s, p, model=None: '{"ok": true}'
        hybrid.deploy._record_metric("deploy", "m", 5, 5, 5, "SUCCESS")
        hybrid.chat_json("s", {})
        summary = hybrid.get_summary_metrics()
        self.assertIn("deploy", summary["providers_used"])
        self.assertEqual(summary["total_calls"], 1)

    def test_gemini_error_type_still_routes_legacy_primary(self):
        # Legacy behavior guard: with gemini primary, a GeminiError keeps its
        # type and metrics keys exactly as before the deploy integration.
        hybrid = self._hybrid(provider="hybrid", primary="gemini")

        def failing(prompt, payload, model=None):
            raise GeminiError("gemini down", category="network", retryable=True)

        hybrid.gemini.chat_json = failing
        hybrid.gemini.api_key = "dummy"
        hybrid.ollama.chat_json = lambda prompt, payload, model=None: '{"via": "ollama"}'
        hybrid.ollama._record_metric("ollama", "qwen2.5:3b", 25.0, 50, 50, "SUCCESS")
        hybrid.chat_json("s", {})
        self.assertEqual(hybrid.last_metrics["status"], "FALLBACK")
        self.assertEqual(hybrid.last_metrics["primary_provider"], "gemini")


if __name__ == "__main__":
    unittest.main()
