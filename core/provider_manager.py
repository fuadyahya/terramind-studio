"""Centralized Multi-Provider LLM Manager with Retry Engine, Circuit Breakers & Budget Control.

Provider priority order (configurable via LLM_PROVIDER_ORDER):
  1. OpenAI API  (primary cloud)
  2. Groq API    (first cloud fallback)
  3. Gemini API  (secondary cloud fallback)
  4. Ollama      (local fallback for compatible lightweight tasks)

Features:
  - Strict error classification: TRANSIENT vs PERMANENT (never retries invalid keys/models/billing)
  - Exponential backoff (2s * 2^n, max 60s) + jitter + Retry-After header support + cancellation
  - Per-provider Circuit Breaker (CLOSED -> OPEN -> HALF_OPEN automatic recovery)
  - Agent capability matching (prevents routing heavy research/fact-checking to weak 3B local models)
  - Fallback JSON schema validation & retry
  - Secret redaction in all logs, errors, and dashboard telemetry
  - Per-job & monthly cost tracking and budget enforcement
  - Raises AllProvidersUnavailableError (WAITING_FOR_PROVIDER) when all compatible providers are down
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER_ORDER: tuple[str, ...] = ("openai", "groq", "gemini", "ollama")

# Secret patterns redacted from all logs, errors, and dashboard payloads
_SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{12,}|gsk_[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{20,}|Bearer\s+[A-Za-z0-9_\-\.]{12,})"
)


def redact_secrets(text: str, explicit_secrets: list[str] | None = None) -> str:
    """Ensure API keys and bearer tokens NEVER appear in logs, errors, or UI."""
    out = str(text or "")
    for sec in (explicit_secrets or []):
        if sec and len(sec) >= 6:
            out = out.replace(sec, "[REDACTED]")
    out = _SECRET_RE.sub("[REDACTED]", out)
    # Also strip ?key=... query parameters
    out = re.sub(r"([?&]key=)[^&\s]+", r"\1[REDACTED]", out)
    return out


# ---------------------------------------------------------------------------
# Structured Exceptions & Error Classification
# ---------------------------------------------------------------------------
class ProviderCallError(RuntimeError):
    """Normalized error raised by a provider adapter."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        error_class: str = "TRANSIENT",  # TRANSIENT | PERMANENT
        category: str = "unknown",
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(redact_secrets(message))
        self.provider = provider
        self.error_class = error_class
        self.category = category
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds

    @property
    def is_transient(self) -> bool:
        return self.error_class == "TRANSIENT"


class AllProvidersUnavailableError(RuntimeError):
    """Raised when every authorized compatible provider is unavailable (job -> WAITING_FOR_PROVIDER)."""

    def __init__(self, message: str, *, events: list[str] | None = None, stage_status: str = "WAITING_FOR_PROVIDER") -> None:
        super().__init__(redact_secrets(message))
        self.events = list(events or [])
        self.stage_status = stage_status


class BudgetExceededError(RuntimeError):
    """Raised when a job or monthly spending cap would be exceeded."""


def parse_retry_after(header_val: str | None) -> float | None:
    """Parse HTTP Retry-After header (delta-seconds or HTTP-date)."""
    if not header_val:
        return None
    raw = str(header_val).strip()
    if not raw:
        return None
    try:
        secs = float(raw)
        return max(0.0, secs)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(0.0, delta)
    except Exception:
        return None


def classify_http_error(status_code: int | None, body: str = "") -> tuple[str, str]:
    """Return (error_class: TRANSIENT|PERMANENT, category)."""
    low = str(body or "").lower()
    if status_code in (401, 403):
        return "PERMANENT", "invalid_api_key_or_unauthorized"
    if status_code == 404:
        return "PERMANENT", "invalid_model_or_endpoint"
    if status_code == 402 or any(k in low for k in ("insufficient_quota", "billing", "credit balance", "insufficient credits")):
        return "PERMANENT", "insufficient_credits_or_billing"
    if status_code in (400, 422):
        if any(k in low for k in ("model", "not found", "does not exist")):
            return "PERMANENT", "invalid_model"
        return "PERMANENT", "invalid_request_schema"
    if status_code == 429:
        return "TRANSIENT", "rate_limit"
    if status_code in (408, 500, 502, 503, 504):
        return "TRANSIENT", f"http_{status_code}"
    if any(k in low for k in ("timeout", "timed out", "connection reset", "temporarily unavailable", "high demand", "overloaded")):
        return "TRANSIENT", "network_or_overload"
    return "TRANSIENT", "unknown_transient"


# ---------------------------------------------------------------------------
# Retry Policy & Per-Provider Circuit Breaker
# ---------------------------------------------------------------------------
@dataclass
class RetryPolicy:
    initial_delay_s: float = 2.0
    multiplier: float = 2.0
    max_delay_s: float = 60.0
    jitter: bool = True
    max_attempts: int = 4
    max_total_duration_s: float = 180.0

    def compute_delay(self, attempt_index: int, retry_after_s: float | None = None) -> float:
        """Compute bounded backoff delay (attempt_index starts at 1 for first retry)."""
        if retry_after_s is not None and retry_after_s >= 0.0:
            return min(self.max_delay_s, float(retry_after_s))
        base = min(self.max_delay_s, self.initial_delay_s * (self.multiplier ** max(0, attempt_index - 1)))
        if self.jitter:
            base = base * random.uniform(0.75, 1.25)
        return min(self.max_delay_s, round(base, 3))


class CircuitBreaker:
    """Per-provider circuit breaker: CLOSED -> OPEN -> HALF_OPEN."""

    def __init__(self, *, failure_threshold: int = 3, recovery_timeout_s: float = 60.0, clock: Callable[[], float] | None = None) -> None:
        self.failure_threshold = max(1, int(failure_threshold))
        self.recovery_timeout_s = max(1.0, float(recovery_timeout_s))
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._state = "CLOSED"
        self._consecutive_failures = 0
        self._opened_at: float | None = None

    @property
    def state(self) -> str:
        with self._lock:
            if self._state == "OPEN" and self._opened_at is not None:
                if (self._clock() - self._opened_at) >= self.recovery_timeout_s:
                    self._state = "HALF_OPEN"
            return self._state

    def allow_request(self) -> bool:
        st = self.state
        return st in ("CLOSED", "HALF_OPEN")

    def record_success(self) -> None:
        with self._lock:
            self._state = "CLOSED"
            self._consecutive_failures = 0
            self._opened_at = None

    def record_failure(self, *, force_open: bool = False) -> None:
        with self._lock:
            self._consecutive_failures += 1
            if force_open or self._state == "HALF_OPEN" or self._consecutive_failures >= self.failure_threshold:
                self._state = "OPEN"
                self._opened_at = self._clock()


# ---------------------------------------------------------------------------
# Capabilities, Response, and Provider Adapters
# ---------------------------------------------------------------------------
@dataclass
class ProviderCapabilities:
    reasoning_tier: str  # "cloud_strong" | "local_light"
    context_window: int
    max_output_tokens: int
    structured_json: bool = True
    cost_per_1k_input_usd: float = 0.0
    cost_per_1k_output_usd: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProviderResponse:
    text: str
    provider: str
    model: str
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0


class BaseProviderAdapter:
    name: str = "base"

    def __init__(self, *, model: str, api_key: str = "", base_url: str = "", timeout: float = 60.0) -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = float(timeout)
        self.capabilities = ProviderCapabilities("cloud_strong", 128000, 4096)

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def check_health(self, timeout: float = 5.0) -> dict[str, Any]:
        return {
            "provider": self.name,
            "model": self.model,
            "configured": self.is_configured(),
            "reachable": self.is_configured(),
            "capabilities": self.capabilities.to_dict(),
        }

    def generate_json(self, system_prompt: str, user_payload: dict[str, Any], *, model: str | None = None, timeout: float | None = None) -> ProviderResponse:
        raise NotImplementedError

    def _estimate_cost(self, in_tok: int, out_tok: int) -> float:
        return round(
            (in_tok / 1000.0) * self.capabilities.cost_per_1k_input_usd
            + (out_tok / 1000.0) * self.capabilities.cost_per_1k_output_usd,
            6,
        )


class _OpenAICompatibleAdapter(BaseProviderAdapter):
    """Shared adapter for OpenAI & Groq (OpenAI-compatible /chat/completions)."""

    def generate_json(self, system_prompt: str, user_payload: dict[str, Any], *, model: str | None = None, timeout: float | None = None) -> ProviderResponse:
        if not self.is_configured():
            raise ProviderCallError(
                f"{self.name.upper()} API key is not configured.",
                provider=self.name,
                error_class="PERMANENT",
                category="missing_api_key",
            )
        use_model = model or self.model
        use_timeout = float(timeout or self.timeout)
        url = f"{self.base_url}/chat/completions"
        body = {
            "model": use_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
            "temperature": 0.45,
            "response_format": {"type": "json_object"},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=use_timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            e_cls, cat = classify_http_error(exc.code, err_body)
            ra = parse_retry_after(exc.headers.get("Retry-After") if exc.headers else None)
            raise ProviderCallError(
                f"{self.name} HTTP {exc.code}: {redact_secrets(err_body, [self.api_key])}",
                provider=self.name,
                error_class=e_cls,
                category=cat,
                status_code=exc.code,
                retry_after_seconds=ra,
            ) from exc
        except (TimeoutError, socket.timeout, ConnectionResetError, urllib.error.URLError) as exc:
            raise ProviderCallError(
                f"{self.name} network/timeout error: {redact_secrets(str(exc), [self.api_key])}",
                provider=self.name,
                error_class="TRANSIENT",
                category="network_timeout",
            ) from exc

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        text = str((((raw.get("choices") or [{}])[0].get("message") or {}).get("content")) or "").strip()
        usage = raw.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or 0)
        return ProviderResponse(
            text=text,
            provider=self.name,
            model=use_model,
            latency_ms=latency_ms,
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=self._estimate_cost(in_tok, out_tok),
        )


class OpenAIAdapter(_OpenAICompatibleAdapter):
    name = "openai"

    def __init__(self, *, model: str = "gpt-4o-mini", api_key: str = "", base_url: str = "https://api.openai.com/v1", timeout: float = 60.0) -> None:
        super().__init__(model=model, api_key=api_key, base_url=base_url, timeout=timeout)
        self.capabilities = ProviderCapabilities("cloud_strong", 128000, 16384, True, 0.00015, 0.00060)


class GroqAdapter(_OpenAICompatibleAdapter):
    name = "groq"

    def __init__(self, *, model: str = "llama-3.3-70b-versatile", api_key: str = "", base_url: str = "https://api.groq.com/openai/v1", timeout: float = 60.0) -> None:
        super().__init__(model=model, api_key=api_key, base_url=base_url, timeout=timeout)
        self.capabilities = ProviderCapabilities("cloud_strong", 128000, 8192, True, 0.00059, 0.00079)


class GeminiAdapter(BaseProviderAdapter):
    name = "gemini"

    def __init__(
        self,
        *,
        model: str = "gemini-3.8-flash",
        fallback_models: tuple[str, ...] = ("gemini-3.5-flash-lite",),
        api_key: str = "",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        timeout: float = 60.0,
    ) -> None:
        super().__init__(model=model, api_key=api_key, base_url=base_url, timeout=timeout)
        self.fallback_models = tuple(m for m in fallback_models if m and m != model)
        self.capabilities = ProviderCapabilities("cloud_strong", 1000000, 8192, True, 0.0, 0.0)

    def generate_json(self, system_prompt: str, user_payload: dict[str, Any], *, model: str | None = None, timeout: float | None = None) -> ProviderResponse:
        if not self.is_configured():
            raise ProviderCallError(
                "GEMINI_API_KEY is not configured.",
                provider=self.name,
                error_class="PERMANENT",
                category="missing_api_key",
            )
        use_model = model or self.model
        use_timeout = float(timeout or self.timeout)
        url = f"{self.base_url}/models/{use_model}:generateContent?key={self.api_key}"
        body = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": json.dumps(user_payload, ensure_ascii=False)}]}],
            "generationConfig": {"temperature": 0.45, "responseMimeType": "application/json"},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=use_timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            e_cls, cat = classify_http_error(exc.code, err_body)
            ra = parse_retry_after(exc.headers.get("Retry-After") if exc.headers else None)
            raise ProviderCallError(
                f"gemini HTTP {exc.code}: {redact_secrets(err_body, [self.api_key])}",
                provider=self.name,
                error_class=e_cls,
                category=cat,
                status_code=exc.code,
                retry_after_seconds=ra,
            ) from exc
        except (TimeoutError, socket.timeout, ConnectionResetError, urllib.error.URLError) as exc:
            raise ProviderCallError(
                f"gemini network/timeout error: {redact_secrets(str(exc), [self.api_key])}",
                provider=self.name,
                error_class="TRANSIENT",
                category="network_timeout",
            ) from exc

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        cands = raw.get("candidates") or [{}]
        parts = ((cands[0].get("content") or {}).get("parts")) or [{}]
        text = str(parts[0].get("text") or "").strip()
        um = raw.get("usageMetadata") or {}
        in_tok = int(um.get("promptTokenCount") or 0)
        out_tok = int(um.get("candidatesTokenCount") or 0)
        return ProviderResponse(
            text=text,
            provider=self.name,
            model=use_model,
            latency_ms=latency_ms,
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=0.0,
        )


class OllamaAdapter(BaseProviderAdapter):
    name = "ollama"

    def __init__(self, *, model: str = "qwen2.5:3b", base_url: str = "http://127.0.0.1:11434", timeout: float = 300.0) -> None:
        super().__init__(model=model, api_key="", base_url=base_url, timeout=timeout)
        self.capabilities = ProviderCapabilities("local_light", 8192, 1600, True, 0.0, 0.0)

    def is_configured(self) -> bool:
        return bool(self.base_url and self.model)

    def check_health(self, timeout: float = 3.0) -> dict[str, Any]:
        reachable = False
        models: list[str] = []
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                models = [str(m.get("name") or "") for m in (data.get("models") or [])]
                reachable = True
        except Exception:
            reachable = False
        return {
            "provider": self.name,
            "model": self.model,
            "configured": self.is_configured(),
            "reachable": reachable,
            "model_installed": any(self.model in m for m in models),
            "capabilities": self.capabilities.to_dict(),
        }

    def generate_json(self, system_prompt: str, user_payload: dict[str, Any], *, model: str | None = None, timeout: float | None = None) -> ProviderResponse:
        use_model = model or self.model
        use_timeout = float(timeout or self.timeout)
        url = f"{self.base_url}/api/chat"
        body = {
            "model": use_model,
            "stream": False,
            "format": "json",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
            "options": {"temperature": 0.45, "num_ctx": 8192, "num_predict": 1600},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=use_timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            e_cls, cat = classify_http_error(exc.code, str(exc))
            raise ProviderCallError(
                f"ollama HTTP {exc.code}: {exc}",
                provider=self.name,
                error_class=e_cls,
                category=cat,
                status_code=exc.code,
            ) from exc
        except (TimeoutError, socket.timeout, ConnectionResetError, urllib.error.URLError) as exc:
            raise ProviderCallError(
                f"ollama connection/timeout error: {exc}",
                provider=self.name,
                error_class="TRANSIENT",
                category="network_timeout",
            ) from exc

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        text = str(((raw.get("message") or {}).get("content")) or "").strip()
        return ProviderResponse(
            text=text,
            provider=self.name,
            model=use_model,
            latency_ms=latency_ms,
            input_tokens=int(raw.get("prompt_eval_count") or 0),
            output_tokens=int(raw.get("eval_count") or 0),
            estimated_cost_usd=0.0,
        )


# ---------------------------------------------------------------------------
# Agent Capability Requirements (Phase 2)
# ---------------------------------------------------------------------------
# Agents requiring strong cloud reasoning / verified evidence handling must NOT silently
# degrade to a weak 3B local model. Lightweight agents may fail over to Ollama cleanly.
CLOUD_REQUIRED_AGENTS: frozenset[str] = frozenset({
    "researcher",
    "fact checker",
    "fact_checker",
})

LIGHTWEIGHT_LOCAL_OK_AGENTS: frozenset[str] = frozenset({
    "manager",
    "studio director",
    "trend scout",
    "seo & publisher",
    "publisher",
    "growth analyst",
    "scriptwriter",
    "creative director",
    "storyboard",
    "visual planner",
    "animator",
    "editor",
    "quality controller",
})


@dataclass
class ProviderStats:
    requests: int = 0
    successes: int = 0
    failures: int = 0
    retries: int = 0
    failovers_from: int = 0
    total_latency_ms: float = 0.0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    last_success_at: str | None = None
    last_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        avg_lat = round(self.total_latency_ms / max(1, self.successes), 2) if self.successes else 0.0
        rate = round(self.successes / max(1, self.requests), 4) if self.requests else 1.0
        return {
            "requests": self.requests,
            "successes": self.successes,
            "failures": self.failures,
            "retries": self.retries,
            "failovers_from": self.failovers_from,
            "avg_latency_ms": avg_lat,
            "success_rate": rate,
            "total_tokens": self.total_tokens,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            "last_success_at": self.last_success_at,
            "last_error": self.last_error,
        }


class MultiProviderManager:
    """Centralized multi-provider orchestrator with retries, circuit breakers, and cost control."""

    def __init__(
        self,
        *,
        adapters: dict[str, BaseProviderAdapter] | None = None,
        provider_order: list[str] | tuple[str, ...] | None = None,
        failover_enabled: bool = True,
        retry_policy: RetryPolicy | None = None,
        job_budget_usd: float = 1.0,
        monthly_budget_usd: float = 25.0,
        max_concurrency: int = 2,
        sleep_fn: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.adapters: dict[str, BaseProviderAdapter] = adapters if adapters is not None else self._build_default_adapters()
        raw_order = provider_order or [
            p.strip().lower()
            for p in os.environ.get("LLM_PROVIDER_ORDER", ",".join(DEFAULT_PROVIDER_ORDER)).split(",")
            if p.strip()
        ]
        self.provider_order: list[str] = [p for p in raw_order if p in self.adapters] or list(self.adapters.keys())
        self.failover_enabled = bool(failover_enabled)
        self.retry_policy = retry_policy or RetryPolicy(
            max_attempts=int(os.environ.get("LLM_MAX_RETRIES", "4") or 4),
        )
        self.job_budget_usd = float(job_budget_usd)
        self.monthly_budget_usd = float(monthly_budget_usd)
        self.semaphore = threading.Semaphore(max(1, int(max_concurrency)))
        self._sleep = sleep_fn or time.sleep
        self._clock = clock or time.monotonic
        self.breakers: dict[str, CircuitBreaker] = {
            name: CircuitBreaker(clock=self._clock) for name in self.adapters
        }
        self.stats: dict[str, ProviderStats] = {name: ProviderStats() for name in self.adapters}
        self.event_log: list[str] = []
        self.monthly_spend_usd: float = 0.0
        self.job_spend_usd: dict[str, float] = {}

    @staticmethod
    def _build_default_adapters(env: dict[str, str] | None = None) -> dict[str, BaseProviderAdapter]:
        environ = os.environ if env is None else env
        timeout = float(environ.get("LLM_REQUEST_TIMEOUT", "60") or 60.0)
        return {
            "openai": OpenAIAdapter(
                model=environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
                api_key=environ.get("OPENAI_API_KEY", "").strip(),
                timeout=timeout,
            ),
            "groq": GroqAdapter(
                model=environ.get("GROQ_MODEL", "llama-3.3-70b-versatile").strip() or "llama-3.3-70b-versatile",
                api_key=environ.get("GROQ_API_KEY", "").strip(),
                timeout=timeout,
            ),
            "gemini": GeminiAdapter(
                model=environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash",
                fallback_models=(environ.get("GEMINI_LITE_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",),
                api_key=environ.get("GEMINI_API_KEY", "").strip(),
                timeout=timeout,
            ),
            "ollama": OllamaAdapter(
                model=environ.get("OLLAMA_MODEL", "qwen2.5:3b").strip() or "qwen2.5:3b",
                base_url=environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip() or "http://127.0.0.1:11434",
                timeout=max(timeout, 300.0),
            ),
        }

    def _is_provider_compatible_for_agent(self, provider_name: str, agent_name: str) -> bool:
        adapter = self.adapters[provider_name]
        role = str(agent_name or "").strip().lower()
        if adapter.capabilities.reasoning_tier == "local_light" and role in CLOUD_REQUIRED_AGENTS:
            return False
        return True

    def execute_json(
        self,
        *,
        agent_name: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        schema_validator: Callable[[dict[str, Any]], list[str]] | None = None,
        job_id: str = "default",
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Execute a resilient JSON generation across configured providers with retries & failover."""
        if self.job_spend_usd.get(job_id, 0.0) >= self.job_budget_usd:
            raise BudgetExceededError(f"Job '{job_id}' exceeded budget (${self.job_budget_usd:.2f}).")
        if self.monthly_spend_usd >= self.monthly_budget_usd:
            raise BudgetExceededError(f"Monthly budget exceeded (${self.monthly_budget_usd:.2f}).")

        trace: list[str] = []
        candidates = self.provider_order if self.failover_enabled else self.provider_order[:1]
        all_secrets = [a.api_key for a in self.adapters.values() if a.api_key]

        with self.semaphore:
            for p_idx, pname in enumerate(candidates):
                adapter = self.adapters[pname]
                st = self.stats[pname]
                breaker = self.breakers[pname]

                if not self._is_provider_compatible_for_agent(pname, agent_name):
                    trace.append(f"{pname} skipped (capability insufficient for {agent_name})")
                    continue
                if not adapter.is_configured():
                    msg = f"{pname} not configured (missing credentials)"
                    trace.append(msg)
                    st.last_error = msg
                    continue
                if not breaker.allow_request():
                    trace.append(f"{pname} skipped (circuit OPEN)")
                    continue

                t_start = self._clock()
                max_att = self.retry_policy.max_attempts
                models_to_try: list[str] = [adapter.model]
                extra_models = getattr(adapter, "fallback_models", ()) or ()
                for fm in extra_models:
                    if fm and fm not in models_to_try:
                        models_to_try.append(fm)

                total_retries_for_provider = 0
                for m_idx, active_model in enumerate(models_to_try):
                    if m_idx > 0:
                        trace.append(f"{pname} switching model {models_to_try[m_idx - 1]} → {active_model}")
                    for attempt in range(1, max_att + 1):
                        if cancel_event is not None and cancel_event.is_set():
                            raise AllProvidersUnavailableError("Request cancelled", events=trace, stage_status="RECOVERABLE")

                        st.requests += 1
                        try:
                            resp = adapter.generate_json(system_prompt, user_payload, model=active_model)
                            # Parse & validate JSON schema before accepting
                            try:
                                parsed = json.loads(resp.text)
                                if not isinstance(parsed, dict):
                                    raise ValueError("JSON root must be an object")
                            except Exception as jexc:
                                raise ProviderCallError(
                                    f"{pname} invalid JSON output: {jexc}",
                                    provider=pname,
                                    error_class="TRANSIENT",
                                    category="invalid_json",
                                ) from jexc

                            if schema_validator is not None:
                                errs = schema_validator(parsed)
                                if errs:
                                    raise ProviderCallError(
                                        f"{pname} schema validation failed: {'; '.join(errs)}",
                                        provider=pname,
                                        error_class="TRANSIENT",
                                        category="schema_validation_failed",
                                    )

                            # Success!
                            breaker.record_success()
                            st.successes += 1
                            st.total_latency_ms += resp.latency_ms
                            st.total_tokens += resp.input_tokens + resp.output_tokens
                            st.estimated_cost_usd += resp.estimated_cost_usd
                            st.last_success_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                            self.monthly_spend_usd += resp.estimated_cost_usd
                            self.job_spend_usd[job_id] = self.job_spend_usd.get(job_id, 0.0) + resp.estimated_cost_usd

                            trace.append(f"{pname} ({resp.model}) schema validation PASSED → {agent_name} completed")
                            summary_line = " → ".join(trace)
                            self.event_log.append(redact_secrets(summary_line, all_secrets))
                            return {
                                "data": parsed,
                                "raw_text": resp.text,
                                "provider": pname,
                                "model": resp.model,
                                "attempts": attempt,
                                "retry_count": total_retries_for_provider,
                                "latency_ms": resp.latency_ms,
                                "tokens": resp.input_tokens + resp.output_tokens,
                                "estimated_cost_usd": resp.estimated_cost_usd,
                                "failover_events": list(trace),
                            }
                        except ProviderCallError as exc:
                            st.failures += 1
                            safe_err = redact_secrets(str(exc), all_secrets)
                            st.last_error = safe_err
                            if not exc.is_transient:
                                trace.append(f"{pname} ({active_model}) PERMANENT error ({exc.category})")
                                breaker.record_failure(force_open=True)
                                break  # Never endlessly retry permanent errors!

                            breaker.record_failure()
                            elapsed = self._clock() - t_start
                            # When an intra-provider fallback model exists and primary hits 503 overload,
                            # cap retries on the overloaded model to 2 so we fail over promptly.
                            eff_max = min(max_att, 2) if (m_idx < len(models_to_try) - 1 and exc.status_code == 503) else max_att
                            if attempt < eff_max and elapsed < self.retry_policy.max_total_duration_s:
                                st.retries += 1
                                total_retries_for_provider += 1
                                delay = self.retry_policy.compute_delay(attempt, retry_after_s=exc.retry_after_seconds)
                                trace.append(f"{pname} ({active_model}) {exc.category} → retry {attempt}/{eff_max} (wait {delay:.1f}s)")
                                self._sleep(delay)
                            else:
                                trace.append(f"{pname} ({active_model}) {exc.category} → retry exhausted")
                                break
                    else:
                        continue
                    # If breaker was forced OPEN by a permanent auth/billing error, don't try other models on same provider
                    if breaker.state == "OPEN" and st.last_error and any(k in st.last_error for k in ("401", "403", "402", "invalid_api_key")):
                        break

                # Record failover if another candidate remains
                if p_idx < len(candidates) - 1:
                    st.failovers_from += 1
                    trace.append(f"switching to {candidates[p_idx + 1]}")

        summary_line = " → ".join(trace) if trace else "No configured compatible providers available"
        self.event_log.append(redact_secrets(summary_line, all_secrets))
        raise AllProvidersUnavailableError(
            f"All compatible providers unavailable for '{agent_name}': {summary_line}",
            events=trace,
            stage_status="WAITING_FOR_PROVIDER",
        )

    def get_health_dashboard(self, *, probe_local: bool = False) -> dict[str, Any]:
        """Return safe, secret-free Multi-Provider Health Center snapshot for Screening Room."""
        providers_out: list[dict[str, Any]] = []
        for pname in self.provider_order:
            ad = self.adapters[pname]
            h = ad.check_health(timeout=2.0) if (probe_local and pname == "ollama") else {
                "provider": pname,
                "model": ad.model,
                "configured": ad.is_configured(),
                "reachable": ad.is_configured(),
                "capabilities": ad.capabilities.to_dict(),
            }
            providers_out.append({
                "provider": pname,
                "active_model": ad.model,
                "configured": bool(h.get("configured")),
                "available": bool(h.get("configured") and h.get("reachable", True) and self.breakers[pname].allow_request()),
                "circuit_breaker_state": self.breakers[pname].state,
                "capabilities": h.get("capabilities") or ad.capabilities.to_dict(),
                **self.stats[pname].to_dict(),
            })
        return {
            "provider_order": list(self.provider_order),
            "failover_enabled": self.failover_enabled,
            "monthly_spend_usd": round(self.monthly_spend_usd, 6),
            "monthly_budget_usd": self.monthly_budget_usd,
            "providers": providers_out,
            "recent_events": self.event_log[-25:],
        }


_GLOBAL_MANAGER: MultiProviderManager | None = None


def get_provider_manager() -> MultiProviderManager:
    global _GLOBAL_MANAGER
    if _GLOBAL_MANAGER is None:
        _GLOBAL_MANAGER = MultiProviderManager()
    return _GLOBAL_MANAGER
