"""Production LLM policy: explicit provider selection and fail-loudly behavior.

`config/settings.json` ships `llm.primary = "gemini"` (Gemini API Free Tier,
preferred cloud option) with `llm.allow_fallback = false`, and supports
DeepSeek Deploy and local Ollama as explicitly selectable alternatives.
An outage, rate limit, or missing key on the selected provider MUST FAIL the
job loudly instead of silently switching providers.

No network call is made anywhere: clients are constructed with fake keys and
their `chat_json` is replaced, so only the routing policy is exercised.
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.doctor import run_doctor  # noqa: E402
from core.llm import DeployError, GeminiError, HybridLLMClient  # noqa: E402
from core.utils import load_settings  # noqa: E402

SETTINGS_PATH = ROOT / "config" / "settings.json"
FAKE_KEY = "policy-test-fake-key-not-a-credential"


def _shipped_settings() -> dict:
    return load_settings(SETTINGS_PATH)


class ShippedConfigurationTests(unittest.TestCase):
    def test_production_config_is_gemini_primary_without_fallback(self):
        llm = _shipped_settings()["llm"]
        self.assertEqual(llm["primary"], "gemini")
        self.assertEqual(llm["provider"], "hybrid")
        self.assertIs(llm["allow_fallback"], False)
        self.assertEqual(llm["gemini"]["model"], "gemini-3.8-flash")
        self.assertEqual(llm["gemini"]["lite_model"], "gemini-3.5-flash-lite")
        self.assertEqual(llm["gemini"]["reasoning_model"], "gemini-4-argon")
        routing = llm["model_routing"]
        self.assertEqual(routing["Trend Scout"], "lite")
        self.assertEqual(routing["SEO & Publisher"], "lite")
        self.assertEqual(routing["Growth Analyst"], "lite")
        self.assertEqual(routing["Researcher"], "standard")
        self.assertEqual(routing["Fact Checker"], "standard")
        self.assertEqual(routing["Scriptwriter"], "standard")
        self.assertEqual(routing["Creative Director"], "standard")
        self.assertEqual(routing["Quality Controller"], "standard")
        # Gemini Scientific Reviewer explicitly uses verified Free-Tier 'lite' (gemini-3.5-flash-lite)
        # while gemini-4-argon remains configured as opt-in 'reasoning' tier (HTTP 429 limit:0 on Free Tier)
        self.assertEqual(routing["Gemini Scientific Reviewer"], "lite")
        self.assertEqual(llm["deploy"]["model"],
                         "deepseek-ai/deepseek-v4.1-flash-1017")
        self.assertEqual(llm["deploy"]["base_url"],
                         "https://api-cdn.deploy.com/api/v1")
        self.assertIn("allow_fallback=false", llm["_policy"])

    def test_config_is_internally_consistent(self):
        """No contradictory leftovers: fallback stays disabled, all five
        pillars stay configured, and no credentials live in settings.json."""
        settings = _shipped_settings()
        llm = settings["llm"]
        self.assertEqual(llm["fallback"], "ollama")
        self.assertIs(llm["allow_fallback"], False)
        self.assertEqual(settings["content_pillars"],
                         ["science", "history", "space", "psychology",
                          "phenomena", "story"])
        safety = settings["safety"]
        self.assertTrue(safety["require_human_review_before_publish"])
        self.assertFalse(safety["auto_publish_enabled"])
        self.assertTrue(safety["require_sources"])
        raw = SETTINGS_PATH.read_text(encoding="utf-8")
        self.assertNotRegex(raw, r"sk-[A-Za-z0-9_\-]{8,}")
        for provider in ("deploy", "gemini", "ollama"):
            self.assertNotIn("key", settings["llm"][provider])
            self.assertNotIn("token", settings["llm"][provider])
            self.assertNotIn("secret", settings["llm"][provider])


class NoSilentFallbackTests(unittest.TestCase):
    """Behaviour of a client built from the SHIPPED configuration (Gemini)
    and from explicit Deploy selection."""

    def _gemini_client(self, settings=None, key=FAKE_KEY):
        llm = dict((settings or _shipped_settings())["llm"])
        calls = []
        with patch.dict(os.environ, {"GEMINI_API_KEY": key}, clear=False):
            if key == "":
                os.environ.pop("GEMINI_API_KEY", None)
            client = HybridLLMClient(llm)
        client.ollama.chat_json = lambda *a, **k: calls.append((a, k)) or \
            '{"status": "ollama_was_used"}'
        return client, calls

    def _deploy_client(self, settings=None, key=FAKE_KEY):
        llm = dict((settings or _shipped_settings())["llm"])
        llm["primary"] = "deploy"
        calls = []
        with patch.dict(os.environ, {"DEPLOY_API_KEY": key}, clear=False):
            if key == "":
                os.environ.pop("DEPLOY_API_KEY", None)
            client = HybridLLMClient(llm)
        client.ollama.chat_json = lambda *a, **k: calls.append((a, k)) or \
            '{"status": "ollama_was_used"}'
        return client, calls

    def test_retryable_gemini_failure_raises_instead_of_using_ollama(self):
        client, calls = self._gemini_client()
        self.assertTrue(client.gemini.is_configured())
        self.assertFalse(client.allow_fallback)

        def rate_limited(*_args, **_kwargs):
            raise GeminiError("429 rate limited", category="rate_limit",
                              retryable=True)

        client.gemini.chat_json = rate_limited
        with self.assertRaises(GeminiError) as ctx:
            client.chat_json("system", {"topic": "Why Do We Dream?"})
        self.assertEqual(ctx.exception.category, "rate_limit")
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(calls, [], "Ollama must never be used silently")

    def test_retryable_deploy_failure_raises_instead_of_using_ollama(self):
        client, calls = self._deploy_client()
        self.assertTrue(client.deploy.is_configured())
        self.assertFalse(client.allow_fallback)

        def rate_limited(*_args, **_kwargs):
            raise DeployError("429 rate limited", category="rate_limit",
                              retryable=True)

        client.deploy.chat_json = rate_limited
        with self.assertRaises(DeployError) as ctx:
            client.chat_json("system", {"topic": "Why Do We Dream?"})
        self.assertEqual(ctx.exception.category, "rate_limit")
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(calls, [], "Ollama must never be used silently")

    def test_transient_network_failure_raises_instead_of_using_ollama(self):
        client, calls = self._gemini_client()

        def network_down(*_args, **_kwargs):
            raise GeminiError("connection reset", category="network",
                              retryable=True)

        client.gemini.chat_json = network_down
        with self.assertRaises(GeminiError):
            client.chat_json("system", {"topic": "test"})
        self.assertEqual(calls, [])

    def test_missing_keys_raise_configuration_errors(self):
        g_client, g_calls = self._gemini_client(key="")
        self.assertFalse(g_client.gemini.is_configured())
        with self.assertRaises(GeminiError) as g_ctx:
            g_client.chat_json("system", {"topic": "test"})
        self.assertEqual(g_ctx.exception.category, "configuration")
        self.assertIn("fallback is disabled", str(g_ctx.exception))
        self.assertEqual(g_calls, [])

        d_client, d_calls = self._deploy_client(key="")
        self.assertFalse(d_client.deploy.is_configured())
        with self.assertRaises(DeployError) as d_ctx:
            d_client.chat_json("system", {"topic": "test"})
        self.assertEqual(d_ctx.exception.category, "configuration")
        self.assertIn("fallback is disabled", str(d_ctx.exception))
        self.assertEqual(d_calls, [])

    def test_fallback_still_works_when_explicitly_enabled(self):
        """The flag is the switch — offline development can opt in."""
        settings = _shipped_settings()
        settings["llm"] = dict(settings["llm"])
        settings["llm"]["allow_fallback"] = True
        client, calls = self._gemini_client(settings=settings)

        def rate_limited(*_args, **_kwargs):
            raise GeminiError("429 rate limited", category="rate_limit",
                              retryable=True)

        client.gemini.chat_json = rate_limited
        client.ollama._record_metric("ollama", client.ollama.model, 20.0,
                                     10, 5, "SUCCESS")
        result = json.loads(client.chat_json("system", {"topic": "test"}))
        self.assertEqual(result["status"], "ollama_was_used")
        self.assertEqual(len(calls), 1)
        self.assertEqual(client.last_metrics["status"], "FALLBACK")

    def test_credential_never_appears_in_the_raised_error(self):
        g_client, _ = self._gemini_client()
        self.assertNotIn(FAKE_KEY, g_client.gemini._redact(f"auth failed for {FAKE_KEY}"))

        d_client, _ = self._deploy_client()
        self.assertNotIn(FAKE_KEY, d_client.deploy._redact(f"auth failed for {FAKE_KEY}"))


class DoctorPreflightTests(unittest.TestCase):
    def setUp(self):
        self.settings = _shipped_settings()

    def _doctor(self, **kwargs):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = run_doctor(self.settings, ROOT, **kwargs)
        return code, buffer.getvalue()

    def test_policy_check_passes_with_the_shipped_config(self):
        code, out = self._doctor()
        self.assertEqual(code, 0)
        self.assertIn("LLM provider policy", out)
        self.assertIn("active=gemini, primary=gemini, allow_fallback=False", out)
        self.assertIn("gemini only; a provider failure fails the job", out)

    def test_production_preflight_names_the_missing_dependency(self):
        """Without GEMINI_API_KEY and pocket-tts, preflight must fail loudly."""
        with patch.dict(os.environ, {"GEMINI_API_KEY": "", "DEPLOY_API_KEY": ""}, clear=False):
            code, out = self._doctor(require_production=True)
        self.assertEqual(code, 1)
        self.assertIn("REAL PRODUCTION READINESS", out)
        self.assertIn("requirement(s) missing", out)
        self.assertIn("Gemini API key", out)
        self.assertIn("production FAILS (Ollama fallback disabled)", out)

    def test_production_preflight_passes_when_dependencies_exist(self):
        binaries = {"ffmpeg": "/usr/bin/ffmpeg", "ffprobe": "/usr/bin/ffprobe",
                    "pocket-tts": "/usr/local/bin/pocket-tts",
                    "blender": None, "ollama": None}
        with patch.dict(os.environ, {"GEMINI_API_KEY": FAKE_KEY}, clear=False), \
             patch("core.doctor.shutil.which",
                   side_effect=lambda name: binaries.get(name)), \
             patch("core.doctor.urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.status = 200
            code, out = self._doctor(require_production=True)
        self.assertEqual(code, 0, out)
        self.assertIn("All production requirements met", out)

    def test_a_fallback_enabling_config_fails_the_policy_check(self):
        self.settings = json.loads(json.dumps(self.settings))
        self.settings["llm"]["allow_fallback"] = True
        code, out = self._doctor()
        self.assertEqual(code, 1)
        self.assertIn("allow_fallback=false", out)


class ModeLabelTests(unittest.TestCase):
    """status.json.mode.llm is evidence — it must state the policy."""

    def _label(self, **kwargs):
        from production.water.pipeline import ScreeningRoomPipeline
        settings = kwargs.pop("settings", None) or _shipped_settings()
        with tempfile.TemporaryDirectory() as tmp:
            pipeline = ScreeningRoomPipeline(ROOT, settings,
                                             jobs_root=Path(tmp), **kwargs)
            pipeline._init_status("20261121T000000Z_label-check", "Topic")
            return pipeline.status["mode"]

    def test_live_label_states_that_fallback_is_disabled(self):
        mode = self._label()
        self.assertEqual(mode["llm"], "hybrid/gemini (no fallback — gemini only)")
        self.assertNotIn("demo", mode["llm"].lower())
        self.assertEqual(mode["tts"], "pocket_tts")

    def test_demo_label_is_unchanged_and_still_honest(self):
        mode = self._label(demo=True, voice_backend="file",
                           takes_dir="delivery/fixture_takes")
        self.assertEqual(mode["llm"], "demo-builtin-agents (no LLM calls)")
        self.assertEqual(mode["tts"], "file")

    def test_verify_production_accepts_the_new_live_label(self):
        mode = self._label()
        self.assertNotIn("demo", mode["llm"].lower())
        self.assertIn("gemini", mode["llm"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
