"""P0.3 — Deterministic pipeline acceptance tests (demo mode only).

Runs the built-in DEMO agent team end to end in a temporary outputs root.
No LLM calls, no audio rendering, no production jobs. Verifies the job
artifact contract, the handoff report schema, the error report schema and
the hard rule that demo mode never claims a rendered video.
"""

import json

import pytest

from core.director import StudioDirector

EXPECTED_SUCCESS_ARTIFACTS = [
    "00_studio_brief.json",
    "01_idea.json",
    "02_research.json",
    "03_fact_check.json",
    "04_script.json",
    "05_storyboard.json",
    "06_animation_plan.json",
    "07_voice_plan.json",
    "08_edit_plan.json",
    "09_quality_report.json",
    "10_youtube_metadata.json",
    "11_analytics_plan.json",
    "narration.txt",
    "voiceover.txt",
    "subtitles_draft.srt",
    "handoff_validation.json",
    "package_index.json",
]

# Audio is intentionally skipped in demo mode.
UNEXPECTED_IN_DEMO = ["07_audio_report.json"]

EXPECTED_STAGES = [
    "manager", "scout", "research", "fact_check", "script", "storyboard",
    "animation", "voice", "editor", "quality", "publisher", "analyst",
]

REPORT_REQUIRED_KEYS = {
    "stage", "status", "issues", "warnings",
    "revision_attempts",
}

# The director adds execution_attempts to FAILED reports only; PASS/
# WARNING/BLOCKED reports carry revision_attempts but not
# execution_attempts. The schema asserted here reflects that reality.
EXECUTION_ATTEMPTS_STATUSES = {"FAILED"}


def make_settings():
    return {
        "database": {"enabled": False},
        "studio_name": "P0 Acceptance Test",
        "target_words_min": 185,
        "target_words_max": 218,
        "target_duration_seconds": 80,
        "target_duration_min_seconds": 75,
        "target_duration_max_seconds": 85,
        "hard_duration_limit_seconds": 90,
        "content_pillars": ["science", "history", "space"],
        "visual_style": "stylized_3d_cartoon",
        "resolution": "720x1280",
        "fps": 24,
        "aspect_ratio": "9:16",
        "production": {"ffmpeg_binary": "ffmpeg",
                       "blender_binary": "blender"},
        "audio": {"enabled": True, "ffmpeg_path": "ffmpeg"},
        "safety": {"auto_publish_enabled": False},
    }


def run_demo(tmp_path, topic="Why is space silent?", pillar="space"):
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    director = StudioDirector(tmp_path, make_settings())
    result = director.run(topic=topic, pillar=pillar, demo=True)
    package = result["package"]
    job_dir = tmp_path / package["job_directory"]
    return result, package, job_dir


def test_demo_pipeline_produces_the_full_artifact_contract(tmp_path):
    result, package, job_dir = run_demo(tmp_path)

    assert package["status"] == "DEMO_PACKAGE_CREATED_NOT_A_FINISHED_VIDEO"

    for name in EXPECTED_SUCCESS_ARTIFACTS:
        assert (job_dir / name).exists(), f"missing artifact: {name}"

    for name in UNEXPECTED_IN_DEMO:
        assert not (job_dir / name).exists(), (
            f"demo mode must not produce: {name}"
        )


def test_demo_never_claims_a_rendered_video(tmp_path):
    _, package, job_dir = run_demo(tmp_path)

    assert package["video_rendered"] is False
    assert package["youtube_uploaded"] is False
    assert package["voiceover_generated"] is False
    assert package["audio_quality_passed"] is False

    quality = json.loads((job_dir / "09_quality_report.json").read_text())
    assert quality["auto_publish_allowed"] is False
    assert any(
        "MP4" in blocker for blocker in quality["enforced_blockers"]
    ), quality["enforced_blockers"]

    assert not list(job_dir.glob("*.mp4"))


def test_handoff_validation_report_schema(tmp_path):
    _, _, job_dir = run_demo(tmp_path)

    handoff = json.loads(
        (job_dir / "handoff_validation.json").read_text()
    )

    assert handoff["agent_count"] == 12
    assert handoff["failed_count"] == 0
    assert handoff["blocked_count"] == 0
    assert len(handoff["reports"]) == 12

    stages = [report["stage"] for report in handoff["reports"]]
    assert stages == EXPECTED_STAGES

    warning_count = 0
    for report in handoff["reports"]:
        missing = REPORT_REQUIRED_KEYS - set(report)
        assert not missing, f"{report.get('stage')}: missing {missing}"
        assert report["status"] in {"PASS", "WARNING", "BLOCKED", "FAILED"}
        assert isinstance(report["issues"], list)
        assert isinstance(report["warnings"], list)
        assert isinstance(report["revision_attempts"], int)

        if report["status"] in EXECUTION_ATTEMPTS_STATUSES:
            assert isinstance(report["execution_attempts"], int)

        if report["status"] == "WARNING":
            warning_count += 1

    assert handoff["warning_count"] == warning_count


def test_package_index_counts_match_handoff_validation(tmp_path):
    _, package, job_dir = run_demo(tmp_path)

    handoff = json.loads(
        (job_dir / "handoff_validation.json").read_text()
    )

    summary = package["handoff_validation"]
    assert summary["agent_count"] == handoff["agent_count"]
    assert summary["passed_count"] + summary["warning_count"] \
        + summary["blocked_count"] + summary["invalid_count"] == 12
    assert summary["revision_attempt_count"] == 0


def test_error_report_schema_on_failure(tmp_path):
    """A failing first stage must write error.json with this schema."""
    (tmp_path / "logs").mkdir(parents=True)

    class FailingManager:
        def execute(self, payload):
            raise RuntimeError("simulated manager failure")

    director = StudioDirector(tmp_path, make_settings())

    def failing_team(demo):
        return {
            "studio_manager": FailingManager(),
            "trend_scout": FailingManager(),
        }

    director._agent_team = failing_team

    result = director.run(topic="Broken topic", pillar="science", demo=False)

    assert result["status"] == "FAILED"
    assert result["error_type"] == "RuntimeError"
    assert "simulated manager failure" in result["error"]

    job_dirs = list((tmp_path / "outputs").iterdir())

    assert len(job_dirs) == 1

    job_dir = job_dirs[0]
    error = json.loads((job_dir / "error.json").read_text())

    assert error["status"] == "FAILED"
    assert error["job_id"]
    assert error["error_type"] == "RuntimeError"
    assert "simulated manager failure" in error["error"]

    handoff_section = error["handoff_validation"]
    assert handoff_section["failed_count"] == 1
    assert isinstance(handoff_section["reports"], list)
    assert handoff_section["reports"][0]["stage"] == "manager"
    assert handoff_section["reports"][0]["status"] == "FAILED"
    assert handoff_section["revision_attempt_count"] == 0

    assert (job_dir / "handoff_validation.json").exists()

    # A failed job must not produce a package index.
    assert not (job_dir / "package_index.json").exists()


def test_handoff_reports_carry_revision_attempts_after_one_revision(tmp_path):
    """A BLOCKED first attempt is repaired by a single revision."""
    (tmp_path / "logs").mkdir(parents=True)

    class EmptyThenFull:
        def __init__(self):
            self.calls = 0

        def execute(self, payload):
            self.calls += 1
            return {}

    class PassThrough:
        def execute(self, payload):
            return {}

    director = StudioDirector(tmp_path, make_settings())
    manager = EmptyThenFull()

    def team(demo):
        return {
            "studio_manager": manager,
            "trend_scout": PassThrough(),
        }

    director._agent_team = team

    result = director.run(topic="Broken handoff", pillar="science",
                          demo=False)

    assert result["status"] == "FAILED"

    job_dirs = list((tmp_path / "outputs").iterdir())
    job_dir = job_dirs[0]

    validation = json.loads(
        (job_dir / "handoff_validation.json").read_text()
    )

    assert manager.calls == 2  # initial + exactly one revision

    report = validation["reports"][0]
    assert report["stage"] == "manager"
    assert report["revision_attempts"] == 1
