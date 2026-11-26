# TerraMind Studio — Phase 2 Architecture & Execution Plan

**Branch:** `phase2-creative-engine` (branched cleanly from verified Phase 1 baseline `7a37766` / `6326b94` on `multi-provider-resilience`)  
**Recovery Bundle:** Recorded in `/home/fuadyahya/terramind_recovery/terramind-phase2-baseline-*.bundle`  
**Target:** CPU-only i7-8650U, 7.7 GiB WSL2 RAM, Python 3.10.12, FFmpeg 4.4.2, Pocket TTS, Ollama (`qwen2.5:3b`, `qwen2.5:1.5b`), `max_concurrency=1`.

## 1. Approved Product Standards
- **6 Categories:** `science` (includes technology & engineering), `history`, `space`, `psychology`, `phenomena`, `story` (with `technology` preserved as legacy alias).
- **Video Spec:** `9:16`, `720 × 1280`, `24 FPS`, max `90.0s`, expressive storyteller narration (~`-16 LUFS`).
- **Visual Identity Target:** **70% 2D Motion Graphics** (`65–75%` duration) + **30% Genuine Low-Poly 3D** (`25–35%` duration).
- **Governance:** Phase 1 `core/approval_integrity.py` fail-closed human review & publication gates remain mandatory across all paths.

## 2. Phase 2 Subsystem Map & Module Ownership

| Milestone | Module(s) | Responsibility & Interface |
|---|---|---|
| **M0 — Baseline & Pillars** | `config/settings.json`, `production/water/episode.py`, `core/director.py` | Align 6 approved pillars, record GitHub backup report, snapshot offline baseline bundle. |
| **M1 — Topic Radar** | `core/topic_discovery.py`, `production/water/topic_radar.py`, `database/schema.py` (v6), `database/manager.py`, `site.py`, `studio_evolution.js` | Multi-strategy live external discovery (OpenAlex, Crossref, Wikipedia, Story), semantic deduplication, unique `refresh_request_id` persistence, explicit `NO_NEW_QUALIFIED_TOPICS`, 6-pillar UI refresh controls. |
| **M2 — Story Engine** | `core/story_engine.py`, `agents/story_architect.py`, `production/water/pipeline.py` | 7 Story subtypes, epistemic fact/tradition/interpretation/fiction separation, Story Blueprint generator, dedicated `evaluate_story_qa()`. |
| **M3 — Multi-Agent Orchestrator** | `core/creative_orchestrator.py`, `core/agent_contract.py`, `production/water/pipeline.py` | 21-role logical DAG mapped onto modular executors, `CapabilityModelRouter` (lightweight → local `qwen2.5:1.5b/3b`; complex → cloud + Ollama fallback), `verify_script_against_dossier` Fact-Check QA. |
| **M4 — 70:30 Animation Engine** | `production/water/semantic/lowpoly_3d.py`, `motion_vocabulary.py`, `scene_graph.py`, `planner.py`, `declarative_renderer.py`, `pipeline_bridge.py`, `core/asset_intelligence.py` | CPU-native `numpy` + `PIL` Low-Poly 3D triangular mesh rasterizer (real 3D geometry, camera projection, lighting, depth sorting), reusable 2D motion library, duration-measured 70:30 ratio calculator, contextual disambiguation, 25+ curated asset seeds. |
| **M5 — Voice & Audio Engine** | `config/pronunciation_dictionary.json`, `core/voice_audio_engine.py`, `integrations/audio_engine.py` | Expressive storyteller delivery profiles, phonetic pronunciation dictionary, segment-level checkpointed Pocket TTS regeneration, FFmpeg Audio QA. |
| **M6 — UI, Research & 3 Real MP4s** | `production/water/static/studio_evolution.js`, `docs/GITHUB_AGENT_RESEARCH.md`, `scripts/run_phase2_e2e_validation.py` | Complete Studio Workspace UI, 14-criterion GitHub tool evaluation, 3 real rendered 720×1280 @ 24fps MP4s (Science, History, Story) + performance measurements. |
| **M7 — Regression & Acceptance** | `docs/PHASE2_ACCEPTANCE_MATRIX.md`, `docs/PHASE2_EXECUTION_REPORT.md` | Full isolated test suite, DB/golden invariance proof, clean push of `phase2-creative-engine` to `origin`. |
