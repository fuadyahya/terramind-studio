# TerraMind Studio — Phase 3 Data Integrity Report (M5.3)

**Date:** 2026-11-27  
**Branch:** `phase3-qa-stress-release`  
**Operational Database:** `database/terramind.db` (inspected strictly via read-only URI `file:database/terramind.db?mode=ro`)  
**Automated Integrity Suite:** `tests/test_phase3_m5_security_and_recovery.py::test_m5_3_operational_readonly_integrity_and_baseline_preservation`

---

## 1. Executive Summary

All ten mandatory M5.3 data-integrity, relational-consistency, provenance, checkpoint, and baseline-preservation checks **PASSED** across both the operational TerraMind studio database (`database/terramind.db`, opened strictly read-only) and the isolated post-recovery M5.2 drill environment. Zero orphaned records, zero duplicate job outputs, zero unexplained missing files, and zero checksum drift occurred across the entire M5 test campaign.

---

## 2. Database Checksum & Baseline Preservation Evidence

| Artifact | Path | Size | SHA-256 Checksum | Pre-M5 == Post-M5 |
|---|---|---|---|---|
| **Operational SQLite DB** | `database/terramind.db` | `1.2 MiB` | `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` | **IDENTICAL (`True`)** |
| **Phase 3 Baseline SQLite Backup** | `database/backups/terramind_phase3_baseline_20261127T053829Z.db` | `1.2 MiB` | `cc58506fba8902281e63e41e8ac9357fae34032e2655afe43505416835d55cff` | **IDENTICAL (`True`, `integrity_check=ok`)** |
| **Phase 3 Baseline Git Bundle** | `/home/fuadyahya/terramind_recovery/terramind-phase3-baseline-20261127T053829Z.bundle` | `2.6 MiB` | `fc7d7f1391fb5375c8cd8de40a1c8749261894e4261ad33bd2963f9d63fec2e0` | **IDENTICAL (`True`)** |

---

## 3. SQLite Health, Foreign Keys, Schema Version & Table Inventory

### 3.1 Core SQLite Integrity Gates
| Check | Operational DB (`database/terramind.db`, Read-Only) | Isolated Post-Drill DB (`terramind_drill.db`) | Verdict |
|---|---|---|---|
| `PRAGMA integrity_check;` | `"ok"` | `"ok"` | **PASS** |
| `PRAGMA foreign_key_check;` | `[]` (`0` violations) | `[]` (`0` violations) | **PASS** |
| `SELECT MAX(version) FROM schema_migrations;` | `6` (6 applied migrations) | `6` (6 applied migrations) | **PASS** |
| Total User Tables | `32` | `32` | **PASS** |

### 3.2 Operational Table Row Inventory (`database/terramind.db`)
| Table | Rows | Table | Rows |
|---|---:|---|---:|
| `schema_migrations` | `6` | `google_provider_state` | `6` |
| `episodes` | `5` | `platform_accounts` | `5` |
| `production_jobs` | `12` | `platform_status` | `3` |
| `stage_checkpoints` | `25` | `monetization_audits` | `15` |
| `asset_catalog` | `28` | `scene_composition_audits` | `2` |
| `external_assets` | `1` | `daily_production_queue` | `1` |
| `baseline_versions` | `1` | `topic_suggestions` | `145` |
| `topic_history` | `156` | Remaining 17 runtime/audit tables | `0` |

---

## 4. Relational Orphan & Duplicate Record Audit

Every relational linkage across jobs, episodes, approvals, checkpoints, and publication tables was queried on both `database/terramind.db` and the post-recovery isolated database:

| Integrity Query | Operational DB Count | Post-Drill Isolated DB Count | Verdict |
|---|---:|---:|---|
| `approvals` referencing non-existent `production_jobs.job_id` | `0` | `0` | **PASS** |
| `production_jobs` referencing non-existent `episodes.episode_id` | `0` | `0` | **PASS** |
| `stage_checkpoints` with NULL/empty `job_id` | `0` | `0` | **PASS** |
| `publication_jobs` referencing non-existent `production_jobs.job_id` | `0` | `0` | **PASS** |
| `publication_attempts` referencing non-existent `publication_jobs.pub_job_id` | `0` | `0` | **PASS** |
| Duplicate `job_id` rows in `production_jobs` | `0` | `0` | **PASS** |
| Duplicate-output protection (`VerifiedArtifactProtected` & `already_live` publish guard) | Enforced | Verified (`PASS`) | **PASS** |

---

## 5. Asset Registry Consistency & Provenance Verification

### 5.1 Semantic Asset Registry (`production/water/semantic/asset_registry.py`)
- **Total Registered Assets:** `24` unique `SemanticAsset` definitions (`0` duplicate IDs, `0` invalid statuses).
- **Category Breakdown:**
  - `specialized_renderer`: `17`
  - `declarative_template`: `6`
  - `neutral_diagram`: `1`
- **Provenance Breakdown:**
  - `existing_repository_asset`: `17`
  - `procedurally_generated`: `7`
- **Negative Cross-Domain Guardrails:** `13` explicit `GLOBAL_NEGATIVE_RULES` verified active (including seismic/tectonic exclusions on hydrological `water_body` and airborne `acoustic_wave` scenes).

### 5.2 Persistent Asset Intelligence Catalog & License Clearance
- Operational `asset_catalog` holds `28` studio asset metadata records with 17-field provenance (`provenance`, `license_status`, `file_sha256`, `scientific_domain`, `semantic_tags`).
- `core/asset_provenance.py` deterministically enforces commercial derivative safety: `CC0` / `PDM` / `studio-original` -> `CLEARED`; `CC-BY` / `CC-BY-SA` -> `CLEARED_WITH_ATTRIBUTION` (blocked if attribution missing); `NC` -> `REVIEW_REQUIRED_NONCOMMERCIAL`; `ND` -> `REVIEW_REQUIRED_NO_DERIVATIVES`; unknown -> `BLOCKED_UNLICENSED`.
- Per-episode `<job_dir>/assets/asset_manifest.json` records exact dimensions (`720x1280` / `620x620`), byte size, and SHA-256 for every rendered scene asset (`validate_asset_manifest()`).

---

## 6. Job, Checkpoint & Validated Production Artifact Consistency

### 6.1 Checkpoint Store & Pipeline State Consistency
- `CheckpointStore.verify_checkpoint_integrity()` validates that every `PASSED` checkpoint has a non-empty artifact on disk matching its recorded `output_hash` (`SHA-256`) and valid JSON syntax, automatically downgrading any tampered or truncated intermediate file to `RECOVERABLE` so resume regenerates it cleanly.
- Fixed stage-key preservation in `production/water/pipeline.py:2309` (`failed_stage = self.status.get("current_stage") or "unknown"` before `self._fail()`), ensuring raised `ProductionError.stage`, `status.json`, and `error.json` always agree identically on unexpected mid-stage exceptions.

### 6.2 Phase 3 Validated E2E Master Deliverables Check (`0` Missing or Altered Files)
All four M4 live E2E production deliverables in `delivery/phase3_validation/` were re-verified post-M5 with zero missing files and exact SHA-256 parity:

| Pillar | Deliverable File | Exists | Verified SHA-256 |
|---|---|---|---|
| **Science** | `delivery/phase3_validation/science_film.mp4` | `True` | `f3ba804d9ed726c40f4fd4d3bf4d2db5254d52c02c626897e9a53d2d28dc250e` |
| **History** | `delivery/phase3_validation/history_film.mp4` | `True` | `74b59c21e92bdd5303b188d882238ec711d54c273054ccc0ea6ac7410131e4c0` |
| **Story** | `delivery/phase3_validation/story_film.mp4` | `True` | `20cac622a6d996d18b4070d2158477e6821daa2181e85f366b39c18417c4c5c6` |
| **Space** | `delivery/phase3_validation/space_film.mp4` | `True` | `24122656354767e64a4669e5fc1a01b26141ebf6b8197b2df40022fc7fc09a91` |
