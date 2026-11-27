"""Centralized Multi-Provider LLM Manager with Quota-Aware 429, Circuit Breakers & Local-First Ollama Recovery.

Default provider priority order (configurable via LLM_PROVIDER_ORDER):
  1. Gemini API  (primary cloud)
  2. Groq API    (first cloud fallback)
  3. OpenAI API  (secondary cloud fallback)
  4. Ollama      (local-first automatic fallback — never stalls the pipeline)

Features:
  - Quota-aware error classification:
      * HTTP 429 daily quota exhausted -> QUOTA_EXHAUSTED (zero repeated retries, cooldown, immediate failover)
      * HTTP 429 transient rate limit  -> TRANSIENT (Retry-After + exponential backoff + jitter -> failover)
      * HTTP 503 / 5xx / timeout       -> TRANSIENT (bounded retry -> failover)
      * HTTP 401 / 403                 -> AUTH_ERROR (zero retries, breaker OPEN -> failover)
  - Per-provider Circuit Breaker (CLOSED -> OPEN -> HALF_OPEN automatic recovery)
  - Per-agent routing policies (primary_provider, fallback_providers, required_capability,
    local_fallback_allowed, output_schema, maximum_retries)
  - Hardware-aware local Ollama fallback (detects installed models: qwen2.5:3b -> qwen2.5:1.5b,
    serialized local inference lock for 16 GB RAM CPU-only hosts, up to 2 JSON repair passes)
  - Secret redaction in all logs, errors, checkpoints, and dashboard telemetry
  - Per-job & monthly cost tracking and budget enforcement
  - Rich 8-state Provider Monitoring Dashboard (HEALTHY, DEGRADED, QUOTA_EXHAUSTED,
    RATE_LIMITED, CIRCUIT_OPEN, AUTH_ERROR, OFFLINE, LOCAL_FALLBACK_ACTIVE)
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

DEFAULT_PROVIDER_ORDER: tuple[str, ...] = ("gemini", "groq", "openai", "ollama")

VALID_PROVIDER_STATUSES: frozenset[str] = frozenset({
    "HEALTHY",
    "DEGRADED",
    "QUOTA_EXHAUSTED",
    "RATE_LIMITED",
    "CIRCUIT_OPEN",
    "AUTH_ERROR",
    "OFFLINE",
    "LOCAL_FALLBACK_ACTIVE",
})

# Secret patterns redacted from all logs, errors, and dashboard payloads
_SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{12,}|gsk_[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{20,}"
    r"|GOCSPX-[A-Za-z0-9_\-]{12,}|tmv[12]:[A-Za-z0-9_\-=]{16,}"
    r"|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|xox[baprs]-[A-Za-z0-9\-]{12,}|Bearer\s+[A-Za-z0-9_\-\.]{12,})"
)

# Dedicated serialization lock so CPU-only 16GB RAM hosts never load multiple Ollama models simultaneously
_OLLAMA_INFERENCE_LOCK = threading.Lock()


def redact_secrets(text: str, explicit_secrets: list[str] | None = None) -> str:
    """Ensure API keys, OAuth secrets, vault envelopes, and query tokens NEVER appear in logs, errors, or UI."""
    out = str(text or "")
    for sec in (explicit_secrets or []):
        if sec and len(sec) >= 6:
            out = out.replace(sec, "[REDACTED]")
    out = _SECRET_RE.sub("[REDACTED]", out)
    out = re.sub(
        r"([?&](?:key|api_key|access_token|refresh_token|client_secret|fb_exchange_token)=)[^&\s\"']+",
        r"\1[REDACTED]",
        out,
        flags=re.IGNORECASE,
    )
    return out


# ---------------------------------------------------------------------------
# Structured Exceptions & Quota-Aware Error Classification
# ---------------------------------------------------------------------------
class ProviderCallError(RuntimeError):
    """Normalized error raised by a provider adapter."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        error_class: str = "TRANSIENT",  # TRANSIENT | PERMANENT | QUOTA_EXHAUSTED | AUTH_ERROR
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

    @property
    def is_quota_exhausted(self) -> bool:
        return self.error_class == "QUOTA_EXHAUSTED"

    @property
    def is_auth_error(self) -> bool:
        return self.error_class == "AUTH_ERROR"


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


_DAILY_QUOTA_MARKERS = (
    "generaterequestsperday",
    "requestsperday",
    "perdayperproject",
    "daily quota",
    "daily limit",
    "quota exceeded for quota metric",
    "exceeded your current quota",
    "limit: 0",
    "free_tier_requests",
    "insufficient_quota",
)

_TRANSIENT_RATE_LIMIT_MARKERS = (
    "per minute",
    "rpm",
    "tpm",
    "rate limit",
    "too many requests",
    "try again in",
)


def classify_http_error(status_code: int | None, body: str = "") -> tuple[str, str]:
    """Return (error_class: TRANSIENT|PERMANENT|QUOTA_EXHAUSTED|AUTH_ERROR, category).

    Distinguishes HTTP 429 daily quota exhaustion (fail over immediately + cooldown)
    from HTTP 429 transient rate limits (Retry-After + exponential backoff).
    """
    low = str(body or "").lower()
    if status_code in (401, 403):
        return "AUTH_ERROR", "invalid_api_key_or_unauthorized"
    if status_code == 404:
        return "PERMANENT", "invalid_model_or_endpoint"
    if status_code == 402 or any(k in low for k in ("billing", "credit balance", "insufficient credits")):
        return "PERMANENT", "insufficient_credits_or_billing"
    if status_code in (400, 422):
        if any(k in low for k in ("model", "not found", "does not exist")):
            return "PERMANENT", "invalid_model"
        return "PERMANENT", "invalid_request_schema"
    if status_code == 429:
        if any(m in low for m in _DAILY_QUOTA_MARKERS):
            return "QUOTA_EXHAUSTED", "daily_quota_exhausted"
        if "resource_exhausted" in low and not any(m in low for m in _TRANSIENT_RATE_LIMIT_MARKERS):
            return "QUOTA_EXHAUSTED", "daily_quota_exhausted"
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
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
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
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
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
    """Hardware-aware local Ollama adapter (CPU-only 16GB RAM safe, auto-detects installed models)."""

    name = "ollama"
    PREFERRED_MODELS: tuple[str, ...] = ("qwen2.5:3b", "qwen2.5:1.5b")

    def __init__(self, *, model: str = "qwen2.5:3b", base_url: str = "http://127.0.0.1:11434", timeout: float = 300.0) -> None:
        super().__init__(model=model, api_key="", base_url=base_url, timeout=timeout)
        self.capabilities = ProviderCapabilities("local_light", 8192, 1600, True, 0.0, 0.0)

    def is_configured(self) -> bool:
        return bool(self.base_url and self.model)

    def list_installed_models(self, timeout: float = 2.5) -> list[str]:
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return [str(m.get("name") or "") for m in (data.get("models") or []) if m.get("name")]
        except Exception:
            return []

    def resolve_installed_model(self, requested: str | None = None) -> str:
        """Select the best actually installed model (prefers requested -> qwen2.5:3b -> qwen2.5:1.5b)."""
        installed = self.list_installed_models()
        if not installed:
            return requested or self.model
        candidates = [c for c in (requested, self.model, *self.PREFERRED_MODELS) if c]
        for cand in candidates:
            for inst in installed:
                if inst == cand or inst.startswith(cand):
                    return inst
        return installed[0]

    def check_health(self, timeout: float = 3.0) -> dict[str, Any]:
        models = self.list_installed_models(timeout=timeout)
        reachable = bool(models)
        if not reachable:
            try:
                with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=timeout):
                    reachable = True
            except Exception:
                reachable = False
        return {
            "provider": self.name,
            "model": self.model,
            "installed_models": models,
            "configured": self.is_configured(),
            "reachable": reachable,
            "model_installed": any(self.model in m for m in models),
            "capabilities": self.capabilities.to_dict(),
        }

    def generate_json(self, system_prompt: str, user_payload: dict[str, Any], *, model: str | None = None, timeout: float | None = None) -> ProviderResponse:
        use_model = self.resolve_installed_model(model or self.model)
        use_timeout = float(timeout or self.timeout)
        url = f"{self.base_url}/api/chat"
        body = {
            "model": use_model,
            "stream": False,
            "format": "json",
            "keep_alive": "10m",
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
        # Serialize local Ollama inference to avoid OOM on 16GB RAM CPU-only machines
        with _OLLAMA_INFERENCE_LOCK:
            try:
                with urllib.request.urlopen(req, timeout=use_timeout) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                err_body = ""
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")[:500]
                except Exception:
                    pass
                e_cls, cat = classify_http_error(exc.code, err_body or str(exc))
                raise ProviderCallError(
                    f"ollama HTTP {exc.code}: {err_body or exc}",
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
        if not text:
            raise ProviderCallError(
                "ollama returned empty response content.",
                provider=self.name,
                error_class="TRANSIENT",
                category="empty_response",
            )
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
# Agent-Specific Routing Policies (Section 5)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AgentRoutingPolicy:
    agent_key: str
    primary_provider: str = "gemini"
    fallback_providers: tuple[str, ...] = ("groq", "openai", "ollama")
    required_capability: str = "structured_json"
    local_fallback_allowed: bool = True
    output_schema: tuple[str, ...] = ()
    maximum_retries: int = 3
    ollama_preferred_model: str = "qwen2.5:3b"

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_key": self.agent_key,
            "primary_provider": self.primary_provider,
            "fallback_providers": list(self.fallback_providers),
            "required_capability": self.required_capability,
            "local_fallback_allowed": self.local_fallback_allowed,
            "output_schema": list(self.output_schema),
            "maximum_retries": self.maximum_retries,
            "ollama_preferred_model": self.ollama_preferred_model,
        }


# Kept for backward-compatible imports; local fallback is now governed by AgentRoutingPolicy
CLOUD_REQUIRED_AGENTS: frozenset[str] = frozenset()

AGENT_ROUTING_POLICIES: dict[str, AgentRoutingPolicy] = {
    "manager": AgentRoutingPolicy(
        agent_key="manager",
        primary_provider="gemini",
        fallback_providers=("groq", "openai", "ollama"),
        required_capability="structured_json",
        local_fallback_allowed=True,
        output_schema=("production_goal", "selected_pillar", "audience"),
        maximum_retries=3,
        ollama_preferred_model="qwen2.5:3b",
    ),
    "studio director": AgentRoutingPolicy(
        agent_key="studio director",
        primary_provider="gemini",
        fallback_providers=("groq", "openai", "ollama"),
        required_capability="structured_json",
        local_fallback_allowed=True,
        output_schema=("production_goal", "selected_pillar", "audience"),
        maximum_retries=3,
        ollama_preferred_model="qwen2.5:3b",
    ),
    "trend scout": AgentRoutingPolicy(
        agent_key="trend scout",
        primary_provider="gemini",
        fallback_providers=("groq", "openai", "ollama"),
        required_capability="structured_json",
        local_fallback_allowed=True,
        output_schema=("topic", "working_title", "hook"),
        maximum_retries=3,
        ollama_preferred_model="qwen2.5:1.5b",
    ),
    "researcher": AgentRoutingPolicy(
        agent_key="researcher",
        primary_provider="gemini",
        fallback_providers=("groq", "openai", "ollama"),
        required_capability="evidence_synthesis_no_fabrication",
        local_fallback_allowed=True,  # Real OpenAlex/Crossref retrieval stays external; local synthesizes only
        output_schema=("research_question", "key_claims", "scholarly_sources"),
        maximum_retries=3,
        ollama_preferred_model="qwen2.5:3b",
    ),
    "fact checker": AgentRoutingPolicy(
        agent_key="fact checker",
        primary_provider="gemini",
        fallback_providers=("groq", "openai", "ollama"),
        required_capability="evidence_verification_strict",
        local_fallback_allowed=True,  # Unsupported claims MUST remain UNVERIFIED, never PASS
        output_schema=("verdict", "claim_assessments"),
        maximum_retries=3,
        ollama_preferred_model="qwen2.5:3b",
    ),
    "scriptwriter": AgentRoutingPolicy(
        agent_key="scriptwriter",
        primary_provider="gemini",
        fallback_providers=("groq", "openai", "ollama"),
        required_capability="structured_json",
        local_fallback_allowed=True,
        output_schema=("title", "scenes", "narration"),
        maximum_retries=3,
        ollama_preferred_model="qwen2.5:3b",
    ),
    "creative director": AgentRoutingPolicy(
        agent_key="creative director",
        primary_provider="gemini",
        fallback_providers=("groq", "openai", "ollama"),
        required_capability="structured_json",
        local_fallback_allowed=True,
        output_schema=("visual_style", "scenes"),
        maximum_retries=3,
        ollama_preferred_model="qwen2.5:3b",
    ),
    "voice director": AgentRoutingPolicy(
        agent_key="voice director",
        primary_provider="gemini",
        fallback_providers=("groq", "openai", "ollama"),
        required_capability="strict_voice_json",
        local_fallback_allowed=True,
        output_schema=("voice_profile", "delivery_map"),
        maximum_retries=3,
        ollama_preferred_model="qwen2.5:3b",
    ),
}


def get_agent_routing_policy(agent_name: str) -> AgentRoutingPolicy:
    key = str(agent_name or "manager").strip().lower().replace("_", " ")
    if key in AGENT_ROUTING_POLICIES:
        return AGENT_ROUTING_POLICIES[key]
    return AgentRoutingPolicy(agent_key=key)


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
    last_http_status: int | None = None
    last_error_class: str | None = None
    quota_exhausted_until: float | None = None  # monotonic timestamp

    def is_in_quota_cooldown(self, now: float) -> bool:
        return self.quota_exhausted_until is not None and now < self.quota_exhausted_until

    def to_dict(self, *, now: float | None = None) -> dict[str, Any]:
        avg_lat = round(self.total_latency_ms / max(1, self.successes), 2) if self.successes else 0.0
        rate = round(self.successes / max(1, self.requests), 4) if self.requests else 1.0
        cur_now = now if now is not None else time.monotonic()
        in_cooldown = self.is_in_quota_cooldown(cur_now)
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
            "last_http_status": self.last_http_status,
            "quota_exhausted": in_cooldown,
            "quota_cooldown_remaining_s": round(max(0.0, (self.quota_exhausted_until or 0.0) - cur_now), 1) if in_cooldown else 0.0,
        }


class MultiProviderManager:
    """Centralized multi-provider orchestrator with quota-aware 429, circuit breakers, and local-first Ollama recovery."""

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
        quota_cooldown_s: float = 3600.0,
        max_local_json_repairs: int = 2,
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
        self.quota_cooldown_s = max(5.0, float(quota_cooldown_s))
        self.max_local_json_repairs = max(0, min(2, int(max_local_json_repairs)))
        self.semaphore = threading.Semaphore(max(1, int(max_concurrency)))
        self._sleep = sleep_fn or time.sleep
        self._clock = clock or time.monotonic
        self.breakers: dict[str, CircuitBreaker] = {
            name: CircuitBreaker(clock=self._clock) for name in self.adapters
        }
        self.stats: dict[str, ProviderStats] = {name: ProviderStats() for name in self.adapters}
        self.event_log: list[str] = []
        self.active_provider_by_agent: dict[str, dict[str, Any]] = {}
        self.local_fallback_active: bool = False
        self.local_fallback_notification: str | None = None
        self.monthly_spend_usd: float = 0.0
        self.job_spend_usd: dict[str, float] = {}

    @staticmethod
    def _build_default_adapters(env: dict[str, str] | None = None) -> dict[str, BaseProviderAdapter]:
        environ = os.environ if env is None else env
        timeout = float(environ.get("LLM_REQUEST_TIMEOUT", "60") or 60.0)
        return {
            "gemini": GeminiAdapter(
                model=environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash",
                fallback_models=(environ.get("GEMINI_LITE_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",),
                api_key=environ.get("GEMINI_API_KEY", "").strip(),
                timeout=timeout,
            ),
            "groq": GroqAdapter(
                model=environ.get("GROQ_MODEL", "llama-3.3-70b-versatile").strip() or "llama-3.3-70b-versatile",
                api_key=environ.get("GROQ_API_KEY", "").strip(),
                timeout=timeout,
            ),
            "openai": OpenAIAdapter(
                model=environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
                api_key=environ.get("OPENAI_API_KEY", "").strip(),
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
        policy = get_agent_routing_policy(agent_name)
        if adapter.capabilities.reasoning_tier == "local_light" and not policy.local_fallback_allowed:
            return False
        return True

    def _parse_and_validate(
        self,
        raw_text: str,
        pname: str,
        schema_validator: Callable[[dict[str, Any]], list[str]] | None,
    ) -> dict[str, Any]:
        # Strip optional markdown code fences if a local model wrapped its JSON
        cleaned = str(raw_text or "").strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
        try:
            parsed = json.loads(cleaned)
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
        return parsed

    def execute_json(
        self,
        *,
        agent_name: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        schema_validator: Callable[[dict[str, Any]], list[str]] | None = None,
        job_id: str = "default",
        cancel_event: threading.Event | None = None,
        provider_order: list[str] | tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        """Execute a resilient JSON generation across configured providers with quota-aware 429 & local-first fallback."""
        if self.job_spend_usd.get(job_id, 0.0) >= self.job_budget_usd:
            raise BudgetExceededError(f"Job '{job_id}' exceeded budget (${self.job_budget_usd:.2f}).")
        if self.monthly_spend_usd >= self.monthly_budget_usd:
            raise BudgetExceededError(f"Monthly budget exceeded (${self.monthly_budget_usd:.2f}).")

        policy = get_agent_routing_policy(agent_name)
        trace: list[str] = []
        base_order = (
            [p for p in provider_order if p in self.adapters]
            if provider_order is not None
            else self.provider_order
        ) or self.provider_order
        candidates = base_order if self.failover_enabled else base_order[:1]
        all_secrets = [a.api_key for a in self.adapters.values() if a.api_key]
        cloud_failed_reason: str | None = None

        with self.semaphore:
            for p_idx, pname in enumerate(candidates):
                adapter = self.adapters[pname]
                st = self.stats[pname]
                breaker = self.breakers[pname]
                now_mono = self._clock()

                if not self._is_provider_compatible_for_agent(pname, agent_name):
                    trace.append(f"{pname} skipped (capability insufficient for {agent_name})")
                    continue
                if not adapter.is_configured():
                    msg = f"{pname} not configured (missing credentials)"
                    trace.append(msg)
                    st.last_error = msg
                    continue
                if st.is_in_quota_cooldown(now_mono):
                    trace.append(f"{pname} skipped (QUOTA_EXHAUSTED cooldown)")
                    cloud_failed_reason = cloud_failed_reason or f"{pname} QUOTA_EXHAUSTED"
                    continue
                if not breaker.allow_request():
                    trace.append(f"{pname} skipped (circuit OPEN)")
                    cloud_failed_reason = cloud_failed_reason or f"{pname} circuit OPEN"
                    continue

                t_start = self._clock()
                max_att = min(self.retry_policy.max_attempts, max(1, policy.maximum_retries + 1))
                models_to_try: list[str] = [adapter.model]
                if pname == "ollama" and policy.ollama_preferred_model and isinstance(adapter, OllamaAdapter):
                    models_to_try = [adapter.resolve_installed_model(policy.ollama_preferred_model)]
                else:
                    for fm in (getattr(adapter, "fallback_models", ()) or ()):
                        if fm and fm not in models_to_try:
                            models_to_try.append(fm)

                total_retries_for_provider = 0
                provider_quota_exhausted = False
                provider_auth_failed = False

                for m_idx, active_model in enumerate(models_to_try):
                    if m_idx > 0:
                        trace.append(f"{pname} switching model {models_to_try[m_idx - 1]} → {active_model}")

                    current_prompt = system_prompt
                    current_payload = user_payload
                    local_repairs_used = 0

                    for attempt in range(1, max_att + 1):
                        if cancel_event is not None and cancel_event.is_set():
                            raise AllProvidersUnavailableError("Request cancelled", events=trace, stage_status="RECOVERABLE")

                        st.requests += 1
                        try:
                            resp = adapter.generate_json(current_prompt, current_payload, model=active_model)
                            parsed = self._parse_and_validate(resp.text, pname, schema_validator)

                            # Success!
                            breaker.record_success()
                            st.successes += 1
                            st.last_http_status = 200
                            st.last_error_class = None
                            st.quota_exhausted_until = None
                            st.total_latency_ms += resp.latency_ms
                            st.total_tokens += resp.input_tokens + resp.output_tokens
                            st.estimated_cost_usd += resp.estimated_cost_usd
                            st.last_success_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                            self.monthly_spend_usd += resp.estimated_cost_usd
                            self.job_spend_usd[job_id] = self.job_spend_usd.get(job_id, 0.0) + resp.estimated_cost_usd

                            if pname == "ollama" and p_idx > 0:
                                self.local_fallback_active = True
                                self.local_fallback_notification = (
                                    f"TerraMind switched from cloud ({cloud_failed_reason or 'unavailable'}) "
                                    f"to local Ollama ({resp.model}) for {agent_name}."
                                )
                            elif pname != "ollama":
                                self.local_fallback_active = False
                                self.local_fallback_notification = None

                            self.active_provider_by_agent[agent_name] = {
                                "provider": pname,
                                "model": resp.model,
                                "primary_provider": policy.primary_provider,
                                "fallback_providers": list(policy.fallback_providers),
                                "status": "LOCAL_FALLBACK_ACTIVE" if (pname == "ollama" and p_idx > 0) else "HEALTHY",
                                "updated_at": st.last_success_at,
                            }

                            trace.append(f"{pname} ({resp.model}) schema validation PASSED → {agent_name} completed")
                            summary_line = " → ".join(trace)
                            self.event_log.append(redact_secrets(summary_line, all_secrets))
                            return {
                                "data": parsed,
                                "raw_text": json.dumps(parsed, ensure_ascii=False),
                                "provider": pname,
                                "model": resp.model,
                                "attempts": attempt,
                                "retry_count": total_retries_for_provider,
                                "latency_ms": resp.latency_ms,
                                "tokens": resp.input_tokens + resp.output_tokens,
                                "estimated_cost_usd": resp.estimated_cost_usd,
                                "failover_events": list(trace),
                                "fallback_reason": cloud_failed_reason or "",
                            }
                        except ProviderCallError as exc:
                            st.failures += 1
                            st.last_http_status = exc.status_code
                            st.last_error_class = exc.error_class
                            safe_err = redact_secrets(str(exc), all_secrets)
                            st.last_error = safe_err
                            if pname != "ollama":
                                cloud_failed_reason = f"{pname} {exc.category} (HTTP {exc.status_code})" if exc.status_code else f"{pname} {exc.category}"

                            # A. HTTP 429 daily quota exhausted -> zero repeated retries, cooldown, failover immediately!
                            if exc.is_quota_exhausted:
                                cooldown = exc.retry_after_seconds if (exc.retry_after_seconds and exc.retry_after_seconds > 0) else self.quota_cooldown_s
                                st.quota_exhausted_until = self._clock() + cooldown
                                trace.append(f"{pname} ({active_model}) QUOTA_EXHAUSTED (HTTP 429) → cooldown {cooldown:.0f}s, immediate failover")
                                provider_quota_exhausted = True
                                break

                            # D. Authentication error (401/403) -> mark AUTH_ERROR, open breaker, zero retries!
                            if exc.is_auth_error:
                                trace.append(f"{pname} ({active_model}) AUTH_ERROR (HTTP {exc.status_code}) → circuit OPEN")
                                breaker.record_failure(force_open=True)
                                provider_auth_failed = True
                                break

                            # Other permanent errors (400/402/404) -> zero retries on this model
                            if not exc.is_transient:
                                trace.append(f"{pname} ({active_model}) PERMANENT error ({exc.category})")
                                breaker.record_failure(force_open=True)
                                break

                            # Local Ollama JSON repair loop (max 2 targeted repair attempts)
                            if pname == "ollama" and exc.category in ("invalid_json", "schema_validation_failed"):
                                if local_repairs_used < self.max_local_json_repairs:
                                    local_repairs_used += 1
                                    st.retries += 1
                                    total_retries_for_provider += 1
                                    trace.append(f"ollama ({active_model}) {exc.category} → JSON repair {local_repairs_used}/{self.max_local_json_repairs}")
                                    current_prompt = (
                                        system_prompt
                                        + f"\n\nIMPORTANT JSON REPAIR (attempt {local_repairs_used}): "
                                        + f"Previous output failed validation ({safe_err}). "
                                        + "Return ONLY one strictly valid JSON object with no markdown fences or commentary."
                                    )
                                    continue
                                trace.append(f"ollama ({active_model}) {exc.category} → JSON repair exhausted")
                                break

                            # B/C/E. Transient rate limit (429 RPM), HTTP 503, or network timeout -> bounded retry
                            breaker.record_failure()
                            elapsed = self._clock() - t_start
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

                    if provider_quota_exhausted or provider_auth_failed:
                        break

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

    def _compute_provider_status(self, pname: str, health: dict[str, Any]) -> str:
        st = self.stats[pname]
        br = self.breakers[pname]
        now_mono = self._clock()
        if not health.get("configured") or not health.get("reachable", True):
            return "OFFLINE"
        if st.last_error_class == "AUTH_ERROR":
            return "AUTH_ERROR"
        if st.is_in_quota_cooldown(now_mono):
            return "QUOTA_EXHAUSTED"
        if br.state == "OPEN":
            return "CIRCUIT_OPEN"
        if pname == "ollama" and self.local_fallback_active:
            return "LOCAL_FALLBACK_ACTIVE"
        if st.last_http_status == 429 and st.last_error_class == "TRANSIENT":
            return "RATE_LIMITED"
        if st.failures > 0 and st.successes == 0:
            return "DEGRADED"
        return "HEALTHY"

    def get_health_dashboard(self, *, probe_local: bool = False) -> dict[str, Any]:
        """Return safe, secret-free Multi-Provider Health Center snapshot for Screening Room."""
        now_mono = self._clock()
        providers_out: list[dict[str, Any]] = []
        ollama_health: dict[str, Any] = {}
        total_failovers = 0
        for pname in self.provider_order:
            ad = self.adapters[pname]
            h = ad.check_health(timeout=2.0) if (probe_local and pname == "ollama") else {
                "provider": pname,
                "model": ad.model,
                "configured": ad.is_configured(),
                "reachable": ad.is_configured(),
                "capabilities": ad.capabilities.to_dict(),
            }
            if pname == "ollama":
                ollama_health = h
            status_str = self._compute_provider_status(pname, h)
            st_dict = self.stats[pname].to_dict(now=now_mono)
            total_failovers += st_dict["failovers_from"]
            providers_out.append({
                "provider": pname,
                "status": status_str,
                "active_model": ad.model,
                "configured": bool(h.get("configured")),
                "available": status_str in ("HEALTHY", "DEGRADED", "LOCAL_FALLBACK_ACTIVE"),
                "circuit_breaker_state": self.breakers[pname].state,
                "capabilities": h.get("capabilities") or ad.capabilities.to_dict(),
                **st_dict,
            })
        return {
            "provider_order": list(self.provider_order),
            "primary_provider": self.provider_order[0] if self.provider_order else "",
            "fallback_providers": list(self.provider_order[1:]),
            "failover_enabled": self.failover_enabled,
            "local_fallback_active": self.local_fallback_active,
            "local_fallback_notification": self.local_fallback_notification,
            "total_failovers": total_failovers,
            "monthly_spend_usd": round(self.monthly_spend_usd, 6),
            "monthly_budget_usd": self.monthly_budget_usd,
            "ollama_health": ollama_health,
            "active_provider_by_agent": dict(self.active_provider_by_agent),
            "agent_routing_policies": {k: v.to_dict() for k, v in AGENT_ROUTING_POLICIES.items()},
            "providers": providers_out,
            "recent_events": self.event_log[-25:],
        }


_GLOBAL_MANAGER: MultiProviderManager | None = None


def get_provider_manager() -> MultiProviderManager:
    global _GLOBAL_MANAGER
    if _GLOBAL_MANAGER is None:
        _GLOBAL_MANAGER = MultiProviderManager()
    return _GLOBAL_MANAGER


def reset_provider_manager() -> None:
    """Reset the global singleton (useful in tests or after config reload)."""
    global _GLOBAL_MANAGER
    _GLOBAL_MANAGER = None
