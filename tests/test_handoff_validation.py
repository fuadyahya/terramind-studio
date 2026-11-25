import logging

from core.director import StudioDirector
from core.handoff_validator import HandoffValidator


class SequenceAgent:
    def __init__(self, responses):
        self.responses = list(responses)
        self.payloads = []

    def execute(self, payload):
        self.payloads.append(dict(payload))
        return self.responses.pop(0)


def valid_manager():
    return {
        "production_goal": "Create an educational short",
        "selected_pillar": "science",
        "audience": "General audience",
        "creative_principle": "Clear and engaging",
        "handoff_notes": "Keep the explanation accurate",
    }


def run_agent(agent, demo=False):
    director = StudioDirector.__new__(StudioDirector)

    return director._execute_validated_agent(
        stage="manager",
        agent_obj=agent,
        payload={"topic": "Test topic"},
        topic="Test topic",
        demo=demo,
        validator=HandoffValidator(),
        logger=logging.getLogger("handoff-test"),
    )


def test_valid_output_needs_one_execution():
    agent = SequenceAgent([valid_manager()])

    output, report = run_agent(agent)

    assert report["status"] == "PASS"
    assert report["revision_attempts"] == 0
    assert len(agent.payloads) == 1
    assert output == valid_manager()


def test_invalid_output_is_revised_once_and_passes():
    agent = SequenceAgent([{}, valid_manager()])

    output, report = run_agent(agent)

    assert report["status"] == "PASS"
    assert report["revision_attempts"] == 1
    assert report["initial_validation"]["status"] == "BLOCKED"
    assert len(agent.payloads) == 2

    retry_payload = agent.payloads[1]
    assert retry_payload["revision_attempt"] == 1
    assert retry_payload["previous_output"] == {}
    assert retry_payload["validation_feedback"]

    assert output == valid_manager()


def test_invalid_output_after_revision_remains_blocked():
    agent = SequenceAgent([{}, {}])

    output, report = run_agent(agent)

    assert report["status"] == "BLOCKED"
    assert report["revision_attempts"] == 1
    assert len(agent.payloads) == 2
    assert report["initial_validation"]["status"] == "BLOCKED"


def test_demo_blocked_output_skips_retry():
    agent = SequenceAgent([{}])

    output, report = run_agent(agent, demo=True)

    assert report["status"] == "BLOCKED"
    assert report["revision_attempts"] == 0
    assert report["revision_skipped_demo"] is True
    assert len(agent.payloads) == 1
    assert output == {}



def test_noncritical_warning_does_not_trigger_revision():
    validator = HandoffValidator()

    report = validator.validate(
        stage="script",
        topic="earthquakes",
        source={"research": {"key_claims": []}},
        output={
            "title": "Earthquakes Explained",
            "narration": "Earthquakes happen when energy is released "
                         "along faults in the Earth's crust.",
        },
    )

    assert report["status"] == "WARNING"
    assert report["issues"] == []
    assert report["warnings"]


def test_manager_brief_is_locked_to_original_topic():
    from core.director import _lock_manager_brief

    brief = {
        "production_goal": (
            "Explain language diversity through biological evolution."
        ),
        "selected_pillar": "science",
        "audience": "General audience",
        "creative_principle": (
            "Show genetics and brain evolution."
        ),
        "handoff_notes": (
            "Discuss genetics and brain structure."
        ),
    }

    locked = _lock_manager_brief(
        brief,
        "Why Do Languages Around the World Differ?",
    )

    assert "Why Do Languages Around the World Differ?" in locked["production_goal"]
    assert "Why Do Languages Around the World Differ?" in locked["handoff_notes"]
    assert "unsupported explanations" in locked["creative_principle"]
    assert locked["selected_pillar"] == "science"
    assert locked["audience"] == "General audience"
