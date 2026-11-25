import json

import pytest

from integrations.audio_engine import AudioEngine, GenerationMetrics, QualityReport


@pytest.mark.parametrize(
    ("duration", "expected"),
    [
        (69.0, False),
        (69.999, False),
        (70.0, True),
        (75.0, True),
        (80.0, True),
        (85.0, True),
        (89.99, True),
        (90.0, False),
        (90.01, False),
        (95.0, False),
    ],
)
def test_production_duration_range(duration, expected):
    minimum, maximum = AudioEngine._resolve_duration_bounds(
        target_duration_seconds=None,
        duration_tolerance_seconds=5,
        target_duration_min_seconds=75,
        target_duration_max_seconds=85,
        hard_duration_limit_seconds=89.99,
    )

    assert minimum == 70.0
    assert maximum == 89.99
    assert (minimum <= duration <= maximum) is expected


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (
            {
                "target_duration_seconds": None,
                "target_duration_min_seconds": 75,
                "target_duration_max_seconds": 85,
                "duration_tolerance_seconds": 5,
                "hard_duration_limit_seconds": 89.99,
            },
            (70.0, 89.99),
        ),
        (
            {
                "target_duration_seconds": 80,
                "duration_tolerance_seconds": 5,
            },
            (75.0, 85.0),
        ),
        (
            {
                "target_duration_seconds": None,
                "duration_tolerance_seconds": 5,
            },
            (5.0, 89.99),
        ),
    ],
)
def test_duration_bounds_compatibility(kwargs, expected):
    assert AudioEngine._resolve_duration_bounds(**kwargs) == expected


@pytest.mark.parametrize(
    "kwargs",
    [
        {"target_duration_min_seconds": 100},
        {"target_duration_min_seconds": 130, "target_duration_max_seconds": 100},
        {"target_duration_min_seconds": float("nan"), "target_duration_max_seconds": 130},
        {"target_duration_min_seconds": 100, "target_duration_max_seconds": float("inf")},
        {"target_duration_seconds": float("nan")},
        {"target_duration_seconds": float("inf")},
        {"target_duration_seconds": -1},
        {"duration_tolerance_seconds": float("nan")},
        {"duration_tolerance_seconds": float("inf")},
        {"duration_tolerance_seconds": -1},
        {
            "target_duration_min_seconds": 1e308,
            "target_duration_max_seconds": 1e308,
            "duration_tolerance_seconds": 1e308,
        },
        {
            "target_duration_seconds": 1e308,
            "duration_tolerance_seconds": 1e308,
        },
    ],
)
def test_invalid_duration_configuration_fails_closed(kwargs):
    with pytest.raises(ValueError):
        AudioEngine._resolve_duration_bounds(**kwargs)


@pytest.mark.parametrize(
    ("duration", "expected"),
    [
        (69.0, False),
        (70.0, True),
        (75.0, True),
        (80.0, True),
        (85.0, True),
        (89.99, True),
        (90.0, False),
        (95.0, False),
    ],
)
def test_run_full_pipeline_applies_and_persists_production_range(
    tmp_path,
    monkeypatch,
    duration,
    expected,
):
    engine = AudioEngine()
    observed_qc_bounds = {}

    def fake_generate_wav(text, output_path, **kwargs):
        output_path.write_bytes(b"raw wav")
        return GenerationMetrics(
            audio_duration_s=duration,
            wav_path=str(output_path),
            success=True,
        )

    def fake_normalize_audio(input_path, output_path, **kwargs):
        output_path.write_bytes(b"normalized wav")
        return {"success": True}

    def fake_convert_to_mp3(input_path, output_path):
        output_path.write_bytes(b"mock mp3")

    def fake_quality_check(
        wav_path,
        narration_text="",
        min_duration=0,
        max_duration=float("inf"),
    ):
        observed_qc_bounds["min"] = min_duration
        observed_qc_bounds["max"] = max_duration
        in_range = min_duration <= duration <= max_duration
        return QualityReport(
            wav_path=str(wav_path),
            file_exists=True,
            file_size_bytes=wav_path.stat().st_size,
            duration_s=duration,
            sample_rate=24000,
            channels=1,
            duration_in_range=in_range,
            passed=in_range,
            issues=[] if in_range else ["Audio duration outside configured range"],
        )

    monkeypatch.setattr(engine, "generate_wav", fake_generate_wav)
    monkeypatch.setattr(engine, "normalize_audio", fake_normalize_audio)
    monkeypatch.setattr(engine, "convert_to_mp3", fake_convert_to_mp3)
    monkeypatch.setattr(engine, "quality_check", fake_quality_check)

    output_dir = tmp_path / f"duration-{str(duration).replace('.', '-')}"
    result = engine.run_full_pipeline(
        narration_text="A test narration for duration validation.",
        output_dir=output_dir,
        episode_id="P0-DURATION-TEST",
        target_duration_seconds=None,
        duration_tolerance_seconds=5,
        target_duration_min_seconds=75,
        target_duration_max_seconds=85,
        hard_duration_limit_seconds=89.99,
    )

    assert observed_qc_bounds == {"min": 70.0, "max": 89.99}
    assert result["success"] is expected
    assert result["quality_passed"] is expected
    assert result["duration_bounds_seconds"] == {"min": 70.0, "max": 89.99}

    persisted = json.loads((output_dir / "audio_metadata.json").read_text(encoding="utf-8"))
    assert persisted["duration_bounds_seconds"] == {"min": 70.0, "max": 89.99}
    assert persisted["target_duration_min_seconds"] == 75
    assert persisted["target_duration_max_seconds"] == 85
    assert persisted["stages"]["quality_check"]["duration_s"] == duration
    assert persisted["stages"]["quality_check"]["min_duration_s"] == 70.0
    assert persisted["stages"]["quality_check"]["max_duration_s"] == 89.99


def test_invalid_duration_configuration_aborts_before_tts(tmp_path, monkeypatch):
    engine = AudioEngine()
    called = False

    def fail_if_called(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("TTS must not start for invalid duration configuration")

    monkeypatch.setattr(engine, "generate_wav", fail_if_called)

    with pytest.raises(ValueError):
        engine.run_full_pipeline(
            narration_text="This should never be synthesized.",
            output_dir=tmp_path / "invalid",
            target_duration_seconds=None,
            target_duration_min_seconds=100,
            target_duration_max_seconds=float("nan"),
        )

    assert called is False
