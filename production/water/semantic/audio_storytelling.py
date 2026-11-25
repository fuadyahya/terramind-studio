"""Audio Storytelling Engine adapted from TerraMind V2.1 sound.py (Stage 7).

Pure Python stdlib (`math`, `array`, `wave`, `random`) — zero numpy/scipy or paid API
dependencies. Provides:
- Semantic procedural Foley (geological rumble, structural sway, mechanical hum,
  instrument ping, restrained space resonance, historical ambience, harmonic resolve)
- Phrase-synchronized harmonic underscore (V2.1 cadence philosophy)
- 20ms look-ahead asymmetric voice ducking (preserves narration intelligibility)
- Stereo 48 kHz 16-bit PCM WAV output with target RMS/true-peak headroom control
"""
from __future__ import annotations

import array
import json
import math
import random
import wave
from pathlib import Path
from typing import Any


SAMPLE_RATE = 48000

_DOMAIN_CHORDS: dict[str, tuple[tuple[int, ...], ...]] = {
    "geophysics": ((50, 57, 62, 65), (48, 55, 60, 64), (45, 52, 57, 60), (50, 57, 62, 69)),
    "science": ((52, 59, 64, 67), (50, 57, 62, 66), (48, 55, 60, 64), (52, 59, 64, 71)),
    "energy": ((48, 55, 60, 67), (50, 57, 62, 69), (46, 53, 58, 65), (48, 55, 60, 64)),
    "geology": ((47, 54, 59, 62), (45, 52, 57, 60), (48, 55, 60, 64), (47, 54, 59, 66)),
    "space": ((57, 64, 69, 71), (55, 62, 67, 71), (53, 60, 65, 69), (57, 64, 69, 76)),
    "history": ((50, 57, 62, 66), (52, 59, 64, 67), (45, 52, 57, 61), (50, 57, 62, 69)),
    "biology": ((53, 60, 65, 69), (55, 62, 67, 71), (57, 64, 69, 72), (53, 60, 65, 72)),
}


def _midi_hz(midi: int) -> float:
    return 440.0 * (2.0 ** ((midi - 69) / 12.0))


def _env(t: float, attack: float, decay: float) -> float:
    return (1.0 - math.exp(-t / max(1e-5, attack))) * math.exp(-t / max(1e-5, decay))


def synthesize_semantic_foley(kind: str, sample_rate: int = SAMPLE_RATE) -> list[float]:
    """Deterministically synthesize a mono procedural Foley event normalized to [-1, 1]."""
    durations = {
        "earth_rumble": 0.55,
        "earth_rupture": 0.62,
        "structural_sway": 0.52,
        "instrument_ping": 0.28,
        "mechanical_hum": 0.45,
        "space_resonance": 0.60,
        "historical_ambience": 0.48,
        "organic_pulse": 0.40,
        "ambient_pulse": 0.35,
        "resolve": 0.65,
    }
    dur = durations.get(kind, 0.38)
    n = max(64, round(dur * sample_rate))
    rng = random.Random(sum(ord(c) for c in kind))
    out = [0.0] * n
    lp = 0.0

    for i in range(n):
        t = i / sample_rate
        white = rng.uniform(-1.0, 1.0)
        lp = 0.88 * lp + 0.12 * white  # smooth low-pass filtered noise
        if kind in ("earth_rumble", "earth_rupture"):
            f0 = 58.0 if kind == "earth_rumble" else 46.0
            sweep = f0 + 18.0 * math.exp(-t / 0.08)
            val = (0.72 * math.sin(2 * math.pi * sweep * t) + 0.35 * lp) * _env(t, 0.015, 0.18)
        elif kind == "structural_sway":
            val = (0.55 * math.sin(2 * math.pi * (92.0 + 12.0 * math.sin(14.0 * t)) * t) + 0.30 * lp) * _env(t, 0.02, 0.19)
        elif kind == "instrument_ping":
            val = (math.sin(2 * math.pi * 1046.5 * t) + 0.35 * math.sin(2 * math.pi * 1568.0 * t)) * _env(t, 0.002, 0.055)
        elif kind == "mechanical_hum":
            val = (0.5 * math.sin(2 * math.pi * 110.0 * t) + 0.35 * math.sin(2 * math.pi * 220.0 * t) + 0.2 * white) * _env(t, 0.012, 0.14)
        elif kind == "space_resonance":
            # Restrained, intentional cinematic harmonic shimmer (never fake explosion in vacuum)
            val = (0.55 * math.sin(2 * math.pi * 220.0 * t) + 0.30 * math.sin(2 * math.pi * 330.0 * t)) * _env(t, 0.06, 0.24)
        elif kind == "historical_ambience":
            val = (0.45 * math.sin(2 * math.pi * 196.0 * t) + 0.25 * lp) * _env(t, 0.03, 0.16)
        elif kind == "resolve":
            val = (
                math.sin(2 * math.pi * 440.0 * t)
                + 0.45 * math.sin(2 * math.pi * 659.25 * t)
                + 0.65 * math.sin(2 * math.pi * 110.0 * t)
            ) * _env(t, 0.008, 0.15)
        else:
            val = (0.6 * math.sin(2 * math.pi * 293.66 * t) + 0.25 * lp) * _env(t, 0.01, 0.12)
        out[i] = val

    peak = max((abs(x) for x in out), default=1.0) or 1.0
    return [x / peak for x in out]


def read_mono_wav_float(path: Path) -> tuple[list[float], int]:
    """Read a 16-bit PCM WAV file (mono or stereo) into normalized float mono samples."""
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2:
        raise ValueError(f"Expected 16-bit PCM WAV, got {sw * 8}-bit")
    ints = array.array("h")
    ints.frombytes(raw)
    if ch == 1:
        return [s / 32768.0 for s in ints], sr
    # Average stereo channels to mono voice reference
    mono = [0.5 * (ints[i] + ints[i + 1]) / 32768.0 for i in range(0, len(ints) - 1, ch)]
    return mono, sr


def write_stereo_wav_float(path: Path, left: list[float], right: list[float], sample_rate: int = SAMPLE_RATE) -> None:
    """Write normalized float L/R channels as 48 kHz 16-bit stereo PCM WAV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n = min(len(left), len(right))
    interleaved = array.array("h", [0] * (n * 2))
    for i in range(n):
        l_clamped = max(-0.98, min(0.98, left[i]))
        r_clamped = max(-0.98, min(0.98, right[i]))
        interleaved[2 * i] = int(round(l_clamped * 32767.0))
        interleaved[2 * i + 1] = int(round(r_clamped * 32767.0))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(interleaved.tobytes())


def mix_storytelling_audio(
    voice_samples: list[float],
    scene_cues: list[dict[str, Any]],
    *,
    domain: str = "science",
    sample_rate: int = SAMPLE_RATE,
    out_wav: Path | None = None,
    out_report: Path | None = None,
) -> dict[str, Any]:
    """Mix dry narration with phrase-synced harmonic score, semantic Foley, and 20ms look-ahead ducking."""
    n = len(voice_samples)
    if n == 0:
        raise ValueError("voice_samples must be non-empty")

    music_l = [0.0] * n
    music_r = [0.0] * n
    fx_l = [0.0] * n
    fx_r = [0.0] * n

    chords = _DOMAIN_CHORDS.get(domain, _DOMAIN_CHORDS["science"])
    events: list[dict[str, Any]] = []

    def _add_mono(dst_l: list[float], dst_r: list[float], start_s: float, buf: list[float], gain: float, pan: float = 0.0) -> None:
        idx0 = max(0, round(start_s * sample_rate))
        gl = gain * math.sqrt(0.5 * (1.0 - pan))
        gr = gain * math.sqrt(0.5 * (1.0 + pan))
        cnt = min(n - idx0, len(buf))
        for k in range(cnt):
            v = buf[k]
            dst_l[idx0 + k] += v * gl
            dst_r[idx0 + k] += v * gr

    # 1. Phrase-synchronized harmonic underscore + semantic Foley cues
    for ci, cue in enumerate(scene_cues):
        t0 = max(0.0, float(cue.get("start_time", 0.0)))
        t1 = min(n / sample_rate, float(cue.get("end_time", t0 + 3.0)))
        chord = chords[ci % len(chords)]
        # Gentle plucked harmonic arpeggio synced to phrase duration
        phrase_len = max(0.6, t1 - t0)
        beats = max(2, min(8, round(phrase_len * 1.4)))
        step = phrase_len / beats
        for b in range(beats):
            bt = t0 + b * step
            note_hz = _midi_hz(chord[b % len(chord)])
            note_n = min(int(0.32 * sample_rate), n - round(bt * sample_rate))
            if note_n <= 0:
                continue
            buf = [
                (math.sin(2 * math.pi * note_hz * (k / sample_rate)) + 0.18 * math.sin(2 * math.pi * 2 * note_hz * (k / sample_rate)))
                * _env(k / sample_rate, 0.008, 0.095)
                for k in range(note_n)
            ]
            pan = -0.18 if b % 2 == 0 else 0.18
            _add_mono(music_l, music_r, bt, buf, 0.055 if b % 2 == 0 else 0.036, pan=pan)

        # Semantic Foley anchored to scene start
        fx_kind = str(cue.get("audio_cue") or "ambient_pulse")
        fx_buf = synthesize_semantic_foley(fx_kind, sample_rate)
        fx_gain = 0.050 if fx_kind == "space_resonance" else 0.072
        _add_mono(fx_l, fx_r, t0, fx_buf, fx_gain, pan=0.12 if ci % 2 == 0 else -0.12)
        events.append({"kind": fx_kind, "start_time": round(t0, 3), "segment_id": cue.get("segment_id", f"S{ci + 1:02d}")})

    # 2. 20ms look-ahead asymmetric voice ducking (exact V2.1 philosophy: never compress speech)
    win = max(1, round(0.010 * sample_rate))  # 10ms analysis step
    n_win = (n + win - 1) // win
    rms_vals: list[float] = []
    for wi in range(n_win):
        s0 = wi * win
        s1 = min(n, s0 + win)
        seg_sum = sum(voice_samples[k] * voice_samples[k] for k in range(s0, s1))
        rms_vals.append(math.sqrt(seg_sum / max(1, s1 - s0) + 1e-12))

    want = [max(0.0, min(1.0, (20.0 * math.log10(r) + 45.0) / 20.0)) for r in rms_vals]
    # 20ms look-ahead (2 windows)
    lookahead = [max(want[i], want[i + 2] if i + 2 < n_win else 0.0) for i in range(n_win)]
    sm = 0.0
    duck_trace: list[float] = []
    for val in lookahead:
        sm += (val - sm) * (0.56 if val > sm else 0.055)
        duck_trace.append(sm)

    # 3. Mix stereo program with voice centered + ducked stereo score & Foley + soft fade-out
    out_l = [0.0] * n
    out_r = [0.0] * n
    bed_energy = 0.0
    voice_energy = 0.0
    fade_samples = round(0.24 * sample_rate)

    for i in range(n):
        d_val = duck_trace[min(n_win - 1, i // win)]
        fade = min(1.0, (n - i) / max(1, fade_samples))
        score_g = (10.0 ** ((-2.5 - 11.0 * d_val) / 20.0)) * fade
        fx_g = (10.0 ** ((-1.5 - 6.0 * d_val) / 20.0)) * fade
        v = voice_samples[i] * 0.7071  # equal-power center pan
        bl = music_l[i] * score_g + fx_l[i] * fx_g
        br = music_r[i] * score_g + fx_r[i] * fx_g
        out_l[i] = v + bl
        out_r[i] = v + br
        if rms_vals[min(n_win - 1, i // win)] > 0.02:
            voice_energy += v * v * 2.0
            bed_energy += bl * bl + br * br

    # Peak & RMS headroom normalization (target <= -2.0 dBFS true peak)
    peak = max((max(abs(out_l[i]), abs(out_r[i])) for i in range(n)), default=1.0) or 1.0
    target_peak = 10.0 ** (-2.2 / 20.0)
    gain = min(1.25, target_peak / peak) if peak > target_peak else 1.0
    if gain != 1.0:
        out_l = [x * gain for x in out_l]
        out_r = [x * gain for x in out_r]

    final_peak = max((max(abs(out_l[i]), abs(out_r[i])) for i in range(n)), default=1e-6)
    final_peak_dbfs = round(20.0 * math.log10(max(1e-6, final_peak)), 2)
    voiced_margin_db = round(10.0 * math.log10(max(1e-9, voice_energy) / max(1e-9, bed_energy)), 2)

    if out_wav is not None:
        write_stereo_wav_float(out_wav, out_l, out_r, sample_rate)

    report = {
        "engine": "TerraMind Audio Storytelling Engine v1.0 (V2.1 adaptation)",
        "domain": domain,
        "sample_rate": sample_rate,
        "channels": 2,
        "duration_seconds": round(n / sample_rate, 3),
        "foley_event_count": len(events),
        "events": events,
        "duck_step_ms": 10,
        "max_duck_reduction_db": round(-11.0 * max(duck_trace, default=0.0), 2),
        "voiced_margin_db": voiced_margin_db,
        "peak_dbfs": final_peak_dbfs,
        "output_wav": str(out_wav) if out_wav else None,
    }
    if out_report is not None:
        out_report.parent.mkdir(parents=True, exist_ok=True)
        out_report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
