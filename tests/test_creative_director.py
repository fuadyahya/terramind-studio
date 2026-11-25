import json

from agents.creative_director import CreativeDirector


class FakeLLM:
    def chat_json(self, system_prompt, payload):
        # Simulate an LLM that paraphrases or omits parts of the script.
        return json.dumps({
            "visual_style": "Stylized 3D cartoon",
            "mascot_bible": {},
            "scenes": [
                {
                    "scene_number": 1,
                    "duration_seconds": 20,
                    "narration_segment": "A rewritten opening sentence.",
                    "visual_description": "A mountain landscape.",
                },
                {
                    "scene_number": 2,
                    "duration_seconds": 20,
                    "narration_segment": "A shortened conclusion.",
                    "visual_description": "People communicating.",
                },
            ],
            "continuity_rules": [],
        })


def normalize(text):
    return " ".join(str(text).lower().split())


def test_creative_director_preserves_complete_script_verbatim():
    narration = (
        "Imagine a world with many languages. "
        "People migrated across continents. "
        "Communities developed different ways of speaking. "
        "Trade connected distant populations. "
        "Languages continued to change over time. "
        "That is why linguistic diversity exists."
    )

    payload = {
        "script": {"narration": narration},
        "idea": {"topic": "Why do languages differ?"},
    }

    director = CreativeDirector(llm=FakeLLM())
    output = director.execute(payload)

    combined = " ".join(
        scene["narration_segment"]
        for scene in output["scenes"]
    )

    assert normalize(combined) == normalize(narration)
    assert "A rewritten opening sentence." not in combined
    assert len(output["scenes"]) == 2


def test_creative_director_preserves_sentence_order():
    narration = (
        "First sentence. Second sentence. "
        "Third sentence. Fourth sentence."
    )

    payload = {"script": {"narration": narration}}

    output = CreativeDirector._preserve_script_narration(
        {
            "scenes": [
                {"narration_segment": "wrong"},
                {"narration_segment": "also wrong"},
            ]
        },
        payload,
    )

    assert output["scenes"][0]["narration_segment"] == (
        "First sentence. Second sentence."
    )
    assert output["scenes"][1]["narration_segment"] == (
        "Third sentence. Fourth sentence."
    )


def test_extra_scenes_do_not_duplicate_narration():
    narration = "First sentence. Second sentence."

    output = CreativeDirector._preserve_script_narration(
        {
            "scenes": [
                {"narration_segment": "wrong"},
                {"narration_segment": "wrong"},
                {"narration_segment": "wrong"},
            ]
        },
        {"script": {"narration": narration}},
    )

    assert output["scenes"][2]["narration_segment"] == ""
    combined = " ".join(
        scene["narration_segment"] for scene in output["scenes"]
    )
    assert normalize(combined) == normalize(narration)
