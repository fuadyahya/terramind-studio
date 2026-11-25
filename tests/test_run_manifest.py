"""P1.2 — Artifact collector and run-manifest builder tests.

Synthetic temporary directories and fixtures only. The production
pipeline is never executed; no LLM, TTS, FFmpeg, network or database
is touched.
"""

import importlib.util
import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "run_manifest", REPO_ROOT / "scripts" / "run_manifest.py"
)
run_manifest = importlib.util.module_from_spec(SPEC)
sys.modules["run_manifest"] = run_manifest
SPEC.loader.exec_module(run_manifest)

JOB_ID = "20261117T064104Z"
STAGES = ["manager", "scout", "research", "fact_check", "script", "storyboard",
          "animation", "voice", "editor", "quality", "publisher", "analyst"]
FIXED_NOW = "2026-11-17T00:00:00+00:00"


def _write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2), encoding="utf-8")


def make_job(tmp_path, mode="production", qc_status="APPROVED_FOR_HUMAN_REVIEW",
             package_status=None, handoff_mode=None, job_id=JOB_ID):
    """Create a complete, valid synthetic job directory."""
    job_dir = tmp_path / "outputs" / f"{job_id}_synthetic_topic"
    job_dir.mkdir(parents=True)
    is_demo = mode == "demo"
    narration = "Synthetic narration for a synthetic topic."
    if package_status is None:
        package_status = ("DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO" if is_demo
                          else ("BLOCKED" if qc_status == "BLOCKED"
                                else "DRAFT_READY_FOR_HUMAN_REVIEW"))
    enforced = ((["research not verified", "no final MP4", "upload disabled",
                  "demo audio skipped"] if is_demo else
                 ["no final MP4", "upload disabled"]))
    quality = {"status": qc_status, "checks": {"x": "ok"}, "blockers": [],
               "required_actions": ["render"], "score_out_of_100": 72,
               "enforced_blockers": enforced, "auto_publish_allowed": False}
    package = {
        "job_id": job_id, "episode_id": "EP-1",
        "created_at_utc": "2026-11-16T06:41:04+00:00",
        "topic": "synthetic topic", "pillar": "curiosity",
        "mode": ("demo" if is_demo else "hybrid"),
        "status": package_status, "quality_status": qc_status,
        "handoff_validation": {"agent_count": 12, "passed_count": 12,
                               "warning_count": 0, "blocked_count": 0,
                               "failed_count": 0, "validated_count": 12,
                               "invalid_count": 0, "revision_attempt_count": 0,
                               "all_agents_executed": True,
                               "all_agents_validated": True,
                               "all_handoffs_passed": True},
        "duration_seconds": 8.0, "processing_duration_seconds": 1.5,
        "video_rendered": False, "voiceover_generated": not is_demo,
        "youtube_uploaded": False, "job_directory": str(job_dir),
        "next_actions": ["human review"],
    }
    reports = [{"stage": s, "topic": "synthetic topic", "status": "PASS",
                "issues": [], "warnings": [], "revision_attempts": 0}
               for s in STAGES]
    handoff = {"topic": "synthetic topic",
               "mode": handoff_mode or ("demo" if is_demo else "hybrid"),
               "agent_count": 12, "reports": reports,
               "warning_count": 0, "blocked_count": 0, "failed_count": 0,
               "revision_attempt_count": 0, "execution_attempt_count": 12}
    files = {
        "00_studio_brief.json": {"production_goal": "g", "selected_pillar": "curiosity",
                                 "audience": "curious people",
                                 "creative_principle": "clarity",
                                 "handoff_notes": "n"},
        "01_idea.json": {"topic": "synthetic topic", "working_title": "t",
                         "content_angle": "a", "opening_hook": "h",
                         "audience_question": "q"},
        "02_research.json": {"research_question": "rq", "key_claims": ["c1"],
                             "source_status": "verified"},
        "03_fact_check.json": {"verdict": "PASS_WITH_SOURCES",
                               "claim_assessments": [], "evidence_assessments": [],
                               "issues": [], "safe_wording": [],
                               "claims_that_must_not_be_used": [],
                               "source_review_required": False},
        "04_script.json": {"title": "t", "narration": narration,
                           "measured_word_count": 6},
        "05_storyboard.json": {"scenes": [
            {"scene_number": 1, "narration_segment": "seg one",
             "duration_seconds": 4.0},
            {"scene_number": 2, "narration_segment": "seg two",
             "duration_seconds": 4.0}]},
        "06_animation_plan.json": {"scene_count": 2, "scene_asset_plan": ["a", "b"]},
        "07_voice_plan.json": {"spoken_text": narration,
                               "tts_status": ("SKIPPED_DEMO_MODE" if is_demo
                                              else "AUDIO_GENERATED_AND_QC_PASSED")},
        "08_edit_plan.json": {"timeline": [{"scene_number": 1}],
                              "render_settings": {}},
        "09_quality_report.json": quality,
        "10_youtube_metadata.json": {"title": "t", "description": "d"},
        "11_analytics_plan.json": {"kpis": ["watch_time"]},
        "handoff_validation.json": handoff,
        "package_index.json": package,
    }
    for name, obj in files.items():
        _write_json(job_dir / name, obj)
    (job_dir / "narration.txt").write_text(narration + "\n", encoding="utf-8")
    (job_dir / "voiceover.txt").write_text(narration + "\n", encoding="utf-8")
    (job_dir / "subtitles_draft.srt").write_text(
        "1\n00:00:00,000 --> 00:00:04,000\nseg one\n\n"
        "2\n00:00:04,000 --> 00:00:08,000\nseg two\n", encoding="utf-8")
    if not is_demo:
        audio = job_dir / "audio"
        audio.mkdir(exist_ok=True)
        (audio / "narration_preprocessed.txt").write_text(narration, encoding="utf-8")
        (audio / "narration_raw.wav").write_bytes(b"RIFF" + b"\x00" * 64)
        (audio / "narration.wav").write_bytes(b"RIFF" + b"\x00" * 64)
        (audio / "narration.mp3").write_bytes(b"\xff\xfb" + b"\x00" * 64)
        _write_json(audio / "audio_metadata.json", {"duration_s": 8.0})
        _write_json(job_dir / "07_audio_report.json",
                    {"episode_id": "EP-1",
                     "stages": {"quality_check": {"duration_s": 8.0,
                                                  "passed": True}},
                     "success": True, "quality_passed": True,
                     "final_wav": str(audio / "narration.wav"),
                     "final_mp3": str(audio / "narration.mp3")})
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    (logs / f"{job_id}.log").write_text("pipeline start\n", encoding="utf-8")
    return job_dir


def collect(job_dir, tmp_path, **kwargs):
    kwargs.setdefault("repo_root", tmp_path)
    kwargs.setdefault("now", FIXED_NOW)
    return run_manifest.collect_manifest(job_dir, **kwargs)


def entry(manifest, artifact_id):
    return next(a for a in manifest["artifacts"]
                if a["artifact_id"] == artifact_id)


def check(manifest, check_id):
    return next(c for c in manifest["cross_checks"] if c["id"] == check_id)


# 1 + 17. Valid production job directory (audio requirement satisfied).
def test_valid_production_job_directory(tmp_path):
    job = make_job(tmp_path, "production")
    manifest = collect(job, tmp_path)
    assert manifest["schema"] == "terramind.runmanifest/1"
    assert manifest["completion"]["terminal_state"] == "complete"
    assert entry(manifest, "audio_report")["status"] == "present"
    assert manifest["summary"]["counts"]["missing_required"] == 0
    assert manifest["summary"]["findings"] == []
    assert check(manifest, "CC15")["result"] == "ok"
    assert check(manifest, "CC1")["result"] == "ok"
    assert check(manifest, "CC7")["result"] == "ok"
    assert check(manifest, "CC14")["result"] == "ok"


# 2 + 18. Valid demo job directory (audio requirement not enforced).
def test_valid_demo_job_directory(tmp_path):
    job = make_job(tmp_path, "demo")
    manifest = collect(job, tmp_path)
    assert manifest["completion"]["terminal_state"] == "complete"
    assert entry(manifest, "audio_report")["required"] is False
    assert manifest["summary"]["counts"]["missing_required"] == 0
    assert manifest["summary"]["findings"] == []
    assert check(manifest, "CC15")["result"] == "ok"
    assert entry(manifest, "voice_plan")["present"] is True


def test_demo_qc_blocked_with_blocked_package_is_conformant(tmp_path):
    job = make_job(tmp_path, "demo", qc_status="BLOCKED")
    manifest = collect(job, tmp_path)
    assert check(manifest, "CC1")["result"] == "ok"
    assert manifest["qc"]["status"] == "BLOCKED"
    assert manifest["package"]["status"] == "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO"
    assert manifest["package"]["quality_status"] == "BLOCKED"


# 3. Required artifact missing.
def test_required_artifact_missing(tmp_path):
    job = make_job(tmp_path, "production")
    (job / "03_fact_check.json").unlink()
    manifest = collect(job, tmp_path)
    assert entry(manifest, "fact_check")["status"] == "missing"
    assert entry(manifest, "fact_check")["required"] is True
    assert manifest["summary"]["counts"]["missing_required"] == 1
    assert "fact_check" in [e["artifact_id"] for e in manifest["artifacts"]
                            if e["status"] == "missing"]


# 4. Optional artifact missing is not a failure.
def test_optional_artifact_missing_is_not_a_failure(tmp_path):
    job = make_job(tmp_path, "production")
    (job / "audio" / "narration.mp3").unlink()
    manifest = collect(job, tmp_path)
    assert entry(manifest, "audio_mp3")["status"] == "missing"
    assert entry(manifest, "audio_mp3")["required"] is False
    assert manifest["summary"]["counts"]["missing_required"] == 0
    assert manifest["summary"]["counts"]["missing_optional"] == 1


# 17 (cont.). Production audio required.
def test_production_missing_audio_report_is_incomplete(tmp_path):
    job = make_job(tmp_path, "production")
    (job / "07_audio_report.json").unlink()
    manifest = collect(job, tmp_path)
    assert entry(manifest, "audio_report")["required"] is True
    assert entry(manifest, "audio_report")["status"] == "missing"
    assert check(manifest, "CC15")["result"] == "incomplete"
    assert manifest["summary"]["counts"]["missing_required"] == 1


# 18 (cont.). Demo audio expected-absent does not become an error.
def test_demo_missing_audio_report_is_expected(tmp_path):
    job = make_job(tmp_path, "demo")
    assert not (job / "07_audio_report.json").exists()
    manifest = collect(job, tmp_path)
    assert manifest["summary"]["counts"]["missing_required"] == 0
    assert check(manifest, "CC15")["result"] == "ok"


# 5. Zero-byte artifact.
def test_zero_byte_artifact_is_flagged(tmp_path):
    job = make_job(tmp_path, "production")
    (job / "01_idea.json").write_bytes(b"")
    manifest = collect(job, tmp_path)
    target = entry(manifest, "idea")
    assert target["status"] == "zero_byte"
    assert target["zero_byte"] is True
    assert target["size_bytes"] == 0
    assert manifest["summary"]["counts"]["zero_byte"] == 1


# 6. Malformed JSON artifact.
def test_malformed_json_artifact(tmp_path):
    job = make_job(tmp_path, "production")
    (job / "02_research.json").write_text("{not json", encoding="utf-8")
    manifest = collect(job, tmp_path)
    target = entry(manifest, "research")
    assert target["status"] == "parse_error"
    assert target["parse_ok"] is False
    assert manifest["summary"]["counts"]["parse_error"] == 1


# 7. Unreadable artifact (hash fails).
def test_unreadable_artifact_does_not_crash(tmp_path, monkeypatch):
    job = make_job(tmp_path, "production")

    def broken_hash(path):
        raise PermissionError("denied")

    monkeypatch.setattr(run_manifest, "_sha256_file", broken_hash)
    manifest = collect(job, tmp_path)
    statuses = [a["status"] for a in manifest["artifacts"]]
    assert set(statuses) <= {"unreadable", "not_applicable"}
    assert manifest["summary"]["counts"]["unreadable"] >= 20
    assert manifest["summary"]["collection_status"] == "partial"
    assert manifest["errors"]


# 8. Missing job directory.
def test_missing_job_directory_api_raises(tmp_path):
    with pytest.raises(run_manifest.ManifestError):
        collect(tmp_path / "outputs" / "nope_20990101T000000Z", tmp_path)


def test_missing_job_directory_cli_exit_2(tmp_path, capsys):
    code = run_manifest.main([
        "--job-dir", str(tmp_path / "outputs" / "nope"),
        "--output", str(tmp_path / "qa" / "m.json")])
    assert code == 2
    assert "not found" in capsys.readouterr().err


# 9. Unsafe relative path in a contract entry.
def _contract_with_path(tmp_path, bad_path):
    contract = json.loads((REPO_ROOT / "config" /
                           "qa_artifact_contract.json").read_text())
    contract["artifacts"] = [dict(contract["artifacts"][0],
                                  artifact_id="evil",
                                  relative_path=bad_path)]
    path = tmp_path / "contract.json"
    _write_json(path, contract)
    return path


def test_unsafe_relative_path_escape_rejected(tmp_path):
    job = make_job(tmp_path, "production")
    for bad in ("../escape.txt", "/etc/passwd", "a/../../b.txt", "\\\\share\\x"):
        contract_path = _contract_with_path(tmp_path, bad)
        manifest = run_manifest.collect_manifest(
            job, contract_path=contract_path, repo_root=tmp_path, now=FIXED_NOW)
        assert manifest["artifacts"][0]["status"] == "unsafe_path", bad


# 10. Symlink escaping the job directory.
def test_symlink_escaping_job_directory_rejected(tmp_path):
    job = make_job(tmp_path, "production")
    outside = tmp_path / "outside_secret.json"
    outside.write_text('{"secret": true}', encoding="utf-8")
    (job / "00_studio_brief.json").unlink()
    (job / "00_studio_brief.json").symlink_to(outside)
    manifest = collect(job, tmp_path)
    assert entry(manifest, "studio_brief")["status"] == "unsafe_path"
    assert entry(manifest, "studio_brief")["present"] is False


def test_symlink_inside_job_directory_allowed(tmp_path):
    job = make_job(tmp_path, "production")
    real = job / "real_brief.json"
    real.write_text((job / "00_studio_brief.json").read_text(), encoding="utf-8")
    (job / "00_studio_brief.json").unlink()
    (job / "00_studio_brief.json").symlink_to(real)
    manifest = collect(job, tmp_path)
    assert entry(manifest, "studio_brief")["status"] == "present"


# 11. Large file hash via chunked reads.
def test_large_file_hash_chunked(tmp_path, monkeypatch):
    job = make_job(tmp_path, "production")
    payload = b"\xa5" * (3 * 1024 * 1024 + 7)
    big = job / "audio" / "narration.mp3"
    big.write_bytes(payload)
    monkeypatch.setattr(run_manifest, "CHUNK_SIZE", 4096)
    manifest = collect(job, tmp_path)
    assert entry(manifest, "audio_mp3")["sha256"] == hashlib.sha256(payload).hexdigest()
    assert entry(manifest, "audio_mp3")["size_bytes"] == len(payload)


# 12. Stable artifact ordering.
def test_artifact_ordering_is_stable(tmp_path):
    job = make_job(tmp_path, "production")
    first = collect(job, tmp_path)
    second = collect(job, tmp_path)
    assert [a["artifact_id"] for a in first["artifacts"]] == \
           [a["artifact_id"] for a in second["artifacts"]]
    stages = [a["producer_stage"] for a in first["artifacts"]]
    roster_index = {s: i for i, s in enumerate(STAGES + ["pipeline"])}
    assert stages == sorted(stages, key=lambda s: roster_index[s])


# 13. Repeated collection over unchanged inputs is identical (modulo timestamp).
def test_repeated_collection_is_deterministic(tmp_path):
    job = make_job(tmp_path, "production")
    one = collect(job, tmp_path)
    two = collect(job, tmp_path)
    one.pop("manifest_generated_at_utc")
    two.pop("manifest_generated_at_utc")
    assert run_manifest.render_manifest(one) == run_manifest.render_manifest(two)


# 14. Manifest output outside the source directory; 15. no silent overwrite.
def test_manifest_not_written_inside_job_directory(tmp_path):
    job = make_job(tmp_path, "production")
    manifest = collect(job, tmp_path)
    with pytest.raises(run_manifest.ManifestError):
        run_manifest.write_manifest(manifest, job / "run_manifest.json", job)


def test_existing_output_not_overwritten_by_default(tmp_path):
    job = make_job(tmp_path, "production")
    manifest = collect(job, tmp_path)
    out = tmp_path / "qa" / "run_manifest.json"
    out.parent.mkdir(parents=True)
    out.write_text('{"existing": true}\n', encoding="utf-8")
    with pytest.raises(run_manifest.ManifestError):
        run_manifest.write_manifest(manifest, out, job)
    run_manifest.write_manifest(manifest, out, job, overwrite=True)
    assert json.loads(out.read_text())["schema"] == "terramind.runmanifest/1"


def test_cli_roundtrip_exit_0(tmp_path, capsys):
    job = make_job(tmp_path, "production")
    out = tmp_path / "qa" / "report" / "run_manifest.json"
    code = run_manifest.main(["--job-dir", str(job), "--output", str(out)])
    assert code == 0
    assert "manifest written to" in capsys.readouterr().out
    written = json.loads(out.read_text())
    assert written["schema"] == "terramind.runmanifest/1"
    assert written["run"]["job_id"] == JOB_ID


# 16. Unknown/unverified provenance is preserved, never fabricated.
def test_provenance_is_unknown_and_unverified(tmp_path):
    job = make_job(tmp_path, "production")
    manifest = collect(job, tmp_path)
    source = manifest["source"]
    assert source["commit"] == "unknown"
    assert source["branch"] == "unknown"
    assert source["worktree_dirty"] is None
    assert source["provenance_verification"] == "unverified"
    assert source["provenance_source"] == "post-hoc-default"
    assert manifest["run"]["started_at_utc"] is None


def test_provenance_ignores_current_checkout(tmp_path, monkeypatch):
    """Even inside a git checkout, the collector must not attribute HEAD."""
    monkeypatch.setenv("GIT_DIR", "/nonexistent")  # paranoia only; no git is used
    job = make_job(tmp_path, "production")
    manifest = collect(job, tmp_path)
    assert manifest["source"]["commit"] == "unknown"


# 19 + 20. QC/package status consistency and inconsistency.
def test_qc_blocked_consistent_package_blocked(tmp_path):
    job = make_job(tmp_path, "production", qc_status="BLOCKED")
    manifest = collect(job, tmp_path)
    assert manifest["package"]["status"] == "BLOCKED"
    assert manifest["package"]["quality_status"] == "BLOCKED"
    assert check(manifest, "CC1")["result"] == "ok"
    assert check(manifest, "CC8")["result"] == "informational"


def test_qc_blocked_inconsistent_package_ready(tmp_path):
    job = make_job(tmp_path, "production", qc_status="BLOCKED",
                   package_status="DRAFT_READY_FOR_HUMAN_REVIEW")
    manifest = collect(job, tmp_path)
    assert check(manifest, "CC1")["result"] == "inconsistent"


def test_package_quality_status_mismatch_is_inconsistent(tmp_path):
    """package quality_status must mirror the QC report in both modes."""
    for mode in ("demo", "production"):
        job = make_job(tmp_path / mode, mode,
                       qc_status="APPROVED_FOR_HUMAN_REVIEW")
        pkg_path = job / "package_index.json"
        pkg = json.loads(pkg_path.read_text())
        pkg["quality_status"] = "BLOCKED"  # contradicts the QC report
        _write_json(pkg_path, pkg)
        manifest = collect(job, tmp_path / mode)
        assert check(manifest, "CC1")["result"] == "inconsistent", mode


def test_quality_report_missing_makes_cc1_incomplete(tmp_path):
    job = make_job(tmp_path, "production")
    (job / "09_quality_report.json").unlink()
    manifest = collect(job, tmp_path)
    assert check(manifest, "CC1")["result"] == "incomplete"


# 21. Both completion and error markers present.
def test_both_terminal_markers_present(tmp_path):
    job = make_job(tmp_path, "production")
    error = {"job_id": JOB_ID, "episode_id": "EP-1", "status": "FAILED",
             "error": "boom", "error_type": "RuntimeError",
             "handoff_validation": {"reports": []},
             "duration_seconds": 1.0, "processing_duration_seconds": 1.0,
             "job_directory": str(job), "log_file": "logs/x.log"}
    _write_json(job / "error.json", error)
    manifest = collect(job, tmp_path)
    assert manifest["completion"]["terminal_state"] == "conflict"
    assert check(manifest, "CC7")["result"] == "inconsistent"


# 22. Neither terminal marker present.
def test_neither_terminal_marker_present(tmp_path):
    job = make_job(tmp_path, "production")
    (job / "package_index.json").unlink()
    manifest = collect(job, tmp_path)
    assert manifest["completion"]["terminal_state"] == "unknown"
    assert check(manifest, "CC7")["result"] == "incomplete"


# 23. Incomplete evidence is not mislabeled as inconsistent.
def test_missing_evidence_is_incomplete_not_inconsistent(tmp_path):
    job = make_job(tmp_path, "production")
    (job / "narration.txt").unlink()          # CC6 evidence absent
    (job / "05_storyboard.json").unlink()      # CC10 evidence absent
    (job / "handoff_validation.json").unlink() # CC3/CC4/CC5 evidence absent
    manifest = collect(job, tmp_path)
    assert check(manifest, "CC6")["result"] == "incomplete"
    assert check(manifest, "CC10")["result"] == "incomplete"
    assert check(manifest, "CC4")["result"] == "incomplete"
    for result in ("CC6", "CC10", "CC4"):
        assert check(manifest, result)["result"] != "inconsistent"


# 24. Unexpected filesystem errors do not crash the collector.
def test_unexpected_filesystem_errors_are_contained(tmp_path, monkeypatch):
    job = make_job(tmp_path, "production")

    original = run_manifest._safe_stat

    def flaky_stat(path):
        if path.name == "01_idea.json":
            return None, OSError("simulated I/O error")
        return original(path)

    monkeypatch.setattr(run_manifest, "_safe_stat", flaky_stat)
    manifest = collect(job, tmp_path)
    assert entry(manifest, "idea")["status"] == "unreadable"
    assert manifest["errors"], "collector must record the failure"


def test_manifest_never_contains_verdicts(tmp_path):
    job = make_job(tmp_path, "production")
    manifest = collect(job, tmp_path)
    assert manifest["summary"]["verdict"] is None
    assert "qa" not in manifest["summary"]
    for check_entry in manifest["cross_checks"]:
        assert check_entry["result"] in {
            "ok", "inconsistent", "incomplete", "informational", "skipped"}


def test_handoff_counter_mismatch_is_inconsistent(tmp_path):
    job = make_job(tmp_path, "production")
    hv = job / "handoff_validation.json"
    data = json.loads(hv.read_text())
    data["failed_count"] = 3  # contradicts the PASS reports
    _write_json(hv, data)
    manifest = collect(job, tmp_path)
    assert check(manifest, "CC4")["result"] == "inconsistent"


def test_narration_txt_mismatch_is_inconsistent(tmp_path):
    job = make_job(tmp_path, "production")
    (job / "narration.txt").write_text("completely different text\n",
                                       encoding="utf-8")
    manifest = collect(job, tmp_path)
    assert check(manifest, "CC6")["result"] == "inconsistent"


def test_video_rendered_true_is_flagged_inconsistent(tmp_path):
    job = make_job(tmp_path, "production")
    pkg_path = job / "package_index.json"
    pkg = json.loads(pkg_path.read_text())
    pkg["video_rendered"] = True
    _write_json(pkg_path, pkg)
    manifest = collect(job, tmp_path)
    assert check(manifest, "CC13")["result"] == "inconsistent"


def test_source_files_are_not_modified(tmp_path):
    job = make_job(tmp_path, "production")
    before = {p: p.read_bytes() for p in job.rglob("*") if p.is_file()}
    collect(job, tmp_path)
    for p, blob in before.items():
        assert p.read_bytes() == blob
