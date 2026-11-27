"""Comprehensive Tests for TerraMind Manual Script Input Mode (Sections 4, 5, 6.B & 6.C).

Verifies every requirement:
  - UI contains AI Script Mode / Manual Script Mode toggle, large Manual Script Input textarea,
    live word/duration stats, and 90s duration warning controls.
  - POST /api/episodes/estimate-script returns calibrated word count, duration, and 90s warnings.
  - Empty manual script is rejected (HTTP 400 / ValueError / ProductionError).
  - Over-90s manual script is rejected before production without modifying user text.
  - Manual Script Mode NEVER calls Scriptwriter or FactChecker (editorial review bypassed).
  - editorial_review_status == 'skipped_manual_input' & script_source == 'manual' plus
    script_text, script_version, created_at, word_count, estimated_duration are persisted.
  - Manual script text flows 100% verbatim through storyboard -> voice plan -> episode -> render.
  - Downstream agent coordination (StudioManager, TrendScout, CreativeDirector, VoiceDirector,
    takes, render, Technical QA, Creative QA) still executes in full.
  - Technical QA and hard 90-second duration limit remain strictly enforced (never bypassed).
  - Measured audio > 90s in Manual Script Mode fails DurationGate without rewriting user script.
  - Optional TERRAMIND_RENDER_TESTS=1 real FFmpeg render proves valid 720x1280 24fps H.264/AAC
    <=90s MP4 end-to-end in Manual Script Mode.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import struct
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch

import pytest

from core.utils import load_settings, word_count
from production.water import pipeline as pipeline_mod
from production.water import site as water_site
from production.water.pipeline import ProductionError, ScreeningRoomPipeline

ROOT = Path(__file__).resolve().parent.parent
RENDER_TESTS = os.environ.get("TERRAMIND_RENDER_TESTS") == "1"
HAS_FFMPEG = bool(shutil.which("ffmpeg")) and bool(shutil.which("ffprobe"))

SAMPLE_MANUAL_SCRIPT = (
    "Why do desert mirages shimmer like pools of fresh water across a scorching noon highway? "
    "No rain fell here, and there is no lake waiting around the bend. "
    "What your eyes catch is an optical illusion built by scorching hot sand and bending sunlight. "
    "Sunlight bakes the ground until a thin blanket of air right above the asphalt grows far hotter than the cooler air higher up. "
    "Warm air is less dense than cool air, so light waves speed up as they dip into that heated layer. "
    "Because the lower edge of each light wave moves slightly faster than the upper edge, the ray curves smoothly upward toward your eyes. "
    "Your brain always assumes light travels in straight lines, so it traces those bent sky rays straight down onto the road. "
    "A patch of bright blue sky suddenly appears trapped on the pavement, rippling in the rising heat currents. "
    "That shimmering movement tricks our minds into seeing waves on a shallow pool of water. "
    "The moment you walk closer, the viewing angle steepens and the illusory pool vanishes right on cue. "
    "Every mirage is really a floating mirror made of nothing more than temperature and curved light."
)

TOO_LONG_MANUAL_SCRIPT = " ".join([SAMPLE_MANUAL_SCRIPT] * 3)


def _settings():
    return load_settings(ROOT / "config" / "settings.json")


def _sine_wav(path: Path, seconds: float, freq: int = 220, rate: int = 48000) -> None:
    n = int(seconds * rate)
    frames = bytearray()
    for k in range(n):
        frames += struct.pack("<h", int(11000 * math.sin(2 * math.pi * freq * k / rate)))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))


def _make_manual_takes(directory: Path, script_text: str, total_seconds: float = 78.0) -> Path:
    from agents.creative_director import CreativeDirector
    sb = CreativeDirector(None, True).execute({
        "topic": "Why Do Desert Mirages Look Like Water?",
        "script": {"narration": script_text},
        "target_duration_seconds": 80,
    })
    counts = [max(1, word_count(str(s.get("narration_segment") or ""))) for s in sb["scenes"]]
    total_w = max(1, sum(counts))
    directory.mkdir(parents=True, exist_ok=True)
    for i, wc in enumerate(counts, start=1):
        dur = max(2.2, round(total_seconds * (wc / total_w), 2))
        _sine_wav(directory / f"take{i}.wav", dur, freq=180 + 35 * i)
    return directory


def _fake_render_build(dest, episode=None):
    from core.utils import write_json
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    scenes = [
        {"scene_number": i + 1, "title": s["title"], "start_frame": i * 310,
         "frames": 310, "duration_seconds": 12.92}
        for i, s in enumerate((episode or {}).get("scenes") or [])
    ]
    total_frames = sum(s["frames"] for s in scenes) or 1920
    total_dur = round(total_frames / 24.0, 2)
    (dest / "film.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"MANUAL_SCRIPT_MP4" * 32)
    write_json(dest / "qa.json", {
        "probe": {
            "format": {"duration": f"{total_dur:.2f}"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 720, "height": 1280,
                 "avg_frame_rate": "24/1", "nb_frames": str(total_frames), "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000",
                 "channels": 1, "duration": f"{total_dur:.2f}"},
            ],
        },
        "scenes": scenes,
        "audio": ["mean_volume: -16.2 dB", "max_volume: -2.1 dB"],
        "motifs": ["phenomena"] * len(scenes),
        "renderer": "water-4.0-cinematic-2d",
        "source": "Manual Script Mode",
    })
    return scenes


def _passing_tech_qa(*args, **kwargs):
    return {
        "status": "PASSED",
        "checks_passed": 19,
        "checks_total": 19,
        "failed_checks": [],
        "checks": {"hard_duration_limit_90s": {"passed": True}},
        "audio_engineering": {"integrated_lufs": -16.1, "true_peak_dbfs": -2.1},
        "video_integrity": {"decode_error_count": 0},
    }


def _passing_creative_qa(*args, **kwargs):
    return {
        "standard": "TerraMind V2.1",
        "status": "PASSED",
        "dimensions_passed": 8,
        "dimensions_total": 8,
        "mandatory_failures": [],
        "llm_used": False,
        "frames_sampled": 18,
        "limitations": [],
        "dimensions": {},
    }


# ---------------------------------------------------------------------------
# 1. UI & API Contract Tests
# ---------------------------------------------------------------------------


def test_screening_room_ui_includes_manual_script_controls():
    client = water_site.app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert 'id="mode-ai"' in html
    assert 'id="mode-manual"' in html
    assert 'id="manual-script"' in html
    assert "Manual Script Input" in html
    assert "api/episodes/estimate-script" in html


def test_estimate_script_endpoint_reports_word_count_duration_and_90s_warning():
    client = water_site.app.test_client()

    r_ok = client.post("/api/episodes/estimate-script", json={"manual_script": SAMPLE_MANUAL_SCRIPT})
    assert r_ok.status_code == 200
    d_ok = r_ok.get_json()
    assert d_ok["word_count"] == word_count(SAMPLE_MANUAL_SCRIPT)
    assert d_ok["max_video_duration_seconds"] == 90.0
    assert d_ok["exceeds_hard_limit"] is False

    r_long = client.post("/api/episodes/estimate-script", json={"manual_script": TOO_LONG_MANUAL_SCRIPT})
    assert r_long.status_code == 200
    d_long = r_long.get_json()
    assert d_long["exceeds_hard_limit"] is True
    assert d_long["warning"] and "90" in d_long["warning"]


def test_api_rejects_empty_and_over_90s_manual_scripts():
    client = water_site.app.test_client()

    r_empty = client.post("/api/episodes", json={
        "topic": "Why Do Desert Mirages Look Like Water?",
        "demo": True,
        "script_source": "manual",
        "manual_script": "   ",
    })
    assert r_empty.status_code == 400
    assert r_empty.get_json()["error_type"] == "MANUAL_SCRIPT_EMPTY"

    r_long = client.post("/api/episodes", json={
        "topic": "Why Do Desert Mirages Look Like Water?",
        "demo": True,
        "script_source": "manual",
        "manual_script": TOO_LONG_MANUAL_SCRIPT,
    })
    assert r_long.status_code == 400
    body = r_long.get_json()
    assert body["error_type"] == "MANUAL_SCRIPT_TOO_LONG"
    assert body["max_video_duration_seconds"] == 90.0


# ---------------------------------------------------------------------------
# 2. Pipeline Bypass, Verbatim Integrity, Agent Coordination & Technical QA
# ---------------------------------------------------------------------------


def test_manual_script_mode_bypasses_scriptwriter_and_fact_checker_while_coordinating_downstream(tmp_path: Path):
    takes_dir = _make_manual_takes(tmp_path / "takes", SAMPLE_MANUAL_SCRIPT, total_seconds=78.0)

    called_agents: list[str] = []
    orig_cd = pipeline_mod.CreativeDirector.execute
    orig_vd = pipeline_mod.VoiceDirector.execute
    orig_mgr = pipeline_mod.StudioManager.execute
    orig_sc = pipeline_mod.TrendScout.execute

    def _forbidden_scriptwriter(*args, **kwargs):
        raise AssertionError("Scriptwriter MUST NOT be called in Manual Script Mode!")

    def _forbidden_fact_checker(*args, **kwargs):
        raise AssertionError("FactChecker MUST NOT be called in Manual Script Mode!")

    def _spy(name, fn):
        def _wrapped(self, payload):
            called_agents.append(name)
            return fn(self, payload)
        return _wrapped

    pipeline = ScreeningRoomPipeline(
        ROOT, _settings(),
        demo=True,
        voice_backend="file",
        takes_dir=takes_dir,
        jobs_root=tmp_path / "jobs",
        script_source="manual",
        manual_script=SAMPLE_MANUAL_SCRIPT,
    )

    with patch.object(pipeline_mod.Scriptwriter, "execute", _forbidden_scriptwriter), \
         patch.object(pipeline_mod.FactChecker, "execute", _forbidden_fact_checker), \
         patch.object(pipeline_mod.StudioManager, "execute", _spy("manager", orig_mgr)), \
         patch.object(pipeline_mod.TrendScout, "execute", _spy("scout", orig_sc)), \
         patch.object(pipeline_mod.CreativeDirector, "execute", _spy("creative_director", orig_cd)), \
         patch.object(pipeline_mod.VoiceDirector, "execute", _spy("voice_director", orig_vd)), \
         patch("production.water.pipeline.water_render.build", _fake_render_build), \
         patch("production.water.pipeline.technical_validator.validate_technical_quality", side_effect=_passing_tech_qa) as tech_spy, \
         patch("production.water.pipeline.creative_validator.validate_creative_quality", _passing_creative_qa), \
         patch("production.water.semantic.pipeline_bridge.run_production_semantic_qa", return_value={"standard": "UniversalSemanticQA-1.0", "status": "PASSED", "overall_score_out_of_5": 5.0, "blocking_defect_count": 0, "human_review_required": False}):
        result = pipeline.run("Why Do Desert Mirages Look Like Water?")

    assert result["status"] == "VERIFIED"
    # Downstream agent coordination ran in full
    assert called_agents == ["manager", "scout", "creative_director", "voice_director"]
    assert tech_spy.call_count == 1  # Technical QA MUST still execute!

    jdir = Path(result["job_directory"])
    script_art = json.loads((jdir / "04_script.json").read_text(encoding="utf-8"))
    fc_art = json.loads((jdir / "03_fact_check.json").read_text(encoding="utf-8"))
    sb_art = json.loads((jdir / "05_storyboard.json").read_text(encoding="utf-8"))
    ep_art = json.loads((jdir / "episode.json").read_text(encoding="utf-8"))
    rep_art = json.loads((jdir / "production_report.json").read_text(encoding="utf-8"))
    status_art = json.loads((jdir / "status.json").read_text(encoding="utf-8"))

    # Exact Section 4.5 metadata & verbatim integrity
    assert script_art["script_source"] == "manual"
    assert script_art["script_text"] == SAMPLE_MANUAL_SCRIPT
    assert script_art["narration"] == SAMPLE_MANUAL_SCRIPT
    assert script_art["script_version"] == 1
    assert script_art["created_at"]
    assert script_art["word_count"] == word_count(SAMPLE_MANUAL_SCRIPT)
    assert script_art["estimated_duration"] > 0
    assert script_art["editorial_review_status"] == "skipped_manual_input"
    assert fc_art["editorial_review_status"] == "skipped_manual_input"
    assert fc_art["fact_check_skipped"] is True

    # Verbatim narration flows untouched through storyboard and episode
    joined_sb = " ".join(" ".join(s["narration_segment"].split()) for s in sb_art["scenes"])
    joined_ep = " ".join(" ".join(s["narration"].split()) for s in ep_art["scenes"])
    assert joined_sb == " ".join(SAMPLE_MANUAL_SCRIPT.split())
    assert joined_ep == " ".join(SAMPLE_MANUAL_SCRIPT.split())

    # Stage states & report reflect skipped editorial review + passed technical/creative QA
    stage_states = {s["key"]: s["state"] for s in status_art["stages"]}
    assert stage_states["fact_check"] == "SKIPPED"
    assert stage_states["research"] == "SKIPPED"
    assert stage_states["script"] == "PASSED"
    assert stage_states["storyboard"] == "PASSED"
    assert stage_states["voice_plan"] == "PASSED"
    assert stage_states["qa"] == "PASSED"
    assert stage_states["qa_creative"] == "PASSED"
    assert rep_art["script_source"] == "manual"
    assert rep_art["editorial_review_status"] == "skipped_manual_input"


def test_manual_script_mode_enforces_90s_duration_gate_and_never_rewrites_script(tmp_path: Path):
    # 1. Pre-flight rejects over-90s script immediately before touching any agent
    p_long = ScreeningRoomPipeline(
        ROOT, _settings(), demo=True, voice_backend="file",
        jobs_root=tmp_path / "jobs_long",
        script_source="manual", manual_script=TOO_LONG_MANUAL_SCRIPT,
    )
    with pytest.raises(ProductionError) as exc_info:
        p_long.run("Desert Mirages")
    assert exc_info.value.error_type == "ManualScriptDurationLimitError"

    # 2. Valid text length, but measured takes total > 90s -> DurationGate fails WITHOUT calling Scriptwriter
    long_takes = _make_manual_takes(tmp_path / "takes_over90", SAMPLE_MANUAL_SCRIPT, total_seconds=96.0)
    p_takes = ScreeningRoomPipeline(
        ROOT, _settings(), demo=True, voice_backend="file",
        takes_dir=long_takes, jobs_root=tmp_path / "jobs_takes",
        script_source="manual", manual_script=SAMPLE_MANUAL_SCRIPT,
    )
    with patch.object(pipeline_mod.Scriptwriter, "execute", side_effect=AssertionError("Must not rewrite manual script")):
        with pytest.raises(ProductionError) as exc2:
            p_takes.run("Desert Mirages")
    assert exc2.value.stage == "takes"
    assert exc2.value.error_type == "DurationGate"
    assert "not altered automatically" in str(exc2.value).lower()


def test_ai_script_mode_records_ai_metadata_and_runs_normal_editorial_workflow(tmp_path: Path):
    takes_dir = tmp_path / "ai_takes"
    takes_dir.mkdir()
    for i in range(1, 7):
        _sine_wav(takes_dir / f"take{i}.wav", 13.0, freq=200 + 25 * i)

    pipeline = ScreeningRoomPipeline(
        ROOT, _settings(), demo=True, voice_backend="file",
        takes_dir=takes_dir, jobs_root=tmp_path / "jobs_ai",
        script_source="ai",
    )
    with patch("production.water.pipeline.water_render.build", _fake_render_build), \
         patch("production.water.pipeline.technical_validator.validate_technical_quality", _passing_tech_qa), \
         patch("production.water.pipeline.creative_validator.validate_creative_quality", _passing_creative_qa), \
         patch("production.water.semantic.pipeline_bridge.run_production_semantic_qa", return_value={"standard": "UniversalSemanticQA-1.0", "status": "PASSED", "overall_score_out_of_5": 5.0, "blocking_defect_count": 0, "human_review_required": False}):
        res = pipeline.run("Why is the night sky dark?")

    assert res["status"] == "VERIFIED"
    jdir = Path(res["job_directory"])
    script_art = json.loads((jdir / "04_script.json").read_text(encoding="utf-8"))
    rep_art = json.loads((jdir / "production_report.json").read_text(encoding="utf-8"))
    assert script_art["script_source"] == "ai"
    assert script_art["editorial_review_status"] == "completed"
    assert rep_art["script_source"] == "ai"
    assert rep_art["editorial_review_status"] == "completed"


@pytest.mark.skipif(not (RENDER_TESTS and HAS_FFMPEG), reason="set TERRAMIND_RENDER_TESTS=1 with ffmpeg/ffprobe")
def test_manual_script_mode_real_ffmpeg_render_passes_technical_and_creative_qa_under_90s(tmp_path: Path):
    takes_dir = _make_manual_takes(tmp_path / "takes_real", SAMPLE_MANUAL_SCRIPT, total_seconds=78.0)
    pipeline = ScreeningRoomPipeline(
        ROOT, _settings(), demo=True, voice_backend="file",
        takes_dir=takes_dir, jobs_root=tmp_path / "jobs_real",
        script_source="manual", manual_script=SAMPLE_MANUAL_SCRIPT,
    )
    with patch.object(pipeline_mod.Scriptwriter, "execute", side_effect=AssertionError("No Scriptwriter")), \
         patch.object(pipeline_mod.FactChecker, "execute", side_effect=AssertionError("No FactChecker")):
        result = pipeline.run("Why Do Desert Mirages Look Like Water?")

    assert result["status"] == "VERIFIED"
    jdir = Path(result["job_directory"])
    rep = json.loads((jdir / "production_report.json").read_text(encoding="utf-8"))
    assert 70.0 <= rep["duration_seconds"] <= 90.0
    assert rep["resolution"] == [720, 1280]
    assert rep["fps"] == "24/1"
    assert rep["video_codec"] == "h264"
    assert rep["audio_codec"] == "aac"
    assert rep["audio_sync_delta_seconds"] < 0.05
    assert rep["technical_qa_status"] == "PASSED"
    assert rep["creative_qa_status"] == "PASSED"
    assert rep["script_source"] == "manual"
    assert rep["editorial_review_status"] == "skipped_manual_input"
    assert rep["film_sha256"] == hashlib.sha256((jdir / "film.mp4").read_bytes()).hexdigest()
