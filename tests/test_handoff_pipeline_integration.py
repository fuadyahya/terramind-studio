import json
import logging

from core.director import StudioDirector
from core.handoff_validator import HandoffValidator


class SequenceAgent:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def execute(self, payload):
        self.calls += 1
        return self.responses.pop(0)


class TrackingAgent:
    def __init__(self):
        self.calls = 0

    def execute(self, payload):
        self.calls += 1
        return {}


def test_blocked_handoff_stops_pipeline_and_persists_reports(tmp_path):
    (tmp_path / "logs").mkdir(parents=True)

    director = StudioDirector(
        tmp_path,
        {
            "database": {"enabled": False},
            "studio_name": "Handoff Integration Test",
            "llm": {"provider": "hybrid"},
        },
    )

    manager = SequenceAgent([{}, {}])
    scout = TrackingAgent()

    team = {
        "studio_manager": manager,
        "trend_scout": scout,
    }

    director._agent_team = lambda demo: team

    result = director.run(
        topic="Test topic",
        pillar="science",
        demo=False,
    )

    assert result["status"] == "FAILED"
    assert manager.calls == 2
    assert scout.calls == 0

    job_dir = tmp_path / result["job_directory"]

    validation_path = job_dir / "handoff_validation.json"
    error_path = job_dir / "error.json"

    assert validation_path.exists()
    assert error_path.exists()

    validation = json.loads(validation_path.read_text())
    error = json.loads(error_path.read_text())

    assert validation["agent_count"] == 1
    assert validation["blocked_count"] == 1
    assert validation["revision_attempt_count"] == 1

    assert error["status"] == "FAILED"
    assert error["handoff_validation"]["blocked_count"] == 1
    assert error["handoff_validation"]["revision_attempt_count"] == 1

    report = validation["reports"][0]
    assert report["stage"] == "manager"
    assert report["status"] == "BLOCKED"
    assert report["revision_attempts"] == 1


def test_demo_blocked_handoff_skips_retry(tmp_path):
    director = StudioDirector(
        tmp_path,
        {"database": {"enabled": False}},
    )

    manager = SequenceAgent([{}])
    logger = logging.getLogger("test_demo_blocked")

    output, report = director._execute_validated_agent(
        stage="manager",
        agent_obj=manager,
        payload={},
        topic="Test topic",
        demo=True,
        validator=HandoffValidator(),
        logger=logger,
    )

    assert output == {}
    assert manager.calls == 1
    assert report["status"] == "BLOCKED"
    assert report["revision_attempts"] == 0
    assert report["revision_skipped_demo"] is True


def test_warning_handoff_does_not_retry(tmp_path):
    director = StudioDirector(
        tmp_path,
        {"database": {"enabled": False}},
    )

    scriptwriter = SequenceAgent([
        {
            "title": "Earthquakes",
            "narration": (
                "Earthquakes happen when stress builds along faults "
                "and rocks suddenly move."
            ),
        }
    ])

    logger = logging.getLogger("test_warning_handoff")

    output, report = director._execute_validated_agent(
        stage="script",
        agent_obj=scriptwriter,
        payload={
            "research": {"key_claims": []},
            "fact_check": {"claim_assessments": []},
        },
        topic="earthquakes",
        demo=False,
        validator=HandoffValidator(),
        logger=logger,
    )

    assert output["title"] == "Earthquakes"
    assert scriptwriter.calls == 1
    assert report["status"] == "WARNING"
    assert report["revision_attempts"] == 0
    assert report["warnings"]

def test_research_warning_allows_factchecker_to_execute(tmp_path):
    (tmp_path / "logs").mkdir(parents=True)

    director = StudioDirector(
        tmp_path,
        {
            "database": {"enabled": False},
            "studio_name": "Research Warning Integration Test",
            "llm": {"provider": "hybrid"},
        },
    )

    manager = SequenceAgent([{
        "production_goal": "Create an educational short",
        "selected_pillar": "science",
        "audience": "General audience",
        "creative_principle": "Clear and engaging",
        "handoff_notes": "Use accurate scientific information",
    }])

    scout = SequenceAgent([{
        "topic": "Earthquakes",
        "working_title": "Why Earthquakes Happen",
        "content_angle": "Understanding fault movement",
        "opening_hook": "Why does the ground suddenly shake?",
        "audience_question": "What causes earthquakes?",
    }])

    researcher = SequenceAgent([{
        "research_question": "Why do earthquakes happen?",
        "key_claims": [
            "Earthquakes happen when stress is released along faults."
        ],
        "source_status": "candidate_not_checked",
    }])

    fact_checker = SequenceAgent([{
        "verdict": "NEEDS_HUMAN_SOURCE_REVIEW",
        "claim_assessments": [],
        "evidence_assessments": [],
        "issues": [],
        "safe_wording": [],
        "claims_that_must_not_be_used": [],
        "source_review_required": True,
    }])

    scriptwriter = SequenceAgent([{}, {}])

    team = {
        "studio_manager": manager,
        "trend_scout": scout,
        "researcher": researcher,
        "fact_checker": fact_checker,
        "scriptwriter": scriptwriter,
    }

    director._agent_team = lambda demo: team

    result = director.run(
        topic="Earthquakes",
        pillar="science",
        demo=False,
    )

    assert result["status"] == "FAILED"

    assert manager.calls == 1
    assert scout.calls == 1
    assert researcher.calls == 1
    assert fact_checker.calls == 1
    assert scriptwriter.calls == 2

    job_dir = tmp_path / result["job_directory"]
    validation = json.loads(
        (job_dir / "handoff_validation.json").read_text()
    )

    reports = {
        item["stage"]: item
        for item in validation["reports"]
    }

    assert reports["research"]["status"] == "WARNING"
    assert reports["research"]["revision_attempts"] == 0

    assert reports["fact_check"]["status"] == "PASS"
    assert reports["script"]["status"] == "BLOCKED"

    assert validation["warning_count"] == 1
    assert validation["blocked_count"] == 1


def test_initial_agent_exception_persists_failed_handoff(tmp_path):
    (tmp_path / "logs").mkdir(parents=True)

    director = StudioDirector(
        tmp_path,
        {
            "database": {"enabled": False},
            "studio_name": "Initial Failure Test",
            "llm": {"provider": "hybrid"},
        },
    )

    manager = FailingAgent([ValueError("simulated initial failure")])
    scout = TrackingAgent()
    director._agent_team = lambda demo: {
        "studio_manager": manager,
        "trend_scout": scout,
    }

    result = director.run(topic="Test topic", pillar="science", demo=False)

    assert result["status"] == "FAILED"
    assert manager.calls == 1
    assert scout.calls == 0

    job_dir = tmp_path / result["job_directory"]
    validation = json.loads(
        (job_dir / "handoff_validation.json").read_text()
    )
    error = json.loads((job_dir / "error.json").read_text())
    report = validation["reports"][0]

    assert report["status"] == "FAILED"
    assert report["execution_attempts"] == 1
    assert report["revision_attempts"] == 0
    assert report["error_type"] == "ValueError"
    assert report["execution_duration_seconds"] >= 0
    assert validation["failed_count"] == 1
    assert error["handoff_validation"]["failed_count"] == 1
    assert error["handoff_validation"]["execution_attempt_count"] == 1


def test_revision_agent_exception_persists_failed_handoff(tmp_path):
    (tmp_path / "logs").mkdir(parents=True)

    director = StudioDirector(
        tmp_path,
        {
            "database": {"enabled": False},
            "studio_name": "Revision Failure Test",
            "llm": {"provider": "hybrid"},
        },
    )

    manager = FailingAgent([
        {},
        RuntimeError("simulated revision failure"),
    ])
    scout = TrackingAgent()
    director._agent_team = lambda demo: {
        "studio_manager": manager,
        "trend_scout": scout,
    }

    result = director.run(topic="Test topic", pillar="science", demo=False)

    assert result["status"] == "FAILED"
    assert manager.calls == 2
    assert scout.calls == 0

    job_dir = tmp_path / result["job_directory"]
    validation = json.loads(
        (job_dir / "handoff_validation.json").read_text()
    )
    error = json.loads((job_dir / "error.json").read_text())
    report = validation["reports"][0]

    assert report["status"] == "FAILED"
    assert report["execution_attempts"] == 2
    assert report["revision_attempts"] == 1
    assert report["error_type"] == "RuntimeError"
    assert report["execution_duration_seconds"] >= 0
    assert validation["failed_count"] == 1
    assert error["handoff_validation"]["failed_count"] == 1
    assert error["handoff_validation"]["execution_attempt_count"] == 2


class FailingAgent:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def execute(self, payload):
        self.calls += 1
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result
