# TerraMind Studio — Phase 3 Failure Injection & Reliability Report (`docs/PHASE3_FAILURE_INJECTION_REPORT.md`)

**Milestone:** M2 — Failure Injection & Reliability Testing  
**Date:** `2026-11-27`  
**Branch:** `phase3-qa-stress-release`  
**Test Suite:** `tests/test_phase3_failure_injection.py` + Phase 1 Security & Multi-Provider Resilience suites  
**Operational DB Checksum:** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` *(unchanged)*

---

## 1. Provider Failure Injection Results (10 Scenarios + Policy Control)

| # | Injected Fault | Expected Behavior | Observed Result |
|---|---|---|---|
| 1 | Gemini HTTP 429 (`QUOTA_EXHAUSTED` daily limit) | Immediate cooldown, zero wasted retries, automatic failover | `calls["gem"] == 1`, `sleeps == []`, 2nd call skips cooled-down Gemini | **PASS** |
| 2 | Gemini HTTP 503 (`high demand`) | `TRANSIENT` classification, bounded retry, failover | Classified `TRANSIENT`, bounded retries obeyed | **PASS** |
| 3 | OpenAI unavailable (`URLError`/timeout/missing key) | Skip/failover without infinite loop | Bounded failover to healthy fallback | **PASS** |
| 4 | Network `TimeoutError` | `TRANSIENT / network_timeout`, bounded retry | Classified `TRANSIENT`, 2 total bounded sleeps across 2 cloud providers | **PASS** |
| 5 | `ConnectionResetError` | `TRANSIENT / network_timeout` classification | Classified cleanly | **PASS** |
| 6 | Invalid JSON response | Bounded local JSON repair (max 2) then pass/failover | Repaired cleanly in 1 retry (`retry_count == 1`) | **PASS** |
| 7 | Empty model response (`""`) | Explicit `empty_response` error, never fabricated | Raised `ProviderCallError(category="empty_response")` | **PASS** |
| 8 | Malformed agent contract (`{"scenes": "not_a_list"}`) | Rejected at contract validator | Rejected cleanly by `validate_agent_output` container check | **PASS** |
| 9 | Ollama unavailable (`URLError`) with all providers down | `AllProvidersUnavailableError` (`WAITING_FOR_PROVIDER`), 0 fabricated sources | Failed closed with `WAITING_FOR_PROVIDER` | **PASS** |
| 10 | Ollama HTTP 404 (model not installed) | `PERMANENT` classification, 0 retries, clear error state | `requests == 1`, `last_error_class == "PERMANENT"`, `WAITING_FOR_PROVIDER` | **PASS** |
| + | `HybridLLMClient` cooldown skip & `allow_fallback=False` | Short-circuit cooled-down Gemini under failover; raise loudly when `allow_fallback=False` | Cooldown short-circuited HTTP call; strict mode raised `GeminiError` | **PASS** |

---

## 2. Production Failure Injection Results (10 Scenarios)

| # | Injected Failure | Recovery / Containment Verification | Result |
|---|---|---|---|
| 1–4 | Simulated crash + stale `job.lock` during `research`, `script`, `takes`, and `render` | `status == FAILED`, `job.lock` recovered via stale-PID check, resume reuses prior upstream artifacts (`mtime` & SHA-256 unchanged), reaches `VERIFIED` | **PASS** |
| 5 | Disk write / low disk space (`TERRAMIND_MIN_FREE_DISK_MB` / `DiskSpaceError`) | Blocked cleanly before FFmpeg encode (`DiskSpaceError`), no partial MP4 marked `VERIFIED` | **PASS** |
| 6 | Missing asset / missing take WAV | Rejected at `takes` before FFmpeg encode (`ConfigurationError`) | **PASS** |
| 7 | Corrupted intermediate artifact (`04_script.json` corrupted) | `CheckpointStore.get_resume_plan()` flagged SHA-256/JSON corruption and set `resume_from_stage = "04_script"` | **PASS** |
| 8 | FFmpeg non-zero failure | Preserved prior `film.mp4` (`sha256` intact via `film_prev_attempt.mp4` guard), marked job `FAILED` | **PASS** |
| 9 | Database connection failure (`DB_ENABLED=False`) | Screening Room API served jobs cleanly from disk-authoritative `status.json` | **PASS** |
| 10 | Restart during active `RENDERING` queue item + overwrite protection | `recover_after_restart()` moved job to `RECOVERABLE`; `VerifiedArtifactProtected` refused resume overwrite on `VERIFIED` job | **PASS** |

---

## 3. Approval & Publication Security Attack Matrix (7 Attacks + Positive Control)

| # | Attempted Attack | Outcome | Result |
|---|---|---|---|
| 1 | Publish without approval | Raised `ApprovalValidationError` | **BLOCKED (FAIL-CLOSED)** |
| 2 | Publish with expired approval (`expires_at` in past) | Raised `ApprovalValidationError` (`expired`) | **BLOCKED (FAIL-CLOSED)** |
| 3 | Publish with mismatched `job_id` in `approvals.json` | Raised `ApprovalValidationError` (`identity mismatch`) | **BLOCKED (FAIL-CLOSED)** |
| 4 | Publish corrupted / tampered `film.mp4` bytes post-approval | Raised `ApprovalValidationError` (`mismatch`) | **BLOCKED (FAIL-CLOSED)** |
| 5 | Approve/publish with automated identity (`ai_agent`, `system`, `auto-bot`, `cron`) | Rejected across `validate_publication_eligibility` & API | **BLOCKED (FAIL-CLOSED)** |
| 6 | Publish with missing `semantic_qa.json` (incomplete QA) | Raised `ApprovalValidationError` | **BLOCKED (FAIL-CLOSED)** |
| 7 | Publish with missing `approvals.json` despite DB row | Raised `ApprovalValidationError` (`missing`) | **BLOCKED (FAIL-CLOSED)** |
| + | Positive control (valid MP4 + passing QA + valid human approval bound to SHA-256) | `gates_verified == True` | **PASS** |

---

## 4. Resilience Remediations Implemented in M2

1. **`core/llm.py` (`HybridLLMClient.chat_json`):** Skips redundant cloud calls when `MultiProviderManager` shows the primary provider in `quota_exhausted` cooldown or `CIRCUIT_OPEN` under active failover, while preserving strict `allow_fallback=False` failure behavior when failover is disabled.
2. **`core/provider_manager.py` (`OllamaAdapter.generate_json`):** Reads HTTP error bodies explicitly so `404 model not found` classifies cleanly as `PERMANENT` with zero retries, and raises explicit `empty_response` when `message.content` is empty.
3. **`core/agent_contract.py` (`validate_agent_output`):** Enforces expected list types on `scenes`, `beats`, `scholarly_sources`, `key_claims`, `claim_assessments`, `story_claims`, and `shots`.
4. **`production/water/pipeline.py`:** Added pre-render `_check_disk_space()` guard (`DiskSpaceError`), `VerifiedArtifactProtected` guard refusing resume overwrites on completed `VERIFIED` jobs, and `film_prev_attempt.mp4` preservation across retry renders.

---

## 5. Execution Evidence

- **Command:**
  ```bash
  export PATH="$(pwd)/.venv/bin:$PATH" && \
  sha256sum database/terramind.db && \
  PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q --tb=short \
    tests/test_phase3_failure_injection.py tests/test_phase1_publication_security.py \
    tests/test_phase1_resilience_and_evidence.py tests/test_multi_provider_resilience.py \
    tests/test_phase3_reliability_and_security.py && \
  sha256sum database/terramind.db
  ```
- **Outcome:** **`67 passed, 0 failed, 0 skipped`** in **`45.60s`**, exit code **`0`**.
- **Operational DB SHA-256:** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` before and after (**UNCHANGED**).
