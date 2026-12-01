"""FFmpeg 1080x1920 24fps Cinematic Video Assembler for Google Flow / Gemini Omni Clips.

Turns a folder of imported 9:16 AI-generated clips (from Google Flow / Gemini Omni
Flash or Blender 2.5D renders) plus TerraMind's narration takes into a broadcast-ready
vertical MP4 master:
  1. Normalizes every scene clip to exact target resolution (default 1080x1920),
     24 fps, yuv420p, bt709, trimming or smoothly time-stretching/looping to match
     each scene's exact measured audio duration.
  2. Stitches scenes using FFmpeg `xfade` transitions mapped from `05_storyboard.json`
     (`whip_pan` -> `slideleft` kinetic pan, `zoom_through` -> `zoomin`, `wipe_left`
     -> `wipeleft`, `dip_to_dark` -> `fadeblack`, `dissolve` -> `fade`).
  3. Mixes narration + optional orchestral BGM (sidechain auto-ducked) + optional
     native clip SFX bed via `audio_mixer.py` to EBU R128 (-16 LUFS).
  4. Generates and burns word-level viral ASS subtitles (2-4 words, yellow active
     highlight, thick black outline, 18% bottom safe margin) via `viral_captions.py`.
  5. Writes `film.mp4` and `qa.json` (FFprobe verification metadata) into `job_dir`,
     and updates `episode.json` with `veo_clip_path` for Screening Room compatibility.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from production.water.audio_mixer import AudioMixConfig, mix_cinematic_audio
from production.water.auto_sfx import build_episode_sfx_track
from production.water.omni_flow_studio import discover_imported_clips
from production.water.viral_captions import CaptionStyle, generate_viral_ass

_XFADE_MAP: dict[str, str] = {
    "whip_pan": "slideleft",
    "whip_right": "slideright",
    "whip_up": "slideup",
    "whip": "slideleft",
    "slide_pan": "slideleft",
    "crash_zoom": "circleopen",
    "wipe_left": "wipeleft",
    "wipe_up": "wipeup",
    "zoom_through": "circleopen",
    "camera_push_through": "circleopen",
    "dip_to_dark": "fadeblack",
    "dip_cut": "fadeblack",
    "mask_reveal": "diagtl",
    "match_cut": "fade",
    "morph_dissolve": "smoothleft",
    "object_based_transition": "circleopen",
    "dissolve": "fade",
    "cut": "fade",
}


@dataclass
class AssemblyConfig:
    width: int = 1080
    height: int = 1920
    fps: int = 24
    transition_seconds: float = 0.17   # 4 frames @ 24 fps for ultra-snappy ZelvaStudio whip-pan
    crf: int = 19
    preset: str = "medium"
    prefer_whisper: bool = True
    whisper_model: str = "base.en"
    burn_captions: bool = True
    include_clip_sfx: bool = True
    enable_auto_sfx: bool = True
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"


def _run_ffmpeg(cmd: list[str], label: str) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg {label} failed ({proc.returncode}): {proc.stderr[-700:]}")


def _ffprobe_json(path: Path, ffprobe: str = "ffprobe") -> dict[str, Any]:
    cmd = [
        ffprobe, "-v", "quiet",
        "-print_format", "json",
        "-show_format", "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path}: {proc.stderr[-400:]}")
    return json.loads(proc.stdout or "{}")


def _escape_subtitles_filter_path(path: Path) -> str:
    """Escape path for FFmpeg `ass=` filter on Linux/WSL."""
    raw = str(path.resolve())
    return raw.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def _concat_scene_audio(
    audio_files: list[Path],
    output_wav: Path,
    *,
    ffmpeg: str = "ffmpeg",
) -> Path:
    """Concatenate per-scene voice takes into one continuous stereo 44.1kHz WAV."""
    list_file = output_wav.with_suffix(".concat.txt")
    lines = [f"file '{p.resolve().as_posix()}'" for p in audio_files]
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cmd = [
        ffmpeg, "-y", "-f", "concat", "-safe", "0",
        "-i", str(list_file),
        "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
        str(output_wav),
    ]
    _run_ffmpeg(cmd, "concat_audio")
    return output_wav


_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _animate_still_image_to_clip(
    src_img: Path,
    dst_clip: Path,
    target_duration: float,
    cfg: AssemblyConfig,
    *,
    scene_index: int = 1,
    camera_hint: str = "",
) -> Path:
    """Turn a 0-credit 9:16 still image into a smooth 24fps 2.5D Ken Burns clip (FFmpeg 4.4.2 safe)."""
    dur = max(0.8, float(target_duration))
    frames = max(12, int(round(dur * cfg.fps)))
    hint = str(camera_hint or "").lower()

    # Scale up slightly first so zoompan stays crisp without pixelation
    pre_w, pre_h = cfg.width * 2, cfg.height * 2
    mode = scene_index % 5
    if "crash" in hint or "snap" in hint or scene_index == 1 or mode == 0:
        # Punchy ZelvaStudio crash-zoom: rapid 1.00 -> 1.24 push in first 35% then hold-drift
        zp = f"zoompan=z='min(1.24,1+0.24*min(1,on/max(8,{int(frames*0.35)})))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={cfg.width}x{cfg.height}:fps={cfg.fps}"
    elif "zoom" in hint or "push" in hint or mode == 1:
        # Smooth push-in zoom 1.00 -> 1.16
        zp = f"zoompan=z='min(1.16,1+0.16*on/{frames})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={cfg.width}x{cfg.height}:fps={cfg.fps}"
    elif "pull" in hint or "out" in hint or mode == 2:
        # Smooth dolly-out 1.16 -> 1.00
        zp = f"zoompan=z='max(1.0,1.16-0.16*on/{frames})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={cfg.width}x{cfg.height}:fps={cfg.fps}"
    elif "pan" in hint or "track" in hint or mode == 3:
        # Lateral tracking pan at 1.12x zoom
        zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*on/{frames}':y='ih/2-(ih/zoom/2)':d={frames}:s={cfg.width}x{cfg.height}:fps={cfg.fps}"
    else:
        # Subtle upward crane tilt at 1.12x zoom
        zp = f"zoompan=z='1.12':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*(1-on/{frames})':d={frames}:s={cfg.width}x{cfg.height}:fps={cfg.fps}"

    vf = (
        f"scale={pre_w}:{pre_h}:force_original_aspect_ratio=increase,"
        f"crop={pre_w}:{pre_h},"
        f"{zp},setsar=1,format=yuv420p"
    )
    cmd = [
        cfg.ffmpeg_path, "-y",
        "-loop", "1", "-i", str(src_img),
        "-t", f"{dur:.3f}",
        "-vf", vf,
        "-an",
        "-c:v", "libx264", "-preset", "fast", "-crf", "17",
        "-pix_fmt", "yuv420p",
        str(dst_clip),
    ]
    _run_ffmpeg(cmd, f"animate_img_{src_img.name}")
    return dst_clip


def _normalize_clip_to_duration(
    src_clip: Path,
    dst_clip: Path,
    target_duration: float,
    cfg: AssemblyConfig,
    *,
    scene_index: int = 1,
    camera_hint: str = "",
) -> Path:
    if src_clip.suffix.lower() in _IMAGE_EXTS:
        return _animate_still_image_to_clip(src_clip, dst_clip, target_duration, cfg, scene_index=scene_index, camera_hint=camera_hint)
    """Normalize clip to WxH @ fps and exact `target_duration` WITHOUT ever looping back to frame 0."""
    dur = max(0.6, float(target_duration))
    probe = _ffprobe_json(src_clip, ffprobe=cfg.ffprobe_path)
    src_dur = float((probe.get("format") or {}).get("duration") or dur)
    if src_dur <= 0.1:
        src_dur = dur

    vf_parts = [
        f"scale={cfg.width}:{cfg.height}:force_original_aspect_ratio=increase",
        f"crop={cfg.width}:{cfg.height}",
    ]
    # Anti-looping: if source is slightly shorter than target, smoothly slow down (up to 1.28x)
    # and clone final frame for any tiny remainder — NEVER jump back to frame 0.
    if src_dur < dur:
        stretch = min(1.75, dur / max(0.2, src_dur))
        vf_parts.append(f"setpts={stretch:.4f}*PTS")
        stretched_dur = src_dur * stretch
        if stretched_dur < dur + 0.05:
            pad_sec = round((dur - stretched_dur) + 0.15, 3)
            vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_sec:.3f}")

    vf_parts.extend([f"fps={cfg.fps}", "setsar=1", "format=yuv420p"])
    cmd = [
        cfg.ffmpeg_path, "-y",
        "-i", str(src_clip),
        "-t", f"{dur:.3f}",
        "-vf", ",".join(vf_parts),
        "-an",
        "-c:v", "libx264", "-preset", "fast", "-crf", "17",
        "-pix_fmt", "yuv420p",
        str(dst_clip),
    ]
    _run_ffmpeg(cmd, f"normalize_{src_clip.name}")
    return dst_clip


def _extract_clip_sfx_segment(
    src_clip: Path,
    dst_wav: Path,
    target_duration: float,
    cfg: AssemblyConfig,
) -> Path:
    """Extract native SFX audio from a Flow clip (or clean silence if clip has no audio)."""
    dur = max(0.6, float(target_duration))
    if src_clip.suffix.lower() in _IMAGE_EXTS:
        has_audio = False
    else:
        probe = _ffprobe_json(src_clip, ffprobe=cfg.ffprobe_path)
        has_audio = any(s.get("codec_type") == "audio" for s in (probe.get("streams") or []))
    if has_audio:
        cmd = [
            cfg.ffmpeg_path, "-y", "-i", str(src_clip),
            "-af", f"apad,atrim=0:{dur:.3f},aresample=44100,aformat=channel_layouts=stereo",
            "-c:a", "pcm_s16le", str(dst_wav),
        ]
    else:
        cmd = [
            cfg.ffmpeg_path, "-y", "-f", "lavfi",
            "-i", "anullsrc=r=44100:cl=stereo",
            "-t", f"{dur:.3f}",
            "-c:a", "pcm_s16le", str(dst_wav),
        ]
    _run_ffmpeg(cmd, f"sfx_{src_clip.name}")
    return dst_wav


def _stitch_clips_with_transitions(
    norm_clips: list[Path],
    clip_durations: list[float],
    transitions: list[str],
    output_video: Path,
    cfg: AssemblyConfig,
) -> Path:
    """Stitch normalized clips with FFmpeg `xfade` (whip-pan, zoom, dissolve, etc.)."""
    if len(norm_clips) == 1:
        cmd = [cfg.ffmpeg_path, "-y", "-i", str(norm_clips[0]), "-c", "copy", str(output_video)]
        _run_ffmpeg(cmd, "copy_single_clip")
        return output_video

    tr_dur = max(0.12, min(0.50, float(cfg.transition_seconds)))
    cmd: list[str] = [cfg.ffmpeg_path, "-y"]
    for p in norm_clips:
        cmd.extend(["-i", str(p)])

    filter_parts: list[str] = []
    # Reset timestamps per stream for exact xfade offsets
    for i in range(len(norm_clips)):
        filter_parts.append(f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS[v{i}]")

    prev_label = "[v0]"
    running_duration = clip_durations[0]

    for i in range(1, len(norm_clips)):
        raw_tr = str(transitions[i - 1] if i - 1 < len(transitions) else "whip_pan").strip().lower()
        xf_name = _XFADE_MAP.get(raw_tr, "slideleft")
        eff_tr = min(tr_dur, max(0.08, min(running_duration, clip_durations[i]) * 0.35))
        offset = max(0.05, running_duration - eff_tr)
        out_label = f"[vx{i}]" if i < len(norm_clips) - 1 else "[vout]"
        filter_parts.append(
            f"{prev_label}[v{i}]xfade=transition={xf_name}:duration={eff_tr:.3f}:offset={offset:.3f}{out_label}"
        )
        prev_label = out_label
        running_duration = offset + clip_durations[i]

    cmd.extend([
        "-filter_complex", ";".join(filter_parts),
        "-map", "[vout]",
        "-r", str(cfg.fps),
        "-c:v", "libx264", "-preset", "fast", "-crf", "17",
        "-pix_fmt", "yuv420p",
        str(output_video),
    ])
    _run_ffmpeg(cmd, "stitch_xfade")
    return output_video


def assemble_cinematic_episode(
    job_dir: Path,
    *,
    clips_dir: Path | None = None,
    bgm_path: Path | None = None,
    voiceover_path: Path | None = None,
    config: AssemblyConfig | None = None,
) -> dict[str, Any]:
    """Assemble imported Flow/Omni clips + audio + viral captions into `<job_dir>/film.mp4`."""
    cfg = config or AssemblyConfig()
    jdir = Path(job_dir)
    episode_path = jdir / "episode.json"
    if not episode_path.is_file():
        raise FileNotFoundError(f"episode.json not found in {jdir}")

    episode = json.loads(episode_path.read_text(encoding="utf-8"))
    scenes = episode.get("scenes") if isinstance(episode.get("scenes"), list) else []
    if not scenes:
        raise ValueError("episode.json contains no scenes to assemble.")

    discovery = discover_imported_clips(
        jdir,
        len(scenes),
        clips_dir=clips_dir,
        ffprobe=cfg.ffprobe_path,
    )
    if not discovery["complete"]:
        raise RuntimeError(
            f"Missing or invalid scene clips in {discovery['clips_dir']}. "
            f"Found {discovery['found_count']}/{discovery['expected_count']}; "
            f"missing scenes: {discovery['missing_scenes']}; errors: {discovery.get('errors')}"
        )

    with tempfile.TemporaryDirectory(prefix="terramind_cinematic_") as tmp_str:
        tmp = Path(tmp_str)

        # 1. Resolve per-scene durations & combined voiceover track
        scene_durations: list[float] = []
        scene_audio_paths: list[Path] = []
        for idx, sc in enumerate(scenes, start=1):
            audio_rel = str(sc.get("audio") or sc.get("audio_path") or "").strip()
            a_path = (jdir / audio_rel) if audio_rel and not Path(audio_rel).is_absolute() else Path(audio_rel) if audio_rel else None
            if a_path and a_path.is_file():
                probe = _ffprobe_json(a_path, ffprobe=cfg.ffprobe_path)
                dur = float((probe.get("format") or {}).get("duration") or sc.get("duration_seconds") or 4.0)
                scene_audio_paths.append(a_path)
            else:
                dur = float(sc.get("duration_seconds") or sc.get("duration") or discovery["clips"][idx]["duration_seconds"] or 4.0)
            scene_durations.append(round(max(0.8, dur), 3))

        if voiceover_path and Path(voiceover_path).is_file():
            combined_vo = Path(voiceover_path)
            vo_probe = _ffprobe_json(combined_vo, ffprobe=cfg.ffprobe_path)
            vo_dur = float((vo_probe.get("format") or {}).get("duration") or 0.0)
            est_total = sum(scene_durations)
            if vo_dur > 1.0 and est_total > 0.1 and abs(vo_dur - est_total) > 0.3:
                scale = (vo_dur + 0.35) / est_total
                scene_durations = [round(max(0.8, d * scale), 3) for d in scene_durations]
        elif scene_audio_paths and len(scene_audio_paths) == len(scenes):
            combined_vo = _concat_scene_audio(scene_audio_paths, tmp / "combined_vo.wav", ffmpeg=cfg.ffmpeg_path)
        else:
            # Generate silent track matching total duration if assembling visual preview without audio
            total_s = sum(scene_durations)
            combined_vo = tmp / "silent_vo.wav"
            _run_ffmpeg([
                cfg.ffmpeg_path, "-y", "-f", "lavfi",
                "-i", f"anullsrc=r=44100:cl=stereo",
                "-t", f"{total_s:.3f}",
                "-c:a", "pcm_s16le", str(combined_vo),
            ], "silent_vo")

        # 2. Compensate scene durations slightly so xfade overlaps land on exact narration duration
        tr_pad = cfg.transition_seconds if len(scenes) > 1 else 0.0
        norm_clips: list[Path] = []
        norm_durations: list[float] = []
        transitions: list[str] = []
        sfx_segments: list[Path] = []
        has_any_native_audio = False

        for idx, sc in enumerate(scenes, start=1):
            src_clip = Path(discovery["clips"][idx]["path"])
            sc["veo_clip_path"] = str(src_clip)
            pad = tr_pad if idx < len(scenes) else 0.0
            clip_dur = round(scene_durations[idx - 1] + pad, 3)
            norm_path = tmp / f"norm_{idx:02d}.mp4"
            _normalize_clip_to_duration(src_clip, norm_path, clip_dur, cfg, scene_index=idx, camera_hint=str(sc.get('camera') or ''))
            norm_clips.append(norm_path)
            norm_durations.append(clip_dur)
            transitions.append(str(sc.get("transition") or "whip_pan"))
            if discovery['clips'][idx].get('has_audio'):
                has_any_native_audio = True
            if cfg.include_clip_sfx:
                sfx_seg = tmp / f"sfx_{idx:02d}.wav"
                _extract_clip_sfx_segment(src_clip, sfx_seg, scene_durations[idx - 1], cfg)
                sfx_segments.append(sfx_seg)

        # 3. Stitch video with transitions
        stitched_video = _stitch_clips_with_transitions(
            norm_clips, norm_durations, transitions, tmp / "stitched.mp4", cfg
        )

        # 4. Mix audio (narration + optional sidechain-ducked orchestral BGM + EBU R128)
        stitched_probe = _ffprobe_json(stitched_video, ffprobe=cfg.ffprobe_path)
        video_dur = float((stitched_probe.get("format") or {}).get("duration") or sum(scene_durations))
        master_audio = tmp / "master_audio.m4a"
        if cfg.include_clip_sfx and has_any_native_audio and sfx_segments:
            native_sfx_wav = _concat_scene_audio(sfx_segments, tmp / "native_sfx.wav", ffmpeg=cfg.ffmpeg_path)
        elif cfg.enable_auto_sfx:
            native_sfx_wav = build_episode_sfx_track(
                scene_durations, transitions, tmp / "auto_sfx.wav", work_dir=tmp, ffmpeg=cfg.ffmpeg_path
            )
        else:
            native_sfx_wav = None
        audio_report = mix_cinematic_audio(
            combined_vo,
            master_audio,
            bgm_path=bgm_path,
            sfx_path=native_sfx_wav,
            target_duration=video_dur,
            config=AudioMixConfig(ffmpeg_path=cfg.ffmpeg_path, sfx_volume=0.30),
        )

        # 5. Generate viral word-level ASS captions (18% bottom safe margin)
        ass_path = jdir / "viral_captions.ass"
        caption_report = None
        if cfg.burn_captions:
            caption_style = CaptionStyle(
                play_res_x=cfg.width,
                play_res_y=cfg.height,
                font_size=max(44, int(round(cfg.height * 0.036))),
            )
            caption_report = generate_viral_ass(
                ass_path,
                audio_path=combined_vo,
                scenes=scenes,
                scene_durations=scene_durations,
                prefer_whisper=cfg.prefer_whisper,
                whisper_model=cfg.whisper_model,
                style=caption_style,
            )

        # 6. Final H.264/AAC encode with burned-in captions
        film_path = jdir / "film.mp4"
        final_cmd = [
            cfg.ffmpeg_path, "-y",
            "-i", str(stitched_video),
            "-i", str(master_audio),
        ]
        if cfg.burn_captions and ass_path.is_file() and (caption_report or {}).get("word_count", 0) > 0:
            esc = _escape_subtitles_filter_path(ass_path)
            final_cmd.extend(["-vf", f"ass='{esc}'"])
        final_cmd.extend([
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.1",
            "-preset", cfg.preset, "-crf", str(cfg.crf),
            "-pix_fmt", "yuv420p",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-r", str(cfg.fps),
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            "-movflags", "+faststart",
            "-shortest",
            str(film_path),
        ])
        _run_ffmpeg(final_cmd, "final_encode")

    # 7. Persist updated episode.json & qa.json for Technical QA + Screening Room
    final_probe = _ffprobe_json(film_path, ffprobe=cfg.ffprobe_path)
    episode["renderer_backend"] = "cinematic_flow_assembler"
    episode["resolution"] = f"{cfg.width}x{cfg.height}"
    episode_path.write_text(json.dumps(episode, indent=2, ensure_ascii=False), encoding="utf-8")

    qa_payload = {
        "renderer": "cinematic_flow_assembler",
        "film": str(film_path),
        "probe": final_probe,
        "audio_mix": audio_report,
        "captions": caption_report,
        "clips_used": {str(k): v["path"] for k, v in discovery["clips"].items()},
    }
    qa_path = jdir / "qa.json"
    qa_path.write_text(json.dumps(qa_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "status": "ASSEMBLED",
        "film": str(film_path),
        "qa_json": str(qa_path),
        "captions_ass": str(ass_path) if cfg.burn_captions else None,
        "duration_seconds": round(float((final_probe.get("format") or {}).get("duration") or 0.0), 3),
        "resolution": f"{cfg.width}x{cfg.height}",
        "fps": cfg.fps,
        "audio_mix": audio_report,
        "captions": caption_report,
    }
