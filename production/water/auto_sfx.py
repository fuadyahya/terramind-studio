"""Local Procedural Auto-SFX Foley Synthesizer for TerraMind (100% Copyright-Free, CPU-Fast)."""
from __future__ import annotations

import subprocess
from pathlib import Path


def _run_ffmpeg(cmd: list[str], label: str) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Auto-SFX FFmpeg {label} failed ({proc.returncode}): {proc.stderr[-400:]}")


def synthesize_sfx_cue(kind: str, out_wav: Path, *, ffmpeg: str = "ffmpeg") -> Path:
    """Synthesize a single clean stereo 44.1kHz WAV foley cue."""
    k = str(kind or "whip_pan").strip().lower()
    out = Path(out_wav)
    out.parent.mkdir(parents=True, exist_ok=True)

    if k in {"whip_pan", "whip", "wipe_left", "wipe_up", "slide_pan"}:
        expr = "anoisesrc=d=0.30:c=pink:r=44100:a=0.55"
        af = "bandpass=f=1100:w=900,afade=t=in:d=0.06,afade=t=out:st=0.14:d=0.16,volume=0.85,aformat=channel_layouts=stereo"
    elif k in {"zoom_through", "impact", "camera_push_through", "object_based_transition"}:
        expr = "aevalsrc=0.75*sin(2*PI*(110-70*t)*t)*exp(-9*t)+0.25*sin(2*PI*220*t)*exp(-18*t):s=44100:d=0.35"
        af = "aformat=channel_layouts=stereo"
    elif k in {"dip_to_dark", "dip_cut", "suspense"}:
        expr = "aevalsrc=0.45*sin(2*PI*(75-25*t)*t)*sin(PI*t/0.55):s=44100:d=0.55"
        af = "aformat=channel_layouts=stereo"
    else:
        expr = "aevalsrc=0.32*sin(2*PI*587.33*t)*exp(-7*t)+0.20*sin(2*PI*880*t)*exp(-9*t):s=44100:d=0.40"
        af = "aformat=channel_layouts=stereo"

    cmd = [
        ffmpeg, "-y", "-f", "lavfi", "-i", expr,
        "-af", af, "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
        str(out),
    ]
    _run_ffmpeg(cmd, f"cue_{k}")
    return out


def build_episode_sfx_track(
    scene_durations: list[float],
    transitions: list[str],
    output_wav: Path,
    *,
    work_dir: Path | None = None,
    ffmpeg: str = "ffmpeg",
) -> Path:
    """Build a continuous time-aligned SFX bed across every scene boundary."""
    total_dur = max(1.0, sum(scene_durations))
    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    wdir = Path(work_dir) if work_dir else out.parent

    if len(scene_durations) <= 1:
        _run_ffmpeg([
            ffmpeg, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-t", f"{total_dur:.3f}", "-c:a", "pcm_s16le", str(out),
        ], "sfx_silence")
        return out

    cue_cache: dict[str, Path] = {}
    events: list[tuple[float, Path]] = []
    cursor = 0.0
    for idx in range(len(scene_durations) - 1):
        cursor += scene_durations[idx]
        tr = str(transitions[idx] if idx < len(transitions) else "whip_pan").strip().lower()
        if tr not in cue_cache:
            cue_cache[tr] = synthesize_sfx_cue(tr, wdir / f"cue_{len(cue_cache)}.wav", ffmpeg=ffmpeg)
        events.append((max(0.0, cursor - 0.12), cue_cache[tr]))

    cmd: list[str] = [
        ffmpeg, "-y", "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:d={total_dur:.3f}",
    ]
    filter_parts: list[str] = ["[0:a]acopy[base]"]
    mix_labels: list[str] = ["[base]"]

    for i, (offset_s, cue_path) in enumerate(events, start=1):
        cmd.extend(["-i", str(cue_path)])
        delay_ms = max(0, int(round(offset_s * 1000)))
        lbl = f"[s{i}]"
        filter_parts.append(f"[{i}:a]adelay={delay_ms}|{delay_ms}[s{i}]")
        mix_labels.append(lbl)

    filter_parts.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0[sfx_out]"
    )
    cmd.extend([
        "-filter_complex", ";".join(filter_parts),
        "-map", "[sfx_out]",
        "-t", f"{total_dur:.3f}",
        "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
        str(out),
    ])
    _run_ffmpeg(cmd, "episode_sfx_mix")
    return out
