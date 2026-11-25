"""Tests for General Audience Storytelling, Pocket TTS Controls & Screening Room UX.

Covers Part 10.3 & 10.4 requirements:
  - General-audience readability screening:
      * Flags cliché openings ("Have you ever wondered...", "Did you know...", "In this video...").
      * Flags unexplained specialist technical jargon and unexplained acronyms.
      * Recognizes inline plain-language explanations of technical terms.
      * Flags overly long (>26-word) spoken sentences.
      * Always reports `requires_human_listening_review = True`.
  - Scriptwriter outputs rich structured artifact fields (`central_question`, `target_audience`,
    `narrative_angle`, `estimated_duration_seconds`, `segments`, `delivery_intentions`,
    `evidence_references`, `readability_report`).
  - Pocket TTS AudioEngine passes ONLY verified supported CLI flags
    (`--temperature`, `--eos-threshold`, `--frames-after-eos`, `--sampler-decode-steps`)
    and NEVER invents unsupported emotion flags.
  - Spoken text preprocessing expands units (`km/h`, `°C`, `CO2`, `m/s`) and pronunciation
    notes cleanly for TTS without altering display subtitles.
  - Topic Radar evaluates 90-second feasibility & general-audience appeal honestly.
  - Screening Room `/api/episodes/<job_id>/review` surfaces `failure_diagnostics`,
    `duration_telemetry`, `readability_report`, and narration audio take URLs.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from agents.scriptwriter import Scriptwriter
from agents.voice_director import VoiceDirector
from core.storytelling import (
    build_script_segments,
    evaluate_readability,
    expand_spoken_text,
    infer_segment_delivery,
)
from core.utils import write_json
from integrations.audio_engine import AudioEngine
from production.water import site as water_site
from production.water.topic_radar import score_topic_candidate


def test_readability_detects_cliche_jargon_acronyms_and_long_sentences():
    dense_script = (
        "Have you ever wondered why mirages appear in hot deserts? "
        "In this video, we examine how anisotropic refractive index shifts and "
        "adiabatic perturbations measured by LIDAR and MODIS satellites alter optical "
        "ray propagation across extraordinarily wide desert plains during intense midday "
        "solar irradiance when thermal boundary layers destabilize continuously over hours."
    )
    rep = evaluate_readability(dense_script, title="Mirages", hook="Have you ever wondered why mirages appear?")
    assert rep["cliche_opening_detected"] is True
    assert "have_you_ever_wondered" in rep["cliche_matches"]
    assert "refractive index" in rep["unexplained_technical_terms"]
    assert "anisotropic" in rep["unexplained_technical_terms"]
    assert "LIDAR" in rep["unexplained_acronyms"]
    assert "MODIS" in rep["unexplained_acronyms"]
    assert len(rep["overly_long_sentences"]) >= 1
    assert rep["requires_human_listening_review"] is True


def test_readability_rewards_clear_general_audience_storytelling():
    accessible_script = (
        "Drive down a baking desert highway at noon and a shimmering blue pool suddenly appears ahead. "
        "Step closer, and the water vanishes. You did not hallucinate it—your eyes really saw light. "
        "Hot sand heats a thin cushion of air right above the road, making it thinner than the cooler air above. "
        "Light travels slightly faster through warm air, a property physicists call refractive index—basically "
        "how strongly air bends a beam of light. Because the air gets warmer near the ground, rays from the "
        "blue sky curve gently upward into your eyes. Your brain assumes light travels in straight lines, "
        "so it projects that patch of sky onto the road like a puddle. Rising ripples of warm air make "
        "the patch shimmer like wind on water. What looks like an oasis is actually a mirror made of air."
    )
    rep = evaluate_readability(accessible_script, title="Desert Mirages")
    assert rep["cliche_opening_detected"] is False
    assert rep["unexplained_technical_terms"] == []
    assert rep["unexplained_acronyms"] == []
    assert rep["readability_grade"] == "ACCESSIBLE"
    assert rep["plain_language_score"] >= 85.0


def test_spoken_text_expansion_and_pronunciation_notes():
    display_text = "Sand reaches 65 °C while winds hit 40 km/h and CO2 stays low near mirages."
    spoken = expand_spoken_text(
        display_text,
        pronunciation_notes=["mirages: mih-RAH-jiz"],
    )
    assert "65 degrees Celsius" in spoken
    assert "40 kilometers per hour" in spoken
    assert "carbon dioxide" in spoken
    assert "mih-RAH-jiz" in spoken
    # Original display string remains untouched
    assert "°C" in display_text
    assert "km/h" in display_text


def test_audio_engine_passes_only_verified_pocket_tts_cli_flags(tmp_path):
    engine = AudioEngine(
        voice="alba",
        temperature=0.46,
        eos_threshold=-4.0,
        frames_after_eos=4,
        sampler_decode_steps=1,
    )
    engine._pocket_tts_cli = "/fake/bin/pocket-tts"
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = list(cmd)
        out_idx = cmd.index("--output-path") + 1
        Path(cmd[out_idx]).write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt ")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    out_wav = tmp_path / "take1.wav"
    with patch("integrations.audio_engine.subprocess.run", side_effect=fake_run), \
         patch.object(AudioEngine, "_probe_duration", return_value=12.5):
        metrics = engine.generate_wav(
            "Light bends upward across warm desert air.",
            out_wav,
            temperature=0.50,
            eos_threshold=-4.0,
            frames_after_eos=5,
        )

    assert metrics.success is True
    cmd = captured["cmd"]
    assert cmd[cmd.index("--temperature") + 1] == "0.5"
    assert cmd[cmd.index("--eos-threshold") + 1] == "-4.0"
    assert cmd[cmd.index("--frames-after-eos") + 1] == "5"
    assert cmd[cmd.index("--sampler-decode-steps") + 1] == "1"
    # No fabricated emotion CLI flags
    assert "--emotion" not in cmd
    assert "--style" not in cmd


def test_delivery_intentions_and_voice_director_honesty():
    d_open = infer_segment_delivery(1, 6, "A shimmering blue puddle floats across dry sand.")
    d_close = infer_segment_delivery(6, 6, "What looks like water is simply bent light from the sky.")
    assert d_open["intention"] == "curious"
    assert d_close["intention"] == "calm_conclusion"
    assert d_open["tts_controls"]["temperature"] != d_close["tts_controls"]["temperature"]
    assert "no native emotion" in d_open["engine_honesty_note"].lower()

    vd = VoiceDirector(demo=True)
    out = vd._preserve_script_narration(
        {"voice_profile": "Warm storyteller"},
        {"script": {"narration": "Sentence one. Sentence two. Sentence three.", "duration_target_seconds": 80}},
    )
    assert out["direction_is_guidance_only"] is True
    assert out["pocket_tts_capabilities"]["native_emotion_tags_supported"] is False
    assert len(out["segment_delivery_plan"]) >= 1


def test_scriptwriter_demo_outputs_structured_storytelling_contract():
    sw = Scriptwriter(demo=True)
    res = sw.execute({
        "topic": "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
        "idea": {"topic": "Why Do Desert Mirages Look Like Shimmering Pools of Water?"},
        "target_duration_seconds": 80,
    })
    for key in (
        "title", "central_question", "target_audience", "narrative_angle",
        "estimated_duration_seconds", "narration", "segments",
        "evidence_references", "pronunciation_notes", "delivery_intentions",
        "closing_line", "readability_report",
    ):
        assert key in res
    assert res["hard_duration_limit_seconds"] == 90.0
    assert res["estimated_duration_seconds"] <= 90.0
    assert res["readability_report"]["cliche_opening_detected"] is False


def test_topic_radar_evaluates_90s_feasibility_and_unknown_evidence_honestly():
    good = score_topic_candidate(
        {
            "title": "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
            "narrative_angle": "Highway illusion -> hot air layer -> bent sky light -> shimmering oasis",
            "visual_potential": 94,
            "source_quality": 95,
            "educational_value": 93,
            "production_feasibility": 95,
            "novelty_base": 90,
            "source_refs": ["Journal of Atmospheric Optics", "NASA Earth Observatory"],
        },
        existing_topics=[],
    )
    assert good["duration_90s_feasibility"] >= 85.0
    assert good["general_audience_appeal"] >= 90.0
    assert good["production_ready"] is True
    assert good["trend_status"] == "UNAVAILABLE"

    unknown_evidence = score_topic_candidate(
        {
            "title": "Unsourced Speculative Mystery",
            "narrative_angle": "A -> B -> C",
            "visual_potential": 80,
            "source_quality": 50,
            "educational_value": 70,
            "production_feasibility": 85,
            "novelty_base": 80,
            "source_refs": [],
        },
        existing_topics=[],
    )
    assert unknown_evidence["production_ready"] is False


def test_screening_room_review_api_exposes_diagnostics_telemetry_and_audio_takes():
    with tempfile.TemporaryDirectory() as td:
        jobs_root = Path(td)
        job_id = "20261123T050000Z_mirage_review_test"
        folder = jobs_root / job_id
        (folder / "takes").mkdir(parents=True)
        (folder / "takes" / "take1.wav").write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
        write_json(folder / "status.json", {
            "job_id": job_id,
            "topic": "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
            "status": "FAILED",
            "stages": [],
            "artifacts": {"take1": "takes/take1.wav"},
        })
        write_json(folder / "error.json", {
            "stage": "fact_check",
            "type": "INSUFFICIENT_EVIDENCE",
            "failure_category": "SOURCE_RETRIEVAL_FAILURE",
            "message": "Zero verified claims after bounded recovery.",
            "is_research_failure": True,
            "affected_claims": ["Mirages bend light."],
            "missing_evidence": ["No atmospheric optics abstract retrieved."],
            "recommended_recovery_action": "Run targeted optics search.",
        })
        write_json(folder / "04_script.json", {
            "title": "Desert Mirages",
            "estimated_duration_seconds": 81.4,
            "readability_report": {"plain_language_score": 92.0, "readability_grade": "ACCESSIBLE"},
        })
        write_json(folder / "episode.json", {
            "topic": "Why Do Desert Mirages Look Like Shimmering Pools of Water?",
            "scenes": [{"title": "Opening", "narration": "A shimmering puddle floats over hot sand."}],
            "takes": ["takes/take1.wav"],
        })
        write_json(folder / "production_report.json", {
            "duration_seconds": 82.5,
            "hard_duration_limit_seconds": 90.0,
        })

        with patch.object(water_site, "JOBS", jobs_root):
            client = water_site.app.test_client()
            resp = client.get(f"/api/episodes/{job_id}/review")
            assert resp.status_code == 200
            data = resp.get_json()
            assert data["failure_diagnostics"]["is_research_failure"] is True
            assert data["failure_diagnostics"]["failure_category"] == "SOURCE_RETRIEVAL_FAILURE"
            assert data["duration_telemetry"]["final_mp4_seconds"] == 82.5
            assert data["duration_telemetry"]["within_90s_limit"] is True
            assert data["readability_report"]["readability_grade"] == "ACCESSIBLE"
            assert data["narration_takes"][0]["url"] == f"/api/episodes/{job_id}/artifact/take1"
