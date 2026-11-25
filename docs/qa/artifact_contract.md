# TerraMind / Curiosity Lab — Production Artifact Contract & Run Manifest Specification

**Status:** P1.1 — specification and validation only. No production code, no P0 code, no configuration, and no verdict semantics are changed by this document or by the accompanying `config/qa_artifact_contract.json`.
**Baseline commit:** `b62e758a22cc2534dca97763afcad665aa8f2fb2` (branch `arena/qa-p0-review-fixes-2`). All source references below were verified against that commit.
**Scope note:** the production pipeline has never been executed in this repository. Every statement labelled **CONFIRMED** is directly supported by reading the source; **INFERRED** is a reasonable interpretation not guaranteed by code; **UNKNOWN** cannot be established from the repository.

## 1. Pipeline map (12 stages, strictly sequential)

Control flow: `studio.py run` → `core/director.py::StudioDirector.run()` → `_execute_validated(stage, …)` per stage. Each stage output is validated in-flight by `HandoffValidator.validate()` (`core/handoff_validator.py`); a FAILED report (exception) or a BLOCKED report surviving one revision aborts the run. Inter-stage data flows **in memory**; disk files are the durable record, never the data bus. See Section 2 for the full inventory; the roster (execution order) is normative and is also encoded in `config/qa_artifact_contract.json` under `roster` and in `tests/test_p1_artifact_contract.py`:

`manager → scout → research → fact_check → script → storyboard → animation → voice → editor → quality → publisher → analyst`

Evidence: `core/director.py` stage call sites (610, 618, 632, 639, 677, 697, 711, 717, 880, 897, 943, 955); expected count `expected_agent_count = 12` (`core/director.py:~965` region in baseline; persisted `agent_count` written per stage at `core/director.py:541`); agent classes/files listed per stage in the JSON contract.

## 2. Artifact inventory (summary; canonical machine-readable list: `config/qa_artifact_contract.json`)

### 2.1 Stage output artifacts (required, present on any complete run)

| Artifact | Producer | Format | Notes |
|---|---|---|---|
| `00_studio_brief.json` | manager | json | Topic locked via `_lock_manager_brief()` before save (director.py:113-141, 612) |
| `01_idea.json` | scout | json | Topic pinned to the requested topic when provided (director.py:622-627) |
| `02_research.json` | research | json | `source_status != "verified"` → validator WARNING + QC enforced blocker, never an abort by itself |
| `03_fact_check.json` | fact_check | json | `NEEDS_REVISION` / unknown verdict → RuntimeError **before** the script stage (director.py:653-672) |
| `04_script.json` | script | json | Director injects `measured_word_count`, `target_word_range`, `word_count_in_range` |
| `narration.txt` | script | text | Exactly `script.narration` + trailing `\n` |
| `05_storyboard.json` | storyboard | json | Written **twice** when audio QC yields a measured duration (initial save :705, refit re-save :865) |
| `06_animation_plan.json` | animation | json | `scene_count` and `scene_asset_plan` must match storyboard |
| `voiceover.txt` | voice | text | Exactly `voice.spoken_text` + trailing `\n` |
| `07_voice_plan.json` | voice | json | Saved **after** the audio block; `tts_status` is mode-dependent (see §4) |
| `08_edit_plan.json` | editor | json | Strict timeline↔storyboard contract (scene_number mapping, order, 1 ms durations) |
| `subtitles_draft.srt` | editor | srt | Derived from storyboard scene timings, not audio timing (INFERRED drift) |
| `09_quality_report.json` | quality | json | Director overrides `status` and injects `enforced_blockers`, `auto_publish_allowed=false` **after** validation |
| `10_youtube_metadata.json` | publisher | json | `publication_status` always `DRAFT_ONLY_UPLOAD_NOT_CONFIGURED` |
| `11_analytics_plan.json` | analyst | json | Four non-empty list fields |
| `handoff_validation.json` | pipeline | json | Rewritten after **every** stage. **No `passed_count` in this file** (see §2.4 binding rule) |
| `narration_preprocessed.txt`, `narration_raw.wav`, `narration.wav`, `narration.mp3`, `audio_metadata.json` | voice (audio engine) | text/binary/json | **Production only**, all *optional* (engine may fail without aborting the run) |
| `07_audio_report.json` | voice (audio engine) | json | **Production only**, **always written** in production (engine success *or* failure path); absent in demo |

### 2.2 Completion and failure markers (mutually exclusive terminal states)

| Marker | Meaning | Present when |
|---|---|---|
| `package_index.json` | **Terminal success** (with `status` refined to DEMO_…/DRAFT_READY_FOR_HUMAN_REVIEW/BLOCKED) | Pipeline reached the end of the analyst stage |
| `error.json` | **Terminal failure** | Any exception escaped the agent/gate chain (`except Exception` handler, director.py:1080-1117) |

`markers_mutually_exclusive: true`. Both absent ⇒ terminal state **UNKNOWN** (kill/crash/power loss — no handler writes anything in that case; CONFIRMED by absence of any signal/exception handler in the process path).

### 2.3 External / database records (optional, gitignored)

`production_jobs`, `agent_executions`, `model_usage`, `publishing_records` (drafts, success path only), `audio_productions`, `episodes`, `topics`, `platform_status`, `analytics_records` — all in `database/terramind.db` (`database/schema.py`), enabled via `config/settings.json` (`database.enabled`), never committed (`.gitignore`: `database/*.db`), and **not required** for any P1 contract check. `publishing_records` drafts are created only on the success path (director.py:1068-1079). Contained-row evidence from a real run is UNKNOWN (no live DB inspected).

### 2.4 Binding rule — `handoff_validation.json` MUST NOT require `passed_count`

The persisted structure is `{topic, mode, agent_count, reports[], warning_count, blocked_count, failed_count, revision_attempt_count, execution_attempt_count}` and nothing else (CONFIRMED `core/director.py:537-546,561-570`). `passed_count`, `validated_count`, `invalid_count` and `all_agents_*` exist **only** in the in-memory `handoff_summary` embedded in `package_index.json` (director.py:995-1022). Tooling that requires `passed_count` from the file itself is incorrect. P0 `gates_from_handoff` copies the key but never requires it — consistent with this contract.

Report entry schema is status-dependent: `execution_attempts` exists only on FAILED reports; `initial_validation` only on revised-then-blocked reports; `topic_overlap` on scout/research/script when applicable. On failure, `reports` is a **PREFIX** of the 12-stage roster (stages run strictly sequentially and the first abort stops the run) — CONFIRMED by control flow.

## 3. Code QA vs Pipeline QA — explicit separation

**Code QA** answers *"is the software correct?"* — pytest runs, regression suites, JUnit XML, static review, Python-version compatibility. Its evidence is a developer-side artifact; it never touches a video, a script, or a job directory.

**Pipeline QA** answers *"is THIS RUN valid and safe to release?"* — stage reports, artifact presence/integrity/hashes, QC outcome, package completion, and run provenance.

Rules:

1. A production run's validity **must never depend on an unrelated pytest suite**. The two lanes serve different artifacts.
2. Suite evidence may **corroborate** but never **substitute** pipeline evidence (e.g., a green suite does not make a missing `03_fact_check.json` valid).
3. Conversely, pipeline QA passing never implies the code is correct — P0 tests exist precisely because they are orthogonal.
4. Today, `terramind.qa/1` (P0, unchanged) accepts suite-only, gates-only or combined input without lane tagging. This contract **documents** the separation; it does not enforce it.

Proposed future separation (not implemented here, requires separate review): `terramind.codeqa/1` (suite evidence, produced per commit in CI) vs `terramind.qa/1` (run-scoped evidence, produced per pipeline run, optionally referencing a `terramind.codeqa/1` hash). Any change to the P0 schema or verdict semantics is out of scope for P1.1.

## 4. Mode differences (demo vs production)

| Aspect | demo | production |
|---|---|---|
| LLM | none — canned `demo_response()` per agent | `HybridLLMClient`/`OllamaClient` per settings |
| `07_audio_report.json` | **absent by design** | always written (engine success or failure path) |
| `audio/` directory | **absent** (never created) | created when audio runs: `narration_preprocessed.txt`, `narration_raw.wav`, `narration.wav`, `narration.mp3`, `audio_metadata.json` |
| `07_voice_plan.json` `tts_status` | `SKIPPED_DEMO_MODE` | `AUDIO_GENERATED_AND_QC_PASSED` / `AUDIO_DISABLED_BY_CONFIG` / `AUDIO_ENGINE_EXCEPTION` / `AUDIO_GENERATION_OR_QC_FAILED` |
| QC enforced blockers | always include "Audio generation was skipped because this is a demo run." | audio blocker only when `audio_generated` is false |
| `handoff_validation.json` `mode` | `"demo"` | provider string, e.g. `"hybrid"` |
| `package_index.json` `status` | `DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO` | `DRAFT_READY_FOR_HUMAN_REVIEW` or `BLOCKED` |
| Publishing | never enabled (`auto_publish_allowed=false`) | same |

Evidence: `core/director.py:729-735, 820-864, 1006-1018`; `config/settings.json`; `tests/test_pipeline_acceptance.py` (demo contract pins).

## 5. Run manifest specification — `terramind.runmanifest/1`

**SPECIFICATION ONLY. Not implemented, not used by any code path, not consumed by P0.** Written next to (never inside) the job directory, e.g. `outputs/qa/<job_id>.manifest.json`, to preserve the P0 invariant that inspected job artifacts are never modified by tooling.

### 5.1 Mandatory fields

```
schema                      "terramind.runmanifest/1"
run_id                      unique run identifier (job_id today; future nonce recommended)
job_id                      <timestamp>, e.g. 20261117T064104Z (second precision)
episode_id                  from package_index/error.json, may be null
mode                        "demo" | "production"
topic, pillar               from package_index.json (or handoff topic)
job_directory               job_dir path relative to repo root
log_path                    logs/<job_id>.log
started_at_utc / finished_at_utc
source_commit               git SHA **as of pipeline start** — or "unknown"
source_branch               git branch **as of pipeline start** — or "unknown"
worktree_dirty              bool **at pipeline start** — or null when unknowable
provenance_verification     "verified" | "unverified" | "unknown"
provenance_source           short enum: runtime-instrumented | operator-supplied | post-hoc-default
expected_artifacts          inventory per config/qa_artifact_contract.json (mode-aware)
artifacts                   [{artifact_id, present, bytes, sha256, mtime_utc, parse_ok, read_error?}]
stages                      [{stage, report_status, revision_attempts, execution_attempts(nullable), error_type(nullable), artifact_ids[]}]
completion                  {package_index: bool, error_json: bool, terminal_state: "complete"|"failed"|"unknown"}
qa                          {suite_xml: path|null, code_qa_ref: path|null, diagnosis_ref: path|null}
manifest_generated_at_utc   when this manifest was built
generator                   tool name+version
```

### 5.2 Provenance handling — CRITICAL rule

A manifest generated **after** a run MUST NOT pretend the current git commit produced historical artifacts. The pipeline writes no commit into any artifact (CONFIRMED). Therefore:

- `source_commit` / `source_branch` / `worktree_dirty` may be filled **only** from (a) runtime instrumentation at pipeline start (future, not implemented), (b) explicit operator supply with a recorded `provenance_source`, or (c) "unknown" / null.
- `provenance_verification` is `verified` only under (a) or (b) with corroborating evidence; otherwise `unverified` (values present but unproven) or `unknown` (absent).
- `manifest_generated_at_utc` always describes the **collector**, never the run.
- P1.1 changes no production code to capture provenance; that is future P1.4/P1.5 work requiring separate authorization.

Field sourcing today:

| Field | Collectable now (from files) | Requires future instrumentation |
|---|---|---|
| job_id, episode_id, mode, topic, pillar | YES (error.json/package_index/handoff) | no |
| artifact presence/bytes/SHA-256/mtime/parse | YES (filesystem) | no |
| stage reports (status/issues/warnings/revision/execution attempts) | YES (handoff_validation.json) | no |
| completion markers & QC outcome | YES (package_index/error.json/09_quality_report.json) | no |
| run end time | PARTIAL (package_index.created_at_utc; file mtime fallback, INFERRED precision) | exact timing |
| run start time | NO (log first line is INFERRED only) | YES |
| source commit/branch/dirty-at-start | **NO — never from artifacts** | YES |
| run nonce binding artifacts | NO | YES |

### 5.3 Manifest ↔ `terramind.qa/1` (P0, unchanged)

The manifest is a **collector product**, not a verdict producer. P0 stays byte-identical in P1.1: `qa_report.py`, `diagnose.py`, all P0 tests, and the P0 verdict policy are untouched. Future P1.5 may add a read-only `--manifest` input and an additive `provenance` block to the report; any change to verdict semantics (e.g., refusing PASS on commit mismatch) requires a separate explicit review.

## 6. QC and completion semantics (cross-check rules)

Full machine list: `cross_checks` in `config/qa_artifact_contract.json` (CC1–CC16), with the term definitions in the sibling `cross_check_semantics` block.

### 6.1 Contract violation vs. Pipeline QA verdict — two different things

A **contract violation** is an artifact-level finding defined by this contract: a required artifact is absent, unparseable, or contradicts another artifact. It is *detected* by contract checks (today: `tests/test_p1_artifact_contract.py` validates the contract data itself; future phases enforce checks against real job directories). It is **not** a P0 verdict and this document does not make it one.

A **Pipeline QA verdict** is `PASS` | `FAIL` | `INCOMPLETE`, assigned **solely** by `terramind.qa/1` under the unchanged P0 policy (`scripts/qa_report.py`): `INCOMPLETE` = evidence supplied but missing/malformed/partial/inconclusive; `FAIL` = a demonstrated failure; `PASS` = evidence present and internally consistent under P0's rules. `INCONSISTENT`, used in the cross-check rules below, is a **contract finding label, not a P0 status string**: it names present-but-contradictory artifacts. P0 has no `INCONSISTENT` status and is not modified; the nearest P0 outcome for the same observation would be decided solely by P0's policy, and any change to that mapping (or to verdict semantics generally) is a separate-review (P1.5) question, explicitly not P1.1.

Alignment rule for this contract (also encoded in `cross_check_semantics.mismatch_rule`): when a cross-check's `rule` names `INCONSISTENT` or `INCOMPLETE`, its `failure` action must name the same term or name the aligned verdict explicitly — mixed terminology within one cross-check is a contract defect.

Headline rules:

- **CC1** *(mode-aware)* **production**: `package_index.status == "BLOCKED"` iff `09_quality_report.status == "BLOCKED"`, else `package_index.status == "DRAFT_READY_FOR_HUMAN_REVIEW"`. **demo**: `package_index.status` is **always** `DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO`, regardless of QC status (CONFIRMED `core/director.py:1007-1013`). In **both** modes, `package_index.quality_status == 09_quality_report.status` (CONFIRMED `core/director.py:1015`) — that is the only mode-agnostic link. A demo run with QC `BLOCKED` is conformant when `package_index.quality_status == "BLOCKED"`; judging demo QC status from `package_index.status` is a false mismatch.
- **CC2** `auto_publish_allowed == false` ALWAYS; `enforced_blockers` non-empty ALWAYS (≥2 in production, ≥3 in demo).
- **CC3/CC4** handoff reports on failure are a roster PREFIX; `agent_count == len(reports)`; declared counters equal derived counts.
- **CC5** `error.json` embedded handoff snapshot must agree with standalone `handoff_validation.json` (stage set, statuses, counters).
- **CC6** `narration.txt == script.narration + \n`; `voiceover.txt == voice.spoken_text + \n`.
- **CC7** Exactly one terminal marker. Both present ⇒ `INCONSISTENT` (contradictory terminal evidence); neither present ⇒ `INCOMPLETE` (UNKNOWN terminal state from kill/crash — a missing required marker).
- **CC8** **QC BLOCKED is a package-level verdict. All 12 handoff stages may report PASS while the run is publication-blocked.** A pipeline QA that certifies only handoff stages MUST at minimum surface the QC blocker prominently; representing such a run as a clean "pipeline PASS for release" is wrong. Any change to P0's verdict function to enforce this is **out of scope here and requires a separate review** (see P1 roadmap); this contract documents the requirement only.
- **CC12** Never require `passed_count` from `handoff_validation.json` (§2.4).
- **CC13** `video_rendered` and `youtube_uploaded` are always `false` — release is impossible in this codebase without future, separately-authorized work.
- **CC15** `07_audio_report.json` absent in production ⇒ a required artifact is missing ⇒ `INCOMPLETE` (the run cannot be fully assessed); likely causes: engine never ran, file deleted, or a demo-origin directory reused as production. Absent in demo ⇒ expected (`tts_status == SKIPPED_DEMO_MODE`). Rule and failure action agree on `INCOMPLETE`.
- **CC16** Paths referenced by `package_index` must resolve inside the job directory.

## 7. Run isolation and stale-artifact risks

1. **Second-precision job ID** — `utc_job_id()` = `%Y%m%dT%H%M%SZ` with no nonce (CONFIRMED `core/utils.py:15-17`). Same topic within one second ⇒ same `job_directory`.
2. **Reused directory reuse** — artifacts overwrite stage-by-stage; `05_storyboard.json` loses its pre-refit content; mixed-run evidence is possible.
3. **Partial directories** — kill/crash between stages leaves a PREFIX of artifacts; nothing cleans up; directories accumulate in gitignored `outputs/`.
4. **Non-terminal silence** — no terminal marker is written on SIGKILL; consumers see either a prefix or a stale complete set from an earlier run in the same directory.
5. **No timestamps of production anywhere except package_index.created_at_utc**; handoff files are overwritten without versioning.

Mitigations that require **no production changes** (P1-side, future phases): SHA-256 manifest with per-file mtime; refuse or flag non-empty pre-existing job dirs; compare manifest job_id/mode/topic/timestamps; treat missing terminal marker as UNKNOWN ⇒ INCOMPLETE; quarantine instructions in operator docs. Mitigations requiring production changes (separate authorization): run nonce in job_id or in a run-start marker file; never-overwrite job dirs; versioned storyboard artifacts.

## 8. Verification status & confidence

- CONFIRMED via code reading at baseline: all artifact names, paths, formats, mode behavior, control-flow abort semantics, handoff schema (status-dependent), package/error markers, QC override, exit codes, SQLite table definitions, `.gitignore` rules.
- INFERRED: subtitle timing drift; log-first-line as approximate run start; DB rows exist in a real deployment; `audio_metadata.json` written on engine failure paths (written in code, not observed).
- UNKNOWN: content of any real production run (none exists here); whether any sibling tooling already parses these files; exact audio filenames when `quantize=true` variants are used (filenames `narration_raw.wav`/`narration.wav`/`narration.mp3` are from `run_full_pipeline`; other callers of the engine may differ).

## 9. Explicit limitations (P1.1)

- No production run was executed; no artifact bytes exist in this repo to compare against.
- No tooling is added; `config/qa_artifact_contract.json` is data, validated only by `tests/test_p1_artifact_contract.py`.
- `terramind.qa/1` and the P0 verdict policy are unchanged; nothing here turns any historical behavior into PASS/FAIL/INCOMPLETE differently than before.
- The manifest spec is a proposal; implementing it (P1.2+) requires the phased plan and separate reviews, with P0's read-only invariant for inspected artifacts preserved.
- Python 3.10 compatibility is required for all P1 deliverables; the new tests use only the standard library + pytest runner conventions already in the repo and are stdlib-import-clean.

## 10. Index of evidence (baseline `b62e758a`)

`studio.py` (run/exit), `core/director.py` (run 412; `_lock_manager_brief` 113; `_save` 214; `_fit_storyboard_to_duration` 242; `_write_srt` 282; `_execute_validated_agent` 306; `_execute_validated` 498; `handoff_validation.json` write 537-570; `error.json` 1080-1117; `package_index.json` 1006-1056; stage calls 610/618/632/639/677/697/711/717/880/897/943/955; `tts_status` 735,844-851; QC blockers 910-937; storyboard refit 860-870), `core/handoff_validator.py` (per-stage branches 231/244/265/302/330/479/507/521/532/686/711/739), `core/utils.py` (`utc_job_id` 15, `slugify` 19, `write_json` 123), `integrations/audio_engine.py` (`run_full_pipeline` 712; preprocessed/raw/final path constants 763/767/796-818; quality_check 562-700; `_write_metadata` 787/817/844/874/917), `database/schema.py` (all tables), `config/settings.json` (safety.auto_publish_enabled=false; audio.enabled=true; llm.provider=hybrid; database.enabled=true), `tests/test_pipeline_acceptance.py` (demo artifact set pins).
