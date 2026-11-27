"""Phase 2 Milestone 5 tests: Emotional Voice Profiles, Pronunciation Dictionary, Checkpointed Pocket TTS & FFmpeg Audio QA."""
from __future__ import annotations

from pathlib import Path

from core.voice_audio_engine import (
    EMOTIONAL_PROFILES,
    apply_pronunciation_dictionary,
    evaluate_audio_qa,
    load_pronunciation_dictionary,
    select_profile_for_pillar,
    synthesize_segments_incremental,
)
from integrations.audio_engine import AudioEngine


def test_pronunciation_dictionary_and_emotional_profiles():
    d = load_pronunciation_dictionary()
    assert len(d) >= 20
    expanded = apply_pronunciation_dictionary("JWST measured CO2 around Pompeii.", d)
    assert "James Webb Space Telescope" in expanded
    assert "carbon dioxide" in expanded
    assert "Pom-pay" in expanded

    assert select_profile_for_pillar("story") == "dramatic_storyteller"
    assert select_profile_for_pillar("science") == "curious_explainer"
    assert select_profile_for_pillar("history") == "historical_chronicle"
    assert set(EMOTIONAL_PROFILES) >= {"curious_explainer", "dramatic_storyteller", "historical_chronicle"}


def test_real_pocket_tts_incremental_checkpoint_and_ffmpeg_audio_qa(tmp_path: Path):
    engine = AudioEngine(voice="alba")
    segments = [
        {"text": "Ocean currents carry warm CO2 waters north.", "profile": "curious_explainer"},
        {"text": "Deep cold water sinks slowly near Greenland.", "profile": "curious_explainer"},
    ]
    out_dir = tmp_path / "segs"
    r1 = synthesize_segments_incremental(engine, segments, out_dir)
    assert r1["all_succeeded"] is True
    assert r1["synthesized_count"] == 2
    assert r1["reused_count"] == 0

    seg0 = out_dir / "seg_00.wav"
    seg1 = out_dir / "seg_01.wav"
    mtime0_before = seg0.stat().st_mtime_ns
    mtime1_before = seg1.stat().st_mtime_ns

    # Regenerate ONLY segment index 1 while leaving segment 0 untouched
    r2 = synthesize_segments_incremental(engine, segments, out_dir, regenerate_indices={1})
    assert r2["all_succeeded"] is True
    assert r2["reused_count"] == 1
    assert r2["synthesized_count"] == 1
    assert seg0.stat().st_mtime_ns == mtime0_before
    assert seg1.stat().st_mtime_ns > mtime1_before

    # Real FFprobe + FFmpeg Audio QA on normalized segment WAV
    qa = evaluate_audio_qa(seg0)
    assert qa["passed"] is True, qa["issues"]
    assert qa["sample_rate"] >= 16000
    assert qa["duration_s"] > 0.5
    assert qa["clipping_detected"] is False
    assert qa["integrated_lufs"] is not None
