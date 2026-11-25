# TerraMind / Curiosity Lab — Final Verdict Mapping (`terramind.final_qa/1`)

**P1.5.** Implemented by `scripts/final_qa.py`. Offline, deterministic,
read-only evaluation layer that consumes the Studio QA evidence envelope
(`terramind.studio_qa/1`, P1.4) and emits exactly one of three verdicts:

```
PASS | FAIL | INCOMPLETE
```

> **The final verdict is a quality-gate signal only.** It does not
> publish, upload or release anything. Auto-publish remains off; no
> component of P1.5 authorizes production release or video publishing.

```
P1.2 run_manifest ──► P1.3 pipeline_qa ──► P1.4 studio_qa ──► P1.5 final_qa
terramind.runmanifest/1   terramind.pipeline_qa/1  terramind.studio_qa/1   terramind.final_qa/1
```

P0–P1.4 are frozen inputs: no existing schema, report, script or test is
modified by P1.5.

## 1. CLI

```bash
python scripts/final_qa.py --studio-qa PATH --output PATH [--overwrite]
```

* `--studio-qa` — required; read-only input, never modified or regenerated.
* `--output` — required; never written onto the input file, never written
  anywhere inside the input report's directory (containment), never
  overwritten without `--overwrite`.
* Exit codes: `0` = report produced (the verdict is data — even an
  INCOMPLETE verdict from a missing/invalid input is a produced report);
  `2` = usage/I-O error (output collision, containment violation,
  overwrite refusal, unwritable output).
* A concise human-readable summary is printed.

A **missing input file** still produces a report: `verdict: INCOMPLETE`,
`input.validation_status: MISSING`, exit 0. An invalid JSON/schema input
likewise produces INCOMPLETE. A PASS is never emitted for missing,
malformed, unknown or untrusted evidence.

## 2. Input validation (level 1 — envelope)

The envelope must be a JSON object with `schema == "terramind.studio_qa/1"`
and `report_version == 1`. Level-1 failures (not valid JSON/object, wrong
schema/version, missing `generator`/`report_generated_at_utc`, non-null
envelope `verdict`, missing/malformed `tracks`, non-list
`input_validation_findings`/`integration_findings`/`warnings`/`errors`)
yield a valid `terramind.final_qa/1` report with verdict **INCOMPLETE** —
never PASS and never FAIL (a corrupt envelope cannot be trusted in either
direction; a verdict must be earned). Level-1 findings are recorded under
`input.level1_findings` and `incomplete_reasons`.

Level-2 (track summaries) are extracted defensively: wrong types inside
`suite`, `evidence_classification`, `collection_status`,
`release_blocking_findings`, `provenance` etc. become INCOMPLETE reasons,
never exceptions.

## 3. Decision policy — `terramind.final_qa/1 decision v1`

FAIL outranks INCOMPLETE. PASS requires every precondition.

### 3.1 FAIL (blocking evidence of failure)

| # | Condition | Reason code |
|---|---|---|
| F1 | Code QA `verdict == FAIL` (as preserved by P1.4; P0 fail-closed) | `FAIL_CODE_QA` |
| F2 | Pipeline QA carries release-blocking findings — includes `QC_BLOCKED` and `TERMINAL_MARKER_CONFLICT` (P1.3 surfaces these in `release_blocking_findings`) | `FAIL_RELEASE_BLOCKING` |
| F3 | Pipeline QA `evidence_classification ∈ {EVIDENCE_INCONSISTENT, EVIDENCE_MIXED}` (contradictory evidence; MIXED always contains a contradiction) | `FAIL_PIPELINE_CONTRADICTORY_EVIDENCE` |

### 3.2 INCOMPLETE (no blocking failure, but evidence insufficient)

| # | Condition | Reason code |
|---|---|---|
| I1 | `tracks.code_qa` / `tracks.pipeline_qa` status `MISSING` | `INCOMPLETE_*_MISSING` |
| I2 | Track status `INVALID`, or track absent/unknown in the envelope | `INCOMPLETE_*_TRACK_INVALID` |
| I3 | Code verdict `INCOMPLETE` | `INCOMPLETE_CODE_QA_VERDICT` |
| I4 | Code verdict missing/unknown (e.g. `PASSIFY`) — never normalized | `INCOMPLETE_CODE_QA_VERDICT_UNKNOWN` |
| I5 | Pipeline evidence `EVIDENCE_INCOMPLETE` or `NOT_ASSESSABLE` | `INCOMPLETE_PIPELINE_QA_EVIDENCE` |
| I6 | Pipeline evidence classification missing/unknown — never normalized | `INCOMPLETE_PIPELINE_QA_CLASSIFICATION_UNKNOWN` |
| I7 | Pipeline `collection_status` `partial` or `unknown` | `INCOMPLETE_PIPELINE_COLLECTION` |
| I8 | Pipeline `artifacts.required_findings_count > 0` | `INCOMPLETE_PIPELINE_REQUIRED_EVIDENCE` |
| I9 | Studio QA envelope carries input validation findings | `INCOMPLETE_STUDIO_QA_VALIDATION_FINDINGS` |
| I10 | Studio QA envelope carries errors | `INCOMPLETE_STUDIO_QA_ERRORS` |
| I11 | `INTEGRATION_COMMIT_MISMATCH` (code and pipeline produced from different or unknown revisions — evidence not coherent) | `INCOMPLETE_COMMIT_MISMATCH` |
| I12 | Provenance `provenance_verification != "verified"` (strict release policy; see §5) | `INCOMPLETE_PROVENANCE_NOT_VERIFIED` |
| I13 | Any level-2 summary problem not covered above (e.g. non-integer suite counts, malformed provenance value) | `CODE_QA_*` / `PIPELINE_QA_*` |

### 3.3 PASS — all preconditions required

1. Envelope passes level-1 validation (§2).
2. `tracks.code_qa.status == "VALID"` and summary verdict `PASS`.
3. `tracks.pipeline_qa.status == "VALID"` and evidence classification
   `EVIDENCE_CONSISTENT`.
4. Pipeline `collection_status == "complete"`.
5. No release-blocking findings (QC not BLOCKED).
6. Pipeline `artifacts.required_findings_count == 0`.
7. No `INTEGRATION_COMMIT_MISMATCH`.
8. `provenance_verification == "verified"`.
9. No input validation findings, no blocking evidence, no incomplete reasons.

### 3.4 Decision table (examples)

| Code QA | Pipeline evidence | QC | Provenance | Final |
|---|---|---|---|---|
| PASS | EVIDENCE_CONSISTENT | not BLOCKED | verified | **PASS** |
| PASS | EVIDENCE_CONSISTENT | not BLOCKED | unverified / unknown | **INCOMPLETE** (I12) |
| FAIL | EVIDENCE_CONSISTENT | clean | verified | **FAIL** (F1) |
| PASS | EVIDENCE_INCONSISTENT | clean | verified | **FAIL** (F3) |
| PASS | EVIDENCE_MIXED | clean | verified | **FAIL** (F3) |
| PASS | EVIDENCE_INCOMPLETE | clean | verified | **INCOMPLETE** (I5) |
| PASS | NOT_ASSESSABLE | clean | verified | **INCOMPLETE** (I5) |
| INCOMPLETE | EVIDENCE_CONSISTENT | clean | verified | **INCOMPLETE** (I3) |
| PASS | EVIDENCE_CONSISTENT | **QC_BLOCKED** | verified | **FAIL** (F2) |
| PASS | EVIDENCE_CONSISTENT | TERMINAL_MARKER_CONFLICT | verified | **FAIL** (F2) |
| FAIL | EVIDENCE_INCONSISTENT | QC_BLOCKED | unverified | **FAIL** (F1+F2+F3; incomplete reasons still listed) |
| (missing) | EVIDENCE_CONSISTENT | clean | verified | **INCOMPLETE** (I1/I2) |
| PASS | (missing) | UNKNOWN | n/a | **INCOMPLETE** (I1/I2) |
| garbage JSON | — | — | — | **INCOMPLETE** (level 1) |

### 3.5 FAIL vs INCOMPLETE

* **FAIL** = reliable, blocking evidence that something demonstrably
  failed (a failed suite/gate/diagnosis, a release-blocking pipeline
  condition, or contradictory pipeline evidence).
* **INCOMPLETE** = no reliable blocking failure, but the evidence cannot
  support certifying anything: it is missing, malformed, unknown,
  partial, or untrusted (including wrong-revision input pairing and
  unverified provenance).
* A merely-informative residue (see §6) never yields FAIL by itself.

## 4. QC BLOCKED

QC BLOCKED is a **release-blocking condition** (F2), preserved from
Pipeline QA `release_blocking_findings`. It is reported in
`qc_gate.status = "BLOCKED"` with the exact release-blocking codes.
QC BLOCKED never yields PASS, even when Code QA passes and Pipeline QA
evidence is consistent. QC BLOCKED is preserved, never adjudicated or
rewritten by this tool.

`qc_gate.status` is `NOT_BLOCKED` when Pipeline QA is present and clean,
and `UNKNOWN` when no pipeline QA summary is available.

## 5. Provenance policy (`release policy P1.5-v1`)

PASS requires `provenance_verification == "verified"`. `unverified` or
`unknown` provenance yields **INCOMPLETE** (`INCOMPLETE_PROVENANCE_NOT_VERIFIED`);
provenance is never silently upgraded, and its raw status is preserved in
`provenance`.

Honest consequence for this repository's current state: the P1.2 collector
has no provenance-verification source and always records `unverified`, so
**no pipeline release can currently PASS P1.5** until a verified
provenance mechanism exists. This is deliberate, fail-closed, and
documented; weakening it requires a separately reviewed policy change, not
a code tweak. If verified provenance exists (synthetic fixtures, future
tooling), PASS is reachable — see §3.4.

## 6. TRACKS_DISAGREE and informational observations

`TRACKS_DISAGREE` (from P1.4) is **INFORMATIONAL** and never blocking.
Under this policy it is always subsumed: disagreement means either Code
QA is not PASS (I3/I4/F1), or pipeline evidence is not CONSISTENT
(F3/I5/I6), both fully handled by track-level rules. It is preserved in
`informational_observations` and never counted toward FAIL or any
incomplete reason of its own.

All informational integration findings (e.g. `TRACKS_DISAGREE`,
`CODE_PASS_PIPELINE_BLOCKED`) are carried into
`informational_observations` verbatim; they never influence the verdict.

`INTEGRATION_COMMIT_MISMATCH` (classification INCONSISTENT) is **not**
treated as blocking: different revisions do not prove failure, but they
make the pair untrusted, so it yields INCOMPLETE (I11).

## 7. Output schema (`terramind.final_qa/1`)

| Field | Meaning |
|---|---|
| `schema`, `report_version` | `terramind.final_qa/1`, `1` |
| `evaluator` | `{name: "scripts/final_qa.py", version}` |
| `evaluation_generated_at_utc` | the ONLY non-deterministic field (isolated by design) |
| `policy` | `terramind.final_qa/1 decision v1` |
| `input` | `{path, sha256, size_bytes, schema, report_version, report_generated_at_utc, validation_status (VALID|INVALID|MISSING), level1_findings}` |
| `tracks.code_qa` / `tracks.pipeline_qa` | `{status, summary}` — status preserved from the envelope; summary preserved **verbatim** (compact references, not raw logs) |
| `studio_qa_findings` | `{input_validation_findings, integration_findings}` preserved verbatim — nothing discarded |
| `qc_gate` | `{status: BLOCKED\|NOT_BLOCKED\|UNKNOWN, release_blocking_codes}` |
| `provenance` | `{verification, policy, commit, branch, provenance_source}` — never upgraded |
| `code_qa` | `{status, verdict, suite}` (compact extraction) |
| `pipeline_qa` | `{status, evidence_classification, collection_status, release_blocking_codes, required_findings_count}` |
| `verdict` | **`PASS` \| `FAIL` \| `INCOMPLETE`** — the only verdict field |
| `blocking_reasons[]` | FAIL evidence, `{code, source, detail, classification: BLOCKING}` |
| `incomplete_reasons[]` | INCOMPLETE evidence, `{code, source, detail, classification: INCOMPLETE}` |
| `informational_observations[]` | informational notes, `{code, source, detail, classification: INFORMATIONAL}` |
| `errors`, `warnings` | derived human/machine strings; nothing dropped |
| `verdict_note` | explicit statement that the verdict is not a publish authorization |

Determinism: apart from `evaluation_generated_at_utc`, the report is a
pure function of the input bytes. Repeated evaluation with identical
`now` is byte-identical.

There is intentionally **no** `success` / `release_ready` /
`release_authorized` field: the verdict is the single machine-readable
gate outcome, and it cannot be mistaken for production completion.

## 8. Safety

* Inputs read-only and byte-identical after evaluation (tested).
* Output collision (onto input) and containment (inside input directory)
  refused; existing output never overwritten without `--overwrite`;
  `--overwrite` explicit.
* No pytest/pipeline execution, no subprocesses, no network, no
  database, no repair, no publishing, no LLM/TTS/FFmpeg.
* P0–P1.4 files, schemas, and settings are byte-identical to the base;
  the production pipeline is never touched.

## 9. Known limitations

* Structure is validated; a plausible-but-wrong envelope (forged hashes,
  forged verdicts with correct shape) cannot be detected.
* `TRACKS_DISAGREE` is observed, never resolved — reconciliation is a
  human/P1.5+ concern.
* PASS is currently unreachable for real pipeline runs because provenance
  is always `unverified` today (§5). This is fail-closed by design.
* Final verdict ≠ publish authorization; publishing remains
  human-gated and out of scope.
* No Python 3.10.12 run was used to build this tool; compatibility is by
  construction (stdlib-only, `from __future__ import annotations`).
  Verify on 3.10.12 on the owner host before relying on it there.
