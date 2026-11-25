"""Regression tests for the VideoEditor timeline contract.

Job 20261116T171043Z failed at the editor stage with "VideoEditor
timeline does not match storyboard scene count." even though the
storyboard and animation plan both contained exactly 8 scenes. The
production path used the LLM response (not demo_response), and the
validator only compared lengths, giving the model no actionable
feedback.

Contract implemented here:
- The storyboard is the source of truth for scene identity, order, and
  duration.
- Every storyboard scene gets exactly one timeline entry; durations are
  forced to storyboard values; valid LLM editing details are kept.
- Missing/empty timelines are deterministically recovered (marked).
- Duplicates, unexpected scene numbers, and unnumbered entries are never
  silently resolved or dropped: they are preserved and BLOCKED with
  diagnostics (expected/actual counts, missing/duplicate/unexpected
  numbers).
"""

import json

import pytest

from agents.editor import VideoEditor
from core.handoff_validator import HandoffValidator


def make_storyboard(count=8):
    return {
        "scenes": [
            {
                "scene_number": index,
                "duration_seconds": 12.5 + index,
                "narration_segment": f"Narration for scene {index}.",
                "visual_description": f"Visual {index}",
            }
            for index in range(1, count + 1)
        ]
    }


def make_timeline_entry(number, duration, transition="cut", **extra):
    entry = {
        "scene_number": number,
        "duration_seconds": duration,
        "transition": transition,
    }
    entry.update(extra)
    return entry


def valid_llm_timeline(storyboard):
    return [
        make_timeline_entry(
            scene["scene_number"],
            scene["duration_seconds"],
            transition=f"transition-{scene['scene_number']}",
            notes=f"LLM editing detail {scene['scene_number']}",
        )
        for scene in storyboard["scenes"]
    ]


class FakeLLM:
    def __init__(self, response):
        self.response = response

    def chat_json(self, system_prompt, payload):
        assert "EVERY storyboard scene" in system_prompt
        return json.dumps(self.response)


def run_editor(response, storyboard_count=8):
    storyboard = make_storyboard(storyboard_count)
    editor = VideoEditor(llm=FakeLLM(response))
    output = editor.execute({
        "storyboard": storyboard,
        "script": {"narration": "placeholder"},
    })
    report = HandoffValidator().validate(
        stage="editor",
        topic="Why Do Languages Around the World Differ?",
        source={"storyboard": storyboard},
        output=output,
    )
    return output, report, storyboard


def test_full_timeline_passes():
    storyboard = make_storyboard()
    output, report, _ = run_editor({
        "timeline": valid_llm_timeline(storyboard),
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    assert report["status"] == "PASS"
    assert report["issues"] == []
    assert [e["scene_number"] for e in output["timeline"]] == list(range(1, 9))
    # Storyboard durations preserved exactly.
    assert [e["duration_seconds"] for e in output["timeline"]] == [
        s["duration_seconds"] for s in storyboard["scenes"]
    ]


def test_seven_entries_deterministically_recovered():
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)
    removed = timeline.pop(5)  # drop scene 6 from the LLM output

    output, report, _ = run_editor({
        "timeline": timeline,
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    assert report["status"] != "BLOCKED"
    assert len(output["timeline"]) == 8

    numbers = [e["scene_number"] for e in output["timeline"]]
    assert numbers == list(range(1, 9))

    # The missing scene was filled from the storyboard and marked.
    filled = next(e for e in output["timeline"] if e["scene_number"] == 6)
    assert filled["duration_seconds"] == storyboard["scenes"][5]["duration_seconds"]
    assert filled["auto_generated"] is True
    assert output["timeline_normalization"]["status"] == "REPAIRED"
    assert output["timeline_normalization"]["added_scene_numbers"] == [6]

    # LLM entries keep their details.
    first = next(e for e in output["timeline"] if e["scene_number"] == 1)
    assert first["transition"] == "transition-1"
    assert first["notes"] == "LLM editing detail 1"


def test_empty_timeline_deterministically_recovered():
    output, report, storyboard = run_editor({
        "timeline": [],
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    assert report["status"] != "BLOCKED"
    assert len(output["timeline"]) == 8
    assert [e["scene_number"] for e in output["timeline"]] == list(range(1, 9))
    assert all(
        entry["duration_seconds"] == scene["duration_seconds"]
        for entry, scene in zip(output["timeline"], storyboard["scenes"])
    )
    assert output["timeline_normalization"]["status"] == "REPAIRED"
    assert output["timeline_normalization"]["added_scene_numbers"] == list(range(1, 9))


def test_missing_timeline_key_recovered():
    output, report, _ = run_editor({
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    assert report["status"] != "BLOCKED"
    assert len(output["timeline"]) == 8


def test_duplicate_scene_numbers_blocked():
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)
    timeline[2] = make_timeline_entry(3, 999.0, transition="duplicate-of-3")
    timeline.insert(3, make_timeline_entry(3, 999.0, transition="duplicate-of-3-again"))

    output, report, _ = run_editor({
        "timeline": timeline,
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    assert report["status"] == "BLOCKED"
    joined = " ".join(report["issues"])
    assert "3" in joined
    assert "uplicate" in joined
    # Duplicates are preserved verbatim, never silently deduplicated.
    numbers = [e["scene_number"] for e in output["timeline"]]
    assert numbers.count(3) == 2


def test_entry_missing_scene_number_blocked():
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)
    del timeline[4]["scene_number"]  # entry for scene 5 loses its identity

    output, report, _ = run_editor({
        "timeline": timeline,
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    assert report["status"] == "BLOCKED"
    joined = " ".join(report["issues"]).lower()
    assert "scene_number" in joined
    # The unmappable entry was not silently dropped without a trace.
    assert output["timeline_normalization"]["dropped_unmappable_entries"] == 1
    assert output["timeline_normalization"]["status"] == "CONFLICT"


def test_unexpected_scene_number_blocked():
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)
    timeline[0] = make_timeline_entry(99, 5.0)

    output, report, _ = run_editor({
        "timeline": timeline,
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    assert report["status"] == "BLOCKED"
    joined = " ".join(report["issues"])
    assert "99" in joined
    numbers = [e["scene_number"] for e in output["timeline"]]
    assert 99 in numbers  # kept, flagged, not silently discarded


def test_out_of_order_entries_normalized_to_storyboard_order():
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)
    timeline[0], timeline[1], timeline[2] = timeline[2], timeline[0], timeline[1]

    output, report, _ = run_editor({
        "timeline": timeline,
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    numbers = [e["scene_number"] for e in output["timeline"]]
    assert numbers == list(range(1, 9))
    assert output["timeline_normalization"]["reordered"] is True
    assert report["status"] != "BLOCKED"
    # Valid editing details survive reordering.
    assert all("transition" in e for e in output["timeline"] if not e.get("auto_generated"))


def test_llm_durations_overridden_with_storyboard_values():
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)
    for entry in timeline:
        entry["duration_seconds"] = 999.0

    output, report, _ = run_editor({
        "timeline": timeline,
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    assert [e["duration_seconds"] for e in output["timeline"]] == [
        s["duration_seconds"] for s in storyboard["scenes"]
    ]
    assert report["status"] != "BLOCKED"
    assert output["timeline_normalization"]["duration_override_scene_numbers"] == list(range(1, 9))


def test_llm_transition_and_editing_details_preserved():
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)
    timeline[3]["transition"] = "wipe-left"
    timeline[3]["subtitle_priority"] = "high"
    timeline[3]["overlay"] = "lower-third"

    output, report, _ = run_editor({
        "timeline": timeline,
        "subtitles": {},
        "audio_mix": {},
        "export_settings": {},
        "missing_assets": [],
    })

    fourth = output["timeline"][3]
    assert fourth["transition"] == "wipe-left"
    assert fourth["subtitle_priority"] == "high"
    assert fourth["overlay"] == "lower-third"


def test_validator_reports_expected_actual_and_missing():
    """Direct validator call: diagnostics must name counts and scene numbers."""
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)[:6]  # scenes 1-6 only

    report = HandoffValidator().validate(
        stage="editor",
        topic="Why Do Languages Around the World Differ?",
        source={"storyboard": storyboard},
        output={"timeline": timeline},
    )

    assert report["status"] == "BLOCKED"
    joined = " ".join(report["issues"])
    assert "expected 8" in joined
    assert "got 6" in joined
    assert "[7, 8]" in joined


def test_validator_blocks_duration_mismatch():
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)
    timeline[0]["duration_seconds"] = 1.0  # storyboard says otherwise

    report = HandoffValidator().validate(
        stage="editor",
        topic="Why Do Languages Around the World Differ?",
        source={"storyboard": storyboard},
        output={"timeline": timeline},
    )

    assert report["status"] == "BLOCKED"
    assert any("duration_seconds mismatch for scene 1" in i for i in report["issues"])


def test_validator_blocks_duplicate_without_normalization():
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)
    timeline[7] = make_timeline_entry(1, 1.0)  # duplicate of scene 1

    report = HandoffValidator().validate(
        stage="editor",
        topic="Why Do Languages Around the World Differ?",
        source={"storyboard": storyboard},
        output={"timeline": timeline},
    )

    assert report["status"] == "BLOCKED"
    joined = " ".join(report["issues"])
    assert "Duplicate scene_number" in joined
    assert "1" in joined


def test_demo_response_still_valid():
    storyboard = make_storyboard()
    editor = VideoEditor(demo=True)
    output = editor.execute({
        "storyboard": storyboard,
        "audio_report": {},
    })

    report = HandoffValidator().validate(
        stage="editor",
        topic="Why Do Languages Around the World Differ?",
        source={"storyboard": storyboard},
        output=output,
    )

    assert report["status"] == "PASS"
    assert [e["scene_number"] for e in output["timeline"]] == list(range(1, 9))


def test_revision_feedback_contains_diagnostics():
    """The single allowed revision must receive actionable numbers."""
    storyboard = make_storyboard()
    timeline = valid_llm_timeline(storyboard)[:6]

    report = HandoffValidator().validate(
        stage="editor",
        topic="Why Do Languages Around the World Differ?",
        source={"storyboard": storyboard},
        output={"timeline": timeline},
    )

    feedback = HandoffValidator.revision_feedback(report)
    assert "7" in feedback
    assert "8" in feedback
    assert "scene_number" in feedback or "scene" in feedback
