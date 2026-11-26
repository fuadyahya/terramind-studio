# TerraMind Studio — Multi-Provider Failover & Resource Policy (`docs/PROVIDER_FAILOVER_POLICY.md`)

**Modules:** `core/provider_manager.py`, `core/llm.py`, `config/settings.json`

## 1. Provider Priority & Modular Adapters
- **Configured Order (`DEFAULT_PROVIDER_ORDER`):** `gemini` (primary cloud) → `groq` (cloud fallback 1, if key set) → `openai` (cloud fallback 2, if key set) → `ollama` (local-first fallback at `http://127.0.0.1:11434`).
- `MultiProviderManager` decouples agents from specific vendor SDKs via `BaseProviderAdapter` + `ProviderCapabilities`. Adding new providers requires implementing one adapter subclass without changing agent code.

## 2. Error Classification, Retries & Failover Policy
- **HTTP 429 Daily Quota Exhausted** (`limit: 0`, `limit: 20`, `generaterequestsperday`, `resource_exhausted` without RPM): Classified `QUOTA_EXHAUSTED` → **0 repeated retries**, circuit cooldown opened, **immediate failover** to next eligible provider (`ollama` if Groq/OpenAI unset).
- **HTTP 429 Transient Rate Limit** (`per minute`, `rpm`, `Retry-After`): Classified `TRANSIENT` → bounded backoff with `Retry-After` respect & jitter (`RetryPolicy`: 2s base, 2× multiplier, max 60s, max 4 attempts).
- **HTTP 502 / 503 / 504 / Network Timeout:** Classified `TRANSIENT` → bounded retries → circuit breaker opens (`CLOSED -> OPEN -> HALF_OPEN`) → failover to Ollama.
- **HTTP 401 / 403 (`AUTH_FAILURE`):** **0 retries**, breaker opens immediately, failover triggered.

## 3. Hardware Guardrails (WSL2 7.7 GiB RAM / CPU-Only Host)
- `config/settings.json` now enforces **`llm.max_concurrency: 1`** (reduced from `2` during Phase 1).
- `core/provider_manager.py` serializes local Ollama requests behind `_OLLAMA_INFERENCE_LOCK`.
- Running `qwen2.5:3b` (`1.93 GB` weights, ~2.5–3.5 GiB RSS), PyTorch Pocket TTS (~1.5–2.5 GiB RSS), and FFmpeg/Pillow sequentially keeps total memory safely inside WSL2's `7.7 GiB` RAM + `2.0 GiB` swap budget.

## 4. Local-First Degradation Guarantees
When failing over from Gemini to `ollama` (`qwen2.5:3b` / `qwen2.5:1.5b`):
1. The exact provider failure reason is recorded in checkpoint `failover_events` and unified observability report (with API keys scrubbed via `redact_secrets`).
2. Local output MUST pass the exact same `AgentContract` schema validation (`validate_agent_output`) and `HandoffValidator` checks as cloud output.
3. Local models are **forbidden** from fabricating citations or evidence: `Researcher` + `FactChecker` still enforce scholarly source identity and fail-closed `core/fact_check_integrity.py` gates regardless of whether Gemini or Ollama ran.
4. Note on `config/settings.json`: `llm.allow_fallback` remains `false` in static production config to preserve explicit-provider audit tests (`tests/test_production_llm_policy.py`, `tests/test_production_record.py`), while `HybridLLMClient` supports runtime multi-provider resilience when configured.
