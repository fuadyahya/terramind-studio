"""TerraMind Hybrid AI Engine.

Modular LLM client supporting:
  1. Google Gemini API Free Tier (preferred cloud option)
  2. DeepSeek via Deploy Models (explicitly selectable OpenAI-compatible alternative)
  3. Local Ollama (explicitly selectable local option)
  4. Deterministic MockLLMClient (unit tests / offline benchmarks only)

Governance rules enforced here:
  - Explicit provider selection via config or TERRAMIND_LLM_PROVIDER / LLM_PROVIDER.
  - No silent provider switching and no automatic paid fallback when
    allow_fallback is false (the production default).
  - Credentials come from environment variables (GEMINI_API_KEY / DEPLOY_API_KEY),
    are never logged, and are redacted from error messages and metrics.
  - Truncated generations raise TruncatedResponseError subclasses across all
    providers (LLMTruncatedError, DeployTruncatedError, GeminiTruncatedError).
  - Structured provider/model/agent identity is logged and recorded in metrics.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

SUPPORTED_REAL_PROVIDERS: tuple[str, ...] = ("gemini", "deploy", "ollama")
SUPPORTED_PROVIDER_MODES: tuple[str, ...] = ("hybrid", "gemini", "deploy", "ollama", "mock")


class LLMError(RuntimeError):
    """Base exception for all LLM errors."""
    pass


class TruncatedResponseError(LLMError):
    """Common base class for token-limit truncation across every LLM provider.

    Allows agents (e.g. Scriptwriter) and orchestrators (Director, diagnose)
    to handle incomplete generations uniformly without caring whether Ollama,
    Gemini, or Deploy produced the cut-off response.
    """
    pass


class GeminiError(LLMError):
    """Structured Gemini provider error."""

    def __init__(
        self,
        message: str,
        *,
        category: str = "unknown",
        retryable: bool = False,
        status_code: int | None = None,
    ):
        super().__init__(message)
        self.category = category
        self.retryable = retryable
        self.status_code = status_code


class GeminiTruncatedError(GeminiError, TruncatedResponseError):
    """Gemini stopped at the output token limit (finishReason == 'MAX_TOKENS').

    The response is incomplete and must not be parsed or accepted as final
    structured output. Never retried unchanged.
    """


class DeployError(LLMError):
    """Structured Deploy Models (OpenAI-compatible) provider error."""

    def __init__(
        self,
        message: str,
        *,
        category: str = "unknown",
        retryable: bool = False,
        status_code: int | None = None,
    ):
        super().__init__(message)
        self.category = category
        self.retryable = retryable
        self.status_code = status_code


class DeployTruncatedError(DeployError, TruncatedResponseError):
    """Deploy stopped at the model's token limit (finish_reason == "length").

    Mirrors LLMTruncatedError semantics for the OpenAI-compatible provider:
    the server answered, but the output is an incomplete generation that
    must not be parsed, repaired silently, or accepted as final structured
    output. Never retried unchanged.
    """


class OllamaError(LLMError):
    """Raised when the local Ollama daemon encounters an error."""
    pass


class LLMTruncatedError(OllamaError, TruncatedResponseError):
    """Ollama stopped because it hit the num_predict generation limit.

    Distinct from a client-side timeout, an empty response, and invalid
    JSON: the server answered, but the output is an incomplete generation
    that must not be parsed, repaired silently, or accepted as final.
    """


def _positive_int(value, default):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def _normalize_generation_limits(raw):
    """Validate a {agent_role: {num_predict, num_ctx}} mapping.

    Invalid entries are dropped (never silently accepted), and either
    generated key may be absent so partial overrides stay possible.
    """
    limits = {}
    if isinstance(raw, dict):
        for role, cfg in raw.items():
            if not isinstance(role, str) or not isinstance(cfg, dict):
                continue
            entry = {}
            if "num_predict" in cfg:
                entry["num_predict"] = _positive_int(cfg["num_predict"], 0) or None
            if "num_ctx" in cfg:
                entry["num_ctx"] = _positive_int(cfg["num_ctx"], 0) or None
            entry = {key: value for key, value in entry.items() if value}
            if entry:
                limits[role] = entry
    return limits


def resolve_llm_selection(
    llm_config: dict[str, Any] | None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Single source of truth for resolving active LLM provider & config.

    Never returns secret values — only presence and length.
    Respects an explicit TERRAMIND_LLM_PROVIDER / LLM_PROVIDER environment
    override when set; otherwise follows config['provider'] and
    config['primary'] with zero silent cross-provider switching.
    """
    cfg = llm_config if isinstance(llm_config, dict) else {}
    environ = os.environ if env is None else env

    env_override = (
        str(environ.get("TERRAMIND_LLM_PROVIDER", "")).strip().lower()
        or str(environ.get("LLM_PROVIDER", "")).strip().lower()
    )
    cfg_provider = str(cfg.get("provider", "hybrid")).strip().lower() or "hybrid"
    cfg_primary = str(cfg.get("primary", "gemini")).strip().lower() or "gemini"
    fallback_engine = str(cfg.get("fallback", "ollama")).strip().lower() or "ollama"
    allow_fallback = bool(cfg.get("allow_fallback", True))

    if env_override:
        if env_override not in SUPPORTED_PROVIDER_MODES:
            raise LLMError(
                f"Unsupported TERRAMIND_LLM_PROVIDER/LLM_PROVIDER value: "
                f"{env_override!r}. Expected one of: {', '.join(SUPPORTED_PROVIDER_MODES)}."
            )
        selected_via = "env"
        if env_override == "hybrid":
            provider_mode = "hybrid"
            active_provider = cfg_primary
        else:
            provider_mode = env_override
            active_provider = env_override
    else:
        if cfg_provider not in SUPPORTED_PROVIDER_MODES:
            raise LLMError(
                f"Unsupported llm.provider value: {cfg_provider!r}. "
                f"Expected one of: {', '.join(SUPPORTED_PROVIDER_MODES)}."
            )
        selected_via = "config"
        provider_mode = cfg_provider
        if provider_mode == "hybrid":
            if cfg_primary not in SUPPORTED_REAL_PROVIDERS:
                raise LLMError(
                    f"Unsupported llm.primary value: {cfg_primary!r}. "
                    f"Expected one of: {', '.join(SUPPORTED_REAL_PROVIDERS)}."
                )
            active_provider = cfg_primary
        else:
            active_provider = provider_mode

    primary = active_provider if active_provider in SUPPORTED_REAL_PROVIDERS else cfg_primary

    gemini_cfg = cfg.get("gemini") if isinstance(cfg.get("gemini"), dict) else {}
    deploy_cfg = cfg.get("deploy") if isinstance(cfg.get("deploy"), dict) else {}
    ollama_cfg = cfg.get("ollama") if isinstance(cfg.get("ollama"), dict) else {}

    if active_provider == "gemini":
        api_key = (
            str(environ.get("GEMINI_API_KEY", "")).strip()
            or str(gemini_cfg.get("api_key", "")).strip()
        )
        model = (
            str(environ.get("GEMINI_MODEL", "")).strip()
            or str(gemini_cfg.get("model", "")).strip()
            or GeminiClient.DEFAULT_MODEL
        )
        lite_model = (
            str(environ.get("GEMINI_LITE_MODEL", "")).strip()
            or str(gemini_cfg.get("lite_model", "")).strip()
            or GeminiClient.DEFAULT_LITE_MODEL
        )
        reasoning_model = (
            str(environ.get("GEMINI_REASONING_MODEL", "")).strip()
            or str(gemini_cfg.get("reasoning_model", "")).strip()
            or GeminiClient.DEFAULT_REASONING_MODEL
        )
        base_url = (
            str(environ.get("GEMINI_BASE_URL", "")).strip()
            or str(gemini_cfg.get("base_url", "")).strip()
            or GeminiClient.DEFAULT_BASE_URL
        ).rstrip("/")
        api_key_env = "GEMINI_API_KEY"
        requires_api_key = True
    elif active_provider == "deploy":
        api_key = str(environ.get("DEPLOY_API_KEY", "")).strip()
        model = (
            str(environ.get("DEPLOY_MODEL", "")).strip()
            or str(deploy_cfg.get("model", "")).strip()
            or DeployClient.DEFAULT_MODEL
        )
        lite_model = (
            str(environ.get("DEPLOY_LITE_MODEL", "")).strip()
            or str(deploy_cfg.get("lite_model", "")).strip()
            or model
        )
        reasoning_model = (
            str(environ.get("DEPLOY_REASONING_MODEL", "")).strip()
            or str(deploy_cfg.get("reasoning_model", "")).strip()
            or model
        )
        base_url = (
            str(environ.get("DEPLOY_BASE_URL", "")).strip()
            or str(deploy_cfg.get("base_url", "")).strip()
            or DeployClient.DEFAULT_BASE_URL
        ).rstrip("/")
        api_key_env = "DEPLOY_API_KEY"
        requires_api_key = True
    elif active_provider == "ollama":
        api_key = ""
        model = (
            str(environ.get("OLLAMA_MODEL", "")).strip()
            or str(ollama_cfg.get("model", "")).strip()
            or str(cfg.get("model", "")).strip()
            or "qwen2.5:3b"
        )
        lite_model = model
        reasoning_model = model
        base_url = (
            str(environ.get("OLLAMA_BASE_URL", "")).strip()
            or str(ollama_cfg.get("base_url", "")).strip()
            or str(cfg.get("base_url", "")).strip()
            or "http://127.0.0.1:11434"
        ).rstrip("/")
        api_key_env = None
        requires_api_key = False
    else:  # mock
        api_key = ""
        model = "mock-model"
        lite_model = "mock-model"
        reasoning_model = "mock-model"
        base_url = ""
        api_key_env = None
        requires_api_key = False

    return {
        "provider": provider_mode,
        "primary": primary,
        "active_provider": active_provider,
        "fallback_engine": fallback_engine,
        "allow_fallback": allow_fallback,
        "model": model,
        "lite_model": lite_model,
        "reasoning_model": reasoning_model,
        "base_url": base_url,
        "api_key_env": api_key_env,
        "requires_api_key": requires_api_key,
        "api_key_present": bool(api_key),
        "api_key_length": len(api_key),
        "selected_via": selected_via,
    }


class BaseLLMClient:
    """Abstract interface for LLM providers."""

    def __init__(self) -> None:
        self.last_metrics: dict[str, Any] = {}
        self.metrics_history: list[dict[str, Any]] = []
        self.agent_role: str | None = None
        self.last_tokens_used: int = 0

    def set_agent_context(self, agent_role: str) -> None:
        self.agent_role = agent_role

    def chat_json(self, system_prompt: str, user_payload: dict[str, Any], model: str | None = None) -> str:
        raise NotImplementedError

    def _record_metric(
        self,
        provider: str,
        model: str,
        latency_ms: float,
        input_tokens: int,
        output_tokens: int,
        status: str,
        error: str | None = None,
        finish_reason: str | None = None,
    ) -> dict[str, Any]:
        metric: dict[str, Any] = {
            "provider": provider,
            "model": model,
            "agent_role": self.agent_role,
            "latency_ms": round(latency_ms, 2),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "status": status,
            "error": error,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if finish_reason is not None:
            metric["finish_reason"] = finish_reason
        self.last_tokens_used = metric["total_tokens"]
        self.last_metrics = metric
        self.metrics_history.append(metric)
        if error:
            logger.info(
                "LLM call completed: provider=%s model=%s agent=%s status=%s "
                "latency_ms=%.1f tokens=%d error=%s",
                provider,
                model,
                self.agent_role or "unassigned",
                status,
                metric["latency_ms"],
                metric["total_tokens"],
                error[:240],
            )
        else:
            logger.info(
                "LLM call completed: provider=%s model=%s agent=%s status=%s "
                "latency_ms=%.1f tokens=%d",
                provider,
                model,
                self.agent_role or "unassigned",
                status,
                metric["latency_ms"],
                metric["total_tokens"],
            )
        return metric

    def get_summary_metrics(self) -> dict[str, Any]:
        """Calculates total tokens, average latency, providers and models used."""
        if not self.metrics_history:
            return {
                "total_calls": 0,
                "total_tokens": 0,
                "avg_latency_ms": 0.0,
                "providers_used": [],
                "models_used": [],
            }
        total_tokens = sum(m.get("total_tokens", 0) for m in self.metrics_history)
        avg_lat = sum(m.get("latency_ms", 0.0) for m in self.metrics_history) / len(self.metrics_history)
        return {
            "total_calls": len(self.metrics_history),
            "total_tokens": total_tokens,
            "avg_latency_ms": round(avg_lat, 2),
            "providers_used": sorted({str(m["provider"]) for m in self.metrics_history if m.get("provider")}),
            "models_used": sorted({str(m["model"]) for m in self.metrics_history if m.get("model")}),
        }


class OllamaClient(BaseLLMClient):
    """Standard-library client for local Ollama's /api/chat endpoint."""

    def __init__(self, config: dict[str, Any]):
        super().__init__()
        cfg = config.get("ollama", config) if isinstance(config.get("ollama"), dict) else config
        self.base_url = (
            os.environ.get("OLLAMA_BASE_URL", "").strip()
            or str(cfg.get("base_url", "http://127.0.0.1:11434")).strip()
        ).rstrip("/")
        self.model = (
            os.environ.get("OLLAMA_MODEL", "").strip()
            or str(cfg.get("model", "qwen2.5:1.5b")).strip()
        )
        self.default_model = self.model
        self.lite_model = self.model
        self.temperature = float(cfg.get("temperature", 0.55))
        self.timeout = int(cfg.get("timeout_seconds", 240))
        self.keep_alive = str(cfg.get("keep_alive", "15m")).strip() or "15m"
        # Generation limits are explicit so a CPU-bound model cannot run
        # unbounded: num_predict caps the completion, num_ctx sizes the
        # context window so prompts stop triggering context shifting.
        self.num_predict = _positive_int(cfg.get("num_predict"), 1600)
        self.num_ctx = _positive_int(cfg.get("num_ctx"), 8192)
        self.generation_limits = _normalize_generation_limits(
            cfg.get("generation_limits")
        )

    def is_configured(self) -> bool:
        return bool(self.base_url and self.model)

    def list_models(self, timeout: float = 5.0) -> list[str]:
        """Return locally installed Ollama model tags via GET /api/tags."""
        req = urllib.request.Request(f"{self.base_url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        models = data.get("models") if isinstance(data, dict) else []
        if not isinstance(models, list):
            return []
        result = []
        for entry in models:
            if isinstance(entry, dict):
                name = str(entry.get("name") or entry.get("model") or "").strip()
                if name:
                    result.append(name)
        return result

    def check_health(self, verify_model: bool = True, timeout: float = 5.0) -> dict[str, Any]:
        """Diagnostic check for local Ollama availability and configured model."""
        health: dict[str, Any] = {
            "provider": "ollama",
            "base_url": self.base_url,
            "model": self.model,
            "configured": self.is_configured(),
            "reachable": False,
            "model_available": None,
            "available_models": [],
            "error": None,
        }
        try:
            models = self.list_models(timeout=timeout)
            health["reachable"] = True
            health["available_models"] = models
            if verify_model:
                # Match exact tag or implicit :latest
                normalized = {m.lower() for m in models}
                target = self.model.lower()
                health["model_available"] = (
                    target in normalized
                    or (":" not in target and f"{target}:latest" in normalized)
                )
        except Exception as exc:
            health["error"] = f"{type(exc).__name__}: {exc}"
        health["healthy"] = bool(
            health["configured"]
            and health["reachable"]
            and (health["model_available"] is not False)
        )
        return health

    def _resolve_generation_limits(
        self,
        generation_limits: dict[str, int] | None,
    ) -> dict[str, int]:
        if isinstance(generation_limits, dict):
            candidate = generation_limits
        elif self.agent_role:
            candidate = self.generation_limits.get(self.agent_role, {})
        else:
            candidate = {}

        resolved = {
            "num_predict": self.num_predict,
            "num_ctx": self.num_ctx,
        }
        for key in ("num_predict", "num_ctx"):
            override = _positive_int(candidate.get(key), 0)
            if override:
                resolved[key] = override
        return resolved

    def chat_json(
        self,
        system_prompt: str,
        user_payload: dict[str, Any],
        model: str | None = None,
        generation_limits: dict[str, int] | None = None,
    ) -> str:
        use_model = model or self.model
        resolved_limits = self._resolve_generation_limits(generation_limits)
        body = {
            "model": use_model,
            "stream": False,
            "format": "json",
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": self.temperature,
                # Hard generation budget: a CPU-only 3B model cannot be
                # trusted to terminate on its own, and context shifting
                # under an undersized num_ctx stalls output to a crawl.
                "num_predict": resolved_limits["num_predict"],
                "num_ctx": resolved_limits["num_ctx"],
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(user_payload, ensure_ascii=False, indent=2),
                },
            ],
        }
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
            latency_ms = (time.perf_counter() - t0) * 1000

            if not isinstance(result, dict):
                raise ValueError("Ollama response must be a JSON object.")

            message = result.get("message")
            if not isinstance(message, dict):
                raise ValueError("Ollama response is missing a valid message object.")

            done_reason = result.get("done_reason")
            if not isinstance(done_reason, str):
                done_reason = None

            # Ollama token/duration stats when provided.
            prompt_tokens = int(result.get("prompt_eval_count", 0))
            completion_tokens = int(result.get("eval_count", 0))
            eval_duration_ns = result.get("eval_duration")
            total_duration_ns = result.get("total_duration")

            def _tokens_per_second():
                if (
                    isinstance(eval_duration_ns, (int, float))
                    and eval_duration_ns > 0
                    and completion_tokens > 0
                ):
                    return round(
                        completion_tokens / (eval_duration_ns / 1e9), 2
                    )
                return None

            generation_metric = {
                "done_reason": done_reason,
                "tokens_per_second": _tokens_per_second(),
                "total_duration_s": (
                    round(total_duration_ns / 1e9, 4)
                    if isinstance(total_duration_ns, (int, float))
                    else None
                ),
                "num_predict": resolved_limits["num_predict"],
                "num_ctx": resolved_limits["num_ctx"],
            }

            def _record_ollama_metric(status, error=None):
                self._record_metric(
                    provider="ollama",
                    model=use_model,
                    latency_ms=latency_ms,
                    input_tokens=prompt_tokens,
                    output_tokens=completion_tokens,
                    status=status,
                    error=error,
                    finish_reason=done_reason,
                )
                self.last_metrics.update(generation_metric)
                if self.metrics_history:
                    self.metrics_history[-1].update(generation_metric)

            content = message.get("content")

            # done_reason == "length" means the model was cut off by
            # num_predict (or the context window). The output is an
            # incomplete generation and must be rejected explicitly,
            # never parsed as if it were a finished response.
            if done_reason == "length":
                error = (
                    f"Ollama stopped at the num_predict={resolved_limits['num_predict']} "
                    f"generation limit after {completion_tokens} tokens. "
                    "The response is incomplete and was rejected. "
                    "Raise generation_limits for this agent in settings.json "
                    "or shorten the requested output."
                )
                _record_ollama_metric("FAILED", error)
                raise LLMTruncatedError(error)

            if not isinstance(content, str) or not content.strip():
                _record_ollama_metric(
                    "FAILED",
                    "Ollama response contains empty or invalid content.",
                )
                raise OllamaError(
                    "Ollama response contains empty or invalid content."
                )

            _record_ollama_metric("SUCCESS")
            return content
        except (TimeoutError, socket.timeout) as exc:
            latency_ms = (time.perf_counter() - t0) * 1000
            message = (
                f"Ollama request timed out after {self.timeout}s. "
                "The model was likely still generating: check the configured "
                "num_predict/num_ctx generation limits and system load. "
                "A cancelled client request can surface server-side as HTTP 500."
            )
            self._record_metric(
                "ollama", use_model, latency_ms, 0, 0, "FAILED", message
            )
            raise OllamaError(message) from exc

        except urllib.error.HTTPError as exc:
            latency_ms = (time.perf_counter() - t0) * 1000
            try:
                error_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                error_body = ""

            message = (
                f"Ollama HTTP {exc.code}: {exc.reason}. "
                f"Response: {error_body[:500]}"
            )
            self._record_metric(
                "ollama", use_model, latency_ms, 0, 0, "FAILED", message
            )
            raise OllamaError(message) from exc

        except urllib.error.URLError as exc:
            latency_ms = (time.perf_counter() - t0) * 1000
            reason = getattr(exc, "reason", exc)
            message = (
                f"Cannot contact Ollama at {self.base_url}. "
                f"Ensure Ollama is running. Detail: {reason}"
            )
            self._record_metric(
                "ollama", use_model, latency_ms, 0, 0, "FAILED", message
            )
            raise OllamaError(message) from exc

        except (
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ) as exc:
            latency_ms = (time.perf_counter() - t0) * 1000
            message = f"Ollama response malformed: {exc}"
            self._record_metric(
                "ollama", use_model, latency_ms, 0, 0, "FAILED", message
            )
            raise OllamaError(message) from exc


class GeminiClient(BaseLLMClient):
    """Direct REST client for Google Gemini API (Free Tier preferred cloud option).

    Features:
      - Structured JSON output via response_mime_type='application/json'
      - Environment-driven credentials (GEMINI_API_KEY) with error redaction
      - Truncation detection (finishReason == 'MAX_TOKENS' -> GeminiTruncatedError)
      - Safety / policy block classification
      - Exponential backoff retries on transient HTTP/network errors only
      - Live model discovery via GET {base_url}/models
    """

    DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
    DEFAULT_MODEL = "gemini-3.8-flash"
    DEFAULT_LITE_MODEL = "gemini-3.5-flash-lite"
    DEFAULT_REASONING_MODEL = "gemini-4-argon"
    RETRYABLE_STATUS_CODES = (408, 429, 500, 502, 503, 504)
    SAFETY_FINISH_REASONS = frozenset({
        "SAFETY",
        "RECITATION",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
    })

    def __init__(self, config: dict[str, Any]):
        super().__init__()
        self.api_key = (
            str(config.get("api_key", "")).strip()
            or os.environ.get("GEMINI_API_KEY", "").strip()
        )
        self.default_model = (
            os.environ.get("GEMINI_MODEL", "").strip()
            or str(config.get("model", "")).strip()
            or self.DEFAULT_MODEL
        )
        self.model = self.default_model
        self.lite_model = (
            os.environ.get("GEMINI_LITE_MODEL", "").strip()
            or str(config.get("lite_model", "")).strip()
            or self.DEFAULT_LITE_MODEL
        )
        self.reasoning_model = (
            os.environ.get("GEMINI_REASONING_MODEL", "").strip()
            or str(config.get("reasoning_model", "")).strip()
            or self.DEFAULT_REASONING_MODEL
        )
        self.temperature = float(config.get("temperature", 0.55))
        self.timeout = int(config.get("timeout_seconds", 60))
        self.max_retries = max(1, int(config.get("max_retries", 3)))
        self.max_tokens = _positive_int(config.get("max_tokens"), 0) or None
        self.base_url = (
            os.environ.get("GEMINI_BASE_URL", "").strip()
            or str(config.get("base_url", "")).strip()
            or self.DEFAULT_BASE_URL
        ).rstrip("/")

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _redact(self, text: str) -> str:
        """Remove the credential from any text that may be raised or logged."""
        if self.api_key and self.api_key in text:
            text = text.replace(self.api_key, "***REDACTED***")
        return text

    def list_models(self, timeout: float = 10.0) -> list[str]:
        """Query the Gemini API /models catalog using x-goog-api-key auth."""
        if not self.api_key:
            raise GeminiError(
                "GEMINI_API_KEY is not set.",
                category="configuration",
                retryable=False,
            )
        req = urllib.request.Request(
            f"{self.base_url}/models",
            headers={
                "x-goog-api-key": self.api_key,
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise GeminiError(
                self._redact(
                    f"Gemini /models HTTP {exc.code}: {exc.reason} - {body[:300]}"
                ),
                category="authentication" if exc.code == 401 else (
                    "permission" if exc.code == 403 else "http_error"
                ),
                retryable=exc.code in self.RETRYABLE_STATUS_CODES,
                status_code=exc.code,
            ) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
            raise GeminiError(
                self._redact(f"Gemini /models connection error: {exc}"),
                category="network",
                retryable=True,
            ) from exc

        raw_models = data.get("models") if isinstance(data, dict) else []
        if not isinstance(raw_models, list):
            return []
        result = []
        for entry in raw_models:
            if not isinstance(entry, dict):
                continue
            methods = entry.get("supportedGenerationMethods") or []
            if methods and "generateContent" not in methods:
                continue
            name = str(entry.get("name") or "").strip()
            if name.startswith("models/"):
                name = name[len("models/"):]
            if name:
                result.append(name)
        return result

    def check_health(self, verify_model: bool = True, timeout: float = 10.0) -> dict[str, Any]:
        """Diagnostic check for Gemini API key, reachability, and model availability."""
        health: dict[str, Any] = {
            "provider": "gemini",
            "base_url": self.base_url,
            "model": self.default_model,
            "lite_model": self.lite_model,
            "reasoning_model": self.reasoning_model,
            "configured": self.is_configured(),
            "reachable": False,
            "model_available": None,
            "lite_model_available": None,
            "reasoning_model_available": None,
            "available_models_count": 0,
            "available_models_sample": [],
            "error": None,
            "error_category": None,
        }
        if not self.is_configured():
            health["error"] = "GEMINI_API_KEY is not set."
            health["error_category"] = "configuration"
            health["healthy"] = False
            return health
        try:
            models = self.list_models(timeout=timeout)
            health["reachable"] = True
            health["available_models_count"] = len(models)
            health["available_models_sample"] = models[:15]
            if verify_model:
                model_set = set(models)
                health["model_available"] = self.default_model in model_set
                health["lite_model_available"] = self.lite_model in model_set
                health["reasoning_model_available"] = self.reasoning_model in model_set
        except GeminiError as exc:
            health["error"] = self._redact(str(exc))
            health["error_category"] = exc.category
            if exc.status_code is not None:
                health["reachable"] = True
        except Exception as exc:
            health["error"] = self._redact(f"{type(exc).__name__}: {exc}")
            health["error_category"] = "unexpected"
        health["healthy"] = bool(
            health["configured"]
            and health["reachable"]
            and health["error"] is None
            and (health["model_available"] is not False)
        )
        return health

    def chat_json(self, system_prompt: str, user_payload: dict[str, Any], model: str | None = None) -> str:
        use_model = model or self.default_model
        if not self.api_key:
            message = "GEMINI_API_KEY is not set."
            self._record_metric(
                "gemini", use_model,
                0, 0, 0, "FAILED", message
            )
            raise GeminiError(
                message,
                category="configuration",
                retryable=False,
            )

        url = f"{self.base_url}/models/{use_model}:generateContent"

        user_content_str = json.dumps(user_payload, ensure_ascii=False, indent=2)
        gen_config: dict[str, Any] = {
            "response_mime_type": "application/json",
            "temperature": self.temperature,
        }
        if self.max_tokens:
            gen_config["maxOutputTokens"] = self.max_tokens

        request_body = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": user_content_str}],
                }
            ],
            "system_instruction": {
                "parts": [{"text": system_prompt}]
            },
            "generationConfig": gen_config,
        }

        data_bytes = json.dumps(request_body).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }

        backoff = 1.0
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            t0 = time.perf_counter()
            req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    latency_ms = (time.perf_counter() - t0) * 1000
                    raw_resp = response.read().decode("utf-8")
                    parsed_resp = json.loads(raw_resp)

                if not isinstance(parsed_resp, dict):
                    raise GeminiError(
                        "Gemini response must be a JSON object.",
                        category="malformed_response",
                        retryable=False,
                    )

                usage = parsed_resp.get("usageMetadata", {})
                if not isinstance(usage, dict):
                    usage = {}
                in_tokens = _positive_int(usage.get("promptTokenCount"), 0)
                out_tokens = _positive_int(usage.get("candidatesTokenCount"), 0)
                thoughts_tokens = _positive_int(usage.get("thoughtsTokenCount"), 0)

                prompt_feedback = parsed_resp.get("promptFeedback")
                if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
                    reason = prompt_feedback.get("blockReason")
                    raise GeminiError(
                        f"Gemini blocked the prompt (blockReason={reason}).",
                        category="safety_blocked",
                        retryable=False,
                    )

                candidates = parsed_resp.get("candidates", [])
                if not isinstance(candidates, list) or not candidates:
                    raise GeminiError(
                        "Gemini returned no candidates.",
                        category="empty_response",
                        retryable=False,
                    )

                first = candidates[0] if isinstance(candidates[0], dict) else {}
                finish_reason = first.get("finishReason")
                if finish_reason == "MAX_TOKENS":
                    raise GeminiTruncatedError(
                        f"Gemini stopped at the output token limit for {use_model} "
                        f"after {out_tokens} output tokens (finishReason=MAX_TOKENS). "
                        "The response is incomplete and was rejected. Raise "
                        "llm.gemini.max_tokens in settings.json or shorten the "
                        "requested output.",
                        category="truncated",
                        retryable=False,
                    )
                if finish_reason in self.SAFETY_FINISH_REASONS:
                    raise GeminiError(
                        f"Gemini stopped due to content policy (finishReason={finish_reason}).",
                        category="safety_blocked",
                        retryable=False,
                    )

                content_obj = first.get("content") if isinstance(first.get("content"), dict) else {}
                parts = content_obj.get("parts") if isinstance(content_obj.get("parts"), list) else []
                text_chunks = [
                    str(part.get("text", ""))
                    for part in parts
                    if isinstance(part, dict)
                    and not part.get("thought")
                    and isinstance(part.get("text"), str)
                    and part.get("text")
                ]
                text_content = "".join(text_chunks)
                if not text_content.strip():
                    raise GeminiError(
                        "Gemini candidate had empty content.",
                        category="empty_response",
                        retryable=False,
                    )

                self._record_metric(
                    provider="gemini",
                    model=use_model,
                    latency_ms=latency_ms,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens + thoughts_tokens,
                    status="SUCCESS",
                    finish_reason=finish_reason,
                )
                if thoughts_tokens:
                    self.last_metrics["thoughts_tokens"] = thoughts_tokens
                    if self.metrics_history:
                        self.metrics_history[-1]["thoughts_tokens"] = thoughts_tokens
                return text_content

            except urllib.error.HTTPError as exc:
                latency_ms = (time.perf_counter() - t0) * 1000
                error_body = ""
                try:
                    error_body = exc.read().decode("utf-8", errors="replace")
                except Exception:
                    pass

                status_code = exc.code
                from core.provider_manager import classify_http_error
                err_cls, err_cat = classify_http_error(status_code, error_body)
                if status_code == 429 and err_cls == "QUOTA_EXHAUSTED":
                    # Daily quota exhausted: NEVER waste retries; fail over immediately!
                    category = "daily_quota_exhausted"
                    retryable = False
                elif status_code == 429:
                    category = "rate_limit"
                    retryable = True
                elif status_code in (408, 500, 502, 503, 504):
                    category = "service_unavailable"
                    retryable = True
                elif status_code == 401:
                    category = "authentication"
                    retryable = False
                elif status_code == 403:
                    category = "permission"
                    retryable = False
                elif status_code == 404:
                    category = "model_not_found"
                    retryable = False
                elif status_code == 400:
                    category = "invalid_request"
                    retryable = False
                else:
                    category = err_cat or "http_error"
                    retryable = status_code in self.RETRYABLE_STATUS_CODES

                last_error = GeminiError(
                    self._redact(
                        f"Gemini API HTTP {status_code} for model {use_model}: "
                        f"{exc.reason} - {error_body[:500]}"
                    ),
                    category=category,
                    retryable=retryable,
                    status_code=status_code,
                )

                if retryable and attempt < self.max_retries:
                    logger.warning(
                        "Gemini temporary error (HTTP %d). Retrying in %.1fs "
                        "(attempt %d/%d)...",
                        status_code, backoff, attempt, self.max_retries,
                    )
                    time.sleep(backoff)
                    backoff *= 2
                    continue

                self._record_metric(
                    "gemini", use_model, latency_ms, 0, 0,
                    "FAILED", str(last_error)
                )
                raise last_error from exc

            except (
                urllib.error.URLError,
                TimeoutError,
                socket.timeout,
                ConnectionError,
            ) as exc:
                latency_ms = (time.perf_counter() - t0) * 1000
                last_error = GeminiError(
                    self._redact(f"Gemini connection timeout/error: {exc}"),
                    category="network",
                    retryable=True,
                )
                if attempt < self.max_retries:
                    logger.warning(
                        "Gemini network error. Retrying in %.1fs...", backoff
                    )
                    time.sleep(backoff)
                    backoff *= 2
                    continue

                self._record_metric(
                    "gemini", use_model, latency_ms, 0, 0,
                    "FAILED", str(last_error)
                )
                raise last_error from exc

            except GeminiError as exc:
                latency_ms = (time.perf_counter() - t0) * 1000
                self._record_metric(
                    "gemini", use_model, latency_ms, 0, 0,
                    "FAILED", self._redact(str(exc))
                )
                raise

            except Exception as exc:
                latency_ms = (time.perf_counter() - t0) * 1000
                last_error = GeminiError(
                    self._redact(f"Gemini unexpected response error: {exc}"),
                    category="unexpected",
                    retryable=False,
                )
                self._record_metric(
                    "gemini", use_model, latency_ms, 0, 0,
                    "FAILED", str(last_error)
                )
                raise last_error from exc

        raise GeminiError(
            f"Gemini failed after {self.max_retries} attempts: "
            f"{self._redact(str(last_error))}"
        )


class DeployClient(BaseLLMClient):
    """OpenAI-compatible REST client for Deploy Models (DeepSeek V4.1 Flash).

    Endpoint contract: POST {base_url}/chat/completions with Bearer auth and
    ``response_format={"type": "json_object"}`` for structured output.

    Configuration is centralized and environment-driven; the API key is read
    ONLY from the environment so it can never be committed to a config file:

      DEPLOY_API_KEY     Bearer credential (required; never logged)
      DEPLOY_BASE_URL    OpenAI-compatible root
                         (default: https://api-cdn.deploy.com/api/v1)
      DEPLOY_MODEL       primary model
                         (default: deepseek-ai/deepseek-v4.1-flash-1017)
      DEPLOY_LITE_MODEL  model for "lite"-routed agents (default: primary)

    Token usage, latency, retries with exponential backoff, timeout handling,
    and failure categorization mirror GeminiClient so HybridLLMClient treats
    both primaries identically.
    """

    DEFAULT_BASE_URL = "https://api-cdn.deploy.com/api/v1"
    DEFAULT_MODEL = "deepseek-ai/deepseek-v4.1-flash-1017"
    RETRYABLE_STATUS_CODES = (408, 409, 425, 429, 500, 502, 503, 504)

    def __init__(self, config: dict[str, Any]):
        super().__init__()
        self.api_key = os.environ.get("DEPLOY_API_KEY", "").strip()
        self.base_url = (
            os.environ.get("DEPLOY_BASE_URL", "").strip()
            or str(config.get("base_url", "")).strip()
            or self.DEFAULT_BASE_URL
        ).rstrip("/")
        self.default_model = (
            os.environ.get("DEPLOY_MODEL", "").strip()
            or str(config.get("model", "")).strip()
            or self.DEFAULT_MODEL
        )
        self.model = self.default_model
        self.lite_model = (
            os.environ.get("DEPLOY_LITE_MODEL", "").strip()
            or str(config.get("lite_model", "")).strip()
            or self.default_model
        )
        self.reasoning_model = (
            os.environ.get("DEPLOY_REASONING_MODEL", "").strip()
            or str(config.get("reasoning_model", "")).strip()
            or self.default_model
        )
        self.temperature = float(config.get("temperature", 0.55))
        self.timeout = int(config.get("timeout_seconds", 60))
        self.max_retries = max(1, int(config.get("max_retries", 3)))
        self.max_tokens = _positive_int(config.get("max_tokens"), 0) or None

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _redact(self, text: str) -> str:
        """Remove the credential from any text that may be raised or logged."""
        if self.api_key and self.api_key in text:
            text = text.replace(self.api_key, "***REDACTED***")
        return text

    def list_models(self, timeout: float = 10.0) -> list[str]:
        """Query the Deploy /models catalog (OpenAI-compatible)."""
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(
            f"{self.base_url}/models",
            headers=headers,
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise DeployError(
                self._redact(
                    f"Deploy /models HTTP {exc.code}: {exc.reason} - {body[:300]}"
                ),
                category="authentication" if exc.code == 401 else (
                    "permission" if exc.code == 403 else "http_error"
                ),
                retryable=exc.code in self.RETRYABLE_STATUS_CODES,
                status_code=exc.code,
            ) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
            raise DeployError(
                self._redact(f"Deploy /models connection error: {exc}"),
                category="network",
                retryable=True,
            ) from exc

        entries = data.get("data") if isinstance(data, dict) else []
        if not isinstance(entries, list):
            return []
        return [
            str(entry.get("id")).strip()
            for entry in entries
            if isinstance(entry, dict) and str(entry.get("id") or "").strip()
        ]

    def check_health(self, verify_model: bool = True, timeout: float = 10.0) -> dict[str, Any]:
        """Diagnostic check for Deploy endpoint reachability, key, and model availability."""
        health: dict[str, Any] = {
            "provider": "deploy",
            "base_url": self.base_url,
            "model": self.default_model,
            "lite_model": self.lite_model,
            "configured": self.is_configured(),
            "reachable": False,
            "model_available": None,
            "available_models": [],
            "error": None,
            "error_category": None,
        }
        try:
            models = self.list_models(timeout=timeout)
            health["reachable"] = True
            health["available_models"] = models
            if verify_model and models:
                health["model_available"] = self.default_model in set(models)
        except DeployError as exc:
            health["error"] = self._redact(str(exc))
            health["error_category"] = exc.category
            if exc.status_code is not None:
                health["reachable"] = True
        except Exception as exc:
            health["error"] = self._redact(f"{type(exc).__name__}: {exc}")
            health["error_category"] = "unexpected"
        if not self.is_configured() and health["error"] is None:
            health["error"] = "DEPLOY_API_KEY is not set."
            health["error_category"] = "configuration"
        health["healthy"] = bool(
            health["configured"]
            and health["reachable"]
            and health["error"] is None
            and (health["model_available"] is not False)
        )
        return health

    def chat_json(self, system_prompt: str, user_payload: dict[str, Any], model: str | None = None) -> str:
        use_model = model or self.default_model

        if not self.api_key:
            message = "DEPLOY_API_KEY is not set."
            self._record_metric("deploy", use_model, 0, 0, 0, "FAILED", message)
            raise DeployError(message, category="configuration", retryable=False)

        url = f"{self.base_url}/chat/completions"
        request_body: dict[str, Any] = {
            "model": use_model,
            "stream": False,
            "temperature": self.temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(user_payload, ensure_ascii=False, indent=2),
                },
            ],
        }
        if self.max_tokens:
            request_body["max_tokens"] = self.max_tokens

        data_bytes = json.dumps(request_body).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        backoff = 1.0
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            t0 = time.perf_counter()
            req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    latency_ms = (time.perf_counter() - t0) * 1000
                    parsed_resp = json.loads(response.read().decode("utf-8"))

                if not isinstance(parsed_resp, dict):
                    raise DeployError(
                        "Deploy response must be a JSON object.",
                        category="malformed_response",
                    )

                choices = parsed_resp.get("choices")
                if not isinstance(choices, list) or not choices:
                    raise DeployError(
                        "Deploy returned no choices.", category="empty_response"
                    )

                first = choices[0] if isinstance(choices[0], dict) else {}
                finish_reason = first.get("finish_reason")
                message_obj = first.get("message")
                content = message_obj.get("content") if isinstance(message_obj, dict) else None

                usage = parsed_resp.get("usage")
                usage = usage if isinstance(usage, dict) else {}
                in_tokens = _positive_int(usage.get("prompt_tokens"), 0)
                out_tokens = _positive_int(usage.get("completion_tokens"), 0)

                # finish_reason == "length" means the completion was cut off
                # by the token limit: incomplete structured output must be
                # rejected explicitly, never parsed or silently repaired.
                if finish_reason == "length":
                    raise DeployTruncatedError(
                        f"Deploy stopped at the model token limit for {use_model} "
                        f"after {out_tokens} completion tokens (finish_reason=length). "
                        "The response is incomplete and was rejected. Raise "
                        "llm.deploy.max_tokens in settings.json or shorten the "
                        "requested output.",
                        category="truncated",
                    )

                if not isinstance(content, str) or not content.strip():
                    raise DeployError(
                        "Deploy response contained empty or invalid content.",
                        category="empty_response",
                    )

                self._record_metric(
                    provider="deploy",
                    model=use_model,
                    latency_ms=latency_ms,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    status="SUCCESS",
                    finish_reason=finish_reason,
                )
                return content

            except urllib.error.HTTPError as exc:
                latency_ms = (time.perf_counter() - t0) * 1000
                error_body = ""
                try:
                    error_body = exc.read().decode("utf-8", errors="replace")
                except Exception:
                    pass

                status_code = exc.code
                retryable = status_code in self.RETRYABLE_STATUS_CODES

                if status_code == 429:
                    category = "rate_limit"
                elif status_code in (408, 409, 425, 500, 502, 503, 504):
                    category = "service_unavailable"
                elif status_code == 401:
                    category = "authentication"
                elif status_code == 403:
                    category = "permission"
                elif status_code == 404:
                    category = "model_not_found"
                elif status_code == 400:
                    category = "invalid_request"
                else:
                    category = "http_error"

                last_error = DeployError(
                    self._redact(
                        f"Deploy API HTTP {status_code} for model {use_model}: "
                        f"{exc.reason} - {error_body[:500]}"
                    ),
                    category=category,
                    retryable=retryable,
                    status_code=status_code,
                )

                if retryable and attempt < self.max_retries:
                    logger.warning(
                        "Deploy temporary error (HTTP %d). Retrying in %.1fs "
                        "(attempt %d/%d)...",
                        status_code, backoff, attempt, self.max_retries,
                    )
                    time.sleep(backoff)
                    backoff *= 2
                    continue

                self._record_metric(
                    "deploy", use_model, latency_ms, 0, 0, "FAILED", str(last_error)
                )
                raise last_error from exc

            except (
                urllib.error.URLError,
                TimeoutError,
                socket.timeout,
                ConnectionError,
            ) as exc:
                latency_ms = (time.perf_counter() - t0) * 1000
                last_error = DeployError(
                    self._redact(f"Deploy connection timeout/error: {exc}"),
                    category="network",
                    retryable=True,
                )
                if attempt < self.max_retries:
                    logger.warning(
                        "Deploy network error. Retrying in %.1fs (attempt %d/%d)...",
                        backoff, attempt, self.max_retries,
                    )
                    time.sleep(backoff)
                    backoff *= 2
                    continue

                self._record_metric(
                    "deploy", use_model, latency_ms, 0, 0, "FAILED", str(last_error)
                )
                raise last_error from exc

            except DeployError as exc:
                latency_ms = (time.perf_counter() - t0) * 1000
                self._record_metric(
                    "deploy", use_model, latency_ms, 0, 0, "FAILED", self._redact(str(exc))
                )
                raise

            except Exception as exc:
                latency_ms = (time.perf_counter() - t0) * 1000
                last_error = DeployError(
                    self._redact(f"Deploy unexpected response error: {exc}"),
                    category="unexpected",
                    retryable=False,
                )
                self._record_metric(
                    "deploy", use_model, latency_ms, 0, 0, "FAILED", str(last_error)
                )
                raise last_error from exc

        raise DeployError(
            f"Deploy failed after {self.max_retries} attempts: "
            f"{self._redact(str(last_error))}"
        )


class MockLLMClient(BaseLLMClient):
    """Deterministic mock client for testing, regression testing, and benchmarks."""

    def __init__(self, responses: dict[str, str] | None = None, default_response: str | None = None):
        super().__init__()
        self.responses = responses or {}
        self.default_response = default_response or '{"status": "mock_ok"}'
        self.should_fail = False
        self.simulated_latency_ms = 15.0

    def chat_json(self, system_prompt: str, user_payload: dict[str, Any], model: str | None = None) -> str:
        if self.should_fail:
            self._record_metric("mock", "mock-fail", self.simulated_latency_ms, 10, 0, "FAILED", "Simulated failure")
            raise LLMError("Simulated Mock failure")

        # Check if matching key in responses
        content = self.default_response
        for key, resp in self.responses.items():
            if key in system_prompt or key in json.dumps(user_payload):
                content = resp
                break

        self._record_metric(
            provider="mock",
            model=model or "mock-model",
            latency_ms=self.simulated_latency_ms,
            input_tokens=50,
            output_tokens=75,
            status="SUCCESS",
        )
        return content


class HybridLLMClient(BaseLLMClient):
    """Router orchestrating explicitly selected LLM providers with controlled
    concurrency, model routing, and unified telemetry.

    Provider selection (config/settings.json -> llm, or TERRAMIND_LLM_PROVIDER):
      provider: "hybrid"  -> primary decides ("gemini" | "deploy" | "ollama");
                             fallback to Ollama ONLY if allow_fallback=True
      provider: "gemini"  -> Gemini API Free Tier explicitly selected
      provider: "deploy"  -> DeepSeek Deploy explicitly selected
      provider: "ollama"  -> Local Ollama explicitly selected
      provider: "mock"    -> deterministic test client

    No silent provider switching:
      - provider="gemini" NEVER routes to Deploy even if primary="deploy".
      - provider="deploy" NEVER routes to Gemini even if primary="gemini".
      - When allow_fallback=False (the production default), failures raise
        loudly without switching to Ollama or any other provider.
    """

    def __init__(self, config: dict[str, Any], *, multi_provider_failover: bool | None = None):
        super().__init__()
        self.config = config
        selection = resolve_llm_selection(config)
        self.provider_mode = selection["provider"]
        self.primary_name = selection["primary"]
        self.active_provider = selection["active_provider"]
        self.selected_via = selection["selected_via"]
        self.allow_fallback = selection["allow_fallback"]
        self.multi_provider_failover = (
            bool(multi_provider_failover)
            if multi_provider_failover is not None
            else bool(config.get("multi_provider_failover", False))
        )
        max_concurrency = int(config.get("max_concurrency", 2))
        self.semaphore = threading.Semaphore(max_concurrency)

        # Clients
        gemini_cfg = config.get("gemini", config)
        ollama_cfg = config.get("ollama", config)
        deploy_cfg = config.get("deploy", config)
        self.gemini = GeminiClient(gemini_cfg)
        self.ollama = OllamaClient(ollama_cfg)
        self.deploy = DeployClient(deploy_cfg)
        self.mock = MockLLMClient()

        # Routing rules: agent role -> "lite" or "standard".
        self.routing = config.get("model_routing", {})

    def set_agent_context(self, agent_role: str) -> None:
        """Sets current agent context for model routing and logging."""
        super().set_agent_context(agent_role)
        self.gemini.set_agent_context(agent_role)
        self.deploy.set_agent_context(agent_role)
        self.ollama.set_agent_context(agent_role)
        self.mock.set_agent_context(agent_role)

    def _resolve_model(self, agent_role: str | None) -> tuple[str, str]:
        """Resolve Gemini model tier from configurable exact agent-role routing."""
        tier = self.routing.get(agent_role, "standard") if isinstance(agent_role, str) else "standard"
        if tier == "lite":
            return self.gemini.lite_model, "lite"
        if tier == "reasoning":
            return self.gemini.reasoning_model, "reasoning"
        return self.gemini.default_model, "standard"

    def _resolve_deploy_model(self, agent_role: str | None) -> tuple[str, str]:
        """Resolve Deploy (DeepSeek) model tier from configurable exact agent-role routing."""
        tier = self.routing.get(agent_role, "standard") if isinstance(agent_role, str) else "standard"
        if tier == "lite":
            return self.deploy.lite_model, "lite"
        if tier == "reasoning":
            return self.deploy.reasoning_model, "reasoning"
        return self.deploy.default_model, "standard"

    def _select_primary(self) -> tuple[BaseLLMClient, str]:
        """Resolve the explicitly configured primary provider client and label."""
        if self.provider_mode == "gemini":
            return self.gemini, "gemini"
        if self.provider_mode == "deploy":
            return self.deploy, "deploy"
        if self.provider_mode == "ollama":
            return self.ollama, "ollama"
        if self.primary_name == "deploy":
            return self.deploy, "deploy"
        if self.primary_name == "ollama":
            return self.ollama, "ollama"
        return self.gemini, "gemini"

    def check_health(self, verify_model: bool = True, timeout: float = 10.0) -> dict[str, Any]:
        """Run health diagnostics against the explicitly selected provider."""
        if self.provider_mode == "mock" or os.environ.get("MOCK_LLM") == "1":
            return {
                "provider": "mock",
                "configured": True,
                "reachable": True,
                "healthy": True,
                "selected_via": self.selected_via,
                "allow_fallback": self.allow_fallback,
            }
        client, label = self._select_primary()
        report = client.check_health(verify_model=verify_model, timeout=timeout)
        report["provider_mode"] = self.provider_mode
        report["primary"] = self.primary_name
        report["active_provider"] = label
        report["selected_via"] = self.selected_via
        report["allow_fallback"] = self.allow_fallback
        return report

    def chat_json(self, system_prompt: str, user_payload: dict[str, Any], model: str | None = None) -> str:
        with self.semaphore:
            # 1. Force Mock Mode if configured or env var set
            if self.provider_mode == "mock" or os.environ.get("MOCK_LLM") == "1":
                if self.agent_role:
                    self.mock.set_agent_context(self.agent_role)
                res = self.mock.chat_json(system_prompt, user_payload, model)
                self.last_metrics = dict(self.mock.last_metrics)
                self.metrics_history.append(self.last_metrics)
                return res

            # 2. Pure Ollama mode (explicit provider="ollama" or hybrid primary="ollama")
            if self.provider_mode == "ollama" or (
                self.provider_mode == "hybrid" and self.primary_name == "ollama"
            ):
                if self.agent_role:
                    self.ollama.set_agent_context(self.agent_role)
                res = self.ollama.chat_json(system_prompt, user_payload, model)
                self.last_metrics = dict(self.ollama.last_metrics)
                self.metrics_history.append(self.last_metrics)
                return res

            # 3. Cloud provider mode: explicitly selected primary (gemini or deploy).
            primary, primary_label = self._select_primary()
            if self.agent_role and hasattr(primary, "set_agent_context"):
                primary.set_agent_context(self.agent_role)

            if primary_label == "deploy":
                resolved_primary_model, _tier = self._resolve_deploy_model(self.agent_role)
            else:
                resolved_primary_model, _tier = self._resolve_model(self.agent_role)
            target_primary_model = model or resolved_primary_model

            primary_error: LLMError | None = None
            failover_active = (
                bool(getattr(self, "multi_provider_failover", False))
                or os.environ.get("LLM_FAILOVER_ENABLED", "").strip().lower() in ("true", "1")
            )

            if failover_active:
                from core.provider_manager import get_provider_manager
                mgr = get_provider_manager()
                p_stats = mgr.stats.get(primary_label)
                p_breaker = mgr.breakers.get(primary_label)
                in_cooldown = bool(p_stats and p_stats.is_in_quota_cooldown(mgr._clock()))
                breaker_open = bool(p_breaker and p_breaker.state == "OPEN")
                if in_cooldown or breaker_open:
                    reason = "daily_quota_exhausted cooldown" if in_cooldown else "circuit breaker OPEN"
                    mp_res = mgr.execute_json(
                        agent_name=self.agent_role or "manager",
                        system_prompt=system_prompt,
                        user_payload=user_payload,
                    )
                    self.last_metrics = {
                        "status": "FAILOVER",
                        "provider": mp_res["provider"],
                        "model": mp_res["model"],
                        "primary_provider": primary_label,
                        "primary_error": f"{primary_label} skipped ({reason})",
                        "retry_count": mp_res.get("retry_count", 0),
                        "attempts": mp_res.get("attempts", 1),
                        "failover_events": mp_res["failover_events"],
                        "fallback_reason": mp_res.get("fallback_reason") or reason,
                        "latency_ms": mp_res["latency_ms"],
                    }
                    self.metrics_history.append(self.last_metrics)
                    return mp_res["raw_text"]

            if primary.is_configured():
                try:
                    res = primary.chat_json(
                        system_prompt, user_payload, target_primary_model
                    )
                    self.last_metrics = dict(primary.last_metrics)
                    self.metrics_history.append(self.last_metrics)
                    return res
                except (GeminiError, DeployError) as exc:
                    primary_error = exc
                    logger.warning(
                        "%s primary failed (%s, category=%s).",
                        primary_label.capitalize(),
                        exc,
                        exc.category,
                    )
                    # Multi-provider resilient failover when enabled via LLM_FAILOVER_ENABLED=true
                    # Handles HTTP 429 daily quota exhaustion, 429 transient rate limit, 503, auth errors, and timeouts.
                    failover_eligible = exc.retryable or exc.category in (
                        "daily_quota_exhausted",
                        "rate_limit",
                        "service_unavailable",
                        "authentication",
                        "permission",
                    )
                    failover_active = (
                        bool(getattr(self, "multi_provider_failover", False))
                        or os.environ.get("LLM_FAILOVER_ENABLED", "").strip().lower() in ("true", "1")
                    )
                    if failover_active and failover_eligible:
                        from core.provider_manager import get_provider_manager
                        mgr = get_provider_manager()
                        if primary_label in mgr.stats and exc.category == "daily_quota_exhausted":
                            mgr.stats[primary_label].quota_exhausted_until = mgr._clock() + mgr.quota_cooldown_s
                            mgr.stats[primary_label].last_http_status = 429
                            mgr.stats[primary_label].last_error_class = "QUOTA_EXHAUSTED"
                        mp_res = mgr.execute_json(
                            agent_name=self.agent_role or "manager",
                            system_prompt=system_prompt,
                            user_payload=user_payload,
                        )
                        self.last_metrics = {
                            "status": "FAILOVER",
                            "provider": mp_res["provider"],
                            "model": mp_res["model"],
                            "primary_provider": primary_label,
                            "primary_error": str(exc),
                            "retry_count": mp_res.get("retry_count", 0),
                            "attempts": mp_res.get("attempts", 1),
                            "failover_events": mp_res["failover_events"],
                            "fallback_reason": mp_res.get("fallback_reason", exc.category),
                            "latency_ms": mp_res["latency_ms"],
                        }
                        self.metrics_history.append(self.last_metrics)
                        return mp_res["raw_text"]
                    if not self.allow_fallback or not exc.retryable:
                        raise
            else:
                if primary_label == "deploy":
                    primary_error = DeployError(
                        "DEPLOY_API_KEY is not set.",
                        category="configuration",
                        retryable=False,
                    )
                    if not self.allow_fallback:
                        raise DeployError(
                            "Deploy is not configured and Ollama fallback is disabled.",
                            category="configuration",
                            retryable=False,
                        )
                else:
                    primary_error = GeminiError(
                        "GEMINI_API_KEY is not set.",
                        category="configuration",
                        retryable=False,
                    )
                    if not self.allow_fallback:
                        raise GeminiError(
                            "Gemini is not configured and Ollama fallback is disabled.",
                            category="configuration",
                            retryable=False,
                        )

            # 4. Fallback ONLY when allow_fallback=True was explicitly opted into.
            # Do not pass a primary-provider model name into Ollama.
            logger.info(
                "Executing via local Ollama fallback (model: %s)...",
                self.ollama.model,
            )

            if self.agent_role:
                self.ollama.set_agent_context(self.agent_role)

            try:
                res = self.ollama.chat_json(system_prompt, user_payload)
            except Exception as exc:
                self.last_metrics = dict(self.ollama.last_metrics)
                self.last_metrics.update({
                    "status": "FAILED",
                    "primary_provider": primary_label,
                    "fallback_provider": "ollama",
                    "primary_error_category": primary_error.category,
                    "primary_error": str(primary_error),
                    "primary_error_status_code": primary_error.status_code,
                    "fallback_error": str(exc),
                })
                self.metrics_history.append(self.last_metrics)
                raise

            self.last_metrics = dict(self.ollama.last_metrics)
            self.last_metrics.update({
                "status": "FALLBACK",
                "primary_provider": primary_label,
                "fallback_provider": "ollama",
                "primary_error_category": primary_error.category,
                "primary_error": str(primary_error),
                "primary_error_status_code": primary_error.status_code,
            })
            self.metrics_history.append(self.last_metrics)
            return res
