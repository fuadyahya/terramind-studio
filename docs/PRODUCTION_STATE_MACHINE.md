# TerraMind Studio — Production State Machine & Checkpoint Recovery (`docs/PRODUCTION_STATE_MACHINE.md`)

**Modules:** `core/production_state.py`, `core/checkpoint_store.py`, `production/water/pipeline.py`

## 1. Canonical Job States (`CANONICAL_JOB_STATES`)

- **Active Pipeline States:** `CREATED` → `RESEARCHING` → `FACT_CHECKING` → `SCRIPTING` → `STORYBOARDING` → `ASSET_PLANNING` → `ANIMATING` → `VOICE_GENERATION` → `RENDERING` → `TECHNICAL_QA` → `CREATIVE_QA` → `SEMANTIC_QA` → `HUMAN_REVIEW` → `APPROVED` → `PUBLISHED`
- **Hold / Recovery / Terminal States:** `FAILED`, `BLOCKED`, `NEEDS_REVIEW`, `CANCELLED`, `RECOVERING`
- Transition validity is enforced via `ALLOWED_TRANSITIONS` and `validate_transition(src, dst)` (e.g., `HUMAN_REVIEW -> PUBLISHED` is forbidden; approval via `APPROVED` is mandatory; `FAILED -> RECOVERING` enables resume).

## 2. Stage-to-State Mapping (`STAGE_TO_CANONICAL_STATE`)
- `manager`, `scout`, `intake` → `CREATED`
- `research` → `RESEARCHING`
- `fact_check` → `FACT_CHECKING`
- `script` → `SCRIPTING`
- `storyboard` → `STORYBOARDING`
- `voice_plan`, `takes` → `VOICE_GENERATION`
- `episode`, `render` → `RENDERING`
- `qa` → `TECHNICAL_QA`
- `qa_creative` → `CREATIVE_QA`

## 3. Atomic Persistence & SQLite Checkpoint Store
- **Atomic JSON Snapshots:** `write_job_state_snapshot()` & `atomic_write_json()` write to a temp file in the same directory (`os.fsync` + `os.replace`) so power loss or `SIGKILL` mid-write cannot truncate `status.json`, `approvals.json`, or `production_report.json`.
- **SQLite `stage_checkpoints` (`CheckpointStore`):** Uses `PRAGMA journal_mode=WAL; PRAGMA busy_timeout=30000; PRAGMA synchronous=NORMAL;` and stores `(job_id, stage_id, agent_name, input_hash, output_artifact_path, output_hash, provider, model, attempt_count, status)`.
- **Integrity Verification (`verify_checkpoint_integrity` & `get_resume_plan`):**
  1. Converts interrupted `RUNNING` / `RETRYING` / `FAILOVER` checkpoints into `RECOVERABLE`.
  2. Verifies every `PASSED` checkpoint's `output_artifact_path` exists, matches its recorded SHA-256 `output_hash`, and parses as valid JSON when `.json`.
  3. Downgrades any corrupt/missing intermediate artifact to `RECOVERABLE` so resume re-runs only damaged stages without losing verified earlier stages.

## 4. Crash & Fault Recovery Matrix

| Failure Mode | Detection | Recovery Behavior |
|---|---|---|
| **WSL / Host Restart** | Stale `job.lock` PID fails `os.kill(pid, 0)`; SQLite `RUNNING` checkpoints persist on disk | Stale `job.lock` auto-unlinked; `get_resume_plan()` converts interrupted stages to `RECOVERABLE` and resumes from last intact `PASSED` stage. |
| **Python Process Crash** | Non-atomic orphan `.tmp` files ignored; SQLite WAL preserves committed rows | Re-run with `--resume` / `resume=True`; validated artifacts loaded from disk. |
| **Ollama Inference Crash** | Timeout / HTTP 5xx classified by `MultiProviderManager` | Bounded retry / circuit breaker opens; stage marked `WAITING_FOR_PROVIDER` or `FAILED` without wiping earlier stages. |
| **Cloud API Timeout** | `TRANSIENT_NETWORK` or `PROVIDER_UNAVAILABLE` | Bounded exponential backoff + jitter → automatic failover (`gemini -> groq -> openai -> ollama`). |
| **FFmpeg / Partial Render Crash** | Missing/corrupt `film.mp4` or non-zero return code | `status.json` set to `FAILED`, `production_report.json` untouched/not marked verified; resume resets from `episode`/`render`. |
| **Corrupt Intermediate File** | `verify_checkpoint_integrity()` detects SHA-256 mismatch or `JSONDecodeError` | Affected stage demoted from `PASSED` to `RECOVERABLE` and re-executed cleanly. |
| **SQLite Lock Contention** | 30s `busy_timeout` + WAL mode | Transient `database is locked` absorbed automatically; persistent lock classified as `TRANSIENT_NETWORK`. |
| **Duplicate Job Execution** | `JobExecutionLock` atomic `O_EXCL` create | Second process fails immediately with `DuplicateJobError`; original process & outputs remain undisturbed. |
