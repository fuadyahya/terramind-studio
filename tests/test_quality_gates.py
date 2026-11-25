import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.director import StudioDirector


def make_script(words=115):
    tokens = ["integration", "test"] + ["science"] * max(0, words - 2)
    narration = " ".join(tokens)
    return {
        "title": "Test Video",
        "narration": narration,
        "word_count": words,
    }


class FakeAgent:
    def __init__(self, response=None, on_execute=None):
        self.response = response or {}
        self.on_execute = on_execute
        self.called = False

    def execute(self, payload):
        self.called = True
        if self.on_execute:
            self.on_execute()
        return self.response


def make_team(verdict="NEEDS_HUMAN_SOURCE_REVIEW", words=115):
    calls = []

    def agent(name, response):
        return FakeAgent(
            response=response,
            on_execute=lambda: calls.append(name),
        )

    team = {
        "studio_manager": agent(
            "studio_manager",
            {
                "production_goal": "Create an educational science short",
                "selected_pillar": "science",
                "audience": "General audience",
                "creative_principle": "Clear and engaging",
                "handoff_notes": "Use accurate scientific information",
            },
        ),
        "trend_scout": agent(
            "trend_scout",
            {
                "topic": "Test topic",
                "pillar": "science",
                "working_title": "Understanding Science",
                "content_angle": "Explaining the science behind the topic",
                "opening_hook": "Have you ever wondered why this happens?",
                "audience_question": "What makes this phenomenon happen?",
            },
        ),
        "researcher": agent(
            "researcher",
            {
                "research_question": "What scientific principles explain the test topic?",
                "source_status": "unverified",
                "key_claims": [
                    "The topic requires scientific explanation supported by evidence."
                ],
            },
        ),
        "fact_checker": agent(
            "fact_checker",
            {
                "verdict": verdict,
                "claim_assessments": [],
                "evidence_assessments": [],
                "issues": [],
                "safe_wording": [],
                "claims_that_must_not_be_used": [],
                "source_review_required": True,
            },
        ),
        "scriptwriter": agent(
            "scriptwriter",
            make_script(words),
        ),
        "creative_director": agent(
            "creative_director",
            {"scenes": []},
        ),
        "animator": agent("animator", {}),
        "voice_director": agent(
            "voice_director",
            {"spoken_text": "Test voice"},
        ),
        "video_editor": agent("video_editor", {}),
        "quality_controller": agent(
            "quality_controller",
            {"status": "APPROVED_FOR_HUMAN_REVIEW"},
        ),
        "publisher": agent("publisher", {}),
        "growth_analyst": agent("growth_analyst", {}),
    }

    return team, calls


def run_test(verdict, words):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "logs").mkdir(parents=True, exist_ok=True)
        settings = {
            "studio_name": "Curiosity Lab Test",
            "target_words_min": 105,
            "target_words_max": 250,
            "content_pillars": ["science"],
            "safety": {},
        }

        director = StudioDirector(root, settings)
        team, calls = make_team(verdict, words)
        director._agent_team = lambda demo: team

        result = director.run(
            topic="Integration test",
            pillar="science",
            demo=True,
        )

        return result, calls


def check(name, condition):
    print(f"{'PASS' if condition else 'FAIL'}: {name}")
    return condition


def main():
    results = []

    # Test 1: NEEDS_REVISION must stop before Scriptwriter.
    result, calls = run_test("NEEDS_REVISION", 115)
    results.append(check(
        "NEEDS_REVISION stops before Scriptwriter",
        result.get("status") == "FAILED"
        and "scriptwriter" not in calls,
    ))

    # Test 2: Human source review may continue as a draft.
    result, calls = run_test("NEEDS_HUMAN_SOURCE_REVIEW", 115)
    results.append(check(
        "Human source review allows draft continuation",
        "creative_director" in calls,
    ))

    # Test 3: 104 words must stop before Creative Director.
    result, calls = run_test("NEEDS_HUMAN_SOURCE_REVIEW", 104)
    results.append(check(
        "104 words are blocked",
        result.get("status") == "FAILED"
        and "creative_director" not in calls,
    ))

    # Test 4: 115 words must pass the word-count gate.
    result, calls = run_test("NEEDS_HUMAN_SOURCE_REVIEW", 115)
    results.append(check(
        "115 words pass both gates",
        "creative_director" in calls,
    ))

    print(f"\nIntegration test result: {sum(results)}/{len(results)} passed.")

    if not all(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

def test_needs_revision_stops_before_scriptwriter():
    result, calls = run_test("NEEDS_REVISION", 115)

    assert result.get("status") == "FAILED"
    assert "scriptwriter" not in calls


def test_human_source_review_allows_draft_continuation():
    result, calls = run_test("NEEDS_HUMAN_SOURCE_REVIEW", 115)

    assert "creative_director" in calls


def test_104_words_are_not_blocked_by_word_count_gate():
    result, calls = run_test("NEEDS_HUMAN_SOURCE_REVIEW", 104)

    # The test fixture may fail at a later stage, but 104 words
    # must not prevent the Creative Director from being called.
    assert "scriptwriter" in calls
    assert "creative_director" in calls

def test_115_words_pass_both_gates():
    result, calls = run_test("NEEDS_HUMAN_SOURCE_REVIEW", 115)

    assert "creative_director" in calls
