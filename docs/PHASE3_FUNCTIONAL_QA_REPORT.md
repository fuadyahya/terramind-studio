# TerraMind Studio — Phase 3 Functional & Integration QA Report (`docs/PHASE3_FUNCTIONAL_QA_REPORT.md`)

**Milestone:** M1 — Comprehensive Functional & Integration QA  
**Date:** `2026-11-27`  
**Branch:** `phase3-qa-stress-release`  
**Test Suite:** `tests/test_phase3_functional_qa.py` + Phase 2 Functional/UI/Orchestration suites  
**Operational DB Checksum:** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` *(unchanged)*

---

## 1. Subsystem Integration Matrix (A–F + All 6 Pillars)

| Area | Tested Capabilities | Result |
|---|---|---|
| **A. Topic Radar** | Live discovery refresh, unique `refresh_request_id`, `discovered_at` & DB timestamps, semantic dedup (`>= 0.55`), exhausted feed (`NO_NEW_QUALIFIED_TOPICS`), mixed timeout/error outage (`ERROR`), UI/API `latest_refresh` consistency, SQLite reload persistence | **PASS** |
| **B. Story Engine** | All 7 subtypes (`original_drama`, `folk_tale`, `myth_legend`, `moral_parable`, `cultural_fable`, `historical_narrative`, `biography`), all 4 epistemic classifications (`VERIFIED_FACT`, `TRADITIONAL_ACCOUNT`, `HISTORICAL_INTERPRETATION`, `FICTIONAL_RECONSTRUCTION`), Story QA failure rejection, Post-Script Fact-Check QA | **PASS** |
| **C. Creative Orchestration** | 21-role acyclic DAG, `validate_agent_output`, `CapabilityModelRouter` light->Ollama & complex->cloud failover routing, `MultiProviderManager.execute_json` per-call `provider_order`, bounded retry on timeout/503, `CheckpointStore` recovery | **PASS** |
| **D. Animation Engine** | 2D motion primitives, 6 genuine Low-Poly 3D CPU meshes (`720×1280`), `SceneGraph` + duration-weighted `70:30` assignment (`0.65–0.75`), unsupported scene fallback render, `AssetIntelligenceLibrary` + license clearance | **PASS** |
| **E. Voice & Audio** | `pronunciation_dictionary.json`, all 5 emotional profiles across all 6 pillars, real Pocket TTS incremental checkpointing & cache reuse, corrupted WAV detection + auto-recovery, real FFmpeg clipping & excessive silence QA | **PASS** |
| **F. Production & Distribution (All 6 Pillars)** | `science`, `history`, `space`, `psychology`, `phenomena`, `story` job lifecycle, `ProductionOrchestrator` automated-reviewer guard, fail-closed `403` before approval, hash-bound human approvals, manual schedule, cancel, and manual package dispatch | **PASS** |

---

## 2. Real Defects Discovered & Fixed During M1

1. **`core/provider_manager.py` & `core/creative_orchestrator.py` (`CapabilityModelRouter`):**
   - `_ollama_models()` read private `_adapters` and `.is_available()` (missing on live `MultiProviderManager`, which exposes `.adapters` and `.list_installed_models()`), and `execute_json()` passed unsupported `max_tokens` instead of `provider_order` and assumed an attribute-based object return rather than `MultiProviderManager`'s `dict` contract.
   - Added optional `provider_order` override on `MultiProviderManager.execute_json` and repaired `CapabilityModelRouter` cleanly while keeping mock compatibility.
2. **`core/production_orchestrator.py` (`enqueue_approved_topic`):**
   - Previously checked only non-empty `approved_by`; hardened to enforce `is_valid_human_reviewer()` so automated/bot reviewer identities are rejected on queue slot approval too.
3. **`core/voice_audio_engine.py` (`synthesize_segments_incremental`):**
   - Cache reuse checked only `file_size > 44`, risking silent reuse of corrupted/non-WAV cached files. Added `_is_valid_wav_file()` header/frame verification and automatic re-synthesis with `recovered_from_corruption=True`.
4. **`production/water/topic_radar.py` (`generate_batch` & `ensure_initial_suggestions`):**
   - **Bug 4a:** `all_live_failed` checked only `status == "ERROR"` and missed `"TIMEOUT"`, `"FAILED"`, and `"UNAVAILABLE"`, misclassifying provider timeouts as `NO_NEW_QUALIFIED_TOPICS`. Fixed to classify all outage states as `ERROR`.
   - **Bug 4b:** `GET /api/radar/suggestions` triggered `ensure_initial_suggestions()` which wrote a synthetic `curated_reserve` `topic_refresh_requests` row whenever `<5` active items existed in all 6 categories, silently overwriting `latest_refresh` (`ERROR` / `NO_NEW_QUALIFIED_TOPICS`) in the UI! Guarded `ensure_initial_suggestions()` with `record_refresh=False` and skipped backfill once explicit refresh history exists.

---

## 3. Execution Evidence

- **Command:**
  ```bash
  export PATH="$(pwd)/.venv/bin:$PATH" && \
  sha256sum database/terramind.db && \
  PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -v --tb=short \
    tests/test_phase3_functional_qa.py tests/test_topic_radar.py \
    tests/test_phase2_topic_radar.py tests/test_phase2_story_engine.py \
    tests/test_phase2_creative_agents.py tests/test_phase2_animation_3d.py \
    tests/test_phase2_voice_audio.py tests/test_evolution_ui_and_library.py \
    tests/test_orchestration_monetization_improvement.py && \
  sha256sum database/terramind.db
  ```
- **Outcome:** **`41 passed, 0 failed, 0 skipped`** in **`98.32s`**, exit code **`0`**.
- **Operational DB SHA-256:** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` before and after (**UNCHANGED**).
