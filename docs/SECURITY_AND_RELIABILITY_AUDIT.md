# TerraMind v1.3.0 — Security, Reliability & Recovery Audit

This document records the Priority D (Reliability & Recovery) and Priority F (Security & Data Integrity) engineering controls verified in TerraMind v1.3.0.

---

## 1. Security Audit Summary

| Audit Domain | Control Implemented | Verification Evidence |
|---|---|---|
| **Hardcoded Secrets** | Zero API keys, tokens, or private keys in source tree or release ZIP | `tests/test_phase3_reliability_and_security.py::test_source_tree_has_no_shell_injection_or_hardcoded_secrets` + `scripts/build_deployment_package.py --audit` (`0 findings`) |
| **Environment & Credential Handling** | Keys read only from environment (`GEMINI_API_KEY`, `DEPLOY_API_KEY`); `.env` strictly excluded from packaging; `/api/providers` exposes boolean presence flags only | `core/llm.py`, `production/water/site.py`, `scripts/build_deployment_package.py` |
| **Log & Error Redaction** | `GeminiClient._redact()` and `DeployClient._redact()` scrub secret keys from URLs, Authorization headers, error exceptions, and recorded metrics | `tests/test_phase1_ai_core.py`, `tests/test_phase3_reliability_and_security.py::test_llm_log_redaction_hides_api_keys` |
| **No Shell Injection** | Zero `shell=True`, zero `os.system()`, zero `eval()`/`exec()` across `core/`, `agents/`, `production/`, `integrations/`, `scripts/`, `database/`. All FFmpeg/FFprobe/Pocket TTS invocations use explicit argv lists (`subprocess.run([...])`) | Static source scan test + grep audit (`0 matches`) |
| **Web Path Traversal Containment** | `_safe_job_dir()` enforces strict regex + `JOBS.resolve()` prefix check; `_validate_takes_dir()` rejects `..`, null bytes, and paths outside `ROOT`/tempdir with HTTP 400; `GET /api/episodes/<job_id>/assets/<filename>` enforces PNG/JSON whitelist + `assets/` prefix check blocking symlinks & traversal | `tests/test_phase3_reliability_and_security.py::test_takes_dir_traversal_and_outside_root_rejected`, `test_asset_endpoint_serves_valid_png_and_blocks_traversal` |
| **Temporary File Hygiene** | Atomic writes (`*.tmp.*` → `os.replace()`) for PNG assets, scene chunks (`.tmp.mkv`), and `film.mp4`; `cleanup_temp_artifacts()` removes leftover temp files on build completion | `production/water/assets.py`, `production/water/render.py` |
| **Asset Integrity** | Every generated scene plate and art panel is SHA-256 hashed and Pillow-verified in `assets/asset_manifest.json`; Technical QA fails closed on missing or tampered assets | `production/water/assets.py`, `production/water/technical_qa.py` |
| **Release Package Hygiene** | `scripts/build_deployment_package.py` strictly excludes `.env*`, `.venv/`, `delivery/`, `database/*.db*`, `logs/*.log`, model weights (`*.pt`, `*.bin`, `*.safetensors`, `*.gguf`), and scans every shipped text file for credential patterns before writing ZIP + SHA-256 | `scripts/build_deployment_package.py --audit` + clean temp extraction install test |
| **Publication Governance** | `auto_publish_allowed` is hardcoded `False`; no social/YouTube upload endpoints exist; human approval records are append-only in `approvals.json` and SQLite | `production/water/site.py`, `tests/test_screening_room_review.py` |

---

## 2. Reliability & Recovery Matrix

| Failure Scenario | System Behavior | Verified By |
|---|---|---|
| **Process Crash / Interrupted Job** | Stage state persists to `status.json` after every stage; resuming (`--resume-job` or `POST /api/episodes/<id>/resume`) skips all `PASSED` stages and reuses valid `render_cache/*.mkv` chunks | Live multi-stage resume on `20261122T041431Z_why-does-the-aurora-appear` & `20261122T051511Z_why-is-the-sky-blue` (reused 5/6 scene chunks!) + unit tests |
| **Stale Lock After `SIGKILL`** | `_acquire_job_lock()` checks PID liveness via `os.kill(pid, 0)`; dead-PID locks are safely recovered while live PIDs remain blocked | `test_stale_job_lock_is_recovered_and_live_lock_blocks_duplicate` |
| **Duplicate / Concurrent Jobs** | Per-job `O_CREAT \| O_EXCL` `job.lock` + Screening Room process-wide encoder `lock` reject overlapping jobs deterministically (`DuplicateJobError` / HTTP 409) | `test_stale_job_lock_is_recovered_and_live_lock_blocks_duplicate`, `test_restart_persistence_and_resume_endpoint_behaviour` |
| **Missing or Corrupted Visual Assets** | `validate_asset_manifest()` verifies existence, SHA-256, and Pillow decode; Technical QA fails closed (`FAILED`) | `test_corrupt_or_missing_visual_asset_fails_closed` |
| **Failed TTS / Missing or Empty Take** | `render.build()` and `takes` stage fail deterministically with `ValueError` / `ProductionError`; never emits false `VERIFIED` | `test_invalid_storyboard_and_missing_take_fail_deterministically` |
| **Script Length Out-of-Range / `DurationGate`** | Bounded 1-attempt script-length auto-repair + bounded TTS speech-rate adjustment (`0.82–1.18x`); if still outside `95–135s`, fails closed with `DurationGate`, and resuming regenerates from `script` while keeping passed research | Live auto-repair on Technology & Psychology episodes + live resume recovery on Phenomena |
| **Creative QA Rejection (`QUALITY_REJECTED`)** | Bounded 1-attempt storyboard repair; editorial continuity smoothing for 1-scene ping-pong islands; if still failing any V2.1 dimension, sets `status=FAILED`, `outcome_class=QUALITY_REJECTED`, blocks human publication approval | Live continuity detection & resume recovery on Science (`20261122T051511Z_why-is-the-sky-blue`) |
| **LLM Timeout / Provider Unavailability** | Raises explicit provider error (`OllamaError` / `GeminiError` / `DeployError`) with `allow_fallback=False` — zero silent switching or infinite retries | `test_ollama_timeout_raises_without_silent_fallback` |
| **Research API / Inaccurate Claim** | Fail-closed Fact Checker blocks `NEEDS_REVISION` (`QualityGate`); Scriptwriter refuses `UNRESOLVED`-only claims (`ScriptSchemaError`) | Live fail-closed blocks observed on `20261122T021336Z_why-is-the-ocean-salty` and `20261122T022217Z_why-is-space-silent` |
| **Server Restart Persistence** | Filesystem job directories (`delivery/jobs/*`) are authoritative; episode list, review data, approvals, and MP4 previews survive restarts even with SQLite disabled | `test_restart_persistence_and_resume_endpoint_behaviour` |
| **Cumulative Provenance Across Resume** | `_combined_llm_metrics()` merges prior persisted LLM call metrics with resumed-session calls; `_persist_handoff()` supersedes retried failures cleanly | Live 42/42 `verify_production.py` pass after resume on `20261122T051511Z_why-is-the-sky-blue` |
