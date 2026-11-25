"""Compact Storyboard (Creative Director) regression tests.

Job 20261116T201911Z: Scriptwriter passed after 8492b88, but the
Creative Director was cut off at num_predict=1600 ("LLMTruncatedError").
Verified during the audit: the model was asked to reproduce the full
script narration a second time inside narration_segment (~350-475 tokens,
then overwritten deterministically by _preserve_script_narration), with
uncapped field verbosity and 6-8 scenes. These tests pin the compact
contract: the narration never leaves the process, the output is bounded,
and downstream Animator/Editor receive exactly the storyboard they need.
"""

import json

import pytest

from agents.animator import Animator
from agents.creative_director import CreativeDirector
from agents.editor import VideoEditor
from core.handoff_validator import HandoffValidator
from core.llm import LLMTruncatedError
from core.utils import optional_float, optional_int

TOPIC = "Why Do Languages Around the World Differ?"
NARRATION = (
    "Why do languages differ around the world? Every society develops its own way of speaking. "
    "History and migration shape every dialect. Contact between communities mixes vocabulary. "
    "Geography separates speakers and accelerates change. Climate and diet leave fingerprints. "
    "Trade carries words far beyond their homeland. No language is primitive. Every language is complete. "
    "That is why the world sounds so varied."
)
SCENES_OUT = 6
TARGET = 80.0


def make_payload(**overrides):
    payload = {
        "idea": {
            "topic": TOPIC,
            "working_title": "Why Do Languages Differ?",
            "rationale": "extra scout context the visuals never use",
        },
        "script": {
            "title": "Why Do Languages Differ?",
            "hook": "Why does the world sound so different?",
            "narration": NARRATION,
            "closing_line": "Every language is a complete map of thought.",
            "word_count": len(NARRATION.split()),
            "pronunciation_notes": ["ephemeral", "typological"],
            "measured_word_count": len(NARRATION.split()),
            "target_word_range": [185, 218],
            "word_count_in_range": True,
        },
        "target_duration_seconds": TARGET,
        "target_duration_min_seconds": 75,
        "target_duration_max_seconds": 85,
        "visual_style": "cinematic_scientific_motion",
    }
    payload.update(overrides)
    return payload


def llm_scene(scene_number, duration):
    return {
        "scene_number": scene_number,
        "duration_seconds": duration,
        "visual_description": f"Speakers exchanging symbols on a map {scene_number}.",
        "character_action": "Mascot points at the map.",
        "camera": "medium shot, push-in",
        "motion": "symbols drift inward",
        "sound_effect": "soft chime",
    }


def make_llm_response(scenes=None, total=TARGET):
    if scenes is None:
        per_scene = round(total / SCENES_OUT, 2)
        scenes = [llm_scene(i + 1, per_scene) for i in range(SCENES_OUT)]
    return {
        "visual_style": "Flat 2D motion graphics, bold shapes, limited palette.",
        "mascot_bible": {"character": "Rounded explorer mascot, big head, simple outfit."},
        "scenes": scenes,
        "continuity_rules": ["Keep mascot design in every scene."],
    }


class FakeLLM:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def set_agent_context(self, role):
        self.role = role

    def chat_json(self, system_prompt, payload):
        self.calls.append({
            "system_prompt": system_prompt,
            "payload": payload,
        })
        if self.error is not None:
            raise self.error
        return json.dumps(self.response)


def run_compact(response=None, error=None, payload=None):
    llm = FakeLLM(response=response, error=error)
    agent = CreativeDirector(llm=llm)
    result = agent.execute(payload or make_payload())
    return result, llm


def normalize(text):
    return " ".join(str(text).lower().split())


# 1 + 6. Compact valid output, required fields, no narration regeneration.
def test_compact_valid_storyboard_end_to_end():
    output, llm = run_compact(make_llm_response())

    assert len(output["scenes"]) == SCENES_OUT
    assert output["schema_issues"] == []

    # The LLM was never asked to reproduce the narration, and the prompt
    # tells it so; the output contains no narration_segment at reply time.
    assert "narration_segment" in llm.calls[0]["system_prompt"]
    assert "Do NOT output narration_segment" in llm.calls[0]["system_prompt"]

    combined = " ".join(s["narration_segment"] for s in output["scenes"])
    assert normalize(combined) == normalize(NARRATION)


def test_required_scene_fields_present_and_typed():
    output, _ = run_compact(make_llm_response())

    for scene in output["scenes"]:
        assert optional_int(scene["scene_number"]) is not None
        assert optional_float(scene["duration_seconds"]) > 0
        for field in (
            "narration_segment",
            "visual_description",
            "character_action",
            "camera",
            "motion",
            "sound_effect",
        ):
            assert str(scene.get(field, "")).strip(), field


# 2 + 3. Scene count and ordering are corrected deterministically.
def test_scene_ordering_and_renumbering():
    scenes = [llm_scene(40 - i, 20) for i in range(SCENES_OUT)]  # 40..35
    output, _ = run_compact(make_llm_response(scenes=scenes))

    assert [s["scene_number"] for s in output["scenes"]] == [1, 2, 3, 4, 5, 6]
    assert any("renumbered" in issue for issue in output["schema_issues"])

    # Narration order follows the storyboard order.
    segments = [s["narration_segment"] for s in output["scenes"]]
    joined = " ".join(segments)
    assert normalize(joined) == normalize(NARRATION)
    assert segments[0].startswith("Why do languages differ around the world?")


def test_scene_count_preserved():
    output, _ = run_compact(make_llm_response())
    assert len(output["scenes"]) == SCENES_OUT


# 4 + 5. Durations are valid and consistent with the target.
def test_durations_sum_to_target_duration():
    scenes = [llm_scene(i + 1, 10) for i in range(SCENES_OUT)]  # 60s != 115s
    output, _ = run_compact(make_llm_response(scenes=scenes))

    durations = [s["duration_seconds"] for s in output["scenes"]]
    assert all(d > 0 for d in durations)
    assert abs(sum(durations) - TARGET) < 0.05


def test_duration_last_scene_absorbs_remainder():
    scenes = [llm_scene(i + 1, 19) for i in range(SCENES_OUT)]  # 114s
    output, _ = run_compact(make_llm_response(scenes=scenes))
    total = sum(s["duration_seconds"] for s in output["scenes"])
    assert abs(total - TARGET) < 0.05


def test_invalid_duration_is_repaired_not_fabricated_as_text():
    scenes = [llm_scene(i + 1, 19) for i in range(SCENES_OUT)]
    scenes[2]["duration_seconds"] = "soon"
    output, _ = run_compact(make_llm_response(scenes=scenes))
    total = sum(s["duration_seconds"] for s in output["scenes"])
    assert all(s["duration_seconds"] > 0 for s in output["scenes"])
    assert abs(total - TARGET) < 0.05
    assert any("duration_seconds invalid" in issue for issue in output["schema_issues"])


# 6. Malformed fields are recorded, never silently invented.
def test_missing_creative_fields_are_recorded_not_invented():
    scenes = [llm_scene(i + 1, TARGET / SCENES_OUT) for i in range(SCENES_OUT)]
    del scenes[1]["visual_description"]
    scenes[3]["camera"] = ""
    scenes[4]["motion"] = None
    output, _ = run_compact(make_llm_response(scenes=scenes))

    issues = output["schema_issues"]
    assert any("visual_description" in issue for issue in issues)
    assert any("camera" in issue for issue in issues)
    assert any("motion" in issue for issue in issues)
    assert output["scenes"][1]["visual_description"] == ""


# 7 + 11. Truncated output rejected; exactly one LLM call, no retry loop.
def test_truncated_generation_rejected_without_retry():
    llm = FakeLLM(error=LLMTruncatedError(
        "Ollama stopped at the num_predict=1600 generation limit after 1600 tokens."
    ))
    with pytest.raises(LLMTruncatedError):
        CreativeDirector(llm=llm).execute(make_payload())
    assert len(llm.calls) == 1


def test_exactly_one_llm_call_per_storyboard():
    _, llm = run_compact(make_llm_response())
    assert len(llm.calls) == 1


def test_compact_payload_omits_script_telemetry_and_scout_brief():
    _, llm = run_compact(make_llm_response())
    payload = llm.calls[0]["payload"]

    assert "idea" not in payload
    assert "script" not in payload
    assert "pronunciation_notes" not in json.dumps(payload)
    assert "measured_word_count" not in json.dumps(payload)
    assert payload["narration"] == NARRATION
    assert payload["target_duration_seconds"] == TARGET


# Validator: compact storyboard passes the handoff gate; malformed output
# surfaces warnings without faking a pass.
def test_handoff_validator_accepts_compact_storyboard():
    output, _ = run_compact(make_llm_response())

    report = HandoffValidator().validate(
        stage="storyboard",
        topic=TOPIC,
        source={"script": {"narration": NARRATION}},
        output=output,
    )

    assert report["status"] == "PASS"
    assert report["issues"] == []


def test_handoff_validator_surfaces_schema_issues_as_warnings():
    scenes = [llm_scene(i + 1, TARGET / SCENES_OUT) for i in range(SCENES_OUT)]
    scenes[0]["visual_description"] = ""
    output, _ = run_compact(make_llm_response(scenes=scenes))

    report = HandoffValidator().validate(
        stage="storyboard",
        topic=TOPIC,
        source={"script": {"narration": NARRATION}},
        output=output,
    )

    assert report["status"] == "WARNING"
    assert any(
        "Creative Director schema" in warning
        for warning in report["warnings"]
    )
    assert report["issues"] == []


def test_handoff_validator_blocks_tampered_narration():
    output, _ = run_compact(make_llm_response())
    output["scenes"][0]["narration_segment"] = "Completely rewritten opening."

    report = HandoffValidator().validate(
        stage="storyboard",
        topic=TOPIC,
        source={"script": {"narration": NARRATION}},
        output=output,
    )

    assert report["status"] == "BLOCKED"


# 8 + 9. Downstream agents read the compact storyboard correctly.
def test_animator_covers_every_compact_scene():
    storyboard, _ = run_compact(make_llm_response())

    animator_llm = FakeLLM(response={
        "renderer": "Blender Eevee",
        "output_format": "MP4 / H.264",
        "scene_asset_plan": [
            {"scene_number": i + 1, "required_assets": [f"asset-{i + 1}"]}
            for i in range(SCENES_OUT)
        ],
    })
    animator = Animator(llm=animator_llm)
    animation = animator.execute({"storyboard": storyboard, "settings": {}})

    assert animation["scene_count"] == len(storyboard["scenes"])
    plan = animation["scene_asset_plan"]
    assert [item["scene_number"] for item in plan] == [
        scene["scene_number"] for scene in storyboard["scenes"]
    ]
    # Animator inherits the deterministic narration segments.
    assert [item["narration_segment"] for item in plan] == [
        scene["narration_segment"] for scene in storyboard["scenes"]
    ]


def test_editor_timeline_matches_compact_storyboard_verbatim():
    storyboard, _ = run_compact(make_llm_response())

    editor_llm = FakeLLM(response={
        "timeline": [
            {"scene_number": scene["scene_number"], "transition": "cut"}
            for scene in storyboard["scenes"]
        ],
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })
    editor = VideoEditor(llm=editor_llm)
    edit_plan = editor.execute({
        "storyboard": storyboard,
        "script": {"narration": NARRATION},
        "voice_plan": {},
    })

    timeline = edit_plan["timeline"]
    assert [
        entry["scene_number"] for entry in timeline
    ] == [scene["scene_number"] for scene in storyboard["scenes"]]
    assert [
        entry["duration_seconds"] for entry in timeline
    ] == [scene["duration_seconds"] for scene in storyboard["scenes"]]
