"""Google Flow / Gemini Omni Flash Hybrid Studio Kit for TerraMind.

Bridges TerraMind's existing 12-agent storyboard pipeline (`05_storyboard.json` /
`episode.json`) with Google AI Pro's cloud video generation tools (1,000 Google
Flow credits + Gemini Omni Flash + Nano Banana) at $0 extra GCP API cost:

  1. `export_flow_kit(job_dir, episode, ...)`:
     Generates `<job_dir>/flow_kit/` containing:
       - `character_bible.json` & `character_bible_prompts.md`:
         Locked 2.5D editorial cartoon style anchor & recurring character prompts
         for Nano Banana / Google Flow *Reference Ingredients*.
       - `flow_prompts.json` & `flow_shot_sheet.md`:
         Copy-paste-ready 9:16 video prompts for Google Flow (Gemini Omni Flash),
         enriched with explicit 3D camera moves (dolly-in, orbit, bird's-eye,
         corridor tracking), volumetric lighting, and whip-pan transition cues.
       - `clips/` drop-folder expecting `scene_01.mp4` .. `scene_NN.mp4`.

  2. `discover_imported_clips(job_dir, scene_count)`:
     Scans `<job_dir>/flow_kit/clips/` (and optional custom folder), validates
     each clip with `ffprobe`, and maps them deterministically onto `episode["scenes"]`
     via `scene["veo_clip_path"]` so both `cinematic_assembler.py` and the legacy
     `water_render.build` can consume them seamlessly.
"""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STYLE_PRESETS: dict[str, dict[str, Any]] = {
    "viral_history_25d": {
        "name": "Viral History 2.5D Hybrid Editorial Cartoon",
        "art_direction": (
            "2.5D hybrid animation: expressive 2D hand-drawn cel-shaded cartoon characters "
            "with thick black ink outlines, flat editorial colors, rosy blush cheeks, and "
            "exaggerated silhouettes placed inside stylized 3D architectural environments "
            "with volumetric sunlight shafts (god rays) and sharp dynamic ground shadows."
        ),
        "color_palette": (
            "High-contrast complementary palette: cobalt royal blue architecture and deep "
            "night indigo shadows balanced against warm gold, ochre, crimson banners, and "
            "sunlit sandstone."
        ),
        "camera_grammar": (
            "24fps cinema framing, smooth 3D camera dolly-in/out, dramatic low-angle hero "
            "shots, orbital turns around action, and bird's-eye crane reveals; 2D character "
            "animation timed snappily on twos."
        ),
        "negative_constraints": (
            "No photorealistic 3D skin, no generic corporate flat vector, no on-screen text "
            "or subtitles inside the generated clip, no watermark, no warped extra fingers."
        ),
        "target_duration_seconds": 75.0,
        "ideal_shot_seconds": 4.0,
    },
    "rich_illustrated_cartoon": {
        "name": "TerraMind Rich Illustrated Cartoon Explainer",
        "art_direction": (
            "Rich 2D illustrated cartoon explainer with crisp ink outlines, recognizable "
            "physical environments, cutaway mechanisms, and a consistent topic guide."
        ),
        "color_palette": "Topic-adaptive vibrant editorial palette with high foreground contrast.",
        "camera_grammar": "24fps smooth push-in, tracking pan, and clean cutaway reveals.",
        "negative_constraints": "No on-screen labels, no generic neon abstract circles, no text.",
        "target_duration_seconds": 80.0,
        "ideal_shot_seconds": 6.0,
    },
}

_CAMERA_DIRECTIVES: tuple[str, ...] = (
    "Dramatic close-up snap zoom-in on shocked expression, then whip-tilt into wide courtyard",
    "Smooth 3D orbital camera sweep around the central action with volumetric sunbeams",
    "Medium tracking shot following character transformation with crisp ground shadows",
    "Low-angle heroic push-in highlighting power shift against towering 3D architecture",
    "High bird's-eye crane shot looking down over the full hall and crowd",
    "Slow cinematic 3D corridor dolly-out as the protagonist walks toward the camera",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_style_preset(name: str | None) -> dict[str, Any]:
    key = str(name or "viral_history_25d").strip().lower()
    return STYLE_PRESETS.get(key, STYLE_PRESETS["viral_history_25d"])


def _probe_video_clip(clip_path: Path, ffprobe: str = "ffprobe") -> dict[str, Any]:
    """Validate a video clip with ffprobe and return dimensions, fps, duration, audio presence."""
    cmd = [
        ffprobe, "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate",
        "-of", "json",
        str(clip_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {clip_path}: {proc.stderr.strip()}")
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v_stream:
        raise RuntimeError(f"No video stream found in {clip_path}")
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = float((data.get("format") or {}).get("duration") or 0.0)
    return {
        "path": str(clip_path),
        "width": int(v_stream.get("width") or 0),
        "height": int(v_stream.get("height") or 0),
        "codec": str(v_stream.get("codec_name") or ""),
        "r_frame_rate": str(v_stream.get("r_frame_rate") or "24/1"),
        "duration_seconds": round(dur, 3),
        "has_audio": a_stream is not None,
    }


def build_character_bible(
    episode: dict[str, Any],
    *,
    style_preset: str = "viral_history_25d",
) -> dict[str, Any]:
    """Generate a deterministic Character Bible & Style Anchor specification for Nano Banana / Flow."""
    preset = get_style_preset(style_preset)
    topic = str(episode.get("topic") or episode.get("title") or "Historical Story").strip()
    mascot = episode.get("mascot_bible") if isinstance(episode.get("mascot_bible"), dict) else {}
    guide_desc = str(
        mascot.get("character")
        or f"Distinctive protagonist central to '{topic}', drawn with exaggerated editorial silhouette"
    ).strip()

    reference_assets = [
        {
            "id": "ref_01_protagonist_sheet",
            "filename": "ref_01_protagonist.png",
            "purpose": "Primary character turnaround (front, 3/4, profile) for Google Flow Reference Ingredients",
            "nano_banana_prompt": (
                f"Character turnaround sheet (front view, 3/4 view, side profile) on plain neutral background. "
                f"Subject: {guide_desc}. Topic context: {topic}. "
                f"Style: {preset['art_direction']} {preset['color_palette']} "
                f"Keep costume embroidery, facial features, and proportions strictly identical across all views. "
                f"{preset['negative_constraints']}"
            ),
        },
        {
            "id": "ref_02_world_anchor",
            "filename": "ref_02_world_anchor.png",
            "purpose": "Primary 3D-style architectural setting & lighting anchor",
            "nano_banana_prompt": (
                f"Vertical 9:16 establishing background key art (no characters) for '{topic}'. "
                f"Stylized 3D architectural environment with clean geometric depth, dramatic volumetric "
                f"sunbeams (god rays), and crisp shadow lines. {preset['color_palette']} "
                f"{preset['negative_constraints']}"
            ),
        },
    ]

    return {
        "schema": "terramind_character_bible_v1",
        "topic": topic,
        "style_preset": style_preset,
        "art_direction": preset["art_direction"],
        "color_palette": preset["color_palette"],
        "camera_grammar": preset["camera_grammar"],
        "negative_constraints": preset["negative_constraints"],
        "reference_assets": reference_assets,
        "generated_at": _utc_now(),
    }


def build_flow_shot_prompts(
    episode: dict[str, Any],
    *,
    style_preset: str = "viral_history_25d",
) -> list[dict[str, Any]]:
    """Convert `episode['scenes']` into Google Flow / Gemini Omni Flash 9:16 shot prompts."""
    preset = get_style_preset(style_preset)
    scenes = episode.get("scenes") if isinstance(episode.get("scenes"), list) else []
    total = max(1, len(scenes))
    shots: list[dict[str, Any]] = []

    for idx, sc in enumerate(scenes, start=1):
        dur = round(float(sc.get("duration_seconds") or sc.get("duration") or 5.0), 2)
        vis = str(sc.get("visual_description") or sc.get("visual") or "").strip()
        cam = str(sc.get("camera") or _CAMERA_DIRECTIVES[(idx - 1) % len(_CAMERA_DIRECTIVES)]).strip()
        motion = str(sc.get("motion") or "Expressive character action with dynamic foreground-background parallax.").strip()
        sfx = str(sc.get("sound_effect") or "Cinematic orchestral underscore and crisp physical foley.").strip()
        trans = str(sc.get("transition") or ("whip_pan" if idx % 2 == 0 else "cut")).strip()
        narr = str(sc.get("narration_segment") or sc.get("narration") or "").strip()
        char_action = str(sc.get("character_action") or "").strip()

        # Clamp recommended clip request to Gemini Omni Flash / Flow sweet spot (4-12s)
        recommended_clip_sec = max(4, min(12, int(round(dur))))

        flow_prompt = (
            f"Vertical 9:16, 24fps. {preset['art_direction']} {preset['color_palette']} "
            f"Scene {idx}/{total}: {vis} "
            f"{('Character action: ' + char_action + '. ') if char_action and not char_action.lower().startswith('none') else ''}"
            f"Motion: {motion} Camera: {cam}. "
            f"Audio/SFX cue: {sfx}. "
            f"Maintain strict character and costume continuity with attached Reference Ingredients. "
            f"{preset['negative_constraints']}"
        )

        shots.append({
            "scene_number": idx,
            "expected_filename": f"scene_{idx:02d}.mp4",
            "target_duration_seconds": dur,
            "recommended_flow_clip_seconds": recommended_clip_sec,
            "transition_out": trans,
            "camera_move": cam,
            "sfx_cue": sfx,
            "narration_segment": narr,
            "reference_ingredients": ["ref_01_protagonist.png", "ref_02_world_anchor.png"],
            "flow_prompt": flow_prompt,
        })

    return shots


def export_flow_kit(
    job_dir: Path,
    episode: dict[str, Any],
    *,
    style_preset: str = "viral_history_25d",
) -> dict[str, Any]:
    """Write complete Google Flow / Gemini Omni Flash production kit into `<job_dir>/flow_kit/`."""
    jdir = Path(job_dir)
    kit_dir = jdir / "flow_kit"
    refs_dir = kit_dir / "references"
    clips_dir = kit_dir / "clips"
    refs_dir.mkdir(parents=True, exist_ok=True)
    clips_dir.mkdir(parents=True, exist_ok=True)

    bible = build_character_bible(episode, style_preset=style_preset)
    shots = build_flow_shot_prompts(episode, style_preset=style_preset)

    bible_json = kit_dir / "character_bible.json"
    shots_json = kit_dir / "flow_prompts.json"
    bible_md = kit_dir / "character_bible_prompts.md"
    shots_md = kit_dir / "flow_shot_sheet.md"

    bible_json.write_text(json.dumps(bible, indent=2, ensure_ascii=False), encoding="utf-8")
    shots_json.write_text(json.dumps({
        "schema": "terramind_flow_prompts_v1",
        "topic": bible["topic"],
        "style_preset": style_preset,
        "clip_count": len(shots),
        "shots": shots,
        "generated_at": _utc_now(),
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    # Human-friendly copy-paste Markdown guides for Google Flow / Nano Banana
    md_bible_lines = [
        f"# Character Bible & Style Anchor — {bible['topic']}",
        "",
        f"**Preset:** `{style_preset}`",
        "",
        "Generate kedua gambar berikut di **Gemini Pro (Nano Banana)** lalu simpan di `flow_kit/references/` dan unggah ke **Google Flow** sebagai *Reference Ingredients*:",
        "",
    ]
    for ref in bible["reference_assets"]:
        md_bible_lines.extend([
            f"## {ref['filename']} ({ref['purpose']})",
            "```text",
            ref["nano_banana_prompt"],
            "```",
            "",
        ])
    bible_md.write_text("\n".join(md_bible_lines), encoding="utf-8")

    md_shot_lines = [
        f"# Google Flow / Gemini Omni Flash Shot Sheet — {bible['topic']}",
        "",
        f"Total adegan: **{len(shots)}**. Pilih rasio **9:16** di [Google Flow](https://flow.google.com/), lampirkan gambar dari `flow_kit/references/`, lalu simpan hasil MP4 ke `flow_kit/clips/` dengan nama file persis di bawah ini:",
        "",
    ]
    for sh in shots:
        md_shot_lines.extend([
            f"## Scene {sh['scene_number']:02d} -> `flow_kit/clips/{sh['expected_filename']}` ({sh['target_duration_seconds']}s | transisi: `{sh['transition_out']}`)",
            f"> **Narasi:** {sh['narration_segment']}",
            "",
            "```text",
            sh["flow_prompt"],
            "```",
            "",
        ])
    shots_md.write_text("\n".join(md_shot_lines), encoding="utf-8")

    return {
        "kit_dir": str(kit_dir),
        "references_dir": str(refs_dir),
        "clips_dir": str(clips_dir),
        "character_bible_json": str(bible_json),
        "character_bible_md": str(bible_md),
        "flow_prompts_json": str(shots_json),
        "flow_shot_sheet_md": str(shots_md),
        "shot_count": len(shots),
    }


def _extract_scene_index(filename: str) -> int | None:
    m = re.search(r"(?:scene|shot|clip)[_-]?0*(\d+)", filename, re.IGNORECASE)
    if m:
        return int(m.group(1))
    m2 = re.match(r"^0*(\d+)\.", filename)
    return int(m2.group(1)) if m2 else None


def discover_imported_clips(
    job_dir: Path,
    scene_count: int,
    *,
    clips_dir: Path | None = None,
    ffprobe: str = "ffprobe",
) -> dict[str, Any]:
    """Discover and validate imported MP4/MOV/WebM clips mapped to scene indices 1..N."""
    cdir = Path(clips_dir) if clips_dir else Path(job_dir) / "flow_kit" / "clips"
    if not cdir.is_dir():
        return {
            "clips_dir": str(cdir),
            "found_count": 0,
            "expected_count": scene_count,
            "complete": False,
            "missing_scenes": list(range(1, scene_count + 1)),
            "clips": {},
        }

    video_exts = {".mp4", ".mov", ".webm", ".mkv"}
    candidates = sorted(p for p in cdir.iterdir() if p.is_file() and p.suffix.lower() in video_exts)

    mapped: dict[int, Path] = {}
    unindexed: list[Path] = []
    for p in candidates:
        idx = _extract_scene_index(p.name)
        if idx is not None and 1 <= idx <= scene_count and idx not in mapped:
            mapped[idx] = p
        else:
            unindexed.append(p)

    # Fill any remaining slots in sorted filename order
    for slot in range(1, scene_count + 1):
        if slot not in mapped and unindexed:
            mapped[slot] = unindexed.pop(0)

    probed: dict[int, dict[str, Any]] = {}
    errors: dict[int, str] = {}
    for slot, path in sorted(mapped.items()):
        try:
            probed[slot] = _probe_video_clip(path, ffprobe=ffprobe)
        except Exception as exc:
            errors[slot] = str(exc)

    missing = [i for i in range(1, scene_count + 1) if i not in probed]
    return {
        "clips_dir": str(cdir),
        "found_count": len(probed),
        "expected_count": scene_count,
        "complete": len(missing) == 0 and not errors,
        "missing_scenes": missing,
        "errors": errors,
        "clips": probed,
    }
