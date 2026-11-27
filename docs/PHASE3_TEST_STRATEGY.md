# TerraMind Studio — Phase 3 Test Strategy (`docs/PHASE3_TEST_STRATEGY.md`)

**Baseline Date:** `2026-11-27`  
**Total Pre-Existing Test Inventory:** `1,481` collected tests across `106` `tests/test_*.py` files  
**Hardware Envelope:** CPU-only Intel Core i7-8650U, `7.7 GiB` WSL2 RAM (`max_concurrency=1` enforced)

---

## 1. Existing Test Suite Inventory (`106` Files)

| Subsystem Group | Files | Representative Suites |
|---|---|---|
| Core AI, Multi-Provider & Prompt/Quota | 9 | `test_phase1_ai_core.py`, `test_hybrid_llm.py`, `test_deploy_provider.py`, `test_ollama_limits.py`, `test_production_llm_policy.py`, `test_google_ecosystem_and_quota.py`, `test_diagnose.py`, `test_integrations.py`, `test_utils.py` |
| Research, Evidence & Fact-Checking | 12 | `test_research_engine.py`, `test_research_evidence.py`, `test_research_domain_routing.py`, `test_research_pipeline_integration.py`, `test_research_retrieval_quality.py`, `test_research_retry.py`, `test_researcher_contamination.py`, `test_full_text_retriever.py`, `test_source_verifier.py`, `test_evidence_integrity_audit.py`, `test_evidence_pipeline_recovery.py`, `test_live_research_probe.py` |
| Fact-Checker & Script Grounding | 5 | `test_fact_checker_interfaces.py`, `test_fact_checker_verdict.py`, `test_factcheck_scriptwriter_integration.py`, `test_safe_wording_contract.py`, `test_unresolved_claim_guard.py` |
| Topic Radar & Editorial Discovery | 4 | `test_phase2_topic_radar.py`, `test_topic_radar.py`, `test_topic_overlap.py`, `test_stemming_boundaries.py` |
| Story Engine, Scriptwriting & Voice/Audio | 11 | `test_phase2_story_engine.py`, `test_storytelling_and_narration.py`, `test_scriptwriter.py`, `test_scriptwriter_compact.py`, `test_storyboard_compact.py`, `test_creative_director.py`, `test_voice_director.py`, `test_phase2_voice_audio.py`, `test_audio_duration_range.py`, `test_audio_engine_speech_rate.py`, `test_audio_engine_temperature.py` |
| Orchestration, Checkpointing & Resilience | 8 | `test_phase1_resilience_and_evidence.py`, `test_phase2_creative_agents.py`, `test_phase2_production_engine.py`, `test_phase3_reliability_and_security.py`, `test_multi_provider_resilience.py`, `test_orchestration_monetization_improvement.py`, `test_handoff_validation.py`, `test_handoff_pipeline_integration.py` |
| Rendering, 2D Motion, Low-Poly 3D & Semantic Assets | 22 | `test_phase2_animation_3d.py`, `test_animation_quality_upgrade.py`, `test_animator.py`, `test_asset_intelligence_and_fact_check.py`, `test_atlas_veo_overhaul.py`, `test_cinematic_scientific_motion.py`, `test_cross_domain_visual_generalization.py`, `test_editor_timeline.py`, `test_episode_contract.py`, `test_phase2_refinement.py`, `test_phase4_visual_storytelling.py`, `test_rich_illustrated_explainer.py`, `test_seismic_semantic_mapping.py`, `test_semantic_foundation.py`, `test_semantic_pipeline_integration.py`, `test_universal_semantic_system.py`, `test_visual_defect_fixes.py`, `test_visual_uniqueness.py`, `test_water_fixture_preserved.py`, `test_water_renderer_dynamic.py`, `test_kinetic_typography_lifecycle.py`, `test_p3_visual_audio_provenance.py` |
| QA Gates, Duration Policy & Acceptance | 14 | `test_creative_qa.py`, `test_creative_qa_calibration.py`, `test_duration_90s_policy.py`, `test_final_qa.py`, `test_golden_reference_regression.py`, `test_pipeline_acceptance.py`, `test_pipeline_qa.py`, `test_post_production_quality.py`, `test_qa_report.py`, `test_quality_gates.py`, `test_studio_qa.py`, `test_ultimate_production_readiness.py`, `test_verify_production.py`, `test_run_manifest.py` |
| Screening Room Pipeline, Security, DB & UI | 21 | `test_database.py`, `test_ledger_sync.py`, `test_delivery_contract.py`, `test_job_admission.py`, `test_manual_script_mode.py`, `test_p1_artifact_contract.py`, `test_phase1_publication_security.py`, `test_phase3_remediation.py`, `test_production_12_agent_pipeline.py`, `test_full_12_agent_pipeline.py`, `test_production_readiness.py`, `test_production_record.py`, `test_publishing_manager.py`, `test_review_regressions.py`, `test_review_regressions_2.py`, `test_screening_room_fallback_and_qa.py`, `test_screening_room_pipeline.py`, `test_screening_room_review.py`, `test_screening_room_ui.py`, `test_site_api.py`, `test_evolution_ui_and_library.py` |

*(Plus `tests/test_deploy_provider.py` and `tests/ui/render_harness.cjs` covering provider/UI contracts — exact `ls -1 tests/test_*.py | wc -l` = `106` files.)*

---

## 2. Phase 3 Validation Pyramid (M0–M7)

1. **M1 Functional & Integration QA (`tests/test_phase3_functional_qa.py`):** Full end-to-end integration of subsystems A–F (Topic Radar, 7-subtype/4-epistemic Story Engine, 21-role Agent Orchestration DAG + `CapabilityModelRouter`, 70:30 2D+LowPoly3D Engine, Pocket TTS incremental checkpointing + FFmpeg EBU R128/clipping/silence QA, Production & Distribution across all 6 content pillars).
2. **M2 Failure Injection & Security (`tests/test_phase3_failure_injection.py`):** Deterministic fault injection across 10 provider failures, 10 production/checkpoint/disk/DB failures, and 7 fail-closed publication/approval attacks + positive control.
3. **M3 & M4 CPU-First Stress Profiling & Live E2E (`scripts/run_phase3_stress_and_e2e.py`):** Strict `max_concurrency=1` live profiling (per-stage CPU/RSS/disk/temp/wall-clock), 8 progressive stress scenarios, and 4 fresh live E2E video productions (Science, History, Story Folklore, Space) including visual inspection of generated 4x3 contact sheets.
4. **M5 Security, DB Integrity & Recovery (`tests/test_phase3_security_and_db_recovery.py`):** Secret redaction & path traversal audits, temp-copy DB ACID/FK/migration/restore/concurrency tests, and an 8-step crash-recovery drill.
5. **M6 UX & Operational Readiness (`tests/test_phase3_ux_readiness.py` + Browser Subagent):** 11 operational job states (`QUEUED` through `PUBLISHED`), Story subtype UI/API controls, JS/HTML static validation, and live headless Chromium interaction across all Studio views against an isolated test server.
6. **M7 Release Gate:** Complete isolated regression run with `sha256sum database/terramind.db` invariance asserted before and after execution.

---

## 3. Non-Negotiable Isolation & Concurrency Rules

- Every pytest run inherits `TERRAMIND_DB_PATH` and `TERRAMIND_ASSET_DB_PATH` from `tests/conftest.py`.
- Every standalone validation script explicitly exports `TERRAMIND_DB_PATH` and `TERRAMIND_ASSET_DB_PATH` inside `delivery/phase3_validation/` (gitignored).
- `database/terramind.db` baseline checksum `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` is verified invariant at the start and end of every milestone.
- Heavy TTS/FFmpeg/Ollama workloads execute strictly at `max_concurrency=1` on the i7-8650U host.
