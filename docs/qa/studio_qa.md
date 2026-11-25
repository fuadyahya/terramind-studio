# TerraMind / Curiosity Lab — Studio QA Integration (`terramind.studio_qa/1`)

**P1.4.** Implemented by `scripts/studio_qa.py`. Offline, deterministic,
read-only consolidation of the two independent QA tracks into one
evidence envelope:

```
 Code QA (terramind.qa/1, scripts/qa_report.py) ─────┐
                                                      ├──►  Studio QA
 Pipeline QA (terramind.pipeline_qa/1,               │      Integration
              scripts/pipeline_qa.py) ───────────────┘
```

The Studio QA report is a **consolidated evidence envelope, NOT a new
release-verdict engine**. It never runs pytest, never executes or imports
the production pipeline, and never calls an LLM, TTS, FFmpeg, network,
database or publishing service.

> **`verdict` is always `null`.** This report introduces no combined
> PASS/FAIL/INCOMPLETE verdict. Mapping the two tracks onto a final
> `terramind.qa/1` verdict is reserved for a separately reviewed phase
> (**P1.5**) and is deliberately out of scope here.

## 1. Independent QA tracks (frozen interfaces)

| Track | Schema | Produced by | What is preserved |
|---|---|---|---|
| Code QA | `terramind.qa/1` | `scripts/qa_report.py` (P0) | Original `verdict` (`PASS`/`FAIL`/`INCOMPLETE`), suite counts, gates/diagnosis presence, Python/git metadata |
| Pipeline QA | `terramind.pipeline_qa/1` | `scripts/pipeline_qa.py` (P1.3) | Original `evidence_classification`, findings, `release_blocking_findings`, `informational_findings`, provenance limitations, and the fact that Pipeline QA's own `verdict` is `null` |

P0, P1.1, P1.2 and P1.3 are frozen for this phase: `terramind.qa/1`,
`terramind.pipeline_qa/1`, `terramind.runmanifest/1` and
`terramind.artifact_contract/1` are consumed, never modified.

Independence rules enforced by this integration:

* A passing Code QA suite is unit-test evidence, never proof of pipeline
  quality. `EVIDENCE_CONSISTENT` is never reinterpreted as release-ready
  or as a production PASS.
* One clean track never masks problems in the other track. Both tracks'
  results are always preserved verbatim (or flagged invalid).
* No combined verdict is computed, hinted at, or leaked into the report.
  An unsupported `verdict` value in the Code QA input is preserved raw in
  `verdict_raw` and flagged; it is never normalized into `PASS`.
* `QC BLOCKED` stays release-blocking in the Pipeline QA track,
  independently of the Code QA verdict.
* Unverified provenance stays unverified; it is preserved, never upgraded.

## 2. Inputs

Two already-produced reports are consumed (both read-only, never
modified, never regenerated):

* `--code-qa PATH` — a `terramind.qa/1` document.
* `--pipeline-qa PATH` — a `terramind.pipeline_qa/1` document.

Both flags are optional. A track whose flag is omitted — or whose path
does not exist — is reported as `MISSING` with an explicit finding; it is
never treated as a pass, and the run still produces a report (exit 0).
This is the documented mode for missing inputs.

## 3. Input validation

Both documents are validated **strictly and defensively**:

* top-level JSON object check (unreadable/invalid JSON ⇒ track `INVALID`,
  never a crash);
* `schema` and (Pipeline QA) `report_version` check;
* required field presence and types (`verdict`, `run_id`, `suite` counts,
  `artifacts`, `aggregation`, `provenance`, …);
* enum checks: Code QA `verdict ∈ {PASS, FAIL, INCOMPLETE}`; Pipeline QA
  `evidence_classification ∈ {EVIDENCE_CONSISTENT, EVIDENCE_INCONSISTENT,
  EVIDENCE_INCOMPLETE, EVIDENCE_MIXED, NOT_ASSESSABLE}`,
  `collection_status ∈ {complete, partial, unknown}`,
  `provenance_verification ∈ {verified, unverified, unknown}`;
* nested structure checks: `suite`, `gates`, `diagnosis`, `repair`,
  `artifacts`, `run`, `provenance`, `aggregation`,
  `cross_checks`, `manifest_findings`, `release_blocking_findings`,
  `informational_findings`, `warnings`, `errors` must be the right JSON
  types; malformed or null nested structures produce findings, never
  exceptions;
* Pipeline QA `verdict` must be `null` — a non-null value is flagged
  (`PIPELINE_QA_VERDICT_NOT_NULL`) and the track is `INVALID`;
* duplicate/oversized content is never embedded; Pipeline QA finding
  lists are summarized by **count and code**, not copied wholesale.

Validation findings are classified `INCOMPLETE` (the P1.1 vocabulary).
A track is `VALID` only when it has zero findings. `MISSING` is used when
no usable input exists. There is no "silently normalized" state.

## 4. CLI

```bash
python scripts/studio_qa.py \
  [--code-qa path/to/code_qa.json] \
  [--pipeline-qa path/to/pipeline_qa.json] \
  --output path/to/studio_qa.json [--overwrite]
```

* `--output` — required. **Never** overwritten without `--overwrite`;
  **never** written onto either input file; **never** written anywhere
  inside a source report directory (the directory containing either
  input report, at any depth).
* Inputs are opened read-only; they are byte-identical after the run.
* A machine-readable JSON report is written; a concise human-readable
  summary is printed to stdout.
* pytest and the production pipeline are never executed implicitly.

Exit codes:

| Code | Meaning |
|---|---|
| `0` | Report produced. Track health is data (see `tracks.*.status` and `input_validation_findings`); even both-inputs-missing produces a report with exit 0 |
| `2` | Usage / I/O error (e.g. output unwritable, overwrite refused, output inside a source directory) |

## 5. Output schema (`terramind.studio_qa/1`)

| Field | Meaning |
|---|---|
| `schema`, `report_version` | `terramind.studio_qa/1`, `1` |
| `generator` | tool name + version |
| `report_generated_at_utc` | the ONLY non-deterministic field (isolated by design) |
| `inputs.code_qa` / `inputs.pipeline_qa` | `provided`, `path`, `sha256`, `size_bytes` — references to the exact input bytes |
| `tracks.code_qa.status` / `tracks.pipeline_qa.status` | `VALID` / `INVALID` / `MISSING` — the independent track status |
| `tracks.code_qa.summary` | `run_id`, `generated_at_utc`, `branch`, `commit`, `python`, preserved `verdict` (or `verdict_raw` when unsupported), compact `suite {passed,failed,skipped,duration_seconds}`, `gates_present`, `diagnosis_present` |
| `tracks.pipeline_qa.summary` | `run{job_id,mode,mode_class,job_directory}`, `collection_status`, `artifacts{total,required,required_findings_count,counts}`, preserved `evidence_classification` (or `evidence_classification_raw`), `verdict: null` (`verdict_raw` preserved for inspection), `release_blocking_codes`, `informational_codes`, `manifest_findings_count`, `provenance {commit,branch,provenance_verification,provenance_source}`, passthrough `warnings`/`errors` |
| `input_validation_findings[]` | `{track, code, field, detail, classification: "INCOMPLETE"}` |
| `integration_findings[]` | cross-track observations only: `INTEGRATION_COMMIT_MISMATCH` (INCONSISTENT — both commits present and different), `TRACKS_DISAGREE` (INFORMATIONAL — tracks do not corroborate; recorded, never reconciled), `CODE_PASS_PIPELINE_BLOCKED` (INFORMATIONAL — code PASS while pipeline release-blocking finding exists) |
| `warnings`, `errors` | passthrough/derived strings; nothing is dropped |
| `verdict` | **always `null`** |
| `verdict_note` | explicit non-P0-verdict explanation; mapping deferred to P1.5 |

Determinism: apart from `report_generated_at_utc`, the report is a pure
function of the two input byte streams. Repeated evaluation with the same
`now` yields byte-identical output.

## 6. Independent failure preservation

| Code QA | Pipeline QA | Result |
|---|---|---|
| PASS | EVIDENCE_CONSISTENT | both preserved; tracks VALID |
| FAIL | EVIDENCE_CONSISTENT | Code QA failure preserved; `TRACKS_DISAGREE` recorded; verdict stays `null` |
| PASS | EVIDENCE_INCONSISTENT | Pipeline QA inconsistency preserved; `TRACKS_DISAGREE` recorded |
| INCOMPLETE | EVIDENCE_CONSISTENT | Code QA incompleteness preserved |
| PASS | EVIDENCE_INCOMPLETE | Pipeline QA incompleteness preserved |
| missing | EVIDENCE_CONSISTENT | Code QA reported `MISSING`; pipeline preserved |
| PASS | missing | Pipeline QA reported `MISSING`; code preserved |
| invalid | valid | Invalid-input finding preserved; code/pipeline tracks never normalized |

No track's cleanliness upgrades, masks or downgrades the other track.

## 7. Safety guarantees

* Inputs are read-only and byte-identical after the run (tested).
* Output is written only to the explicit `--output`; existing files are
  never overwritten without `--overwrite`; output never lands inside a
  source report directory or onto an input file.
* No execution of pytest or the production pipeline, no subprocesses, no
  network, no database, no repair, no publishing.
* Frozen interfaces unchanged: no production code, settings, database or
  publishing configuration is touched; `scripts/qa_report.py`,
  `scripts/pipeline_qa.py`, `scripts/run_manifest.py`, the P1.1 contract,
  and the P1.3 evaluator are byte-identical to the base.

## 8. Known limitations

* The integration validates the **structure** of both reports; it cannot
  detect a plausible-but-wrong input document (e.g. hand-written
  `sha256`s). Honesty of the inputs is the producers' responsibility.
* `TRACKS_DISAGREE` is an informational observation, not an adjudication;
  it never changes either track's preserved result.
* Source-report-directory containment relies on resolving the *input*
  paths; it does not sandbox arbitrary symlinked output targets beyond
  what `Path.resolve()` provides.
* Provenance inside the Pipeline QA track remains whatever the collector
  recorded — this integration never verifies or upgrades it.
* No Python 3.10.12 run was used to build this; compatibility is by
  construction (stdlib-only, `from __future__ import annotations`).
  Verify on 3.10.12 on the owner host before relying on it there.

## 9. Why there is no final verdict yet

The P1.x architecture keeps verdict authority inside `terramind.qa/1`
and treats Pipeline QA as an evidence track precisely so that a green
test suite can never masquerade as a healthy pipeline (and vice versa).
Combining them requires a reviewed policy — weights, blocking rules,
QC BLOCKED semantics, human review — that does not exist yet and must
not be invented inside a consolidation tool. **That decision is P1.5's
alone.** Until then: `verdict: null`, always, everywhere in this report.
