"""Regression tests for topic-overlap handoff validation.

Background: production job 20261116T143458Z (topic "Why Do Languages
Around the World Differ?") was BLOCKED at the Scriptwriter stage with
"Script narration does not contain recognizable topic keywords." The
validator matched raw topic words literally, with no inflection handling
and with the function word "around" counted as content, so a fluent,
on-topic narration could score below the 0.5 threshold.

These tests pin both halves of the fix:
* morphologically fair matching (inflections of the same lemma match),
* the gate itself is NOT weakened (off-topic narration must still BLOCK,
  and the threshold stays at half of the topic's content terms).
"""

import logging

from agents.scriptwriter import Scriptwriter
from core.director import StudioDirector, _lock_manager_brief
from core.handoff_validator import HandoffValidator, _token_variants

TOPIC = "Why Do Languages Around the World Differ?"

SCRIPT_SOURCE = {
    "research": {"key_claims": [{"claim": "Languages diverge through isolation and contact."}]},
    "fact_check": {"claim_assessments": [], "claims_that_must_not_be_used": []},
}


def make_validator():
    return HandoffValidator()


def script_report(narration, topic=TOPIC, title="Why Languages Differ"):
    return make_validator().validate(
        stage="script",
        topic=topic,
        source=SCRIPT_SOURCE,
        output={"title": title, "narration": narration},
    )


class SequenceAgent:
    def __init__(self, responses):
        self.responses = list(responses)
        self.payloads = []

    def execute(self, payload):
        self.payloads.append(dict(payload))
        return self.responses.pop(0)


# ---------------------------------------------------------------- stems

def test_token_variants_collapse_inflections():
    assert _token_variants("languages") & _token_variants("language")
    assert _token_variants("differ") & _token_variants("different")
    assert _token_variants("differ") & _token_variants("difference")
    assert _token_variants("differ") & _token_variants("differing")
    assert _token_variants("volcano") & _token_variants("volcanoes")
    assert _token_variants("category") & _token_variants("categories")


def test_topic_tokens_are_content_words_only():
    tokens = make_validator()._topic_tokens(TOPIC)
    # "why" and "the" are stop words; "do" is too short;
    # "around" is a function word that must not be required.
    assert tokens == {"languages", "world", "differ"}


# ------------------------------------------------- the reported failure

def test_fluent_on_topic_narration_passes():
    narration = (
        "Have you ever wondered why a language spoken in one valley sounds "
        "nothing like the language just over the mountain? When communities "
        "are separated, their speech changes independently: children reshape "
        "pronunciation, grammar drifts, and new words appear. Trade routes "
        "blend tongues, empires spread a prestigious dialect, and isolation "
        "preserves archaic sounds. Geography, migration, and chance write "
        "different grammars across every continent, and the same forces that "
        "shaped English shaped every language on Earth."
    )
    report = script_report(narration)
    assert report["status"] == "PASS"
    assert report["topic_overlap"]["matched"]
    assert "recognizable topic keywords" not in " ".join(report["issues"])


def test_singular_and_derivative_forms_match():
    report = script_report(
        "Why does language diverge differently across regions and cultures? "
        "Differences accumulate wherever communities live apart."
    )
    assert "recognizable topic keywords" not in " ".join(report["issues"])


def test_demo_narration_passes_the_gate():
    agent = Scriptwriter(llm=None, demo=True)
    demo = agent.demo_response({
        "idea": {"topic": TOPIC},
        "research": {},
        "fact_check": {},
        "target_words": {"min": 270, "max": 350},
    })
    report = script_report(demo["narration"], title=demo["title"])
    assert "recognizable topic keywords" not in " ".join(report["issues"])


# ------------------------------------------------ the gate is not weakened

def test_off_topic_narration_still_blocked():
    narration = (
        "Dinosaurs ruled the Earth for millions of years until the "
        "asteroid struck. Fossils show their diversity, their growth, "
        "and their long dominance of every continent."
    )
    report = script_report(narration, title="Dinosaurs")
    assert report["status"] == "BLOCKED"
    assert any(
        "recognizable topic keywords" in issue for issue in report["issues"]
    )


def test_threshold_still_requires_half_of_topic_terms():
    topic = "volcanoes earthquakes dinosaurs meteor"
    base_source = SCRIPT_SOURCE
    validator = make_validator()

    def status_for(narration):
        report = validator.validate(
            stage="script",
            topic=topic,
            source=base_source,
            output={"title": "Test", "narration": narration},
        )
        return report["status"]

    assert status_for("volcanoes and earthquakes shape the planet") == "PASS"
    assert status_for("volcanoes dominate this story entirely") == "BLOCKED"


def test_research_stage_gate_preserved():
    validator = make_validator()
    report = validator.validate(
        stage="research",
        topic=TOPIC,
        source={},
        output={
            "research_question": "Why do dinosaurs grow so large?",
            "key_claims": [{"claim": "Dinosaurs reached enormous sizes."}],
            "source_status": "candidate_not_checked",
        },
    )
    assert report["status"] == "BLOCKED"
    assert any(
        "recognizable topic keywords" in issue for issue in report["issues"]
    )


def test_earthquake_topic_regression():
    report = script_report(
        "Earthquakes happen when stress builds along geological faults "
        "until rocks suddenly move and release energy.",
        topic="earthquakes",
        title="Earthquakes Explained",
    )
    assert "recognizable topic keywords" not in " ".join(report["issues"])


# ----------------------------------------------------- feedback and reports

def test_report_carries_topic_overlap_detail():
    report = script_report(
        "Languages evolve differently across the world.",
        title="Why Languages Differ",
    )
    detail = report["topic_overlap"]
    assert detail["required"] == ["differ", "languages", "world"]
    assert set(detail["matched"]) | set(detail["missing"]) == set(detail["required"])
    assert 0.0 <= detail["ratio"] <= 1.0


def test_revision_feedback_names_missing_keywords():
    report = script_report(
        "Dinosaurs ruled the Earth for millions of years.",
        title="Dinosaurs",
    )
    feedback = HandoffValidator.revision_feedback(report)
    assert "differ" in feedback
    assert "languages" in feedback
    assert "world" in feedback


def test_revision_feedback_unchanged_when_no_overlap_detail():
    report = make_validator().validate(
        stage="manager",
        topic=TOPIC,
        source={},
        output={},
    )
    feedback = HandoffValidator.revision_feedback(report)
    assert "production_goal" in feedback


def test_script_stage_revision_recovers_with_missing_keyword_hint():
    off_topic = {
        "title": "Dinosaurs",
        "narration": (
            "Dinosaurs ruled the Earth for millions of years until the "
            "asteroid struck."
        ),
    }
    on_topic = {
        "title": "Why Languages Differ",
        "narration": (
            "Languages differ across the world because isolated communities "
            "gradually reshape their speech."
        ),
    }
    agent = SequenceAgent([off_topic, on_topic])

    director = StudioDirector.__new__(StudioDirector)
    output, report = director._execute_validated_agent(
        stage="script",
        agent_obj=agent,
        payload=dict(SCRIPT_SOURCE, target_words={"min": 270, "max": 350}),
        topic=TOPIC,
        demo=False,
        validator=make_validator(),
        logger=logging.getLogger("topic-overlap-test"),
    )

    assert report["status"] == "PASS"
    assert report["revision_attempts"] == 1
    assert report["initial_validation"]["status"] == "BLOCKED"

    retry_payload = agent.payloads[1]
    assert retry_payload["revision_attempt"] == 1
    assert "differ" in retry_payload["validation_feedback"]
    assert "world" in retry_payload["validation_feedback"]
    assert "Languages differ across the world" in output["narration"]


def test_script_stage_blocked_after_revision_stays_blocked():
    off_topic = {
        "title": "Dinosaurs",
        "narration": "Dinosaurs ruled the Earth for millions of years.",
    }
    agent = SequenceAgent([off_topic, dict(off_topic)])

    director = StudioDirector.__new__(StudioDirector)
    _, report = director._execute_validated_agent(
        stage="script",
        agent_obj=agent,
        payload=dict(SCRIPT_SOURCE, target_words={"min": 270, "max": 350}),
        topic=TOPIC,
        demo=False,
        validator=make_validator(),
        logger=logging.getLogger("topic-overlap-test"),
    )

    assert report["status"] == "BLOCKED"
    assert report["revision_attempts"] == 1
    assert len(agent.payloads) == 2


# ------------------------------------------------------- manager brief lock

def test_locked_handoff_notes_have_no_duplicated_fragment():
    locked = _lock_manager_brief(
        {
            "production_goal": "ignored",
            "selected_pillar": "science",
            "audience": "general",
        },
        TOPIC,
    )
    assert locked["handoff_notes"].count("not established facts") == 1
    assert TOPIC in locked["handoff_notes"]
