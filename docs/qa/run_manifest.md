# TerraMind / Curiosity Lab — Run Manifest Builder (`terramind.runmanifest/1`)

**P1.2.** Implemented by `scripts/run_manifest.py`. Offline, read-only QA
utility. It never executes, imports or modifies the production pipeline; it
never calls an LLM, TTS, FFmpeg, the network or any database; it never writes
inside the inspected job directory.

> **This is not a Pipeline QA verdict engine.** The manifest is evidence.
> PASS / FAIL / INCOMPLETE are assigned solely by `terramind.qa/1`
> (`scripts/qa_report.py`, P0, unchanged). A manifest never turns a run into
> "release-ready", and missing provenance is never treated as proof of failure.

## 1. Purpose and architecture

Answers: *"what is actually in this job directory, and is what is there
internally consistent with the terramind.artifact_contract/1 contract?"*

```
job directory (read-only)
        │
        ▼
config/qa_artifact_contract.json   ← P1.1 source of truth (never edited here)
        │
        ▼
scripts/run_manifest.py
   1. load + validate the contract (schema terramind.artifact_contract/1)
   2. detect run mode and job_id (evidence-first, never from git HEAD)
   3. collect per-artifact metadata (status, bytes, SHA-256, mtime, parse)
   4. evaluate cross-checks CC1–CC16 (where evidence is available)
   5. build terramind.runmanifest/1 (deterministic except one timestamp)
        │
        ▼
explicit --output path (never inside the job directory)
```

The contract is the source of truth for artifact names, stage ownership,
mode requirements and cross-check definitions. The collector does not define
a competing inventory.

## 2. CLI usage

```bash
python scripts/run_manifest.py --job-dir outputs/<job_directory> \
    --output qa_reports/<job_id>/run_manifest.json [--overwrite]
```

* `--job-dir` — required. The existing job directory to inspect, e.g.
  `outputs/20261117T064104Z_some_topic`. Never modified.
* `--output` — required. Where the manifest is written. **Refused if it
  resolves inside the inspected job directory** (even with `--overwrite`).
* `--overwrite` — required to overwrite an existing `--output`. Default is
  to refuse.

Exit codes: `0` = manifest produced (findings are data, not exits);
`2` = usage / I/O error (missing job directory, unreadable contract,
output exists without `--overwrite`, output inside job directory,
unwritable output). A human-readable summary is printed to stdout alongside
the machine-readable JSON manifest.

The CLI never triggers generation, rendering, TTS, upload or publishing.

## 3. Input / output behavior and safety guarantees

* Source artifacts are **never** modified, deleted, renamed or overwritten.
  The collector opens files read-only; hashes are computed incrementally in
  64 KiB chunks; JSON artifacts larger than 32 MiB (and text larger than
  8 MiB) are not parsed/read — existence, size, hash and mtime are still
  recorded (`parse_ok: null`).
* Paths are validated twice: the contract-relative path itself (no absolute
  paths, drive letters, backslashes, `..`, empty segments) and the resolved
  filesystem path (containment within the job directory, or within the
  repository root for the `logs/<job_id>.log` root-base artifact).
* Symlinks resolving outside the permitted base directory are reported as
  `unsafe_path` and never followed — neither for hashing nor for the
  cross-check reads. A symlink whose target stays inside the job directory
  is accepted.
* Missing directories, malformed JSON, dangling symlinks, permission errors
  and unexpected file types are reported per artifact; they never crash the
  collector and never silently become "valid".
* Unexpected filesystem errors set `summary.collection_status` to
  `partial`, record the error, and continue with the remaining artifacts.
* No network access, no subprocesses, no code execution, no database reads.

## 4. Manifest structure (`terramind.runmanifest/1`)

Minor, additive extension of the P1.1 §5 specification. Fields:

| Field | Meaning |
|---|---|
| `schema`, `manifest_version` | `terramind.runmanifest/1`, `1` |
| `generator` | tool name + version (`scripts/run_manifest.py`, `1.0.0`) |
| `manifest_generated_at_utc` | collection time — the ONLY non-deterministic field |
| `run` | `job_id` (evidence-first; `job_id_source` records how: `artifact` or `directory-name (INFERRED)`), `episode_id`, `mode` (raw, e.g. `demo`/`hybrid`), `mode_class` (`demo`/`production`/`unknown`), `topic`, `pillar`, `job_directory`, `started_at_utc` (**always `null`** — never collectible post-hoc), `finished_at_utc` (from `package_index.created_at_utc`, else `null`) |
| `source` | `commit: "unknown"`, `branch: "unknown"`, `worktree_dirty: null`, `provenance_verification: "unverified"`, `provenance_source: "post-hoc-default"` — see §5 |
| `expected_artifacts` | mode/state-adjusted required artifact ids |
| `artifacts[]` | full inventory: `artifact_id`, `producer_stage`, `base`, `relative_path`, `format`, `contract_required`, `required` (mode/state-adjusted), `applicable_modes`, `presence`, `present`, `status`, `size_bytes`, `sha256`, `mtime_utc`, `parse_ok`, `zero_byte`, `is_symlink`, `reason` |
| `completion` | `package_index_present`, `error_json_present`, `terminal_state` (`complete` / `failed` / `conflict` / `unknown`) |
| `qc` | `status`, `auto_publish_allowed`, `enforced_blocker_count` (or `null`) |
| `package` | `status`, `quality_status`, `created_at_utc`, `duration_seconds`, `video_rendered`, `youtube_uploaded` (or `null`) |
| `error` | `status`, `error_type` (or `null`) |
| `handoff` | `agent_count`, `report_count`, counters (or `null`) |
| `cross_checks[]` | `{id, result, detail, evidence?}` for CC1–CC16 |
| `summary` | artifact/status counts, cross-check result counts, `findings`, `collection_status` (`complete`/`partial`), `verdict: null` (deliberate) |
| `warnings`, `errors` | collection caveats and I/O-level failures |

`terminal_state` semantics: both markers present → `conflict`; only
`package_index.json` → `complete`; only `error.json` → `failed`; neither →
`unknown` (kill/crash; the contract's INCOMPLETE case). Terminal markers are
required only for the state they terminate; in `unknown` state both are
treated as required (fail closed). On a `complete` run, absent `error.json`
is `not_applicable`, not an error; symmetrically on a `failed` run.

Determinism: everything except `manifest_generated_at_utc` is a pure
function of the inspected filesystem. Artifacts are emitted in contract
(roster) order with stable tie-breaking; JSON is serialized with
`json.dumps(indent=2, ensure_ascii=False)`; repeated collection over
unchanged inputs produces byte-identical output modulo the timestamp
(covered by a test).

### Specification ambiguities (P1.1 → P1.2) and the chosen resolutions

P1.1 §5 fixed the field list but not every type. The minimal, additive
resolutions (no redefinition of the contract):

1. `expected_artifacts` is an array of mode/state-adjusted required
   artifact ids (P1.1 did not fix its shape).
2. Per-artifact detail fields (`status`, `reason`, `zero_byte`,
   `is_symlink`, …) are additive; P1.1 required presence/size/hash/parse
   only.
3. `logs/<job_id>.log` (root base) is resolved against the repository
   root (the directory containing `scripts/`), not the job directory;
   `<job_id>` comes from artifact evidence first, directory name second
   (marked `INFERRED` with a warning).
4. Terminal-marker `required` is state-adjusted (§4 above); P1.1 marked
   both markers `required: true` unconditionally, which cannot hold on
   either terminal path.
5. `parse_ok` is `null` (not `true`) for artifacts not parsed (non-JSON,
   zero-byte, over size cap).

## 5. Provenance limitations — read this before trusting a manifest

The production pipeline records **no** git provenance anywhere
(CONFIRMED, artifact_contract `distribution_unchecked`). Therefore:

* `source.commit`, `source.branch` are always `unknown`;
  `worktree_dirty` is always `null` (not `false`);
* `provenance_verification` is `unverified`, `provenance_source` is
  `post-hoc-default`;
* `run.started_at_utc` is always `null` (start time is at best INFERRED
  from the log's first line);
* `finished_at_utc` is `package_index.created_at_utc` when present.

**The current git checkout is never used as evidence of which code
produced historical artifacts.** A post-hoc manifest must not, and this
one does not, attribute the current HEAD to a past run (P1.1 §5.2).
Provenance can become `verified` only via future runtime instrumentation
or explicit operator supply — both out of scope here.

## 6. Artifact status definitions

`present` · `zero_byte` · `missing` (with `required` distinguishing
missing-required from missing-optional; never a failure for optional) ·
`unreadable` (stat/hash/parse I/O failure) · `unsafe_path` (escapes base
or disallowed contract path) · `unsupported_type` (not a regular file) ·
`parse_error` (malformed JSON) · `skipped` (e.g. unresolvable `<job_id>`
placeholder) · `not_applicable` (terminal marker for the other state).

## 7. Cross-checks

All 16 contract cross-checks are surfaced; each result is one of
`ok | inconsistent | incomplete | informational | skipped`.

* `INCONSISTENT` — required evidence exists but contradicts other evidence
  (e.g. CC1 QC/package mismatch, CC4 counter drift, CC6 text/JSON mismatch,
  CC13 `video_rendered=true`).
* `INCOMPLETE` — evidence required to decide is absent/unusable (e.g.
  CC15 production audio report missing, CC1 QC report missing, CC7 no
  terminal marker).
* Neither term is a P0 verdict; `terramind.qa/1` is untouched.
  `contract_violation` remains a contract finding label only.

Implemented: CC1 (mode-aware QC/package), CC2 (publishing safeguards),
CC3 (roster prefix/sequence), CC4 (counter derivation), CC5
(error.json embedded snapshot vs standalone handoff), CC6 (narration/
voiceover mirror), CC7 (marker exclusivity), CC8 (QC BLOCKED ⇒
release-blocking **informational** note; never flips a verdict), CC9
(skipped — storyboard refit is legitimate), CC10 (SRT cues vs storyboard
scenes), CC11 (embedded 12-agent summary), CC12 (informational —
`passed_count` never read or required from `handoff_validation.json`),
CC13 (`video_rendered`/`youtube_uploaded` false), CC14 (log association),
CC15 (production audio requirement; demo expected-absent), CC16
(referenced audio path containment).

## 8. Known limitations

* No production run exists in this repository; validation used synthetic
  fixtures only.
* `mtime_utc` is filesystem metadata, useful for freshness signals only.
* Demo vs production detection relies on `mode` recorded in
  `handoff_validation.json`/`package_index.json`; both absent/unparseable ⇒
  `mode_class: unknown` and mode-specific requirements are not enforced
  (with a warning), never guessed.
* CC14 resolves the log against the repository root; for fixtures outside
  the repository layout it reports INCOMPLETE (correct behavior).
* SRT/JSON parsing for CC6/CC10 tolerates minor format drift; mismatch
  degrades to INCONSISTENT for count comparison, never crashes.
* The manifest proves nothing about video existence, upload, or
  publication. `video_rendered`/`youtube_uploaded` are always `false` in
  this codebase; the collector reports them, it does not adjudicate them.
* P1.1 remains the contract of record; this tool implements it but never
  redefines it. Verdict-semantics integration is a separate, reviewed
  phase (P1.5), not P1.2.
