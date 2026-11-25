"""P1.5 — Final verdict mapping tests.

Synthetic fixtures and temporary directories only. No production
pipeline is executed; no LLM, TTS, FFmpeg, network or database is
touched. Envelopes are hand-built terramind.studio_qa/1 documents plus
one full end-to-end case exercising P1.2 -> P1.3 -> P1.4 -> P1.5 on a
synthetic job.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

studio_qa = load("studio_qa_p15", "scripts/studio_qa.py")
pipeline_qa = load("pipeline_qa_p15", "scripts/pipeline_qa.py")
final_qa = load("final_qa_p15", "scripts/final_qa.py")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_run_manifest as fixtures  # noqa: E402  (P1.2 fixture factory)

FIXED_NOW = "2026-11-17T01:00:00+00:00"


def make_code_qa_summary(**overrides):
    summary = {
        "schema": "terramind.qa/1",
        "run_id": "qa_20261117T000000Z_abc123",
        "generated_at_utc": "2026-11-17T00:40:00+00:00",
        "branch": "main",
        "commit": "abc123def456",
        "python": "CPython 3.11.2",
        "verdict": "PASS",
        "verdict_raw": "PASS",
        "suite": {"passed": 612, "failed": 0, "skipped": 0,
                  "duration_seconds": 2.1},
        "gates_present": False,
        "diagnosis_present": False,
        "notes": ["synthetic fixture"],
    }
    summary.update(overrides)
    return summary


def make_pipeline_qa_summary(**overrides):
    summary = {
        "schema": "terramind.pipeline_qa/1",
        "report_generated_at_utc": "2026-11-17T00:30:00+00:00",
        "run": {"job_id": "synthetic_job", "mode": "production",
                "mode_class": "production",
                "job_directory": "/tmp/synthetic/job"},
        "collection_status": "complete",
        "artifacts": {"total": 25, "required": 18,
                      "required_findings_count": 0, "counts": {}},
        "evidence_classification": "EVIDENCE_CONSISTENT",
        "evidence_classification_raw": "EVIDENCE_CONSISTENT",
        "verdict": None,
        "verdict_raw": None,
        "release_blocking_findings": [],
        "release_blocking_codes": [],
        "informational_findings": [
            {"code": "PROVENANCE_UNVERIFIED",
             "classification": "INFORMATIONAL",
             "detail": "provenance could not be verified"}],
        "informational_codes": ["PROVENANCE_UNVERIFIED"],
        "manifest_findings_count": 0,
        "cross_checks_count": 16,
        "provenance": {
            "commit": "abc123def456",
            "branch": "main",
            "provenance_verification": "verified",
            "provenance_source": "artifact",
        },
        "warnings": [],
        "errors": [],
    }
    summary.update(overrides)
    return summary


_UNSET = object()


def make_envelope(code_status="VALID", pipeline_status="VALID",
                  code_summary=_UNSET, pipeline_summary=_UNSET,
                  input_validation_findings=None,
                  integration_findings=None,
                  **overrides):
    code_sum = (make_code_qa_summary() if code_summary is _UNSET
                else code_summary)
    pipe_sum = (make_pipeline_qa_summary() if pipeline_summary is _UNSET
                else pipeline_summary)
    envelope = {
        "schema": "terramind.studio_qa/1",
        "report_version": 1,
        "generator": {"name": "scripts/studio_qa.py", "version": "1.0.0"},
        "report_generated_at_utc": "2026-11-17T00:50:00+00:00",
        "inputs": {
            "code_qa": {"provided": True, "path": "/tmp/x/code_qa.json",
                        "sha256": "a" * 64, "size_bytes": 100},
            "pipeline_qa": {"provided": True, "path": "/tmp/x/pipeline_qa.json",
                            "sha256": "b" * 64, "size_bytes": 100},
        },
        "tracks": {
            "code_qa": {"status": code_status, "summary": code_sum},
            "pipeline_qa": {"status": pipeline_status, "summary": pipe_sum},
        },
        "input_validation_findings": input_validation_findings or [],
        "integration_findings": integration_findings or [],
        "warnings": [],
        "errors": [],
        "verdict": None,
        "verdict_note": "synthetic envelope",
    }
    envelope.update(overrides)
    return envelope


def write_json(tmp_path, obj, name="studio_qa.json"):
    path = tmp_path / name
    if isinstance(obj, str):
        path.write_text(obj, encoding="utf-8")
    else:
        path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
    return path


def evaluate(envelope, tmp_path, name="studio_qa.json"):
    path = write_json(tmp_path, envelope, name)
    return final_qa.evaluate_file(path, now=FIXED_NOW)


def verdict_of(report):
    return report["verdict"]


# 1. Code PASS + consistent pipeline + verified provenance + QC clean -> PASS.
def test_pass_case(tmp_path):
    report = evaluate(make_envelope(), tmp_path)
    assert report["verdict"] == "PASS"
    assert report["blocking_reasons"] == []
    assert report["incomplete_reasons"] == []
    assert report["qc_gate"]["status"] == "NOT_BLOCKED"
    assert report["provenance"]["verification"] == "verified"


# 2. Code FAIL + consistent pipeline -> FAIL.
def test_code_fail(tmp_path):
    env = make_envelope(code_summary=make_code_qa_summary(verdict="FAIL",
                                                          verdict_raw="FAIL"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "FAIL"
    assert any(r["code"] == "FAIL_CODE_QA" for r in report["blocking_reasons"])
    assert report["code_qa"]["verdict"] == "FAIL"


# 3. Code PASS + blocking pipeline inconsistency -> FAIL.
def test_pipeline_inconsistent_blocks(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        evidence_classification="EVIDENCE_INCONSISTENT",
        evidence_classification_raw="EVIDENCE_INCONSISTENT"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "FAIL"
    assert any(r["code"] == "FAIL_PIPELINE_CONTRADICTORY_EVIDENCE"
               for r in report["blocking_reasons"])


def test_pipeline_mixed_blocks(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        evidence_classification="EVIDENCE_MIXED",
        evidence_classification_raw="EVIDENCE_MIXED"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "FAIL"


# 4. Code PASS + pipeline incomplete evidence -> INCOMPLETE.
def test_pipeline_incomplete_evidence(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        evidence_classification="EVIDENCE_INCOMPLETE",
        evidence_classification_raw="EVIDENCE_INCOMPLETE"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"
    assert any(r["code"] == "INCOMPLETE_PIPELINE_QA_EVIDENCE"
               for r in report["incomplete_reasons"])


# 5. Code INCOMPLETE + pipeline consistent -> INCOMPLETE.
def test_code_incomplete(tmp_path):
    env = make_envelope(code_summary=make_code_qa_summary(
        verdict="INCOMPLETE", verdict_raw="INCOMPLETE"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"
    assert any(r["code"] == "INCOMPLETE_CODE_QA_VERDICT"
               for r in report["incomplete_reasons"])


# 6. Both tracks failing -> FAIL with both findings preserved.
def test_both_tracks_failing(tmp_path):
    env = make_envelope(
        code_summary=make_code_qa_summary(verdict="FAIL", verdict_raw="FAIL"),
        pipeline_summary=make_pipeline_qa_summary(
            evidence_classification="EVIDENCE_INCONSISTENT",
            evidence_classification_raw="EVIDENCE_INCONSISTENT",
            release_blocking_findings=[
                {"code": "QC_BLOCKED", "classification": "INFORMATIONAL",
                 "detail": "qc gate BLOCKED"}],
            release_blocking_codes=["QC_BLOCKED"]))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "FAIL"
    codes = {r["code"] for r in report["blocking_reasons"]}
    assert codes == {"FAIL_CODE_QA", "FAIL_RELEASE_BLOCKING",
                     "FAIL_PIPELINE_CONTRADICTORY_EVIDENCE"}
    assert report["code_qa"]["verdict"] == "FAIL"
    assert report["pipeline_qa"]["release_blocking_codes"] == ["QC_BLOCKED"]


# 7. QC BLOCKED -> FAIL.
def test_qc_blocked(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        release_blocking_findings=[
            {"code": "QC_BLOCKED", "classification": "INFORMATIONAL",
             "detail": "qc gate BLOCKED; publication refused"}],
        release_blocking_codes=["QC_BLOCKED"]))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "FAIL"
    assert report["qc_gate"]["status"] == "BLOCKED"


# 8. Missing Studio QA input -> INCOMPLETE, never PASS.
def test_missing_input(tmp_path):
    report = final_qa.evaluate_file(tmp_path / "absent.json", now=FIXED_NOW)
    assert report["verdict"] == "INCOMPLETE"
    assert report["input"]["validation_status"] == "MISSING"


# 9. Invalid JSON -> no PASS.
def test_invalid_json(tmp_path):
    path = write_json(tmp_path, "{ not json")
    report = final_qa.evaluate_file(path, now=FIXED_NOW)
    assert report["verdict"] == "INCOMPLETE"
    assert report["input"]["validation_status"] == "INVALID"


# 10. Wrong schema -> no PASS.
def test_wrong_schema(tmp_path):
    env = make_envelope(schema="terramind.studio_qa/2")
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"
    assert any(r["code"] == "STUDIO_QA_SCHEMA_MISMATCH"
               for r in report["incomplete_reasons"])


def test_wrong_report_version(tmp_path):
    env = make_envelope(report_version=2)
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


# 11. Missing required fields -> no PASS.
def test_missing_required_fields(tmp_path):
    env = make_envelope()
    del env["tracks"]["code_qa"]["summary"]["verdict"]
    del env["tracks"]["pipeline_qa"]["summary"]["evidence_classification"]
    report = evaluate(env, tmp_path)
    assert report["verdict"] != "PASS"
    assert report["verdict"] == "INCOMPLETE"


# 12. Malformed nested structures -> no crash, no PASS.
def test_malformed_nested(tmp_path):
    env = make_envelope(
        code_summary={"verdict": "PASS", "suite": ["nope"],
                      "run_id": 42, "gates_present": "yes"},
        pipeline_summary={"evidence_classification": ["x"],
                          "collection_status": {"weird": True},
                          "release_blocking_findings": "nope",
                          "provenance": "gone"})
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"
    assert report["blocking_reasons"] == []


def test_tracks_missing_in_envelope(tmp_path):
    env = make_envelope()
    del env["tracks"]
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


def test_track_status_unknown(tmp_path):
    env = make_envelope(code_status="DEFINITELY_FINE")
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


# 13. Unknown code verdict -> no PASS.
def test_unknown_code_verdict(tmp_path):
    env = make_envelope(code_summary=make_code_qa_summary(
        verdict="PASSIFY", verdict_raw="PASSIFY"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"
    assert any(r["code"] == "INCOMPLETE_CODE_QA_VERDICT_UNKNOWN"
               for r in report["incomplete_reasons"])


# 14. Unknown pipeline classification -> no PASS.
def test_unknown_pipeline_classification(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        evidence_classification="EVIDENCE_MAYBE",
        evidence_classification_raw="EVIDENCE_MAYBE"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


# 15. TRACKS_DISAGREE is informational, never blocks PASS evaluation by itself,
#     and by policy cannot coexist with a full PASS precondition set.
def test_tracks_disagree_informational_policy(tmp_path):
    env = make_envelope(
        integration_findings=[
            {"code": "TRACKS_DISAGREE", "classification": "INFORMATIONAL",
             "detail": "tracks do not corroborate"}])
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "PASS"  # both tracks still corroborate here
    assert any(o["code"] == "TRACKS_DISAGREE"
               for o in report["informational_observations"])


def test_tracks_disagree_with_uncorroborating_pipeline_is_not_pass(tmp_path):
    env = make_envelope(
        pipeline_summary=make_pipeline_qa_summary(
            evidence_classification="EVIDENCE_INCOMPLETE",
            evidence_classification_raw="EVIDENCE_INCOMPLETE"),
        integration_findings=[
            {"code": "TRACKS_DISAGREE", "classification": "INFORMATIONAL",
             "detail": "code PASS vs pipeline INCOMPLETE"}])
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


# 16. Unverified provenance -> INCOMPLETE (documented release policy).
def test_unverified_provenance_incomplete(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        provenance={"commit": "abc123def456", "branch": "main",
                    "provenance_verification": "unverified",
                    "provenance_source": "artifact"}))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"
    assert any(r["code"] == "INCOMPLETE_PROVENANCE_NOT_VERIFIED"
               for r in report["incomplete_reasons"])
    assert report["provenance"]["verification"] == "unverified"


def test_unknown_provenance_incomplete(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        provenance={"commit": "abc123def456", "branch": "main",
                    "provenance_verification": "unknown",
                    "provenance_source": "artifact"}))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


# 17. Informational findings do not become blocking failures.
def test_informational_findings_non_blocking(tmp_path):
    env = make_envelope(
        pipeline_summary=make_pipeline_qa_summary(informational_findings=[
            {"code": "PROVENANCE_UNVERIFIED", "classification": "INFORMATIONAL",
             "detail": "x"},
            {"code": "PRODUCTION_LIMITATION_NO_VIDEO",
             "classification": "INFORMATIONAL", "detail": "x"},
        ]),
        integration_findings=[
            {"code": "TRACKS_DISAGREE", "classification": "INFORMATIONAL",
             "detail": "x"}])
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "PASS"
    assert report["blocking_reasons"] == []


# 18. Original source findings remain preserved.
def test_source_findings_preserved(tmp_path):
    studio_findings = [
        {"track": "code_qa", "code": "CODE_QA_VERDICT_UNKNOWN",
         "field": "verdict", "detail": "verdict 'X' is not one of ...",
         "classification": "INCOMPLETE"}]
    integration = [
        {"code": "INTEGRATION_COMMIT_MISMATCH",
         "classification": "INCONSISTENT",
         "detail": "code commit aaaa vs pipeline bbbb"}]
    env = make_envelope(input_validation_findings=studio_findings,
                        integration_findings=integration)
    report = evaluate(env, tmp_path)
    assert report["studio_qa_findings"]["input_validation_findings"] == studio_findings
    assert report["studio_qa_findings"]["integration_findings"] == integration
    assert any(r["code"] == "INCOMPLETE_COMMIT_MISMATCH"
               for r in report["incomplete_reasons"])


# 19. Input files remain byte-identical.
def test_input_byte_identical(tmp_path):
    inp = tmp_path / "inputs"; inp.mkdir()
    env = make_envelope()
    path = write_json(inp, env)
    before = path.read_bytes()
    code = final_qa.main(["--studio-qa", str(path),
                          "--output", str(tmp_path / "out.json")])
    assert code == 0
    assert path.read_bytes() == before


# 20. Output overwrite protection.
def test_overwrite_protection(tmp_path):
    inp = tmp_path / "inputs"; inp.mkdir()
    env = make_envelope()
    path = write_json(inp, env)
    out = tmp_path / "out.json"
    out.write_text("preexisting", encoding="utf-8")
    rc = final_qa.main(["--studio-qa", str(path), "--output", str(out)])
    assert rc == 2
    assert out.read_text() == "preexisting"
    rc = final_qa.main(["--studio-qa", str(path), "--output", str(out),
                        "--overwrite"])
    assert rc == 0


# 21. Output/input collision protection.
def test_output_input_collision(tmp_path):
    env = make_envelope()
    path = write_json(tmp_path, env)
    rc = final_qa.main(["--studio-qa", str(path), "--output", str(path)])
    assert rc == 2


# 22. Path containment protection (output inside the input directory).
def test_output_inside_input_directory_refused(tmp_path):
    env = make_envelope()
    path = write_json(tmp_path, env)
    out = tmp_path / "nested" / "final.json"
    rc = final_qa.main(["--studio-qa", str(path), "--output", str(out)])
    assert rc == 2
    assert not out.exists()


# 23. Deterministic except the documented timestamp.
def test_deterministic_except_timestamp(tmp_path):
    path = write_json(tmp_path, make_envelope())
    first = final_qa.evaluate_file(path, now=FIXED_NOW)
    second = final_qa.evaluate_file(path, now=FIXED_NOW)
    assert final_qa.render_report(first) == final_qa.render_report(second)
    third = final_qa.evaluate_file(path, now="2026-11-17T02:00:00+00:00")
    assert first["evaluation_generated_at_utc"] != third["evaluation_generated_at_utc"]
    for key in ("evaluation_generated_at_utc",):
        third.pop(key)
        first.pop(key)
    assert first == third


# 24. Full end-to-end: P1.2 -> P1.3 -> P1.4 -> P1.5 on a synthetic job.
def test_end_to_end_p12_p13_p14_p15(tmp_path):
    job = fixtures.make_job(tmp_path / "job", "demo")
    manifest = fixtures.run_manifest.collect_manifest(
        job, repo_root=tmp_path / "job", now="2026-11-17T00:00:00+00:00")
    manifest_path = write_json(tmp_path, manifest, "manifest.json")

    pipe_report = pipeline_qa.evaluate_manifest_file(
        manifest_path, now="2026-11-17T00:30:00+00:00")
    pipeline_path = write_json(tmp_path, pipe_report, "pipeline_qa.json")

    code_doc = {
        "schema": "terramind.qa/1", "run_id": "qa_e2e",
        "generated_at_utc": "2026-11-17T00:40:00+00:00",
        "branch": "arena/p1-final-verdict-mapping", "commit": "abc123def456",
        "python": "CPython 3.11.2",
        "suite": {"passed": 612, "failed": 0, "skipped": 0,
                  "duration_seconds": 2.1},
        "gates": None, "diagnosis": None,
        "repair": {"status": "none", "attempts": 0}, "artifacts": None,
        "verdict": "PASS", "notes": [],
    }
    code_path = write_json(tmp_path, code_doc, "code_qa.json")

    studio = studio_qa.evaluate(code_path, pipeline_path,
                                now="2026-11-17T00:50:00+00:00")
    studio_path = write_json(tmp_path, studio, "studio_qa.json")

    report = final_qa.evaluate_file(studio_path, now=FIXED_NOW)
    # Synthetic provenance is always unverified in this repo -> INCOMPLETE,
    # never PASS, and the chain never crashes.
    assert report["verdict"] == "INCOMPLETE"
    assert any(r["code"] == "INCOMPLETE_PROVENANCE_NOT_VERIFIED"
               for r in report["incomplete_reasons"])

    # Flip provenance to verified -> the same chain must yield PASS.
    studio["tracks"]["pipeline_qa"]["summary"]["provenance"][
        "provenance_verification"] = "verified"
    studio_path = write_json(tmp_path, studio, "studio_qa_verified.json")
    report = final_qa.evaluate_file(studio_path, now=FIXED_NOW)
    assert report["verdict"] == "PASS"


# --- additional regression tests ---

def test_envelope_verdict_not_null_is_untrusted(tmp_path):
    env = make_envelope(verdict="PASS")
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"
    assert any(r["code"] == "STUDIO_QA_VERDICT_NOT_NULL"
               for r in report["incomplete_reasons"])


def test_collection_partial_no_pass(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        collection_status="partial"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


def test_collection_unknown_no_pass(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        collection_status="unknown"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


def test_required_evidence_missing_no_pass(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        artifacts={"total": 25, "required": 18,
                   "required_findings_count": 2, "counts": {}}))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"
    assert any(r["code"] == "INCOMPLETE_PIPELINE_REQUIRED_EVIDENCE"
               for r in report["incomplete_reasons"])


def test_code_pass_cannot_override_pipeline_failure(tmp_path):
    env = make_envelope(
        code_summary=make_code_qa_summary(verdict="PASS"),
        pipeline_summary=make_pipeline_qa_summary(
            evidence_classification="EVIDENCE_INCONSISTENT",
            evidence_classification_raw="EVIDENCE_INCONSISTENT"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "FAIL"  # pipeline failure wins over code PASS


def test_pipeline_pass_cannot_override_code_failure(tmp_path):
    env = make_envelope(
        code_summary=make_code_qa_summary(verdict="FAIL", verdict_raw="FAIL"),
        pipeline_summary=make_pipeline_qa_summary(
            evidence_classification="EVIDENCE_CONSISTENT"))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "FAIL"


def test_fail_outranks_incomplete(tmp_path):
    env = make_envelope(
        code_summary=make_code_qa_summary(verdict="FAIL", verdict_raw="FAIL"),
        pipeline_summary=make_pipeline_qa_summary(
            collection_status="partial",
            provenance={"commit": None, "branch": None,
                        "provenance_verification": "unverified",
                        "provenance_source": None}))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "FAIL"
    assert report["incomplete_reasons"]  # still reported, not hidden


def test_missing_pipeline_track(tmp_path):
    env = make_envelope(pipeline_status="MISSING", pipeline_summary=None)
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"
    assert any(r["code"] == "INCOMPLETE_PIPELINE_QA_MISSING"
               for r in report["incomplete_reasons"])


def test_missing_code_track(tmp_path):
    env = make_envelope(code_status="MISSING", code_summary=None)
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


def test_invalid_tracks_no_pass(tmp_path):
    env = make_envelope(code_status="INVALID",
                        pipeline_status="INVALID",
                        input_validation_findings=[
                            {"track": "code_qa", "code": "X",
                             "field": "verdict", "detail": "bad",
                             "classification": "INCOMPLETE"}])
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "INCOMPLETE"


def test_verdict_vocabulary_only(tmp_path):
    env = make_envelope()
    report = evaluate(env, tmp_path)
    assert report["verdict"] in ("PASS", "FAIL", "INCOMPLETE")


def test_no_ambiguous_success_field(tmp_path):
    report = evaluate(make_envelope(), tmp_path)
    assert "success" not in report
    assert "release_ready" not in report
    assert "release_authorized" not in report


def test_qc_gate_unknown_when_pipeline_missing(tmp_path):
    env = make_envelope(pipeline_status="MISSING", pipeline_summary=None)
    report = evaluate(env, tmp_path)
    assert report["qc_gate"]["status"] == "UNKNOWN"


def test_terminal_marker_conflict_blocks(tmp_path):
    env = make_envelope(pipeline_summary=make_pipeline_qa_summary(
        release_blocking_findings=[
            {"code": "TERMINAL_MARKER_CONFLICT",
             "classification": "INFORMATIONAL",
             "detail": "both terminal markers present"}],
        release_blocking_codes=["TERMINAL_MARKER_CONFLICT"]))
    report = evaluate(env, tmp_path)
    assert report["verdict"] == "FAIL"


def test_output_written_and_summary_printed(tmp_path, capsys):
    inp = tmp_path / "inputs"; inp.mkdir()
    env = make_envelope()
    path = write_json(inp, env)
    rc = final_qa.main(["--studio-qa", str(path),
                        "--output", str(tmp_path / "final.json")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "verdict: PASS" in out
    report = json.loads((tmp_path / "final.json").read_text())
    assert report["schema"] == "terramind.final_qa/1"
    assert report["report_version"] == 1
    assert report["evaluator"]["name"] == "scripts/final_qa.py"
    assert report["policy"] == "terramind.final_qa/1 decision v1"
