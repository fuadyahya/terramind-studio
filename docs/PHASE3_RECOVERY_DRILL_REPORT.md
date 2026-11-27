# TerraMind Studio — Phase 3 Controlled 8-Step Recovery Drill Report (M5.2)

**Date:** 2026-11-27  
**Branch:** `phase3-qa-stress-release`  
**Drill Harness:** `tests/test_phase3_m5_security_and_recovery.py` (`run_eight_step_recovery_drill`)  
**Execution Mode:** Strictly isolated temporary environment (`/tmp/terramind_m5_drill_47ryw6kz` & pytest `tmp_path`)  
**Operational DB Checksum Before Drill:** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328`  
**Operational DB Checksum After Drill:** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` (**100% Untouched**)  
**Overall Drill Verdict:** **PASS (`8/8` scenarios passed in `29,147.84 ms` / `29.15s`)**

---

## 1. Isolation & Non-Negotiable Safeguards Proof

1. **Hard Path Containment Barrier (`_assert_isolated_target`):** Every destructive write, unlink, header overwrite, or restore in `run_eight_step_recovery_drill()` first resolves the target path and raises an immediate `STOP CONDITION` `RuntimeError` if the path is outside the temporary `work_dir` or touches `/home/fuadyahya/terramind-phase1/database` or `/home/fuadyahya/terramind-phase1/delivery`.
2. **Environment Variable Redirection:** Both `TERRAMIND_DB_PATH` and `TERRAMIND_ASSET_DB_PATH` were redirected to `work_dir / "db" / "terramind_drill.db"`, and `ScreeningRoomPipeline` ran with an isolated `studio_root` and `jobs_root` inside `work_dir`.
3. **Cryptographic Operational Parity:** `database/terramind.db` (`3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328`), Phase 3 baseline bundle (`terramind-phase3-baseline-20261127T053829Z.bundle`, `fc7d7f1391fb5375...`), and Phase 3 baseline SQLite backup (`terramind_phase3_baseline_20261127T053829Z.db`, `cc58506fba890228...`) were verified unchanged before and after execution.

---

## 2. Executive Timing & Verdict Summary

| # | Scenario | Phase Role | Measured Duration | Final Verdict |
|---|---|---|---|---|
| **1** | Backup creation and SHA-256 verification | Seed + Online Snapshot + Checksum Gate | `1,180.56 ms` (`1.18s`) | **PASS** |
| **2** | Database corruption detection | Destructive Header/B-Tree Corruption + Health Probe | `88.16 ms` (`0.09s`) | **PASS** |
| **3** | Database restoration from verified backup | Pre-Verify + Atomic SQLite Swap + Row Audit | `7.40 ms` (`0.01s`) | **PASS** |
| **4** | Partial asset loss simulation | Plate Deletion + WAV Header Corruption + QA Gate | `773.56 ms` (`0.77s`) | **PASS** |
| **5** | Asset restoration and provenance verification | Atomic Restore + Selective WAV Regen + Rights Audit | `41.43 ms` (`0.04s`) | **PASS** |
| **6** | Interrupted production job simulation | Full Stages `00..07` + Mid-Render Crash + Stale Lock | `12,858.86 ms` (`12.86s`) | **PASS** |
| **7** | Checkpoint/job recovery and duplicate-output prevention | Queue/Lock/Tmp Cleanup + Checkpoint Resume + Overwrite Block | `14,188.43 ms` (`14.19s`) | **PASS** |
| **8** | Full post-recovery integrity verification | End-to-End SQLite, Disk, Manifest & Operational DB Audit | `9.22 ms` (`0.01s`) | **PASS** |
| **Total** | **Complete 8-Step End-to-End Drill** | **All 8 Scenarios (including FFmpeg media generation)** | **`29,147.84 ms` (`29.15s`)** | **8/8 PASS** |

---

## 3. Detailed Scenario Records

### Scenario 1 — Backup Creation and SHA-256 Verification
- **Initial state:** Fresh isolated SQLite schema `v6` database (`terramind_drill.db`) seeded with 1 completed episode (`ep_m5_seed_01`), 1 `COMPLETED` production job (`20261127T130000Z_m5-seeded-verified-episode`), 1 human `creative_review` approval (`Fuad Yahya`), 1 daily queue slot, and 1 `asset_catalog` entry (`scene_01_plate`), paired with a real FFmpeg-encoded `720x1280` H.264/AAC `film.mp4`, 2 PCM WAV takes, 2 cached TTS segments, and 2 `720x1280` PNG plates registered in `assets/asset_manifest.json`.
- **Failure injection method:** None (authoritative baseline snapshot & cryptographic verification gate prior to destructive steps).
- **Expected behavior:** `DatabaseManager.backup()` creates an online snapshot with `0600` permissions, `PRAGMA integrity_check == 'ok'`, `foreign_key_check == []`, `schema_version == 6`, and exact SHA-256 parity across the SQLite backup and all media files.
- **Actual behavior:** Online backup created at `0o600` mode; read-only verification returned `integrity_check = 'ok'`, `foreign_key_check = []`, `schema_version = 6`; SHA-256 hashes recorded and matched (`db_backup_sha256 = 8c968a3fa21f156ebf19b82c2143e0543bf03adb2962ae00e8f86d54d1ea5e60`, `film_sha256 = 4735a0026ff419c0e0a354da21362c4866718767b3dc660c97a2464a55d58de8`).
- **Recovery procedure:** `DatabaseManager.backup()` online SQLite backup API + job directory snapshot + `backup_sha256_manifest.json` generation.
- **Recovery duration:** `1,180.56 ms` (includes initial FFmpeg H.264/AAC encode, WAV synthesis, PNG plate creation, and online backup).
- **Integrity checks:** `backup_permissions = 0o600`, `backup_integrity_check = ok`, `backup_foreign_keys = 0`, `schema_version = 6`, `film_sha256` parity `True`.
- **Evidence and final verdict:** `task-9091` JSON telemetry (`scenario_number: 1`) — **PASS**.

---

### Scenario 2 — Database Corruption Detection
- **Initial state:** Verified isolated SQLite database `terramind_drill.db` (`sha256 = 8c968a3fa21f156e...`).
- **Failure injection method:** Verified containment via `_assert_isolated_target()`, purged WAL/SHM sidecars on the isolated copy, and overwrote 256 bytes at offset `0` (SQLite file header) and 256 bytes at offset `4096` (B-tree page) in `terramind_drill.db` (`corrupted_db_sha256 = 89fd7ac4107a9e54558f5952a52833cddba239b8d5ac5041b3df45f85f6baefe`).
- **Expected behavior:** Direct `sqlite3` `PRAGMA integrity_check` fails closed with `DatabaseError` or non-`ok` status, and Screening Room `GET /api/studio/system-health` reports `status = "DEGRADED"` with redacted error diagnostics.
- **Actual behavior:** SQLite raised `DatabaseError: file is not a database`; `/api/studio/system-health` returned HTTP `200` with `status = "DEGRADED"` and `services.sqlite.integrity = "ERROR: file is not a database"`.
- **Recovery procedure:** Detection gate tripped immediately; writes to the corrupted isolated DB were halted and escalated to Scenario 3 verified backup restoration.
- **Recovery duration:** `88.16 ms`.
- **Integrity checks:** `corruption_detected = True`, `system_health_status = "DEGRADED"`, `system_health_sqlite = "ERROR: file is not a database"`.
- **Evidence and final verdict:** `task-9091` JSON telemetry (`scenario_number: 2`) — **PASS**.

---

### Scenario 3 — Database Restoration from Verified Backup
- **Initial state:** Corrupted isolated SQLite database (`sha256 = 89fd7ac4107a9e54...`) unusable for queries.
- **Failure injection method:** Carried forward binary header and B-tree page corruption from Scenario 2.
- **Expected behavior:** Pre-restore verification confirms backup SHA-256 matches `backup_sha256_manifest.json` and read-only `PRAGMA integrity_check == 'ok'`; atomic `.restore_tmp` (`0600`) -> `os.replace()` restores bit-for-bit parity and 100% of relational rows.
- **Actual behavior:** Restored DB `sha256` (`8c968a3fa21f156ebf19b82c2143e0543bf03adb2962ae00e8f86d54d1ea5e60`) matched verified backup bit-for-bit; `PRAGMA integrity_check = 'ok'`, `foreign_key_check = []`, `schema_version = 6`; recovered `episodes = 1`, `production_jobs = 1`, `approvals = 1`, `asset_catalog = 1`.
- **Recovery procedure:** Verify backup SHA-256 & read-only `PRAGMA integrity_check` -> delete stale `-wal`/`-shm` sidecars -> copy backup to `.restore_tmp` (`chmod 0600`) -> atomic `os.replace()` onto `terramind_drill.db`.
- **Recovery duration:** **`7.40 ms`**.
- **Integrity checks:** `restored_sha256_matches_backup = True`, `integrity_check = "ok"`, `foreign_key_violations = 0`, `schema_version = 6`, `rows_recovered = 4/4`.
- **Evidence and final verdict:** `task-9091` JSON telemetry (`scenario_number: 3`) — **PASS**.

---

### Scenario 4 — Partial Asset Loss Simulation
- **Initial state:** Verified isolated job directory `20261127T130000Z_m5-seeded-verified-episode` with 2 validated `720x1280` PNG plates, 2 PCM WAV takes, and 2 cached TTS segments.
- **Failure injection method:** Deleted `assets/scene_01_plate.png` (`unlink()`) and overwrote `takes/take2.wav` and `segments/seg_01.wav` with truncated invalid RIFF bytes (`b"RIFF\x04\x00\x00\x00BROKEN..."`).
- **Expected behavior:** `validate_asset_manifest()` and `validate_technical_quality()` fail closed (`status = "FAILED"`, `visual_assets` in `failed_checks`) without silent placeholder substitution, and `_is_valid_wav_file()` rejects both corrupted WAV files (`False`).
- **Actual behavior:** `validate_asset_manifest` returned `status = "FAILED"` (`"Missing asset file for scene_01_plate: assets/scene_01_plate.png"`); `validate_technical_quality` returned `status = "FAILED"` with `"visual_assets"` in `failed_checks`; `_is_valid_wav_file()` returned `False` for both `take2.wav` and `seg_01.wav`.
- **Recovery procedure:** Fail-closed QA and WAV header validators blocked delivery and escalated to Scenario 5 targeted asset/audio recovery.
- **Recovery duration:** `773.56 ms`.
- **Integrity checks:** `asset_manifest_status = "FAILED"`, `technical_qa_status = "FAILED"`, `corrupt_take_rejected = True`, `corrupt_segment_rejected = True`.
- **Evidence and final verdict:** `task-9091` JSON telemetry (`scenario_number: 4`) — **PASS**.

---

### Scenario 5 — Asset Restoration and Provenance Verification
- **Initial state:** Isolated job missing `assets/scene_01_plate.png` and containing corrupted `takes/take2.wav` and `segments/seg_01.wav`.
- **Failure injection method:** Carried forward partial visual/audio asset loss and corruption from Scenario 4.
- **Expected behavior:** Atomic restoration recovers `scene_01_plate.png` and `take2.wav` matching manifest SHA-256; `synthesize_segments_incremental()` reuses intact `seg_00.wav` (`action = "reused"`) while selectively regenerating corrupted `seg_01.wav` (`action = "recovered_corrupted"`); provenance and commercial rights clearance (`CLEARED`) match `asset_catalog`.
- **Actual behavior:** `validate_asset_manifest` returned `PASSED` (`2/2` plates verified); restored `scene_01_plate.png` SHA-256 matched both `backup_sha256_manifest.json` and `AssetIntelligenceLibrary` `asset_catalog.file_sha256`; `seg_00` action was `"reused"` and `seg_01` action was `"recovered_corrupted"` (`recovered_from_corruption = True`); `build_asset_provenance(..., license_code="studio-original")` verified `rights_status = "CLEARED"`.
- **Recovery procedure:** Atomic `.restore_tmp` -> `os.replace()` from verified job backup + `synthesize_segments_incremental()` selective corruption regeneration + SHA-256 & license clearance audit.
- **Recovery duration:** **`41.43 ms`**.
- **Integrity checks:** `asset_manifest_status = "PASSED"`, `plate_sha256_matches_catalog = True`, `segment_00_action = "reused"`, `segment_01_action = "recovered_corrupted"`, `rights_status = "CLEARED"`.
- **Evidence and final verdict:** `task-9091` JSON telemetry (`scenario_number: 5`) — **PASS**.

---

### Scenario 6 — Interrupted Production Job Simulation
- **Initial state:** Active `ScreeningRoomPipeline` job `20261127T131000Z_m5-interrupted-render-job` (*"Why Does Ice Float on Water?"*) queued in `daily_production_queue` slot 2 (`status = "RENDERING"`).
- **Failure injection method:** Executed real pipeline stages `00_studio_brief` through `07_voice_plan` + 6 WAV `takes` + `episode`, then injected a mid-render `RuntimeError("Simulated SIGKILL / power loss mid-FFmpeg render")` leaving `.tmp_partial_render/partial_frame_001.tmp`, `assets/.scene_01_plate.png.tmp.999999`, an orphaned dead-PID `job.lock` (`pid = 99999999`), queue `status = "RENDERING"`, and `stage_checkpoints` `render = "RUNNING"`. *(Note: During drill development, a bug was caught and fixed in `production/water/pipeline.py:2309` where `_fail()` cleared `self.status["current_stage"]` before `ProductionError(stage, ...)` read it; `failed_stage` is now captured prior to `_fail()` so `exc.stage == "render"` matches `status.json`.)*
- **Expected behavior:** Pipeline fails closed at stage `"render"` without writing a partial `film.mp4`, records `status.json = "FAILED"` and `error.json`, and preserves all 7 completed upstream stage JSON artifacts (`00`..`07`) and 6 WAV takes intact.
- **Actual behavior:** `ProductionError` raised with `stage = "render"`; `status.json` recorded `"FAILED"`; `film.mp4` absent; all 7 upstream JSON artifacts and 6 WAV takes preserved with verified SHA-256 checkpoints in `CheckpointStore`.
- **Recovery procedure:** Fail-closed render exception barrier prevented partial MP4 delivery and preserved upstream stage checkpoints for Scenario 7 idempotent resume.
- **Recovery duration:** `12,858.86 ms` (includes full execution of stages `00..07`, 6-take FFprobe validation, hero reference image export, and crash capture).
- **Integrity checks:** `failed_stage = "render"`, `partial_mp4_absent = True`, `upstream_artifacts_preserved = 7`, `stale_lock_present = True`.
- **Evidence and final verdict:** `task-9091` JSON telemetry (`scenario_number: 6`) — **PASS**.

---

### Scenario 7 — Checkpoint/Job Recovery and Duplicate-Output Prevention
- **Initial state:** Crashed job `20261127T131000Z_m5-interrupted-render-job` in `FAILED` state with orphaned `job.lock` (`pid = 99999999`), `RUNNING` render checkpoint, `RENDERING` queue item, and `.tmp` scratch files.
- **Failure injection method:** Resumed the crashed job from Scenario 6, then immediately attempted a duplicate `pipeline.run(..., resume=True)` against the newly `VERIFIED` job to test overwrite protection.
- **Expected behavior:** `CheckpointStore.recover_interrupted_running_stages()` and `ProductionOrchestrator.recover_after_restart()` transition interrupted records to `RECOVERABLE` (`last_valid_stage = "takes"`); `cleanup_temp_artifacts()` purges `.tmp` scratch files; `JobExecutionLock` reclaims the dead-PID lock; `ScreeningRoomPipeline.run(..., resume=True)` reuses all 7 upstream artifacts without recomputation (identical `mtime_ns` and `SHA-256`) and completes `VERIFIED`; second `resume=True` call raises `ProductionError(error_type="VerifiedArtifactProtected")`.
- **Actual behavior:** `1` running checkpoint and `1` queue item recovered cleanly; `.tmp` scratch files removed; dead-PID `job.lock` reclaimed and released on completion; `7/7` upstream stage files had identical `mtime_ns` and `SHA-256` after resume; job reached `status = "VERIFIED"`; duplicate resume attempt raised `ProductionError` with `error_type = "VerifiedArtifactProtected"`.
- **Recovery procedure:** `CheckpointStore.recover_interrupted_running_stages()` -> `verify_checkpoint_integrity()` -> `ProductionOrchestrator.recover_after_restart()` -> `cleanup_temp_artifacts()` -> `ScreeningRoomPipeline.run(resume=True)`.
- **Recovery duration:** `14,188.43 ms` (`14.19s`, including 75-second H.264/AAC FFmpeg test master encode and QA gates).
- **Integrity checks:** `checkpoints_recovered = 1`, `upstream_stages_reused_unchanged = True`, `final_status = "VERIFIED"`, `duplicate_overwrite_blocked = "VerifiedArtifactProtected"`.
- **Evidence and final verdict:** `task-9091` JSON telemetry (`scenario_number: 7`) — **PASS**.

---

### Scenario 8 — Full Post-Recovery Integrity Verification
- **Initial state:** Post-recovery isolated studio environment containing both `20261127T130000Z_m5-seeded-verified-episode` and `20261127T131000Z_m5-interrupted-render-job`.
- **Failure injection method:** Comprehensive post-drill audit across SQLite ledger, foreign keys, checkpoints, asset manifests, MP4 SHA-256 digests, locks, temp files, and operational database parity.
- **Expected behavior:** `PRAGMA integrity_check == 'ok'`, `foreign_key_check == []`, `schema_version == 6`, `2/2` `COMPLETED` jobs, `0` duplicate jobs, `0` orphaned rows, `0` stuck `RUNNING` checkpoints, `2/2` jobs passing `film_sha256` & `validate_asset_manifest()` with `0` leftover `.tmp` or `job.lock` files, and operational `database/terramind.db` untouched.
- **Actual behavior:** All checks passed: `sqlite_integrity_check = "ok"`, `foreign_key_violations = 0`, `schema_version = 6`, `completed_jobs = 2`, `duplicate_jobs = 0`, `orphan_records = 0`, `stale_running_checkpoints = 0`; both job directories passed `film_sha256` report parity and `asset_manifest` verification with `0` leftover `.tmp` files or locks; operational `database/terramind.db` SHA-256 remained `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328`.
- **Recovery procedure:** Read-only SQLite `PRAGMA` & relational join sweep + per-job filesystem/hash/manifest verification + operational DB SHA-256 parity check.
- **Recovery duration:** **`9.22 ms`**.
- **Integrity checks:** All 9 post-recovery ledger, filesystem, and operational isolation assertions `True`.
- **Evidence and final verdict:** `task-9091` JSON telemetry (`scenario_number: 8`) — **PASS**.
