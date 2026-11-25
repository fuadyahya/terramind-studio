import json

from agents.animator import Animator


class FakeLLM:
    def __init__(self, response):
        self.response = response

    def chat_json(self, system_prompt, payload):
        assert "scene_asset_plan" in system_prompt
        assert "EVERY storyboard scene" in system_prompt
        return json.dumps(self.response)


def make_storyboard():
    return {
        "scenes": [
            {
                "scene_number": 1,
                "narration_segment": "Opening narration.",
                "visual_description": "A colorful language tree.",
                "character_action": "Mascot observes the tree.",
                "motion": "Tree branches grow.",
                "camera": "Close-up.",
            },
            {
                "scene_number": 2,
                "narration_segment": "Second narration.",
                "visual_description": "People communicating.",
                "character_action": "Mascot meets a group.",
                "motion": "People interact.",
                "camera": "Wide shot.",
            },
            {
                "scene_number": 3,
                "narration_segment": "Closing narration.",
                "visual_description": "A world map.",
                "character_action": "Mascot points at the map.",
                "motion": "Map zooms out.",
                "camera": "Top view.",
            },
        ]
    }


def test_animator_fills_missing_scenes_and_removes_duplicates():
    response = {
        "scene_count": 2,
        "scene_asset_plan": [
            {
                "scene_number": 1,
                "visual_description": "LLM enriched visual for scene one.",
                "required_assets": ["Custom tree asset"],
            },
            {
                "scene_number": 1,
                "visual_description": "Duplicate scene.",
            },
        ],
    }

    animator = Animator(llm=FakeLLM(response))
    output = animator.execute({"storyboard": make_storyboard()})

    plan = output["scene_asset_plan"]

    assert output["scene_count"] == 3
    assert len(plan) == 3
    assert [item["scene_number"] for item in plan] == [1, 2, 3]

    # Keep LLM enrichment for an existing scene.
    assert plan[0]["visual_description"] == (
        "LLM enriched visual for scene one."
    )

    # Preserve narration and fill missing scenes from the storyboard.
    assert plan[0]["narration_segment"] == "Opening narration."
    assert plan[1]["visual_description"] == "People communicating."
    assert plan[2]["visual_description"] == "A world map."

    # Every scene has required assets.
    assert all(item["required_assets"] for item in plan)


def test_animator_reconstructs_plan_when_llm_omits_it():
    response = {
        "scene_count": 0,
        "scene_asset_plan": [],
    }

    animator = Animator(llm=FakeLLM(response))
    output = animator.execute({"storyboard": make_storyboard()})

    assert output["scene_count"] == 3
    assert len(output["scene_asset_plan"]) == 3
    assert [
        item["scene_number"] for item in output["scene_asset_plan"]
    ] == [1, 2, 3]


def test_animator_preserves_existing_scene_details():
    response = {
        "scene_count": 1,
        "scene_asset_plan": [
            {
                "scene_number": 1,
                "visual_description": "Detailed cinematic tree.",
                "character_action": "Mascot waves.",
                "motion": "Branches sway gently.",
                "camera": "Slow dolly in.",
                "required_assets": ["Tree", "Mascot", "Particles"],
            }
        ],
    }

    animator = Animator(llm=FakeLLM(response))
    output = animator.execute({"storyboard": make_storyboard()})

    first = output["scene_asset_plan"][0]

    assert first["visual_description"] == "Detailed cinematic tree."
    assert first["character_action"] == "Mascot waves."
    assert first["motion"] == "Branches sway gently."
    assert first["camera"] == "Slow dolly in."
    assert first["required_assets"] == ["Tree", "Mascot", "Particles"]
