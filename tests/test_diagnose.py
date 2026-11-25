"""P0.1 — Deterministic, read-only failure diagnosis tests.

Fixtures are synthetic reconstructions of known failure modes; they are
not production artifacts. The classifier never calls an LLM and never
invents a root cause: ambiguous inputs stay UNCLASSIFIED. Every test
also asserts the inspected job directory is left byte-identical.
"""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "diagnose", REPO_ROOT / "scripts" / "diagnose.py"
)
diagnose = importlib.util.module_from_spec(SPEC)
sys.modules["diagnose"] = diagnose
SPEC.loader.exec_module(diagnose)


def make_job_dir(tmp_path, *, error=None, handoff=None, log=None):
    job_id = "20261117T064104Z_why-do-languages-differ"
    outputs = tmp_path / "outputs" / job_id
    logs = tmp_path / "logs"
    outputs.mkdir(parents=True)
    logs.mkdir(parents=True)

    if error is not None:
        (outputs / "error.json").write_text(json.dumps(error))
    if handoff is not None:
        (outputs / "handoff_validation.json").write_text(json.dumps(handoff))
    if log is not None:
        (logs / f"20261117T064104Z.log").write_text(log)

    return outputs


def failing_error(error_type, message):
    return {
        "job_id": "20261117T064104Z_why-do-languages-differ",
        "episode_id": None,
        "status": "FAILED",
        "error": message,
        "error_type": error_type,
        "handoff_validation": {
            "reports": [
                {
                    "stage": "script",
                    "status": "FAILED",
                    "issues": [],
                    "warnings": [],
                    "revision_attempts": 0,
                    "execution_attempts": 1,
                    "error_type": error_type,
                    "error_message": message,
                }
            ],
            "blocked_count": 0,
            "failed_count": 1,
            "warning_count": 0,
            "revision_attempt_count": 0,
            "execution_attempt_count": 1,
        },
        "duration_seconds": 1.0,
        "processing_duration_seconds": 1.0,
        "job_directory": "outputs/20261117T064104Z_why-do-languages-differ",
        "log_file": "logs/20261117T064104Z.log",
    }


def failing_handoff(stage, status, issues):
    return {
        "agent_count": 1,
        "reports": [
            {
                "stage": stage,
                "status": status,
                "issues": issues,
                "warnings": [],
                "revision_attempts": 1,
                "execution_attempts": 2,
                "error_type": None,
                "error_message": None,
            }
        ],
        "blocked_count": 1 if status == "BLOCKED" else 0,
        "failed_count": 1 if status == "FAILED" else 0,
        "warning_count": 0,
        "revision_attempt_count": 1,
        "execution_attempt_count": 2,
    }


def snapshot_tree(path):
    hashes = {}
    for file in sorted(path.rglob("*")):
        if file.is_file():
            hashes[file.relative_to(path)] = hashlib.sha256(
                file.read_bytes()
            ).hexdigest()
    return hashes


def test_token_cap_is_classified_from_error_json(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        error=failing_error(
            "LLMTruncatedError",
            "Output hit the generation token cap; the incomplete "
            "output was rejected and not retried unchanged.",
        ),
    )
    before = snapshot_tree(tmp_path)

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["schema"] == "terramind.diagnosis/1"
    assert diagnosis["classification"] == "TOKEN_CAP"
    assert diagnosis["failed_stage"] == "script"
    assert diagnosis["evidence"], "evidence must reference raw excerpts"
    assert any(
        "error.json" in entry["source"] for entry in diagnosis["evidence"]
    )
    assert snapshot_tree(tmp_path) == before  # read-only


def test_unresolved_assertion_is_classified(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        handoff=failing_handoff(
            "script",
            "BLOCKED",
            [
                "Script presents an UNRESOLVED research claim as an "
                "assertion (classification: UNRESOLVED, no verified "
                "supporting evidence): The ability to form complex "
                "sentences is influenced by genetic factors."
            ],
        ),
    )

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "UNRESOLVED_ASSERTION"
    assert diagnosis["gates"]["blocked_count"] == 1
    assert diagnosis["failed_stage"] == "script"


def test_topic_off_axis_is_classified(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        handoff=failing_handoff(
            "script",
            "BLOCKED",
            ["Narration does not contain recognizable topic keywords "
             "for the requested subject."],
        ),
    )

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "TOPIC_OFF_AXIS"


def test_rate_limited_is_classified_from_429(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        error=failing_error(
            "RuntimeError",
            "Retrieval failed after 429 Too Many Requests from the "
            "scholarly API.",
        ),
    )

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "RATE_LIMITED"


def test_schema_contract_is_classified(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        error=failing_error(
            "ScriptSchemaError",
            "Insufficient verified evidence: every research claim is "
            "UNRESOLVED. Refusing to invent causal explanations.",
        ),
    )

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "SCHEMA_CONTRACT"


def test_provider_transport_is_classified(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        error=failing_error(
            "URLError",
            "<urlopen error timed out>",
        ),
    )

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "PROVIDER_TRANSPORT"


def test_human_review_required_is_classified(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        handoff=failing_handoff(
            "fact_check",
            "BLOCKED",
            ["Fact check requires NEEDS_HUMAN_SOURCE_REVIEW before "
             "any narration may state these claims."],
        ),
    )

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "HUMAN_REVIEW_REQUIRED"


def test_generic_gate_rejection_is_classified(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        handoff=failing_handoff(
            "script",
            "BLOCKED",
            ["required field 'narration' is empty"],
        ),
    )

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "GATE_REJECTION"


def test_ambiguous_failure_stays_unclassified(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        error={
            "job_id": "20261117T064104Z_why-do-languages-differ",
            "status": "FAILED",
            "error": "something inexplicable happened",
            "error_type": "MysteryError",
            "duration_seconds": 1.0,
        },
        handoff={
            "agent_count": 1,
            "reports": [],
            "blocked_count": 0,
            "failed_count": 0,
            "warning_count": 0,
            "revision_attempt_count": 0,
            "execution_attempt_count": 1,
        },
    )

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "UNCLASSIFIED"
    assert diagnosis["evidence"] == []


def test_missing_everything_is_unclassified_not_crash(tmp_path):
    job_dir = tmp_path / "outputs" / "20261117T064104Z_unknown-job"
    job_dir.mkdir(parents=True)

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["classification"] == "UNCLASSIFIED"
    assert "error.json" in diagnosis["files_missing"]
    assert "handoff_validation.json" in diagnosis["files_missing"]


def test_log_path_resolves_job_directory(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        error=failing_error(
            "LLMTruncatedError",
            "Output hit the generation token cap.",
        ),
        log="2026-11-17 | ERROR | token cap",
    )

    log_path = (tmp_path / "logs"
                / "20261117T064104Z.log")

    diagnosis = diagnose.inspect(log_path)

    assert diagnosis["classification"] == "TOKEN_CAP"
    assert any(
        name.endswith("error.json") for name in diagnosis["files_inspected"]
    )


def test_revision_attempts_are_reported(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        handoff=failing_handoff(
            "script",
            "BLOCKED",
            ["required field 'narration' is empty"],
        ),
    )

    diagnosis = diagnose.inspect(job_dir)

    assert diagnosis["revision"]["revision_attempt_count"] == 1
    assert diagnosis["revision"]["execution_attempt_count"] == 2


def test_cli_refuses_to_overwrite_without_force(tmp_path):
    job_dir = make_job_dir(
        tmp_path,
        handoff=failing_handoff(
            "script",
            "BLOCKED",
            ["required field 'narration' is empty"],
        ),
    )
    out = tmp_path / "diagnosis.json"
    out.write_text("sentinel")

    rc = diagnose.main([str(job_dir), "--out", str(out)])

    assert rc == 2
    assert out.read_text() == "sentinel"


def test_cli_writes_diagnosis_to_stdout_by_default(tmp_path, capsys):
    job_dir = make_job_dir(
        tmp_path,
        handoff=failing_handoff(
            "script",
            "BLOCKED",
            ["required field 'narration' is empty"],
        ),
    )

    rc = diagnose.main([str(job_dir)])

    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["classification"] == "GATE_REJECTION"
    assert printed["schema"] == "terramind.diagnosis/1"
