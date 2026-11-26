# TerraMind Studio — Current Architecture (`docs/ARCHITECTURE_CURRENT.md`)

**Authoritative Repository:** `/home/fuadyahya/terramind-phase1`  
**Phase:** Phase 1 Baseline Architecture Map  

## 1. Canonical Entrypoint & Orchestration Designation

| Execution Path | Module | Classification | Notes |
|---|---|---|---|
| Web UI + Queue API (`:8080`) | `production/water/site.py` → `production/water/pipeline.py` (`ScreeningRoomPipeline`) + `core/production_orchestrator.py` | **CANONICAL PRODUCTION PIPELINE** | Primary supported runtime path for topic queue, agent pipeline, rendering, QA gates, human review, and fail-closed distribution. |
| CLI Production Command | `studio.py produce` → `ScreeningRoomPipeline` | **CANONICAL CLI ENTRYPOINT** | Uses the exact same canonical `ScreeningRoomPipeline` as the Screening Room Web UI. |
| 1080p30 Maintenance CLI | `scripts/produce_episode.py` + `core/agent_runner.py` | **MAINTENANCE / 1080P PROFILE RUNNER** | Preserved for 1080×1920@30fps checkpointed agent builds; explicitly labeled non-canonical for Screening Room ops. |
| Legacy 12-Agent CLI | `studio.py run` → `core/director.py` (`StudioDirector`) | **LEGACY CLI ONLY** | Generates draft packages across 12 agents (`Animator`, `VideoEditor`, `QualityController`, `Publisher`, `GrowthAnalyst` are legacy-only). |

## 2. Canonical Pipeline Stages & Contracts

```
Topic -> Intake & JobExecutionLock -> 00 StudioManager -> 01 TrendScout
      -> 02 Researcher (OpenAlex/Crossref/Semantic Scholar) -> 03 FactChecker (+ core/fact_check_integrity)
      -> 04 Scriptwriter -> 05 CreativeDirector (+ Asset Intelligence)
      -> 07 VoiceDirector + Pocket TTS -> Water Renderer (2D / Declarative + FFmpeg)
      -> Technical QA (23 checks) -> Creative QA V2.1 (8 dims) -> Semantic QA
      -> Human Review (approvals.json + SQLite) -> Publication Approval -> PublishingManager (fail-closed)
```

## 3. Cross-Entrypoint Locking & Idempotency
- **`JobExecutionLock` (`core/production_state.py`):** Uses atomic `os.open(..., os.O_CREAT | os.O_EXCL | os.O_WRONLY)` on `<job_dir>/job.lock` recording `{job_id, entrypoint, pid, locked_at}`. Automatically recovers stale locks left by dead PIDs (`os.kill(pid, 0)`) and rejects live concurrent duplicate execution with `DuplicateJobExecutionError` (`DuplicateJobError`).
- **`make_job_idempotency_key(topic, pillar, mode)` (`core/production_state.py`):** Normalizes topic whitespace/case + pillar + mode into a deterministic SHA-256 digest to prevent duplicate creation on retries.
- **`PublishingManager._lock` (`publishing/manager.py`):** Serializes duplicate-dispatch & idempotency lookups against `database/manager.py` so multi-threaded `/api/distribution/dispatch` requests cannot race to create duplicate publication jobs.

## 4. Boundary Summary
- **QA Boundary:** Technical QA, Creative QA V2.1, and Semantic QA execute deterministically on rendered `film.mp4` and job JSONs (`ProductionError` raised on failure).
- **Human Approval Boundary:** Agents NEVER approve jobs. `core/approval_integrity.py` enforces human reviewer identity, latest-decision precedence, artifact SHA-256 binding, and all 10 fail-closed checks prior to `PublishingManager` dispatch.
