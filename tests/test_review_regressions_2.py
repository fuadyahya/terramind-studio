"""Regression tests for the second P0 code-review remediation.

Synthetic fixtures only. No LLM calls, no network, no audio, no
YouTube, no production artifacts. Covers:

  Finding 1 - diagnosis classification semantics (only confirmed failure
              classes with an intact validity marker may FAIL;
              UNCLASSIFIED, unknown classifications and partial validity
              are INCOMPLETE and never PASS);
  Finding 2 - expected pipeline stage completeness (a pipeline QA report
              must not certify an incomplete roster even when
              agent_count matches the incomplete reports length);
  Finding 3 - the full matrix of the above.

The expected stage roster is derived from core/director.py (see
EXPECTED_STAGES in scripts/qa_report.py for the derivation and citations).
"""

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


qa_report = _load("qa_report", "scripts/qa_report.py")

EXPECTED_STAGES = list(qa_report.EXPECTED_STAGES)
assert len(EXPECTED_STAGES) == 12

CLEAN_SUITE = {"passed": 324, "failed": 0, "skipped": 2,
               "duration_seconds": 1.5}

FAILURE_CLASSES = [
    "UNRESOLVED_ASSERTION",
    "TOPIC_OFF_AXIS",
    "TOKEN_CAP",
    "RATE_LIMITED",
    "SCHEMA_CONTRACT",
    "PROVIDER_TRANSPORT",
    "HUMAN_REVIEW_REQUIRED",
    "GATE_REJECTION",
]


def make_diagnosis(classification, *, validity="ok",
                   schema="terramind.diagnosis/1", evidence=None):
    return {
        "schema": schema,
        "classification": classification,
        "validity": validity,
        "evidence": evidence if evidence is not None else [],
        "files_inspected": [],
        "files_missing": [],
    }


def make_handoff(stage_names, *, agent_count=None):
    reports = [
        {"stage": stage, "status": "PASS", "issues": [], "warnings": [],
         "revision_attempts": 0, "error_type": None, "error_message": None}
        for stage in stage_names
    ]
    return {
        "agent_count": agent_count if agent_count is not None else len(reports),
        "reports": reports,
        "warning_count": 0,
        "blocked_count": 0,
        "failed_count": 0,
        "revision_attempt_count": 0,
        "execution_attempt_count": len(reports),
    }


def gates_for(stage_names, *, agent_count=None):
    return qa_report.gates_from_handoff(
        make_handoff(stage_names, agent_count=agent_count))


def build(*, suite=None, gates=None, diagnosis=None):
    return qa_report.build_report(
        suite=suite, gates=gates, diagnosis=diagnosis, job_dir=None,
        run_id="qa_test_round2", branch="arena-test", commit="abc123",
        python_version="CPython 3.11.2",
    )


# ------------------------------------------------ finding 1: diagnosis --

@pytest.mark.parametrize("classification", FAILURE_CLASSES)
def test_every_confirmed_failure_classification_fails(classification):
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis(classification))

    assert report["verdict"] == "FAIL"
    assert any(classification in note for note in report["notes"])


def test_unclassified_diagnosis_with_passing_suite_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis("UNCLASSIFIED"))

    assert report["verdict"] == "INCOMPLETE"
    assert any("UNCLASSIFIED" in note for note in report["notes"])


def test_unclassified_diagnosis_without_gates_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE),
                   diagnosis=make_diagnosis("UNCLASSIFIED"))

    assert report["verdict"] == "INCOMPLETE"


def test_unknown_classification_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis("RESOURCE_EXHAUSTION"))

    assert report["verdict"] == "INCOMPLETE"
    assert any("unknown" in note.lower() for note in report["notes"])


def test_classification_matching_is_exact_not_normalized():
    # Lowercase enum spelling is not a known classification.
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis("token_cap"))

    assert report["verdict"] == "INCOMPLETE"


@pytest.mark.parametrize("classification", FAILURE_CLASSES)
def test_partial_validity_downgrades_failure_to_incomplete(classification):
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis(classification,
                                            validity="partial"))

    assert report["verdict"] == "INCOMPLETE"
    assert any("partial" in note for note in report["notes"])


def test_partial_validity_unclassified_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis("UNCLASSIFIED",
                                            validity="partial"))

    assert report["verdict"] == "INCOMPLETE"


def test_missing_validity_marker_is_incomplete():
    doc = make_diagnosis("TOKEN_CAP")
    del doc["validity"]

    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=doc)

    assert report["verdict"] == "INCOMPLETE"
    assert any("validity" in note for note in report["notes"])


def test_unrecognized_validity_marker_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis("TOKEN_CAP", validity="yes"))

    assert report["verdict"] == "INCOMPLETE"


def test_malformed_validity_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis("TOKEN_CAP",
                                            validity="malformed"))

    assert report["verdict"] == "INCOMPLETE"


def test_malformed_schema_diagnosis_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis("TOKEN_CAP",
                                            schema="terramind.diagnosis/2"))

    assert report["verdict"] == "INCOMPLETE"


def test_non_object_diagnosis_is_incomplete():
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis="TOKEN_CAP")

    assert report["verdict"] == "INCOMPLETE"


def test_diagnosis_never_promotes_verdict_without_failure_evidence():
    # A clean, full pipeline report plus UNCLASSIFIED stays INCOMPLETE,
    # never PASS.
    report = build(suite=dict(CLEAN_SUITE), gates=gates_for(EXPECTED_STAGES),
                   diagnosis=make_diagnosis("UNCLASSIFIED"))

    assert report["verdict"] == "INCOMPLETE"


# ----------------------------------------------------- finding 2: roster --

def test_five_valid_stages_with_matching_agent_count_do_not_pass():
    subset = EXPECTED_STAGES[:5]

    report = build(suite=dict(CLEAN_SUITE),
                   gates=gates_for(subset, agent_count=5))

    assert report["verdict"] == "INCOMPLETE"
    assert any("missing expected stage" in note for note in report["notes"])
    for stage in EXPECTED_STAGES[5:]:
        assert stage in " ".join(report["notes"])


def test_five_valid_stages_handbuilt_gates_do_not_pass():
    naive = {"agent_count": 5, "blocked_count": 0, "failed_count": 0,
             "warning_count": 0,
             "stages": {stage: "PASS" for stage in EXPECTED_STAGES[:5]}}

    report = build(suite=dict(CLEAN_SUITE), gates=naive)

    assert report["verdict"] == "INCOMPLETE"


def test_eleven_expected_stages_with_matching_agent_count_do_not_pass():
    subset = [stage for stage in EXPECTED_STAGES if stage != "analyst"]

    report = build(suite=dict(CLEAN_SUITE),
                   gates=gates_for(subset, agent_count=11))

    assert report["verdict"] == "INCOMPLETE"
    assert any("analyst" in note for note in report["notes"])


@pytest.mark.parametrize("dropped", EXPECTED_STAGES)
def test_any_single_missing_expected_stage_blocks_pass(dropped):
    subset = [stage for stage in EXPECTED_STAGES if stage != dropped]

    report = build(suite=dict(CLEAN_SUITE),
                   gates=gates_for(subset, agent_count=11))

    assert report["verdict"] == "INCOMPLETE"
    assert any(dropped in note for note in report["notes"])


def test_all_twelve_expected_stages_pass():
    report = build(suite=dict(CLEAN_SUITE),
                   gates=gates_for(EXPECTED_STAGES))

    assert report["verdict"] == "PASS"


def test_duplicate_stages_do_not_pass():
    stages = EXPECTED_STAGES[:-1] + ["manager"]  # duplicate manager
    report = build(suite=dict(CLEAN_SUITE),
                   gates=gates_for(stages, agent_count=12))

    assert report["verdict"] == "INCOMPLETE"
    assert any("duplicate" in note for note in report["notes"])


def test_unknown_stage_names_do_not_pass():
    stages = [stage for stage in EXPECTED_STAGES if stage != "analyst"]
    stages.append("wizard")  # unknown stage, roster still incomplete

    report = build(suite=dict(CLEAN_SUITE),
                   gates=gates_for(stages, agent_count=12))

    assert report["verdict"] == "INCOMPLETE"
    notes = " ".join(report["notes"])
    assert "wizard" in notes
    assert "analyst" in notes


def test_extra_unknown_stage_on_top_of_full_roster_does_not_pass():
    stages = EXPECTED_STAGES + ["wizard"]

    report = build(suite=dict(CLEAN_SUITE),
                   gates=gates_for(stages, agent_count=13))

    assert report["verdict"] == "INCOMPLETE"
    assert any("wizard" in note for note in report["notes"])


def test_incomplete_roster_never_promotes_to_pass_even_with_clean_counters():
    gates = gates_for(EXPECTED_STAGES[:6], agent_count=6)
    gates["derived_counts"] = {"PASS": 6, "WARNING": 0,
                               "BLOCKED": 0, "FAILED": 0}

    report = build(suite=dict(CLEAN_SUITE), gates=gates)

    assert report["verdict"] == "INCOMPLETE"


def test_expected_stages_roster_matches_production_order():
    # The roster must equal the production call sequence documented from
    # core/director.py in scripts/qa_report.py.
    assert EXPECTED_STAGES == [
        "manager", "scout", "research", "fact_check", "script",
        "storyboard", "animation", "voice", "editor", "quality",
        "publisher", "analyst",
    ]


def test_incomplete_handoff_file_via_cli_does_not_pass(tmp_path, capsys):
    handoff_file = tmp_path / "handoff_validation.json"
    handoff_file.write_text(
        json.dumps(make_handoff(EXPECTED_STAGES[:5], agent_count=5)))

    rc = qa_report.main([
        "--passed", "10", "--failed", "0", "--skipped", "1",
        "--handoff-validation", str(handoff_file),
        "--run-id", "qa_test_cli",
    ])

    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["verdict"] == "INCOMPLETE"
    assert any("missing expected stage" in note
               for note in printed["notes"])


def test_complete_handoff_file_via_cli_passes(tmp_path, capsys):
    handoff_file = tmp_path / "handoff_validation.json"
    handoff_file.write_text(json.dumps(make_handoff(EXPECTED_STAGES)))

    rc = qa_report.main([
        "--passed", "10", "--failed", "0", "--skipped", "1",
        "--handoff-validation", str(handoff_file),
        "--run-id", "qa_test_cli_pass",
    ])

    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["verdict"] == "PASS"
