#!/usr/bin/env python3
"""P1.5 — Final Verdict Mapping for TerraMind Studio QA.

Consumes a ``terramind.studio_qa/1`` envelope (P1.4) produced by
``scripts/studio_qa.py`` and applies an explicit, deterministic policy
(``terramind.final_qa/1 decision v1``) to emit a final QA verdict:

    PASS | FAIL | INCOMPLETE

This is a QA evaluation layer ONLY. It never runs pytest, never executes
or imports production agents / the production pipeline, and never calls
an LLM, TTS, FFmpeg, network, database or publishing service. Inputs are
read-only; the output is written only to the explicit ``--output``.

Policy summary (full decision table in docs/qa/final_qa.md):

  FAIL        reliable, blocking evidence of failure exists:
              * Code QA verdict == FAIL (preserved as recorded); or
              * Pipeline QA carries release-blocking findings
                (e.g. QC_BLOCKED, TERMINAL_MARKER_CONFLICT); or
              * Pipeline QA evidence is contradictory
                (EVIDENCE_INCONSISTENT, or EVIDENCE_MIXED which always
                contains a contradiction).
  INCOMPLETE  no reliable blocking failure, but the evidence is missing,
              malformed, unknown, invalid, partial or insufficient under
              the release policy (incl. unverified/unknown provenance).
  PASS        all preconditions met: envelope valid, both tracks VALID,
              Code QA PASS, pipeline EVIDENCE_CONSISTENT, collection
              complete, no release-blocking findings, no required-evidence
              findings, no cross-track commit mismatch, and provenance
              verified.

An invalid/corrupt envelope can never yield PASS — and never FAIL; a
verdict must be earned, so a broken envelope yields INCOMPLETE.

FAIL outranks INCOMPLETE. INFORMATIONAL observations never flip a
verdict. The final verdict is NOT a publish authorization; publishing
remains a separate, human-gated concern and is out of scope here.

Usage:
  python scripts/final_qa.py --studio-qa PATH --output PATH [--overwrite]

Exit codes: 0 = report produced (the verdict is data; even an INCOMPLETE
verdict for a missing/invalid input is a successfully produced report,
never a PASS); 2 = usage/I-O error (output collision, containment
violation, overwrite refusal, unwritable output).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "terramind.final_qa/1"
REPORT_VERSION = 1
EVALUATOR = {"name": "scripts/final_qa.py", "version": "1.0.0"}
POLICY_ID = "terramind.final_qa/1 decision v1"

STUDIO_QA_SCHEMA = "terramind.studio_qa/1"
STUDIO_QA_VERSION = 1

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
TRACK_STATUSES = {"VALID", "INVALID", "MISSING"}

V_PASS = "PASS"
V_FAIL = "FAIL"
V_INCOMPLETE = "INCOMPLETE"

BLOCKING_EVIDENCE = {"EVIDENCE_INCONSISTENT", "EVIDENCE_MIXED"}

VERDICT_NOTE = (
    "Final QA verdict produced under policy 'terramind.final_qa/1 decision "
    "v1' from a terramind.studio_qa/1 evidence envelope. It is a quality "
    "gate signal only: it does not publish, upload or release anything, "
    "and it never authorizes automated publishing. Auto-publish remains "
    "off. Original track verdicts and classifications are preserved in "
    "this report."
)


class FinalQAError(Exception):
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
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _enum(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def _reason(code, source, detail):
    return {"code": code, "source": source, "detail": detail,
            "classification": "INCOMPLETE"}


def _block(code, source, detail):
    return {"code": code, "source": source, "detail": detail,
            "classification": "BLOCKING"}


def _observation(code, source, detail):
    return {"code": code, "source": source, "detail": detail,
            "classification": "INFORMATIONAL"}


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------

def load_input_bytes(path) -> bytes:
    return Path(path).read_bytes()


def _read_input(path):
    """Return (raw, sha256, size) or raise FinalQAError on I/O failure."""
    p = Path(path)
    if not p.is_file():
        raise FinalQAError(f"input report not found: {p}")
    raw = p.read_bytes()
    return raw, hashlib.sha256(raw).hexdigest(), len(raw)


def _parse_json_document(raw: bytes):
    data = json.loads(raw)
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# Level-1 validation of the Studio QA envelope
# ---------------------------------------------------------------------------

def _level1_findings(doc):
    """Return list of level-1 (envelope-corrupting) findings."""
    findings = []

    def add(code, field, detail):
        findings.append({"code": code, "field": field, "detail": detail,
                         "classification": "INCOMPLETE"})

    if doc.get("schema") != STUDIO_QA_SCHEMA:
        add("STUDIO_QA_SCHEMA_MISMATCH", "schema",
            f"schema {doc.get('schema')!r} is not {STUDIO_QA_SCHEMA!r}")
    if doc.get("report_version") != STUDIO_QA_VERSION:
        add("STUDIO_QA_REPORT_VERSION_UNSUPPORTED", "report_version",
            f"report_version {doc.get('report_version')!r} is not "
            f"{STUDIO_QA_VERSION}")
    generator = doc.get("generator")
    if not isinstance(generator, dict):
        add("STUDIO_QA_GENERATOR_MISSING", "generator",
            "generator is missing, null or not an object")
    if _as_str(doc.get("report_generated_at_utc")) is None:
        add("STUDIO_QA_GENERATED_AT_MISSING", "report_generated_at_utc",
            "report_generated_at_utc is missing or not a string")
    if doc.get("verdict") is not None:
        add("STUDIO_QA_VERDICT_NOT_NULL", "verdict",
            f"envelope verdict is {doc.get('verdict')!r}, expected null; "
            "the envelope is not trusted")
    tracks = doc.get("tracks")
    if not isinstance(tracks, dict):
        add("STUDIO_QA_TRACKS_MISSING", "tracks",
            "tracks is missing, null or not an object")
    else:
        for name in ("code_qa", "pipeline_qa"):
            track = tracks.get(name)
            if not isinstance(track, dict):
                add("STUDIO_QA_TRACK_MISSING", f"tracks.{name}",
                    f"tracks.{name} is missing, null or not an object")
            elif _enum(track.get("status"), TRACK_STATUSES) is None:
                add("STUDIO_QA_TRACK_STATUS_UNKNOWN", f"tracks.{name}.status",
                    f"tracks.{name}.status {track.get('status')!r} is not "
                    f"one of {sorted(TRACK_STATUSES)}")
            elif track.get("summary") is not None \
                    and not isinstance(track.get("summary"), dict):
                add("STUDIO_QA_TRACK_SUMMARY_NOT_OBJECT",
                    f"tracks.{name}.summary",
                    "track summary is not an object or null")
    for field in ("input_validation_findings", "integration_findings"):
        value = doc.get(field)
        if value is not None and not isinstance(value, list):
            add("STUDIO_QA_FINDINGS_NOT_LIST", field,
                f"{field} is {type(value).__name__}, expected list")
    for field in ("warnings", "errors"):
        value = doc.get(field)
        if value is not None and not isinstance(value, list):
            add("STUDIO_QA_LIST_FIELD_INVALID", field,
                f"{field} is not a list when present")
    return findings


# ---------------------------------------------------------------------------
# Defensive extraction of the two track summaries
# ---------------------------------------------------------------------------

def _track(doc, name):
    tracks = _as_dict(doc.get("tracks")) or {}
    track = _as_dict(tracks.get(name))
    if track is None:
        return None, None
    status = _enum(track.get("status"), TRACK_STATUSES)
    summary = _as_dict(track.get("summary")) if track.get("summary") is not None else None
    return status, summary


def _code_summary(summary):
    """Extract code QA facts defensively. Returns (facts, problems)."""
    problems = []
    facts = {
        "verdict": None, "verdict_raw": None, "suite": None,
        "run_id": None, "generated_at_utc": None, "branch": None,
        "commit": None, "python": None,
        "gates_present": None, "diagnosis_present": None,
    }
    if summary is None:
        problems.append(_reason("CODE_QA_SUMMARY_MISSING", "code_qa",
                                "track summary is absent"))
        return facts, problems
    verdict_raw = summary.get("verdict")
    facts["verdict_raw"] = verdict_raw if isinstance(verdict_raw, str) else (
        None if verdict_raw is None else repr(verdict_raw))
    facts["verdict"] = _enum(verdict_raw, CODE_QA_VERDICTS)
    if facts["verdict"] is None:
        problems.append(_reason(
            "CODE_QA_VERDICT_UNKNOWN" if verdict_raw is not None
            else "CODE_QA_VERDICT_MISSING",
            "code_qa",
            f"code verdict {verdict_raw!r} is missing or not one of "
            f"{sorted(CODE_QA_VERDICTS)}"))
    suite = _as_dict(summary.get("suite")) if summary.get("suite") is not None else None
    if summary.get("suite") is not None and suite is None:
        problems.append(_reason("CODE_QA_SUITE_NOT_OBJECT", "code_qa",
                                "suite is not an object or null"))
    if suite is not None:
        counts = {}
        for key in ("passed", "failed", "skipped"):
            value = _count_int(suite.get(key))
            if key not in suite:
                problems.append(_reason("CODE_QA_SUITE_COUNT_MISSING",
                                        "code_qa",
                                        f"suite.{key} is missing"))
            elif value is None:
                problems.append(_reason("CODE_QA_SUITE_COUNT_INVALID",
                                        "code_qa",
                                        f"suite.{key} {suite.get(key)!r} is "
                                        "not a non-negative integer"))
            else:
                counts[key] = value
        duration = suite.get("duration_seconds")
        if duration is not None and (isinstance(duration, bool)
                                     or not isinstance(duration, (int, float))
                                     or duration != duration or duration < 0):
            problems.append(_reason("CODE_QA_SUITE_DURATION_INVALID", "code_qa",
                                    f"suite.duration_seconds {duration!r} is "
                                    "not a non-negative number or null"))
            duration = None
        counts["duration_seconds"] = duration
        facts["suite"] = counts
    for key in ("run_id", "generated_at_utc", "branch", "commit", "python"):
        value = summary.get(key)
        if value is not None and not isinstance(value, str):
            problems.append(_reason("CODE_QA_STRING_FIELD_INVALID",
                                    "code_qa",
                                    f"{key} is not a string or null"))
            value = None
        facts[key] = value
    for key in ("gates_present", "diagnosis_present"):
        value = summary.get(key)
        facts[key] = value if isinstance(value, bool) else None
    return facts, problems


def _pipeline_summary(summary):
    """Extract pipeline QA facts defensively. Returns (facts, problems)."""
    problems = []
    facts = {
        "evidence_classification": None,
        "evidence_classification_raw": None,
        "collection_status": None,
        "release_blocking_codes": [],
        "release_blocking_findings": [],
        "informational_codes": [],
        "informational_findings": [],
        "required_findings_count": None,
        "cross_checks_count": None,
        "manifest_findings_count": None,
        "run": None,
        "provenance": None,
        "warnings": [],
        "errors": [],
    }
    if summary is None:
        problems.append(_reason("PIPELINE_QA_SUMMARY_MISSING", "pipeline_qa",
                                "track summary is absent"))
        return None, problems
    cls_raw = summary.get("evidence_classification")
    facts["evidence_classification_raw"] = (
        cls_raw if isinstance(cls_raw, str)
        else (None if cls_raw is None else repr(cls_raw)))
    facts["evidence_classification"] = _enum(cls_raw, EVIDENCE_CLASSIFICATIONS)
    if facts["evidence_classification"] is None:
        problems.append(_reason(
            "PIPELINE_QA_CLASSIFICATION_UNKNOWN" if cls_raw is not None
            else "PIPELINE_QA_CLASSIFICATION_MISSING",
            "pipeline_qa",
            f"evidence_classification {cls_raw!r} is missing or not one of "
            f"{sorted(EVIDENCE_CLASSIFICATIONS)}"))
    collection = summary.get("collection_status")
    facts["collection_status"] = _enum(collection, COLLECTION_STATUSES)
    if facts["collection_status"] is None:
        problems.append(_reason(
            "PIPELINE_QA_COLLECTION_STATUS_UNKNOWN" if collection is not None
            else "PIPELINE_QA_COLLECTION_STATUS_MISSING",
            "pipeline_qa",
            f"collection_status {collection!r} is missing or not one of "
            f"{sorted(COLLECTION_STATUSES)}"))
    release = _as_list(summary.get("release_blocking_findings"))
    if release is None:
        problems.append(_reason("PIPELINE_QA_RELEASE_BLOCKING_NOT_LIST",
                                "pipeline_qa",
                                "release_blocking_findings is missing or "
                                "not a list"))
        release = []
    codes = sorted(str(f.get("code")) for f in release
                   if isinstance(f, dict) and f.get("code") is not None)
    facts["release_blocking_findings"] = [
        f for f in release if isinstance(f, dict)]
    facts["release_blocking_codes"] = codes
    informational = _as_list(summary.get("informational_findings"))
    if informational is None:
        problems.append(_reason("PIPELINE_QA_INFORMATIONAL_NOT_LIST",
                                "pipeline_qa",
                                "informational_findings is missing or not "
                                "a list"))
        informational = []
    facts["informational_findings"] = [
        f for f in informational if isinstance(f, dict)]
    facts["informational_codes"] = sorted(
        str(f.get("code")) for f in informational
        if isinstance(f, dict) and f.get("code") is not None)
    artifacts = _as_dict(summary.get("artifacts"))
    if artifacts is not None:
        facts["required_findings_count"] = _count_int(
            artifacts.get("required_findings_count"))
    else:
        facts["required_findings_count"] = None

    run = _as_dict(summary.get("run"))
    if run is not None:
        facts["run"] = {
            "job_id": _as_str(run.get("job_id")),
            "mode": _as_str(run.get("mode")),
            "mode_class": _as_str(run.get("mode_class")),
        }
    facts["cross_checks_count"] = _count_int(summary.get("cross_checks_count"))
    facts["manifest_findings_count"] = _count_int(
        summary.get("manifest_findings_count"))

    provenance = _as_dict(summary.get("provenance"))
    if provenance is not None:
        verification = provenance.get("provenance_verification")
        if verification is not None and verification not in PROVENANCE_VALUES:
            problems.append(_reason(
                "PIPELINE_QA_PROVENANCE_VALUE_UNKNOWN", "pipeline_qa",
                f"provenance_verification {verification!r} is not one of "
                f"{sorted(PROVENANCE_VALUES)}"))
            verification = None
        facts["provenance"] = {
            "commit": _as_str(provenance.get("commit")),
            "branch": _as_str(provenance.get("branch")),
            "provenance_verification": verification,
            "provenance_source": _as_str(provenance.get("provenance_source")),
        }
    else:
        problems.append(_reason("PIPELINE_QA_PROVENANCE_NOT_OBJECT",
                                "pipeline_qa",
                                "provenance is missing, null or not an "
                                "object"))

    warnings = _as_list(summary.get("warnings"))
    errors = _as_list(summary.get("errors"))
    facts["warnings"] = [str(w) for w in warnings] if warnings else []
    facts["errors"] = [str(e) for e in errors] if errors else []
    return facts, problems


# ---------------------------------------------------------------------------
# Decision policy (terramind.final_qa/1 decision v1)
# ---------------------------------------------------------------------------

def _empty_pipeline_facts():
    """Default (empty) pipeline facts used when the summary is absent.

    All evidence fields read as 'unknown/absent' so nothing can be
    mistaken for verified; required_findings_count stays None.
    """
    return {
        "evidence_classification": None,
        "evidence_classification_raw": None,
        "collection_status": None,
        "release_blocking_codes": [],
        "release_blocking_findings": [],
        "informational_codes": [],
        "informational_findings": [],
        "required_findings_count": None,
        "cross_checks_count": None,
        "manifest_findings_count": None,
        "run": None,
        "provenance": None,
        "warnings": [],
        "errors": [],
    }


def _evaluate(doc, level1):
    """Return (blocking, incomplete, informational, details).

    FAIL outranks INCOMPLETE; PASS requires every precondition.
    """
    blocking = []
    incomplete = []
    informational = []

    studio_findings = _as_list(doc.get("input_validation_findings")) or []
    integration = _as_list(doc.get("integration_findings")) or []
    studio_errors = _as_list(doc.get("errors")) or []

    code_status, code_summary = _track(doc, "code_qa")
    pipeline_status, pipeline_summary = _track(doc, "pipeline_qa")
    code_facts, code_problems = _code_summary(code_summary)
    pipe_facts_raw, pipe_problems = _pipeline_summary(pipeline_summary)
    pipe_facts = pipe_facts_raw if pipe_facts_raw is not None else _empty_pipeline_facts()

    # ---- blocking conditions (FAIL)
    if code_facts["verdict"] == V_FAIL:
        blocking.append(_block(
            "FAIL_CODE_QA", "code_qa",
            "Code QA reports verdict FAIL: affirmative evidence of a "
            "quality failure (suite failure, gate rejection, blocked "
            "stage or confirmed diagnosis)"))

    if pipe_facts["release_blocking_findings"]:
        codes = ", ".join(pipe_facts["release_blocking_codes"] or
                          ["unknown"])
        blocking.append(_block(
            "FAIL_RELEASE_BLOCKING", "pipeline_qa",
            f"Pipeline QA carries release-blocking finding(s): {codes}; "
            "QC BLOCKED is a release-blocking condition under this policy"))
    elif pipe_facts["release_blocking_codes"]:
        codes = ", ".join(pipe_facts["release_blocking_codes"])
        blocking.append(_block(
            "FAIL_RELEASE_BLOCKING", "pipeline_qa",
            f"Pipeline QA release-blocking code(s): {codes}"))

    if pipe_facts["evidence_classification"] in BLOCKING_EVIDENCE:
        blocking.append(_block(
            "FAIL_PIPELINE_CONTRADICTORY_EVIDENCE", "pipeline_qa",
            f"Pipeline QA evidence classification is "
            f"{pipe_facts['evidence_classification']}: contradictory "
            "evidence is blocking under this policy"))

    # ---- incomplete conditions
    if code_status == "MISSING":
        incomplete.append(_reason(
            "INCOMPLETE_CODE_QA_MISSING", "code_qa",
            "no Code QA track was provided (or the input file was "
            "missing); a missing track is never a pass"))
    elif code_status is None:
        incomplete.append(_reason(
            "INCOMPLETE_CODE_QA_TRACK_INVALID", "code_qa",
            "Code QA track is missing or malformed in the envelope"))
    elif code_status == "INVALID":
        incomplete.append(_reason(
            "INCOMPLETE_CODE_QA_TRACK_INVALID", "code_qa",
            "Code QA track failed validation; its evidence cannot "
            "support PASS"))

    if pipeline_status == "MISSING":
        incomplete.append(_reason(
            "INCOMPLETE_PIPELINE_QA_MISSING", "pipeline_qa",
            "no Pipeline QA track was provided (or the input file was "
            "missing); a missing track is never a pass"))
    elif pipeline_status is None:
        incomplete.append(_reason(
            "INCOMPLETE_PIPELINE_QA_TRACK_INVALID", "pipeline_qa",
            "Pipeline QA track is missing or malformed in the envelope"))
    elif pipeline_status == "INVALID":
        incomplete.append(_reason(
            "INCOMPLETE_PIPELINE_QA_TRACK_INVALID", "pipeline_qa",
            "Pipeline QA track failed validation; its evidence cannot "
            "support PASS"))

    if code_facts["verdict"] == V_INCOMPLETE:
        incomplete.append(_reason(
            "INCOMPLETE_CODE_QA_VERDICT", "code_qa",
            "Code QA verdict is INCOMPLETE; the suite evidence is not "
            "trustworthy enough to certify"))
    elif code_facts["verdict"] is None and code_status not in (
            None, "MISSING"):
        incomplete.append(_reason(
            "INCOMPLETE_CODE_QA_VERDICT_UNKNOWN", "code_qa",
            f"Code QA verdict {code_facts['verdict_raw']!r} is missing or "
            "unknown; unknown values are never normalized into PASS"))

    pipe_cls = pipe_facts["evidence_classification"]
    if pipe_cls is not None and pipe_cls not in BLOCKING_EVIDENCE:
        if pipe_cls in ("EVIDENCE_INCOMPLETE", "NOT_ASSESSABLE"):
            incomplete.append(_reason(
                "INCOMPLETE_PIPELINE_QA_EVIDENCE", "pipeline_qa",
                f"Pipeline QA evidence classification is {pipe_cls}: "
                "mandatory evidence is missing, malformed, partial or "
                "not assessable"))
    elif pipe_cls is None and pipeline_status not in (None, "MISSING"):
        incomplete.append(_reason(
            "INCOMPLETE_PIPELINE_QA_CLASSIFICATION_UNKNOWN",
            "pipeline_qa",
            f"Pipeline QA evidence_classification "
            f"{pipe_facts['evidence_classification_raw']!r} is missing or "
            "unknown; unknown values are never normalized into PASS"))

    if pipe_facts["collection_status"] in ("partial", "unknown"):
        incomplete.append(_reason(
            "INCOMPLETE_PIPELINE_COLLECTION", "pipeline_qa",
            f"Pipeline QA collection status is "
            f"{pipe_facts['collection_status']!r}: evidence collection "
            "was not complete"))

    required = pipe_facts["required_findings_count"]
    if isinstance(required, int) and required > 0:
        incomplete.append(_reason(
            "INCOMPLETE_PIPELINE_REQUIRED_EVIDENCE", "pipeline_qa",
            f"Pipeline QA reports {required} required-evidence "
            "finding(s): mandatory artifacts missing, unreadable or "
            "otherwise not verified"))

    if studio_findings:
        incomplete.append(_reason(
            "INCOMPLETE_STUDIO_QA_VALIDATION_FINDINGS", "studio_qa",
            f"Studio QA envelope carries {len(studio_findings)} input "
            "validation finding(s): at least one track is missing or "
            "invalid"))

    if studio_errors:
        incomplete.append(_reason(
            "INCOMPLETE_STUDIO_QA_ERRORS", "studio_qa",
            f"Studio QA envelope carries {len(studio_errors)} error(s)"))

    integration_codes = [f.get("code") for f in integration
                         if isinstance(f, dict)]
    if "INTEGRATION_COMMIT_MISMATCH" in integration_codes:
        incomplete.append(_reason(
            "INCOMPLETE_COMMIT_MISMATCH", "integration",
            "Code QA and Pipeline QA record different commits; the two "
            "inputs cannot be trusted as a single coherent run"))

    provenance = pipe_facts["provenance"]
    verification = ((provenance or {}).get("provenance_verification")
                     if provenance else None)
    if verification != "verified":
        incomplete.append(_reason(
            "INCOMPLETE_PROVENANCE_NOT_VERIFIED", "pipeline_qa",
            f"pipeline provenance verification is {verification!r}; "
            "release policy P1.5-v1 requires 'verified' — provenance is "
            "never silently upgraded"))

    # level-2 track-summary problems are incomplete reasons
    for problem in code_problems + pipe_problems:
        if problem["code"].startswith(("CODE_QA_VERDICT",
                                       "PIPELINE_QA_CLASSIFICATION",
                                       "PIPELINE_QA_COLLECTION")):
            continue  # already represented above with the same detail
        incomplete.append(problem)

    # ---- informational observations (never flip the verdict)
    for finding in integration:
        if not isinstance(finding, dict):
            continue
        cls = finding.get("classification")
        code = finding.get("code")
        if cls in ("INFORMATIONAL", "SKIPPED"):
            informational.append(_observation(
                str(code), "integration",
                str(finding.get("detail") or "")))
    if code_facts["verdict"] == V_PASS and pipe_facts[
            "evidence_classification"] == "EVIDENCE_CONSISTENT":
        informational.append(_observation(
            "PASS_PRECONDITIONS_MET", "final_qa",
            "both tracks corroborate under policy P1.5-v1"))

    details = {
        "code_status": code_status,
        "pipeline_status": pipeline_status,
        "pipeline_summary_present": pipe_facts_raw is not None,
        "code": code_facts,
        "pipeline": pipe_facts,
        "integration_findings": [f for f in integration
                                 if isinstance(f, dict)],
        "studio_findings": [f for f in studio_findings
                            if isinstance(f, dict)],
    }
    return blocking, incomplete, informational, details


def evaluate(doc, level1, now: str | None = None):
    """Evaluate a parsed envelope. Returns the report dict pieces."""
    now = now or _now_utc()

    if level1:
        return {
            "verdict": V_INCOMPLETE,
            "blocking_reasons": [],
            "incomplete_reasons": [
                _reason(f["code"], "studio_qa",
                        f"{f['field']}: {f['detail']}") for f in level1],
            "informational_observations": [],
            "details": None,
        }

    blocking, incomplete, informational, details = _evaluate(doc, level1)
    if blocking:
        verdict = V_FAIL
    elif incomplete:
        verdict = V_INCOMPLETE
    else:
        verdict = V_PASS
    return {
        "verdict": verdict,
        "blocking_reasons": blocking,
        "incomplete_reasons": incomplete,
        "informational_observations": informational,
        "details": details,
    }


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------

def _qc_gate(pipe_facts):
    if pipe_facts is None:
        return {"status": "UNKNOWN", "release_blocking_codes": []}
    codes = pipe_facts["release_blocking_codes"]
    if "QC_BLOCKED" in codes or any(
            f.get("code") == "QC_BLOCKED"
            for f in pipe_facts["release_blocking_findings"]):
        return {"status": "BLOCKED", "release_blocking_codes": codes}
    return {"status": "NOT_BLOCKED", "release_blocking_codes": codes}


def build_report(doc, raw, input_path, now: str | None = None):
    now = now or _now_utc()
    level1 = _level1_findings(doc) if doc is not None else [
        {"code": "STUDIO_QA_INVALID_JSON", "field": "path",
         "detail": "input is not valid JSON / not an object",
         "classification": "INCOMPLETE"}]

    outcome = evaluate(doc, level1, now=now)
    verdict = outcome["verdict"]
    details = outcome["details"]
    pipe_facts = (details or {}).get("pipeline")
    pipe_present = (details or {}).get("pipeline_summary_present") \
        if details else False
    code_facts = (details or {}).get("code")

    provenance = None
    if pipe_facts:
        provenance = pipe_facts.get("provenance")
    provenance_verification = (provenance or {}).get("provenance_verification") \
        if provenance else None

    tracks_doc = _as_dict(doc.get("tracks")) if doc else {}
    code_track = _as_dict(tracks_doc.get("code_qa")) if tracks_doc else None
    pipeline_track = _as_dict(tracks_doc.get("pipeline_qa")) if tracks_doc else None
    tracks = {
        "code_qa": {
            "status": (details or {}).get("code_status"),
            "summary": (code_track or {}).get("summary") if doc else None,
        },
        "pipeline_qa": {
            "status": (details or {}).get("pipeline_status"),
            "summary": (pipeline_track or {}).get("summary") if doc else None,
        },
    }

    report = {
        "schema": SCHEMA,
        "report_version": REPORT_VERSION,
        "evaluator": dict(EVALUATOR),
        "evaluation_generated_at_utc": now,
        "policy": POLICY_ID,
        "input": {
            "path": str(input_path),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size_bytes": len(raw),
            "schema": doc.get("schema") if doc else None,
            "report_version": doc.get("report_version") if doc else None,
            "report_generated_at_utc": doc.get("report_generated_at_utc") if doc else None,
            "validation_status": "VALID" if not level1 else "INVALID",
            "level1_findings": level1,
        },
        "tracks": tracks,
        "studio_qa_findings": {
            "input_validation_findings": (details or {}).get("studio_findings")
            or (_as_list(doc.get("input_validation_findings")) if doc else [])
            or [],
            "integration_findings": (details or {}).get("integration_findings")
            or (_as_list(doc.get("integration_findings")) if doc else [])
            or [],
        },
        "qc_gate": _qc_gate(pipe_facts if pipe_present else None),
        "provenance": {
            "verification": provenance_verification,
            "policy": ("release policy " + POLICY_ID + ": PASS requires "
                       "provenance_verification == 'verified'; "
                       "'unverified'/'unknown' yield INCOMPLETE and are "
                       "never silently upgraded"),
            "commit": (provenance or {}).get("commit") if provenance else None,
            "branch": (provenance or {}).get("branch") if provenance else None,
            "provenance_source": (provenance or {}).get("provenance_source")
            if provenance else None,
        },
        "code_qa": {
            "status": (details or {}).get("code_status"),
            "verdict": code_facts["verdict"] if code_facts else None,
            "suite": code_facts["suite"] if code_facts else None,
        },
        "pipeline_qa": {
            "status": (details or {}).get("pipeline_status"),
            "evidence_classification":
                pipe_facts["evidence_classification"] if pipe_facts else None,
            "collection_status":
                pipe_facts["collection_status"] if pipe_facts else None,
            "release_blocking_codes":
                pipe_facts["release_blocking_codes"] if pipe_facts else [],
            "required_findings_count":
                pipe_facts["required_findings_count"] if pipe_facts else None,
        },
        "verdict": verdict,
        "blocking_reasons": outcome["blocking_reasons"],
        "incomplete_reasons": outcome["incomplete_reasons"],
        "informational_observations": outcome["informational_observations"],
        "errors": ([f"{f['code']}: {f['detail']}"
                    for f in outcome["incomplete_reasons"]]
                   if verdict != V_PASS else [])
                  + ([f"{f['code']}: {f['detail']}"
                      for f in outcome["blocking_reasons"]]
                     if verdict == V_FAIL else []),
        "warnings": (pipe_facts["warnings"] if pipe_facts else []),
        "verdict_note": VERDICT_NOTE,
    }
    return report


def evaluate_file(input_path, now: str | None = None) -> dict:
    """Load, validate and evaluate a Studio QA envelope."""
    p = Path(input_path)
    if not p.is_file():
        now = now or _now_utc()
        level1 = [{"code": "STUDIO_QA_INPUT_MISSING",
                   "field": "path",
                   "detail": f"input report not found: {p}",
                   "classification": "INCOMPLETE"}]
        return {
            "schema": SCHEMA,
            "report_version": REPORT_VERSION,
            "evaluator": dict(EVALUATOR),
            "evaluation_generated_at_utc": now,
            "policy": POLICY_ID,
            "input": {"path": str(p), "sha256": None, "size_bytes": None,
                      "schema": None, "report_version": None,
                      "report_generated_at_utc": None,
                      "validation_status": "MISSING",
                      "level1_findings": level1},
            "tracks": {"code_qa": {"status": None, "summary": None},
                       "pipeline_qa": {"status": None, "summary": None}},
            "studio_qa_findings": {"input_validation_findings": [],
                                   "integration_findings": []},
            "qc_gate": {"status": "UNKNOWN", "release_blocking_codes": []},
            "provenance": {"verification": None,
                           "policy": ("release policy " + POLICY_ID + ": "
                                      "unverified/unknown provenance yields "
                                      "INCOMPLETE"),
                           "commit": None, "branch": None,
                           "provenance_source": None},
            "code_qa": {"status": None, "verdict": None, "suite": None},
            "pipeline_qa": {"status": None, "evidence_classification": None,
                            "collection_status": None,
                            "release_blocking_codes": [],
                            "required_findings_count": None},
            "verdict": V_INCOMPLETE,
            "blocking_reasons": [],
            "incomplete_reasons": [
                _reason("STUDIO_QA_INPUT_MISSING", "studio_qa",
                        f"input report not found: {p}; a missing input "
                        "never yields PASS")],
            "informational_observations": [],
            "errors": [f"STUDIO_QA_INPUT_MISSING: input report not found: {p}"],
            "warnings": [],
            "verdict_note": VERDICT_NOTE,
        }

    raw = load_input_bytes(p)
    try:
        doc = _parse_json_document(raw)
    except Exception:
        doc = None
    return build_report(doc, raw, p, now=now)


def render_report(report: dict) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def write_report(report: dict, output, input_path,
                 overwrite: bool = False) -> Path:
    out = Path(output)
    out_real = out.resolve(strict=False)

    in_real = Path(input_path).resolve(strict=False)
    if out_real == in_real:
        raise FinalQAError(
            f"refusing to write the report over the input report: {out}")
    src_dir = in_real.parent
    if out_real == src_dir or src_dir in out_real.parents:
        raise FinalQAError(
            f"refusing to write the report inside the input report "
            f"directory: {out}")

    if out.exists() and not overwrite:
        raise FinalQAError(
            f"refusing to overwrite existing file: {out} (use --overwrite)")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_report(report), encoding="utf-8")
    except OSError as exc:
        raise FinalQAError(f"cannot write {out}: {exc}")
    return out


def _human_summary(report: dict) -> str:
    pipeline = report["pipeline_qa"]
    code = report["code_qa"]
    lines = [
        f"verdict: {report['verdict']} (policy {report['policy']})",
        f"code QA: status={code['status']} verdict={code['verdict']}",
        f"pipeline QA: status={pipeline['status']} "
        f"evidence={pipeline['evidence_classification']} "
        f"collection={pipeline['collection_status']}",
        f"qc gate: {report['qc_gate']['status']}"
        + (f" ({', '.join(report['qc_gate']['release_blocking_codes'])})"
           if report['qc_gate']['release_blocking_codes'] else ""),
        f"provenance: {report['provenance']['verification']}",
    ]
    for reason in report["blocking_reasons"]:
        lines.append(f"  BLOCKING {reason['code']}: {reason['detail']}")
    for reason in report["incomplete_reasons"]:
        lines.append(f"  INCOMPLETE {reason['code']}: {reason['detail']}")
    for obs in report["informational_observations"]:
        lines.append(f"  note {obs['code']}: {obs['detail']}")
    lines.append("note: this verdict does not publish or upload anything; "
                 "it is not a release authorization")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Final verdict mapping for TerraMind Studio QA. "
                    "Reads a terramind.studio_qa/1 envelope and applies "
                    "policy 'terramind.final_qa/1 decision v1'. Never "
                    "executes pytest or the production pipeline; read-only "
                    "with respect to the input.")
    parser.add_argument("--studio-qa", required=True,
                        help="path to a terramind.studio_qa/1 report "
                             "(read-only)")
    parser.add_argument("--output", required=True,
                        help="where to write the final QA report (never "
                             "onto/inside the input report directory)")
    parser.add_argument("--overwrite", action="store_true",
                        help="overwrite an existing --output file")
    args = parser.parse_args(argv)

    report = evaluate_file(args.studio_qa)
    try:
        out = write_report(report, args.output, args.studio_qa,
                           overwrite=args.overwrite)
    except FinalQAError as exc:
        print(f"final_qa: {exc}", file=sys.stderr)
        return 2

    print(_human_summary(report))
    print(f"report written: {out}")
    return 0
