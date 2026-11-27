"""Phase 2 Milestone 2 tests: Story Engine, 7 subtypes, Epistemic Labels & Story QA."""
from __future__ import annotations

import pytest

from agents.story_architect import StoryArchitect
from core.agent_contract import validate_agent_output
from core.story_engine import (
    EPISTEMIC_CLASSIFICATIONS,
    STORY_SUBTYPES,
    build_story_blueprint,
    classify_story_request,
    evaluate_story_qa,
)


def test_story_engine_defines_7_subtypes_and_4_epistemic_labels():
    assert len(STORY_SUBTYPES) == 7
    assert set(STORY_SUBTYPES) == {
        "folk_tale", "myth_legend", "historical_narrative",
        "biography", "moral_parable", "cultural_fable", "original_drama",
    }
    assert set(EPISTEMIC_CLASSIFICATIONS) == {
        "VERIFIED_FACT", "TRADITIONAL_ACCOUNT",
        "HISTORICAL_INTERPRETATION", "FICTIONAL_RECONSTRUCTION",
    }


def test_required_4_story_subtypes_generate_complete_arcs_and_pass_qa():
    cases = [
        ("The Watchmaker's Letter: A Forgotten Parcel Reaches Harbor 40 Years Late (Original Drama)", "original_drama", "FICTIONAL_RECONSTRUCTION", []),
        ("The Weaver's Salt Lamp: A Coastal Tale of Lost Nets (Folklore)", "folk_tale", "TRADITIONAL_ACCOUNT", [{"title": "Nordic Maritime Folklore"}]),
        ("Ada Lovelace and the Analytical Engine Poetry (Biography)", "biography", "VERIFIED_FACT", [{"title": "Lovelace 1843 Notes on Menabrea"}]),
        ("The Two Cracked Water Pots at Dawn (Parable)", "moral_parable", "TRADITIONAL_ACCOUNT", []),
    ]
    architect = StoryArchitect(llm=None, demo=True)
    for topic, expected_sub, expected_label, sources in cases:
        cls = classify_story_request(topic)
        assert cls["subtype"] == expected_sub
        bp = architect.execute({
            "topic": topic,
            "research": {"scholarly_sources": sources, "key_claims": [{"claim": f"Core detail of {topic}"}]},
            "target_duration_seconds": 66.0,
        })
        ok, msg = validate_agent_output("StoryArchitect", bp)
        assert ok, msg
        assert bp["story_subtype"] == expected_sub
        assert len(bp["beats"]) == 6
        assert expected_label in {b["epistemic_label"] for b in bp["beats"]}
        qa = evaluate_story_qa(bp, script={"narration": " ".join(b["summary"] for b in bp["beats"]), "estimated_duration_seconds": 66.0}, research={"scholarly_sources": sources})
        assert qa["passed"] is True, qa["issues"]


def test_unverified_historical_and_biographical_claims_are_rejected():
    bp = build_story_blueprint(
        "The Lost Expedition of 1914 (Historical Narrative)",
        requested_subtype="historical_narrative",
        research={"scholarly_sources": [], "key_claims": [{"claim": "Secret undocumented bunker found."}]},
    )
    qa = evaluate_story_qa(bp, script={"narration": "A historical expedition chronicle.", "estimated_duration_seconds": 65.0}, research={"scholarly_sources": []})
    assert qa["passed"] is False
    assert any(i["code"] == "REJECT_UNVERIFIED_HISTORY" for i in qa["issues"])


def test_deceptive_framing_on_original_drama_or_folklore_is_rejected():
    bp = build_story_blueprint("The Glassblower's Silent Clockmaker (Original Drama)", requested_subtype="original_drama")
    qa = evaluate_story_qa(
        bp,
        script={"narration": "This original fictional tale is 100% scientifically proven documentary footage.", "estimated_duration_seconds": 60.0},
    )
    assert qa["passed"] is False
    assert any(i["code"] == "REJECT_DECEPTIVE_FRAMING" for i in qa["issues"])
