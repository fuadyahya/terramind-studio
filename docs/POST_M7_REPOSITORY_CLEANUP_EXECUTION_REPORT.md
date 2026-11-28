# TerraMind Studio — Post-M7 Repository Cleanup Execution Report

**Execution Date:** 2026-11-28  
**Authoritative Repository:** `/home/fuadyahya/terramind-phase1`  
**Active Git Branch:** `phase3-qa-stress-release`  
**Verified HEAD Commit:** `1252e5576d4c9b6c7ec6e3443c9135f5d4a4fc18`  
**Authorization Scope:** Owner-approved `C-01` through `C-04` + conditionally approved `C-05` (via SQLite safety gate).  
**Execution Outcome:** **COMPLETE & VERIFIED (`0` failures, `9,746,468,563 bytes` / `9,294.96 MiB` / `9.75 GB` reclaimed, `0` Git-tracked files modified, `0` database bytes altered).**

---

## 1. Pre-Cleanup Backup & Baseline Evidence (`Section 2`)

Prior to deleting any file, repository quiescence, Git baseline parity, database checksums, and an external timestamped recovery snapshot were created and verified outside the repository:

- **External Recovery Snapshot Directory (`0700`):**  
  `/home/fuadyahya/terramind_recovery/pre_cleanup_snapshot_20261128T024931Z/`
- **Preserved Snapshot Contents & Verified SHA-256 Digests (`SHA256SUMS.txt`):**

| Artifact | Path | Size (Bytes) | Verified SHA-256 | Integrity Check |
| :--- | :--- | ---: | :--- | :--- |
| **Operational SQLite DB (Source & Copy)** | `database/terramind.db` | `1,196,032` | `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` | `PRAGMA integrity_check = ok`, `0` FK errors |
| **Phase 3 Baseline DB Backup (Source & Copy)** | `database/backups/terramind_phase3_baseline_20261127T053829Z.db` | `1,196,032` | `cc58506fba8902281e63e41e8ac9357fae34032e2655afe43505416835d55cff` | `PRAGMA integrity_check = ok`, `0` FK errors |
| **Pre-Mandate DB Backup (Source & Copy)** | `database/backups/terramind_pre_mandate_20261124T032342Z.db` | `593,920` | `ae20c2e4ecf4a2a798cece08850437049239bdfe354f9388373ca86e1e5128ac` | `PRAGMA integrity_check = ok`, `0` FK errors |
| **Legacy Delivery DB (Source & Copy)** | `delivery/terramind.db` | `368,640` | `e6336b892fff65acf8c303661cdbca1aa728718daeee3934ca1492cbffafb780` | `PRAGMA integrity_check = ok`, `0` FK errors |
| **Existing M7 Release-Candidate Bundle** | `/home/fuadyahya/terramind_recovery/terramind-phase3-m7-release-candidate.bundle` | `2,812,280` | `7fa734f60af2caf099e7422d3b206ff5a93ed5c190dfe0b3ebdce45c9359350a` | `git bundle verify == 0` (`34` refs) |
| **Fresh Pre-Cleanup Git Bundle** | `.../terramind-pre-cleanup-20261128T024931Z.bundle` | `2,812,280` | `753136cd7afb7f6260436719d3406c362f916134bdb67c1a659fb9a656f96c57` | `git bundle verify == 0` (`34` refs) |
| **Critical Repository State Archive** | `.../terramind-critical-state-20261128T024931Z.tar` | `1,259,520,000` *(6,132 entries)* | `b56a8fcfdf49b2a068861e6e840bb20b3af8bdfab504c631f4dbe394f9efc6f6` | `tar -tf` verified (`6,132` entries; all non-`.venv`, non-cache files) |
| **Vault Key & `.env` Credentials** | `.../database/.terramind_vault.key` & `.../.env` | `64` / `218` | Preserved with `0600` permissions inside `0700` snapshot directory | Verified present |

---

## 2. Pre-Deletion Path Validation & Manifest (`Section 3`)

Every candidate path from `docs/POST_M7_REPOSITORY_CLEANUP_AUDIT.md` was programmatically validated prior to deletion (archived at `/home/fuadyahya/terramind_recovery/pre_cleanup_snapshot_20261128T024931Z/pre_deletion_manifest.json`):

- **Symlink Escape Check:** `0` symlinks on any target or descendant entry; `Path.resolve()` confirmed strictly inside `/home/fuadyahya/terramind-phase1/` for all `54` targets (`813` files).
- **Active Process Scan (`/proc/[0-9]*/fd` & `/proc/[0-9]*/maps`):** `0` open file descriptors or memory maps referencing any target or SQLite file.
- **Git Tracking Check (`git ls-files`):** `0` Git-tracked files inside any deletion target.
- **SQLite Foreign-Path Scan:** Scanned all `32` tables in `database/terramind.db`; `0` rows reference any path inside `C-01`–`C-05`.
- **Protected Child Check:** Confirmed zero `film.mp4`, `takes/`, `assets/`, `review_pack/`, `technical_qa.json`, `creative_qa.json`, `semantic_qa.json`, `audio_mix_report.json`, `phase3_stress_summary.json`, `phase3_e2e_summary.json`, `.db` (operational/backup), `.env`, or `.key` files inside `C-01`, `C-03`, `C-04`, or `C-05` (`C-02` contained only ephemeral M3 stress-harness scratch artifacts).

### Validated Pre-Deletion Manifest (`50` Directories + `4` Sidecar Files = `813` Files, `9,746,468,563 Bytes`)

#### `C-01` — `38` Audited `render_cache/` Directories Outside `stress/` (`353` `.mkv` files, `9,030,965,863 B`)

| # | Exact Validated Relative Path | Files | Exact Bytes |
| ---: | :--- | ---: | ---: |
| 1 | `delivery/jobs/20261122T005053Z_why-is-space-silent/render_cache` | `6` | `273,815,005` |
| 2 | `delivery/jobs/20261122T023216Z_how-did-ancient-rome-build-its-roads/render_cache` | `6` | `197,377,731` |
| 3 | `delivery/jobs/20261122T023216Z_how-did-ancient-rome-build-its-roads_v3/render_cache` | `6` | `132,957,896` |
| 4 | `delivery/jobs/20261122T031900Z_why-do-batteries-degrade/render_cache` | `6` | `229,007,964` |
| 5 | `delivery/jobs/20261122T031900Z_why-do-batteries-degrade_v3/render_cache` | `6` | `133,209,483` |
| 6 | `delivery/jobs/20261122T034548Z_why-do-we-experience-d-j-vu/render_cache` | `6` | `250,408,125` |
| 7 | `delivery/jobs/20261122T034548Z_why-do-we-experience-d-j-vu_v3/render_cache` | `6` | `164,825,959` |
| 8 | `delivery/jobs/20261122T041431Z_why-does-the-aurora-appear/render_cache` | `6` | `264,149,148` |
| 9 | `delivery/jobs/20261122T051511Z_why-is-the-sky-blue/render_cache` | `13` | `507,897,099` |
| 10 | `delivery/jobs/20261122T051511Z_why-is-the-sky-blue_v3/render_cache` | `6` | `171,381,315` |
| 11 | `delivery/jobs/20261122T063805Z_how-does-a-mirage-form/render_cache` | `34` | `1,155,378,154` |
| 12 | `delivery/jobs/20261122T063805Z_how-does-a-mirage-form_v3/render_cache` | `6` | `140,228,842` |
| 13 | `delivery/jobs/20261122T080237Z_why-do-we-dream_v3/render_cache` | `6` | `158,805,655` |
| 14 | `delivery/jobs/20261122T103959Z_why-fossil-energy-cannot-renew_v4/render_cache` | `6` | `147,230,447` |
| 15 | `delivery/jobs/20261122T171443Z_how-do-semiconductors-control-electricity/render_cache` | `6` | `152,548,271` |
| 16 | `delivery/jobs/20261122T171443Z_how-do-semiconductors-control-electricity_v4/render_cache` | `6` | `138,319,871` |
| 17 | `delivery/jobs/20261122T190018Z_how-do-earthquakes-actually-happen/render_cache` | `6` | `150,138,477` |
| 18 | `delivery/jobs/20261122T195000Z_how-did-ancient-rome-build-its-roads_v5/render_cache` | `6` | `139,891,834` |
| 19 | `delivery/jobs/20261122T195236Z_how-does-a-semiconductor-control-electricity/render_cache` | `6` | `117,803,253` |
| 20 | `delivery/jobs/20261123T025636Z_why-do-volcanoes-erupt/render_cache` | `6` | `124,629,817` |
| 21 | `delivery/jobs/20261123T040635Z_why-do-desert-mirages-look-like-shimmering-pools-of-water/render_cache` | `6` | `90,513,367` |
| 22 | `delivery/jobs/20261123T092635Z_why-does-ice-float-when-almost-every-other/render_cache` | `6` | `90,562,803` |
| 23 | `delivery/jobs/20261125T164344Z_why-does-time-seem-to-speed-up-as-you-get-older/render_cache` | `27` | `473,711,950` |
| 24 | `delivery/jobs/20261126T012249Z_how-do-ocean-currents-control-global-weather/render_cache` | `12` | `271,006,702` |
| 25 | `delivery/jobs/20261126T012249Z_how-do-ocean-currents-control-global-weather_repaired/render_cache` | `11` | `260,442,357` |
| 26 | `delivery/jobs/20261126T050307Z_how-do-noise-canceling-headphones-turn-sound-into-silence/render_cache` | `12` | `260,590,533` |
| 27 | `delivery/jobs/20261126T050307Z_how-do-noise-canceling-headphones-turn-sound-into-silence_repaired/render_cache` | `11` | `238,499,880` |
| 28 | `delivery/phase2_validation/jobs/20261127T001412Z_how-do-ocean-currents-control-global-weather/render_cache` | `11` | `347,283,175` |
| 29 | `delivery/phase2_validation/jobs/20261127T005316Z_the-watchmaker-s-letter-a-forgotten-parcel-reaches-harbor-40/render_cache` | `6` | `98,668,747` |
| 30 | `delivery/phase2_validation/jobs/20261127T010749Z_why-did-roman-concrete-last-2-000-years/render_cache` | `6` | `105,619,502` |
| 31 | `delivery/phase2_validation/jobs/20261127T045339Z_the-watchmaker-s-letter-a-forgotten-parcel-reaches-harbor-40/render_cache` | `17` | `278,042,024` |
| 32 | `delivery/phase3_m7_validation/jobs/20261127T222847Z_how-does-working-memory-filter-distractions-in-the-human-bra/render_cache` | `6` | `111,768,348` |
| 33 | `delivery/phase3_m7_validation/jobs/20261127T223532Z_how-do-ice-crystals-in-high-clouds-create-solar-halos/render_cache` | `6` | `141,708,731` |
| 34 | `delivery/phase3_validation/jobs/20261127T072826Z_how-did-ancient-roman-aqueducts-move-water-without-pumps/render_cache` | `6` | `116,793,770` |
| 35 | `delivery/phase3_validation/jobs/20261127T073550Z_the-lighthouse-keeper-s-lantern-a-coastal-folklore-of-storm-/render_cache` | `6` | `104,893,302` |
| 36 | `delivery/phase3_validation/jobs/20261127T074347Z_how-do-satellites-stay-in-orbit-without-falling/render_cache` | `36` | `893,707,674` |
| 37 | `delivery/phase3_validation/jobs/20261127T081855Z_how-do-ocean-currents-regulate-earth-s-climate/render_cache` | `8` | `212,118,216` |
| 38 | `jobs/suspension_bridges_v2_accepted/render_cache` | `5` | `185,030,436` |
| **Subtotal (`C-01`)** | **`38` directories** | **`353`** | **`9,030,965,863`** |

#### `C-02` through `C-05` — Validated Scratch, Bytecode, Pytest, and Backup Sidecar Targets (`460` files, `715,502,700 B`)

| Category | Exact Validated Relative Path | Kind | Files | Exact Bytes |
| :--- | :--- | :--- | ---: | ---: |
| **C-02** | `delivery/phase3_validation/stress` *(23 nested dirs incl. 4 stress `render_cache/`)* | dir | `226` | `710,967,460` |
| **C-03** | `agents/__pycache__` | dir | `15` | `179,583` |
| **C-03** | `core/__pycache__` | dir | `31` | `513,066` |
| **C-03** | `database/__pycache__` | dir | `3` | `63,424` |
| **C-03** | `integrations/__pycache__` | dir | `10` | `147,239` |
| **C-03** | `production/water/__pycache__` | dir | `22` | `975,362` |
| **C-03** | `production/water/semantic/__pycache__` | dir | `16` | `218,862` |
| **C-03** | `publishing/__pycache__` | dir | `8` | `58,611` |
| **C-03** | `publishing/connectors/__pycache__` | dir | `6` | `49,500` |
| **C-03** | `scripts/__pycache__` | dir | `11` | `211,482` |
| **C-03** | `tests/__pycache__` | dir | `103` | `1,892,467` |
| **C-04** | `.pytest_cache` | dir | `5` | `160,108` |
| **C-05** | `database/backups/terramind_phase3_baseline_20261127T053829Z.db-shm` | file | `1` | `32,768` |
| **C-05** | `database/backups/terramind_phase3_baseline_20261127T053829Z.db-wal` | file | `1` | `0` |
| **C-05** | `database/backups/terramind_pre_mandate_20261124T032342Z.db-shm` | file | `1` | `32,768` |
| **C-05** | `database/backups/terramind_pre_mandate_20261124T032342Z.db-wal` | file | `1` | `0` |

---

## 3. Deletion Execution Results (`Section 4`)

- **`C-01` through `C-04` Execution:** All `50` directories (`809` files, `9,746,403,027 bytes` / `9,294.90 MiB`) were removed individually by exact validated path (`shutil.rmtree` without wildcards).
- **Sibling Preservation Verification:** Pre- and post-deletion non-cache file counts and byte totals matched **100% (`0` byte delta)** across all `38` `C-01` parent job directories (`film.mp4`, `takes/`, `assets/`, `review_pack/`, `technical_qa.json`, `creative_qa.json`, `semantic_qa.json`, `audio_mix_report.json`, `qa.json`) and in `delivery/phase3_validation/` (`phase3_stress_summary.json` and `phase3_e2e_summary.json` preserved).

---

## 4. `C-05` SQLite Safety Gate Decision (`Section 5`)

- **Decision:** **EXECUTED SAFELY VIA SQLITE NATIVE CHECKPOINT & CLEAN CONNECTION CLOSE (`0` raw OS `unlink`/`rm` calls).**
- **Safety Gate Findings:**
  1. Confirmed zero Screening Room, worker, or background processes had open file descriptors or memory maps to any `.db`, `.db-shm`, or `.db-wal` file.
  2. Binary header inspection confirmed both backup `.db` snapshots (`terramind_phase3_baseline_20261127T053829Z.db` and `terramind_pre_mandate_20261124T032342Z.db`) use `journal_mode = WAL` (`write_version = 2`, `read_version = 2`), with `0`-byte `.db-wal` files and `32,768`-byte `.db-shm` files (`40` non-zero WAL-index header bytes left behind by earlier read-only `?mode=ro` inspections lacking `&immutable=1`).
  3. Tested first on an isolated temporary copy (`/tmp`), then executed via SQLite's supported engine procedure: opened each backup via `sqlite3`, verified `PRAGMA wal_checkpoint(PASSIVE) == [(0, 0, 0)]` (`0` busy, `0` log frames, `0` uncheckpointed frames), verified `PRAGMA integrity_check == [('ok',)]` and `PRAGMA foreign_key_check == []`, and invoked clean `sqlite3_close()`.
  4. SQLite itself unlinked all `4` `-shm`/`.db-wal` sidecars on clean close while keeping both `.db` backup files **100% bit-for-bit identical** to their pre-cleanup SHA-256 checksums (`cc58506fba8902281e63e41e8ac9357fae34032e2655afe43505416835d55cff` and `ae20c2e4ecf4a2a798cece08850437049239bdfe354f9388373ca86e1e5128ac`) with original `mtime` metadata preserved.
  5. *Post-Regression Note:* During the full regression suite, `tests/test_phase3_m5_security_and_recovery.py` opened `terramind_phase3_baseline_20261127T053829Z.db` read-only without `&immutable=1`, recreating its `0`-byte `.db-wal` and `32 KiB` `.db-shm`. The same SQLite native clean-close procedure was re-run afterward, leaving `database/backups/` completely free of sidecars while preserving the exact `cc58506fba…` SHA-256.

---

## 5. Disk-Space Recovery Summary

| Metric | Pre-Cleanup *(with Audit Report)* | Reclaimed (`C-01`–`C-05`) | Post-Cleanup *(incl. 26 test `.log` files = `18.5 KiB`)* |
| :--- | ---: | ---: | ---: |
| **Directories** | `3,410` | `-75` *(50 target roots + 25 nested subdirs)* | `3,335` |
| **Regular Files** | `34,998` | `-813` *(+25 test `.log` files during regression)* | `34,210` |
| **Symlinks** | `4` | `0` | `4` *(inside `.venv/bin`)* |
| **Total Bytes** | `12,341,449,370 B` | **`-9,746,468,563 B`** | **`2,594,999,743 B`** |
| **Total MiB / GB** | `11,769.72 MiB` (`12.34 GB`) | **`-9,294.96 MiB` (`-9.75 GB` / `78.97%`)** | **`2,474.78 MiB` (`2.59 GB`)** |

*(Of the remaining `2,474.78 MiB`, `.venv/` accounts for `1,257.81 MiB` and all preserved production media, takes, plates, SQLite databases, backups, source code, docs, and `.git/` account for `1,216.97 MiB`.)*

---

## 6. Post-Cleanup Regression & Operational Verification (`Section 6`)

All `11` mandatory post-cleanup verification gates were executed and passed:

| # | Verification Gate | Command / Procedure | Measured Result | Status |
| ---: | :--- | :--- | :--- | :--- |
| **6.1** | **Complete Repository Regression Suite** | `pytest tests/ -ra -W default` *(isolated temp DBs)* | **`1,498 passed, 0 failed, 17 skipped, 12 warnings` in `926.99s` (`15m 27s`), `exit code 0`** | **PASS** |
| **6.2** | **Opt-In FFmpeg Render Tests** | `TERRAMIND_RENDER_TESTS=1 pytest tests/test_water_renderer_dynamic.py tests/test_screening_room_pipeline.py tests/test_creative_qa.py tests/test_manual_script_mode.py -ra -W default` | **`119 passed, 0 failed, 0 skipped, 1 warning` in `1,377.13s` (`22m 57s`), `exit code 0`** | **PASS** |
| **6.3** | **Environment & Toolchain Doctor** | `.venv/bin/python studio.py doctor` *(with `.venv/bin` on `PATH` & `.env` loaded)* | **`All production requirements met`** (`Python 3.10.12`, `terramind.db`, `ffmpeg`, `ffprobe`, `ollama`, `gemini`, `pocket-tts`), `exit code 0` | **PASS** |
| **6.4** | **Safe Database Init / Schema Check** | Immutable RO check on `database/terramind.db` + clean `DatabaseManager` `v1`→`v6` init on isolated temp DB + `init_database.py --check-only` | Operational DB `schema=v6 == required v6`, `32` user tables; isolated init `v1`–`v6` applied cleanly (`integrity_check=ok`, `0` FK errors) | **PASS** |
| **6.5** | **Screening Room Loopback Startup** | `.venv/bin/python -m production.water.site --host 127.0.0.1 --port 18089` | Bound strictly to `127.0.0.1:18089`, clean startup & SIGTERM shutdown | **PASS** |
| **6.6** | **Live System Health Endpoint** | `GET http://127.0.0.1:18089/api/studio/system-health` | **`HTTP 200`**, `status: "HEALTHY"`, `resource_pressure: "NORMAL"`, `disk_free_gb: 910.56`, `max_active_renders: 1` | **PASS** |
| **6.7** | **SQLite Integrity & Foreign Keys** | `PRAGMA integrity_check` & `PRAGMA foreign_key_check` on operational & backup DBs | `integrity_check = ok`, `foreign_key_check = []` (`0` violations) across all `.db` files | **PASS** |
| **6.8** | **Six Content Pillars Operational** | Screening Room `/` HTML + `RADAR_CATEGORIES` (`6`) + `STORY_SUBTYPES` (`7`) + `SemanticAssetRegistry` (`24`) + `ffprobe` & SHA-256 on all `6` validated pillar `film.mp4` masters | All `6` pillars (`science`, `history`, `space`, `psychology`, `phenomena`, `story`) discoverable; all `6` `h264 720x1280@24/1` masters match `technical_qa.json` SHA-256 | **PASS** |
| **6.9** | **Golden Reference Reproducibility** | SHA-256 of `/home/fuadyahya/terramind_recovery/v21_original/rebuild_B/selected/V2.1-Follow-the-Bolt.mp4` | `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11` *(exact match)* | **PASS** |
| **6.10** | **Offline Git Bundle Integrity** | `git bundle verify` on M7 release-candidate bundle & pre-cleanup snapshot bundle | Both verified `is okay` (`34` refs, complete history through `1252e557…`) | **PASS** |
| **6.11** | **Protected Baseline Branches** | `git rev-parse` on `multi-provider-resilience`, `phase2-creative-engine`, `phase3-qa-stress-release`, `HEAD` | `multi-provider-resilience = 7a377664a971c5fe14c3e069a2edb50a59207d4c`; `phase2-creative-engine = 2a890fc1ec51544153514f168da7e141c88a262e`; `HEAD = 1252e5576d4c9b6c7ec6e3443c9135f5d4a4fc18` | **PASS** |

---

## 7. Failures, Skipped Operations & Remaining Technical Debt

- **Skipped Deletions (`C-01`–`C-05`):** **None (`0` skipped).** Every authorized candidate in `C-01`–`C-04` and conditionally authorized `C-05` passed all pre-deletion and SQLite safety gates and was cleanly removed.
- **Test Failures:** **None (`0` failed across `1,498` full-suite tests and `119` FFmpeg render tests).**
  - In the default suite (`6.1`), `17` tests were skipped as designed: `9` `TERRAMIND_RENDER_TESTS=1` tests (all `9` were executed and passed in gate `6.2`) and `8` optional Node.js syntax checks (`node` CLI is not installed on this host; browser UI behavior was already host-verified in Chromium during M6).
- **Remaining Non-Blocking Technical Debt (Preserved Unchanged Per Authorization Scope):**
  1. **Unindexed Historical Job Folders (`C-06` — `95.89 MiB`):** `11` historical Nov 22–26 `FAILED`/`_repaired` folders and `6` audit-linked `_v3`/`_v4`/`_v5` folders in `delivery/jobs/` have no row in `production_jobs`, causing `scripts/sync_jobs_ledger.py --check` to report `29` ledger-mirror mismatches against the `12` operational `production_jobs` rows. Preserved untouched per owner scope (`NOT AUTHORIZED: Any OPTIONAL or DUPLICATE deletion` or database mutation).
  2. **Historical Phase 2 Validation Media (`C-07` — `201.88 MiB`) & Stale `delivery/terramind.db` (`C-08` — `0.35 MiB`):** Preserved intact on disk.
  3. **Unique Pre-Commit Source Backup (`.backup_mandate_src_20261124T032342Z/`, `C-10` — `0.57 MiB`):** Preserved intact on disk AND backed up inside `/home/fuadyahya/terramind_recovery/pre_cleanup_snapshot_20261128T024931Z/terramind-critical-state-20261128T024931Z.tar`.
  4. **Read-Only Backup URI in M5 Test:** `tests/test_phase3_m5_security_and_recovery.py` opens the WAL-mode baseline backup with `?mode=ro` rather than `?mode=ro&immutable=1`, which causes SQLite to recreate inactive `.db-shm`/`.db-wal` sidecars whenever that test runs unless subsequently closed via a normal SQLite connection.

---

## 8. Final Integrity & Git Status (`Section 7`)

- **Git Branch:** `phase3-qa-stress-release`
- **Git `HEAD` SHA:** `1252e5576d4c9b6c7ec6e3443c9135f5d4a4fc18` *(unchanged; zero commits, tags, or merges created)*
- **Operational Database (`database/terramind.db`) SHA-256:** `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` *(bit-for-bit identical to pre-cleanup baseline)*
- **Git Working-Tree Status (`git status --short`):**
  ```text
  ?? docs/POST_M7_REPOSITORY_CLEANUP_AUDIT.md
  ?? docs/POST_M7_REPOSITORY_CLEANUP_EXECUTION_REPORT.md
  ```
  *(Zero tracked files modified, staged, or deleted; all `813` removed cache/scratch/sidecar files were untracked/gitignored artifacts. Both post-M7 reports remain untracked awaiting owner review prior to any commit.)*
