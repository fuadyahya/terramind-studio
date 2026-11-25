from pathlib import Path
from types import SimpleNamespace

import pytest

from integrations.audio_engine import AudioEngine


def test_audio_engine_rejects_invalid_speech_rate():
    with pytest.raises(ValueError):
        AudioEngine(speech_rate=0.0)

    with pytest.raises(ValueError):
        AudioEngine(speech_rate=2.1)


def test_normalize_audio_applies_tempo_to_both_ffmpeg_passes(
    tmp_path, monkeypatch
):
    engine = AudioEngine(speech_rate=0.85)
    source = tmp_path / "input.wav"
    output = tmp_path / "output.wav"
    source.write_bytes(b"fake wav")

    commands = []

    measurement = (
        '{"input_i": -20.0, "input_tp": -2.0, "input_lra": 5.0, '
        '"input_thresh": -30.0, "target_offset": 0.0}'
    )

    def fake_run(cmd, **kwargs):
        commands.append(cmd)
        if "-f" in cmd and "null" in cmd:
            return SimpleNamespace(returncode=0, stderr=measurement)

        Path(cmd[-1]).write_bytes(b"normalized wav")
        return SimpleNamespace(returncode=0, stderr="{}")

    monkeypatch.setattr(
        "integrations.audio_engine.subprocess.run", fake_run
    )
    monkeypatch.setattr(
        engine,
        "_ffprobe",
        lambda path: {
            "duration_s": 12.0,
            "sample_rate": 24000,
            "channels": 1,
        },
    )

    result = engine.normalize_audio(source, output)

    assert result["success"] is True
    assert result["speech_rate"] == pytest.approx(0.85)
    assert len(commands) == 2

    for cmd in commands:
        filter_index = cmd.index("-af") + 1
        assert cmd[filter_index].startswith("atempo=0.85,loudnorm=")


def test_normalize_audio_rejects_invalid_speech_rate(tmp_path):
    engine = AudioEngine()
    source = tmp_path / "input.wav"
    source.write_bytes(b"fake wav")

    with pytest.raises(ValueError):
        engine.normalize_audio(
            source,
            tmp_path / "output.wav",
            speech_rate=0.0,
        )
