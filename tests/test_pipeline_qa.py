"""P1.3 — Pipeline QA evidence evaluator tests.

Synthetic fixtures and temporary directories only. The production
pipeline is never executed; no LLM, TTS, FFmpeg, network or database
is touched. Manifests are produced by the P1.2 collector applied to
synthetic jobs, then selectively tampered for negative cases.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "pipeline_qa", REPO_ROOT / "scripts" / "pipeline_qa.py"
)
pipeline_qa = importlib.util.module_from_spec(SPEC)
sys.modules["pipeline_qa"] = pipeline_qa
SPEC.loader.exec_module(pipeline_qa)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_run_manifest as fixtures  # noqa: E402  (P1.2 fixture factory)

FIXED_NOW = "2026-11-17T01:00:00+00:00"


def make_manifest(tmp_path, mode="production", job_dir_name="job", **job_kwargs):
    tmp = tmp_path / job_dir_name
    job = fixtures.make_job(tmp, mode, **job_kwargs)
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp, now="2026-11-17T00:00:00+00:00")
    return job, manifest


def write_manifest(tmp_path, manifest, name="manifest.json"):
    path = tmp_path / name
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return path


def tampered(tmp_path, manifest, mutate):
    data = json.loads(json.dumps(manifest))
    mutate(data)
    return write_manifest(tmp_path, data)


def evaluate(path):
    return pipeline_qa.evaluate_manifest_file(path, now=FIXED_NOW)


# 1. Valid complete demo manifest.
def test_valid_demo_manifest(tmp_path):
    job, manifest = make_manifest(tmp_path, "demo")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    assert report["evidence_classification"] == "EVIDENCE_CONSISTENT"
    assert report["verdict"] is None
    assert report["collection_status"] == "complete"
    assert report["artifacts"]["required_findings"] == []
    assert report["run"]["mode_class"] == "demo"


# 2. Valid production manifest.
def test_valid_production_manifest(tmp_path):
    job, manifest = make_manifest(tmp_path, "production")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    assert report["evidence_classification"] == "EVIDENCE_CONSISTENT"
    assert report["verdict"] is None
    assert report["artifacts"]["required"] > 0
    cc15 = next(c for c in report["cross_checks"] if c["id"] == "CC15")
    assert cc15["classification"] == "OK"


# 3. Missing manifest.
def test_missing_manifest_cli_exit_2(tmp_path, capsys):
    code = pipeline_qa.main(["--manifest", str(tmp_path / "nope.json"),
                             "--output", str(tmp_path / "out.json")])
    assert code == 2
    assert "not found" in capsys.readouterr().err


def test_missing_manifest_api_raises(tmp_path):
    with pytest.raises(pipeline_qa.PipelineQAError):
        pipeline_qa.evaluate_manifest_file(tmp_path / "nope.json")


# 4. Malformed manifest JSON -> NOT_ASSESSABLE report, exit 0 (documented).
def test_malformed_manifest_json(tmp_path, capsys):
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    code = pipeline_qa.main(["--manifest", str(path),
                             "--output", str(tmp_path / "out.json")])
    assert code == 0
    out = json.loads((tmp_path / "out.json").read_text())
    assert out["evidence_classification"] == "NOT_ASSESSABLE"
    assert out["verdict"] is None
    assert out["errors"]


# 5. Unsupported schema -> NOT_ASSESSABLE.
def test_unsupported_schema(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = tampered(tmp_path, manifest,
                    lambda m: m.update({"schema": "terramind.runmanifest/2"}))
    report = evaluate(path)
    assert report["evidence_classification"] == "NOT_ASSESSABLE"
    assert report["verdict"] is None


def test_unsupported_manifest_version(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = tampered(tmp_path, manifest,
                    lambda m: m.update({"manifest_version": 2}))
    report = evaluate(path)
    assert report["evidence_classification"] == "NOT_ASSESSABLE"


# 6. Missing required top-level fields -> NOT_ASSESSABLE.
def test_missing_top_level_fields(tmp_path):
    job, manifest = make_manifest(tmp_path)

    def strip(m):
        for key in ("artifacts", "cross_checks"):
            m.pop(key, None)

    path = tampered(tmp_path, manifest, strip)
    report = evaluate(path)
    assert report["evidence_classification"] == "NOT_ASSESSABLE"
    assert any("artifacts" in e for e in report["errors"])


# 7. Missing required artifact -> EVIDENCE_INCOMPLETE, distinguishable.
def test_missing_required_artifact(tmp_path):
    job, manifest = make_manifest(tmp_path)
    (job / "03_fact_check.json").unlink()
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    ids = [f["artifact_id"] for f in report["artifacts"]["required_findings"]]
    assert "fact_check" in ids
    finding = next(f for f in report["artifacts"]["required_findings"]
                   if f["artifact_id"] == "fact_check")
    assert finding["classification"] == "INCOMPLETE"
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"
    assert report["verdict"] is None


# 8. Missing optional artifact is not a failure.
def test_missing_optional_artifact_is_not_a_failure(tmp_path):
    job, manifest = make_manifest(tmp_path, "production")
    (job / "audio" / "narration.mp3").unlink()
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    assert report["artifacts"]["required_findings"] == []
    assert report["evidence_classification"] == "EVIDENCE_CONSISTENT"


# 9. Zero-byte artifact finding.
def test_zero_byte_artifact_finding(tmp_path):
    job, manifest = make_manifest(tmp_path)
    (job / "01_idea.json").write_bytes(b"")
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    finding = next(f for f in report["artifacts"]["required_findings"]
                   if f["artifact_id"] == "idea")
    assert finding["status"] == "zero_byte"
    assert finding["classification"] == "INCOMPLETE"
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"


# 10. Malformed artifact evidence (JSON parse failure).
def test_malformed_artifact_evidence(tmp_path):
    job, manifest = make_manifest(tmp_path)
    (job / "02_research.json").write_text("{corrupt", encoding="utf-8")
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    finding = next(f for f in report["artifacts"]["required_findings"]
                   if f["artifact_id"] == "research")
    assert finding["status"] == "parse_error"
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"


# 11. INCONSISTENT cross-check (evidence exists but contradicts).
def test_inconsistent_cross_check(tmp_path):
    job, manifest = make_manifest(tmp_path)

    def mutate(m):
        hv = json.loads((job / "handoff_validation.json").read_text())
        hv["failed_count"] = 3
        (job / "handoff_validation.json").write_text(json.dumps(hv, indent=2))

    mutate(None)
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    cc4 = next(c for c in report["cross_checks"] if c["id"] == "CC4")
    assert cc4["classification"] == "INCONSISTENT"
    assert report["evidence_classification"] == "EVIDENCE_INCONSISTENT"
    assert report["verdict"] is None


# 12. INCOMPLETE cross-check (evidence absent).
def test_incomplete_cross_check(tmp_path):
    job, manifest = make_manifest(tmp_path)
    (job / "09_quality_report.json").unlink()
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    cc1 = next(c for c in report["cross_checks"] if c["id"] == "CC1")
    assert cc1["classification"] == "INCOMPLETE"
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"


# 13. Informational cross-check does not cause failure.
def test_informational_cross_check_is_not_a_failure(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    informational = [c for c in report["cross_checks"]
                     if c["classification"] == "INFORMATIONAL"]
    assert informational, "expected at least CC12 to be informational"
    assert report["evidence_classification"] == "EVIDENCE_CONSISTENT"


# 14. Skipped cross-check does not cause failure.
def test_skipped_cross_check_is_not_a_failure(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    skipped = {c["id"] for c in report["cross_checks"]
               if c["classification"] == "SKIPPED"}
    assert {"CC5", "CC9"} <= skipped
    assert report["evidence_classification"] == "EVIDENCE_CONSISTENT"


# 15. QC BLOCKED surfaces as a release-blocking finding, never as PASS.
def test_qc_blocked_release_blocking(tmp_path):
    job, manifest = make_manifest(tmp_path, "production", qc_status="BLOCKED")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    codes = [f["code"] for f in report["release_blocking_findings"]]
    assert "QC_BLOCKED" in codes
    # Evidence is internally consistent (blocked everywhere); the run is
    # release-blocked, which is a separate axis from verdicts.
    assert report["evidence_classification"] == "EVIDENCE_CONSISTENT"
    assert report["verdict"] is None


def test_qc_blocked_demo_also_release_blocking(tmp_path):
    job, manifest = make_manifest(tmp_path, "demo", qc_status="BLOCKED")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    assert any(f["code"] == "QC_BLOCKED"
               for f in report["release_blocking_findings"])
    cc1 = next(c for c in report["cross_checks"] if c["id"] == "CC1")
    assert cc1["classification"] == "OK"  # demo mode-aware rule holds


# 16. Unknown mode handled conservatively.
def test_unknown_mode_is_conservative(tmp_path):
    job, manifest = make_manifest(tmp_path)

    def mutate(m):
        m["run"]["mode"] = None
        m["run"]["mode_class"] = "unknown"

    path = tampered(tmp_path, manifest, mutate)
    report = evaluate(path)
    assert report["aggregation"]["mode_unknown"] is True
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"
    assert report["verdict"] is None


# 17. Unknown provenance is reported honestly, not fabricated.
def test_unknown_provenance_reported_honestly(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    provenance = report["provenance"]
    assert provenance["commit"] == "unknown"
    assert provenance["branch"] == "unknown"
    assert provenance["worktree_dirty"] is None
    assert provenance["provenance_verification"] == "unverified"
    assert any(f["code"] == "PROVENANCE_UNVERIFIED"
               for f in report["informational_findings"])
    # unverified provenance alone does not fail the evidence assessment
    assert report["evidence_classification"] == "EVIDENCE_CONSISTENT"


def test_invalid_provenance_enum_is_incomplete(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = tampered(tmp_path, manifest,
                    lambda m: m["source"].update(
                        {"provenance_verification": "maybe"}))
    report = evaluate(path)
    assert any(f["code"] == "PROVENANCE_INVALID"
               for f in report["manifest_findings"])
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"


# 18. Partial collection is never fully assessed.
def test_partial_collection(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = tampered(tmp_path, manifest,
                    lambda m: m["summary"].update(
                        {"collection_status": "partial"}))
    report = evaluate(path)
    assert report["collection_status"] == "partial"
    assert report["aggregation"]["collection_partial"] is True
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"


# 19. Collection errors are surfaced and block a clean assessment.
def test_collection_errors_surface(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = tampered(tmp_path, manifest,
                    lambda m: m.update({"errors": ["idea: unreadable: denied"]}))
    report = evaluate(path)
    assert report["errors"][0] == "idea: unreadable: denied"
    assert report["aggregation"]["collection_partial"] is True
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"


# 20. Both terminal markers present -> conflict, never consistent.
def test_both_terminal_markers_present(tmp_path):
    job, manifest = make_manifest(tmp_path)
    handoff = json.loads((job / "handoff_validation.json").read_text())
    error = {"job_id": fixtures.JOB_ID, "episode_id": "EP-1", "status": "FAILED",
             "error": "boom", "error_type": "RuntimeError",
             "handoff_validation": {
                 "reports": handoff["reports"],
                 "warning_count": 0, "blocked_count": 0, "failed_count": 0,
                 "revision_attempt_count": 0, "execution_attempt_count": 12},
             "duration_seconds": 1.0, "processing_duration_seconds": 1.0,
             "job_directory": str(job), "log_file": "logs/x.log"}
    (job / "error.json").write_text(json.dumps(error, indent=2), encoding="utf-8")
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    assert report["aggregation"]["terminal_state"] == "conflict"
    assert report["evidence_classification"] != "EVIDENCE_CONSISTENT"
    assert any(f["code"] == "TERMINAL_MARKER_CONFLICT"
               for f in report["release_blocking_findings"])
    cc7 = next(c for c in report["cross_checks"] if c["id"] == "CC7")
    assert cc7["classification"] == "INCONSISTENT"


# 21. Neither terminal marker present -> incomplete.
def test_neither_terminal_marker_present(tmp_path):
    job, manifest = make_manifest(tmp_path)
    (job / "package_index.json").unlink()
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    assert report["aggregation"]["terminal_state"] == "unknown"
    cc7 = next(c for c in report["cross_checks"] if c["id"] == "CC7")
    assert cc7["classification"] == "INCOMPLETE"
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"


# 22. Stable finding ordering.
def test_stable_finding_ordering(tmp_path):
    job, manifest = make_manifest(tmp_path)
    first = evaluate(write_manifest(tmp_path, manifest, "m1.json"))
    second = evaluate(write_manifest(tmp_path, manifest, "m2.json"))
    assert [f["id"] for f in first["cross_checks"]] == \
           [f["id"] for f in second["cross_checks"]]
    assert [f["artifact_id"] for f in first["artifacts"]["required_findings"]] == \
           sorted(f["artifact_id"] for f in first["artifacts"]["required_findings"])
    codes = [f["code"] for f in first["informational_findings"]]
    assert codes == sorted(codes)


# 23. Deterministic repeated evaluation (timestamp isolated).
def test_deterministic_repeated_evaluation(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    first = evaluate(path)
    second = evaluate(path)
    assert (pipeline_qa.render_report(first)
            == pipeline_qa.render_report(second))
    other = pipeline_qa.evaluate_manifest_file(path, now="2026-11-17T02:00:00+00:00")
    assert other["report_generated_at_utc"] != first["report_generated_at_utc"]
    rest_first = dict(first, report_generated_at_utc=None)
    rest_other = dict(other, report_generated_at_utc=None)
    assert rest_first == rest_other


# 24. Existing output is not overwritten by default.
def test_existing_output_not_overwritten(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    out = tmp_path / "qa" / "report.json"
    out.parent.mkdir(parents=True)
    out.write_text('{"existing": true}\n', encoding="utf-8")
    report = evaluate(path)
    with pytest.raises(pipeline_qa.PipelineQAError):
        pipeline_qa.write_report(report, out, job)
    pipeline_qa.write_report(report, out, job, overwrite=True)
    assert json.loads(out.read_text())["schema"] == "terramind.pipeline_qa/1"


def test_existing_output_cli_exit_2(tmp_path, capsys):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    out = tmp_path / "report.json"
    out.write_text("{}", encoding="utf-8")
    code = pipeline_qa.main(["--manifest", str(path), "--output", str(out)])
    assert code == 2
    assert "refusing" in capsys.readouterr().err


# 25. Output path safety (inside job dir / over input manifest).
def test_output_inside_job_directory_refused(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    with pytest.raises(pipeline_qa.PipelineQAError):
        pipeline_qa.write_report(report, job / "pipeline_qa.json", job)


def test_output_over_input_manifest_refused(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    with pytest.raises(pipeline_qa.PipelineQAError):
        pipeline_qa.write_report(report, path, job, overwrite=True)


# 26. Input manifest remains unchanged.
def test_input_manifest_is_read_only(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    before = path.read_bytes()
    evaluate(path)
    assert path.read_bytes() == before


# 27. P0 qa_report semantics remain unchanged.
def test_p0_qa_report_semantics_unchanged():
    spec = importlib.util.spec_from_file_location(
        "qa_report", REPO_ROOT / "scripts" / "qa_report.py")
    qa_report = importlib.util.module_from_spec(spec)
    sys.modules["qa_report"] = qa_report
    spec.loader.exec_module(qa_report)
    assert qa_report.SCHEMA == "terramind.qa/1"
    assert qa_report.verdict(
        {"passed": 3, "failed": 0, "skipped": 0,
         "duration_seconds": 1.0}, None) == "PASS"


# 28. verdict is null under every condition.
def test_verdict_null_under_all_conditions(tmp_path):
    job, manifest = make_manifest(tmp_path)
    good = evaluate(write_manifest(tmp_path, manifest, "good.json"))
    bad_schema = evaluate(write_manifest(
        tmp_path, dict(manifest, schema="nope"), "bad.json"))
    qc_blocked = evaluate(write_manifest(
        tmp_path,
        fixtures.run_manifest.collect_manifest(
            fixtures.make_job(tmp_path / "qc", "production",
                              qc_status="BLOCKED"),
            repo_root=tmp_path / "qc",
            now="2026-11-17T00:00:00+00:00"),
        "qc.json"))
    mixed = evaluate(write_manifest(
        tmp_path,
        json.loads(json.dumps(manifest)), "mixed.json"))
    for report in (good, bad_schema, qc_blocked, mixed):
        assert report["verdict"] is None


# --- additional edge-case tests ---

def test_manifest_sha256_identity(tmp_path):
    import hashlib
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    assert report["input_manifest"]["sha256"] == \
        hashlib.sha256(path.read_bytes()).hexdigest()


def test_duplicate_cc_ids_flagged(tmp_path):
    job, manifest = make_manifest(tmp_path)

    def mutate(m):
        m["cross_checks"].append(dict(m["cross_checks"][0]))

    path = tampered(tmp_path, manifest, mutate)
    report = evaluate(path)
    assert any(f["code"] == "CC_ID_DUPLICATE"
               for f in report["manifest_findings"])
    assert report["evidence_classification"] == "EVIDENCE_INCOMPLETE"


def test_missing_cc_ids_flagged(tmp_path):
    job, manifest = make_manifest(tmp_path)

    def mutate(m):
        m["cross_checks"] = [c for c in m["cross_checks"]
                             if c["id"] != "CC7"]

    path = tampered(tmp_path, manifest, mutate)
    report = evaluate(path)
    assert any(f["code"] == "CC_MISSING" and "CC7" in f["detail"]
               for f in report["manifest_findings"])


def test_terminal_state_contradiction_flagged(tmp_path):
    job, manifest = make_manifest(tmp_path)

    def mutate(m):
        m["completion"]["terminal_state"] = "complete"
        m["completion"]["error_json_present"] = True

    path = tampered(tmp_path, manifest, mutate)
    report = evaluate(path)
    assert any(f["code"] == "TERMINAL_STATE_CONTRADICTION"
               for f in report["manifest_findings"])


def test_video_rendered_false_is_informational_not_failure(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    codes = [f["code"] for f in report["informational_findings"]]
    assert "PRODUCTION_LIMITATION_NO_VIDEO" in codes
    assert "PRODUCTION_LIMITATION_NO_UPLOAD" in codes
    assert report["evidence_classification"] == "EVIDENCE_CONSISTENT"


def test_cli_roundtrip_exit_0(tmp_path, capsys):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    out = tmp_path / "qa" / "report.json"
    code = pipeline_qa.main(["--manifest", str(path), "--output", str(out)])
    assert code == 0
    stdout = capsys.readouterr().out
    assert "report written to" in stdout
    assert "evidence classification: EVIDENCE_CONSISTENT" in stdout
    written = json.loads(out.read_text())
    assert written["schema"] == "terramind.pipeline_qa/1"


def test_schema_and_note_present_in_every_report(tmp_path):
    job, manifest = make_manifest(tmp_path)
    path = write_manifest(tmp_path, manifest)
    report = evaluate(path)
    assert report["schema"] == "terramind.pipeline_qa/1"
    assert "NOT a P0 verdict" in report["verdict_note"]
    assert report["report_version"] == 1


# --- Regression: malformed nested structures never crash the evaluator ---

def _base_manifest(tmp_path, mode="production"):
    job, manifest = make_manifest(tmp_path, mode)
    return job, manifest


def _assert_safe_report(report):
    assert report["schema"] == "terramind.pipeline_qa/1"
    assert report["verdict"] is None
    assert report["evidence_classification"] in ("EVIDENCE_INCOMPLETE",
                                                 "EVIDENCE_MIXED")
    assert report["manifest_findings"], "expected clear manifest findings"
    assert isinstance(report["errors"], list)
    assert isinstance(report["cross_checks"], list)
    assert isinstance(report["artifacts"]["required_findings"], list)


def test_run_null(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"run": None}))
    _assert_safe_report(evaluate(path))


def test_run_list(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"run": []}))
    _assert_safe_report(evaluate(path))


def test_run_string(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"run": "demo"}))
    _assert_safe_report(evaluate(path))


def test_source_null(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"source": None}))
    _assert_safe_report(evaluate(path))


def test_source_list(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"source": [1, 2]}))
    _assert_safe_report(evaluate(path))


def test_artifacts_null(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"artifacts": None}))
    _assert_safe_report(evaluate(path))


def test_artifacts_object(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"artifacts": {}}))
    _assert_safe_report(evaluate(path))


def test_completion_null(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"completion": None}))
    _assert_safe_report(evaluate(path))


def test_completion_list(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"completion": []}))
    _assert_safe_report(evaluate(path))


def test_summary_null(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"summary": None}))
    _assert_safe_report(evaluate(path))


def test_summary_list_and_bad_counts(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"summary": []}))
    _assert_safe_report(evaluate(path))
    path = tampered(tmp_path, manifest,
                    lambda m: m["summary"].update({"counts": "nope"}))
    _assert_safe_report(evaluate(path))


def test_errors_null(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"errors": None}))
    report = evaluate(path)
    assert report["verdict"] is None
    assert any(f["code"] == "ERRORS_NOT_LIST" for f in report["manifest_findings"])
    assert report["evidence_classification"] in ("EVIDENCE_INCOMPLETE",
                                                 "EVIDENCE_MIXED")


def test_errors_string(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"errors": "invalid"}))
    report = evaluate(path)
    assert report["verdict"] is None
    assert any("invalid" in e for e in report["errors"])


def test_warnings_null(tmp_path):
    job, manifest = _base_manifest(tmp_path)
    path = tampered(tmp_path, manifest, lambda m: m.update({"warnings": None}))
    report = evaluate(path)
    assert report["warnings"] == [] or isinstance(report["warnings"], list)
    assert report["verdict"] is None


def test_malformed_entries_inside_artifacts(tmp_path):
    job, manifest = _base_manifest(tmp_path)

    def mutate(m):
        m["artifacts"] = [
            1,
            "nope",
            {"artifact_id": 5, "status": ["x"], "required": "yes",
             "present": "absolutely", "size_bytes": "8", "sha256": 123},
            {"artifact_id": "idea", "status": {"weird": True}, "required": True,
             "present": True, "relative_path": "01_idea.json"},
        ]

    path = tampered(tmp_path, manifest, mutate)
    report = evaluate(path)
    assert report["verdict"] is None
    assert report["manifest_findings"], "expected findings for malformed entries"
    assert report["evidence_classification"] in ("EVIDENCE_INCOMPLETE",
                                                 "EVIDENCE_MIXED")


def test_malformed_entries_inside_cross_checks(tmp_path):
    job, manifest = _base_manifest(tmp_path)

    def mutate(m):
        m["cross_checks"] = [
            None,
            "nope",
            {"id": 99, "result": "bogus"},
            {"id": "CC4", "result": ["unhashable"]},
            {"id": "CC4", "result": "inconsistent"},
            {"id": "CC4", "result": "inconsistent"},  # duplicate
        ]

    path = tampered(tmp_path, manifest, mutate)
    report = evaluate(path)
    assert report["verdict"] is None
    codes = [f["code"] for f in report["manifest_findings"]]
    assert "CC_ID_DUPLICATE" in codes
    assert any(f["id"] == "CC4" for f in report["cross_checks"])
    assert report["evidence_classification"] in ("EVIDENCE_INCOMPLETE",
                                                 "EVIDENCE_MIXED",
                                                 "EVIDENCE_INCONSISTENT")


def test_malformed_required_artifact_status_surfaces(tmp_path):
    job, manifest = _base_manifest(tmp_path)

    def mutate(m):
        for entry in m["artifacts"]:
            if entry["artifact_id"] == "idea":
                entry["status"] = ["not-a-string"]

    path = tampered(tmp_path, manifest, mutate)
    report = evaluate(path)
    assert report["verdict"] is None
    assert any(f["artifact_id"] == "idea"
               for f in report["artifacts"]["required_findings"])


def test_qc_blocked_preserved_with_nested_malformation(tmp_path):
    job = fixtures.make_job(tmp_path / "job2", "production",
                            qc_status="BLOCKED")
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job2",
        now="2026-11-17T00:00:00+00:00")

    def mutate(m):
        m["run"] = None

    path = tampered(tmp_path, manifest, mutate)
    report = evaluate(path)
    assert report["verdict"] is None
    assert any(f["code"] == "QC_BLOCKED"
               for f in report["release_blocking_findings"])
    assert report["evidence_classification"] in ("EVIDENCE_INCOMPLETE",
                                                 "EVIDENCE_MIXED")


def test_terminal_contradiction_with_null_completion_still_reports(tmp_path):
    job, manifest = _base_manifest(tmp_path)

    def mutate(m):
        m["completion"] = None

    path = tampered(tmp_path, manifest, mutate)
    report = evaluate(path)
    assert report["verdict"] is None
    assert any(f["code"] == "COMPLETION_NOT_OBJECT"
               for f in report["manifest_findings"])
