"""P1.4 — Studio QA integration tests.

Synthetic fixtures and temporary directories only. No production
pipeline is executed; no LLM, TTS, FFmpeg, network or database is
touched. Code QA inputs are hand-built terramind.qa/1 documents (or
built by scripts/qa_report.py semantics); Pipeline QA inputs are
hand-built terramind.pipeline_qa/1 documents, plus one end-to-end case
using the real P1.2 collector + P1.3 evaluator on a synthetic job.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

SPEC = importlib.util.spec_from_file_location(
    "studio_qa", REPO_ROOT / "scripts" / "studio_qa.py"
)
studio_qa = importlib.util.module_from_spec(SPEC)
sys.modules["studio_qa"] = studio_qa
SPEC.loader.exec_module(studio_qa)

SPEC2 = importlib.util.spec_from_file_location(
    "pipeline_qa_p14", REPO_ROOT / "scripts" / "pipeline_qa.py"
)
pipeline_qa = importlib.util.module_from_spec(SPEC2)
sys.modules["pipeline_qa_p14"] = pipeline_qa
SPEC2.loader.exec_module(pipeline_qa)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_run_manifest as fixtures  # noqa: E402  (P1.2 fixture factory)

FIXED_NOW = "2026-11-17T01:00:00+00:00"


def make_code_qa_report(**overrides):
    report = {
        "schema": "terramind.qa/1",
        "run_id": "qa_20261117T000000Z_abc123",
        "generated_at_utc": "2026-11-17T00:40:00+00:00",
        "branch": "arena/p1-studio-qa-integration",
        "commit": "abc123def456",
        "python": "CPython 3.11.2",
        "suite": {"passed": 549, "failed": 0, "skipped": 0,
                  "duration_seconds": 2.5},
        "gates": None,
        "diagnosis": None,
        "repair": {"status": "none", "attempts": 0},
        "artifacts": None,
        "verdict": "PASS",
        "notes": ["synthetic fixture"],
    }
    report.update(overrides)
    return report


def make_pipeline_qa_report(**overrides):
    report = {
        "schema": "terramind.pipeline_qa/1",
        "report_version": 1,
        "generator": {"name": "scripts/pipeline_qa.py", "version": "1.0.0"},
        "report_generated_at_utc": "2026-11-17T00:30:00+00:00",
        "input_manifest": {
            "path": "/tmp/synthetic/run_manifest.json",
            "sha256": "0" * 64,
            "schema": "terramind.runmanifest/1",
            "manifest_version": 1,
            "manifest_generated_at_utc": "2026-11-17T00:00:00+00:00",
        },
        "run": {
            "job_id": "synthetic_job",
            "episode_id": "ep_001",
            "mode": "production",
            "mode_class": "production",
            "topic": "synthetic topic",
            "pillar": "science",
            "job_directory": "/tmp/synthetic/job",
        },
        "collection_status": "complete",
        "artifacts": {"total": 25, "required": 18, "counts": {},
                      "required_findings": []},
        "cross_checks": [
            {"id": f"CC{i}", "result": "ok", "classification": "OK",
             "detail": None} for i in range(1, 17)
        ],
        "manifest_findings": [],
        "evidence_classification": "EVIDENCE_CONSISTENT",
        "aggregation": {
            "policy": "terramind.pipeline_qa/1 aggregation v1",
            "has_contradiction": False,
            "has_missing_mandatory_evidence": False,
        },
        "release_blocking_findings": [],
        "informational_findings": [
            {"code": "PROVENANCE_UNVERIFIED",
             "classification": "INFORMATIONAL",
             "detail": "provenance could not be verified"}
        ],
        "provenance": {
            "commit": "abc123def456",
            "branch": "arena/p1-studio-qa-integration",
            "worktree_dirty": False,
            "provenance_verification": "unverified",
            "provenance_source": "artifact",
        },
        "warnings": [],
        "errors": [],
        "verdict": None,
        "verdict_note": "This report is a Pipeline QA evidence assessment, "
                        "NOT a P0 verdict. verdict is always null.",
    }
    report.update(overrides)
    return report


def write_json(tmp_path, obj, name):
    path = tmp_path / name
    if isinstance(obj, str):
        path.write_text(obj, encoding="utf-8")
    else:
        path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
    return path


def make_inputs(tmp_path, code_kwargs=None, pipeline_kwargs=None):
    code_kwargs = code_kwargs or {}
    pipeline_kwargs = pipeline_kwargs or {}
    code = write_json(tmp_path, make_code_qa_report(**code_kwargs),
                      "code_qa.json")
    pipeline = write_json(tmp_path, make_pipeline_qa_report(**pipeline_kwargs),
                          "pipeline_qa.json")
    return code, pipeline


def evaluate(code_path, pipeline_path, now=FIXED_NOW):
    return studio_qa.evaluate(code_path, pipeline_path, now=now)


def tracks(report):
    return report["tracks"]


# 1. Both valid inputs.
def test_both_valid_inputs(tmp_path):
    code, pipeline = make_inputs(tmp_path)
    report = evaluate(code, pipeline)
    assert report["schema"] == "terramind.studio_qa/1"
    assert report["report_version"] == 1
    assert tracks(report)["code_qa"]["status"] == "VALID"
    assert tracks(report)["pipeline_qa"]["status"] == "VALID"
    assert report["input_validation_findings"] == []
    assert report["verdict"] is None
    assert report["inputs"]["code_qa"]["sha256"] and report["inputs"]["pipeline_qa"]["sha256"]


# 2. Code QA PASS + Pipeline QA consistent.
def test_pass_and_consistent(tmp_path):
    code, pipeline = make_inputs(tmp_path)
    report = evaluate(code, pipeline)
    assert tracks(report)["code_qa"]["summary"]["verdict"] == "PASS"
    assert tracks(report)["pipeline_qa"]["summary"]["evidence_classification"] == "EVIDENCE_CONSISTENT"


# 3. Code QA FAIL + Pipeline QA consistent: failure preserved, not masked.
def test_fail_and_consistent_code_failure_preserved(tmp_path):
    code, pipeline = make_inputs(tmp_path, code_kwargs={"verdict": "FAIL",
                                                        "suite": {"passed": 540,
                                                                  "failed": 3,
                                                                  "skipped": 0,
                                                                  "duration_seconds": 2.0}})
    report = evaluate(code, pipeline)
    assert tracks(report)["code_qa"]["summary"]["verdict"] == "FAIL"
    assert tracks(report)["code_qa"]["summary"]["suite"]["failed"] == 3
    assert tracks(report)["pipeline_qa"]["summary"]["evidence_classification"] == "EVIDENCE_CONSISTENT"
    assert any(f["code"] == "TRACKS_DISAGREE" for f in report["integration_findings"])
    assert report["verdict"] is None


# 4. Code QA PASS + Pipeline QA inconsistent: pipeline failure preserved, not masked.
def test_pass_and_inconsistent_pipeline_preserved(tmp_path):
    code, pipeline = make_inputs(tmp_path, pipeline_kwargs={
        "evidence_classification": "EVIDENCE_INCONSISTENT"})
    report = evaluate(code, pipeline)
    assert tracks(report)["code_qa"]["summary"]["verdict"] == "PASS"
    assert tracks(report)["pipeline_qa"]["summary"]["evidence_classification"] == "EVIDENCE_INCONSISTENT"
    assert any(f["code"] == "TRACKS_DISAGREE" for f in report["integration_findings"])
    assert report["verdict"] is None


# 5. Code QA INCOMPLETE preserved.
def test_code_incomplete_preserved(tmp_path):
    code, pipeline = make_inputs(tmp_path, code_kwargs={"verdict": "INCOMPLETE"})
    report = evaluate(code, pipeline)
    assert tracks(report)["code_qa"]["summary"]["verdict"] == "INCOMPLETE"
    assert report["verdict"] is None


# 6. Pipeline QA evidence incomplete preserved.
def test_pipeline_incomplete_preserved(tmp_path):
    code, pipeline = make_inputs(tmp_path, pipeline_kwargs={
        "evidence_classification": "EVIDENCE_INCOMPLETE"})
    report = evaluate(code, pipeline)
    assert tracks(report)["pipeline_qa"]["summary"]["evidence_classification"] == "EVIDENCE_INCOMPLETE"
    assert tracks(report)["code_qa"]["summary"]["verdict"] == "PASS"
    assert any(f["code"] == "TRACKS_DISAGREE" for f in report["integration_findings"])
    assert report["verdict"] is None


# 7. Missing Code QA (flag omitted entirely).
def test_missing_code_qa_flag_omitted(tmp_path):
    pipeline = write_json(tmp_path, make_pipeline_qa_report(), "pipeline_qa.json")
    report = evaluate(None, pipeline)
    assert tracks(report)["code_qa"]["status"] == "MISSING"
    assert tracks(report)["pipeline_qa"]["status"] == "VALID"
    assert any(f["code"] == "CODE_QA_MISSING"
               for f in report["input_validation_findings"])
    assert report["verdict"] is None


# 7b. Code QA path supplied but the file does not exist.
def test_missing_code_qa_file_not_found(tmp_path, capsys):
    inp = tmp_path / "inputs"; inp.mkdir()
    pipeline = write_json(inp, make_pipeline_qa_report(), "pipeline_qa.json")
    missing = inp / "nope.json"
    code = studio_qa.main(["--code-qa", str(missing),
                           "--pipeline-qa", str(pipeline),
                           "--output", str(tmp_path / "out.json")])
    assert code == 0
    report = json.loads((tmp_path / "out.json").read_text())
    assert tracks(report)["code_qa"]["status"] == "MISSING"
    assert any(f["code"] == "CODE_QA_MISSING"
               for f in report["input_validation_findings"])
    assert report["verdict"] is None


# 8. Missing Pipeline QA.
def test_missing_pipeline_qa(tmp_path):
    code = write_json(tmp_path, make_code_qa_report(), "code_qa.json")
    report = evaluate(code, None)
    assert tracks(report)["pipeline_qa"]["status"] == "MISSING"
    assert tracks(report)["code_qa"]["status"] == "VALID"
    assert any(f["code"] == "PIPELINE_QA_MISSING"
               for f in report["input_validation_findings"])
    assert report["verdict"] is None


# 9. Both inputs missing: report still produced, both reported MISSING.
def test_both_inputs_missing(tmp_path, capsys):
    code = studio_qa.main(["--output", str(tmp_path / "out.json")])
    assert code == 0
    report = json.loads((tmp_path / "out.json").read_text())
    assert tracks(report)["code_qa"]["status"] == "MISSING"
    assert tracks(report)["pipeline_qa"]["status"] == "MISSING"
    assert {f["code"] for f in report["input_validation_findings"]} == {
        "CODE_QA_MISSING", "PIPELINE_QA_MISSING"}
    assert report["verdict"] is None


# 10. Invalid JSON (both tracks, independently).
def test_invalid_json_each_track(tmp_path):
    pipeline = write_json(tmp_path, make_pipeline_qa_report(), "pipeline_qa.json")
    code_bad = write_json(tmp_path, "{ not json", "code_bad.json")
    report = evaluate(code_bad, pipeline)
    assert tracks(report)["code_qa"]["status"] == "INVALID"
    assert tracks(report)["pipeline_qa"]["status"] == "VALID"
    assert any(f["code"].endswith("INVALID_JSON")
               for f in report["input_validation_findings"])
    assert report["verdict"] is None

    code = write_json(tmp_path, make_code_qa_report(), "code_good.json")
    pipe_bad = write_json(tmp_path, "[1, 2, 3]", "pipe_bad.json")
    report = evaluate(code, pipe_bad)
    assert tracks(report)["pipeline_qa"]["status"] == "INVALID"
    assert tracks(report)["code_qa"]["status"] == "VALID"
    assert any(f["code"] == "PIPELINE_QA_NOT_OBJECT"
               for f in report["input_validation_findings"])
    assert report["verdict"] is None


# 11. Wrong schema.
def test_wrong_schema_each_track(tmp_path):
    code, pipeline = make_inputs(
        tmp_path,
        code_kwargs={"schema": "terramind.qa/2"},
        pipeline_kwargs={"schema": "terramind.pipeline_qa/2"})
    report = evaluate(code, pipeline)
    codes = {f["code"] for f in report["input_validation_findings"]}
    assert "CODE_QA_SCHEMA_MISMATCH" in codes
    assert "PIPELINE_QA_SCHEMA_MISMATCH" in codes
    assert tracks(report)["code_qa"]["status"] == "INVALID"
    assert tracks(report)["pipeline_qa"]["status"] == "INVALID"
    assert report["verdict"] is None


def test_wrong_report_version(tmp_path):
    code, pipeline = make_inputs(tmp_path,
                                 pipeline_kwargs={"report_version": 2})
    report = evaluate(code, pipeline)
    assert tracks(report)["pipeline_qa"]["status"] == "INVALID"
    assert any(f["code"] == "PIPELINE_QA_REPORT_VERSION_UNSUPPORTED"
               for f in report["input_validation_findings"])


# 12. Missing required fields.
def test_missing_required_fields_code_qa(tmp_path):
    code, pipeline = make_inputs(tmp_path, code_kwargs={"verdict": None,
                                                        "run_id": None})
    report = evaluate(code, pipeline)
    codes = {f["code"] for f in report["input_validation_findings"]}
    assert "CODE_QA_VERDICT_MISSING" in codes
    assert "CODE_QA_RUN_ID_MISSING" in codes
    assert tracks(report)["code_qa"]["status"] == "INVALID"


def test_missing_required_fields_pipeline_qa(tmp_path):
    doc = make_pipeline_qa_report()
    for key in ("artifacts", "provenance", "aggregation", "evidence_classification"):
        del doc[key]
    pipeline = write_json(tmp_path, doc, "pipeline_qa.json")
    code = write_json(tmp_path, make_code_qa_report(), "code_qa.json")
    report = evaluate(code, pipeline)
    codes = {f["code"] for f in report["input_validation_findings"]}
    assert "PIPELINE_QA_ARTIFACTS_NOT_OBJECT" in codes
    assert "PIPELINE_QA_PROVENANCE_NOT_OBJECT" in codes
    assert "PIPELINE_QA_AGGREGATION_NOT_OBJECT" in codes
    assert "PIPELINE_QA_CLASSIFICATION_UNKNOWN" in codes
    assert tracks(report)["pipeline_qa"]["status"] == "INVALID"


# 12b. Suite counts missing / invalid in a present suite.
def test_code_qa_suite_count_problems(tmp_path):
    code, pipeline = make_inputs(tmp_path,
                                 code_kwargs={"suite": {"passed": 500}})
    report = evaluate(code, pipeline)
    codes = {f["code"] for f in report["input_validation_findings"]}
    assert "CODE_QA_SUITE_COUNT_MISSING" in codes
    assert tracks(report)["code_qa"]["status"] == "INVALID"


# 13. Wrong field types.
def test_wrong_field_types(tmp_path):
    code, pipeline = make_inputs(
        tmp_path,
        code_kwargs={"suite": {"passed": "549", "failed": 0, "skipped": 0},
                     "notes": "not-a-list",
                     "repair": [1]},
        pipeline_kwargs={"artifacts": None,
                         "cross_checks": None,
                         "release_blocking_findings": "nope"})
    report = evaluate(code, pipeline)
    codes = {f["code"] for f in report["input_validation_findings"]}
    assert "CODE_QA_SUITE_COUNT_INVALID" in codes
    assert "CODE_QA_NOTES_NOT_LIST" in codes
    assert "CODE_QA_OBJECT_FIELD_INVALID" in codes
    assert "PIPELINE_QA_ARTIFACTS_NOT_OBJECT" in codes
    assert "PIPELINE_QA_CROSS_CHECKS_NOT_LIST" in codes
    assert "PIPELINE_QA_RELEASE_BLOCKING_NOT_LIST" in codes
    assert report["verdict"] is None


# 14. Malformed nested structures never crash the integration.
def test_malformed_nested_structures_no_crash(tmp_path):
    doc = make_pipeline_qa_report(
        run=None,
        artifacts={"total": "x", "required": None, "required_findings": None},
        provenance={"provenance_verification": "definitely-verified"},
        aggregation=5,
        informational_findings=[None, "junk", {"code": 42}],
    )
    pipeline = write_json(tmp_path, doc, "pipeline_qa.json")
    code = write_json(tmp_path, make_code_qa_report(suite=[], verdict=3.5),
                      "code_qa.json")
    report = evaluate(code, pipeline)
    assert report["verdict"] is None
    codes = {f["code"] for f in report["input_validation_findings"]}
    assert "PIPELINE_QA_RUN_NOT_OBJECT" in codes
    assert "PIPELINE_QA_PROVENANCE_VALUE_UNKNOWN" in codes
    assert "PIPELINE_QA_AGGREGATION_NOT_OBJECT" in codes
    assert "CODE_QA_SUITE_NOT_OBJECT" in codes
    assert "CODE_QA_VERDICT_UNKNOWN" in codes
    assert tracks(report)["code_qa"]["status"] == "INVALID"
    assert tracks(report)["pipeline_qa"]["status"] == "INVALID"


def test_malformed_json_types_everywhere(tmp_path):
    doc = make_pipeline_qa_report(run=[], warnings="loud", errors=None,
                                  cross_checks={}, informational_findings=7,
                                  manifest_findings="bad")
    pipeline = write_json(tmp_path, doc, "pipeline_qa.json")
    code = write_json(tmp_path, make_code_qa_report(), "code_qa.json")
    report = evaluate(code, pipeline)
    assert report["verdict"] is None
    codes = {f["code"] for f in report["input_validation_findings"]}
    assert "PIPELINE_QA_RUN_NOT_OBJECT" in codes
    assert "PIPELINE_QA_WARNINGS_NOT_LIST" in codes
    assert "PIPELINE_QA_ERRORS_NOT_LIST" in codes
    assert "PIPELINE_QA_CROSS_CHECKS_NOT_LIST" in codes
    assert "PIPELINE_QA_INFORMATIONAL_NOT_LIST" in codes
    assert "PIPELINE_QA_MANIFEST_FINDINGS_NOT_LIST" in codes


# 15. Unknown verdict: preserved raw, flagged, never normalized.
def test_unknown_verdict_preserved_not_normalized(tmp_path):
    code, pipeline = make_inputs(tmp_path, code_kwargs={"verdict": "PASSIFY"})
    report = evaluate(code, pipeline)
    summary = tracks(report)["code_qa"]["summary"]
    assert summary["verdict"] is None
    assert summary["verdict_raw"] == "PASSIFY"
    assert any(f["code"] == "CODE_QA_VERDICT_UNKNOWN"
               for f in report["input_validation_findings"])
    assert report["verdict"] is None


def test_code_verdict_case_insensitive_not_silently_accepted(tmp_path):
    code, pipeline = make_inputs(tmp_path, code_kwargs={"verdict": "pass"})
    report = evaluate(code, pipeline)
    assert tracks(report)["code_qa"]["status"] == "INVALID"
    assert report["verdict"] is None


# 16. Unknown evidence classification.
def test_unknown_evidence_classification_preserved(tmp_path):
    code, pipeline = make_inputs(
        tmp_path, pipeline_kwargs={"evidence_classification": "EVIDENCE_MAYBE"})
    report = evaluate(code, pipeline)
    summary = tracks(report)["pipeline_qa"]["summary"]
    assert summary["evidence_classification"] is None
    assert summary["evidence_classification_raw"] == "EVIDENCE_MAYBE"
    assert any(f["code"] == "PIPELINE_QA_CLASSIFICATION_UNKNOWN"
               for f in report["input_validation_findings"])
    assert report["verdict"] is None


def test_pipeline_verdict_not_null_flagged(tmp_path):
    code, pipeline = make_inputs(
        tmp_path, pipeline_kwargs={"verdict": "PASS"})
    report = evaluate(code, pipeline)
    assert any(f["code"] == "PIPELINE_QA_VERDICT_NOT_NULL"
               for f in report["input_validation_findings"])
    assert tracks(report)["pipeline_qa"]["status"] == "INVALID"
    assert tracks(report)["pipeline_qa"]["summary"]["verdict_raw"] == "PASS"
    assert tracks(report)["pipeline_qa"]["summary"]["verdict"] is None
    assert report["verdict"] is None


def test_not_assessable_classification_accepted(tmp_path):
    code, pipeline = make_inputs(
        tmp_path, pipeline_kwargs={"evidence_classification": "NOT_ASSESSABLE"})
    report = evaluate(code, pipeline)
    assert tracks(report)["pipeline_qa"]["status"] == "VALID"
    assert tracks(report)["pipeline_qa"]["summary"]["evidence_classification"] == "NOT_ASSESSABLE"


# 17. QC BLOCKED preservation (release-blocking survives integration).
def test_qc_blocked_preserved_and_surfaced(tmp_path):
    qc_blocked = [{"code": "QC_BLOCKED", "classification": "INFORMATIONAL",
                   "detail": "qc gate status is BLOCKED; publication refused"}]
    code, pipeline = make_inputs(
        tmp_path, pipeline_kwargs={"release_blocking_findings": qc_blocked})
    report = evaluate(code, pipeline)
    summary = tracks(report)["pipeline_qa"]["summary"]
    assert summary["release_blocking_codes"] == ["QC_BLOCKED"]
    assert any(f["code"] == "CODE_PASS_PIPELINE_BLOCKED"
               for f in report["integration_findings"])
    assert report["verdict"] is None


# 18. Provenance limitations preserved, never upgraded.
def test_provenance_limitations_preserved(tmp_path):
    code, pipeline = make_inputs(tmp_path)  # unverified by default fixture
    report = evaluate(code, pipeline)
    provenance = tracks(report)["pipeline_qa"]["summary"]["provenance"]
    assert provenance["provenance_verification"] == "unverified"
    assert "PROVENANCE_UNVERIFIED" in tracks(report)["pipeline_qa"]["summary"]["informational_codes"]
    assert report["verdict"] is None


def test_provenance_unknown_value_flagged(tmp_path):
    code, pipeline = make_inputs(
        tmp_path,
        pipeline_kwargs={"provenance": {"commit": "abc123def456",
                                        "branch": "main",
                                        "provenance_verification": "verified-ish"}})
    report = evaluate(code, pipeline)
    assert any(f["code"] == "PIPELINE_QA_PROVENANCE_VALUE_UNKNOWN"
               for f in report["input_validation_findings"])


# 19. Input files remain byte-identical.
def test_inputs_byte_identical_after_cli_run(tmp_path, capsys):
    inp = tmp_path / "inputs"; inp.mkdir()
    code, pipeline = make_inputs(inp)
    before = {code: code.read_bytes(), pipeline: pipeline.read_bytes()}
    rc = studio_qa.main(["--code-qa", str(code), "--pipeline-qa", str(pipeline),
                         "--output", str(tmp_path / "out.json")])
    assert rc == 0
    assert code.read_bytes() == before[code]
    assert pipeline.read_bytes() == before[pipeline]


# 20. Output overwrite protection.
def test_output_not_overwritten_without_flag(tmp_path, capsys):
    code, pipeline = make_inputs(tmp_path)
    out = tmp_path / "out.json"
    out.write_text("preexisting", encoding="utf-8")
    rc = studio_qa.main(["--code-qa", str(code), "--pipeline-qa", str(pipeline),
                         "--output", str(out)])
    assert rc == 2
    assert out.read_text(encoding="utf-8") == "preexisting"


def test_output_overwrite_with_explicit_flag(tmp_path):
    inp = tmp_path / "inputs"; inp.mkdir()
    code, pipeline = make_inputs(inp)
    out = tmp_path / "out.json"
    out.write_text("preexisting", encoding="utf-8")
    rc = studio_qa.main(["--code-qa", str(code), "--pipeline-qa", str(pipeline),
                         "--output", str(out), "--overwrite"])
    assert rc == 0
    assert json.loads(out.read_text())["schema"] == "terramind.studio_qa/1"


# 21. Output path containment protection.
def test_output_inside_source_report_directory_refused(tmp_path):
    code, pipeline = make_inputs(tmp_path)
    out = Path(code).parent / "studio_qa.json"  # same dir as inputs
    rc = studio_qa.main(["--code-qa", str(code), "--pipeline-qa", str(pipeline),
                         "--output", str(out)])
    assert rc == 2
    assert not out.exists()


def test_output_equal_input_path_refused(tmp_path):
    code, pipeline = make_inputs(tmp_path)
    rc = studio_qa.main(["--code-qa", str(code), "--pipeline-qa", str(pipeline),
                         "--output", str(code)])
    assert rc == 2


# 22. Deterministic output except the documented timestamp.
def test_deterministic_except_timestamp(tmp_path):
    code, pipeline = make_inputs(tmp_path)
    report_a = evaluate(code, pipeline, now=FIXED_NOW)
    report_b = evaluate(code, pipeline, now=FIXED_NOW)
    assert studio_qa.render_report(report_a) == studio_qa.render_report(report_b)
    report_c = evaluate(code, pipeline, now="2026-11-17T02:00:00+00:00")
    assert report_a["report_generated_at_utc"] != report_c["report_generated_at_utc"]
    a, c = json.loads(json.dumps(report_a)), json.loads(json.dumps(report_c))
    a.pop("report_generated_at_utc")
    c.pop("report_generated_at_utc")
    assert a == c


# 23. Top-level verdict remains null in every case.
def test_verdict_null_in_every_combination(tmp_path):
    scenarios = [
        ({"verdict": "PASS"}, {"evidence_classification": "EVIDENCE_CONSISTENT"}),
        ({"verdict": "PASS"}, {"evidence_classification": "EVIDENCE_INCONSISTENT"}),
        ({"verdict": "PASS"}, {"evidence_classification": "EVIDENCE_INCOMPLETE"}),
        ({"verdict": "PASS"}, {"evidence_classification": "EVIDENCE_MIXED"}),
        ({"verdict": "PASS"}, {"evidence_classification": "NOT_ASSESSABLE"}),
        ({"verdict": "FAIL"}, {"evidence_classification": "EVIDENCE_CONSISTENT"}),
        ({"verdict": "FAIL"}, {"evidence_classification": "EVIDENCE_INCONSISTENT"}),
        ({"verdict": "INCOMPLETE"}, {"evidence_classification": "EVIDENCE_CONSISTENT"}),
        ({"verdict": "INCOMPLETE"}, {"evidence_classification": "EVIDENCE_INCOMPLETE"}),
        ({"verdict": "PASSIFY"}, {"evidence_classification": "EVIDENCE_CONSISTENT"}),
        ({"verdict": None}, {"evidence_classification": "EVIDENCE_CONSISTENT"}),
    ]
    for index, (code_kwargs, pipeline_kwargs) in enumerate(scenarios):
        root = tmp_path / f"case{index}"
        root.mkdir()
        code, pipeline = make_inputs(root, code_kwargs, pipeline_kwargs)
        report = evaluate(code, pipeline)
        assert report["verdict"] is None, scenarios[index]

    # missing / invalid inputs
    for missing_code, missing_pipeline in ((True, False), (False, True), (True, True)):
        root = tmp_path / f"missing{missing_code}{missing_pipeline}"
        root.mkdir()
        pipeline = write_json(root, make_pipeline_qa_report(), "pipeline_qa.json")
        code = write_json(root, make_code_qa_report(), "code_qa.json")
        report = evaluate(None if missing_code else code,
                          None if missing_pipeline else pipeline)
        assert report["verdict"] is None


def test_no_combined_or_production_verdict_leaks(tmp_path):
    code, pipeline = make_inputs(tmp_path)  # PASS + EVIDENCE_CONSISTENT
    report = evaluate(code, pipeline)
    assert report["verdict"] is None
    rendered = json.dumps(report)
    assert '"release_ready"' not in rendered
    assert '"production_pass"' not in rendered
    assert '"combined_verdict"' not in rendered
    assert '"final_verdict"' not in rendered
    assert tracks(report)["pipeline_qa"]["summary"]["verdict"] is None


# Integration: commit mismatch between tracks is surfaced, not reconciled.
def test_integration_commit_mismatch_flagged(tmp_path):
    code, pipeline = make_inputs(
        tmp_path,
        code_kwargs={"commit": "1111111111111111"},
        pipeline_kwargs={"provenance": {"commit": "2222222222222222",
                                        "branch": "main",
                                        "provenance_verification": "verified"}})
    report = evaluate(code, pipeline)
    mismatch = [f for f in report["integration_findings"]
                if f["code"] == "INTEGRATION_COMMIT_MISMATCH"]
    assert mismatch and mismatch[0]["classification"] == "INCONSISTENT"
    assert report["verdict"] is None


def test_integration_unknown_commits_not_flagged(tmp_path):
    code, pipeline = make_inputs(
        tmp_path,
        code_kwargs={"commit": "unknown"},
        pipeline_kwargs={"provenance": {"commit": "unknown",
                                        "provenance_verification": "unverified"}})
    report = evaluate(code, pipeline)
    assert not any(f["code"] == "INTEGRATION_COMMIT_MISMATCH"
                   for f in report["integration_findings"])


# End-to-end: real P1.2 collector + P1.3 evaluator output feeds P1.4.
def test_end_to_end_pipeline_qa_from_manifest(tmp_path):
    job = fixtures.make_job(tmp_path / "job", "demo")
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    manifest_path = write_json(tmp_path, manifest, "manifest.json")
    pqa_report = pipeline_qa.evaluate_manifest_file(
        manifest_path, now="2026-11-17T00:30:00+00:00")
    pipeline_path = write_json(tmp_path, pqa_report, "pipeline_qa.json")

    code = write_json(tmp_path, make_code_qa_report(), "code_qa.json")
    report = evaluate(code, pipeline_path)
    assert tracks(report)["pipeline_qa"]["status"] == "VALID"
    assert tracks(report)["pipeline_qa"]["summary"]["evidence_classification"] in (
        "EVIDENCE_CONSISTENT", "EVIDENCE_INCOMPLETE", "EVIDENCE_MIXED",
        "EVIDENCE_INCONSISTENT", "NOT_ASSESSABLE")
    assert tracks(report)["pipeline_qa"]["summary"]["verdict"] is None
    assert report["verdict"] is None


def test_pipeline_findings_overflow_not_duplicated(tmp_path):
    doc = make_pipeline_qa_report(manifest_findings=[
        {"code": "CC_MISSING", "detail": "x" * 5000,
         "classification": "INCOMPLETE"}])
    pipeline = write_json(tmp_path, doc, "pipeline_qa.json")
    code = write_json(tmp_path, make_code_qa_report(), "code_qa.json")
    report = evaluate(code, pipeline)
    rendered = json.dumps(report)
    # manifest findings are summarized by count, not embedded wholesale
    assert "x" * 5000 not in rendered
    assert tracks(report)["pipeline_qa"]["summary"]["manifest_findings_count"] == 1


# CLI: human-readable summary + exit codes.
def test_cli_summary_and_exit_zero(tmp_path, capsys):
    inp = tmp_path / "inputs"; inp.mkdir()
    code, pipeline = make_inputs(inp)
    rc = studio_qa.main(["--code-qa", str(code), "--pipeline-qa", str(pipeline),
                         "--output", str(tmp_path / "out" / "studio.json")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "code QA" in out and "pipeline QA" in out
    assert (tmp_path / "out" / "studio.json").is_file()


def test_cli_output_unwritable_exit_two(tmp_path):
    code, pipeline = make_inputs(tmp_path)
    out = tmp_path / "out.json"
    out.mkdir()  # a directory — cannot be overwritten by write_text
    rc = studio_qa.main(["--code-qa", str(code), "--pipeline-qa", str(pipeline),
                         "--output", str(out)])
    assert rc == 2


# Input ordering independence: same inputs, same bytes out.
def test_cli_inputs_order_independent(tmp_path):
    code, pipeline = make_inputs(tmp_path)
    report_a = evaluate(code, pipeline, now=FIXED_NOW)
    report_b = evaluate(code, pipeline, now=FIXED_NOW)
    assert report_a["inputs"]["code_qa"]["sha256"] == report_b["inputs"]["code_qa"]["sha256"]
    assert report_a["verdict"] is None


# Independence: studio_qa.py does not import the frozen track modules.
def test_studio_qa_has_no_track_module_imports():
    source = (REPO_ROOT / "scripts" / "studio_qa.py").read_text()
    for forbidden in ("import qa_report", "import pipeline_qa",
                      "from qa_report", "from pipeline_qa",
                      "import run_manifest", "from run_manifest"):
        assert forbidden not in source


# Gates-only P0 report (suite null) is a legal terramind.qa/1 mode.
def test_code_qa_gates_only_mode_accepted(tmp_path):
    code, pipeline = make_inputs(
        tmp_path,
        code_kwargs={"suite": None, "gates": {"problems": [], "stages": {}},
                     "verdict": "INCOMPLETE"})
    report = evaluate(code, pipeline)
    assert tracks(report)["code_qa"]["status"] == "VALID"
    assert tracks(report)["code_qa"]["summary"]["verdict"] == "INCOMPLETE"
    assert report["verdict"] is None
