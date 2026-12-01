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
            "Retro European indie 2.5D editorial comic animation (ZelvaStudio style): bold rough "
            "black ink outlines, flat pop cel colors without glossy anime shading, exaggerated "
            "funny caricature facial proportions, rosy blush cheeks, placed inside stylized 3D "
            "architectural environments with volumetric sunbeams (god rays) and crisp ground shadows."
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
            "NO glossy modern anime style, NO photorealistic 3D skin, NO generic corporate vector, "
            "NO on-screen text or subtitles inside the generated clip, NO watermark."
        ),
        "target_duration_seconds": 75.0,
        "ideal_shot_seconds": 4.0,
        "char_block": (
            "[CHAR] Style: 2D animation character art in a gritty modern European comic-book look. "
            "Clean, controlled black ink outlines of even thin-to-medium weight, slightly hand-made, never sketchy. "
            "Short scratchy ink tick marks along cloth folds, arms, and hair strands (no crosshatching). "
            "Flat matte cel fills with zero gradients, zero soft shading, zero glossy highlights, zero rim light, "
            "at most one hard-edged darker shadow tone. Natural body proportions with expressive, slightly raw "
            "caricatured faces (not cute, not Disney, not glossy anime). Warm editorial skin tone (#E8A298, "
            "warmer than beige, subtler than salmon). No text, no captions, no labels, no border."
        ),
        "env_block": (
            "[ENV] Style: background painting for a 2D animated film in a gritty modern European comic-book look. "
            "Black ink outlines on near and mid-ground objects with short scratchy texture strokes for woodgrain, "
            "stone cracks, and foliage; line work thins out in the distance. Flat matte color with one hard-edged "
            "shadow tone per surface, zero glossy 3D render look. Rich dark editorial contrast: deep near-black "
            "slate/indigo shadows balanced with warm amber, ochre, or terracotta key light (never pastel or washed out). "
            "Simple uncluttered composition. No text, no captions, no border."
        ),
        "lens_block": (
            "[LENS] Close-up framing: background behind the character is a separate soft painted layer of simple "
            "large shapes, heavily blurred like a wide-open long lens with no outlines, so the crisp flat-inked "
            "character pops cleanly forward."
        ),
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


_IMAGE_MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_VIDEO_MEDIA_EXTS = {".mp4", ".mov", ".webm", ".mkv"}


def _probe_media_asset(asset_path: Path, ffprobe: str = "ffprobe") -> dict[str, Any]:
    """Validate either a video clip or a 0-credit still image asset."""
    if asset_path.suffix.lower() in _IMAGE_MEDIA_EXTS:
        from PIL import Image
        with Image.open(asset_path) as im:
            w, h = im.size
        return {
            "path": str(asset_path),
            "filename": asset_path.name,
            "media_type": "image",
            "width": int(w),
            "height": int(h),
            "codec": asset_path.suffix.lower().lstrip("."),
            "r_frame_rate": "24/1",
            "duration_seconds": 0.0,
            "has_audio": False,
        }
    info = _probe_video_clip(asset_path, ffprobe=ffprobe)
    info["filename"] = asset_path.name
    info["media_type"] = "video"
    return info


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


_HUMAN_CHARACTER_RE = re.compile(
    r"\b("
    r"person|people|human|man|men|woman|women|boy|girl|child|children|adult|elder|"
    r"king|queen|emperor|empress|prince|princess|sultan|pharaoh|tsar|caesar|"
    r"general|commander|warlord|samurai|shogun|knight|soldier|soldiers|warrior|guard|guards|"
    r"officer|captain|admiral|pilot|pilots|sailor|sailors|pirate|pirates|crew|"
    r"merchant|dealer|trader|banker|noble|aristocrat|peasant|villager|farmer|worker|miner|"
    r"diver|divers|scientist|doctor|physician|engineer|scholar|monk|priest|bishop|pope|"
    r"judge|governor|minister|senator|president|dictator|ruler|leader|chieftain|"
    r"rival|villain|antagonist|traitor|spy|thief|con\s+artist|detective|hunter|explorer|"
    r"uncle|brother|sister|father|mother|husband|wife|son|daughter"
    r")\b",
    re.IGNORECASE,
)

_HUMAN_ATTIRE_RE = re.compile(
    r"\b("
    r"wearing|dressed|mustache|moustache|beard|hairstyle|spectacles|glasses|"
    r"robe|robes|tunic|suit|coat|jacket|armor|armour|uniform|helmet|hat|bowler|dress|cloak"
    r")\b",
    re.IGNORECASE,
)

_NON_HUMAN_OBJECT_ENV_RE = re.compile(
    r"\b("
    r"jungle|foliage|canopy|rainforest|forest|woods|trees|tree|bush|vines|"
    r"storm|thunderstorm|hurricane|typhoon|cyclone|blizzard|tornado|wind|lightning|clouds|"
    r"river|stream|waterfall|rapids|swamp|marsh|lake|"
    r"sea|ocean|waves|tsunami|tide|whirlpool|ice|iceberg|glacier|pack\s+ice|snow|"
    r"mountain|mountains|peak|ridge|cliff|canyon|valley|volcano|lava|crater|desert|dunes|cave|island|"
    r"building|buildings|tower|castle|fortress|palace|temple|cathedral|bridge|wall|ruins|monument|"
    r"ship|vessel|boat|submarine|wreckage|airplane|aircraft|plane|jet|train|locomotive|"
    r"machine|engine|reactor|core|turbine|clock|astrolabe|artifact|weapon|cannon|gun|bomb|"
    r"fire|flames|wildfire|smoke|radiation|flood|earthquake|avalanche|landslide|"
    r"emu|emus|flock|birds|wolf|wolves|bear|shark|whale|snake|crocodile| swarm|virus|bacteria|plague"
    r")\b",
    re.IGNORECASE,
)


def _stringify_character_entry(entry: Any) -> str:
    """Normalize string or dict character entries emitted by small/local LLMs."""
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict):
        for key in ("character", "description", "name", "visual_description"):
            val = entry.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        parts = [str(v).strip() for v in entry.values() if isinstance(v, str) and str(v).strip()]
        return ", ".join(parts)
    return str(entry or "").strip()


def is_human_character_description(desc: str) -> bool:
    """Return True if `desc` describes a human person/character rather than nature, wildlife, or an object/prop."""
    cleaned = str(desc or "").strip()
    if not cleaned or cleaned.lower() in {"none", "n/a", "null", "no secondary character", "environment", "nature"}:
        return False
    if _HUMAN_CHARACTER_RE.search(cleaned):
        return True
    if _NON_HUMAN_OBJECT_ENV_RE.search(cleaned):
        return False
    if _HUMAN_ATTIRE_RE.search(cleaned):
        return True
    return False


def build_character_bible(
    episode: dict[str, Any],
    *,
    style_preset: str = "viral_history_25d",
) -> dict[str, Any]:
    """Generate a deterministic Character Bible & Style Anchor specification for Nano Banana / Flow."""
    preset = get_style_preset(style_preset)
    topic = str(episode.get("topic") or episode.get("title") or "Historical Story").strip()
    mascot = episode.get("mascot_bible") if isinstance(episode.get("mascot_bible"), dict) else {}
    raw_guide = _stringify_character_entry(mascot.get("character"))
    guide_desc = (
        raw_guide
        or f"Distinctive protagonist central to '{topic}', drawn with exaggerated editorial silhouette"
    ).strip()

    raw_sec_list = mascot.get("secondary_characters") if isinstance(mascot.get("secondary_characters"), list) else []
    sec_list = [s for s in (_stringify_character_entry(x) for x in raw_sec_list) if s]

    if sec_list:
        antag_desc = sec_list[-1]
        antag_is_human = is_human_character_description(antag_desc)
    else:
        antag_desc = (
            f"Contrasting rival or antagonist figure in '{topic}' with completely different silhouette, "
            f"facial structure, and dark crimson/purple costume (never matching protagonist outfit)"
        )
        antag_is_human = True

    char_blk = preset.get("char_block") or preset["art_direction"]
    env_blk = preset.get("env_block") or preset["art_direction"]

    if antag_is_human:
        ref_03_entry = {
            "id": "ref_03_antagonist_sheet",
            "filename": "ref_03_antagonist.png",
            "purpose": "Separate 4-View Antagonist/Rival Sheet so video models NEVER swap protagonist face onto rival",
            "nano_banana_prompt": (
                f"Make a character reference sheet of this one person: four full-body views side by side, "
                f"left to right: front, three-quarter, side profile, and back, standing in a neutral pose, "
                f"evenly spaced, on a plain flat white background. "
                f"Subject: {antag_desc}. Story context: {topic}. "
                f"CRITICAL: Must look completely distinct from the protagonist in face shape, hairstyle, and costume color. "
                f"{char_blk} "
                f"No text, no labels, no captions, no other people, no scenery."
            ),
        }
    else:
        ref_03_entry = {
            "id": "ref_03_key_prop_environment",
            "filename": "ref_03_antagonist.png",
            "purpose": "Vertical 9:16 Key Prop / Environment Detail Anchor (non-human subject — replaces 4-view human sheet)",
            "nano_banana_prompt": (
                f"Vertical 9:16 detailed key prop and environment anchor art (no people, NOT a character turnaround sheet) "
                f"featuring: {antag_desc}. Story context: '{topic}'. "
                f"{env_blk} {preset['color_palette']} "
                f"Highlight dramatic physical textures, scale, silhouette, and atmospheric lighting so video shots remain consistent. "
                f"{preset['negative_constraints']} No human figures, no multi-view split layout, no plain white background, no text, no labels."
            ),
        }

    reference_assets = [
        {
            "id": "ref_01_protagonist_sheet",
            "filename": "ref_01_protagonist.png",
            "purpose": "4-View Character Sheet (front, 3/4, side profile, back) on flat white — prevents face/costume drift on 360° camera moves",
            "nano_banana_prompt": (
                f"Make a character reference sheet of this one person: four full-body views side by side, "
                f"left to right: front, three-quarter, side profile, and back, standing in a neutral pose, "
                f"evenly spaced, on a plain flat white background. Draw the character unhurt with clean intact "
                f"clothing. Subject: {guide_desc}. Story context: {topic}. "
                f"{char_blk} "
                f"Same face, hair, build, clothing, and colors across all four views. "
                f"No text, no labels, no captions, no other people, no scenery."
            ),
        },
        {
            "id": "ref_02_world_anchor",
            "filename": "ref_02_world_anchor.png",
            "purpose": "Empty environment & dark-contrast lighting anchor ([ENV] block)",
            "nano_banana_prompt": (
                f"Vertical 9:16 establishing background key art (no characters) for '{topic}'. "
                f"{env_blk} {preset['color_palette']} "
                f"{preset['negative_constraints']}"
            ),
        },
        ref_03_entry,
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

        is_closeup = any(k in (cam + " " + vis).lower() for k in ("close-up", "closeup", "close up", "expression", "face", "eyes", "portrait"))
        lens_tail = f" {preset['lens_block']}" if (is_closeup and preset.get("lens_block")) else ""
        flat_look = (
            "Flat cel-shaded European comic look, bold black ink outlines, scratchy hatching and flat matte colors. "
            "Nothing turns 3D, glossy or photographic, and no titles, captions or text appear."
        )
        anti_leak = (
            "Attached character sheet is a reference ONLY, not a frame: do not use it as a frame, "
            "do not inherit its white background or side-by-side multi-view layout."
        )
        flow_prompt = (
            f"Vertical 9:16, 24fps. {flat_look} {preset['color_palette']} "
            f"Scene {idx}/{total}: {vis} "
            f"{('Character action: ' + char_action + '. ') if char_action and not char_action.lower().startswith('none') else ''}"
            f"Motion: {motion} Camera: {cam}.{lens_tail} "
            f"Audio/SFX cue: {sfx}. "
            f"{anti_leak} "
            f"{preset['negative_constraints']}"
        )
        image_prompt = (
            f"Vertical 9:16 editorial 2D animation keyframe. "
            f"{preset.get('char_block', preset['art_direction'])} "
            f"{preset.get('env_block', '')}{lens_tail} "
            f"Shot framing: {vis} "
            f"{('Pose/Expression: ' + char_action + '. ') if char_action and not char_action.lower().startswith('none') else ''}"
            f"No text, no subtitles, no border."
        )

        is_hero = (
            idx in (1, total)
            or idx in (max(2, total // 3), max(3, (2 * total) // 3), max(4, total - 2))
            or any(k in (vis + " " + motion).lower() for k in ("flames", "fire", "rain", "battle", "march", "charge", "corridor", "castle", "explosion"))
        )
        shots.append({
            "scene_number": idx,
            "recommended_media": "video_hero" if is_hero else "image_motion_0_credit",
            "expected_filename": f"scene_{idx:02d}.mp4",
            "target_duration_seconds": dur,
            "recommended_flow_clip_seconds": recommended_clip_sec,
            "transition_out": trans,
            "camera_move": cam,
            "sfx_cue": sfx,
            "narration_segment": narr,
            "reference_ingredients": (["ref_03_antagonist.png", "ref_02_world_anchor.png"] if any(k in (vis + " " + narr).lower() for k in ("betray", "traitor", "mitsuhide", "rival", "villain", "uncle", "seizes")) and "hideyoshi" not in vis.lower() else ["ref_01_protagonist.png", "ref_02_world_anchor.png"]),
            "flow_prompt": flow_prompt,
            "image_prompt": image_prompt,
        })

    return shots



def build_packed_clips(
    shots: list[dict[str, Any]],
    *,
    style_preset: str = "viral_history_25d",
    max_shots_per_pack: int = 3,
    target_pack_seconds: float = 11.0,
) -> list[dict[str, Any]]:
    """Group 2-3 consecutive shots into 1 credit-saving Packed Clip (Google Flow / MiniMax H3).

    Cuts video generation credits by ~50-65% by packing short takes into a single
    timestamped multi-shot prompt with explicit [Shot 1]..[Shot K] cut markers and
    anti-leakage character-sheet instructions.
    """
    preset = get_style_preset(style_preset)
    packs: list[dict[str, Any]] = []
    buf: list[dict[str, Any]] = []
    buf_dur = 0.0

    def flush():
        nonlocal buf, buf_dur
        if not buf:
            return
        pack_idx = len(packs) + 1
        nums = [int(s["scene_number"]) for s in buf]
        label = f"packed_{pack_idx:02d}_s{nums[0]:02d}-s{nums[-1]:02d}"
        # Build timestamped beats compressed to a clean 6-10s clip window
        raw_total = max(1.0, sum(float(s.get("target_duration_seconds") or 4.0) for s in buf))
        clip_sec = round(min(10.0, max(5.0, raw_total * 0.72)), 1)
        scale = clip_sec / raw_total

        t_cursor = 0.0
        beat_lines = []
        refs_union: list[str] = []
        for idx_in_pack, s in enumerate(buf, start=1):
            for r in (s.get("reference_ingredients") or []):
                if r not in refs_union:
                    refs_union.append(r)
            seg_dur = round(float(s.get("target_duration_seconds") or 4.0) * scale, 2)
            t_str = f"00:{t_cursor:05.2f}"
            beat_lines.append(
                f"[Shot {idx_in_pack} | Scene {s['scene_number']:02d} @ {t_str}s] "
                f"{s.get('narration_segment', '')} -> Visual: {s.get('camera_move', '')}. "
                f"Prompt: {s.get('flow_prompt', '').split('Scene ')[-1].split('Audio/SFX')[0].strip()}"
            )
            t_cursor += seg_dur

        packed_prompt = (
            f"Vertical 9:16, 24fps, {clip_sec}s PACKED MULTI-SHOT CLIP ({len(buf)} shots). "
            f"Flat cel-shaded European comic look, bold black ink outlines, scratchy hatching and flat matte colors. "
            f"Nothing turns 3D, glossy or photographic, and no titles, captions or text appear. "
            f"{preset['color_palette']} "
            f"Attached character reference sheet(s) ({', '.join(refs_union)}) are NOT frames: "
            f"do not inherit their white background or side-by-side multi-view layout.\n"
            + "\n".join(beat_lines)
            + f"\nTransitions: crisp hard cuts or 4-frame whip pans exactly at each timestamp. "
            f"{preset['negative_constraints']}"
        )
        packs.append({
            "pack_number": pack_idx,
            "pack_id": label,
            "scene_numbers": nums,
            "shot_count": len(buf),
            "recommended_clip_seconds": clip_sec,
            "reference_ingredients": refs_union,
            "packed_prompt": packed_prompt,
        })
        buf = []
        buf_dur = 0.0

    for sh in shots:
        d = float(sh.get("target_duration_seconds") or 4.5)
        if buf and (len(buf) >= max_shots_per_pack or (buf_dur + d) > target_pack_seconds * 1.45):
            flush()
        buf.append(sh)
        buf_dur += d
    flush()
    return packs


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
    packed_clips = build_packed_clips(shots, style_preset=style_preset)

    bible_json = kit_dir / "character_bible.json"
    shots_json = kit_dir / "flow_prompts.json"
    bible_md = kit_dir / "character_bible_prompts.md"
    shots_md = kit_dir / "flow_shot_sheet.md"
    packed_md = kit_dir / "flow_packed_clips.md"

    bible_json.write_text(json.dumps(bible, indent=2, ensure_ascii=False), encoding="utf-8")
    shots_json.write_text(json.dumps({
        "schema": "terramind_flow_prompts_v2_zelvapro",
        "topic": bible["topic"],
        "style_preset": style_preset,
        "clip_count": len(shots),
        "packed_clip_count": len(packed_clips),
        "shots": shots,
        "packed_clips": packed_clips,
        "generated_at": _utc_now(),
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    md_packed_lines = [
        f"# Packed Multi-Shot Clips (Hemat 50–65% Kredit Flow / MiniMax H3) — {bible['topic']}",
        "",
        f"Total **{len(shots)} adegan** dipadatkan menjadi **{len(packed_clips)} klip gabungan**. Setelah jadi, potong klip berdasarkan timestamp lalu masukkan sebagai `scene_XX.mp4`.",
        "",
    ]
    for pk in packed_clips:
        md_packed_lines.extend([
            f"## {pk['pack_id']} (Scene {pk['scene_numbers'][0]:02d}–{pk['scene_numbers'][-1]:02d} · {pk['recommended_clip_seconds']}s)",
            "```text",
            pk["packed_prompt"],
            "```",
            "",
        ])
    packed_md.write_text("\n".join(md_packed_lines), encoding="utf-8")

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

    video_exts = _VIDEO_MEDIA_EXTS | _IMAGE_MEDIA_EXTS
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
            probed[slot] = _probe_media_asset(path, ffprobe=ffprobe)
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
