#!/usr/bin/env python3
"""P1.3 - Deterministic Pipeline QA evidence evaluator.

Consumes a ``terramind.runmanifest/1`` document produced by
``scripts/run_manifest.py`` (P1.2) and emits a separate
``terramind.pipeline_qa/1`` report. This is an OFFLINE QA utility. It
never executes, imports or modifies the production pipeline; it never
calls an LLM, TTS, FFmpeg, the network or any database.

Verdict boundary
----------------
This evaluator NEVER issues PASS / FAIL / INCOMPLETE. ``verdict`` is
always ``null``. The evidence classification
(EVIDENCE_CONSISTENT | EVIDENCE_INCONSISTENT | EVIDENCE_INCOMPLETE |
EVIDENCE_MIXED | NOT_ASSESSABLE) is NOT a P0 verdict and is NOT a
release decision. Mapping Pipeline QA findings onto the existing
``terramind.qa/1`` system is reserved for P1.5. P0 is byte-identical.

Finding vocabulary (mirrors terramind.artifact_contract/1)
----------------------------------------------------------
INCONSISTENT  evidence exists but contradicts other evidence
INCOMPLETE    evidence is missing, malformed or insufficient
INFORMATIONAL noteworthy condition; not itself a failure
SKIPPED       check intentionally not applicable
OK            evidence satisfies the applicable check

Usage
-----
  python scripts/pipeline_qa.py --manifest path/to/run_manifest.json \\
      --output path/to/pipeline_qa.json [--overwrite]

Exit codes
----------
  0  a report was produced and written (classification is data, not exits)
  2  usage / I/O error (manifest missing/unreadable, output exists
     without --overwrite, output resolves inside the source job
     directory, output would overwrite the input manifest, unwritable
     output)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "terramind.pipeline_qa/1"
REPORT_VERSION = 1
GENERATOR = {"name": "scripts/pipeline_qa.py", "version": "1.0.0"}

MANIFEST_SCHEMA = "terramind.runmanifest/1"
MANIFEST_VERSION = 1

REQUIRED_TOP_LEVEL = ("schema", "manifest_version", "run", "source",
                      "artifacts", "completion", "cross_checks", "summary")
ARTIFACT_STATUS_ENUM = {
    "present", "zero_byte", "missing", "unreadable", "unsafe_path",
    "unsupported_type", "parse_error", "skipped", "not_applicable",
}
CC_RESULT_ENUM = {"ok", "inconsistent", "incomplete", "informational", "skipped"}
CC_ID_RE = re.compile(r"^CC([0-9]{1,2})$")
TERMINAL_STATES = {"complete", "failed", "conflict", "unknown"}
MODE_CLASSES = {"demo", "production", "unknown"}
PROVENANCE_VALUES = {"verified", "unverified", "unknown"}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Evidence classifications (NOT P0 verdicts).
EVIDENCE_CONSISTENT = "EVIDENCE_CONSISTENT"
EVIDENCE_INCONSISTENT = "EVIDENCE_INCONSISTENT"
EVIDENCE_INCOMPLETE = "EVIDENCE_INCOMPLETE"
EVIDENCE_MIXED = "EVIDENCE_MIXED"
NOT_ASSESSABLE = "NOT_ASSESSABLE"
CLASSIFICATIONS = (EVIDENCE_CONSISTENT, EVIDENCE_INCONSISTENT,
                   EVIDENCE_INCOMPLETE, EVIDENCE_MIXED, NOT_ASSESSABLE)

# Finding result vocabulary (uppercase; matches contract semantics).
F_OK = "OK"
F_INCONSISTENT = "INCONSISTENT"
F_INCOMPLETE = "INCOMPLETE"
F_INFORMATIONAL = "INFORMATIONAL"
F_SKIPPED = "SKIPPED"

# CC result -> report classification
_RESULT_MAP = {
    "ok": F_OK,
    "inconsistent": F_INCONSISTENT,
    "incomplete": F_INCOMPLETE,
    "informational": F_INFORMATIONAL,
    "skipped": F_SKIPPED,
}

AGGREGATION_POLICY = "terramind.pipeline_qa/1 aggregation v1"

VERDICT_NOTE = ("This report is a Pipeline QA evidence assessment, NOT a P0 "
                "verdict. terramind.qa/1 and the P0 fail-closed policy are "
                "unchanged; verdict is always null here. Mapping Pipeline QA "
                "findings onto the P0 verdict system is reserved for P1.5.")


class PipelineQAError(Exception):
    """Fatal evaluator error (usage / I/O). Maps to exit code 2."""


class ManifestRejected(Exception):
    """Manifest could not be assessed at all (level-1 validation failure)."""


def _in_enum(value, enum) -> bool:
    """Hash-safe membership: non-str values are never in a str enum."""
    return isinstance(value, str) and value in enum


def _as_dict(value):
    return value if isinstance(value, dict) else None


def _as_list(value):
    return value if isinstance(value, list) else None


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Manifest loading (input is read-only)
# ---------------------------------------------------------------------------

def load_manifest_bytes(path):
    manifest_path = Path(path)
    try:
        raw = manifest_path.read_bytes()
    except FileNotFoundError:
        raise PipelineQAError(f"manifest not found: {manifest_path}")
    except OSError as exc:
        raise PipelineQAError(f"cannot read manifest {manifest_path}: {exc}")
    return raw


def parse_manifest(raw: bytes):
    try:
        manifest = json.loads(raw)
    except Exception as exc:
        raise ManifestRejected(f"manifest is not valid JSON: {exc}")
    if not isinstance(manifest, dict):
        raise ManifestRejected("manifest must be a JSON object")
    return manifest


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_manifest(manifest: dict) -> list[dict]:
    """Level-1 (fatal) validation raises ManifestRejected.

    Level-2 (non-fatal) problems are returned as manifest findings
    classified INCOMPLETE; they feed the aggregation policy but never
    crash the evaluator.
    """
    if not isinstance(manifest, dict):
        raise ManifestRejected("manifest must be a JSON object")

    missing = [key for key in REQUIRED_TOP_LEVEL if key not in manifest]
    if missing:
        raise ManifestRejected(
            "manifest is missing required top-level field(s): " + ", ".join(missing))

    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise ManifestRejected(
            f"unsupported manifest schema: {manifest.get('schema')!r} "
            f"(expected {MANIFEST_SCHEMA!r})")
    if manifest.get("manifest_version") != MANIFEST_VERSION:
        raise ManifestRejected(
            f"unsupported manifest_version: {manifest.get('manifest_version')!r} "
            f"(expected {MANIFEST_VERSION})")

    findings = []

    def finding(code, detail):
        findings.append({"code": code, "detail": detail,
                         "classification": F_INCOMPLETE})

    # ---- run
    run = manifest["run"]
    if not isinstance(run, dict):
        finding("RUN_NOT_OBJECT", "run must be an object")
        run = {}
    mode_class = run.get("mode_class")
    if not _in_enum(mode_class, MODE_CLASSES):
        finding("MODE_CLASS_UNKNOWN",
                f"mode_class {mode_class!r} is not one of {sorted(MODE_CLASSES)}; "
                "treating the run as unassessable-by-mode")
    job_id = run.get("job_id")
    if job_id is not None and not isinstance(job_id, str):
        finding("JOB_ID_TYPE", "run.job_id is not a string or null")
    if job_id is None:
        finding("JOB_ID_MISSING", "run.job_id is null; run identity unverifiable")

    # ---- artifacts
    artifacts = manifest["artifacts"]
    if not isinstance(artifacts, list) or not artifacts:
        finding("ARTIFACTS_NOT_LIST",
                "artifacts must be a non-empty list")
        artifacts = []
    seen_ids = set()
    for index, entry in enumerate(artifacts):
        label = f"artifacts[{index}]"
        if not isinstance(entry, dict):
            finding("ARTIFACT_ENTRY_NOT_OBJECT", f"{label} is not an object")
            continue
        artifact_id = entry.get("artifact_id")
        if not isinstance(artifact_id, str) or not artifact_id:
            finding("ARTIFACT_ID_INVALID", f"{label}.artifact_id missing or invalid")
            artifact_id = label
        else:
            if artifact_id in seen_ids:
                finding("ARTIFACT_ID_DUPLICATE", f"duplicate artifact_id {artifact_id!r}")
            seen_ids.add(artifact_id)
        if not isinstance(entry.get("relative_path"), str) or not entry["relative_path"]:
            finding("ARTIFACT_PATH_INVALID", f"{artifact_id}: relative_path missing")
        status = entry.get("status")
        if not _in_enum(status, ARTIFACT_STATUS_ENUM):
            finding("ARTIFACT_STATUS_INVALID",
                    f"{artifact_id}: status {status!r} is not a known artifact status")
        for flag in ("required", "present", "contract_required"):
            if not isinstance(entry.get(flag), bool):
                finding("ARTIFACT_FLAG_TYPE",
                        f"{artifact_id}: {flag} is not a boolean")
        size = entry.get("size_bytes")
        if size is not None and (isinstance(size, bool) or not isinstance(size, int)
                                 or size < 0):
            finding("ARTIFACT_SIZE_TYPE",
                    f"{artifact_id}: size_bytes {size!r} is not a non-negative integer or null")
        sha = entry.get("sha256")
        if sha is not None:
            if not isinstance(sha, str) or not SHA256_RE.match(sha):
                finding("ARTIFACT_SHA256_INVALID",
                        f"{artifact_id}: sha256 {sha!r} is not a lowercase 64-hex digest")
        elif status == "present":
            finding("ARTIFACT_SHA256_MISSING",
                    f"{artifact_id}: status is 'present' but sha256 is null")
        if entry.get("present") is True and status not in ("present", "zero_byte",
                                                           "parse_error"):
            finding("ARTIFACT_PRESENT_STATUS_MISMATCH",
                    f"{artifact_id}: present=true but status is {status!r}")
        if entry.get("present") is False and status == "present":
            finding("ARTIFACT_PRESENT_STATUS_MISMATCH",
                    f"{artifact_id}: present=false but status is 'present'")

    # ---- completion
    completion = manifest["completion"]
    if not isinstance(completion, dict):
        finding("COMPLETION_NOT_OBJECT", "completion must be an object")
        completion = {}
    terminal_state = completion.get("terminal_state")
    pkg_marker = completion.get("package_index_present")
    err_marker = completion.get("error_json_present")
    if not _in_enum(terminal_state, TERMINAL_STATES):
        finding("TERMINAL_STATE_INVALID",
                f"terminal_state {terminal_state!r} is not one of {sorted(TERMINAL_STATES)}")
    if not isinstance(pkg_marker, bool) or not isinstance(err_marker, bool):
        finding("TERMINAL_MARKER_TYPE",
                "package_index_present / error_json_present must be booleans")
    else:
        if pkg_marker and err_marker and terminal_state != "conflict":
            finding("TERMINAL_STATE_CONTRADICTION",
                    "both terminal markers are present but terminal_state is "
                    f"{terminal_state!r}, expected 'conflict'")
        if pkg_marker and not err_marker and terminal_state != "complete":
            finding("TERMINAL_STATE_CONTRADICTION",
                    "only package_index.json present but terminal_state is "
                    f"{terminal_state!r}, expected 'complete'")
        if err_marker and not pkg_marker and terminal_state != "failed":
            finding("TERMINAL_STATE_CONTRADICTION",
                    "only error.json present but terminal_state is "
                    f"{terminal_state!r}, expected 'failed'")
        if not pkg_marker and not err_marker and terminal_state != "unknown":
            finding("TERMINAL_STATE_CONTRADICTION",
                    f"no terminal markers but terminal_state is {terminal_state!r}, "
                    "expected 'unknown'")

    # ---- cross_checks
    cross_checks = manifest["cross_checks"]
    if not isinstance(cross_checks, list):
        finding("CROSS_CHECKS_NOT_LIST", "cross_checks must be a list")
        cross_checks = []
    seen_cc = {}
    for index, entry in enumerate(cross_checks):
        label = f"cross_checks[{index}]"
        if not isinstance(entry, dict):
            finding("CC_ENTRY_NOT_OBJECT", f"{label} is not an object")
            continue
        cc_id = entry.get("id")
        match = CC_ID_RE.match(cc_id) if isinstance(cc_id, str) else None
        if not match or not (1 <= int(match.group(1)) <= 16):
            finding("CC_ID_INVALID", f"{label}.id {cc_id!r} is not CC1..CC16")
        else:
            cc_id = f"CC{int(match.group(1))}"
            if cc_id in seen_cc:
                finding("CC_ID_DUPLICATE", f"duplicate cross-check {cc_id}")
            seen_cc[cc_id] = True
        if not _in_enum(entry.get("result"), CC_RESULT_ENUM):
            finding("CC_RESULT_INVALID",
                    f"{label}.result {entry.get('result')!r} is not one of "
                    f"{sorted(CC_RESULT_ENUM)}")
    expected = {f"CC{i}" for i in range(1, 17)}
    missing_cc = sorted(expected - set(seen_cc), key=lambda s: int(s[2:]))
    if missing_cc:
        finding("CC_MISSING",
                "cross_checks is missing: " + ", ".join(missing_cc))

    # ---- summary
    summary = manifest["summary"]
    if not isinstance(summary, dict):
        finding("SUMMARY_NOT_OBJECT", "summary must be an object")
        summary = {}
    collection_status = summary.get("collection_status")
    if not _in_enum(collection_status, {"complete", "partial"}):
        finding("COLLECTION_STATUS_INVALID",
                f"summary.collection_status {collection_status!r} is not "
                "'complete' or 'partial'")
    if not isinstance(summary.get("counts", {}), dict):
        finding("SUMMARY_COUNTS_INVALID", "summary.counts must be an object")
    if not isinstance(summary.get("errors", []), (list,)) and "errors" in summary:
        finding("SUMMARY_ERRORS_INVALID", "summary errors must be a list when present")

    # ---- source / provenance
    source = manifest["source"]
    if not isinstance(source, dict):
        finding("SOURCE_NOT_OBJECT", "source must be an object")
        source = {}
    provenance = source.get("provenance_verification")
    if not _in_enum(provenance, PROVENANCE_VALUES):
        finding("PROVENANCE_INVALID",
                f"provenance_verification {provenance!r} is not one of "
                f"{sorted(PROVENANCE_VALUES)}")
    if source.get("commit") not in ("unknown",) and not isinstance(source.get("commit"), str):
        finding("PROVENANCE_COMMIT_TYPE", "source.commit must be a string")

    errors = manifest.get("errors", [])
    if not isinstance(errors, list):
        finding("ERRORS_NOT_LIST", "top-level errors must be a list")
    warnings = manifest.get("warnings", [])
    if not isinstance(warnings, list):
        finding("WARNINGS_NOT_LIST", "top-level warnings must be a list")

    return findings


# ---------------------------------------------------------------------------
# Finding extraction and aggregation
# ---------------------------------------------------------------------------

_REQUIRED_BAD_STATUSES = {
    "missing", "zero_byte", "unreadable", "unsafe_path",
    "unsupported_type", "parse_error", "skipped",
}


def required_artifact_findings(manifest: dict) -> list[dict]:
    """Required-but-unusable artifact evidence, classified INCOMPLETE.

    A missing required artifact is kept strictly separate from evidence
    that exists but contradicts other evidence (see cross_checks).
    """
    findings = []
    artifacts = _as_list(manifest.get("artifacts")) or []
    for entry in artifacts:
        if not isinstance(entry, dict):
            continue
        if entry.get("required") is not True:
            continue
        status = entry.get("status")
        status_ok = _in_enum(status, ARTIFACT_STATUS_ENUM)
        status_bad = (status_ok and status in _REQUIRED_BAD_STATUSES) or not status_ok
        if status_bad:
            findings.append({
                "artifact_id": (entry.get("artifact_id")
                               if isinstance(entry.get("artifact_id"), str) else None),
                "relative_path": (entry.get("relative_path")
                                  if isinstance(entry.get("relative_path"), str) else None),
                "status": status if isinstance(status, str) else repr(status),
                "reason": (entry.get("reason") if isinstance(entry.get("reason"), str)
                           else ("status missing/invalid" if not status_ok else None)),
                "classification": F_INCOMPLETE,
            })
    findings.sort(key=lambda f: str(f["artifact_id"]))
    return findings


def cross_check_findings(manifest: dict) -> list[dict]:
    findings = []
    cross_checks = _as_list(manifest.get("cross_checks")) or []
    for entry in cross_checks:
        if not isinstance(entry, dict):
            continue
        cc_id = entry.get("id")
        result = entry.get("result")
        classification = (_RESULT_MAP.get(result) if isinstance(result, str) else None)             or F_INCOMPLETE
        findings.append({
            "id": cc_id if isinstance(cc_id, (str, int)) else repr(cc_id),
            "result": result if isinstance(result, str) else repr(result),
            "classification": classification,
            "detail": (entry.get("detail") if isinstance(entry.get("detail"), str)
                       else (None if entry.get("detail") is None
                             else repr(entry.get("detail")))),
        })
    return findings


def aggregate(manifest: dict, cc_findings: list[dict],
              required_findings: list[dict],
              manifest_findings: list[dict]) -> tuple[str, dict]:
    """Apply the documented aggregation policy (aggregation v1).

    Returns (evidence_classification, aggregation_trace).
    """
    run = manifest.get("run", {}) if isinstance(manifest.get("run"), dict) else {}
    completion = (manifest.get("completion")
                  if isinstance(manifest.get("completion"), dict) else {})
    summary = manifest.get("summary") if isinstance(manifest.get("summary"), dict) else {}

    mode_unknown = run.get("mode_class") == "unknown"
    collection_partial = (summary.get("collection_status") == "partial"
                          or bool(manifest.get("errors")))
    terminal_state = completion.get("terminal_state")

    has_contradiction = (
        any(f["classification"] == F_INCONSISTENT for f in cc_findings)
        or terminal_state == "conflict"
        or any(f["code"] == "TERMINAL_STATE_CONTRADICTION" for f in manifest_findings)
    )
    has_missing = (
        bool(required_findings)
        or any(f["classification"] == F_INCOMPLETE for f in cc_findings)
        or bool(manifest_findings)
        or collection_partial
        or mode_unknown
        or terminal_state == "unknown"
    )

    if has_contradiction and has_missing:
        classification = EVIDENCE_MIXED
    elif has_contradiction:
        classification = EVIDENCE_INCONSISTENT
    elif has_missing:
        classification = EVIDENCE_INCOMPLETE
    else:
        classification = EVIDENCE_CONSISTENT

    trace = {
        "policy": AGGREGATION_POLICY,
        "has_contradiction": has_contradiction,
        "has_missing_mandatory_evidence": has_missing,
        "collection_partial": collection_partial,
        "mode_unknown": mode_unknown,
        "terminal_state": terminal_state,
        "required_artifact_findings": len(required_findings),
        "manifest_findings": len(manifest_findings),
        "validation_failed": False,
    }
    return classification, trace


def _release_blocking(manifest: dict) -> list[dict]:
    findings = []
    qc = manifest.get("qc")
    if isinstance(qc, dict) and qc.get("status") == "BLOCKED":
        findings.append({
            "code": "QC_BLOCKED",
            "classification": F_INFORMATIONAL,
            "detail": ("09_quality_report.json status is BLOCKED: the run is "
                       "release-blocked for publication regardless of any other "
                       "evidence. This is reported, never overridden. P0 verdict "
                       "semantics are unchanged."),
        })
    completion = manifest.get("completion") if isinstance(manifest.get("completion"), dict) else {}
    if completion.get("terminal_state") == "conflict":
        findings.append({
            "code": "TERMINAL_MARKER_CONFLICT",
            "classification": F_INFORMATIONAL,
            "detail": ("Both package_index.json and error.json are present: "
                       "contradictory terminal evidence. No release decision can "
                       "be made from this run until a human resolves the conflict."),
        })
    return findings


def _informational(manifest: dict, cc_findings: list[dict]) -> list[dict]:
    findings = []
    pkg = manifest.get("package") if isinstance(manifest.get("package"), dict) else {}
    if pkg.get("video_rendered") is False:
        findings.append({
            "code": "PRODUCTION_LIMITATION_NO_VIDEO",
            "classification": F_INFORMATIONAL,
            "detail": ("video_rendered is false: no final MP4 exists. Reported as a "
                       "current production limitation, not as proof the pipeline failed."),
        })
    if pkg.get("youtube_uploaded") is False:
        findings.append({
            "code": "PRODUCTION_LIMITATION_NO_UPLOAD",
            "classification": F_INFORMATIONAL,
            "detail": ("youtube_uploaded is false: nothing was published. Reported as a "
                       "current production limitation, not as proof the pipeline failed."),
        })
    source = manifest.get("source") if isinstance(manifest.get("source"), dict) else {}
    provenance = source.get("provenance_verification")
    if provenance != "verified":
        findings.append({
            "code": "PROVENANCE_UNVERIFIED",
            "classification": F_INFORMATIONAL,
            "detail": (f"provenance_verification is {provenance!r}: the producing "
                       "commit/branch/worktree cannot be verified from artifacts. "
                       "Honestly reported; never fabricated."),
        })
    for cc in cc_findings:
        if cc["classification"] == F_INFORMATIONAL:
            findings.append({
                "code": cc["id"],
                "classification": F_INFORMATIONAL,
                "detail": cc.get("detail"),
            })
    findings.sort(key=lambda f: (str(f["code"]), str(f.get("detail"))))
    return findings


def _not_assessable_report(manifest_path, raw: bytes | None, errors: list[str],
                           now: str) -> dict:
    return {
        "schema": SCHEMA,
        "report_version": REPORT_VERSION,
        "generator": dict(GENERATOR),
        "report_generated_at_utc": now,
        "input_manifest": {
            "path": str(manifest_path),
            "sha256": hashlib.sha256(raw).hexdigest() if raw is not None else None,
            "schema": None,
            "manifest_version": None,
            "manifest_generated_at_utc": None,
        },
        "run": {"job_id": None, "episode_id": None, "mode": None,
                "mode_class": None, "topic": None, "pillar": None,
                "job_directory": None},
        "collection_status": "unknown",
        "artifacts": {"total": 0, "required": 0, "counts": {},
                      "required_findings": []},
        "cross_checks": [],
        "manifest_findings": [{"code": "MANIFEST_REJECTED",
                               "detail": err,
                               "classification": F_INCOMPLETE} for err in errors],
        "evidence_classification": NOT_ASSESSABLE,
        "aggregation": {"policy": AGGREGATION_POLICY,
                        "has_contradiction": False,
                        "has_missing_mandatory_evidence": True,
                        "collection_partial": True,
                        "mode_unknown": True,
                        "terminal_state": None,
                        "required_artifact_findings": 0,
                        "manifest_findings": len(errors),
                        "validation_failed": True},
        "release_blocking_findings": [],
        "informational_findings": [],
        "provenance": {"commit": None, "branch": None, "worktree_dirty": None,
                       "provenance_verification": None,
                       "provenance_source": None},
        "warnings": [],
        "errors": list(errors),
        "verdict": None,
        "verdict_note": VERDICT_NOTE,
    }


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------

def build_report(manifest: dict, raw: bytes, manifest_path,
                 now: str | None = None) -> dict:
    now = now or _now_utc()
    try:
        manifest_findings = validate_manifest(manifest)
    except ManifestRejected as exc:
        return _not_assessable_report(manifest_path, raw, [str(exc)], now)

    cc_findings = cross_check_findings(manifest)
    required_findings = required_artifact_findings(manifest)
    classification, trace = aggregate(manifest, cc_findings,
                                     required_findings, manifest_findings)

    run = _as_dict(manifest.get("run")) or {}
    source = _as_dict(manifest.get("source")) or {}
    summary = _as_dict(manifest.get("summary")) or {}
    completion = _as_dict(manifest.get("completion")) or {}

    artifacts = _as_list(manifest.get("artifacts")) or []
    required_count = sum(1 for a in artifacts
                         if isinstance(a, dict) and a.get("required") is True)

    raw_errors = manifest.get("errors")
    if isinstance(raw_errors, list):
        errors = list(raw_errors)
    elif raw_errors is None:
        errors = []
    else:
        errors = [repr(raw_errors)]
    errors.extend(f"{f['code']}: {f['detail']}" for f in manifest_findings)

    raw_warnings = manifest.get("warnings")
    if isinstance(raw_warnings, list):
        warnings = list(raw_warnings)
    elif raw_warnings is None:
        warnings = []
    else:
        warnings = [repr(raw_warnings)]

    job_directory = run.get("job_directory")
    if not isinstance(job_directory, str):
        job_directory = manifest.get("job_directory")
    if not isinstance(job_directory, str):
        job_directory = None

    counts = _as_dict(summary.get("counts")) or {}

    return {
        "schema": SCHEMA,
        "report_version": REPORT_VERSION,
        "generator": dict(GENERATOR),
        "report_generated_at_utc": now,
        "input_manifest": {
            "path": str(manifest_path),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "schema": manifest.get("schema"),
            "manifest_version": manifest.get("manifest_version"),
            "manifest_generated_at_utc": manifest.get("manifest_generated_at_utc"),
        },
        "run": {
            "job_id": run.get("job_id") if isinstance(run.get("job_id"), (str, type(None))) else repr(run.get("job_id")),
            "episode_id": run.get("episode_id") if isinstance(run.get("episode_id"), (str, type(None))) else repr(run.get("episode_id")),
            "mode": run.get("mode") if isinstance(run.get("mode"), (str, type(None))) else repr(run.get("mode")),
            "mode_class": run.get("mode_class") if isinstance(run.get("mode_class"), (str, type(None))) else repr(run.get("mode_class")),
            "topic": run.get("topic") if isinstance(run.get("topic"), (str, type(None))) else repr(run.get("topic")),
            "pillar": run.get("pillar") if isinstance(run.get("pillar"), (str, type(None))) else repr(run.get("pillar")),
            "job_directory": job_directory,
        },
        "collection_status": (summary.get("collection_status")
                              if isinstance(summary.get("collection_status"), str)
                              else "unknown"),
        "artifacts": {
            "total": len(artifacts),
            "required": required_count,
            "counts": counts,
            "required_findings": required_findings,
        },
        "cross_checks": cc_findings,
        "manifest_findings": manifest_findings,
        "evidence_classification": classification,
        "aggregation": trace,
        "release_blocking_findings": _release_blocking(manifest),
        "informational_findings": _informational(manifest, cc_findings),
        "provenance": {
            "commit": source.get("commit"),
            "branch": source.get("branch"),
            "worktree_dirty": source.get("worktree_dirty"),
            "provenance_verification": source.get("provenance_verification"),
            "provenance_source": source.get("provenance_source"),
        },
        "warnings": warnings,
        "errors": errors,
        "verdict": None,
        "verdict_note": VERDICT_NOTE,
    }


def evaluate_manifest_file(manifest_path, now: str | None = None) -> dict:
    raw = load_manifest_bytes(manifest_path)
    try:
        manifest = parse_manifest(raw)
    except ManifestRejected as exc:
        return _not_assessable_report(manifest_path, raw, [str(exc)],
                                      now or _now_utc())
    return build_report(manifest, raw, manifest_path, now=now)


def render_report(report: dict) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def write_report(report: dict, output, manifest_job_directory,
                 overwrite: bool = False) -> Path:
    if manifest_job_directory is not None and not isinstance(
            manifest_job_directory, (str, Path)):
        manifest_job_directory = None
    out = Path(output)
    out_real = out.resolve(strict=False)

    manifest_path = Path(report["input_manifest"]["path"]).resolve(strict=False)
    if out_real == manifest_path:
        raise PipelineQAError(
            f"refusing to write the report over the input manifest: {out}")

    if manifest_job_directory:
        job_real = Path(manifest_job_directory).resolve(strict=False)
        if out_real == job_real or job_real in out_real.parents:
            raise PipelineQAError(
                f"refusing to write the report inside the source job directory: {out}")

    if out.exists() and not overwrite:
        raise PipelineQAError(
            f"refusing to overwrite existing file: {out} (use --overwrite)")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_report(report), encoding="utf-8")
    except OSError as exc:
        raise PipelineQAError(f"cannot write {out}: {exc}")
    return out


def _human_summary(report: dict) -> str:
    run = report["run"]
    artifacts = report["artifacts"]
    lines = [
        f"run: job_id={run['job_id']} mode={run['mode']} "
        f"terminal_state={report['aggregation'].get('terminal_state')}",
        f"collection: {report['collection_status']}; "
        f"artifacts: {artifacts['total']} total, "
        f"{artifacts['required']} required, "
        f"{len(artifacts['required_findings'])} required-evidence findings",
        f"cross-checks: " + (", ".join(
            f"{f['id']}:{f['classification']}" for f in report["cross_checks"]) or "none"),
        f"evidence classification: {report['evidence_classification']}",
    ]
    release = report["release_blocking_findings"]
    if release:
        lines.append("release-blocking: " + ", ".join(f["code"] for f in release))
    else:
        lines.append("release-blocking: none")
    lines.append(f"provenance: {report['provenance']['provenance_verification']} "
                 f"(commit {report['provenance']['commit']})")
    lines.append("note: " + report["verdict_note"].split(". ")[0] + ".")
    for warning in report["warnings"]:
        lines.append(f"warning: {warning}")
    for error in report["errors"]:
        lines.append(f"error: {error}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate a terramind.runmanifest/1 into a "
                    "terramind.pipeline_qa/1 evidence report. Read-only; "
                    "never runs the pipeline; never issues a P0 verdict.")
    parser.add_argument("--manifest", required=True,
                        help="path to the run manifest to evaluate (read-only)")
    parser.add_argument("--output", required=True,
                        help="where to write the report (not inside the source job directory)")
    parser.add_argument("--overwrite", action="store_true",
                        help="overwrite --output if it exists (default: refuse)")
    args = parser.parse_args(argv)

    manifest_path = Path(args.manifest)
    try:
        report = evaluate_manifest_file(manifest_path)
        job_dir = (report["run"].get("job_directory")
                   if isinstance(report.get("run"), dict) else None)
        out = write_report(report, args.output, job_dir,
                           overwrite=args.overwrite)
    except PipelineQAError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(_human_summary(report))
    print(f"report written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
