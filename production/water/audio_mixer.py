"""Cinematic FFmpeg Audio Mixer with Auto-Ducking & EBU R128 Mastering.

Combines up to three audio layers for TerraMind viral shorts:
  1. Primary Narration / Voiceover (mono/stereo WAV/MP3)
  2. Optional Orchestral Background Music (BGM) — automatically ducked beneath
     the voiceover using FFmpeg `sidechaincompress` so narration stays crystal clear
  3. Optional Native Clip SFX / Foley Bed — lightly attenuated and blended in

Final master is normalized to EBU R128 (-16 LUFS, -2.0 dBTP) at 44.1 kHz stereo
AAC so it passes TerraMind's `technical_qa.py` audio engineering contract.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class AudioMixConfig:
    target_lufs: float = -16.0
    true_peak_db: float = -2.0
    lra: float = 11.0
    bgm_volume: float = 0.24
    sfx_volume: float = 0.35
    duck_threshold: float = 0.04
    duck_ratio: float = 6.0
    duck_attack_ms: float = 25.0
    duck_release_ms: float = 320.0
    sample_rate: int = 44100
    bitrate: str = "192k"
    ffmpeg_path: str = "ffmpeg"


def build_mix_filtergraph(
    *,
    has_bgm: bool,
    has_sfx: bool,
    cfg: AudioMixConfig,
) -> tuple[str, str]:
    """Return `(filter_complex, output_label)` for FFmpeg audio mixing."""
    chains: list[str] = []
    # Input 0 is always voiceover
    chains.append(f"[0:a]aresample={cfg.sample_rate},aformat=channel_layouts=stereo[vo_raw]")

    mix_inputs: list[str] = []
    if has_bgm:
        # Split voiceover: one copy for final mix, one copy as sidechain detector
        chains.append("[vo_raw]asplit=2[vo_main][vo_sc]")
        mix_inputs.append("[vo_main]")
        chains.append(
            f"[1:a]aresample={cfg.sample_rate},aformat=channel_layouts=stereo,"
            f"volume={cfg.bgm_volume:.3f}[bgm_pre]"
        )
        chains.append(
            f"[bgm_pre][vo_sc]sidechaincompress="
            f"threshold={cfg.duck_threshold:.4f}:ratio={cfg.duck_ratio:.2f}:"
            f"attack={cfg.duck_attack_ms:.1f}:release={cfg.duck_release_ms:.1f}[bgm_ducked]"
        )
        mix_inputs.append("[bgm_ducked]")
        sfx_idx = 2
    else:
        mix_inputs.append("[vo_raw]")
        sfx_idx = 1

    if has_sfx:
        chains.append(
            f"[{sfx_idx}:a]aresample={cfg.sample_rate},aformat=channel_layouts=stereo,"
            f"volume={cfg.sfx_volume:.3f}[sfx_pre]"
        )
        mix_inputs.append("[sfx_pre]")

    if len(mix_inputs) > 1:
        chains.append(
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=2:normalize=0[pre_norm]"
        )
    else:
        chains.append(f"{mix_inputs[0]}acopy[pre_norm]")

    chains.append(
        f"[pre_norm]loudnorm=I={cfg.target_lufs:.1f}:TP={cfg.true_peak_db:.1f}:LRA={cfg.lra:.1f}[aout]"
    )
    return ";".join(chains), "[aout]"


def mix_cinematic_audio(
    voiceover_path: Path,
    output_path: Path,
    *,
    bgm_path: Path | None = None,
    sfx_path: Path | None = None,
    target_duration: float | None = None,
    config: AudioMixConfig | None = None,
) -> dict[str, Any]:
    """Mix voiceover + optional auto-ducked BGM + optional SFX into mastered audio."""
    cfg = config or AudioMixConfig()
    vo = Path(voiceover_path)
    if not vo.is_file():
        raise FileNotFoundError(f"Voiceover file not found: {vo}")

    bgm = Path(bgm_path) if bgm_path and Path(bgm_path).is_file() else None
    sfx = Path(sfx_path) if sfx_path and Path(sfx_path).is_file() else None

    filter_complex, out_label = build_mix_filtergraph(
        has_bgm=bgm is not None,
        has_sfx=sfx is not None,
        cfg=cfg,
    )

    cmd: list[str] = [cfg.ffmpeg_path, "-y", "-i", str(vo)]
    if bgm is not None:
        # Loop BGM infinitely so it always covers the full voiceover duration
        cmd.extend(["-stream_loop", "-1", "-i", str(bgm)])
    if sfx is not None:
        cmd.extend(["-i", str(sfx)])

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend(["-filter_complex", filter_complex, "-map", out_label])
    if target_duration is not None and target_duration > 0:
        cmd.extend(["-t", f"{target_duration:.3f}"])
    if out.suffix.lower() == ".wav":
        cmd.extend(["-c:a", "pcm_s16le", "-ar", str(cfg.sample_rate), "-ac", "2", str(out)])
    else:
        cmd.extend(["-c:a", "aac", "-b:a", cfg.bitrate, "-ar", str(cfg.sample_rate), "-ac", "2", str(out)])

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg audio mix failed ({proc.returncode}): {proc.stderr[-600:]}")

    return {
        "output_path": str(out),
        "voiceover": str(vo),
        "bgm_used": str(bgm) if bgm else None,
        "sfx_used": str(sfx) if sfx else None,
        "sidechain_ducking": bgm is not None,
        "target_lufs": cfg.target_lufs,
    }
