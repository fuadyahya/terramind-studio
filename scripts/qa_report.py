#!/usr/bin/env python3
"""Produce a compact machine-readable QA report (schema terramind.qa/1).

P0 scope: this report NEVER runs tests by itself, never calls an LLM and
never repairs anything. It collects pytest results (explicit counts or a
JUnit XML file), optional gate/handoff data and optional diagnosis data,
and writes a compact JSON document. Logs and transcripts are never
embedded.

Verdict policy (fail-closed):

  FAIL        affirmative evidence of a quality failure: any suite test
              failed, any gate stage is BLOCKED or FAILED, any declared
              blocked/failed gate counter is positive, or an embedded
              diagnosis carries a confirmed-failure classification
              (UNRESOLVED_ASSERTION, TOPIC_OFF_AXIS, TOKEN_CAP,
              RATE_LIMITED, SCHEMA_CONTRACT, PROVIDER_TRANSPORT,
              HUMAN_REVIEW_REQUIRED, GATE_REJECTION) with an intact
              "ok" validity marker. An embedded diagnosis is never masked
              by a passing suite.
  INCOMPLETE  evidence was supplied but is missing, malformed, partial or
              inconsistent (invalid counters, agent_count vs stage reports,
              duplicate stage records, unknown stage names or statuses,
              missing expected pipeline stages, unusable diagnosis, or a
              diagnosis whose cause is UNCLASSIFIED / unknown / partial),
              or gates are embedded without suite results.
  PASS        suite present and internally consistent, and every embedded
              evidence source valid and clean. A plain suite-only report
              (no gates, no diagnosis embedded) passes when the suite is
              consistent and clean -- that mode is unit-test QA, not a
              claim about pipeline quality. Once gate/handoff evidence is
              embedded, both suite and gates must be present, consistent
              and clean for PASS.

FAIL vs INCOMPLETE: FAIL means something demonstrably failed; INCOMPLETE
means the evidence is not trustworthy enough to certify. Nothing converts
invalid evidence into a PASS.

Usage:
  python scripts/qa_report.py --stdout [options]
  python scripts/qa_report.py --out outputs/qa/<run_id>.json [options]

Options:
  --junit-xml PATH        parse pytest JUnit XML for suite results
  --passed N --failed N --skipped N --duration SEC
                          explicit suite numbers (used if --junit-xml absent;
                          all three counts required together)
  --handoff-validation PATH   include compact gate summary (no raw reports)
  --diagnosis PATH        embed an existing terramind.diagnosis/1 document
  --job-dir PATH          list artifact names + sizes (up to 50 entries)
  --run-id ID             override the generated run id
  --out PATH              write report here (default: stdout)
  --force                 overwrite --out if it exists
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree

SCHEMA = "terramind.qa/1"
REPAIR_P0 = {"status": "none", "attempts": 0}

_KNOWN_STATUSES = {"PASS", "WARNING", "BLOCKED", "FAILED"}
_MAX_COUNT = 100_000

# Pipeline stage roster, DERIVED FROM PRODUCTION CODE, NOT INVENTED:
# the exact ids passed to _execute_validated(...) in StudioDirector.run()
# (core/director.py, in execution order: manager 610, scout 618,
# research 632, fact_check 639, script 677, storyboard 697, animation
# 711, voice 717, editor 880, quality 897, publisher 943, analyst 955),
# matching the agent_identity mapping (director.py ~line 499) and
# expected_agent_count = 12 (~line 965). Encoded here instead of imported
# because qa_report.py must stay decoupled from production code and never
# mutate it; core/director.py is do-not-modify. If production ever adds,
# removes or renames a stage, this roster must be updated in the same
# change, and tests/test_pipeline_acceptance.py::EXPECTED_STAGES must
# continue to agree with both.
EXPECTED_STAGES = (
    "manager",
    "scout",
    "research",
    "fact_check",
    "script",
    "storyboard",
    "animation",
    "voice",
    "editor",
    "quality",
    "publisher",
    "analyst",
)

# Classifications scripts/diagnose.py can emit that always document a
# confirmed pipeline failure. Mirrors PRIORITY in scripts/diagnose.py,
# minus UNCLASSIFIED (which documents an *undetermined* cause, never a
# confirmed failure). Encoded locally to keep qa_report.py import-free.
_DIAGNOSIS_FAILURE_CLASSES = frozenset({
    "UNRESOLVED_ASSERTION",
    "TOPIC_OFF_AXIS",
    "TOKEN_CAP",
    "RATE_LIMITED",
    "SCHEMA_CONTRACT",
    "PROVIDER_TRANSPORT",
    "HUMAN_REVIEW_REQUIRED",
    "GATE_REJECTION",
})


def _git(args, cwd=None):
    try:
        out = subprocess.run(
            ["git", *args], cwd=cwd,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=10, check=False,
        )
        value = out.stdout.strip()
        return value or None
    except Exception:
        return None


def _as_int(value):
    """Strict non-negative integer extraction.

    Returns (int_value, error_or_None). Only genuine JSON integers are
    accepted: booleans, floats and strings (even numeric ones) are
    rejected -- evidence is never coerced into a count silently.
    """
    if isinstance(value, bool):
        return None, "boolean, expected integer"
    if isinstance(value, int):
        n = value
    else:
        return None, f"{value!r} is not an integer"
    if n < 0 or n > _MAX_COUNT:
        return None, f"out of range: {n}"
    return n, None


def _attr_int(suite, name, default=0):
    raw = suite.get(name)

    if raw is None:
        return default

    try:
        value = int(str(raw).strip())
    except ValueError:
        raise ValueError(
            f"testsuite attribute {name!r} is not an integer: {raw!r}"
        ) from None

    if value < 0:
        raise ValueError(
            f"testsuite attribute {name!r} is negative: {value}"
        )

    return value


def parse_junit_xml(path: Path) -> dict:
    tree = ElementTree.parse(path)
    root = tree.getroot()

    # pytest emits either <testsuite> or <testsuites><testsuite/>.
    suites = (
        [root] if root.tag == "testsuite"
        else [el for el in root.iter("testsuite")]
    )

    if not suites:
        raise ValueError("no <testsuite> element found in JUnit XML")

    passed = failed = errors = skipped = 0
    duration = 0.0

    for suite in suites:
        tests = _attr_int(suite, "tests")
        suite_failed = _attr_int(suite, "failures")
        suite_errors = _attr_int(suite, "errors")
        suite_skipped = _attr_int(suite, "skipped")

        if suite_failed + suite_errors + suite_skipped > tests:
            raise ValueError(
                f"testsuite {suite.get('name')!r}: failures+errors+skipped "
                f"({suite_failed + suite_errors + suite_skipped}) exceeds "
                f"tests ({tests})"
            )

        failed += suite_failed + suite_errors
        skipped += suite_skipped
        passed += max(tests - suite_failed - suite_errors - suite_skipped, 0)

        raw_time = str(suite.get("time", "0")).strip()

        try:
            suite_time = float(raw_time)
        except ValueError:
            raise ValueError(
                f"testsuite {suite.get('name')!r}: time attribute is not "
                f"a number: {raw_time!r}"
            ) from None

        if suite_time < 0 or suite_time != suite_time:
            raise ValueError(
                f"testsuite {suite.get('name')!r}: negative or NaN time: "
                f"{raw_time!r}"
            )

        duration += suite_time

    return {
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "duration_seconds": round(duration, 3),
    }


def gates_from_handoff(handoff: dict) -> dict:
    """Build a compact, validated gate summary from handoff_validation.json.

    Never embeds raw reports. Raises ValueError when the document is not a
    JSON object; everything else is recorded in ``problems`` so the caller
    can fail closed instead of crashing or guessing.
    """
    if not isinstance(handoff, dict):
        raise ValueError(
            f"handoff_validation.json root must be a JSON object, "
            f"got {type(handoff).__name__}"
        )

    problems: list[str] = []

    raw_reports = handoff.get("reports")

    if raw_reports is None:
        problems.append("missing reports list")
        reports: list = []
    elif not isinstance(raw_reports, list):
        problems.append(
            f"reports is {type(raw_reports).__name__}, expected list")
        reports = []
    else:
        reports = raw_reports

    stages: dict[str, str] = {}
    duplicates: list[str] = []
    derived = {"PASS": 0, "WARNING": 0, "BLOCKED": 0, "FAILED": 0}

    for index, report in enumerate(reports):
        if not isinstance(report, dict):
            problems.append(
                f"reports[{index}] is {type(report).__name__}, expected object")
            continue

        stage = str(report.get("stage") or "").strip()

        if not stage:
            problems.append(f"reports[{index}] has no stage name")
            stage = f"<unnamed-{index}>"

        raw_status = report.get("status")
        status = str(raw_status or "").strip().upper()

        if status not in _KNOWN_STATUSES:
            problems.append(
                f"reports[{stage}].status unknown: {raw_status!r}")
        else:
            derived[status] += 1

        if stage in stages:
            duplicates.append(stage)

        stages[stage] = status

    counts: dict[str, int | None] = {}

    required_counts = (
        "agent_count",
        "warning_count",
        "blocked_count",
        "failed_count",
        "revision_attempt_count",
        "execution_attempt_count",
    )

    for key in required_counts:
        if key not in handoff or handoff[key] is None:
            if key in ("agent_count", "warning_count",
                       "blocked_count", "failed_count"):
                problems.append(f"missing {key}")
            counts[key] = None
            continue
        value, err = _as_int(handoff[key])
        if value is None:
            problems.append(f"{key} invalid: {err}")
        counts[key] = value

    for key in ("passed_count",):
        raw = handoff.get(key)

        if raw is None:
            counts[key] = None
            continue

        value, err = _as_int(raw)

        if value is None:
            problems.append(f"{key} invalid: {err}")

        counts[key] = value

    reports_emitted = len(reports)

    agent_count = counts["agent_count"]

    if agent_count is not None:
        if agent_count == 0:
            problems.append("agent_count is 0 (no agents executed)")
        if agent_count != reports_emitted:
            problems.append(
                f"agent_count {agent_count} != stage reports "
                f"emitted {reports_emitted}")

    derived_for = {"warning_count": "WARNING",
                   "blocked_count": "BLOCKED",
                   "failed_count": "FAILED"}

    for key, derived_key in derived_for.items():
        declared = counts[key]

        if declared is not None and declared != derived[derived_key]:
            problems.append(
                f"{key} declared {declared} != derived "
                f"{derived[derived_key]} from stage reports")

    return {
        "agent_count": agent_count,
        "passed_count": counts["passed_count"],
        "warning_count": counts["warning_count"],
        "blocked_count": counts["blocked_count"],
        "failed_count": counts["failed_count"],
        "revision_attempt_count": counts["revision_attempt_count"],
        "execution_attempt_count": counts["execution_attempt_count"],
        "reports_emitted": reports_emitted,
        "derived_counts": derived,
        "stages": stages,
        "duplicate_stages": sorted(set(duplicates)),
        "problems": problems,
    }


def _validate_suite(suite):
    """Return (problems, suite_failed_count, valid)."""
    if not isinstance(suite, dict):
        return [f"suite is {type(suite).__name__}, expected object"], None, \
            False

    problems: list[str] = []
    values: dict[str, int] = {}

    for key in ("passed", "failed", "skipped"):
        if key not in suite:
            problems.append(f"suite missing count: {key}")
            continue
        value, err = _as_int(suite[key])
        if value is None:
            problems.append(f"suite {key} invalid: {err}")
        else:
            values[key] = value

    duration = suite.get("duration_seconds", None)

    if duration is not None:
        duration_ok = (
            isinstance(duration, (int, float))
            and not isinstance(duration, bool)
            and duration == duration
            and duration >= 0
        )

        if not duration_ok:
            problems.append(
                f"suite duration_seconds invalid: {duration!r}")

    if problems:
        return problems, None, False

    return problems, values["failed"], True


def _validate_gates(gates):
    """Return (failures, problems) for an embedded gate summary."""
    failures: list[str] = []
    problems: list[str] = []

    for entry in gates.get("problems") or []:
        if isinstance(entry, str) and entry.strip():
            problems.append(f"gates: {entry}")
        else:
            problems.append("gates: unspecified problem recorded")

    duplicates = gates.get("duplicate_stages") or []

    if duplicates:
        shown = ", ".join(sorted({str(stage) for stage in duplicates}))
        problems.append(f"gates: duplicate stage records: {shown}")

    # Stage statuses from the compact stages mapping, or from a raw
    # reports list if a caller embedded one anyway.
    statuses: dict[str, str] = {}

    stages = gates.get("stages")

    if isinstance(stages, dict):
        for stage, status in stages.items():
            raw = status
            text = str(raw).strip().upper() if raw is not None else ""
            statuses[str(stage)] = text
    elif stages is not None:
        problems.append(
            f"gates: stages is {type(stages).__name__}, expected object")

    reports = gates.get("reports")

    if isinstance(reports, list):
        for report in reports:
            if isinstance(report, dict):
                statuses[str(report.get("stage") or "<unnamed>")] = str(
                    report.get("status") or ""
                ).strip().upper()
    elif reports is not None:
        problems.append(
            f"gates: reports is {type(reports).__name__}, expected list")

    if not statuses:
        problems.append("gates: no stage reports present")
    else:
        # Expected-stage completeness, derived from production
        # (see EXPECTED_STAGES above). A pipeline QA report must not
        # certify an incomplete stage roster even when agent_count
        # matches the (incomplete) reports length.
        missing = [stage for stage in EXPECTED_STAGES
                   if stage not in statuses]

        if missing:
            problems.append(
                "gates: missing expected stage report(s): "
                + ", ".join(missing))

        unknown = sorted(stage for stage in statuses
                         if stage not in EXPECTED_STAGES)

        if unknown:
            problems.append(
                "gates: unknown stage report(s): " + ", ".join(unknown))

    derived = {"PASS": 0, "WARNING": 0, "BLOCKED": 0, "FAILED": 0}

    for stage, status in statuses.items():
        if status not in _KNOWN_STATUSES:
            problems.append(
                f"gates: stage {stage!r} has unknown status {status!r}")
        else:
            derived[status] += 1

        if status == "BLOCKED":
            failures.append(f"gate stage {stage!r} is BLOCKED")
        elif status == "FAILED":
            failures.append(f"gate stage {stage!r} is FAILED")

    # Declared counters: validate strictly, never trust them blindly.
    declared: dict[str, int | None] = {}

    for key in ("agent_count", "warning_count",
                "blocked_count", "failed_count"):
        if key not in gates or gates[key] is None:
            problems.append(f"gates missing {key}")
            declared[key] = None
            continue
        value, err = _as_int(gates[key])
        if value is None:
            problems.append(f"gates {key} invalid: {err}")
        declared[key] = value

    agent_count = declared["agent_count"]

    if agent_count is not None:
        if agent_count == 0:
            problems.append("gates: agent_count is 0 (no agents executed)")
        if statuses and agent_count != len(statuses):
            problems.append(
                f"gates: agent_count {agent_count} != stage reports "
                f"emitted {len(statuses)}")
        elif not statuses:
            problems.append("gates: agent_count present but no stage data")

    # Positive declared blocked/failed counters always fail the report,
    # regardless of what the stage mapping claims.
    for key in ("blocked_count", "failed_count"):
        value = declared[key]
        if value is not None and value > 0:
            failures.append(f"gates declare {key}={value}")

    # Declared counters must agree with the derived stage statuses.
    for key, derived_key in (("warning_count", "WARNING"),
                             ("blocked_count", "BLOCKED"),
                             ("failed_count", "FAILED")):
        value = declared[key]
        if value is not None and statuses and value != derived[derived_key]:
            problems.append(
                f"gates: {key} declared {value} != derived "
                f"{derived[derived_key]} from stage reports")

    # Optional counters: validated when present, never required.
    for key in ("passed_count", "revision_attempt_count",
                "execution_attempt_count"):
        raw = gates.get(key)

        if raw is None:
            continue

        value, err = _as_int(raw)

        if value is None:
            problems.append(f"gates {key} invalid: {err}")

    return failures, problems


def _validate_diagnosis(diagnosis):
    """Return (failures, problems) for an embedded diagnosis document.

    Only a confirmed-failure classification -- one of _DIAGNOSIS_FAILURE_CLASSES --
    with an intact ("ok") validity marker is affirmative failure evidence.
    Everything else is incomplete or invalid evidence and can never yield
    PASS; UNCLASSIFIED and unknown classifications are never failures, and
    partial evidence is never treated as a confirmed failure either.
    """
    failures: list[str] = []
    problems: list[str] = []

    if not isinstance(diagnosis, dict):
        return [], [
            f"diagnosis is {type(diagnosis).__name__}, expected object"]

    schema = diagnosis.get("schema")

    if schema != "terramind.diagnosis/1":
        problems.append(f"diagnosis schema unrecognized: {schema!r}")
        return failures, problems

    classification = diagnosis.get("classification")

    if not isinstance(classification, str) or not classification.strip():
        problems.append("diagnosis classification missing or not a string")
        return failures, problems

    cls = classification  # exact enum match; no silent normalization
    validity = diagnosis.get("validity", None)

    if validity == "malformed":
        problems.append(
            "diagnosis is marked malformed; evidence is not usable")
        return failures, problems

    if validity is None:
        problems.append(
            f"diagnosis claims {cls} but carries no validity marker; "
            f"evidence cannot be trusted")
        return failures, problems

    if validity not in ("ok", "partial"):
        problems.append(
            f"diagnosis validity unrecognized: {validity!r}")
        return failures, problems

    if cls == "UNCLASSIFIED":
        problems.append(
            "diagnosis reports UNCLASSIFIED (failure cause undetermined); "
            "human review required to confirm the failure")
        return failures, problems

    if cls not in _DIAGNOSIS_FAILURE_CLASSES:
        problems.append(f"diagnosis classification unknown: {cls!r}")
        return failures, problems

    if validity == "partial":
        problems.append(
            f"diagnosis reports {cls} but evidence validity is partial "
            f"(malformed or inconsistent inputs were present); not "
            f"treated as a confirmed failure")
        return failures, problems

    # validity == "ok" and a known failure classification:
    # affirmative evidence of a pipeline failure. Never masked by a suite.
    failures.append(f"diagnosis reports {cls}")
    return failures, problems


def _evaluate(suite, gates, diagnosis):
    """Return (verdict, notes) applying the fail-closed policy."""
    failures: list[str] = []
    problems: list[str] = []

    suite_present = suite is not None
    gates_present = gates is not None

    if suite_present:
        suite_problems, suite_failed, suite_valid = _validate_suite(suite)
        problems.extend(suite_problems)

        if suite_valid and suite_failed:
            failures.append(f"suite reports {suite_failed} failed test(s)")

    if gates_present:
        if not isinstance(gates, dict):
            problems.append(
                f"gates is {type(gates).__name__}, expected object")
        else:
            gate_failures, gate_problems = _validate_gates(gates)
            failures.extend(gate_failures)
            problems.extend(gate_problems)

        if not suite_present:
            problems.append("gates embedded without suite results")

    if diagnosis is not None:
        diag_failures, diag_problems = _validate_diagnosis(diagnosis)
        failures.extend(diag_failures)
        problems.extend(diag_problems)

    notes = [f"failure: {entry}" for entry in failures]
    notes += [f"problem: {entry}" for entry in problems]

    if failures:
        return "FAIL", notes
    if problems:
        return "INCOMPLETE", notes
    if not suite_present and not gates_present and diagnosis is None:
        return "INCOMPLETE", ["problem: no evidence supplied"]
    return "PASS", notes


def verdict(suite: dict | None, gates: dict | None,
            diagnosis: dict | None = None) -> str:
    return _evaluate(suite, gates, diagnosis)[0]


def artifact_listing(job_dir: Path, limit: int = 50) -> list[dict]:
    items = []
    for path in sorted(job_dir.iterdir()):
        if len(items) >= limit:
            break
        if path.is_file():
            items.append({"name": path.name, "bytes": path.stat().st_size})
    return items


def build_report(
    *,
    suite: dict | None,
    gates: dict | None,
    diagnosis: dict | None,
    job_dir: Path | None,
    run_id: str | None = None,
    branch: str | None = None,
    commit: str | None = None,
    python_version: str | None = None,
) -> dict:
    commit = commit if commit is not None else _git(["rev-parse", "HEAD"])
    branch = branch if branch is not None else _git(
        ["rev-parse", "--abbrev-ref", "HEAD"]
    )
    generated = datetime.now(timezone.utc)
    short = (commit or "nogit")[:8]
    run_id = run_id or f"qa_{generated.strftime('%Y%m%dT%H%M%SZ')}_{short}"

    artifacts = []
    if job_dir is not None and job_dir.is_dir():
        artifacts = artifact_listing(job_dir)
        job_id = job_dir.name
    else:
        job_id = None

    if diagnosis and isinstance(diagnosis, dict) \
            and diagnosis.get("input_path") and job_id is None:
        job_id = Path(str(diagnosis["input_path"])).name

    final_verdict, notes = _evaluate(suite, gates, diagnosis)

    report = {
        "schema": SCHEMA,
        "run_id": run_id,
        "generated_at_utc": generated.isoformat(),
        "branch": branch,
        "commit": commit,
        "python": python_version
        or f"{platform.python_implementation()} {platform.python_version()}",
        "suite": suite,
        "gates": gates,
        "diagnosis": diagnosis,
        "repair": dict(REPAIR_P0),
        "artifacts": {
            "job_id": job_id,
            "job_directory": str(job_dir) if job_dir else None,
            "entries": artifacts,
        } if job_dir else None,
        "verdict": final_verdict,
        "notes": notes,
    }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit-xml", help="pytest JUnit XML report")
    parser.add_argument("--passed", type=int)
    parser.add_argument("--failed", type=int)
    parser.add_argument("--skipped", type=int)
    parser.add_argument("--duration", type=float)
    parser.add_argument("--handoff-validation",
                        help="handoff_validation.json to summarize")
    parser.add_argument("--diagnosis", help="diagnosis.json to embed")
    parser.add_argument("--job-dir", help="job directory to list artifacts")
    parser.add_argument("--run-id", help="override the generated run id")
    parser.add_argument("--out", help="write report to this path "
                                      "(default: stdout)")
    parser.add_argument("--stdout", action="store_true",
                        help="print report to stdout (default)")
    parser.add_argument("--force", action="store_true",
                        help="overwrite --out if it exists")
    args = parser.parse_args(argv)

    # ---- pytest suite results
    suite = None

    if args.junit_xml:
        junit_path = Path(args.junit_xml)

        if not junit_path.is_file():
            print(f"junit xml not found: {junit_path}", file=sys.stderr)
            return 2

        try:
            suite = parse_junit_xml(junit_path)
        except (ElementTree.ParseError, ValueError) as exc:
            print(f"cannot parse {junit_path}: {exc}", file=sys.stderr)
            return 2

    elif args.passed is not None or args.failed is not None \
            or args.skipped is not None:
        if args.passed is None or args.failed is None \
                or args.skipped is None:
            print("explicit suite results require --passed, --failed and "
                  "--skipped together", file=sys.stderr)
            return 2

        if args.passed < 0 or args.failed < 0 or args.skipped < 0:
            print("suite counts must be non-negative", file=sys.stderr)
            return 2

        if args.duration is not None and args.duration < 0:
            print("--duration must be non-negative", file=sys.stderr)
            return 2

        suite = {
            "passed": args.passed,
            "failed": args.failed,
            "skipped": args.skipped,
            "duration_seconds": args.duration,
        }

    # ---- gate summary (compact, no raw reports)
    gates = None

    if args.handoff_validation:
        hv_path = Path(args.handoff_validation)

        if not hv_path.is_file():
            print(f"handoff_validation.json not found: {hv_path}",
                  file=sys.stderr)
            return 2

        try:
            handoff = json.loads(hv_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"cannot parse {hv_path}: {exc}", file=sys.stderr)
            return 2

        try:
            gates = gates_from_handoff(handoff)
        except ValueError as exc:
            print(f"cannot use {hv_path}: {exc}", file=sys.stderr)
            return 2

    # ---- diagnosis (already compact, terramind.diagnosis/1)
    diagnosis = None

    if args.diagnosis:
        diag_path = Path(args.diagnosis)

        if not diag_path.is_file():
            print(f"diagnosis not found: {diag_path}", file=sys.stderr)
            return 2

        try:
            diagnosis = json.loads(diag_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"cannot parse {diag_path}: {exc}", file=sys.stderr)
            return 2

    job_dir = Path(args.job_dir) if args.job_dir else None

    if job_dir is not None and not job_dir.is_dir():
        print(f"job directory not found: {job_dir}", file=sys.stderr)
        return 2

    report = build_report(
        suite=suite, gates=gates, diagnosis=diagnosis,
        job_dir=job_dir, run_id=args.run_id,
    )
    rendered = json.dumps(report, indent=2, ensure_ascii=False)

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

        print(f"QA report written to {out_path}")
        return 0

    print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
