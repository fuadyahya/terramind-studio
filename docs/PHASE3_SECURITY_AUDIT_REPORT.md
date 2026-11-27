# TerraMind Studio — Phase 3 Security Audit Report (M5.1)

**Date:** 2026-11-27  
**Branch:** `phase3-qa-stress-release`  
**Starting Validated Commit:** `038bb3966f782f296b863272b62ff4b22e491c9f`  
**Audit Scope:** Full static, architectural, runtime, and adversarial security audit across `studio.py`, `core/`, `agents/`, `production/`, `database/`, `integrations/`, and `publishing/`.  
**Verification Suite:** `tests/test_phase3_m5_security_and_recovery.py`, `tests/test_phase1_publication_security.py`, `tests/test_phase3_reliability_and_security.py` (`0` open Critical/High/Medium vulnerabilities).

---

## 1. Executive Summary

A comprehensive 10-domain security audit was executed against TerraMind Studio on `phase3-qa-stress-release`. Six findings (`1` High, `3` Medium, `1` Low, `1` Informational/Low design note) were identified. All **High**, **Medium**, and actionable **Low** findings (`SEC-01` through `SEC-05`) were remediated directly in source code and verified with automated negative/adversarial tests in isolated environments without touching operational data.

### Non-Negotiable Governance Verification
| Security / Governance Invariant | Status | Enforcement Mechanism & Evidence |
|---|---|---|
| Operational DB untouched during tests | **VERIFIED** | `database/terramind.db` SHA-256 remained `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` before and after all suites |
| Agent self-approval impossible | **VERIFIED** | `FORBIDDEN_AUTOMATED_REVIEWERS` rejects all 12 agent identities, LLM names, and generic bot labels across UI API, daily queue, and publishing |
| Automatic publication disabled | **VERIFIED** | `PublishingManager.AUTO_PUBLISH_ALLOWED = False`; cryptographic SHA-256 approval binding required on `film.mp4` and `production_report.json` |
| Duplicate live publication blocked | **VERIFIED** | Unconditional `already_live` (`UPLOADING`/`PUBLISHED`) guard in `PublishingManager.dispatch_publications(mode="NOW")` |
| Zero secrets tracked in Git | **VERIFIED** | `git ls-files` contains zero `.env`, `.db`, `.key`, `.pem`, `.mp4`, `.wav`, or `.bundle` files; `.env` is `0600` |
| Zero shell-injection primitives | **VERIFIED** | AST/source scan across all 7 production packages confirmed `0` uses of `shell=True`, `os.system`, `os.popen`, `eval()`, or `exec()` |

---

## 2. Severity-Ranked Findings Register

| ID | Severity | Domain | Finding Summary | Affected Component(s) | Remediation Applied | Status |
|---|---|---|---|---|---|---|
| **SEC-01** | **HIGH** | API Auth & Network Exposure | Screening Room defaulted to `--host 0.0.0.0` without API authentication, exposing mutating `/api/*` endpoints to untrusted LAN peers when started with defaults. | `production/water/site.py` | Changed `DEFAULT_BIND_HOST` to `"127.0.0.1"`; added `validate_bind_security()` refusing non-loopback binds unless `TERRAMIND_API_TOKEN` is configured (or `--allow-unauthenticated-lan` is explicitly passed); added `@app.before_request` `_enforce_optional_api_token()` enforcing constant-time `hmac.compare_digest` bearer/header auth (`Authorization: Bearer <token>` or `X-TerraMind-Token`) on all mutating `POST`/`PUT`/`PATCH`/`DELETE` `/api/*` routes. | **REMEDIATED & VERIFIED** |
| **SEC-02** | **MEDIUM** | Secret & Log Redaction | `redact_secrets()` scrubbed `sk-`, `gsk_`, `AIza`, `Bearer`, and `?key=`, but did not scrub OAuth URL query parameters (`access_token=`, `refresh_token=`, `client_secret=`, `fb_exchange_token=`, `api_key=`), Google `GOCSPX-` client secrets, or `tmv1:` vault envelopes; `PublishingManager` persisted raw connector exception strings on refresh/upload errors. | `core/provider_manager.py`, `publishing/manager.py`, `production/water/site.py` | Expanded `_SECRET_RE` and `redact_secrets()` to scrub `GOCSPX-*`, `tmv1:*`, `ghp_*`, `github_pat_*`, `xox[baprs]-*`, and `[?&](key\|api_key\|access_token\|refresh_token\|client_secret\|fb_exchange_token)=...`; wrapped connector/refresh exception messages in `PublishingManager` and SQLite error strings in `studio_system_health()` with `redact_secrets()`. | **REMEDIATED & VERIFIED** |
| **SEC-03** | **MEDIUM** | SQL Injection & DB Boundaries | `GoogleResourceCenter._update_state()` interpolated `**fields` keyword argument names into `UPDATE google_provider_state SET {cols}` without an explicit column allowlist (values were parameterized, but future dynamic dict unpacking could inject SQL identifiers). | `core/google_quota.py` | Added immutable `_ALLOWED_PROVIDER_STATE_COLS` `frozenset` allowlist validation in `_update_state()`, raising `ValueError` immediately on any unknown column name before SQL construction. | **REMEDIATED & VERIFIED** |
| **SEC-04** | **MEDIUM** | Authorization, Self-Approval & Idempotency | `FORBIDDEN_AUTOMATED_REVIEWERS` blocked generic words (`system`, `bot`, `agent`, `ai`) but did not explicitly enumerate TerraMind agent role/class names (`Scriptwriter`, `FactChecker`, `CreativeDirector`, `GeminiReviewer`, etc.) or model names (`ollama`, `gemini`, `openai`, `groq`, `claude`); additionally, supplying a fresh `request_idempotency_token` on `mode="NOW"` could bypass the `not request_idempotency_token` branch on an already-`PUBLISHED` platform. | `core/approval_integrity.py`, `publishing/manager.py` | Expanded `FORBIDDEN_AUTOMATED_REVIEWERS` to include all 12 TerraMind agent class/snake_case names and LLM provider names; added an unconditional `already_live` (`status in ("UPLOADING", "PUBLISHED")`) check in `dispatch_publications(mode="NOW")` prior to token branching. | **REMEDIATED & VERIFIED** |
| **SEC-05** | **LOW** | File Permissions & Path Traversal | `DatabaseManager.backup()` and `atomic_write_json()` relied on process `umask` rather than enforcing `0600` (`-rw-------`) permissions, and `PublishingManager._load_job_artifacts()` / `execute_publication_job()` joined `self.jobs_dir / job_id` without strict regex + `resolve()` boundary validation when invoked directly from Python. | `database/manager.py`, `core/approval_integrity.py`, `publishing/manager.py` | Enforced `os.chmod(..., 0o600)` in `DatabaseManager.backup()` and `atomic_write_json()`; added `PublishingManager._resolve_safe_job_dir(job_id)` enforcing `^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$` and `Path.resolve()` containment inside `self.jobs_dir`. | **REMEDIATED & VERIFIED** |
| **SEC-06** | **INFO / LOW** | Local Credential Vault Cryptography | `publishing/credentials.py:CredentialVault` implements stdlib-only `PBKDF2-HMAC-SHA256` (`60,000` iterations) + `HMAC-SHA256` counter-mode stream encryption + Encrypt-then-MAC (`hmac.compare_digest`) to avoid native C extension breakage on minimal hosts. | `publishing/credentials.py` | Verified 256-bit CSPRNG (`secrets.token_hex(32)`) `0600` keyfile generation, unique 16-byte salt + 16-byte nonce per write, and fail-closed MAC mismatch detection on 1-bit tampering. Documented operational requirement that custom `TERRAMIND_VAULT_SECRET` overrides must use >=32 random characters. | **ACCEPTED / DOCUMENTED** |

---

## 3. Ten-Surface Security Inspection Details

### 3.1 Secret and Credential Exposure
- Inspected repository history/index (`git ls-files`) and `.gitignore`: `.env`, `*.key`, `*secret*`, `*token*.json`, `*credentials*.json`, `database/*.db*`, `delivery/`, and `logs/` are gitignored and untracked.
- Verified `.env.example` contains placeholder keys only.
- Verified `PublishingManager.list_platforms_overview()` and `/api/publishing/accounts` pass `include_secrets=False`, stripping `encrypted_credentials` before JSON serialization.

### 3.2 Environment Variable Handling
- `production/water/site.py:_load_dotenv()` parses `KEY=VALUE` pairs safely without shell expansion (`eval`/subshell free), skips loading automatically under `pytest`, and never overrides explicit process environment variables (`TERRAMIND_DB_PATH`, `TERRAMIND_ASSET_DB_PATH`, `TERRAMIND_API_TOKEN`).
- Host `.env` file permissions verified at `0o600` (`-rw-------`).

### 3.3 API Authentication and Authorization
- Loopback-only binding (`127.0.0.1`) enforced by default (`SEC-01`).
- Non-loopback binding (`0.0.0.0` or LAN IP) fails at startup via `validate_bind_security()` unless `TERRAMIND_API_TOKEN` is set or `--allow-unauthenticated-lan` is explicitly supplied.
- When `TERRAMIND_API_TOKEN` is set, every mutating `/api/*` request requires a constant-time verified token via `Authorization: Bearer <token>` or `X-TerraMind-Token`, returning `401 AUTH_REQUIRED` otherwise.
- Human-only review gates reject every automated/agent identity (`SEC-04`), enforce sequential `creative_review` -> `publication` ordering, and cryptographically bind approvals to `film_sha256` and `production_report_sha256`.

### 3.4 Path Traversal and Unsafe File Operations
- Verified regex + `Path.resolve()` containment checks across:
  - `site._safe_job_dir()` (`_JOB_ID` + `JOBS.resolve()` prefix check)
  - `site._validate_takes_dir()` (rejects `\x00`, `..`, and paths outside `ROOT` / system temp dir)
  - `/api/episodes/<job_id>/assets/<filename>`, `/review-pack/<filename>`, and `/artifact/<name>` (`_ASSET_FILENAME` + `resolve()` boundary check)
  - `PublishingManager._resolve_safe_job_dir()` (`SEC-05`)
- Adversarial payloads (`../etc/passwd`, `%2e%2e`, null bytes, `.hidden`, `/etc`) are deterministically rejected (`test_m5_1_sec05_path_traversal_and_restrictive_file_permissions`).

### 3.5 Upload and Asset Validation
- `production/water/assets.py:validate_asset_manifest()` fails closed on missing files, zero-byte files, corrupt image headers (`Image.verify()`), wrong geometry (`720x1280` required for plates, `620x620` for art panels), and SHA-256 mismatches—never substituting silent placeholder imagery.
- `publishing/export_profiles.py:validate_media_for_platform()` validates container existence, non-zero size, duration bounds, aspect ratio, and metadata length before any platform upload attempt.

### 3.6 SQL Injection and Database Access Boundaries
- Audited all SQL statements across `database/manager.py`, `core/checkpoint_store.py`, `core/asset_intelligence.py`, `core/topic_discovery.py`, `core/production_orchestrator.py`, and `core/google_quota.py`.
- All user/topic/agent values use `?` parameterized bindings; dynamic `UPDATE` column names in `GoogleResourceCenter._update_state()` are now guarded by `_ALLOWED_PROVIDER_STATE_COLS` (`SEC-03`).
- Adversarial payload `"'; DROP TABLE episodes; DROP TABLE production_jobs; --"` verified harmless across `DatabaseManager`, `CheckpointStore`, and `AssetIntelligenceLibrary` (`test_m5_1_sec03_sql_injection_and_column_allowlist`).

### 3.7 Temporary-File and Backup Permissions
- `save_image_atomic()` writes to `.{name}.tmp.{pid}` and `cleanup_temp_artifacts()` removes only `.tmp.*` scratch files without touching production deliverables.
- `atomic_write_json()`, `DatabaseManager.backup()`, and `CredentialVault` keyfiles all enforce `0o600` (`-rw-------`) permissions (`SEC-05`).

### 3.8 Logs and Persisted Error Scrubbing
- `core/checkpoint_store.py`, `core/provider_manager.py`, `core/llm.py`, `production/water/site.py`, and `publishing/manager.py` pass error details and failover logs through `redact_secrets()` (`SEC-02`), preventing API keys, bearer tokens, vault blobs, or OAuth query tokens from leaking into logs, SQLite tables, or JSON API payloads.

### 3.9 Subprocess and FFmpeg / Pocket TTS Invocation Safety
- Automated scan (`test_m5_1_sec07_no_unsafe_subprocess_or_dynamic_eval_and_asset_upload_validation`) across `studio.py`, `core/`, `agents/`, `production/`, `database/`, `integrations/`, and `publishing/` confirmed **zero** occurrences of `shell=True`, `os.system()`, `os.popen()`, `eval()`, or `exec()`.
- All `ffmpeg`, `ffprobe`, `pocket-tts`, and `git` calls pass explicit argument arrays (`list[str]`) with bounded `timeout=` parameters.
- `integrations/audio_engine.py` resolves `.venv/bin/pocket-tts` cleanly via `shutil.which("pocket-tts", path=...)`, ensuring missing-CLI environments fail closed immediately with `ConfigurationError`.

### 3.10 Provider Fallback and Error Handling
- `MultiProviderManager` enforces quota-aware HTTP `429` cooldowns, circuit breakers, serialized CPU Ollama locking (`_OLLAMA_INFERENCE_LOCK`), and redacted error propagation (`test_m5_1_sec08_provider_failover_redacts_api_keys`).
- When `allow_fallback=False` and `multi_provider_failover=False`, `HybridLLMClient` fails closed rather than silently switching models.

---

## 4. Automated Security Verification Summary

| Suite | Command / File | Result |
|---|---|---|
| M5 Security, Recovery & Read-Only Integrity | `tests/test_phase3_m5_security_and_recovery.py` | **10 passed, 0 failed** |
| Phase 1 Publication & Approval Security | `tests/test_phase1_publication_security.py` | **13 passed, 0 failed** |
| Phase 3 Reliability & Security | `tests/test_phase3_reliability_and_security.py` | **12 passed, 0 failed** |
| Targeted M5 Security + DB + API + Publishing + Quota | 8 test modules (`task-9103`) | **86 passed, 0 failed** (`81.06s`) |
| Complete Phase 1–3 + Audio Regression Suite | 40 test modules (`task-9103` + `task-9121`) | **464 passed, 0 failed, 8 skipped** |
