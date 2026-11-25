"""P0.2 — Deterministic QA report generation (terramind.qa/1)."""

import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "qa_report", REPO_ROOT / "scripts" / "qa_report.py"
)
qa_report = importlib.util.module_from_spec(SPEC)
sys.modules["qa_report"] = qa_report
SPEC.loader.exec_module(qa_report)


def test_parse_junit_xml_counts(tmp_path):
    junit = tmp_path / "results.xml"
    junit.write_text(
        '<?xml version="1.0"?>\n'
        "<testsuite name='pytest' tests='4' failures='1' errors='0' "
        "skipped='1' time='2.5'>\n"
        "  <testcase classname='t' name='a'/>\n"
        "  <testcase classname='t' name='b'>\n"
        "    <failure/>\n"
        "  </testcase>\n"
        "  <testcase classname='t' name='c'>\n"
        "    <skipped/>\n"
        "  </testcase>\n"
        "  <testcase classname='t' name='d'/>\n"
        "</testsuite>\n"
    )

    suite = qa_report.parse_junit_xml(junit)

    assert suite == {
        "passed": 2,
        "failed": 1,
        "skipped": 1,
        "duration_seconds": 2.5,
    }


def test_report_passes(tmp_path):
    report = qa_report.build_report(
        suite={"passed": 10, "failed": 0, "skipped": 1,
               "duration_seconds": 1.5},
        gates=None,
        diagnosis=None,
        job_dir=None,
        run_id="qa_test",
        branch="arena-test",
        commit="abc123",
        python_version="CPython 3.10.12",
    )

    assert report["schema"] == "terramind.qa/1"
    assert report["verdict"] == "PASS"
    assert report["python"] == "CPython 3.10.12"
    assert report["branch"] == "arena-test"
    assert report["commit"] == "abc123"
    assert report["repair"] == {"status": "none", "attempts": 0}


def test_verdict_fails_on_suite_failure(tmp_path):
    report = qa_report.build_report(
        suite={"passed": 9, "failed": 1, "skipped": 0,
               "duration_seconds": 1.0},
        gates=None,
        diagnosis=None,
        job_dir=None,
        run_id="qa_test_fail",
    )

    assert report["verdict"] == "FAIL"


def test_verdict_fails_on_blocked_gate(tmp_path):
    report = qa_report.build_report(
        suite={"passed": 10, "failed": 0, "skipped": 0,
               "duration_seconds": 1.0},
        gates={"agent_count": 12, "blocked_count": 1, "failed_count": 0,
               "warning_count": 0, "stages": {"script": "BLOCKED"}},
        diagnosis=None,
        job_dir=None,
        run_id="qa_test_gate",
    )

    assert report["verdict"] == "FAIL"


def test_verdict_incomplete_when_no_data():
    report = qa_report.build_report(
        suite=None, gates=None, diagnosis=None, job_dir=None,
        run_id="qa_empty",
    )

    assert report["verdict"] == "INCOMPLETE"


def test_gates_are_trimmed_not_raw_reports(tmp_path):
    handoff = tmp_path / "handoff_validation.json"
    handoff.write_text(json.dumps({
        "agent_count": 12,
        "reports": [
            {
                "stage": "script",
                "status": "BLOCKED",
                "issues": ["some huge issue text " * 50],
                "warnings": [],
                "revision_attempts": 1,
                "execution_attempts": 2,
            },
        ],
        "warning_count": 0,
        "blocked_count": 1,
        "failed_count": 0,
        "revision_attempt_count": 1,
    }))

    diagnosis = {
        "schema": "terramind.diagnosis/1",
        "classification": "GATE_REJECTION",
        "evidence": [{"source": "handoff_validation.json",
                      "field": "reports[script].issue",
                      "excerpt": "x" * 280}],
    }

    diagnosis_path = tmp_path / "diagnosis.json"
    diagnosis_path.write_text(json.dumps(diagnosis))

    report = qa_report.build_report(
        suite={"passed": 1, "failed": 0, "skipped": 0,
               "duration_seconds": 0.5},
        gates=qa_report.gates_from_handoff(
            json.loads(handoff.read_text())
        ),
        diagnosis=json.loads(diagnosis_path.read_text()),
        job_dir=None,
        run_id="qa_test_compact",
    )

    rendered = json.dumps(report)

    assert "some huge issue text" not in rendered
    assert "reports" not in report["gates"]
    assert report["repair"]["status"] == "none"


def test_cli_stdout_and_out_file(tmp_path, capsys):
    job_dir = tmp_path / "outputs" / "20261117T000000Z_topic"
    job_dir.mkdir(parents=True)
    (job_dir / "package_index.json").write_text("{}")

    rc = qa_report.main([
        "--passed", "10", "--failed", "0", "--skipped", "1",
        "--duration", "1.5",
        "--job-dir", str(job_dir),
        "--run-id", "qa_cli_test",
        "--stdout",
    ])

    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["schema"] == "terramind.qa/1"
    assert printed["verdict"] == "PASS"
    assert printed["artifacts"]["job_id"] == "20261117T000000Z_topic"
    assert printed["artifacts"]["entries"][0]["name"] == "package_index.json"

    out = tmp_path / "qa.json"
    rc = qa_report.main([
        "--passed", "10", "--failed", "0", "--skipped", "0",
        "--job-dir", str(job_dir),
        "--run-id", "qa_cli_test",
        "--out", str(out),
    ])

    assert rc == 0
    assert json.loads(out.read_text())["run_id"] == "qa_cli_test"

    # Overwrite refusal.
    rc = qa_report.main(["--out", str(out)])

    assert rc == 2
