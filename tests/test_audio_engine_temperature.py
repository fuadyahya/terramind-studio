from pathlib import Path
from types import SimpleNamespace

import pytest

from integrations.audio_engine import AudioEngine


def test_generate_wav_passes_configured_temperature(monkeypatch, tmp_path):
    engine = AudioEngine(temperature=0.7)
    engine._pocket_tts_cli = "/fake/pocket-tts"
    engine._probe_duration = lambda path: 3.0
    engine._write_attribution = lambda path, voice: None

    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        output_path = Path(command[command.index("--output-path") + 1])
        output_path.write_bytes(b"fake wav data")
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr("integrations.audio_engine.subprocess.run", fake_run)

    result = engine.generate_wav(
        text="This is an expressive narration test.",
        output_path=tmp_path / "sample.wav",
    )

    command = captured["command"]
    temperature_index = command.index("--temperature")

    assert command[temperature_index + 1] == "0.7"
    assert result.success is True
    assert result.audio_duration_s == 3.0


def test_audio_engine_rejects_invalid_temperature():
    with pytest.raises(ValueError, match="temperature"):
        AudioEngine(temperature=-0.1)
