# TerraMind Studio — Post-M7 Repository Cleanup Audit

**Audit Date:** 2026-11-28  
**Authoritative Repository:** `/home/fuadyahya/terramind-phase1`  
**Audited Branch:** `phase3-qa-stress-release`  
**Verified HEAD Commit:** `1252e5576d4c9b6c7ec6e3443c9135f5d4a4fc18`  
**Audit Mode:** Strictly read-only & non-destructive (`0` files deleted, moved, renamed, or modified; `0` Git commits created).

> **Execution Hold:** Nothing has been deleted or moved during this audit. Cleanup execution is strictly blocked until the repository owner explicitly reviews and approves the proposed deletion list in Section 6.

---

## 1. Executive Summary

A full filesystem, AST-import, configuration, shell-script, test-fixture, documentation, asset-registry, and SQLite foreign-reference audit was conducted across `/home/fuadyahya/terramind-phase1` (`3,410` directories, `34,997` regular files, `4` symlinks, **`12,341,416,416 bytes` / `11,769.69 MiB` / `12.34 GB`**).

### Key Findings
1. **78.97% of Total Disk Usage Is Purely Ephemeral Cache & Scratch (`9.75 GB` Proven `REMOVABLE`):**
   - **`42` `render_cache/` directories** (`377` intermediate per-scene FFmpeg segment files created by `production/water/render.py:3584` during encoding) consume **`9,612,491,841 bytes` (`9,167.19 MiB` / `9.61 GB` — `77.89%` of the entire repository)**. Once `film.mp4` is encoded, no runtime route, QA gate, SQLite table, publisher, or test ever reads `render_cache/` files on disk, and `render.py` automatically recreates `render_cache/` if an episode is ever re-rendered.
   - Combined with M3's transient stress-scratch tree `delivery/phase3_validation/stress/` (`129.44 MB` non-cache + `581.53 MB` `render_cache` = `710.97 MB`), `10` `__pycache__/` directories (`4.31 MB`), `.pytest_cache/` (`0.16 MB`), and `4` zero-frame `.db-shm`/`.db-wal` read-sidecars on static backups (`0.07 MB`), **`9,746,468,563 bytes` (`9,294.96 MiB` / `9.75 GB`, `813` files) are proven `REMOVABLE` with zero impact on production media, databases, checkpoints, tests, recovery, or Git state**—shrinking the workspace from **`12.34 GB` to `2.59 GB`** (of which `1.26 GB` is `.venv`).
2. **Four High-Risk Deletion Traps Identified & Protected:**
   - **Trap 1 — `.backup_mandate_src_20261124T032342Z/` (`15` files, `0.57 MiB`):** `git hash-object` verification against all `.git` objects proved **`0 of 15` files exist in Git history** (they capture an uncommitted pre-mandate snapshot from `2026-11-24T03:23:42Z` paired with `terramind_pre_mandate_20261124T032342Z.db`). Classified **`OPTIONAL` (Preserve / External Archive Only — DO NOT Delete)**.
   - **Trap 2 — `jobs/suspension_bridges_v2_accepted/` (`91` files, `239.46 MiB` including `176.46 MiB` `render_cache`):** Directly referenced by `11` `stage_checkpoints.output_artifact_path` records inside operational `database/terramind.db`. Its artifacts (`63.00 MiB`) are **`REQUIRED`**; only its `render_cache/` (`176.46 MiB`) is `REMOVABLE`.
   - **Trap 3 — Six `_v3`/`_v4`/`_v5` Job Directories in `delivery/jobs/`:** Although absent from `production_jobs`, relational scanning of `database/terramind.db` proved they ARE referenced in `monetization_audits` and `scene_composition_audits`. Their job folders (minus `render_cache/`) are **`REQUIRED`** to prevent audit-trail orphans.
   - **Trap 4 — Documentation & Tracked Probe Files Asserted by Tests:** `docs/REAL_PRODUCTION_RUNBOOK.md`, `docs/qa/artifact_contract.md`, `outputs/phase1_live_retrieval_probe.json`, `production/water/story.json`, and `production/water/take1.mp3`–`take5.mp3` are directly asserted by unit tests or tracked in Git (`REQUIRED`).

---

## 2. Baseline Integrity Verification (`Task A`)

| Baseline Check | Measured Value | Status |
|---|---|---|
| **Active Git Branch** | `phase3-qa-stress-release` | **VERIFIED** |
| **HEAD Commit SHA** | `1252e5576d4c9b6c7ec6e3443c9135f5d4a4fc18` | **EXACT MATCH** |
| **Pre-Report Git Working Tree** | Clean (`0` modified, `0` staged, `0` unignored untracked files; only this report added untracked in Task F) | **VERIFIED** |
| **Git-Tracked Files (`git ls-files`)** | `365` files | **VERIFIED** |
| **Git-Ignored Untracked Files** | `33,681` files (primarily `.venv`: `29,009`, `delivery`: `3,027`, `logs`: `695`, `.agents`: `597`) | **VERIFIED** |
| **Total Repository Footprint** | `3,410` directories · `34,997` regular files · `4` symlinks · **`12,341,416,416 B` (`11,769.69 MiB` / `12.34 GB`)** | **RECORDED** |
| **Operational SQLite DB (`database/terramind.db`)** | `1,196,032 B` · SHA-256 `3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` (`integrity_check=ok`, `0` FK errors) | **BIT-FOR-BIT UNCHANGED** |
| **M7 Release-Candidate Recovery Bundle** | `/home/fuadyahya/terramind_recovery/terramind-phase3-m7-release-candidate.bundle` (`2,812,280 B`, SHA-256 `7fa734f60af2caf099e7422d3b206ff5a93ed5c190dfe0b3ebdce45c9359350a`, `git bundle verify == 0` at `1252e557…`) | **VERIFIED OK** |

---

## 3. Complete Directory & Top-Level File Inventory (`Task B`)

### 3.1 Top-Level Repository Inventory (`33` Entries: `19` Directories, `14` Files)

| Path | Kind | Size | Files (`Tracked`) | Latest Modified (UTC) | Purpose | Used by Prod | Used by Tests | Required for Recovery / Repro |
|---|---|---:|---:|---|---|---|---|---|
| `.agents/` | dir | `4.55 MiB` (`4,770,385 B`) | `597` (`0`) | `2026-11-22T16:48:51Z` | Local AI assistant skill packs (`gsap`, `auto-editor`, `hyperframes`, `figma`) | No | No | No (`OPTIONAL`) |
| `.backup_mandate_src_20261124T032342Z/` | dir | `0.57 MiB` (`595,728 B`) | `15` (`0`) | `2026-11-23T17:24:01Z` | Pre-commit source snapshot prior to Nov 24 mandate (`0/15` blobs in `.git`) | No | No | **Yes — Historical Backup (`OPTIONAL` / Preserve)** |
| `.env` | file | `218 B` | `1` (`0`) | `2026-11-23T14:24:48Z` | Local `0600` API credentials (`GEMINI_API_KEY`, etc.) | **Yes** | Skipped in pytest | **Yes (`REQUIRED` — Never Commit/Delete)** |
| `.env.example` | file | `1,386 B` | `1` (`1`) | `2026-11-25T17:21:25Z` | Documented environment variable template | Docs/Bootstrap | Yes | **Yes (`REQUIRED`)** |
| `.git/` | dir | `6.25 MiB` (`6,554,041 B`) | `955` (`0`) | `2026-11-28T00:11:37Z` | Git object database, branches, tags & commit history | VCS | VCS | **Yes (`REQUIRED`)** |
| `.gitignore` | file | `1,242 B` | `1` (`1`) | `2026-11-26T09:58:34Z` | Secret, DB, media & virtualenv exclusion rules | Security | Yes | **Yes (`REQUIRED`)** |
| `.pytest_cache/` | dir | `0.15 MiB` (`160,108 B`) | `5` (`0`) | `2026-11-28T00:09:18Z` | Ephemeral pytest run cache | No | Auto-regenerated | No (`REMOVABLE`) |
| `.venv/` | dir | `1,257.81 MiB` (`1,318,913,515 B`) | `29,009` (`0`) + `3` symlinks | `2026-11-25T14:46:07Z` | Validated Python 3.10.12 + Flask + Pillow + CPU Torch + Pocket TTS 4.0.1 venv | **Yes** | **Yes** | **Yes (`REQUIRED` live runtime)** |
| `CHANGELOG.md` | file | `15,664 B` | `1` (`1`) | `2026-11-21T17:22:59Z` | Tracked project changelog | No | Packaging ref | **Yes (`REQUIRED` tracked)** |
| `MANIFEST.sha256` | file | `14,979 B` | `1` (`1`) | `2026-11-21T17:22:59Z` | v1.x package checksum manifest | Packaging | Packaging ref | **Yes (`REQUIRED` tracked)** |
| `PACKAGE_INFO.json` | file | `2,770 B` | `1` (`1`) | `2026-11-21T17:22:59Z` | Package metadata descriptor (`build_deployment_package.py`) | Packaging | Packaging ref | **Yes (`REQUIRED` tracked)** |
| `README.md` | file | `8,756 B` | `1` (`1`) | `2026-11-21T17:22:59Z` | Legacy v0.2 root README (tracked) | Docs | Packaging ref | **Yes (`REQUIRED` tracked)** |
| `TERRAMIND_ULTIMATE_PRODUCTION_READINESS_REPORT.md` | file | `13,172 B` | `1` (`1`) | `2026-11-25T14:20:11Z` | Historical Nov 25 readiness report (superseded by `docs/PHASE3_*`) | No | No | Tracked history (`DUPLICATE` — Keep in Git) |
| `agents/` | dir | `0.43 MiB` (`454,688 B`) | `30` (`15` + `15` `.pyc`) | `2026-11-27T23:18:20Z` | All 12 production AI agent classes | **Yes** | **Yes** | **Yes (`REQUIRED`; `__pycache__` `REMOVABLE`)** |
| `config/` | dir | `0.06 MiB` (`61,928 B`) | `6` (`6`) | `2026-11-27T00:09:05Z` | `settings.json`, `agent_team.json`, `pronunciation_dictionary.json`, golden & semantic manifests | **Yes** | **Yes** | **Yes (`REQUIRED`)** |
| `core/` | dir | `1.18 MiB` (`1,235,373 B`) | `62` (`31` + `31` `.pyc`) | `2026-11-27T23:18:20Z` | Orchestration, LLM failover, quota, approval integrity, checkpoints, audio & story engines | **Yes** | **Yes** | **Yes (`REQUIRED`; `__pycache__` `REMOVABLE`)** |
| `data/` | dir | `1,257 B` | `1` (`1`) | `2026-11-21T17:22:59Z` | `topic_backlog.json` seed topic reserve | **Yes** | **Yes** | **Yes (`REQUIRED`)** |
| `database/` | dir | `3.04 MiB` (`3,191,230 B`) | `14` (`3` tracked `.py`) | `2026-11-28T00:05:46Z` | `DatabaseManager`, operational `terramind.db`, and `database/backups/` | **Yes** | **Yes** (schema) | **Yes (`REQUIRED`; `.pyc` & backup `-shm`/`-wal` `REMOVABLE`)** |
| `delivery/` | dir | `10,244.92 MiB` (`10,742,576,815 B`) | `3,027` (`0`) | `2026-11-27T22:56:10Z` | Screening Room jobs, Phase 2/3 E2E masters, workbenches (`9.00 GiB` of this is `render_cache/`!) | **Yes** | M6/M7 E2E checks | **Media/Reports `REQUIRED`; `render_cache/` & `stress/` `REMOVABLE`** |
| `dist/` | dir | `1.57 MiB` (`1,645,376 B`) | `2` (`0`) | `2026-11-22T07:50:23Z` | `TerraMind-ScreeningRoom-v1.3.0.zip` + `.sha256` archive | No | No | No (`OPTIONAL` historical build) |
| `docs/` | dir | `0.67 MiB` (`700,952 B`) | `80` (`80`) | `2026-11-28T00:10:59Z` | Architecture specs, Phase 1–3 audit reports, operations & recovery runbooks | Docs | **Yes** (`2` docs tested) | **Yes (`REQUIRED`)** |
| `integrations/` | dir | `0.34 MiB` (`359,859 B`) | `23` (`13` + `10` `.pyc`) | `2026-11-27T23:18:20Z` | Scholarly search, full-text retriever, Pocket TTS `AudioEngine`, Openverse, Google workflows | **Yes** | **Yes** | **Yes (`REQUIRED`; `__pycache__` `REMOVABLE`)** |
| `jobs/` | dir | `239.46 MiB` (`251,094,911 B`) | `91` (`0`) | `2026-11-25T16:08:57Z` | `suspension_bridges_v2_accepted` (referenced in `database/terramind.db:stage_checkpoints`!) | DB-linked | No | **Artifacts `REQUIRED` (`63.00 MiB`); `render_cache/` (`176.46 MiB`) `REMOVABLE`** |
| `logs/` | dir | `0.49 MiB` (`513,021 B`) | `696` (`1`: `.gitkeep`) | `2026-11-28T00:08:17Z` | Per-job & test-run logs (`screening_*.log`) | **Yes** (log dir) | Writes logs | **`.gitkeep` `REQUIRED`; old `.log` files `OPTIONAL`** |
| `outputs/` | dir | `0.03 MiB` (`26,715 B`) | `2` (`1`: `.gitkeep`? Both tracked/probe) | `2026-11-21T17:38:01Z` | CLI `StudioDirector` output dir (`phase1_live_retrieval_probe.json`) | **Yes** (CLI) | **Yes** | **Yes (`REQUIRED`)** |
| `production/` | dir | `3.87 MiB` (`4,057,955 B`) | `92` (`54` + `38` `.pyc`) | `2026-11-27T23:23:27Z` | Water 4.0 renderer, LowPoly3D, Semantic engine, QA gates, Flask `site.py` & UI | **Yes** | **Yes** | **Yes (`REQUIRED`; `__pycache__` `REMOVABLE`)** |
| `publishing/` | dir | `0.25 MiB` (`259,355 B`) | `28` (`14` + `14` `.pyc`) | `2026-11-27T15:14:40Z` | `PublishingManager`, `CredentialVault` (`tmv1`/`tmv2`), 5 social connectors | **Yes** | **Yes** | **Yes (`REQUIRED`; `__pycache__` `REMOVABLE`)** |
| `pytest.ini` | file | `27 B` | `1` (`1`) | `2026-11-21T17:22:59Z` | Pytest discovery configuration (`testpaths = tests`) | No | **Yes** | **Yes (`REQUIRED`)** |
| `requirements-dev.txt` | file | `158 B` | `1` (`1`) | `2026-11-21T17:22:59Z` | Test dependency specification (`pytest>=8`, `pypdf>=4`) | No | **Yes** | **Yes (`REQUIRED` test repro)** |
| `requirements.txt` | file | `1,794 B` | `1` (`1`) | `2026-11-21T17:22:59Z` | Core runtime pinned dependencies (`Flask`, `pillow`, `pypdf`, `imageio-ffmpeg`) | **Yes** | **Yes** | **Yes (`REQUIRED`)** |
| `scripts/` | dir | `0.59 MiB` (`613,627 B`) | `33` (`22` + `11` `.pyc`) | `2026-11-27T22:28:45Z` | Bootstrap, DB init/sync, Screening Room start script, QA & E2E runners | **Yes** | **Yes** | **Yes (`REQUIRED`; `__pycache__` `REMOVABLE`)** |
| `skills-lock.json` | file | `10,742 B` | `1` (`0`) | `2026-11-22T16:48:51Z` | Lockfile paired with `.agents/skills` | No | No | No (`OPTIONAL`) |
| `studio.py` | file | `11,637 B` | `1` (`1`) | `2026-11-22T04:54:00Z` | CLI entrypoint (`doctor`, `run`, `produce`, `status`, `tts`) | **Yes** | **Yes** | **Yes (`REQUIRED`)** |
| `tests/` | dir | `3.38 MiB` (`3,547,032 B`) | `216` (`113` + `103` `.pyc`) | `2026-11-27T23:23:30Z` | `110` test modules + helpers (`1,515` tests) | No | **Yes** | **Yes (`REQUIRED`; `__pycache__` `REMOVABLE`)** |

### 3.2 Significant Nested Directories Inventory

| Nested Path | Size | Files (`Tracked`) | Purpose & Breakdown | Classification Summary |
|---|---:|---:|---|---|
| `delivery/jobs/` | `6,718.89 MiB` (`7,045,268,530 B`) | `1,760` (`0`) | `29` Screening Room job folders (`12` in `production_jobs`, `6` more in `monetization_audits`/`scene_composition_audits`, `11` unreferenced `FAILED`/`_repaired`). **`5,693.04 MiB` (`5,969,628,639 B`) is `render_cache/`!** | DB-linked job outputs `REQUIRED`; `27` `render_cache/` dirs (`5,693.04 MiB`) `REMOVABLE`; `11` unreferenced failed jobs (`95.89 MiB` non-cache) `DUPLICATE` |
| `delivery/phase3_validation/` | `2,176.59 MiB` (`2,282,316,577 B`) | `647` (`0`) | M4 validated `Science`, `History`, `Story`, `Space` masters + `phase3_e2e_summary.json` + `phase3_stress_summary.json` + transient `stress/` (`678.03 MiB`) + `4` job `render_cache/` dirs (`1,266.01 MiB`) | M4 jobs, contact sheets & JSON summaries (`232.55 MiB`) `REQUIRED`; `stress/` (`678.03 MiB`) + `4` job `render_cache/` dirs (`1,266.01 MiB`) `REMOVABLE` |
| `delivery/phase3_m7_validation/` | `356.01 MiB` (`373,301,525 B`) | `190` (`0`) | M7 validated `Psychology` & `Phenomena` live E2E masters, contact sheets, job folders (`114.28 MiB` non-cache) + `2` `render_cache/` dirs (`241.73 MiB`) | M7 jobs, masters & summary (`114.28 MiB`) `REQUIRED`; `2` `render_cache/` dirs (`241.73 MiB`) `REMOVABLE` |
| `delivery/phase2_validation/` | `993.06 MiB` (`1,041,299,365 B`) | `426` (`0`) | Historical Phase 2 E2E validation outputs (`201.88 MiB` non-cache + `4` `render_cache/` dirs = `791.18 MiB`) | `4` `render_cache/` dirs (`791.18 MiB`) `REMOVABLE`; remaining `201.88 MiB` `DUPLICATE` (archive/verify before removal) |
| `delivery/flow_assets/` | `5,892 B` | `1` (`0`) | Bound to `FlowAssetWorkbench` (`site.py:3248, 3469`) | **`REQUIRED`** |
| `delivery/research_dossiers/` | `14,739 B` | `1` (`0`) | Bound to `NotebookLMWorkbench` (`site.py:3249, 3499`) | **`REQUIRED`** |
| `delivery/colab_experiments/` | `1,547 B` | `1` (`0`) | Bound to `ColabWorkbench` (`site.py:3508`) | **`REQUIRED`** |
| `database/backups/` | `1.77 MiB` (`1,855,488 B`) | `6` (`0`) | `terramind_phase3_baseline_20261127T053829Z.db` (`1.14 MiB`) + `terramind_pre_mandate_20261124T032342Z.db` (`0.57 MiB`) + `4` `-shm`/`-wal` sidecars (`64 KiB`) | `.db` backups `REQUIRED`; `4` `0`-WAL `-shm`/`-wal` sidecars `REMOVABLE` |
| `production/water/` | `3.86 MiB` (`4,047,693 B`) | `90` (`52`) | Core renderer, semantic planner/QA (`production/water/semantic/`), UI assets (`production/water/static/`), and Water v1.0 fixture (`story.json`, `take1..5.mp3`) | **`REQUIRED`** (`__pycache__` `REMOVABLE`) |
| `production/blender/` | `10,262 B` | `2` (`2`) | Legacy v0.2 Blender preview script & README (tracked in Git) | **`OPTIONAL` (Preserve per Rule 5)** |
| `docs/{animation_upgrade,implementation,multi_provider_resilience,phase1_audit,phase3_remediation,qa}/` | `0.21 MiB` (`219,454 B`) | `22` (`22`) | Phase 1–3 engineering audit & QA contract docs (`docs/qa/artifact_contract.md` tested by `test_p1_artifact_contract.py`) | **`REQUIRED`** |

---

## 4. Cross-Repository Dependency & Reference Audit (`Task C`)

1. **Python Static & Dynamic Imports:**
   - Scanned all `132` production `.py` files and `110` test `.py` files (`ast.parse` + `importlib` inspection).
   - `tests/test_live_research_probe.py` dynamically loads `scripts/live_research_probe.py` via `importlib.util.spec_from_file_location`; `tests/test_final_qa.py`, `test_pipeline_qa.py`, `test_run_manifest.py`, `test_studio_qa.py`, `test_sync_jobs_ledger.py`, `test_diagnose.py`, and `test_verify_production.py` directly import from `scripts/`.
   - Only two tracked modules have zero runtime or test imports: `production/blender/render_cartoon_preview.py` (referenced in `README.md` & `build_deployment_package.py`) and `production/water/semantic/motion_vocabulary.py` (referenced in architecture docs). Per Strict Safety Rule 5, **neither is classified `REMOVABLE`**.
2. **YAML / JSON / Shell / Packaging References:**
   - `config/golden_reference_manifest.json` and `config/universal_semantic_baseline.json` bind `/home/fuadyahya/terramind_recovery/v21_original/rebuild_B/selected/V2.1-Follow-the-Bolt.mp4` (`SHA-256: 3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11`).
   - `scripts/build_deployment_package.py` references `MANIFEST.sha256`, `PACKAGE_INFO.json`, `README.md`, `CHANGELOG.md`, `requirements.txt`, and `production/water/*`.
3. **Runtime Path Construction (`site.py`, `pipeline.py`, `render.py`):**
   - `site.py` constructs `DELIVERY = ROOT / "delivery"`, `JOBS = DELIVERY / "jobs"`, `DELIVERY / "flow_assets"`, `DELIVERY / "research_dossiers"`, and `DELIVERY / "colab_experiments"`.
   - `render.py:3584` creates `<job_dir>/render_cache` during active rendering and writes summary counts (`reused_scenes`, `rendered_scenes`) into `qa.json`. Neither `site.py` nor `pipeline.py` ever opens `<job_dir>/render_cache/*` after encoding completes.
4. **Database Path References (`database/terramind.db`, opened `?mode=ro&immutable=1`):**
   - `production_jobs` (`12` rows) references `12` directories under `/home/fuadyahya/terramind-phase1/delivery/jobs/`.
   - `scene_composition_audits` (`2` rows) and `monetization_audits` (`15` rows) reference `6` additional `_v3`/`_v4`/`_v5` directories in `delivery/jobs/`.
   - `stage_checkpoints` (`25` rows) references `/home/fuadyahya/terramind-phase1/jobs/suspension_bridges_v2_accepted/*` (`11` artifact paths) plus historical scratch paths under `/home/fuadyahya/.gemini/antigravity/brain/.../scratch/`.
5. **Documentation & Fixture References in Tests:**
   - `tests/test_live_research_probe.py` checks `docs/REAL_PRODUCTION_RUNBOOK.md`.
   - `tests/test_p1_artifact_contract.py` checks `docs/qa/artifact_contract.md` and `config/qa_artifact_contract.json`.
   - `tests/test_water_fixture_preserved.py` and `tests/test_phase4_visual_storytelling.py` check `production/water/story.json` and `production/water/take1.mp3`–`take5.mp3`.

---

## 5. Candidate Classification Table (`Task D`)

| ID | Candidate Path(s) | Classification | Exact Size | Evidence & Dependencies Checked | Risk if Removed | Proposed Action |
|---|---|---|---:|---|---|---|
| **C-01** | `42` `**/render_cache/` directories (`38` outside `stress/` = `8,612.60 MiB` + `4` inside `stress/` = `554.59 MiB`) | **`REMOVABLE`** | **`9,612,491,841 B` (`9,167.19 MiB`)** | Checked `site.py`, `pipeline.py`, `render.py`, `PublishingManager`, `DatabaseManager`, `CheckpointStore`, all `110` test files. Only `render.py:3584` writes/reads during active encode and recreates on demand; `film.mp4` & `assets/*.png` untouched. | **None** (re-rendering an old job simply re-renders scenes instead of hitting cache) | **Approve for removal** (`38` dirs if `C-02` removes `stress/` whole) |
| **C-02** | `delivery/phase3_validation/stress/` (`129,441,482 B` non-cache + `581,525,978 B` `render_cache` in C-01) | **`REMOVABLE`** | **`710,967,460 B` (`678.03 MiB` total; `123.45 MiB` net of C-01)** | Ephemeral scratch folder wiped by `shutil.rmtree(stress_root)` at `scripts/run_phase3_stress_and_e2e.py:339`. Permanent M3 telemetry is preserved in `delivery/phase3_validation/phase3_stress_summary.json`. Zero DB/test references. | **None** | **Approve for removal** |
| **C-03** | `10` `__pycache__/` directories (`agents`, `core`, `database`, `integrations`, `production/water`, `production/water/semantic`, `publishing`, `publishing/connectors`, `scripts`, `tests`) | **`REMOVABLE`** | **`4,309,596 B` (`4.11 MiB`)** | `225` untracked CPython `.pyc` bytecode files; gitignored and regenerated automatically. | **None** | **Approve for removal** |
| **C-04** | `.pytest_cache/` | **`REMOVABLE`** | **`160,108 B` (`0.15 MiB`)** | `5` untracked pytest cache files; gitignored and regenerated automatically. | **None** | **Approve for removal** |
| **C-05** | `database/backups/*.db-shm` & `*.db-wal` (`4` sidecar files on static backups) | **`REMOVABLE`** | **`65,536 B` (`0.06 MiB`)** | Both `.db-wal` files verified `0 bytes` (`0` uncommitted WAL frames); created when static backups were read without `?immutable=1`. Underlying `.db` backups remain bit-for-bit intact. | **None** (verify `.db-wal` size == `0` immediately prior to deletion) | **Approve for removal** |
| **C-06** | `11` unreferenced `FAILED` / `_repaired` job folders in `delivery/jobs/` (non-cache payload after C-01) | **`DUPLICATE`** | **`100,554,864 B` (`95.89 MiB` net of C-01)** | Verified `in_db_production_jobs=False` and `in_db_other_tables=False` across all `32` SQLite tables. Contains historical `error.json`/`status.json` debug traces. | **Low** (loses Nov 22–26 failed-attempt forensic JSON unless archived first) | **Manual owner review:** tar-archive to `/home/fuadyahya/terramind_recovery/` before removing |
| **C-07** | `delivery/phase2_validation/` (non-cache payload after C-01) | **`DUPLICATE`** | **`211,685,917 B` (`201.88 MiB` net of C-01)** | Historical Phase 2 E2E outputs superseded by Phase 3 M4+M7 6-pillar validation, but cited in `docs/PHASE2_*.md`. | **Low–Medium** (loses Phase 2 MP4 evidence unless archived externally) | **Manual owner review:** keep or archive externally; do not auto-delete |
| **C-08** | `delivery/terramind.db` | **`DUPLICATE`** | **`368,640 B` (`0.35 MiB`)** | Untracked Nov 23 SQLite file superseded by `database/terramind.db` (`1.14 MiB`). Protected under Safety Rule 4 (preserve databases). | **Low** (historical DB snapshot) | **Preserve or move to `/home/fuadyahya/terramind_recovery/`** — do not delete blindly |
| **C-09** | Top-level `*_film.mp4` copies in `delivery/phase{2,3,3_m7}_validation/*.mp4` (`9` files) | **`DUPLICATE`** | **`165,239,265 B` (`157.58 MiB`)** | Byte-identical copies of `jobs/*/film.mp4`, **but** `delivery/phase3_validation/*_film.mp4` paths are cited in `PHASE3_DATA_INTEGRITY_REPORT.md` & `phase3_e2e_summary.json`. | **Medium** (breaks documented path verification in Phase 3 reports) | **Preserve (`KEEP`)** |
| **C-10** | `.backup_mandate_src_20261124T032342Z/` (`15` files) | **`OPTIONAL`** | **`595,728 B` (`0.57 MiB`)** | **HIGH-RISK FINDING:** `0/15` file hashes exist in `.git` history; unique pre-commit source backup from `2026-11-24T03:23:42Z`. | **HIGH** (irrecoverable loss of pre-mandate snapshot if deleted without archiving) | **Preserve** (or move intact to `/home/fuadyahya/terramind_recovery/`) |
| **C-11** | `.agents/` (`4.55 MiB`) & `skills-lock.json` (`10.5 KiB`) | **`OPTIONAL`** | **`4,781,127 B` (`4.56 MiB`)** | Untracked AI IDE skill packs; zero runtime or test references. | **Low** (removes local IDE skill templates) | **Preserve** (optional external archive) |
| **C-12** | `dist/TerraMind-ScreeningRoom-v1.3.0.zip` + `.sha256` | **`OPTIONAL`** | **`1,645,376 B` (`1.57 MiB`)** | Untracked historical v1.3.0 deployment zip; recreable via `scripts/build_deployment_package.py`. | **Low** | **Preserve** (or move to `/home/fuadyahya/terramind_recovery/`) |
| **C-13** | `logs/*.log` (`695` untracked log files; **excluding** tracked `logs/.gitkeep`) | **`OPTIONAL`** | **`513,021 B` (`0.49 MiB`)** | Per-job and test execution logs (`0.49 MiB` total). `logs/` directory and `logs/.gitkeep` are required. | **Low** (loses historical execution log text) | **Preserve** (negligible size) |
| **C-14** | Dormant tracked modules (`production/blender/render_cartoon_preview.py`, `production/water/semantic/motion_vocabulary.py`) & historical tracked docs (`README.md`, `TERRAMIND_ULTIMATE_PRODUCTION_READINESS_REPORT.md`, `docs/DELIVERY_SCREENING_ROOM_v1.*.md`) | **`OPTIONAL`** | **`64,820 B` (`0.06 MiB`)** | Tracked in Git (`HEAD = 1252e557…`); protected by Safety Rule 5 (never delete merely because dormant/old) and Rule 6 (preserve M7 HEAD parity). | **Medium–High** (modifies Git tree & breaks packaging manifest references) | **Preserve untouched in Git** |
| **C-15** | Core packages (`agents/`, `core/`, `database/terramind.db`, `database/backups/*.db`, `integrations/`, `production/water/`, `publishing/`, `scripts/`, `config/`, `data/`, `tests/`, `docs/`, `.venv/`, `.git/`, `.env`, `.env.example`, `.gitignore`, `studio.py`, `pytest.ini`, `requirements*.txt`, `outputs/`, `jobs/suspension_bridges_v2_accepted/` non-cache, DB-linked `delivery/jobs/*`, `delivery/{flow_assets,research_dossiers,colab_experiments}`, `delivery/phase3_validation` & `delivery/phase3_m7_validation` masters/jobs) | **`REQUIRED`** | **`2,229,984,791 B` (`2,126.68 MiB` incl. `.venv`)** | Active runtime, 1,515-test regression suite, SQLite relational integrity, 6-pillar E2E evidence, security credentials, and disaster recovery baselines. | **CRITICAL** (breaks production, tests, DB integrity, or recovery) | **MUST PRESERVE (`DO NOT TOUCH`)** |

---

## 6. Proposed Deletion List (`REMOVABLE` Tier Only — Awaiting Owner Approval)

Only proven **`REMOVABLE`** cache and scratch items (`C-01` through `C-05`) are proposed for Phase A cleanup. **Zero tracked files, zero `.mp4`/`.wav`/`.png` deliverables, zero SQLite `.db` files, and zero backups are included:**

1. **`delivery/phase3_validation/stress/`** (`1` directory tree, `226` scratch files including `4` stress `render_cache/` dirs — **`710,967,460 B` / `678.03 MiB`**)
2. **All remaining `38` `render_cache/` directories** under:
   - `jobs/suspension_bridges_v2_accepted/render_cache` (`185,030,436 B` / `176.46 MiB`)
   - `delivery/phase3_validation/jobs/*/render_cache` (`4` dirs — `1,327,512,962 B` / `1,266.01 MiB`)
   - `delivery/phase3_m7_validation/jobs/*/render_cache` (`2` dirs — `253,477,079 B` / `241.73 MiB`)
   - `delivery/phase2_validation/jobs/*/render_cache` (`4` dirs — `829,613,448 B` / `791.18 MiB`)
   - `delivery/jobs/*/render_cache` (`27` dirs — `6,435,331,938 B` / `6,137.21 MiB`)
3. **`10` `__pycache__/` directories** across `agents/`, `core/`, `database/`, `integrations/`, `production/`, `publishing/`, `scripts/`, `tests/` (`225` `.pyc` files — **`4,309,596 B` / `4.11 MiB`**)
4. **`.pytest_cache/`** (`5` files — **`160,108 B` / `0.15 MiB`**)
5. **`4` static backup WAL/SHM read-sidecars** (after confirming `.db-wal` size == `0`):
   - `database/backups/terramind_phase3_baseline_20261127T053829Z.db-shm` (`32,768 B`)
   - `database/backups/terramind_phase3_baseline_20261127T053829Z.db-wal` (`0 B`)
   - `database/backups/terramind_pre_mandate_20261124T032342Z.db-shm` (`32,768 B`)
   - `database/backups/terramind_pre_mandate_20261124T032342Z.db-wal` (`0 B`)

---

## 7. Risks, High-Risk Candidates & Mitigations

| High-Risk Candidate | Failure Mode if Misclassified | Mitigation Applied |
|---|---|---|
| **`database/terramind.db` & `database/backups/*.db`** | Operational data loss or broken disaster recovery | Excluded (`REQUIRED`); checksums verified before and after every step; never remove `.db` files |
| **`.env` (`218 B`, `0600`)** | Loss of untracked live API keys (`GEMINI_API_KEY`, etc.) | Excluded (`REQUIRED`); gitignored and outside cleanup globs |
| **`jobs/suspension_bridges_v2_accepted/` (non-cache)** | Orphans `11` `stage_checkpoints` rows in `database/terramind.db` | Excluded (`REQUIRED`); only its child `render_cache/` is targeted |
| **`6` `_v3`/`_v4`/`_v5` folders in `delivery/jobs/`** | Orphans `monetization_audits` & `scene_composition_audits` rows in `database/terramind.db` | Excluded (`REQUIRED`); only their child `render_cache/` directories are targeted |
| **`.backup_mandate_src_20261124T032342Z/`** | Permanent loss of `15` pre-commit files absent from `.git` | Excluded from deletion (`OPTIONAL`); relocate intact to `/home/fuadyahya/terramind_recovery/` only if approved |
| **`delivery/flow_assets/`, `research_dossiers/`, `colab_experiments/`** | Breaks `site.py` Google Ecosystem workbenches if removed while server runs | Excluded (`REQUIRED`) |
| **Active Render in Progress During Cache Cleanup** | Deleting `render_cache/` mid-encode would abort a running FFmpeg job | Step 1 of cleanup sequence verifies no `production.water.site` or render worker process is active |

---

## 8. Estimated Disk Space Recovery (Exact Deduplicated Totals)

| Cleanup Scope | Directories / Files | Exact Bytes Reclaimed | MiB / GB Reclaimed | Share of `12.34 GB` Repo |
|---|---:|---:|---:|---:|
| **`C-01` + `C-02` (`render_cache/` + `stress/`)** | `39` trees / `579` files | `9,741,933,323 B` | `9,290.63 MiB` (`9.74 GB`) | `78.94%` |
| **`C-03` + `C-04` + `C-05` (`__pycache__`, `.pytest_cache`, `0`-WAL backup sidecars)** | `11` dirs + `4` files / `234` files | `4,535,240 B` | `4.33 MiB` (`0.004 GB`) | `0.04%` |
| **Total Proven Safe Cleanup (`REMOVABLE` Only — Recommended)** | **`50` dirs + `4` files (`813` files)** | **`9,746,468,563 B`** | **`9,294.96 MiB` (`9.75 GB`)** | **`78.97%`** |
| *Optional Phase B External Archival (`C-06` + `C-07` + `C-08` + `C-10` + `C-12` moved to `/home/fuadyahya/terramind_recovery/`, NOT deleted)* | *`14` trees + `3` files* | *`314,850,525 B`* | *`300.26 MiB` (`0.31 GB`)* | *`2.55%`* |

*Post-Phase-A Repository Footprint:* **`2,594,947,853 B` (`2,474.73 MiB` / `2.59 GB`)**, comprising `.venv` (`1,257.81 MiB`) + all preserved E2E/historical masters, takes, plates, SQLite DBs, backups, source code, docs, and `.git` (`1,216.92 MiB`).

---

## 9. Recommended Cleanup Sequence (`Task E` — Execute ONLY After Owner Approval)

1. **Pre-Cleanup Quiescence & Baseline Check:**
   - Confirm zero active `production.water.site` or render processes and verify `sha256sum database/terramind.db == 3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328` and `git bundle verify /home/fuadyahya/terramind_recovery/terramind-phase3-m7-release-candidate.bundle`.
2. **Remove M3 Ephemeral Stress Scratch (`C-02`):**
   - `rm -rf /home/fuadyahya/terramind-phase1/delivery/phase3_validation/stress`
3. **Remove Completed-Job `render_cache/` Directories (`C-01`):**
   - Remove the `38` `render_cache` directories inside `jobs/`, `delivery/jobs/`, `delivery/phase2_validation/jobs/`, `delivery/phase3_validation/jobs/`, and `delivery/phase3_m7_validation/jobs/` (strictly matching `-type d -name render_cache`).
4. **Remove Static Backup Zero-WAL Sidecars (`C-05`):**
   - Verify `stat -c %s database/backups/*.db-wal` are `0`, then remove `database/backups/*.db-wal` and `database/backups/*.db-shm`.
5. **Remove Bytecode & Pytest Caches (`C-03`, `C-04`):**
   - Remove `.pytest_cache` and package `__pycache__` directories (excluding `.venv`).

---

## 10. Post-Cleanup Validation Plan (`Task E` Verification Matrix)

Immediately after executing any approved cleanup step, run all eight non-destructive verification gates (passing `PYTHONDONTWRITEBYTECODE=1` and isolated `TERRAMIND_DB_PATH`):

1. **Database Recovery & Integrity:** Verify `sha256sum database/terramind.db == 3102158470910dc9755379ef497954004539138a01dd4fa93d32838e5f0a9328`, `PRAGMA integrity_check == ok`, `PRAGMA foreign_key_check == []`, and `integrity_check == ok` on both `.db` files in `database/backups/`.
2. **Offline Git Bundle Restoration:** Run `git bundle verify /home/fuadyahya/terramind_recovery/terramind-phase3-m7-release-candidate.bundle` (`exit code 0`).
3. **Asset Registry & Episode Manifest Integrity:** Verify all `24` `SemanticAssetRegistry` entries and run `validate_asset_manifest()` across all `6` Phase 3 validated pillar episodes (`Science`, `History`, `Space`, `Psychology`, `Phenomena`, `Story`) plus `jobs/suspension_bridges_v2_accepted`.
4. **Golden Reference Reproducibility:** Confirm `/home/fuadyahya/terramind_recovery/v21_original/rebuild_B/selected/V2.1-Follow-the-Bolt.mp4` SHA-256 == `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11`.
5. **Environment Setup & Pre-Flight:** Run `.venv/bin/python studio.py doctor` (`exit code 0`) and `scripts/bootstrap_ubuntu.sh --check`.
6. **Screening Room Startup:** Launch `production.water.site` on loopback and verify `/api/studio/system-health` returns `HEALTHY` with `Pocket TTS: READY` and `FFmpeg: READY`.
7. **Six-Pillar Production Readiness:** Verify all `6` validated `film.mp4` deliverables probe cleanly via `ffprobe` (`720×1280 @ 24 fps`) and match their recorded `technical_qa.json` `film_sha256`.
8. **Full Test Reproducibility:** Run `TERRAMIND_DB_PATH="$TMPDB/t.db" TERRAMIND_ASSET_DB_PATH="$TMPDB/a.db" .venv/bin/python -m pytest tests/ -q` and confirm `1,498 passed, 0 failed` and clean `git status`.
