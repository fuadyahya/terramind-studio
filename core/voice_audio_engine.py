"""TerraMind Phase 2 Voice Direction, Pronunciation Dictionary & Audio QA Engine.

Features:
- Canonical `EMOTIONAL_PROFILES` mapped cleanly to TerraMind pillars
- Domain pronunciation dictionary (`config/pronunciation_dictionary.json`)
- Checkpointed incremental segment TTS synthesis (`synthesize_segments_incremental`)
  allowing single-segment regeneration without re-synthesizing unchanged segments
- Real FFprobe + FFmpeg EBU R128 / volumedetect / silencedetect Audio QA
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import wave
from pathlib import Path
from typing import Any

EMOTIONAL_PROFILES: dict[str, dict[str, Any]] = {
    "curious_explainer": {
        "speech_rate": 0.96,
        "temperature": 0.68,
        "pause_ms": 180,
        "description": "Clear, energetic curiosity for science, space, and phenomena explainers.",
    },
    "dramatic_storyteller": {
        "speech_rate": 0.91,
        "temperature": 0.74,
        "pause_ms": 240,
        "description": "Warm, deliberate dramatic pacing with reflective pauses for Story Engine episodes.",
    },
    "historical_chronicle": {
        "speech_rate": 0.93,
        "temperature": 0.65,
        "pause_ms": 210,
        "description": "Measured documentary weight suited for archival History chronicles.",
    },
    "calm_reflection": {
        "speech_rate": 0.90,
        "temperature": 0.62,
        "pause_ms": 260,
        "description": "Gentle, steady clarity for psychology and cognitive insights.",
    },
    "urgent_hook": {
        "speech_rate": 1.02,
        "temperature": 0.72,
        "pause_ms": 120,
        "description": "Brisk opening cadence engineered for high-retention 0-3s vertical hooks.",
    },
}

_PILLAR_TO_PROFILE: dict[str, str] = {
    "science": "curious_explainer",
    "space": "curious_explainer",
    "phenomena": "curious_explainer",
    "history": "historical_chronicle",
    "psychology": "calm_reflection",
    "story": "dramatic_storyteller",
}

DEFAULT_DICT_PATH = Path(__file__).resolve().parents[1] / "config" / "pronunciation_dictionary.json"


def select_profile_for_pillar(pillar: str, *, role: str = "") -> str:
    if str(role or "").lower() in ("hook", "hook_inciting"):
        return "urgent_hook"
    return _PILLAR_TO_PROFILE.get(str(pillar or "science").strip().lower(), "curious_explainer")


def load_pronunciation_dictionary(path: Path | str | None = None) -> dict[str, str]:
    p = Path(path) if path is not None else DEFAULT_DICT_PATH
    if not p.is_file():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    terms = data.get("exact_terms") if isinstance(data, dict) else {}
    return {str(k): str(v) for k, v in (terms or {}).items() if k and v}


def apply_pronunciation_dictionary(text: str, dictionary: dict[str, str] | None = None) -> str:
    """Apply clean boundary-safe natural English expansions before TTS synthesis."""
    out = str(text or "")
    mapping = dictionary if dictionary is not None else load_pronunciation_dictionary()
    if not out or not mapping:
        return out
    # Replace longest keys first to preserve compound units like 'km/h' before 'm/s'
    for term in sorted(mapping.keys(), key=len, reverse=True):
        repl = mapping[term]
        if any(ch in term for ch in ("/", "2", "3")):
            pat = re.compile(rf"(?<!\w){re.escape(term)}(?!\w)")
        else:
            pat = re.compile(rf"\b{re.escape(term)}\b")
        out = pat.sub(repl, out)
    return out


def _segment_fingerprint(text: str, profile_name: str, cfg: dict[str, Any], voice: str) -> str:
    payload = json.dumps(
        {
            "text": text,
            "profile": profile_name,
            "speech_rate": cfg["speech_rate"],
            "temperature": cfg["temperature"],
            "voice": voice,
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _is_valid_wav_file(path: Path) -> bool:
    """Verify a cached WAV segment header & frame count are intact before checkpoint reuse."""
    try:
        if not path.is_file() or path.stat().st_size <= 44:
            return False
        with wave.open(str(path), "rb") as wf:
            return wf.getnframes() > 0 and wf.getframerate() >= 16000 and wf.getnchannels() >= 1
    except Exception:
        return False


def synthesize_segments_incremental(
    engine: Any,
    segments: list[str | dict[str, Any]],
    out_dir: Path | str,
    *,
    regenerate_indices: set[int] | list[int] | None = None,
    default_profile: str = "curious_explainer",
    use_dictionary: bool = True,
) -> dict[str, Any]:
    """Synthesize normalized per-segment WAVs with hash checkpoint reuse & selective regeneration."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    manifest_path = out_path / "segments_manifest.json"
    prev_manifest: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            prev_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            prev_manifest = {}
    prev_by_idx = {int(r["index"]): r for r in prev_manifest.get("segments", []) if "index" in r}
    regen_set = {int(i) for i in (regenerate_indices or ())}
    dictionary = load_pronunciation_dictionary() if use_dictionary else {}

    records: list[dict[str, Any]] = []
    reused_count = 0
    synthesized_count = 0

    for idx, seg in enumerate(segments):
        raw_text = seg.get("text", "") if isinstance(seg, dict) else str(seg)
        prof_name = (seg.get("profile") if isinstance(seg, dict) else None) or default_profile
        if prof_name not in EMOTIONAL_PROFILES:
            prof_name = "curious_explainer"
        prof_cfg = EMOTIONAL_PROFILES[prof_name]

        spoken = apply_pronunciation_dictionary(raw_text, dictionary) if dictionary else raw_text
        spoken = engine.preprocess_text(spoken)
        fp = _segment_fingerprint(spoken, prof_name, prof_cfg, getattr(engine, "voice", "alba"))

        seg_wav = out_path / f"seg_{idx:02d}.wav"
        raw_wav = out_path / f"raw_{idx:02d}.wav"
        prev_rec = prev_by_idx.get(idx)

        had_prev_file = prev_rec is not None and prev_rec.get("fingerprint") == fp and seg_wav.is_file()
        wav_intact = _is_valid_wav_file(seg_wav) if had_prev_file else False
        can_reuse = idx not in regen_set and had_prev_file and wav_intact
        if can_reuse:
            reused_count += 1
            records.append({
                **prev_rec,
                "action": "reused",
            })
            continue
        recovered_corrupt = bool(had_prev_file and not wav_intact and idx not in regen_set)

        metrics = engine.generate_wav(
            spoken,
            raw_wav,
            temperature=prof_cfg["temperature"],
        )
        if not metrics.success:
            records.append({
                "index": idx,
                "wav_path": str(seg_wav),
                "profile": prof_name,
                "fingerprint": fp,
                "action": "failed",
                "success": False,
                "error": metrics.error,
            })
            continue

        norm = engine.normalize_audio(
            raw_wav,
            seg_wav,
            speech_rate=prof_cfg["speech_rate"],
            vocal_polish=True,
            tail_fade_ms=30,
        )
        synthesized_count += 1
        records.append({
            "index": idx,
            "wav_path": str(seg_wav),
            "profile": prof_name,
            "fingerprint": fp,
            "spoken_text": spoken,
            "duration_s": round(float(norm.get("duration_s") or metrics.audio_duration_s), 3),
            "integrated_lufs": norm.get("output_i"),
            "action": "recovered_corrupted" if recovered_corrupt else "synthesized",
            "recovered_from_corruption": recovered_corrupt,
            "success": True,
        })

    manifest = {
        "default_profile": default_profile,
        "segment_count": len(segments),
        "reused_count": reused_count,
        "synthesized_count": synthesized_count,
        "all_succeeded": all(r.get("success", False) for r in records) and len(records) == len(segments),
        "segments": records,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {
        **manifest,
        "segments_dir": str(out_path),
        "manifest_path": str(manifest_path),
    }


def evaluate_audio_qa(
    audio_path: Path | str,
    *,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: str = "ffprobe",
    target_lufs: float = -16.0,
) -> dict[str, Any]:
    """Run real FFprobe + FFmpeg ebur128 + volumedetect + silencedetect Audio QA."""
    p = Path(audio_path)
    issues: list[str] = []
    if not p.is_file() or p.stat().st_size == 0:
        return {
            "passed": False,
            "status": "FAIL",
            "issues": [f"Audio file missing or empty: {p}"],
        }

    probe = subprocess.run(
        [ffprobe_path, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(p)],
        capture_output=True, text=True, timeout=30,
    )
    if probe.returncode != 0:
        return {"passed": False, "status": "FAIL", "issues": [f"ffprobe failed: {probe.stderr[:300]}"]}

    pdata = json.loads(probe.stdout or "{}")
    streams = [s for s in (pdata.get("streams") or []) if s.get("codec_type") == "audio"]
    fmt = pdata.get("format") or {}
    if not streams:
        return {"passed": False, "status": "FAIL", "issues": ["No audio stream detected in file."]}

    a0 = streams[0]
    sample_rate = int(a0.get("sample_rate") or 0)
    channels = int(a0.get("channels") or 0)
    duration_s = float(fmt.get("duration") or a0.get("duration") or 0.0)

    # Measure integrated LUFS + true peak via loudnorm print_format=json
    ln_proc = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-i", str(p), "-af", f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True, timeout=60,
    )
    integrated_lufs = None
    true_peak_dbfs = None
    j0 = ln_proc.stderr.rfind("{")
    j1 = ln_proc.stderr.rfind("}") + 1
    if j0 >= 0 and j1 > j0:
        try:
            ln_json = json.loads(ln_proc.stderr[j0:j1])
            integrated_lufs = float(ln_json.get("input_i"))
            true_peak_dbfs = float(ln_json.get("input_tp"))
        except Exception:
            pass

    # Detect max sample volume (clipping) + excessive internal silence
    vol_proc = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-i", str(p), "-af", "volumedetect,silencedetect=noise=-45dB:d=1.2", "-f", "null", "-"],
        capture_output=True, text=True, timeout=60,
    )
    max_vol = None
    m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", vol_proc.stderr)
    if m_max:
        max_vol = float(m_max.group(1))
    silence_durs = [float(x) for x in re.findall(r"silence_duration:\s*([0-9.]+)", vol_proc.stderr)]

    clipping = (max_vol is not None and max_vol >= -0.05) or (true_peak_dbfs is not None and true_peak_dbfs > -0.2)
    excessive_silence = any(d > 2.2 for d in silence_durs)

    if sample_rate < 16000:
        issues.append(f"Sample rate {sample_rate} Hz < 16000 Hz.")
    if duration_s < 0.2:
        issues.append(f"Audio duration too short ({duration_s:.2f}s).")
    if integrated_lufs is not None and not (-23.0 <= integrated_lufs <= -11.0):
        issues.append(f"Integrated loudness {integrated_lufs:.2f} LUFS outside broadcast range [-23, -11].")
    if clipping:
        issues.append(f"Audio clipping detected (max_volume={max_vol}, true_peak={true_peak_dbfs}).")
    if excessive_silence:
        issues.append(f"Excessive continuous silence detected: {silence_durs}")

    passed = len(issues) == 0
    return {
        "passed": passed,
        "status": "PASS" if passed else "FAIL",
        "duration_s": round(duration_s, 3),
        "sample_rate": sample_rate,
        "channels": channels,
        "integrated_lufs": integrated_lufs,
        "true_peak_dbfs": true_peak_dbfs,
        "max_volume_dbfs": max_vol,
        "clipping_detected": clipping,
        "silence_segments": silence_durs,
        "excessive_silence": excessive_silence,
        "issues": issues,
    }
