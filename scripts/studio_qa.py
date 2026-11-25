#!/usr/bin/env python3
"""Consolidate Code QA (terramind.qa/1) and Pipeline QA
(terramind.pipeline_qa/1) reports into one Studio QA evidence envelope.

P1.4 scope: this tool NEVER runs pytest, never executes or imports the
production pipeline, never calls an LLM/TTS/FFmpeg/network/database and
never repairs anything. It reads two already-produced QA reports,
validates them defensively, and writes a compact consolidated report.

Both tracks remain INDEPENDENT:

  * Code QA (terramind.qa/1) keeps its own verdict (PASS / FAIL /
    INCOMPLETE) and suite counts. A passing Code QA suite is unit-test
    evidence, not proof of pipeline quality.
  * Pipeline QA (terramind.pipeline_qa/1) keeps its own evidence
    classification, findings, release-blocking findings, informational
    findings and provenance limitations. Its verdict stays null.
    EVIDENCE_CONSISTENT is never reinterpreted as release-ready or as a
    production PASS.

Nothing in this report is a combined PASS/FAIL/INCOMPLETE verdict. The
top-level ``verdict`` field is ALWAYS null; mapping these tracks onto
``terramind.qa/1`` verdicts is reserved for a separately reviewed phase
(P1.5).

Usage:
  python scripts/studio_qa.py [--code-qa PATH] [--pipeline-qa PATH] \\
      --output PATH [--overwrite]

Both --code-qa and --pipeline-qa are optional; when a track's input is
not supplied (or does not exist) the report still validates and records
it as MISSING, never as a pass. Exit codes: 0 = report produced
(validation findings are data, not exits); 2 = usage/I/O error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "terramind.studio_qa/1"
REPORT_VERSION = 1
GENERATOR = {"name": "scripts/studio_qa.py", "version": "1.0.0"}

CODE_QA_SCHEMA = "terramind.qa/1"
PIPELINE_QA_SCHEMA = "terramind.pipeline_qa/1"

CODE_QA_VERDICTS = {"PASS", "FAIL", "INCOMPLETE"}
EVIDENCE_CLASSIFICATIONS = {
    "EVIDENCE_CONSISTENT",
    "EVIDENCE_INCONSISTENT",
    "EVIDENCE_INCOMPLETE",
    "EVIDENCE_MIXED",
    "NOT_ASSESSABLE",
}
COLLECTION_STATUSES = {"complete", "partial", "unknown"}
PROVENANCE_VALUES = {"verified", "unverified", "unknown"}

F_INCONSISTENT = "INCONSISTENT"
F_INCOMPLETE = "INCOMPLETE"
F_INFORMATIONAL = "INFORMATIONAL"
F_SKIPPED = "SKIPPED"

TRACK_VALID = "VALID"
TRACK_INVALID = "INVALID"
TRACK_MISSING = "MISSING"

VERDICT_NOTE = (
    "This consolidated Studio QA report is an evidence envelope over two "
    "independent QA tracks. It is NOT a P0 verdict and NOT a release "
    "decision, and it deliberately introduces no combined PASS/FAIL/"
    "INCOMPLETE verdict. verdict is always null here; mapping these "
    "tracks onto terramind.qa/1 verdicts is reserved for a separately "
    "reviewed phase (P1.5)."
)


class StudioQAError(Exception):
    """Usage/I-O failure (exit code 2)."""


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _as_dict(value):
    return value if isinstance(value, dict) else None


def _as_list(value):
    return value if isinstance(value, list) else None


def _as_str(value):
    return value if isinstance(value, str) else None


def _count_int(value):
    """Return int for a real non-bool int >= 0, else None."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _enum(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def _finding(track, code, field, detail):
    return {"track": track, "code": code, "field": field,
            "detail": detail, "classification": F_INCOMPLETE}


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------

def load_input_bytes(path) -> bytes:
    return Path(path).read_bytes()


def _read_input(path):
    """Return (raw_bytes, sha256, size) or raise StudioQAError."""
    p = Path(path)
    if not p.is_file():
        raise StudioQAError(f"input report not found: {p}")
    raw = p.read_bytes()
    return raw, hashlib.sha256(raw).hexdigest(), len(raw)


def _parse_json_document(raw: bytes):
    data = json.loads(raw)
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# Track validation — Code QA (terramind.qa/1)
# ---------------------------------------------------------------------------

def _validate_code_qa(doc):
    """Validate a parsed terramind.qa/1 document defensively.

    Returns (findings, summary). Never raises on malformed content.
    """
    findings = []
    add = lambda code, field, detail: findings.append(
        _finding("code_qa", code, field, detail))

    if doc.get("schema") != CODE_QA_SCHEMA:
        add("CODE_QA_SCHEMA_MISMATCH", "schema",
            f"schema {doc.get('schema')!r} is not {CODE_QA_SCHEMA!r}")

    run_id = _as_str(doc.get("run_id"))
    if run_id is None:
        add("CODE_QA_RUN_ID_MISSING", "run_id",
            "run_id is missing or not a string")
    generated = _as_str(doc.get("generated_at_utc"))
    if generated is None:
        add("CODE_QA_GENERATED_AT_MISSING", "generated_at_utc",
            "generated_at_utc is missing or not a string")

    verdict_raw = doc.get("verdict")
    verdict = _enum(verdict_raw, CODE_QA_VERDICTS)
    if verdict_raw is None:
        add("CODE_QA_VERDICT_MISSING", "verdict",
            "verdict is missing or null")
    elif verdict is None:
        add("CODE_QA_VERDICT_UNKNOWN", "verdict",
            f"verdict {verdict_raw!r} is not one of {sorted(CODE_QA_VERDICTS)}")

    suite = doc.get("suite", None)
    suite_summary = None
    if suite is not None:
        suite_obj = _as_dict(suite)
        if suite_obj is None:
            add("CODE_QA_SUITE_NOT_OBJECT", "suite",
                f"suite is {type(suite).__name__}, expected object or null")
        else:
            suite_summary = {}
            for key in ("passed", "failed", "skipped"):
                value = _count_int(suite_obj.get(key))
                if key not in suite_obj:
                    add("CODE_QA_SUITE_COUNT_MISSING", f"suite.{key}",
                        f"suite is missing {key}")
                elif value is None:
                    add("CODE_QA_SUITE_COUNT_INVALID", f"suite.{key}",
                        f"suite.{key} {suite_obj.get(key)!r} is not a "
                        "non-negative integer")
                else:
                    suite_summary[key] = value
            duration = suite_obj.get("duration_seconds")
            if duration is not None and (
                    isinstance(duration, bool)
                    or not isinstance(duration, (int, float))
                    or duration != duration or duration < 0):
                add("CODE_QA_SUITE_DURATION_INVALID", "suite.duration_seconds",
                    f"duration_seconds {duration!r} is not a non-negative number or null")
            else:
                suite_summary["duration_seconds"] = duration

    for field in ("branch", "commit", "python"):
        value = doc.get(field)
        if value is not None and not isinstance(value, str):
            add("CODE_QA_STRING_FIELD_INVALID", field,
                f"{field} is not a string or null")
    for field in ("gates", "diagnosis", "repair", "artifacts"):
        value = doc.get(field)
        if value is not None and not isinstance(value, dict):
            add("CODE_QA_OBJECT_FIELD_INVALID", field,
                f"{field} is {type(value).__name__}, expected object or null")
    notes = doc.get("notes")
    if notes is not None and not isinstance(notes, list):
        add("CODE_QA_NOTES_NOT_LIST", "notes",
            "notes is not a list when present")

    summary = {
        "schema": CODE_QA_SCHEMA,
        "run_id": run_id,
        "generated_at_utc": generated,
        "branch": _as_str(doc.get("branch")),
        "commit": _as_str(doc.get("commit")),
        "python": _as_str(doc.get("python")),
        "verdict": verdict,
        "verdict_raw": verdict_raw if isinstance(verdict_raw, str) else (
            None if verdict_raw is None else repr(verdict_raw)),
        "suite": suite_summary,
        "gates_present": isinstance(doc.get("gates"), dict),
        "diagnosis_present": isinstance(doc.get("diagnosis"), dict),
        "notes": [str(n) for n in notes] if isinstance(notes, list) else [],
    }
    return findings, summary


# ---------------------------------------------------------------------------
# Track validation — Pipeline QA (terramind.pipeline_qa/1)
# ---------------------------------------------------------------------------

def _validate_pipeline_qa(doc):
    """Validate a parsed terramind.pipeline_qa/1 document defensively.

    Returns (findings, summary). Never raises on malformed content.
    """
    findings = []
    add = lambda code, field, detail: findings.append(
        _finding("pipeline_qa", code, field, detail))

    if doc.get("schema") != PIPELINE_QA_SCHEMA:
        add("PIPELINE_QA_SCHEMA_MISMATCH", "schema",
            f"schema {doc.get('schema')!r} is not {PIPELINE_QA_SCHEMA!r}")
    version = doc.get("report_version")
    if version != 1:
        add("PIPELINE_QA_REPORT_VERSION_UNSUPPORTED", "report_version",
            f"report_version {version!r} is not 1")

    generator = doc.get("generator")
    if not isinstance(generator, dict):
        add("PIPELINE_QA_GENERATOR_NOT_OBJECT", "generator",
            "generator is missing, null or not an object")
    elif not isinstance(generator.get("name"), str):
        add("PIPELINE_QA_GENERATOR_NAME_MISSING", "generator.name",
            "generator.name is missing or not a string")

    input_manifest = doc.get("input_manifest")
    if not isinstance(input_manifest, dict):
        add("PIPELINE_QA_INPUT_MANIFEST_MISSING", "input_manifest",
            "input_manifest is missing, null or not an object")

    generated = _as_str(doc.get("report_generated_at_utc"))
    if generated is None:
        add("PIPELINE_QA_GENERATED_AT_MISSING", "report_generated_at_utc",
            "report_generated_at_utc is missing or not a string")

    # --- artifacts block
    artifacts = _as_dict(doc.get("artifacts"))
    artifacts_summary = None
    if artifacts is None:
        add("PIPELINE_QA_ARTIFACTS_NOT_OBJECT", "artifacts",
            "artifacts is missing, null or not an object")
    else:
        total = _count_int(artifacts.get("total"))
        required = _count_int(artifacts.get("required"))
        if total is None:
            add("PIPELINE_QA_ARTIFACTS_TOTAL_INVALID", "artifacts.total",
                f"artifacts.total {artifacts.get('total')!r} is not a "
                "non-negative integer")
        if required is None:
            add("PIPELINE_QA_ARTIFACTS_REQUIRED_INVALID", "artifacts.required",
                f"artifacts.required {artifacts.get('required')!r} is not a "
                "non-negative integer")
        required_findings = _as_list(artifacts.get("required_findings"))
        if required_findings is None:
            add("PIPELINE_QA_REQUIRED_FINDINGS_INVALID",
                "artifacts.required_findings",
                "required_findings is missing, null or not a list")
            required_findings = []
        counts = artifacts.get("counts")
        if counts is not None and not isinstance(counts, dict):
            add("PIPELINE_QA_COUNTS_NOT_OBJECT", "artifacts.counts",
                "counts is not an object when present")
        artifacts_summary = {
            "total": total,
            "required": required,
            "required_findings_count": len(required_findings),
            "counts": counts if isinstance(counts, dict) else {},
        }

    collection = _enum(doc.get("collection_status"), COLLECTION_STATUSES)
    if collection is None:
        add("PIPELINE_QA_COLLECTION_STATUS_UNKNOWN", "collection_status",
            f"collection_status {doc.get('collection_status')!r} is not one of "
            f"{sorted(COLLECTION_STATUSES)}")

    # --- run block
    run = _as_dict(doc.get("run"))
    run_summary = None
    if run is None:
        add("PIPELINE_QA_RUN_NOT_OBJECT", "run",
            "run is missing, null or not an object")
    else:
        run_summary = {
            "job_id": _as_str(run.get("job_id")),
            "mode": _as_str(run.get("mode")),
            "mode_class": _as_str(run.get("mode_class")),
            "job_directory": _as_str(run.get("job_directory")),
        }

    # --- evidence classification
    classification_raw = doc.get("evidence_classification")
    classification = _enum(classification_raw, EVIDENCE_CLASSIFICATIONS)
    if classification is None:
        add("PIPELINE_QA_CLASSIFICATION_UNKNOWN", "evidence_classification",
            f"evidence_classification {classification_raw!r} is not one of "
            f"{sorted(EVIDENCE_CLASSIFICATIONS)}")

    # --- verdict must be null in pipeline QA
    pipeline_verdict = doc.get("verdict", "absent")
    if pipeline_verdict != "absent" and pipeline_verdict is not None:
        add("PIPELINE_QA_VERDICT_NOT_NULL", "verdict",
            f"pipeline QA verdict {pipeline_verdict!r} is not null; the "
            "pipeline QA report is an evidence envelope and must never "
            "carry a verdict")

    # --- find lists
    cross_checks = _as_list(doc.get("cross_checks"))
    if cross_checks is None:
        add("PIPELINE_QA_CROSS_CHECKS_NOT_LIST", "cross_checks",
            "cross_checks is missing, null or not a list")
        cross_checks = []
    manifest_findings = _as_list(doc.get("manifest_findings"))
    if manifest_findings is None:
        add("PIPELINE_QA_MANIFEST_FINDINGS_NOT_LIST", "manifest_findings",
            "manifest_findings is missing, null or not a list")
        manifest_findings = []
    release_blocking = _as_list(doc.get("release_blocking_findings"))
    if release_blocking is None:
        add("PIPELINE_QA_RELEASE_BLOCKING_NOT_LIST",
            "release_blocking_findings",
            "release_blocking_findings is missing, null or not a list")
        release_blocking = []
    informational = _as_list(doc.get("informational_findings"))
    if informational is None:
        add("PIPELINE_QA_INFORMATIONAL_NOT_LIST", "informational_findings",
            "informational_findings is missing, null or not a list")
        informational = []
    warnings = _as_list(doc.get("warnings"))
    if warnings is None:
        add("PIPELINE_QA_WARNINGS_NOT_LIST", "warnings",
            "warnings is missing, null or not a list")
        warnings = []
    errors = _as_list(doc.get("errors"))
    if errors is None:
        add("PIPELINE_QA_ERRORS_NOT_LIST", "errors",
            "errors is missing, null or not a list")
        errors = []

    release_blocking_codes = sorted(
        str(f.get("code")) for f in release_blocking
        if isinstance(f, dict) and f.get("code") is not None)
    informational_codes = sorted(
        str(f.get("code")) for f in informational
        if isinstance(f, dict) and f.get("code") is not None)

    aggregation = _as_dict(doc.get("aggregation"))
    if aggregation is None:
        add("PIPELINE_QA_AGGREGATION_NOT_OBJECT", "aggregation",
            "aggregation is missing, null or not an object")

    # --- provenance
    provenance = _as_dict(doc.get("provenance"))
    provenance_summary = None
    if provenance is None:
        add("PIPELINE_QA_PROVENANCE_NOT_OBJECT", "provenance",
            "provenance is missing, null or not an object")
    else:
        prov_verification = provenance.get("provenance_verification")
        if prov_verification is not None and prov_verification not in PROVENANCE_VALUES:
            add("PIPELINE_QA_PROVENANCE_VALUE_UNKNOWN",
                "provenance.provenance_verification",
                f"provenance_verification {prov_verification!r} is not one of "
                f"{sorted(PROVENANCE_VALUES)}")
        provenance_summary = {
            "commit": _as_str(provenance.get("commit")),
            "branch": _as_str(provenance.get("branch")),
            "provenance_verification": prov_verification
            if isinstance(prov_verification, str) else None,
            "provenance_source": _as_str(provenance.get("provenance_source")),
        }

    summary = {
        "schema": PIPELINE_QA_SCHEMA,
        "report_generated_at_utc": generated,
        "run": run_summary,
        "collection_status": collection,
        "artifacts": artifacts_summary,
        "evidence_classification": classification,
        "evidence_classification_raw": classification_raw
        if isinstance(classification_raw, str) else (
            None if classification_raw is None else repr(classification_raw)),
        "verdict": None,
        "verdict_raw": pipeline_verdict if isinstance(pipeline_verdict, str) else (
            None if pipeline_verdict in ("absent", None)
            else repr(pipeline_verdict)),
        "release_blocking_findings": release_blocking,
        "release_blocking_codes": release_blocking_codes,
        "informational_findings": informational,
        "informational_codes": informational_codes,
        "manifest_findings_count": len(manifest_findings),
        "cross_checks_count": len(cross_checks),
        "provenance": provenance_summary,
        "warnings": [str(w) for w in warnings],
        "errors": [str(e) for e in errors],
    }
    return findings, summary


# ---------------------------------------------------------------------------
# Track assembly (handles missing / unreadable / invalid inputs)
# ---------------------------------------------------------------------------

def _missing_track_report(track):
    return {
        "track": track,
        "status": TRACK_MISSING,
        "provided": False,
        "path": None,
        "sha256": None,
        "size_bytes": None,
        "findings": [],
        "summary": None,
    }


def _evaluate_track(track, path, validator):
    """Validate one input report. Returns a track entry dict. Never raises
    on bad content; raises StudioQAError only for unreadable files."""
    p = Path(path)
    entry = {
        "track": track,
        "status": TRACK_MISSING,
        "provided": True,
        "path": str(p),
        "sha256": None,
        "size_bytes": None,
        "findings": [],
        "summary": None,
    }
    if not p.is_file():
        if p.exists():
            entry["status"] = TRACK_INVALID
            entry["findings"] = [
                _finding(track, f"{track.upper()}_UNREADABLE", "path",
                         f"input report exists but is not a regular file: {p}")]
        else:
            entry["findings"] = [
                _finding(track, f"{track.upper()}_MISSING", "path",
                         f"input report file not found: {p}; the track is "
                         "reported MISSING and is never treated as a pass")]
        return entry
    try:
        raw, sha, size = _read_input(p)
    except OSError as exc:
        entry["status"] = TRACK_INVALID
        entry["findings"] = [
            _finding(track, f"{track.upper()}_UNREADABLE", "path",
                     f"input report cannot be read: {p} ({exc})")]
        return entry
    entry["sha256"] = sha
    entry["size_bytes"] = size

    try:
        doc = _parse_json_document(raw)
    except Exception as exc:
        entry["status"] = TRACK_INVALID
        entry["findings"] = [
            _finding(track, f"{track.upper()}_INVALID_JSON", "path",
                     f"input report is not valid JSON: {exc}")]
        return entry
    if doc is None:
        entry["status"] = TRACK_INVALID
        entry["findings"] = [
            _finding(track, f"{track.upper()}_NOT_OBJECT", "path",
                     "input report JSON top level is not an object")]
        return entry

    findings, summary = validator(doc)
    entry["summary"] = summary
    entry["findings"] = findings
    entry["status"] = TRACK_VALID if not findings else TRACK_INVALID
    return entry


# ---------------------------------------------------------------------------
# Cross-track integration findings
# ---------------------------------------------------------------------------

def _integration_findings(code_entry, pipeline_entry):
    findings = []

    def add(code, classification, detail):
        findings.append({"code": code,
                         "classification": classification,
                         "detail": detail})

    code_summary = code_entry.get("summary")
    pipeline_summary = pipeline_entry.get("summary")

    both_present = (code_entry["status"] in (TRACK_VALID, TRACK_INVALID)
                    and pipeline_entry["status"] in (TRACK_VALID, TRACK_INVALID))
    if not both_present:
        return findings

    code_commit = None
    if code_summary:
        code_commit = code_summary.get("commit")
    pipeline_commit = None
    provenance = (pipeline_summary or {}).get("provenance") or {}
    if isinstance(provenance, dict):
        pipeline_commit = provenance.get("commit")

    if (isinstance(code_commit, str) and isinstance(pipeline_commit, str)
            and code_commit and pipeline_commit
            and code_commit.lower() not in ("unknown", "nogit")
            and pipeline_commit.lower() != "unknown"
            and code_commit != pipeline_commit):
        add("INTEGRATION_COMMIT_MISMATCH", F_INCONSISTENT,
            f"code QA was produced on commit {code_commit!r} but Pipeline "
            f"QA provenance records commit {pipeline_commit!r}; the two "
            "inputs may come from different revisions — verify before "
            "combining them into any release decision")

    if (code_entry["status"] == TRACK_VALID
            and pipeline_entry["status"] == TRACK_VALID):
        code_verdict = code_summary.get("verdict") if code_summary else None
        evidence = (pipeline_summary or {}).get("evidence_classification")
        code_ok = code_verdict == "PASS"
        pipe_ok = evidence == "EVIDENCE_CONSISTENT"
        if code_ok != pipe_ok:
            add("TRACKS_DISAGREE", F_INFORMATIONAL,
                "the two tracks do not corroborate each other "
                f"(code verdict {code_verdict!r}, pipeline evidence "
                f"{evidence!r}). Both tracks are preserved independently; "
                "this report deliberately does not reconcile or resolve "
                "the disagreement.")

    release_codes = (pipeline_summary or {}).get("release_blocking_codes") or []
    if release_codes and code_entry["status"] == TRACK_VALID and (code_entry["summary"] or {}).get("verdict") == "PASS":
        add("CODE_PASS_PIPELINE_BLOCKED", F_INFORMATIONAL,
            "code QA passes while Pipeline QA reports release-blocking "
            f"finding(s) {', '.join(release_codes)}; the tracks are "
            "independent and the release-blocking finding is preserved "
            "in the pipeline_qa track, not in a combined verdict")

    return findings


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------

def build_report(code_entry, pipeline_entry, now: str | None = None) -> dict:
    now = now or _now_utc()

    input_findings = []
    for entry in (code_entry, pipeline_entry):
        input_findings.extend(entry["findings"])

    integration = _integration_findings(code_entry, pipeline_entry)

    errors = [f"{f['track']}: {f['code']}: {f['detail']}"
              for f in input_findings]
    errors.extend(f"integration: {f['code']}: {f['detail']}"
                  for f in integration
                  if f["classification"] == F_INCONSISTENT)

    report = {
        "schema": SCHEMA,
        "report_version": REPORT_VERSION,
        "generator": dict(GENERATOR),
        "report_generated_at_utc": now,
        "inputs": {
            "code_qa": {
                "provided": code_entry["provided"],
                "path": code_entry["path"],
                "sha256": code_entry["sha256"],
                "size_bytes": code_entry["size_bytes"],
            },
            "pipeline_qa": {
                "provided": pipeline_entry["provided"],
                "path": pipeline_entry["path"],
                "sha256": pipeline_entry["sha256"],
                "size_bytes": pipeline_entry["size_bytes"],
            },
        },
        "tracks": {
            "code_qa": {
                "status": code_entry["status"],
                "summary": code_entry["summary"],
            },
            "pipeline_qa": {
                "status": pipeline_entry["status"],
                "summary": pipeline_entry["summary"],
            },
        },
        "input_validation_findings": input_findings,
        "integration_findings": integration,
        "warnings": [f"{e['track']}: {w}"
                     for e in (code_entry, pipeline_entry)
                     if e.get("summary") for w in e["summary"].get("warnings", [])]
        + [f"code_qa: {n}" for n in
           ((code_entry.get("summary") or {}).get("notes") or [])],
        "errors": errors,
        "verdict": None,
        "verdict_note": VERDICT_NOTE,
    }
    return report


def evaluate_inputs(code_qa_path, pipeline_qa_path,
                    now: str | None = None) -> dict:
    code_entry = _missing_track_report("code_qa")
    if code_qa_path is not None:
        code_entry = _evaluate_track("code_qa", code_qa_path,
                                     _validate_code_qa)
    pipeline_entry = _missing_track_report("pipeline_qa")
    if pipeline_qa_path is not None:
        pipeline_entry = _evaluate_track("pipeline_qa", pipeline_qa_path,
                                         _validate_pipeline_qa)

    for entry in (code_entry, pipeline_entry):
        if entry["status"] == TRACK_MISSING and not entry["findings"]:
            entry["findings"] = [
                _finding(entry["track"], f"{entry['track'].upper()}_MISSING",
                         "path",
                         f"no {entry['track'].replace('_', ' ')} input was "
                         "supplied; the track is reported MISSING and is "
                         "never treated as a pass")]
    return build_report(code_entry, pipeline_entry, now=now)


def evaluate(code_qa_path, pipeline_qa_path,
             now: str | None = None) -> dict:
    """Evaluate both tracks and build the consolidated report."""
    return evaluate_inputs(code_qa_path, pipeline_qa_path, now=now)


def render_report(report: dict) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def _input_dirs(code_qa_path, pipeline_qa_path):
    dirs = []
    for p in (code_qa_path, pipeline_qa_path):
        if p is None:
            continue
        try:
            dirs.append(Path(p).resolve(strict=False).parent)
        except OSError:
            dirs.append(Path(p).absolute().parent)
    return dirs


def write_report(report: dict, output, code_qa_path, pipeline_qa_path,
                 overwrite: bool = False) -> Path:
    out = Path(output)
    out_real = out.resolve(strict=False)

    for p in (code_qa_path, pipeline_qa_path):
        if p is None:
            continue
        in_real = Path(p).resolve(strict=False)
        if out_real == in_real:
            raise StudioQAError(
                f"refusing to write the report over input {in_real}")

    for src_dir in _input_dirs(code_qa_path, pipeline_qa_path):
        if out_real == src_dir or src_dir in out_real.parents:
            raise StudioQAError(
                f"refusing to write the report inside a source report "
                f"directory: {out}")

    if out.exists() and not overwrite:
        raise StudioQAError(
            f"refusing to overwrite existing file: {out} (use --overwrite)")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_report(report), encoding="utf-8")
    except OSError as exc:
        raise StudioQAError(f"cannot write {out}: {exc}")
    return out


def _human_summary(report: dict) -> str:
    code = report["tracks"]["code_qa"]
    pipeline = report["tracks"]["pipeline_qa"]

    code_sum = code.get("summary") or {}
    pipeline_sum = pipeline.get("summary") or {}
    provenance = (pipeline_sum.get("provenance") or {})

    code_verdict = code_sum.get("verdict") if code_sum else None
    suite = (code_sum or {}).get("suite") or {}
    suite_text = (f"suite passed={suite.get('passed')} "
                  f"failed={suite.get('failed')} "
                  f"skipped={suite.get('skipped')}"
                  if suite else "suite absent")
    release_codes = pipeline_sum.get("release_blocking_codes") or []

    lines = [
        f"code QA: status={code['status']} verdict={code_verdict} "
        f"({suite_text})",
        f"pipeline QA: status={pipeline['status']} "
        f"evidence={pipeline_sum.get('evidence_classification')} "
        f"collection={pipeline_sum.get('collection_status')} "
        f"(job {(pipeline_sum.get('run') or {}).get('job_id')})",
        "release-blocking: "
        + (", ".join(release_codes) if release_codes else "none"),
        "provenance: "
        f"verification={provenance.get('provenance_verification')} "
        f"commit={provenance.get('commit')}",
        f"input validation findings: {len(report['input_validation_findings'])}; "
        f"integration findings: {len(report['integration_findings'])}",
        "note: verdict is always null in this report; final verdict mapping "
        "is reserved for P1.5",
    ]
    for finding in report["input_validation_findings"]:
        lines.append(
            f"  [{finding['track']}] {finding['code']}: {finding['detail']}")
    for finding in report["integration_findings"]:
        lines.append(
            f"  [integration] {finding['code']}: {finding['detail']}")
    for warning in report["warnings"]:
        lines.append(f"warning: {warning}")
    for error in report["errors"]:
        lines.append(f"error: {error}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Consolidate terramind.qa/1 (Code QA) and "
                    "terramind.pipeline_qa/1 (Pipeline QA) reports into a "
                    "terramind.studio_qa/1 evidence envelope. Both tracks "
                    "stay independent; verdict is always null. Never "
                    "executes pytest or the production pipeline; inputs "
                    "are read-only.")
    parser.add_argument("--code-qa", metavar="PATH",
                        help="path to a terramind.qa/1 report (read-only); "
                             "omit to record the track as MISSING")
    parser.add_argument("--pipeline-qa", metavar="PATH",
                        help="path to a terramind.pipeline_qa/1 report "
                             "(read-only); omit to record the track as MISSING")
    parser.add_argument("--output", required=True,
                        help="where to write the consolidated report "
                             "(never inside a source report directory, "
                             "never over an input without --overwrite)")
    parser.add_argument("--overwrite", action="store_true",
                        help="overwrite an existing --output file")
    args = parser.parse_args(argv)

    code_path = Path(args.code_qa) if args.code_qa else None
    pipeline_path = Path(args.pipeline_qa) if args.pipeline_qa else None

    try:
        report = evaluate(code_path, pipeline_path)
        out = write_report(report, args.output, code_path, pipeline_path,
                           overwrite=args.overwrite)
    except StudioQAError as exc:
        print(f"studio_qa: {exc}", file=sys.stderr)
        return 2

    print(_human_summary(report))
    print(f"report written: {out}")
    return 0
