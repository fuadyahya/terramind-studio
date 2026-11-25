"""Regression tests for the P0 code-review remediation.

Synthetic fixtures only. No LLM calls, no network, no audio, no
YouTube, no production artifacts. These tests pin the fail-closed
verdict contract of scripts/qa_report.py and the malformed-input
resilience of scripts/diagnose.py.
"""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load(name, relpath):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / relpath)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


diagnose = _load("diagnose", "scripts/diagnose.py")
qa_report = _load("qa_report", "scripts/qa_report.py")

EXPECTED_STAGES = [
    "manager", "scout", "research", "fact_check", "script", "storyboard",
    "animation", "voice", "editor", "quality", "publisher", "analyst",
]

CLEAN_SUITE = {"passed": 324, "failed": 0, "skipped": 2,
               "duration_seconds": 1.5}


def make_handoff(*, stages, blocked=0, failed=0, warning=0,
                 agent_count=None, reports=None):
    if reports is None:
        reports = [
            {
                "stage": stage,
                "status": status,
                "issues": [],
                "warnings": [],
                "revision_attempts": 0,
                "error_type": None,
                "error_message": None,
            }
            for stage, status in stages
        ]
    if agent_count is None:
        agent_count = len(reports)
    return {
        "agent_count": agent_count,
        "reports": reports,
        "warning_count": warning,
        "blocked_count": blocked,
        "failed_count": failed,
        "revision_attempt_count": 0,
        "execution_attempt_count": len(reports),
    }


def clean_gates():
    return qa_report.gates_from_handoff(
        make_handoff(stages=[(stage, "PASS") for stage in EXPECTED_STAGES])
    )


def gates_with(handoff):
    return qa_report.gates_from_handoff(handoff)


def verdict(suite=None, gates=None, diagnosis=None):
    return qa_report.verdict(suite, gates, diagnosis)


def build(suite=None, gates=None, diagnosis=None):
    return qa_report.build_report(
        suite=suite, gates=gates, diagnosis=diagnosis, job_dir=None,
        run_id="qa_test_review", branch="arena-test", commit="abc123",
        python_version="CPython 3.11.2",
    )


# ---------------------------------------------------------------- suite --

def test_blocked_stage_with_zero_blocked_count_fails():
    stages = [(stage, "PASS") for stage in EXPECTED_STAGES]
    stages[4] = ("script", "BLOCKED")  # blocked stage, declared 0
    handoff = make_handoff(stages=stages, blocked=0, agent_count=12)

    report = build(suite=dict(CLEAN_SUITE), gates=gates_with(handoff))

    assert report["verdict"] == "FAIL"
    assert any("BLOCKED" in note for note in report["notes"])


def test_failed_stage_with_zero_failed_count_fails():
    stages = [(stage, "PASS") for stage in EXPECTED_STAGES]
    stages[0] = ("manager", "FAILED")  # failed stage, declared 0
    handoff = make_handoff(stages=stages, failed=0, agent_count=12)

    report = build(suite=dict(CLEAN_SUITE), gates=gates_with(handoff))

    assert report["verdict"] == "FAIL"


def test_suite_only_report_may_pass():
    # Unit-test QA mode: no pipeline evidence embedded at all.
    report = build(suite=dict(CLEAN_SUITE))

    assert report["verdict"] == "PASS"


def test_gates_only_pipeline_report_is_not_pass():
    gates = clean_gates()  # valid, clean, zero failures

    report = build(gates=gates)  # suite absent

    assert report["verdict"] == "INCOMPLETE"
    assert any("suite" in note for note in report["notes"])


def test_clean_pipeline_evidence_may_pass():
    report = build(suite=dict(CLEAN_SUITE), gates=clean_gates())

    assert report["verdict"] == "PASS"


def test_empty_stage_reports_are_incomplete():
    handoff = make_handoff(stages=[], agent_count=12, reports=[])

    report = build(suite=dict(CLEAN_SUITE), gates=gates_with(handoff))

    assert report["verdict"] == "INCOMPLETE"


def test_missing_expected_stage_reports_are_incomplete():
    # 11 of 12 stages present, agent_count still claims 12.
    stages = [(stage, "PASS") for stage in EXPECTED_STAGES[:-1]]
    handoff = make_handoff(stages=stages, agent_count=12)

    report = build(suite=dict(CLEAN_SUITE), gates=gates_with(handoff))

    assert report["verdict"] == "INCOMPLETE"
    assert any("agent_count" in note for note in report["notes"])


def test_duplicate_stage_records_are_incomplete():
    reports = [
        {
            "stage": stage,
            "status": "PASS",
            "issues": [],
            "warnings": [],
            "revision_attempts": 0,
        }
        for stage in EXPECTED_STAGES[:-1]
    ]
    reports.append(dict(reports[-1]))  # duplicate last stage
    handoff = make_handoff(stages=None, agent_count=12, reports=reports)

    gates = gates_with(handoff)

    assert gates["duplicate_stages"], gates

    report = build(suite=dict(CLEAN_SUITE), gates=gates)

    assert report["verdict"] == "INCOMPLETE"
    assert any("duplicate" in note for note in report["notes"])


def test_agent_count_mismatch_is_incomplete():
    stages = [(stage, "PASS") for stage in EXPECTED_STAGES]
    handoff = make_handoff(stages=stages, agent_count=11)

    report = build(suite=dict(CLEAN_SUITE), gates=gates_with(handoff))

    assert report["verdict"] == "INCOMPLETE"


def test_negative_counts_are_incomplete():
    gates = clean_gates()
    gates["blocked_count"] = -1

    report = build(suite=dict(CLEAN_SUITE), gates=gates)

    assert report["verdict"] == "INCOMPLETE"


def test_boolean_counts_are_incomplete():
    gates = clean_gates()
    gates["failed_count"] = False

    report = build(suite=dict(CLEAN_SUITE), gates=gates)

    assert report["verdict"] == "INCOMPLETE"


def test_string_counts_are_incomplete():
    gates = clean_gates()
    gates["blocked_count"] = "0"

    report = build(suite=dict(CLEAN_SUITE), gates=gates)

    assert report["verdict"] == "INCOMPLETE"


def test_float_counts_are_incomplete():
    gates = clean_gates()
    gates["agent_count"] = 12.0

    report = build(suite=dict(CLEAN_SUITE), gates=gates)

    assert report["verdict"] == "INCOMPLETE"


def test_suite_counts_must_be_non_negative_integers():
    for bad in ({"passed": -1, "failed": 0, "skipped": 0},
                {"passed": "324", "failed": 0, "skipped": 0},
                {"passed": True, "failed": 0, "skipped": 0},
                {"passed": 1, "failed": 0},  # missing skipped
                ):
        report = build(suite=dict(bad, duration_seconds=1.0),
                       gates=clean_gates())
        assert report["verdict"] == "INCOMPLETE", bad


def test_suite_negative_duration_is_incomplete():
    report = build(suite={"passed": 1, "failed": 0, "skipped": 0,
                          "duration_seconds": -0.5},
                   gates=clean_gates())

    assert report["verdict"] == "INCOMPLETE"


def test_suite_nan_duration_is_incomplete():
    report = build(suite={"passed": 1, "failed": 0, "skipped": 0,
                          "duration_seconds": float("nan")},
                   gates=clean_gates())

    assert report["verdict"] == "INCOMPLETE"


def test_junit_inconsistent_totals_are_rejected(tmp_path):
    junit = tmp_path / "bad.xml"
    junit.write_text(
        "<testsuite name='x' tests='1' failures='2' errors='0' "
        "skipped='0' time='1.0'><testcase name='a'/></testsuite>")

    with pytest.raises(ValueError):
        qa_report.parse_junit_xml(junit)

    rc = qa_report.main(["--junit-xml", str(junit)])

    assert rc == 2


def test_junit_negative_attribute_is_rejected(tmp_path):
    junit = tmp_path / "bad.xml"
    junit.write_text(
        "<testsuite name='x' tests='-3' failures='0' errors='0' "
        "skipped='0' time='1.0'/>")

    with pytest.raises(ValueError):
        qa_report.parse_junit_xml(junit)


def test_junit_non_numeric_time_is_rejected(tmp_path):
    junit = tmp_path / "bad.xml"
    junit.write_text(
        "<testsuite name='x' tests='1' failures='0' errors='0' "
        "skipped='0' time='later'/>")

    with pytest.raises(ValueError):
        qa_report.parse_junit_xml(junit)


def test_unknown_stage_status_is_incomplete():
    stages = [(stage, "PASS") for stage in EXPECTED_STAGES]
    stages[2] = ("research", "MAYBE")
    handoff = make_handoff(stages=stages, agent_count=12)

    report = build(suite=dict(CLEAN_SUITE), gates=gates_with(handoff))

    assert report["verdict"] == "INCOMPLETE"


def test_declared_counters_inconsistent_with_stages_are_incomplete():
    stages = [(stage, "PASS") for stage in EXPECTED_STAGES]
    stages[4] = ("script", "BLOCKED")
    handoff = make_handoff(stages=stages, blocked=0, failed=0,
                           agent_count=12)  # declared clean, stage blocked

    gates = gates_with(handoff)

    assert gates["problems"], gates  # build must record the inconsistency

    report = build(suite=dict(CLEAN_SUITE), gates=gates)

    # Failure signal (BLOCKED stage) wins over the counter problem.
    assert report["verdict"] == "FAIL"

    # And with gates hand-built without build-time problems, the verdict
    # must still fail closed rather than PASS.
    naive = {"agent_count": 12, "blocked_count": 0, "failed_count": 0,
             "warning_count": 0,
             "stages": {stage: status for stage, status in stages}}
    assert build(suite=dict(CLEAN_SUITE), gates=naive)["verdict"] == "FAIL"


def test_positive_declared_counters_fail_even_with_clean_stages():
    gates = clean_gates()
    gates["blocked_count"] = 1   # declared positive
    gates["derived_counts"] = {"PASS": 12, "WARNING": 0,
                               "BLOCKED": 0, "FAILED": 0}
    gates.pop("problems", None)  # inconsistent evidence, but still FAIL

    report = build(suite=dict(CLEAN_SUITE), gates=gates)

    assert report["verdict"] == "FAIL"


# ------------------------------------------------------------ diagnosis --

def make_diagnosis(classification, *, validity="ok", schema="terramind.diagnosis/1"):
    doc = {
        "schema": schema,
        "classification": classification,
        "validity": validity,
        "evidence": [],
        "files_inspected": [],
        "files_missing": [],
    }
    return doc


# UNCLASSIFIED deliberately removed from the FAIL matrix: round-2 review
# finding 1 mandates UNCLASSIFIED => INCOMPLETE (see
# tests/test_review_regressions_2.py).
@pytest.mark.parametrize("classification", [
    "UNRESOLVED_ASSERTION",
    "HUMAN_REVIEW_REQUIRED",
    "GATE_REJECTION",
    "TOKEN_CAP",
])
def test_embedded_diagnosis_never_masked_by_passing_suite(classification):
    report = build(suite=dict(CLEAN_SUITE), gates=clean_gates(),
                   diagnosis=make_diagnosis(classification))

    assert report["verdict"] == "FAIL"
    assert any(classification in note for note in report["notes"])


def test_diagnosis_with_wrong_schema_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE),
                   diagnosis=make_diagnosis("GATE_REJECTION",
                                            schema="terramind.diagnosis/2"))

    assert report["verdict"] == "INCOMPLETE"


def test_diagnosis_without_classification_is_incomplete():
    doc = make_diagnosis("")
    doc["classification"] = None

    report = build(suite=dict(CLEAN_SUITE), diagnosis=doc)

    assert report["verdict"] == "INCOMPLETE"


def test_diagnosis_marked_malformed_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE),
                   diagnosis=make_diagnosis("GATE_REJECTION",
                                            validity="malformed"))

    assert report["verdict"] == "INCOMPLETE"


def test_diagnosis_that_is_not_an_object_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE), diagnosis=["not", "an", "object"])

    assert report["verdict"] == "INCOMPLETE"


def test_gates_from_handoff_rejects_non_object_root(tmp_path):
    with pytest.raises(ValueError):
        qa_report.gates_from_handoff(["not", "an", "object"])


# ------------------------------------------------------------- diagnose --

def write_job(tmp_path, *, error=None, handoff=None, raw_error=None,
              raw_handoff=None, log_id=None, log_text=None):
    job_id = "20261117T064104Z_why-do-languages-differ"
    outputs = tmp_path / "outputs" / job_id
    logs = tmp_path / "logs"
    outputs.mkdir(parents=True)
    logs.mkdir(parents=True)

    if raw_error is not None:
        (outputs / "error.json").write_text(raw_error)
    elif error is not None:
        (outputs / "error.json").write_text(json.dumps(error))

    if raw_handoff is not None:
        (outputs / "handoff_validation.json").write_text(raw_handoff)
    elif handoff is not None:
        (outputs / "handoff_validation.json").write_text(json.dumps(handoff))

    if log_id is not None and log_text is not None:
        (logs / f"{log_id}.log").write_text(log_text)

    return outputs


def test_handoff_root_must_be_an_object(tmp_path):
    job_dir = write_job(tmp_path, raw_handoff="[1, 2, 3]")

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["validity"] in ("partial", "malformed")
    assert any(entry["source"] == "handoff_validation.json"
               for entry in diagnosis["malformed_inputs"])
    assert "handoff_validation.json (malformed:" in " ".join(
        diagnosis["files_missing"])


def test_invalid_json_in_handoff_does_not_crash(tmp_path):
    job_dir = write_job(tmp_path, raw_handoff="{not json")

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "UNCLASSIFIED"
    assert any("handoff_validation.json" in entry["source"]
               for entry in diagnosis["malformed_inputs"])


def test_non_list_issues_and_warnings_are_recorded(tmp_path):
    handoff = make_handoff(stages=[("script", "BLOCKED")], blocked=1)
    handoff["reports"][0]["issues"] = "narration is empty"   # not a list
    handoff["reports"][0]["warnings"] = {"oops": True}         # not a list
    job_dir = write_job(tmp_path, handoff=handoff)

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["validity"] == "partial"
    problems = " ".join(entry["problem"]
                        for entry in diagnosis["malformed_inputs"])
    assert "issues" in problems and "warnings" in problems
    assert diagnosis["gates"]["blocked_count"] == 1


def test_bogus_counts_are_never_converted_silently(tmp_path):
    handoff = make_handoff(stages=[("script", "BLOCKED")], blocked=1)
    handoff["blocked_count"] = "one"      # not an integer
    handoff["agent_count"] = True          # boolean, not an integer
    handoff["failed_count"] = -1           # out of range
    job_dir = write_job(tmp_path, handoff=handoff)

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["validity"] == "partial"
    assert diagnosis["consistency"]["counter_check"] == "incomplete"
    problems = " ".join(entry["problem"]
                        for entry in diagnosis["malformed_inputs"])
    assert "blocked_count" in problems
    assert "agent_count" in problems
    assert "failed_count" in problems


def test_declared_counters_disagreeing_with_reports_are_flagged(tmp_path):
    handoff = make_handoff(stages=[("script", "BLOCKED")], blocked=0)
    job_dir = write_job(tmp_path, handoff=handoff)

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["consistency"]["counter_check"] == "inconsistent"
    assert diagnosis["consistency"]["counter_mismatches"]
    assert diagnosis["validity"] == "partial"
    # Derived count (the truth from the reports) is reported, not the
    # bogus declared one.
    assert diagnosis["gates"]["blocked_count"] == 1
    assert diagnosis["gates"]["declared"]["blocked_count"] == 0


def test_duplicate_stage_records_in_handoff_are_flagged(tmp_path):
    reports = [
        {"stage": "script", "status": "PASS", "issues": [],
         "warnings": [], "revision_attempts": 0},
        {"stage": "script", "status": "BLOCKED", "issues": ["x"],
         "warnings": [], "revision_attempts": 0},
    ]
    handoff = make_handoff(stages=None, agent_count=2, reports=reports,
                           blocked=1)
    job_dir = write_job(tmp_path, handoff=handoff)

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["consistency"]["duplicate_stages"] == ["script"]
    assert diagnosis["validity"] == "partial"


def test_blocked_stage_with_zero_counters_still_classifies(tmp_path):
    handoff = make_handoff(stages=[("script", "BLOCKED")], blocked=0)
    job_dir = write_job(tmp_path, handoff=handoff)

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "GATE_REJECTION"
    assert diagnosis["failed_stage"] == "script"


def test_error_json_root_must_be_an_object(tmp_path):
    job_dir = write_job(tmp_path, raw_error='"just a string"')

    diagnosis = diagnose.inspect(job_dir)

    assert any(entry["source"] == "error.json"
               for entry in diagnosis["malformed_inputs"])


def test_invalid_json_error_does_not_crash(tmp_path):
    job_dir = write_job(tmp_path, raw_error="{oops")

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "UNCLASSIFIED"
    assert "error.json (unreadable:" in " ".join(diagnosis["files_missing"])


def test_unreadable_files_stay_visible(tmp_path):
    job_dir = write_job(tmp_path)  # nothing written

    diagnosis = diagnose.inspect(job_dir)

    assert "error.json" in diagnosis["files_missing"]
    assert "handoff_validation.json" in diagnosis["files_missing"]
    assert "log" in diagnosis["files_missing"]


def test_diagnosis_does_not_modify_inspected_artifacts(tmp_path):
    handoff = make_handoff(stages=[("script", "BLOCKED")], blocked=1)
    job_dir = write_job(tmp_path, handoff=handoff,
                        log_id="20261117T064104Z", log_text="log line")
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in job_dir.rglob("*") if p.is_file()}

    diagnose.inspect(job_dir)

    after = {p: hashlib.sha256(p.read_bytes()).hexdigest()
             for p in job_dir.rglob("*") if p.is_file()}

    assert before == after


def test_log_from_another_job_is_not_attached(tmp_path):
    job_dir = write_job(tmp_path,
                        log_id="20261117T999999Z",  # different job id
                        log_text="token cap")

    diagnosis = diagnose.inspect(job_dir)

    assert "log" in diagnosis["files_missing"]
    assert not any(entry.endswith(".log")
                   for entry in diagnosis["files_inspected"])


def test_log_input_without_job_dir_stays_unattached(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    log_path = logs / "20261117T064104Z.log"
    log_path.write_text("token cap reached for the generation")

    diagnosis = diagnose.inspect(log_path)

    assert diagnosis["job_association"] == "none"
    assert diagnosis["validity"] == "partial"
    assert diagnosis["gates"] is None
    assert diagnosis["files_missing"], diagnosis


def test_log_input_with_ambiguous_job_dirs_is_not_guessed(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir(parents=True)
    log_path = logs / "20261117T064104Z.log"
    log_path.write_text("token cap reached")

    for suffix in ("alpha", "beta"):
        candidate = tmp_path / "outputs" / f"20261117T064104Z_{suffix}"
        candidate.mkdir(parents=True)
        (candidate / "error.json").write_text(json.dumps(
            {"status": "FAILED", "error_type": "LLMTruncatedError"}))

    diagnosis = diagnose.inspect(log_path)

    assert diagnosis["job_association"].startswith("ambiguous")
    assert diagnosis["gates"] is None
    assert not any(entry.endswith("error.json")
                   for entry in diagnosis["files_inspected"])


def test_log_input_with_unique_job_dir_is_inspected(tmp_path):
    handoff = make_handoff(stages=[("script", "BLOCKED")], blocked=1)
    write_job(tmp_path, handoff=handoff,
              log_id="20261117T064104Z", log_text="log line")

    log_path = tmp_path / "logs" / "20261117T064104Z.log"

    diagnosis = diagnose.inspect(log_path)

    assert diagnosis["job_association"] == "unique"
    assert diagnosis["classification"] == "GATE_REJECTION"


def test_embedded_error_handoff_fallback_is_labelled(tmp_path):
    error = {
        "job_id": "20261117T064104Z_why-do-languages-differ",
        "status": "FAILED",
        "error": "Output hit the generation token cap.",
        "error_type": "LLMTruncatedError",
        "handoff_validation": {
            "reports": [
                {"stage": "script", "status": "FAILED", "issues": [],
                 "warnings": [], "revision_attempts": 0,
                 "execution_attempts": 1,
                 "error_type": "LLMTruncatedError",
                 "error_message": "token cap"},
            ],
            "warning_count": 0,
            "blocked_count": 0,
            "failed_count": 1,
            "revision_attempt_count": 0,
            "execution_attempt_count": 1,
        },
    }
    job_dir = write_job(tmp_path, error=error)  # no standalone handoff

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "TOKEN_CAP"
    assert diagnosis["handoff_validation_source"] == \
        "error.json.handoff_validation"


def test_embedded_handoff_must_be_an_object(tmp_path):
    error = {"status": "FAILED", "error_type": "MysteryError",
             "handoff_validation": "not-an-object"}
    job_dir = write_job(tmp_path, error=error)

    diagnosis = diagnose.inspect(job_dir)

    assert any(entry["source"] == "error.json.handoff_validation"
               for entry in diagnosis["malformed_inputs"])
