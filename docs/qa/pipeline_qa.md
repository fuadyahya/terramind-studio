# TerraMind / Curiosity Lab — Pipeline QA Engine (`terramind.pipeline_qa/1`)

**P1.3.** Implemented by `scripts/pipeline_qa.py`. Offline, deterministic,
read-only evidence evaluator. It consumes a `terramind.runmanifest/1`
produced by `scripts/run_manifest.py` (P1.2) and emits a separate report.
It never executes, imports or modifies the production pipeline; it never
calls an LLM, TTS, FFmpeg, the network or any database.

> **This engine does not issue P0 verdicts.** `verdict` is always `null`.
> The evidence classifications below are NOT PASS/FAIL/INCOMPLETE and are
> NOT a release decision. Mapping Pipeline QA findings onto the existing
> `terramind.qa/1` verdict system is reserved for a separately reviewed
> phase (P1.5). P0 is byte-identical.

## 1. Purpose

P1.2 collects *what is actually in the job directory* into a manifest.
P1.3 answers *"is that evidence mutually consistent, complete, and what is
its overall state?"* — as a machine-readable report suitable for audit and
for the future P1.5 verdict-mapping review.

## 2. CLI

```bash
python scripts/pipeline_qa.py --manifest path/to/run_manifest.json \
    --output path/to/pipeline_qa.json [--overwrite]
```

* `--manifest` — required. Input is read-only; it is never modified or
  regenerated, and the evaluator never re-runs collection.
* `--output` — required. Refused when it resolves **inside the source job
  directory** (known from the manifest's `run.job_directory`), or **onto
  the input manifest itself**. Existing files are never overwritten
  without `--overwrite`.
* Exit codes: `0` report produced (classification is data, not exits —
  NOT_ASSESSABLE is still a successful evaluation); `2` usage / I/O error.
* A human-readable summary is printed alongside the JSON report.
* No network access, no subprocesses.

## 3. Finding vocabulary (unchanged from P1.1/P1.2)

| Result | Meaning |
|---|---|
| `OK` | Evidence satisfies the check |
| `INCONSISTENT` | Evidence exists but contradicts other evidence |
| `INCOMPLETE` | Evidence is missing, malformed or insufficient |
| `INFORMATIONAL` | Noteworthy condition; not itself a failure |
| `SKIPPED` | Check intentionally not applicable |

Missing-required-artifact evidence is always an INCOMPLETE finding in
`artifacts.required_findings`, kept strictly separate from contradictory
evidence found by the cross-checks (`cross_checks[*].classification ==
INCONSISTENT`). Optional artifacts that are absent never produce findings.

## 4. Validation layers

1. **Level 1 — not assessable.** The input is not valid JSON, not an
   object, carries an unsupported/missing `schema` or `manifest_version`,
   or lacks a required top-level field
   (`schema, manifest_version, run, source, artifacts, completion,
   cross_checks, summary`). Result: a `NOT_ASSESSABLE` report (exit 0)
   with the reason in `errors` and `manifest_findings`. Nothing about the
   run is inferred.
2. **Level 2 — usable with gaps.** Structural problems inside an otherwise
   readable manifest (wrong types, duplicate/unknown CC ids, missing
   CC1–CC16, artifact entries with invalid `status`/`sha256`/types,
   contradictory terminal-marker flags, invalid `provenance_verification`,
   `run`/`source`/`artifacts`/`completion`/`summary`/`errors`/`warnings`
   being null or the wrong JSON type, malformed entries inside the
   `artifacts`/`cross_checks` arrays, …). Result: `manifest_findings[]`
   classified INCOMPLETE; they feed the aggregation policy. Every nested
   structure that validation inspects is handled defensively in report
   assembly, so malformed level-2 input always yields a valid
   `terramind.pipeline_qa/1` report (with `verdict: null`) — the evaluator
   never crashes, and non-hashable values (lists, dicts) can never reach a
   set/dict lookup unsanitized.

## 5. Aggregation policy (`terramind.pipeline_qa/1 aggregation v1`)

The report carries the decision trace in `aggregation{}` so the
classification is auditable. All evaluation inputs are:

* `has_contradiction` — any CC finding is INCONSISTENT, or
  `terminal_state == "conflict"`, or a level-2 finding reports
  `TERMINAL_STATE_CONTRADICTION`.
* `has_missing_mandatory_evidence` — any required-artifact finding, any CC
  INCOMPLETE finding, any level-2 manifest finding, a partial collection
  (`summary.collection_status == "partial"` or non-empty top-level
  `errors`), an unknown run mode, or `terminal_state == "unknown"`.

| has_contradiction | has_missing | Classification |
|---|---|---|
| no | no | `EVIDENCE_CONSISTENT` |
| no | yes | `EVIDENCE_INCOMPLETE` |
| yes | no | `EVIDENCE_INCONSISTENT` |
| yes | yes | `EVIDENCE_MIXED` |
| level-1 validation failed | — | `NOT_ASSESSABLE` |

Hard rules (enforced in code and tests):

* Contradictory evidence is never described as consistent.
* Missing or malformed mandatory evidence is never described as complete.
* A partial collection is never described as fully assessed.
* INFORMATIONAL and SKIPPED findings never independently cause failure.
* An unknown run mode is handled conservatively (at best
  EVIDENCE_INCOMPLETE).
* Unverified provenance is reported honestly and never fabricated; it is
  informational and does not by itself fail an otherwise consistent run.
* **QC BLOCKED is surfaced as a release-blocking finding**
  (`release_blocking_findings[]`, code `QC_BLOCKED`) independently of the
  evidence classification — e.g. a demo run with QC BLOCKED and consistent
  package records classifies EVIDENCE_CONSISTENT *and* is flagged
  release-blocking. The same applies to `TERMINAL_MARKER_CONFLICT`.
* `video_rendered: false` and `youtube_uploaded: false` are reported as
  current production limitations (informational findings), never as proof
  the pipeline failed.

## 6. Report schema (`terramind.pipeline_qa/1`)

| Field | Meaning |
|---|---|
| `schema`, `report_version` | `terramind.pipeline_qa/1`, `1` |
| `generator` | tool name + version |
| `report_generated_at_utc` | collection time — the ONLY non-deterministic field (isolated by design) |
| `input_manifest` | `path`, `sha256` of the exact input bytes, `schema`, `manifest_version`, `manifest_generated_at_utc` |
| `run` | `job_id`, `episode_id`, `mode`, `mode_class`, `topic`, `pillar`, `job_directory` (passthrough) |
| `collection_status` | `complete` / `partial` / `unknown` |
| `artifacts` | `total`, `required`, `counts`, `required_findings[]` |
| `cross_checks` | CC1–CC16 with `result` and uppercase `classification` |
| `manifest_findings` | level-2 validation findings (INCOMPLETE) |
| `evidence_classification` | one of the five classifications |
| `aggregation` | classification trace (policy id, booleans, counts) |
| `release_blocking_findings` | e.g. `QC_BLOCKED`, `TERMINAL_MARKER_CONFLICT` |
| `informational_findings` | limitations, provenance note, CC informationals (sorted by code) |
| `provenance` | commit/branch/worktree/verification as recorded (never upgraded) |
| `warnings`, `errors` | manifest warnings + evaluator-added findings |
| `verdict` | always `null` |
| `verdict_note` | explicit non-P0-verdict explanation |

Determinism: apart from `report_generated_at_utc`, the report is a pure
function of the input manifest bytes. Artifacts findings are sorted by
`artifact_id`, cross-checks keep the manifest's CC order, informational
findings are sorted by code; repeated evaluation of identical inputs with
identical `report_generated_at_utc` yields byte-identical output.

## 7. Safety guarantees

* Input manifest is never modified (read via `read_bytes`; a test hashes it
  before/after).
* Output is written only to the explicit `--output`; never inside the
  source job directory; never onto the input manifest; never over an
  existing file without `--overwrite`.
* No execution, no subprocess, no network, no database.
* Malformed nested manifest structures degrade to INCOMPLETE findings;
  level-1 (not assessable) is limited to unreadable/invalid JSON,
  unsupported schema/version, or missing top-level fields.
* `terramind.runmanifest/1` is not modified; `terramind.qa/1` semantics
  are not imported, called or altered (a P0 guard test asserts the P0
  schema and a clean-suite verdict).

## 8. Known limitations

* Quality of the assessment is bounded by the quality of the input
  manifest; P1.3 validates structure but cannot detect a *plausible but
  wrong* manifest (e.g. hand-crafted hashes).
* `job_directory` path safety for `--output` relies on the manifest's
  recorded path being honest.
* Demo/production detection is inherited from the manifest; when the mode
  is unknown the engine is conservative but cannot enforce mode-specific
  expectations.
* Timestamps are filesystem/artifact metadata, useful for audit trails, not
  for precise run timing.
* QC BLOCKED is surfaced, not adjudicated; publication remains impossible
  by construction in this codebase (`video_rendered`/`youtube_uploaded`
  are always `false`).
* The mapping from these findings onto `terramind.qa/1` verdicts — if any —
  is a separate, reviewed decision (P1.5), not this phase.
