#!/usr/bin/env python3
"""Read-only failure diagnosis for a TerraMind job (P0 — no LLM calls).

Inspects a job directory (or a job log file) and emits a machine-readable
diagnosis. The classification is deterministic: string/enum matching over
error.json, handoff_validation.json and the job log. Anything ambiguous
stays UNCLASSIFIED. Malformed input is never silently coerced into a
"valid" diagnosis: every malformed field is recorded in malformed_inputs
and reflected in the top-level ``validity`` marker. Raw evidence excerpts
are preserved; no root cause is invented. The tool never modifies the
inspected artifacts.

Usage:
  python scripts/diagnose.py <job_dir_or_log> [--out PATH | --stdout] [--force]

Exit codes:
  0  a diagnosis was produced (including UNCLASSIFIED)
  2  usage / I/O error (input does not exist, output not writable)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SCHEMA = "terramind.diagnosis/1"

# Deterministic priority order (highest first). The first matching class
# wins. This is deliberate and documented: a job can exhibit several
# symptoms, and the precedence decides which one the operator sees.
PRIORITY = (
    "UNRESOLVED_ASSERTION",
    "TOPIC_OFF_AXIS",
    "TOKEN_CAP",
    "RATE_LIMITED",
    "SCHEMA_CONTRACT",
    "PROVIDER_TRANSPORT",
    "HUMAN_REVIEW_REQUIRED",
    "GATE_REJECTION",
    "UNCLASSIFIED",
)

_EXCERPT = 300
_LOG_TAIL_LINES = 400
_MAX_COUNT = 100_000
_KNOWN_STATUSES = {"PASS", "WARNING", "BLOCKED", "FAILED", "UNKNOWN"}


def _load_json(path: Path):
    """Return (data, error_message). Exactly one of them is set.

    data may be any JSON value; callers validate the root type.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"unreadable: {exc}"

    try:
        return json.loads(raw), None
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON: {exc}"


def _excerpt(value, limit=_EXCERPT) -> str:
    text = " ".join(str(value).split())
    return text[:limit] + ("..." if len(text) > limit else "")


def _as_str_list(value, field, malformed, source):
    """Issues/warnings must be a list; non-list input is recorded, not coerced."""
    if value is None:
        return []
    if not isinstance(value, list):
        malformed.append({"source": source,
                          "problem": f"{field} is {type(value).__name__}, expected list"})
        return []
    items = []
    for entry in value:
        if entry is None:
            continue
        if not isinstance(entry, str):
            malformed.append({"source": source,
                              "problem": f"{field} contains non-string element "
                                         f"({type(entry).__name__}); coerced"})
        items.append(str(entry))
    return items


def _count_of(value):
    """Strict non-negative int extraction used inside classify()."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        n = value
    elif isinstance(value, str) and value.strip().isdigit():
        n = int(value.strip())
    else:
        return None
    return n if 0 <= n <= _MAX_COUNT else None


def _as_count(value, field, malformed, source):
    if value is None:
        return None
    if isinstance(value, bool):
        malformed.append({"source": source,
                          "problem": f"{field} is boolean, expected integer"})
        return None
    if isinstance(value, int):
        n = value
    elif isinstance(value, str) and value.strip().isdigit():
        n = int(value.strip())
        malformed.append({"source": source,
                          "problem": f"{field} is a numeric string; coerced to {n}"})
    else:
        malformed.append({"source": source,
                          "problem": f"{field} is {value!r}, expected integer"})
        return None
    if n < 0 or n > _MAX_COUNT:
        malformed.append({"source": source,
                          "problem": f"{field} out of range: {n}"})
        return None
    return n


def _find_job_artifacts(job_dir: Path):
    """Locate the inspectable artifacts for a job directory (read-only)."""
    found = {"error.json": job_dir / "error.json",
             "handoff_validation.json": job_dir / "handoff_validation.json"}

    job_id = job_dir.name.split("_")[0]
    log_candidates = [
        job_dir.parent.parent / "logs" / f"{job_id}.log",
        job_dir.parent.parent.parent / "logs" / f"{job_id}.log",
    ]
    log = None
    for candidate in log_candidates:
        # Associate only a log whose stem is exactly the job id; anything
        # else is a different job's log and must not be attached here.
        if candidate.is_file() and candidate.stem == job_id:
            log = candidate
            break
    found["log"] = log
    return found


def _find_job_for_log(log_path: Path):
    """A log file in <repo>/logs; locate its job directory unambiguously.

    Only directories named exactly <id> or <id>_* are candidates. Zero or
    several matches leave the log unassociated instead of guessing.
    """
    job_id = log_path.stem
    outputs = log_path.parent.parent / "outputs"
    matches = []
    if outputs.is_dir():
        for entry in sorted(outputs.glob(f"{job_id}*")):
            if entry.is_dir() and (entry.name == job_id
                                   or entry.name.startswith(job_id + "_")):
                matches.append(entry)

    artifacts = {"error.json": None, "handoff_validation.json": None,
                 "log": log_path, "association": None}

    if len(matches) == 1:
        artifacts["association"] = "unique"
        artifacts["error.json"] = matches[0] / "error.json"
        artifacts["handoff_validation.json"] = (
            matches[0] / "handoff_validation.json")
    elif len(matches) == 0:
        artifacts["association"] = "none"
    else:
        artifacts["association"] = f"ambiguous ({len(matches)} candidates)"

    return artifacts


def _normalize_reports(handoff, malformed, source):
    if not isinstance(handoff, dict):
        malformed.append({"source": source,
                          "problem": "root is not a JSON object"})
        return []
    raw = handoff.get("reports")
    if raw is None:
        malformed.append({"source": source, "problem": "missing reports"})
        return []
    if not isinstance(raw, list):
        malformed.append({"source": source,
                          "problem": f"reports is {type(raw).__name__}, expected list"})
        return []
    normalized = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            malformed.append({"source": source,
                              "problem": f"reports[{index}] is {type(item).__name__}, expected object"})
            continue
        stage = str(item.get("stage", "")).strip() or f"<unnamed-{index}>"
        status = str(item.get("status", "")).strip().upper() or "UNKNOWN"
        if status not in _KNOWN_STATUSES:
            malformed.append({"source": source,
                              "problem": f"reports[{stage}].status unknown: {status!r}"})
        issues = _as_str_list(item.get("issues"), f"reports[{stage}].issues",
                              malformed, source)
        warnings = _as_str_list(item.get("warnings"), f"reports[{stage}].warnings",
                                malformed, source)
        revision = _as_count(item.get("revision_attempts"),
                             f"reports[{stage}].revision_attempts",
                             malformed, source)
        execution = _as_count(item.get("execution_attempts"),
                              f"reports[{stage}].execution_attempts",
                              malformed, source)
        normalized.append({
            "stage": stage,
            "status": status,
            "issues": issues,
            "warnings": warnings,
            "revision_attempts": revision,
            "execution_attempts": execution,
            "error_type": item.get("error_type")
            if isinstance(item.get("error_type"), str) else None,
            "error_message": item.get("error_message")
            if isinstance(item.get("error_message"), str) else None,
        })
    return normalized


def _consistency(handoff, reports, malformed, source):
    consistency = {
        "reports_emitted": len(reports),
        "agent_count": _as_count(handoff.get("agent_count"), "agent_count",
                                 malformed, source),
        "duplicate_stages": [],
        "counter_check": "unavailable",
        "counter_mismatches": [],
    }

    stages = [report["stage"] for report in reports]
    duplicates = sorted({stage for stage in stages
                         if stages.count(stage) > 1})
    consistency["duplicate_stages"] = duplicates

    agent_count = consistency["agent_count"]
    if agent_count is not None and agent_count != len(reports):
        consistency["counter_mismatches"].append(
            f"agent_count {agent_count} != reports emitted {len(reports)}")

    derived = {
        "warning_count": sum(1 for r in reports if r["status"] == "WARNING"),
        "blocked_count": sum(1 for r in reports if r["status"] == "BLOCKED"),
        "failed_count": sum(1 for r in reports if r["status"] == "FAILED"),
    }

    declared = {}
    all_valid = True
    for key in ("warning_count", "blocked_count", "failed_count"):
        value = _as_count(handoff.get(key), key, malformed, source)
        declared[key] = value
        if value is None:
            all_valid = False

    mismatches = [
        f"{key}: declared {declared[key]} != derived {derived[key]}"
        for key in derived
        if declared[key] is not None and declared[key] != derived[key]
    ]
    consistency["counter_mismatches"].extend(mismatches)
    if all_valid and not duplicates and not consistency["counter_mismatches"]:
        consistency["counter_check"] = "consistent"
    elif not all_valid:
        consistency["counter_check"] = "incomplete"
    else:
        consistency["counter_check"] = "inconsistent"

    consistency["derived"] = derived
    return consistency


def _iter_stage_reports(handoff):
    if not isinstance(handoff, dict):
        return []
    reports = handoff.get("reports") or []
    return [r for r in reports if isinstance(r, dict)]


def _collect_findings(normalized_reports):
    findings = []
    for report in normalized_reports:
        stage = report["stage"]
        status = report["status"]
        for issue in report["issues"]:
            findings.append((stage, status, "issue", issue))
        for warning in report["warnings"]:
            findings.append((stage, status, "warning", warning))
        for key in ("error_type", "error_message"):
            value = report.get(key)
            if value:
                findings.append((stage, status, key, value))
    return findings


def _log_tail(log_path):
    if log_path is None:
        return []
    try:
        lines = log_path.read_text(encoding="utf-8",
                                   errors="replace").splitlines()
    except OSError:
        return []
    return lines[-_LOG_TAIL_LINES:]


def classify(inputs: dict, handoff_source: str = "handoff_validation.json"):
    """Deterministically classify a failure from collected inputs.

    Returns (classification, evidence). Evidence entries always reference
    the file and field the excerpt came from.
    """
    evidence: list[dict] = []

    error = inputs.get("error_json")
    handoff = inputs.get("handoff_validation_json")
    handoff_label = handoff_source
    log_lines = inputs.get("log_lines") or []
    error_text = json.dumps(error, ensure_ascii=False) \
        if isinstance(error, dict) else ""
    handoff_text = json.dumps(handoff, ensure_ascii=False) \
        if isinstance(handoff, dict) else ""
    findings = _collect_findings(inputs.get("normalized_reports", []))

    def add(source, field, excerpt):
        evidence.append({"source": source, "field": field,
                         "excerpt": _excerpt(excerpt)})

    def finding_hit(pattern: str):
        rx = re.compile(pattern, re.IGNORECASE)
        for stage, status, field, text in findings:
            if rx.search(text):
                add(handoff_label, f"reports[{stage}].{field}", text)
                return True
        return False

    def error_hit(pattern: str, field: str | None = None):
        rx = re.compile(pattern, re.IGNORECASE)
        if field and isinstance(error, dict):
            value = error.get(field)
            if value is not None and isinstance(value, (str, int)) \
                    and rx.search(str(value)):
                add("error.json", field, value)
                return True
        elif rx.search(error_text):
            add("error.json", field or "(blob)", error_text)
            return True
        return False

    def log_hit(pattern: str):
        rx = re.compile(pattern, re.IGNORECASE)
        for line in log_lines:
            if rx.search(line):
                add("log", "line", line)
                return True
        return False

    # 1. UNRESOLVED_ASSERTION — an unresolved research claim was asserted.
    if (finding_hit(r"UNRESOLVED research claim")
            or finding_hit(r"UNRESOLVED.*assertion")
            or error_hit(r"UNRESOLVED research claim")):
        return "UNRESOLVED_ASSERTION", evidence

    # 2. TOPIC_OFF_AXIS — narration/output diverged from the topic.
    if (finding_hit(r"recognizable topic keywords")
            or finding_hit(r"topic.*(off|unrelated|mismatch|overlap)")
            or log_hit(r"topic.*(off|unrelated|mismatch)")):
        return "TOPIC_OFF_AXIS", evidence

    # 3. TOKEN_CAP — generation hit the configured output token cap.
    if (error_hit(r"(?:LLM|Deploy|Gemini)TruncatedError|TruncatedResponseError", "error_type")
            or finding_hit(r"(?:LLM|Deploy|Gemini)TruncatedError|TruncatedResponseError")
            or finding_hit(r"token cap|output.?cap|done_reason|finish_reason|finishReason|num_predict|MAX_TOKENS")
            or error_hit(r"token cap|MAX_TOKENS") or log_hit(r"token cap|num_predict|MAX_TOKENS")):
        return "TOKEN_CAP", evidence

    # 4. RATE_LIMITED — provider returned 429 / rate limit.
    if (error_hit(r"\b429\b") or error_hit(r"rate[ -]?limit")
            or finding_hit(r"\b429\b|rate[ -]?limit")
            or log_hit(r"\b429\b|rate[ -]?limit")):
        return "RATE_LIMITED", evidence

    # 5. SCHEMA_CONTRACT — payload/output violated an agent contract.
    if (error_hit(r"SchemaError\b", "error_type")
            or finding_hit(r"SchemaError\b")
            or error_hit(r"Refusing to invent")
            or finding_hit(r"Refusing to invent")
            or error_hit(r"invalid JSON|Expecting value|JSONDecodeError")
            or log_hit(r"invalid JSON|Expecting value")):
        return "SCHEMA_CONTRACT", evidence

    # 6. PROVIDER_TRANSPORT — network/provider unavailable or broken.
    if (error_hit(r"^(URLError|TimeoutError|ConnectionError|ConnectionResetError|HTTPError)$",
                  "error_type")
            or error_hit(r"timed out|timeout|connection refused|temporary failure"
                         r"|connection reset|503|502|bad gateway|service unavailable")
            or log_hit(r"timed out|connection refused|bad gateway|503\b")):
        return "PROVIDER_TRANSPORT", evidence

    # 7. HUMAN_REVIEW_REQUIRED — verdict already demands a human.
    if (error_hit(r"NEEDS_HUMAN_SOURCE_REVIEW|human[ -]source[ -]review"
                  r"|human review")
            or finding_hit(r"NEEDS_HUMAN_SOURCE_REVIEW|human[ -]source[ -]review"
                           r"|human review")
            or (isinstance(handoff, dict)
                and (_count_of(handoff.get("blocked_count")) or 0) > 0
                and re.search(r"NEEDS_HUMAN", handoff_text))):
        return "HUMAN_REVIEW_REQUIRED", evidence

    # 8. GATE_REJECTION — a gate blocked or a stage failed, cause unknown.
    normalized = inputs.get("normalized_reports", [])
    derived_blocked = sum(1 for r in normalized if r["status"] == "BLOCKED")
    derived_failed = sum(1 for r in normalized if r["status"] == "FAILED")

    declared_blocked = (_count_of(handoff.get("blocked_count"))
                        if isinstance(handoff, dict) else None)
    declared_failed = (_count_of(handoff.get("failed_count"))
                       if isinstance(handoff, dict) else None)

    reported_blocked = derived_blocked > 0
    reported_failed = derived_failed > 0
    declared_problem = (declared_blocked or 0) > 0 or (declared_failed or 0) > 0

    if reported_blocked or reported_failed or declared_problem:
        for stage, status, field, text in findings:
            if status in ("BLOCKED", "FAILED"):
                add(handoff_label, f"reports[{stage}].{field}", text)
        return "GATE_REJECTION", evidence

    return "UNCLASSIFIED", evidence


def inspect(path: Path) -> dict:
    files = {"files_inspected": [], "files_missing": []}
    malformed: list[dict] = []

    if path.is_dir():
        artifacts = _find_job_artifacts(path)
        association = "directory"
    elif path.is_file() and path.suffix == ".log":
        artifacts = _find_job_for_log(path)
        association = artifacts.get("association")
    else:
        raise ValueError(f"input must be a job directory or a .log file: {path}")

    if association in ("none",) or (isinstance(association, str)
                                    and association.startswith("ambiguous")):
        inputs = {}
        if association == "none":
            files["files_missing"].append(
                "job directory not found for log; log inspected unattached")
        else:
            files["files_missing"].append(
                f"job association {association}; job artifacts not inspected")
        log_lines = _log_tail(artifacts["log"])
        files["files_inspected"].append(str(artifacts["log"]))
        inputs["log_lines"] = log_lines
        classification, evidence = classify(inputs, handoff_source="unattached")
        return {
            "schema": SCHEMA,
            "input_path": str(path),
            "job_id": path.stem,
            "classification": classification,
            "failed_stage": None,
            "error": None,
            "revision": {},
            "gates": None,
            "evidence": evidence,
            "validity": "partial",
            "malformed_inputs": malformed,
            "consistency": None,
            "job_association": association,
            "handoff_validation_source": None,
            "files_inspected": files["files_inspected"],
            "files_missing": files["files_missing"],
        }

    inputs = {}

    for key, artifact in (("error.json", artifacts.get("error.json")),
                          ("handoff_validation.json", artifacts.get("handoff_validation.json"))):
        if artifact is None or not artifact.is_file():
            if key != "log":
                files["files_missing"].append(key)
            continue
        data, error = _load_json(artifact)
        files["files_inspected"].append(str(artifact))
        if data is None:
            files["files_missing"].append(f"{key} (unreadable: {error})")
            malformed.append({"source": key, "problem": error})
            continue
        if not isinstance(data, dict):
            problem = (f"root is {type(data).__name__}, expected JSON object")
            files["files_missing"].append(f"{key} (malformed: {problem})")
            malformed.append({"source": key, "problem": problem})
            continue
        inputs[key.replace(".json", "_json")] = data

    log_path = artifacts.get("log")
    log_lines = _log_tail(log_path)
    if log_path is None:
        files["files_missing"].append("log")
    else:
        files["files_inspected"].append(str(log_path))
    inputs["log_lines"] = log_lines

    error = inputs.get("error_json")
    handoff = inputs.get("handoff_validation_json")
    handoff_source = "handoff_validation.json"

    # A failed job always carries the embedded handoff summary inside
    # error.json; fall back to it (labelled honestly) when the standalone
    # file is missing or malformed.
    if handoff is None and isinstance(error, dict):
        embedded = error.get("handoff_validation")
        if isinstance(embedded, dict):
            handoff = embedded
            inputs["handoff_validation_json"] = embedded
            handoff_source = "error.json.handoff_validation"
        elif embedded is not None:
            malformed.append({"source": "error.json.handoff_validation",
                              "problem": f"embedded handoff_validation is "
                                         f"{type(embedded).__name__}, expected object"})

    normalized = _normalize_reports(handoff, malformed, handoff_source) \
        if handoff is not None else []
    consistency = _consistency(handoff, normalized, malformed, handoff_source) \
        if handoff is not None else None

    inputs["normalized_reports"] = normalized

    classification, evidence = classify(
        inputs, handoff_source=handoff_source
    )

    failed_stage = None
    for report in normalized:
        if report["status"] in ("FAILED", "BLOCKED"):
            failed_stage = report["stage"]
            break

    consistency_bad = bool(consistency) and (
        consistency["counter_mismatches"]
        or consistency["duplicate_stages"]
        or consistency["counter_check"] != "consistent"
    )
    if malformed or consistency_bad:
        validity = "partial" if (handoff is not None or error is not None) \
            else "malformed"
    else:
        validity = "ok"

    diagnosis = {
        "schema": SCHEMA,
        "input_path": str(path),
        "job_id": (
            str((error or {}).get("job_id"))
            if (error or {}).get("job_id") is not None
            else (path.name if path.is_dir() else path.stem)
        ),
        "classification": classification,
        "failed_stage": failed_stage,
        "error": {
            "status": (error or {}).get("status")
            if isinstance((error or {}).get("status"), str)
            or (error or {}).get("status") is None else str((error or {}).get("status")),
            "error_type": (error or {}).get("error_type")
            if isinstance((error or {}).get("error_type"), str) else None,
            "error": _excerpt((error or {}).get("error", "")) or None,
        } if error else None,
        "revision": {
            "revision_attempt_count": _as_count(
                (handoff or {}).get("revision_attempt_count"),
                "revision_attempt_count", malformed, handoff_source),
            "execution_attempt_count": _as_count(
                (handoff or {}).get("execution_attempt_count"),
                "execution_attempt_count", malformed, handoff_source),
        },
        "gates": {
            "agent_count": (consistency or {}).get("agent_count"),
            "blocked_count": (consistency or {}).get("derived", {})
            .get("blocked_count"),
            "failed_count": (consistency or {}).get("derived", {})
            .get("failed_count"),
            "warning_count": (consistency or {}).get("derived", {})
            .get("warning_count"),
            "declared": {
                key: (handoff or {}).get(key)
                for key in ("blocked_count", "failed_count", "warning_count")
            },
            "stages": {report["stage"]: report["status"]
                       for report in normalized},
            "reports": len(normalized),
        } if handoff else None,
        "evidence": evidence,
        "validity": validity,
        "malformed_inputs": malformed,
        "consistency": consistency,
        "job_association": association,
        "handoff_validation_source": handoff_source,
        "files_inspected": files["files_inspected"],
        "files_missing": files["files_missing"],
    }
    return diagnosis


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="job directory or job .log file")
    parser.add_argument("--out", help="write diagnosis to this path "
                                      "(default: stdout)")
    parser.add_argument("--stdout", action="store_true",
                        help="print diagnosis to stdout (default)")
    parser.add_argument("--force", action="store_true",
                        help="overwrite --out if it exists")
    args = parser.parse_args(argv)

    path = Path(args.input)

    if not path.exists():
        print(f"input does not exist: {path}", file=sys.stderr)
        return 2

    try:
        diagnosis = inspect(path)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    rendered = json.dumps(diagnosis, indent=2, ensure_ascii=False)

    if args.out:
        out_path = Path(args.out)

        if out_path.exists() and not args.force:
            print(f"refusing to overwrite existing file: {out_path} "
                  f"(use --force)", file=sys.stderr)
            return 2

        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"cannot write {out_path}: {exc}", file=sys.stderr)
            return 2

        print(f"diagnosis written to {out_path}")
        return 0

    print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
