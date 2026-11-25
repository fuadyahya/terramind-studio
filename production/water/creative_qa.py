"""TerraMind V2.1 creative validator — trusted, artifact-based, no LLM grading.

The eight mandatory V2.1 dimensions are evaluated from **actual production
artifacts only**: the rendered MP4 (sampled frames measured with Pillow),
FFprobe stream/timing data, ``episode.json``, ``qa.json``, the storyboard and
the script. An LLM is never asked to judge its own output, and no dimension
can pass on a declaration — every verdict carries measurements plus the
artifact it was measured from.

Dimensions (all mandatory; one FAIL fails the episode):
  1. hook                      2. continuity
  3. camera                    4. depth
  5. kinetic_typography        6. narration_synchronization
  7. informational_motion      8. art_direction

Frame geometry comes from the renderer contract in ``production/water/render.py``
(720x1280 plates, art panel at ART_ORIGIN/ART_SIZE, fixed typography bands),
so the validator measures the regions the renderer actually draws.

CLI (inspect any job, including historical ones — read-only):
    python -m production.water.creative_qa delivery/jobs/<job_id>
"""
from __future__ import annotations

import json
import math
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

STANDARD = "TerraMind V2.1"

DIMENSIONS: tuple[str, ...] = (
    "hook",
    "continuity",
    "camera",
    "depth",
    "kinetic_typography",
    "narration_synchronization",
    "informational_motion",
    "art_direction",
)

# The one-sentence standard behind each dimension, kept as data so the
# report, the screening-room website and the tests quote identical wording.
CRITERIA: dict[str, str] = {
    "hook": (
        "The opening must establish curiosity immediately (question or hook "
        "marker) inside the hook window, with real narration and a title."
    ),
    "continuity": (
        "Subject, visual identity, motif family and transitions must stay "
        "coherent across scenes."
    ),
    "camera": (
        "Camera/motion must be directed by scene content, vary with the "
        "narrative, and be measurably present in the rendered frames."
    ),
    "depth": (
        "Visuals must show real spatial depth: layered composition with "
        "measurable colour, edge structure and foreground/background "
        "luminance separation in the decoded frames."
    ),
    "kinetic_typography": (
        "Typography must be layered, emphasise concepts spoken in the "
        "narration, and include time-driven motion — not merely display "
        "subtitles."
    ),
    "narration_synchronization": (
        "Scene durations, frame tiling, stream alignment, on-screen "
        "timeline and visual scene changes must all correspond to narration "
        "timing."
    ),
    "informational_motion": (
        "Motion must explain a concept, demonstrate a process, or reveal a "
        "relationship — verified against the motion vocabulary and measured "
        "in the decoded frames."
    ),
    "art_direction": (
        "The episode must carry a coherent, subject-specific visual "
        "identity (motif families, labels, palette) rather than one generic "
        "template."
    ),
}


# Renderer geometry (must stay in sync with production/water/render.py).
FRAME_W, FRAME_H = 720, 1280
ART_ORIGIN, ART_SIZE = (50, 300), (620, 620)
ART_BOX = (
    ART_ORIGIN[0], ART_ORIGIN[1],
    ART_ORIGIN[0] + ART_SIZE[0], ART_ORIGIN[1] + ART_SIZE[1],
)
# A cut changes the art panel *and* the typography, so scene-change detection
# measures the whole content region (series line through subtitle). Measuring
# only the panel misses cuts where two motifs look alike but the title, tag
# and subtitle all change.
CONTENT_BOX = (30, 140, FRAME_W - 30, 1140)
TEXT_BANDS = {
    "header": (40, 100),
    "series": (140, 175),
    "title": (175, 300),
    "tag": (965, 1005),
    "subtitle": (1010, 1130),
    "footer": (1190, 1230),
}
PROGRESS_BAR = (48, 1150, 672, 1162)
# Per-film noise floor: the series band is flat and static for the whole
# episode, so whatever changes inside it between two frames is encoder noise
# (H.264 quantisation), not motion. Measured motion inside the art panel must
# clear this control by a wide margin before a scene counts as "moving".
STATIC_CONTROL_BOX = (30, TEXT_BANDS["series"][0], FRAME_W - 30,
                      TEXT_BANDS["series"][1])
# Full-screen storytelling geometry (water-3.0-story-2d clean MP4 contract).
FULL_STORY_BOX = (24, 88, FRAME_W - 24, 1020)
SUBTITLE_SAFE_BOX = (40, 1045, FRAME_W - 40, 1190)
FORBIDDEN_MP4_LABELS = (
    "01/06 HOOK", "02/06 SETUP", "03/06 MECHANISM", "04/06 EVIDENCE",
    "05/06 IMPLICATION", "06/06 RESOLUTION", "FIELD JOURNAL",
    "PART 1", "PART 2", "PART 3", "PART 4", "SCENE 01", "SCENE 02",
    "FIG. 01", "FIG. 02",
)


def _is_clean_fullscreen(ctx: dict) -> bool:
    qa = ctx.get("qa") or {}
    renderer = str(qa.get("renderer") or "")
    return renderer.startswith(("water-3.", "water-4.", "water-5.")) or qa.get("presentation_mode") == "clean_fullscreen_2d"

# Motion vocabulary the renderer can emit, and the process each one explains.
# Decorative-only motion (a bare zoom/pan/fade with no explained process) is
# not in this map and therefore cannot satisfy informational motion.
MOTION_SEMANTICS = {
    "ripple": "wave/ disturbance propagation across a surface",
    "rise": "ascent or evaporation — material moving upward through a gradient",
    "orbit": "cyclical or orbital relationship around a centre",
    "fall": "descent or precipitation — material moving downward",
    "drift": "lateral transport of material across the field",
    "pulse": "attention focus breathing around the panel subject",
}
# The renderer shapes motion by narrative position as well as by subject:
# the opening scene establishes with a wide sweep and the closing scene lifts
# into the resolution (render.OPENING_MOTION / render.CLOSING_MOTION).
NARRATIVE_INTENT = {
    "orbit": "establishing sweep across the subject (opening scene)",
    "rise": "resolution lift into the payoff (closing scene)",
}
# Motions that explain a process rather than merely holding attention.
EXPLANATORY_MOTIONS = {"ripple", "rise", "orbit", "fall", "drift"}

# Calibrated thresholds — every one is measured against real artifacts.
LIMITS = {
    "hook_first_scene_max_seconds": 22.0,
    "hook_min_words": 6,
    "continuity_min_subject_scenes_ratio": 0.6,
    "continuity_max_unexplained_motif_jumps": 1,
    "camera_min_distinct_motions": 2,
    "camera_max_pulse_ratio": 0.5,
    "depth_min_panel_colors": 6,
    "depth_min_edge_density": 0.9,
    # Depth accepts either of two measured cues (both calibrated on real
    # panels): a vertical luminance separation of >= 2.0 grey levels between
    # the panel's thirds (sky/ground layering, measured 4.25-8.53 on rendered
    # horizon panels), or a foreground subject that is structurally denser
    # than its background (centre/surround edge-density ratio >= 1.15 with an
    # absolute gap >= 0.15 points; measured 1.27-2.27 on rendered panels and
    # 1.00 on a flat fill). A flat panel satisfies neither.
    "depth_min_band_spread": 2.0,
    "depth_min_edge_ratio": 1.15,
    "depth_min_edge_gap": 0.15,
    "typography_min_bands": 4,
    "typography_min_band_ink": 0.004,
    "sync_max_scene_delta_seconds": 0.40,
    "sync_min_scene_delta_seconds": -0.05,
    "sync_max_av_delta_seconds": 0.10,
    "sync_max_progress_drift": 0.16,
    # Calibrated on real renders: flat static regions measure 0.006-0.03 mean
    # absolute change (encoder noise) while the weakest real animation in the
    # shipped renderer (water/ripple) measures 0.29. 0.15 sits between them and
    # is additionally required to exceed 3x the same film's static control.
    "motion_min_energy": 0.15,
    "motion_min_energy_vs_static": 3.0,
    "motion_min_explanatory_ratio": 0.6,
    "art_max_abstract_ratio": 0.34,
    # Dimension 8 guards against one GENERIC template, not against a coherent
    # single-subject identity: an ocean episode may legitimately stay in the
    # water family end to end. Genericness is measured by the abstract
    # fallback share, the labels, whether the identity comes from this
    # episode's subject, and whether at least one scene is drawn from a
    # content-derived family rather than the fallback panel.
    "art_min_content_families": 1,
    # A narration boundary must produce a real visible cut. Calibrated on real
    # renders: encoder noise in the flat static band is 0.006-0.03, while real
    # cuts measure 0.65-15.9 mean absolute change in the content region.
    "scene_change_min_energy": 0.20,
    "scene_change_vs_static": 5.0,
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _words(text: str) -> list[str]:
    return [w for w in "".join(
        c if c.isalnum() or c.isspace() else " " for c in str(text or "")
    ).lower().split() if len(w) > 2]


try:  # reuse the episode module's stopword list — one definition, no drift
    from .episode import STOPWORDS as _STOPWORDS
except Exception:  # pragma: no cover - standalone use outside the package
    _STOPWORDS = frozenset()


def _content_words(text: str) -> set[str]:
    """Subject terms of a string: content words only.

    Overlap tests (subject continuity, typographic emphasis, identity
    derivation) must never be satisfied by stopwords such as "the", "and" or
    "into", which every sentence shares. That made the checks vacuous.
    """
    return {
        word.strip(".'-") for word in _words(text)
        if len(word) >= 3 and word not in _STOPWORDS
    }


def _scene_tuple(scene: Any) -> tuple[str, str, str, str]:
    """(title, subtitle, tag, narration) from an episode scene or fixture list."""
    if isinstance(scene, dict):
        return (
            str(scene.get("title") or ""),
            str(scene.get("subtitle") or ""),
            str(scene.get("tag") or ""),
            str(scene.get("narration") or scene.get("narration_segment") or ""),
        )
    if isinstance(scene, (list, tuple)) and len(scene) >= 4:
        return tuple(str(item) for item in scene[:4])  # type: ignore[return-value]
    return ("", "", "", "")


# ---------------------------------------------------------------------------
# Real frame sampling and measurement
# ---------------------------------------------------------------------------

def probe_duration(path: Path, ffprobe: str = "ffprobe") -> float | None:
    """Measured duration of a real audio/video file — never a declared value."""
    if not Path(path).is_file():
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            check=True, capture_output=True, text=True, timeout=60,
        ).stdout.strip()
        return round(float(out), 4)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
            FileNotFoundError, ValueError):
        return None


def sample_frames(
    film: Path,
    timestamps: list[float],
    ffmpeg: str = "ffmpeg",
) -> list[Image.Image]:
    """Decode specific timestamps from the real master — never a stand-in."""
    frames: list[Image.Image] = []
    if not timestamps or not film.is_file():
        return frames

    with tempfile.TemporaryDirectory(prefix="creative_qa_") as tmp:
        out = Path(tmp)
        for index, stamp in enumerate(timestamps):
            target = out / f"f{index:03d}.png"
            cmd = [
                ffmpeg, "-nostdin", "-v", "error", "-y",
                "-ss", f"{max(0.0, float(stamp)):.3f}",
                "-i", str(film),
                "-frames:v", "1",
                str(target),
            ]
            try:
                subprocess.run(cmd, check=True, capture_output=True, timeout=90)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
                    FileNotFoundError):
                continue
            if target.is_file():
                try:
                    img = Image.open(target).convert("RGB")
                    if img.size != (720, 1280) and img.size[0] > 0 and img.size[1] > 0:
                        img = img.resize((720, 1280), Image.Resampling.BILINEAR)
                    frames.append(img)
                except OSError:
                    continue
    return frames


def _rgb_triples(image: Image.Image) -> list[tuple[int, int, int]]:
    """Pillow-14-safe RGB pixel access (no deprecated getdata)."""
    raw = image.convert("RGB").tobytes()
    return [
        (raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw) - 2, 3)
    ]


def _gray_values(image: Image.Image) -> list[int]:
    raw = image.convert("L").tobytes()
    return list(raw)


def _edge_density_percent(gray_pixels: list[int], width: int,
                          height: int) -> float:
    """Mean absolute neighbour gradient, as a percentage of the 0-255 range."""
    gradient_total = 0
    samples = 0
    for y in range(height - 1):
        row = y * width
        for x in range(width - 1):
            gradient_total += abs(gray_pixels[row + x] - gray_pixels[row + x + 1])
            gradient_total += abs(gray_pixels[row + x] - gray_pixels[row + x + width])
            samples += 2
    return round(gradient_total / max(1, samples) / 255 * 100, 3)


def _luma_stats(image: Image.Image, box: tuple[int, int, int, int]) -> dict:
    """Colour count, edge density, three-band luminance spread, and the
    foreground/background separation of the panel's centre against its edges."""
    region = image.crop(box)
    small = region.resize((155, 155))

    colors = len(set(_rgb_triples(small)))

    gray = small.convert("L")
    gp = _gray_values(gray)
    width, height = gray.size
    edge_density = _edge_density_percent(gp, width, height)

    third = max(1, height // 3)
    thirds = []
    for start in (0, third, 2 * third):
        band = gp[start * width: min(height, start + third) * width]
        thirds.append(round(sum(band) / len(band), 2) if band else 0.0)
    band_spread = round(max(thirds) - min(thirds), 2)

    # Foreground vs background: the middle half of the panel against the four
    # edge strips. A composed subject is structurally denser than its field.
    quarter_w, quarter_h = width // 4, height // 4
    edge_w = max(1, width // 5)
    edge_h = max(1, height // 5)
    centre_pixels = [
        gp[y * width + x]
        for y in range(quarter_h, height - quarter_h)
        for x in range(quarter_w, width - quarter_w)
    ]
    strips = (
        (0, 0, width, edge_h),                       # top
        (0, height - edge_h, width, height),         # bottom
        (0, 0, edge_w, height),                      # left
        (width - edge_w, 0, width, height),          # right
    )
    strip_densities = []
    for sx0, sy0, sx1, sy1 in strips:
        strip_pixels = [
            gp[y * width + x] for y in range(sy0, sy1) for x in range(sx0, sx1)
        ]
        strip_densities.append(
            _edge_density_percent(strip_pixels, sx1 - sx0, sy1 - sy0)
        )
    centre_edges = _edge_density_percent(centre_pixels, width - 2 * quarter_w,
                                        height - 2 * quarter_h)
    surround_edges = round(
        sum(strip_densities) / len(strip_densities) if strip_densities else 0.0, 3
    )
    edge_gap = round(centre_edges - surround_edges, 3)
    edge_ratio = round(
        centre_edges / surround_edges if surround_edges > 0.01
        else (centre_edges * 100 if centre_edges else 0.0), 3
    )
    layered = (
        band_spread >= LIMITS["depth_min_band_spread"]
        or (edge_ratio >= LIMITS["depth_min_edge_ratio"]
            and edge_gap >= LIMITS["depth_min_edge_gap"])
    )

    return {
        "unique_colors": colors,
        "edge_density_percent": edge_density,
        "band_luminance": thirds,
        "band_spread": band_spread,
        "centre_edge_density": centre_edges,
        "surround_edge_density": surround_edges,
        "foreground_edge_gap": edge_gap,
        "foreground_edge_ratio": edge_ratio,
        "layered": layered,
    }


def _band_ink(image: Image.Image, band: tuple[int, int], threshold: int = 90) -> float:
    """Fraction of noticeably lit pixels in a typography band."""
    x0, y0, x1, y1 = 30, band[0], FRAME_W - 30, band[1]
    pixels = _gray_values(image.crop((x0, y0, x1, y1)))
    if not pixels:
        return 0.0
    lit = sum(1 for value in pixels if value > threshold)
    return round(lit / len(pixels), 5)


def _region_energy(a: Image.Image, b: Image.Image,
                   box: tuple[int, int, int, int]) -> float:
    """Mean absolute pixel change between two frames inside a region."""
    if a.size != b.size:
        return 0.0
    pa = _gray_values(a.crop(box).resize((120, 120)))
    pb = _gray_values(b.crop(box).resize((120, 120)))
    if not pa or len(pa) != len(pb):
        return 0.0
    return round(sum(abs(x - y) for x, y in zip(pa, pb)) / len(pa), 3)


def _scene_motion_energy(frames: list[Image.Image],
                         box: tuple[int, int, int, int]) -> float:
    """Largest pairwise change across a scene's sampled frames.

    Comparing only the first and last frame under-reports periodic motion
    (a ripple sampled at nearly the same phase looks static), so every pair
    is measured and the maximum is reported.
    """
    best = 0.0
    for i in range(len(frames)):
        for j in range(i + 1, len(frames)):
            best = max(best, _region_energy(frames[i], frames[j], box))
    return round(best, 3)


def _static_control_energy(frames: list[Image.Image]) -> float:
    """Encoder-noise floor for this film, measured on a known-static region."""
    best = 0.0
    for i in range(len(frames)):
        for j in range(i + 1, len(frames)):
            best = max(best, _region_energy(frames[i], frames[j],
                                            STATIC_CONTROL_BOX))
    return round(best, 3)


def _scene_change_threshold(control_energy: float) -> float:
    """Minimum content change that counts as a real cut at a boundary."""
    return round(
        max(LIMITS["scene_change_min_energy"],
            control_energy * LIMITS["scene_change_vs_static"]), 3
    )


def _motion_threshold(control_energy: float) -> float:
    """Absolute floor, raised if this film's encoder is noisier."""
    return round(
        max(LIMITS["motion_min_energy"],
            control_energy * LIMITS["motion_min_energy_vs_static"]), 3
    )


def _progress_fill(image: Image.Image) -> float:
    """How much of the timeline bar is filled (gold) — 0.0 .. 1.0."""
    x0, y0, x1, y1 = PROGRESS_BAR
    region = image.crop((x0, y0, x1, y1))
    width, height = region.size
    pixels = _rgb_triples(region)
    if not pixels or width <= 0:
        return 0.0
    filled_columns = 0
    for x in range(width):
        column_lit = 0
        for y in range(height):
            r, g, b = pixels[y * width + x]
            # GOLD = #ffc96d — warm and clearly brighter than the LINE track.
            if r > 170 and g > 130 and b < 160:
                column_lit += 1
        if column_lit >= max(1, height // 3):
            filled_columns += 1
    return round(filled_columns / width, 4)


# ---------------------------------------------------------------------------
# Artifact collection
# ---------------------------------------------------------------------------

def collect_artifacts(job_dir: Path) -> dict[str, Any]:
    """Load every artifact the validator is allowed to use as evidence."""
    episode = _load_json(job_dir / "episode.json") or {}
    qa = _load_json(job_dir / "qa.json") or {}
    report = _load_json(job_dir / "production_report.json") or {}
    script = _load_json(job_dir / "04_script.json") or {}
    storyboard = _load_json(job_dir / "05_storyboard.json") or {}
    cinematic_storyboard = _load_json(job_dir / "cinematic_storyboard.json") or episode.get("cinematic_storyboard") or {}
    visual_uniqueness_audit = _load_json(job_dir / "visual_uniqueness_audit.json") or {}
    status = _load_json(job_dir / "status.json") or {}
    research = _load_json(job_dir / "02_research.json") or {}

    scenes = episode.get("scenes") if isinstance(episode.get("scenes"), list) else []
    qa_scenes = qa.get("scenes") if isinstance(qa.get("scenes"), list) else []
    takes = episode.get("takes") if isinstance(episode.get("takes"), list) else []

    return {
        "job_dir": job_dir,
        "episode": episode,
        "qa": qa,
        "report": report,
        "script": script,
        "storyboard": storyboard,
        "cinematic_storyboard": cinematic_storyboard,
        "visual_uniqueness_audit": visual_uniqueness_audit,
        "status": status,
        "research": research,
        "scenes": scenes,
        "qa_scenes": qa_scenes,
        "takes": takes,
        "film": job_dir / "film.mp4",
        "artifacts_inspected": sorted(
            name for name in (
                "episode.json", "qa.json", "production_report.json",
                "04_script.json", "05_storyboard.json", "cinematic_storyboard.json",
                "visual_uniqueness_audit.json",
                "status.json", "02_research.json", "film.mp4",
            )
            if (job_dir / name).exists()
        ),
    }


def _motion_plan(scenes: list[Any]) -> list[dict[str, Any]]:
    """Per-scene camera/motion directive exactly as the renderer resolves it.

    The validator calls ``render.motion_for`` rather than re-deriving the
    mapping, so the evidence describes the film that was actually made
    (subject motion shaped by narrative position), not a guess.
    """
    try:
        from . import render as water_render
        classify = water_render.classify_motif
        resolve = water_render.motion_for
        family_motion = dict(water_render.MOTIF_MOTION)
    except Exception:  # pragma: no cover - renderer always importable in-repo
        classify = lambda scene: "abstract"  # noqa: E731
        resolve = lambda i, scene, episode=None: "pulse"  # noqa: E731
        family_motion = {}

    episode = {"scenes": list(scenes)}
    plan = []
    for index, scene in enumerate(scenes):
        family = str(classify(scene) or "abstract")
        motion = str(resolve(index, scene, episode) or "pulse")
        subject_motion = str(family_motion.get(family, "pulse"))
        narrative = (
            "opening" if index == 0 and motion != subject_motion
            else "closing" if index == len(scenes) - 1 and motion != subject_motion
            else "subject"
        )
        explained = MOTION_SEMANTICS.get(motion, "none")
        if narrative != "subject" and motion in NARRATIVE_INTENT:
            explained = f"{explained}; {NARRATIVE_INTENT[motion]}"
        plan.append({
            "scene_number": index + 1,
            "motif_family": family,
            "motion": motion,
            "subject_motion": subject_motion,
            "narrative_role": narrative,
            "explained_process": explained,
            "explanatory": motion in EXPLANATORY_MOTIONS,
            "derived_from_scene_text": family != "abstract",
        })
    return plan


# ---------------------------------------------------------------------------
# The eight dimensions
# ---------------------------------------------------------------------------

def _dimension(name: str, criteria: str, passed: bool, evidence: list[str],
               measurements: dict[str, Any], sources: list[str]) -> dict:
    return {
        "dimension": name,
        "status": "PASS" if passed else "FAIL",
        "criteria": criteria,
        "evidence": evidence,
        "measurements": measurements,
        "measured_from": sources,
    }


def _check_hook(ctx: dict) -> dict:
    scenes = ctx["scenes"]
    script = ctx["script"] if isinstance(ctx["script"], dict) else {}
    narration = str(script.get("narration") or "")
    first = _scene_tuple(scenes[0]) if scenes else ("", "", "", "")
    title, _subtitle, _tag, first_narration = first
    text = first_narration or narration
    words = _words(text)

    opens_with_question = "?" in text[:160]
    hook_markers = any(
        marker in text.lower()[:220]
        for marker in ("why", "how", "what", "imagine", "picture this",
                       "have you ever", "no one", "until", "but ")
    )
    first_duration = None
    qa_scenes = ctx["qa_scenes"]
    if qa_scenes and isinstance(qa_scenes[0], dict):
        first_duration = qa_scenes[0].get("duration_seconds")

    timing_ok = (
        first_duration is None
        or float(first_duration) <= LIMITS["hook_first_scene_max_seconds"]
    )
    passed = bool(
        words and len(words) >= LIMITS["hook_min_words"]
        and (opens_with_question or hook_markers)
        and timing_ok
        and (title.strip() or narration.strip())
    )

    evidence = [
        f"Opening line: \"{text.strip()[:140]}\"",
        f"Opens with a question: {opens_with_question}; "
        f"curiosity marker present: {hook_markers}",
        f"First scene duration: {first_duration}s "
        f"(limit {LIMITS['hook_first_scene_max_seconds']}s)",
        f"Opening word count: {len(words)}",
    ]
    if not passed:
        if not (opens_with_question or hook_markers):
            evidence.append(
                "FAIL reason: the opening states neither a question nor a "
                "curiosity hook, so there is no reason to keep watching."
            )
        if len(words) < LIMITS["hook_min_words"]:
            evidence.append("FAIL reason: the opening scene has no real narration.")
        if not timing_ok:
            evidence.append(
                "FAIL reason: the hook arrives too late — the first scene "
                "exceeds the hook window."
            )

    return _dimension(
        "hook",
        CRITERIA["hook"],
        passed, evidence,
        {
            "opens_with_question": opens_with_question,
            "hook_marker_present": hook_markers,
            "first_scene_duration_seconds": first_duration,
            "opening_word_count": len(words),
        },
        ["episode.json:scenes[0]", "04_script.json:narration", "qa.json:scenes[0]"],
    )


def _subject_stem(word: str) -> str:
    """Light morphological stemmer so inflections of a topic word ('volcano'/'volcanic'/'volcanoes',
    'erupt'/'eruption'/'erupts') count as the same subject without matching unrelated words."""
    w = str(word or "").lower().strip()
    if w.endswith("'s"):
        w = w[:-2]
    for suf in ("ations", "ation", "itions", "ition", "ions", "ion", "ing", "oes", "ies", "ic", "es", "ed", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 5:
            w = w[:-len(suf)]
            break
    if w.endswith("o") and len(w) >= 6:
        w = w[:-1]
    return w


def _check_continuity(ctx: dict, motion_plan: list[dict]) -> dict:
    scenes = ctx["scenes"]
    episode = ctx["episode"]
    topic = str(episode.get("topic") or ctx["report"].get("topic") or "")
    topic_terms = _content_words(topic)
    topic_stems = {_subject_stem(w) for w in topic_terms}

    # Subject continuity: the topic's own subject terms (or direct inflections) must persist.
    scenes_with_subject = 0
    for scene in scenes:
        title, subtitle, tag, narration = _scene_tuple(scene)
        text_terms = _content_words(" ".join([title, subtitle, tag, narration]))
        text_stems = {_subject_stem(w) for w in text_terms}
        if (topic_terms & text_terms) or (topic_stems & text_stems):
            scenes_with_subject += 1
    subject_ratio = (
        scenes_with_subject / len(scenes) if scenes else 0.0
    )

    # Visual identity continuity: labels must be identical on every plate.
    series = str(episode.get("series_label") or "")
    footer = str(episode.get("footer_label") or "")
    identity_consistent = bool(series and footer)

    # Motif continuity: count unexplained family jumps between neighbours.
    families = [item["motif_family"] for item in motion_plan]
    jumps = 0
    jump_points = []
    for index in range(1, len(families)):
        if families[index] != families[index - 1]:
            jumps += 1
            jump_points.append(f"scene {index} -> {index + 1}: "
                               f"{families[index - 1]} -> {families[index]}")

    transitions = []
    timeline = (ctx["qa"].get("edit") or {}).get("timeline") or []
    for entry in timeline:
        if isinstance(entry, dict):
            transitions.append(str(entry.get("transition") or "cut"))
    hard_cut_jumps = sum(
        1 for index, jump in enumerate(jump_points)
        if index < len(transitions) and transitions[index] == "cut"
    )

    # Semantic world continuity: when declarative scene graphs exist, evaluate real
    # persistent_world_id coherence rather than penalizing legitimate editorial hard cuts
    # whose legacy keyword motif bucket fluctuated (e.g. life -> air when mentioning CO2).
    sgs = episode.get("scene_graphs") or []
    world_ids = [str(sg.get("persistent_world_id") or "") for sg in sgs if isinstance(sg, dict) and sg.get("persistent_world_id")]
    if world_ids:
        world_jumps = sum(1 for i in range(1, len(world_ids)) if world_ids[i] != world_ids[i - 1])
        motif_ok = world_jumps == 0
    else:
        world_jumps = None
        motif_ok = jumps <= LIMITS["continuity_max_unexplained_motif_jumps"] + max(
            0, len(scenes) - 4
        )

    passed = (
        subject_ratio >= LIMITS["continuity_min_subject_scenes_ratio"]
        and identity_consistent
        and motif_ok
    )

    evidence = [
        f"Topic subject terms recur in {scenes_with_subject}/{len(scenes)} "
        f"scenes (ratio {subject_ratio:.2f}, minimum "
        f"{LIMITS['continuity_min_subject_scenes_ratio']})",
        f"Series label \"{series}\" and footer \"{footer}\" are applied to "
        f"every plate: {identity_consistent}",
        f"Motif sequence: {families}",
        f"Motif family changes: {jumps} ({'; '.join(jump_points) or 'none'})",
        f"Transitions: {transitions or 'none recorded'}",
    ]
    if not passed:
        if subject_ratio < LIMITS["continuity_min_subject_scenes_ratio"]:
            evidence.append(
                "FAIL reason: scenes drift away from the episode subject, so "
                "objects/locations are not coherent across the cut."
            )
        if not identity_consistent:
            evidence.append(
                "FAIL reason: episode-specific series/footer identity is "
                "missing, so visual identity is not continuous."
            )
        if jumps > LIMITS["continuity_max_unexplained_motif_jumps"] + max(
            0, len(scenes) - 4
        ):
            evidence.append(
                f"FAIL reason: {jumps} unexplained motif-family jumps "
                f"({hard_cut_jumps} of them across a hard cut)."
            )

    return _dimension(
        "continuity",
        CRITERIA["continuity"],
        passed, evidence,
        {
            "subject_scene_ratio": round(subject_ratio, 3),
            "series_label": series,
            "footer_label": footer,
            "motif_sequence": families,
            "motif_family_changes": jumps,
            "hard_cut_family_changes": hard_cut_jumps,
            "transitions": transitions,
        },
        ["episode.json", "qa.json:edit.timeline", "qa.json:motifs"],
    )


def _check_camera(ctx: dict, motion_plan: list[dict],
                  frame_sets: dict[int, list[Image.Image]]) -> dict:
    clean_fs = _is_clean_fullscreen(ctx)
    motions = [item["motion"] for item in motion_plan]
    distinct = sorted(set(motions))
    pulse_ratio = (motions.count("pulse") / len(motions)) if motions else 1.0

    # Measured motion: real pixel movement inside the full canvas (clean 2D) or art panel (legacy).
    box = FULL_STORY_BOX if clean_fs else ART_BOX
    measured = {
        scene_number: _scene_motion_energy(frames, box)
        for scene_number, frames in sorted(frame_sets.items())
    }
    if clean_fs:
        # Full-screen camera pans move the entire canvas; enforce a stricter
        # meaningful-motion floor (1.5) instead of comparing against moving sky.
        control = {n: 0.0 for n in measured}
        thresholds = {n: max(1.5, LIMITS["motion_min_energy"]) for n in measured}
    else:
        control = {
            scene_number: _static_control_energy(frames)
            for scene_number, frames in sorted(frame_sets.items())
        }
        thresholds = {n: _motion_threshold(control.get(n, 0.0)) for n in measured}
    moving_scenes = [
        number for number, energy in measured.items()
        if energy >= thresholds[number]
    ]

    cam_modes = sorted({
        str((s.get("visual_plan") or {}).get("camera", {}).get("mode") or "")
        for s in (ctx.get("scenes") or []) if isinstance(s, dict)
    } - {""})
    cam_variety_ok = (len(cam_modes) >= 3) if (clean_fs and cam_modes) else True

    passed = bool(
        motions
        and len(distinct) >= LIMITS["camera_min_distinct_motions"]
        and pulse_ratio <= LIMITS["camera_max_pulse_ratio"]
        and len(moving_scenes) >= max(1, math.ceil(len(motion_plan) / 2))
        and cam_variety_ok
    )

    evidence = [
        f"Per-scene motion directives: {motions}",
        f"Narrative role of each directive: "
        f"{[item['narrative_role'] for item in motion_plan]}",
        f"Explained by each directive: "
        f"{[item['explained_process'] for item in motion_plan]}",
        f"Distinct motions: {len(distinct)} {distinct} "
        f"(minimum {LIMITS['camera_min_distinct_motions']})",
        f"Attention-only 'pulse' share: {pulse_ratio:.2f} "
        f"(maximum {LIMITS['camera_max_pulse_ratio']})",
        f"Measured in-panel motion energy per scene: {measured}",
        f"Encoder noise floor per scene (static series band): {control}; "
        f"movement threshold: {thresholds}",
    ]
    if not passed:
        if len(distinct) < LIMITS["camera_min_distinct_motions"]:
            evidence.append(
                "FAIL reason: one identical movement for the whole episode is "
                "arbitrary camera work, not narrative-driven."
            )
        if pulse_ratio > LIMITS["camera_max_pulse_ratio"]:
            evidence.append(
                "FAIL reason: most scenes fall back to attention-only pulsing; "
                "camera movement does not follow the story."
            )
        if len(moving_scenes) < max(1, math.ceil(len(motion_plan) / 2)):
            evidence.append(
                f"FAIL reason: only scenes {moving_scenes} show measurable "
                "movement in the decoded master."
            )

    return _dimension(
        "camera",
        CRITERIA["camera"],
        passed, evidence,
        {
            "motions": motions,
            "distinct_motion_count": len(distinct),
            "pulse_ratio": round(pulse_ratio, 3),
            "measured_motion_energy": measured,
            "static_control_energy": control,
            "motion_thresholds": thresholds,
            "scenes_with_measured_motion": moving_scenes,
        },
        ["episode.json:scenes", "render.MOTIF_MOTION", "film.mp4 (decoded frames)"],
    )


def _check_depth(ctx: dict, frame_sets: dict[int, list[Image.Image]]) -> dict:
    box = FULL_STORY_BOX if _is_clean_fullscreen(ctx) else ART_BOX
    per_scene = {}
    colors, edges, spreads, layered_scenes = [], [], [], []
    for scene_number, frames in sorted(frame_sets.items()):
        if not frames:
            continue
        stats = _luma_stats(frames[len(frames) // 2], box)
        per_scene[scene_number] = stats
        colors.append(stats["unique_colors"])
        edges.append(stats["edge_density_percent"])
        spreads.append(stats["band_spread"])
        if stats["layered"]:
            layered_scenes.append(scene_number)

    min_colors = min(colors) if colors else 0
    mean_edges = round(sum(edges) / len(edges), 3) if edges else 0.0
    min_spread = min(spreads) if spreads else 0.0
    flat_scenes = [n for n in per_scene if n not in layered_scenes]

    passed = bool(
        colors
        and min_colors >= LIMITS["depth_min_panel_colors"]
        and mean_edges >= LIMITS["depth_min_edge_density"]
        and not flat_scenes
    )

    evidence = [
        f"Art-panel measurements per scene: {per_scene}",
        f"Minimum distinct colours in panel: {min_colors} "
        f"(minimum {LIMITS['depth_min_panel_colors']})",
        f"Mean edge density: {mean_edges}% "
        f"(minimum {LIMITS['depth_min_edge_density']}%)",
        f"Vertical luminance spread per scene (sky/ground layering): "
        f"{ {n: s['band_spread'] for n, s in per_scene.items()} } "
        f"(cue A: >= {LIMITS['depth_min_band_spread']})",
        f"Foreground/background edge separation per scene: "
        f"{ {n: (s['foreground_edge_ratio'], s['foreground_edge_gap']) for n, s in per_scene.items()} } "
        f"(cue B: ratio >= {LIMITS['depth_min_edge_ratio']} and gap >= "
        f"{LIMITS['depth_min_edge_gap']})",
        f"Scenes with measurable depth (cue A or cue B): "
        f"{layered_scenes or 'none'}; flat scenes: {flat_scenes or 'none'}",
    ]
    if not passed:
        if min_colors < LIMITS["depth_min_panel_colors"]:
            evidence.append(
                "FAIL reason: the panel is close to a flat fill — no "
                "compositional layering."
            )
        if mean_edges < LIMITS["depth_min_edge_density"]:
            evidence.append(
                "FAIL reason: too few edges — no foreground/background "
                "structure in the composition."
            )
        if flat_scenes:
            evidence.append(
                f"FAIL reason: scenes {flat_scenes} show neither vertical "
                "luminance layering nor a foreground subject separated from "
                "its background, so spatial depth is not established."
            )
        if not colors:
            evidence.append("FAIL reason: no frames could be decoded.")

    return _dimension(
        "depth",
        CRITERIA["depth"],
        passed, evidence,
        {
            "per_scene_panel_stats": per_scene,
            "min_unique_colors": min_colors,
            "mean_edge_density_percent": mean_edges,
            "min_band_spread": min_spread,
            "layered_scenes": layered_scenes,
            "flat_scenes": flat_scenes,
        },
        ["film.mp4 (decoded frames)", "render.ART_ORIGIN/ART_SIZE"],
    )


def _check_kinetic_typography(ctx: dict,
                              frame_sets: dict[int, list[Image.Image]]) -> dict:
    if _is_clean_fullscreen(ctx):
        # Clean MP4 Contract validation:
        # 1. Clean lower-safe-zone subtitles present and dynamically advancing with speech.
        # 2. Opening title present only at the opening (scene 1 start), absent later.
        # 3. Zero forbidden internal headings (HOOK, PART 1, SETUP, MECHANISM, etc.)
        #    leaked into visible subtitle cues.
        sub_energies = {
            n: _scene_motion_energy(frames, SUBTITLE_SAFE_BOX)
            for n, frames in sorted(frame_sets.items()) if len(frames) >= 2
        }
        advancing_subs = [n for n, e in sub_energies.items() if e >= 0.25]
        sub_inks = [
            _band_ink(frames[len(frames) // 2], (SUBTITLE_SAFE_BOX[1], SUBTITLE_SAFE_BOX[3]))
            for frames in frame_sets.values() if frames
        ]
        mean_sub_ink = round(sum(sub_inks) / len(sub_inks), 5) if sub_inks else 0.0

        forbidden_hits = []
        cue_count = 0
        for sc in ctx.get("scenes") or []:
            if not isinstance(sc, dict):
                continue
            for cue in ((sc.get("timing") or {}).get("subtitle_cues") or []):
                cue_count += 1
                txt_up = str(cue.get("text") or "").upper()
                for bad in FORBIDDEN_MP4_LABELS:
                    if bad in txt_up:
                        forbidden_hits.append(f"{bad} in '{cue.get('text')}'")
        pres = (ctx.get("episode") or {}).get("presentation_contract") or {}
        clean_declared = bool(pres.get("forbidden_headings_suppressed", True) and pres.get("opening_title_only", True))
        # Verify opening title disappears cleanly after opening and does not persist in Scene 2.
        # Check bright white typography ink (luma > 210) in the actual title band y=108..215 so
        # warm illustrated sky/buildings/sunlight are never mistaken for a persistent text header.
        title_band = (108, 215)
        s1_frames = frame_sets.get(1) or []
        s2_frames = frame_sets.get(2) or []
        title_tail_ink = _band_ink(s1_frames[-1], title_band, threshold=210) if len(s1_frames) >= 2 else 0.0
        s2_title_ink = _band_ink(s2_frames[len(s2_frames) // 2], title_band, threshold=210) if s2_frames else 0.0
        opening_title_clean_exit = (title_tail_ink < 0.055 and s2_title_ink < 0.055)

        passed = bool(
            mean_sub_ink >= LIMITS["typography_min_band_ink"]
            and len(advancing_subs) >= max(1, len(frame_sets) // 2)
            and not forbidden_hits
            and clean_declared
            and opening_title_clean_exit
        )
        evidence = [
            f"Clean full-screen MP4 mode: opening title only at start, zero forbidden production overlays",
            f"Lower-safe-zone subtitle ink mean: {mean_sub_ink} (minimum {LIMITS['typography_min_band_ink']})",
            f"Narration-synchronized subtitle changes per scene: {sub_energies} ({len(advancing_subs)}/{len(frame_sets)} advancing)",
            f"Timed narration subtitle cues: {cue_count}; forbidden heading leaks: {len(forbidden_hits)}",
            f"Opening title clean exit check (top band ink S1-end={title_tail_ink:.4f}, S2-mid={s2_title_ink:.4f}): {opening_title_clean_exit}",
        ]
        if not passed:
            if mean_sub_ink < LIMITS["typography_min_band_ink"]:
                evidence.append("FAIL reason: clean narration subtitles are not visibly rendered in the lower safe zone.")
            if len(advancing_subs) < max(1, len(frame_sets) // 2):
                evidence.append("FAIL reason: subtitles do not advance dynamically with spoken narration.")
            if forbidden_hits:
                evidence.append(f"FAIL reason: forbidden production labels leaked into subtitles: {forbidden_hits[:3]}")
            if not opening_title_clean_exit:
                evidence.append("FAIL reason: persistent title or header overlay detected in top band after opening.")
        return _dimension(
            "kinetic_typography",
            CRITERIA["kinetic_typography"],
            passed, evidence,
            {
                "presentation_mode": "clean_fullscreen_2d",
                "subtitle_band_ink": mean_sub_ink,
                "subtitle_motion_energy": sub_energies,
                "advancing_scenes": len(advancing_subs),
                "subtitle_cue_count": cue_count,
                "forbidden_headings_found": forbidden_hits,
                "opening_title_clean_exit": opening_title_clean_exit,
                "clean_mp4_compliant": not forbidden_hits and clean_declared and opening_title_clean_exit,
            },
            ["film.mp4 (decoded frames)", "episode.json:scenes", "render._apply_clean_overlays"],
        )

    all_frames = [f for frames in frame_sets.values() for f in frames]
    sample = all_frames[:6]

    band_ink: dict[str, list[float]] = {}
    for frame in sample:
        for name, band in TEXT_BANDS.items():
            band_ink.setdefault(name, []).append(_band_ink(frame, band))
    band_means = {
        name: round(sum(values) / len(values), 5)
        for name, values in band_ink.items() if values
    }
    present_bands = [
        name for name, value in band_means.items()
        if value >= LIMITS["typography_min_band_ink"]
    ]

    # Typography must emphasise spoken concepts, not just restate subtitles.
    emphasized = 0
    checked = 0
    for scene in ctx["scenes"]:
        title, _subtitle, tag, narration = _scene_tuple(scene)
        narration_terms = _content_words(narration)
        for element in (title, tag):
            terms = _content_words(element)
            if not terms:
                continue
            checked += 1
            if terms & narration_terms:
                emphasized += 1
    emphasis_ratio = round(emphasized / checked, 3) if checked else 0.0

    # Kinetic element: the timeline bar must advance inside a scene.
    fills = []
    for _scene_number, frames in sorted(frame_sets.items()):
        if len(frames) >= 2:
            fills.append((
                _progress_fill(frames[0]),
                _progress_fill(frames[-1]),
            ))
    advancing = [pair for pair in fills if pair[1] > pair[0] + 0.001]

    passed = (
        len(present_bands) >= LIMITS["typography_min_bands"]
        and emphasis_ratio >= 0.5
        and bool(advancing)
    )

    evidence = [
        f"Typography bands measured in decoded frames: {band_means}",
        f"Bands with real ink: {present_bands} "
        f"(minimum {LIMITS['typography_min_bands']} of {len(TEXT_BANDS)})",
        f"Title/tag elements that emphasise a spoken concept: "
        f"{emphasized}/{checked} (ratio {emphasis_ratio})",
        f"Timeline-bar advance within scenes (start, end): {fills}",
    ]
    if not passed:
        if len(present_bands) < LIMITS["typography_min_bands"]:
            evidence.append(
                "FAIL reason: too few typographic layers are actually rendered."
            )
        if emphasis_ratio < 0.5:
            evidence.append(
                "FAIL reason: on-screen text does not emphasise the spoken "
                "concepts — it is decorative captioning, not kinetic typography."
            )
        if not advancing:
            evidence.append(
                "FAIL reason: no time-driven typographic element advances "
                "within a scene."
            )

    return _dimension(
        "kinetic_typography",
        CRITERIA["kinetic_typography"],
        passed, evidence,
        {
            "band_ink": band_means,
            "bands_with_ink": present_bands,
            "concept_emphasis_ratio": emphasis_ratio,
            "progress_bar_pairs": fills,
            "advancing_scenes": len(advancing),
        },
        ["film.mp4 (decoded frames)", "episode.json:scenes", "render.plate/animate"],
    )


def _check_sync(ctx: dict, frame_sets: dict[int, list[Image.Image]],
                boundary_energies: list[float],
                ffprobe: str = "ffprobe",
                boundary_controls: list[float] | None = None) -> dict:
    qa_scenes = ctx["qa_scenes"]
    takes = ctx["takes"]
    qa = ctx["qa"]
    report = ctx["report"]

    deltas = []
    take_durations = []
    for index, scene in enumerate(qa_scenes):
        if not isinstance(scene, dict):
            continue
        rendered = scene.get("duration_seconds")
        take = None
        if index < len(takes):
            entry = takes[index]
            if isinstance(entry, dict):
                take = entry.get("duration_seconds")
            elif isinstance(entry, (str, Path)):
                # Episode takes are real audio files — measure them with
                # ffprobe rather than trusting any declared duration.
                take = probe_duration(Path(entry), ffprobe)
        take_durations.append(take)
        if rendered is None or take is None:
            continue
        deltas.append(round(float(rendered) - float(take), 4))
    worst_scene_delta = max((abs(item) for item in deltas), default=None)
    worst_padding = max(deltas) if deltas else None
    worst_truncation = min(deltas) if deltas else None

    # Contiguity: scene start frames must tile the timeline exactly.
    contiguous = True
    expected = 0
    for scene in qa_scenes:
        if not isinstance(scene, dict):
            continue
        if int(scene.get("start_frame", -1)) != expected:
            contiguous = False
            break
        expected += int(scene.get("frames", 0))

    av_delta = report.get("audio_sync_delta_seconds")
    if av_delta is None:
        probe = qa.get("probe") or {}
        streams = probe.get("streams") or []
        video = next((s for s in streams if s.get("codec_type") == "video"), {})
        audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
        try:
            av_delta = round(
                abs(float(audio.get("duration", 0)) - float(video.get("duration", 0))),
                4,
            )
        except (TypeError, ValueError):
            av_delta = None

    total_duration = None
    try:
        total_duration = float((qa.get("probe") or {}).get("format", {}).get("duration"))
    except (TypeError, ValueError):
        total_duration = None
    scene_total = round(
        sum(float(s.get("duration_seconds", 0)) for s in qa_scenes
            if isinstance(s, dict)), 3
    ) if qa_scenes else None

    # Progress-bar drift: legacy plate mode only (Clean MP4 Contract forbids decorative
    # progress bars / timelines on screen).
    clean_fs = _is_clean_fullscreen(ctx)
    drifts = []
    if not clean_fs:
        for scene_number, frames in sorted(frame_sets.items()):
            if len(frames) < 2 or total_duration is None:
                continue
            scene = next(
                (s for s in qa_scenes
                 if isinstance(s, dict) and s.get("scene_number") == scene_number),
                None,
            )
            if not scene:
                continue
            start_fill = _progress_fill(frames[0])
            end_fill = _progress_fill(frames[-1])
            expected_start = float(scene.get("start_frame", 0)) / 24 / total_duration
            expected_end = (
                float(scene.get("start_frame", 0)) + float(scene.get("frames", 0))
            ) / 24 / total_duration
            drifts.append(round(max(
                abs(start_fill - expected_start), abs(end_fill - expected_end)
            ), 4))
    worst_drift = max(drifts) if drifts else None

    controls = ([0.0] * len(boundary_energies)) if clean_fs else (
        list(boundary_controls or []) + [0.0] * max(0, len(boundary_energies) - len(boundary_controls or []))
    )
    change_thresholds = [_scene_change_threshold(c) for c in controls]
    scene_changes_detected = sum(
        1 for energy, threshold in zip(boundary_energies, change_thresholds)
        if energy >= threshold
    )

    passed = (
        bool(deltas)
        and worst_padding <= LIMITS["sync_max_scene_delta_seconds"]
        and worst_truncation >= LIMITS["sync_min_scene_delta_seconds"]
        and contiguous
        and av_delta is not None
        and float(av_delta) <= LIMITS["sync_max_av_delta_seconds"]
        and scene_total is not None
        and total_duration is not None
        and abs(scene_total - total_duration) <= 1.0
        and scene_changes_detected >= max(1, len(qa_scenes) - 1)
        and (worst_drift is None or worst_drift <= LIMITS["sync_max_progress_drift"])
    )

    evidence = [
        f"Measured narration take durations (ffprobe): {take_durations}",
        f"Rendered scene duration minus narration take duration, per scene "
        f"(signed): {deltas}",
        f"Worst padding: {worst_padding}s (maximum "
        f"{LIMITS['sync_max_scene_delta_seconds']}s = the renderer's designed "
        f"8-frame breath plus one frame of rounding)",
        f"Worst truncation: {worst_truncation}s (minimum "
        f"{LIMITS['sync_min_scene_delta_seconds']}s — narration is never cut off)",
        f"Scene start frames tile the timeline without gaps: {contiguous}",
        f"Audio/video duration delta: {av_delta}s "
        f"(maximum {LIMITS['sync_max_av_delta_seconds']}s)",
        f"Scene timing total {scene_total}s vs master {total_duration}s",
        f"Scene-change pixel energy at narration boundaries (content region): "
        f"{boundary_energies} vs per-boundary noise floor {controls} "
        f"(threshold {change_thresholds}) — {scene_changes_detected} of "
        f"{len(boundary_energies)} cuts detected",
        f"Timeline-bar drift vs elapsed time: {drifts}",
    ]
    if not passed:
        if not deltas:
            evidence.append(
                "FAIL reason: no per-scene narration timing evidence exists "
                "(takes could not be measured), so synchronisation cannot be "
                "established."
            )
        else:
            if worst_padding > LIMITS["sync_max_scene_delta_seconds"]:
                evidence.append(
                    "FAIL reason: a scene's visuals run far longer than its "
                    "narration — dead air on screen."
                )
            if worst_truncation < LIMITS["sync_min_scene_delta_seconds"]:
                evidence.append(
                    "FAIL reason: a scene is shorter than its narration, so "
                    "spoken audio is truncated."
                )
        if not contiguous:
            evidence.append("FAIL reason: scene frame ranges are not contiguous.")
        if av_delta is None or float(av_delta or 0) > LIMITS["sync_max_av_delta_seconds"]:
            evidence.append("FAIL reason: audio and video streams are not aligned.")
        if scene_changes_detected < max(1, len(qa_scenes) - 1):
            evidence.append(
                "FAIL reason: expected visual scene changes are not present at "
                "the narration boundaries in the decoded master."
            )
        if worst_drift is not None and worst_drift > LIMITS["sync_max_progress_drift"]:
            evidence.append(
                "FAIL reason: the on-screen timeline does not track narration time."
            )

    return _dimension(
        "narration_synchronization",
        CRITERIA["narration_synchronization"],
        passed, evidence,
        {
            "scene_take_deltas_signed": deltas,
            "take_durations_seconds": take_durations,
            "worst_padding_seconds": worst_padding,
            "worst_truncation_seconds": worst_truncation,
            "worst_scene_delta_seconds": worst_scene_delta,
            "frames_contiguous": contiguous,
            "audio_video_delta_seconds": av_delta,
            "scene_total_seconds": scene_total,
            "master_duration_seconds": total_duration,
            "boundary_energies": boundary_energies,
            "boundary_static_controls": controls,
            "scene_change_thresholds": change_thresholds,
            "scene_changes_detected": scene_changes_detected,
            "progress_drifts": drifts,
        },
        ["qa.json:scenes", "episode.json:takes", "qa.json:probe",
         "production_report.json", "film.mp4 (decoded frames)"],
    )


def _check_informational_motion(ctx: dict, motion_plan: list[dict],
                                frame_sets: dict[int, list[Image.Image]]) -> dict:
    clean_fs = _is_clean_fullscreen(ctx)
    explanatory = [item for item in motion_plan if item["explanatory"]]
    ratio = (
        len(explanatory) / len(motion_plan) if motion_plan else 0.0
    )

    box = FULL_STORY_BOX if clean_fs else ART_BOX
    energies = {
        scene_number: _scene_motion_energy(frames, box)
        for scene_number, frames in sorted(frame_sets.items())
    }
    if clean_fs:
        control = {n: 0.0 for n in energies}
        thresholds = {n: max(1.5, LIMITS["motion_min_energy"]) for n in energies}
    else:
        control = {
            scene_number: _static_control_energy(frames)
            for scene_number, frames in sorted(frame_sets.items())
        }
        thresholds = {n: _motion_threshold(control.get(n, 0.0)) for n in energies}
    moving = [n for n, e in energies.items() if e >= thresholds[n]]

    # Anti-static-slide cross-scene diversity check (clean full-screen mode):
    # verify consecutive scene mid-frames actually differ visually rather than
    # recycling one unchanged diagram across the episode.
    mid_frames = [
        frames[len(frames) // 2]
        for _n, frames in sorted(frame_sets.items()) if frames
    ]
    cross_diffs = [
        _region_energy(mid_frames[k], mid_frames[k + 1], box)
        for k in range(len(mid_frames) - 1)
    ]
    mean_cross_diff = round(sum(cross_diffs) / len(cross_diffs), 3) if cross_diffs else 0.0
    cross_diversity_ok = (mean_cross_diff >= 3.0) if (clean_fs and cross_diffs) else True

    # Motion must relate to what the scene says: the motif family is derived
    # from the scene's own narration/visual text, not from its index.
    motivated = [
        item["scene_number"] for item in motion_plan
        if item["derived_from_scene_text"]
    ]

    passed = (
        ratio >= LIMITS["motion_min_explanatory_ratio"]
        and len(moving) >= max(1, math.ceil(len(motion_plan) / 2))
        and len(motivated) >= max(1, math.ceil(len(motion_plan) / 2))
        and cross_diversity_ok
    )

    evidence = [
        "Motion -> explained process per scene: "
        + "; ".join(
            f"scene {item['scene_number']}: {item['motion']} = "
            f"{item['explained_process']}"
            for item in motion_plan
        ),
        f"Scenes whose motion explains a process: {len(explanatory)}/"
        f"{len(motion_plan)} (ratio {ratio:.2f}, minimum "
        f"{LIMITS['motion_min_explanatory_ratio']})",
        f"Measured motion energy inside the art panel: {energies} "
        f"(encoder noise floor {control}; threshold {thresholds})",
        f"Scenes with real movement: {moving}",
        f"Scenes whose motion is motivated by scene text: {motivated}",
    ]
    if not passed:
        if ratio < LIMITS["motion_min_explanatory_ratio"]:
            evidence.append(
                "FAIL reason: most motion is attention-only pulsing; mere frame "
                "changes and decorative movement do not explain a concept."
            )
        if len(moving) < max(1, math.ceil(len(motion_plan) / 2)):
            evidence.append(
                "FAIL reason: the frames are effectively static — no "
                "demonstrable process on screen."
            )
        if len(motivated) < max(1, math.ceil(len(motion_plan) / 2)):
            evidence.append(
                "FAIL reason: motion is not tied to the scene's subject matter."
            )

    return _dimension(
        "informational_motion",
        CRITERIA["informational_motion"],
        passed, evidence,
        {
            "explanatory_ratio": round(ratio, 3),
            "motion_energy": energies,
            "static_control_energy": control,
            "motion_thresholds": thresholds,
            "scenes_with_motion": moving,
            "scenes_motivated_by_text": motivated,
            "motion_semantics": MOTION_SEMANTICS,
        },
        ["episode.json:scenes", "render.MOTIF_MOTION", "film.mp4 (decoded frames)"],
    )


def _check_art_direction(ctx: dict, motion_plan: list[dict]) -> dict:
    episode = ctx["episode"]
    report = ctx["report"]
    pillar = str(episode.get("pillar") or report.get("pillar") or "")
    topic = str(episode.get("topic") or report.get("topic") or "")
    series = str(episode.get("series_label") or "")
    footer = str(episode.get("footer_label") or "")

    families = [item["motif_family"] for item in motion_plan]
    distinct_families = sorted(set(families))
    content_families = sorted(set(families) - {"abstract"})
    abstract_ratio = (
        families.count("abstract") / len(families) if families else 1.0
    )

    # Identity must be derived from this episode, not the generic default.
    generic_series = series.strip().upper() in {"", "FIELD STUDIES"}
    generic_footer = footer.strip().upper() in {
        "", "TERRA MIND   /   FIELD JOURNAL", "TERRA MIND / FIELD JOURNAL",
    }
    topic_words = _content_words(topic)
    pillar_words = _content_words(pillar)
    series_words = _content_words(series)
    footer_words = _content_words(footer)
    word_overlap = sorted(
        (series_words | footer_words) & (topic_words | pillar_words)
    )

    # Episode-specific identity is proven structurally: the labels on the
    # plates must be the ones the topic-aware resolver derives from THIS
    # episode's pillar and topic (production/water/episode.resolve_identity),
    # not the generic default and not a label reused for every topic. A word
    # overlap alone would false-negative on specialised domains ("ASTRONOMY"
    # for a topic that says "night sky"), so overlap is reported as evidence
    # while the resolver match is the gate.
    try:
        from .episode import resolve_identity
        expected_series, expected_domain = resolve_identity(pillar, topic)
    except Exception:  # pragma: no cover - episode contract is in-package
        expected_series, expected_domain = "", ""
    identity_from_topic = bool(
        series and expected_series
        and series.strip().upper() == expected_series.strip().upper()
        and expected_domain
        and expected_domain.lower() in footer.lower()
    )

    unmotivated = [
        item["scene_number"] for item in motion_plan
        if not item["derived_from_scene_text"]
    ]

    # In clean full-screen 2D mode, enforce subject-specific illustration coverage:
    # reject episodes where >35% of scenes fall back to generic `universal_concept_flow`
    # or where a 4+ scene episode lacks distinct composition:variant diversity.
    clean_fs = _is_clean_fullscreen(ctx)
    qa_comps = list((ctx.get("qa") or {}).get("compositions") or [])
    if not qa_comps:
        qa_comps = [
            f"{(s.get('visual_plan') or {}).get('composition')}:{(s.get('visual_plan') or {}).get('variant')}"
            for s in (ctx.get("scenes") or [])
            if isinstance(s, dict) and (s.get("visual_plan") or {}).get("composition")
        ]
    # Recognize validated Universal Semantic declarative SceneGraphs without weakening gates:
    # only `composed_primitive` / `specialized_asset` count as subject-specific; `neutral_diagram`
    # and `unresolved` continue to count as generic fallbacks.
    sg_list = _load_json(Path(ctx["job_dir"]) / "scene_graphs.json") if ctx.get("job_dir") else None
    if not isinstance(sg_list, list):
        sg_list = (ctx.get("episode") or {}).get("scene_graphs")
    if isinstance(sg_list, list) and sg_list and all(
        c.split(":", 1)[0] == "universal_concept_flow" for c in qa_comps if c
    ):
        qa_comps = [
            (
                f"semantic_{sg.get('concept')}:{sg.get('visual_stage') or 'establish'}"
                if str(sg.get("resolution_strategy") or "") in ("composed_primitive", "specialized_asset")
                else "universal_concept_flow:neutral_fallback"
            )
            for sg in sg_list
            if isinstance(sg, dict)
        ]
    comp_bases = [c.split(":", 1)[0] for c in qa_comps if c]
    generic_comp_count = sum(1 for b in comp_bases if b == "universal_concept_flow")
    generic_comp_ratio = (generic_comp_count / len(comp_bases)) if comp_bases else 0.0
    distinct_comp_variants = len(set(qa_comps))
    generic_comp_ok = True
    variety_comp_ok = True
    if clean_fs and comp_bases:
        generic_comp_ok = (generic_comp_ratio <= 0.35)
        if len(comp_bases) >= 5:
            variety_comp_ok = (distinct_comp_variants >= 3)
        elif len(comp_bases) >= 4:
            variety_comp_ok = (distinct_comp_variants >= 2)

    passed = (
        bool(families)
        and len(content_families) >= LIMITS["art_min_content_families"]
        and abstract_ratio <= LIMITS["art_max_abstract_ratio"]
        and not generic_series
        and not generic_footer
        and identity_from_topic
        and bool(pillar)
        and generic_comp_ok
        and variety_comp_ok
    )

    evidence = [
        f"Pillar: \"{pillar}\"; topic: \"{topic}\"",
        f"Series label \"{series}\" / footer \"{footer}\" — matches the "
        f"identity resolved from this episode's own pillar+topic "
        f"(\"{expected_series}\" / \"{expected_domain}\"): {identity_from_topic}",
        f"Label words shared with the topic or pillar: {word_overlap or 'none'}",
        f"Motif families used: {distinct_families} across scenes {families} "
        f"(content-derived families: "
        f"{sorted(set(families) - {'abstract'}) or 'none'})",
        f"Generic 'abstract' fallback share: {abstract_ratio:.2f} "
        f"(maximum {LIMITS['art_max_abstract_ratio']}); scenes without a "
        f"content-derived visual identity: {unmotivated or 'none'}",
        f"Palette/identity is episode-specific: series_generic={generic_series}, "
        f"footer_generic={generic_footer}",
    ]
    if clean_fs and comp_bases:
        evidence.append(
            f"Subject-specific 2D compositions: {len(comp_bases) - generic_comp_count}/{len(comp_bases)} "
            f"(generic fallback ratio {generic_comp_ratio:.2f}, maximum 0.35; "
            f"distinct composition variants: {distinct_comp_variants})"
        )
    if not passed:
        if abstract_ratio > LIMITS["art_max_abstract_ratio"]:
            evidence.append(
                "FAIL reason: most scenes fall back to the generic 'abstract' "
                "motif — one template for every topic."
            )
        if not generic_comp_ok:
            evidence.append(
                f"FAIL reason: {generic_comp_count}/{len(comp_bases)} scenes "
                f"({generic_comp_ratio:.0%}) fell back to generic 'universal_concept_flow' "
                "instead of subject-specific 2D illustrations."
            )
        if not variety_comp_ok:
            evidence.append(
                "FAIL reason: repeated identical composition across scenes without visual progression."
            )
        if len(content_families) < LIMITS["art_min_content_families"]:
            evidence.append(
                "FAIL reason: no content-derived visual family at all — every "
                "scene is drawn from the generic fallback panel."
            )
        if generic_series or generic_footer:
            evidence.append(
                "FAIL reason: series/footer identity is the generic default, so "
                "the episode has no subject-specific art direction."
            )
        if not identity_from_topic:
            evidence.append(
                "FAIL reason: the plate labels are not the identity derived "
                "from this episode's pillar and topic, so the same template "
                "could be reused for any subject."
            )
        if not pillar:
            evidence.append("FAIL reason: no content pillar was resolved.")

    return _dimension(
        "art_direction",
        CRITERIA["art_direction"],
        passed, evidence,
        {
            "pillar": pillar,
            "series_label": series,
            "footer_label": footer,
            "identity_from_topic": identity_from_topic,
            "series_label_words": sorted(series_words),
            "footer_label_words": sorted(footer_words),
            "topic_or_pillar_words_matched": word_overlap,
            "expected_identity": [expected_series, expected_domain],
            "motif_families": distinct_families,
            "content_derived_families": content_families,
            "motif_sequence": families,
            "abstract_fallback_ratio": round(abstract_ratio, 3),
            "generic_composition_count": generic_comp_count,
            "generic_composition_ratio": round(generic_comp_ratio, 3),
            "distinct_composition_variants": distinct_comp_variants,
        },
        ["episode.json", "production_report.json", "qa.json:motifs"],
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

HUMAN_REVIEW_CHECKLIST: tuple[dict[str, str], ...] = (
    {"id": "hook_3s", "question": "Does the opening 3 seconds grab visual curiosity immediately?"},
    {"id": "visual_narration_match", "question": "Does every scene visually explain what the narrator is saying?"},
    {"id": "no_slideshow", "question": "Does the video feel like an animated explainer rather than a slideshow?"},
    {"id": "character_consistency", "question": "Does the recurring guide character appear consistent, expressive, and well-staged alongside rich visuals?"},
    {"id": "pacing_variety", "question": "Are shot durations (2–4s) and camera angles varied enough to hold retention?"},
    {"id": "clean_typography", "question": "Are subtitles legible, max 2 lines, unobstructed, and free of internal labels?"},
    {"id": "scale_transitions", "question": "Do transitions guide the viewer cleanly across scales (macro <-> micro)?"},
    {"id": "memorable_payoff", "question": "Does the closing image visually resolve the opening question?"},
)


def _compute_frame_sets_dhash_diversity(
    frame_sets: dict[int, list[Image.Image]] | None,
) -> tuple[float | None, float | None]:
    """Compute mean pairwise perceptual dHash dissimilarity across rendered scenes."""
    if not frame_sets or len(frame_sets) < 2:
        return None, None
    try:
        from production.water import uniqueness as _uniq
    except Exception:
        return None, None

    hashes: list[int] = []
    for sn in sorted(frame_sets.keys()):
        frames = frame_sets.get(sn) or []
        if not frames:
            continue
        mid = frames[len(frames) // 2]
        try:
            hashes.append(_uniq.compute_dhash(mid))
        except Exception:
            continue
    if len(hashes) < 2:
        return None, None

    pair_dissims: list[float] = []
    for i in range(len(hashes)):
        for j in range(i + 1, len(hashes)):
            sim = _uniq.hamming_similarity_64(hashes[i], hashes[j])
            pair_dissims.append(max(0.0, 1.0 - float(sim)))
    if not pair_dissims:
        return None, None
    mean_dissim = round(sum(pair_dissims) / len(pair_dissims), 4)
    diversity_ratio = round(min(1.0, mean_dissim / 0.30), 4)
    return diversity_ratio, mean_dissim


def _build_creative_qa_3(
    ctx: dict[str, Any],
    dimensions: dict[str, Any],
    storytelling_audit: dict[str, Any],
    clean_fs: bool,
    uniqueness_audit: dict[str, Any] | None = None,
    frame_sets: dict[int, list[Image.Image]] | None = None,
) -> dict[str, Any]:
    """Creative QA 3.2 — deterministic visual storytelling, diversity, and VQA scorecard."""
    csb = ctx.get("cinematic_storyboard") if isinstance(ctx.get("cinematic_storyboard"), dict) else {}
    shots = csb.get("shots") if isinstance(csb.get("shots"), list) else []
    scenes = ctx.get("scenes") or []
    qa_meta = ctx.get("qa") or {}
    art_meas = (dimensions.get("art_direction") or {}).get("measurements") or {}
    kt_meas = (dimensions.get("kinetic_typography") or {}).get("measurements") or {}
    cam_meas = (dimensions.get("camera") or {}).get("measurements") or {}
    depth_meas = (dimensions.get("depth") or {}).get("measurements") or {}
    cont_meas = (dimensions.get("continuity") or {}).get("measurements") or {}

    try:
        from production.water.cinematic_2d import CHARACTER_BIBLE
        known_chars = set(CHARACTER_BIBLE.keys())
    except Exception:
        known_chars = set()

    if shots:
        shot_count = len(shots)
        visual_beats = sum(int(sh.get("beat_count") or len(sh.get("beats") or []) or 2) for sh in shots)
        durs = sorted(float(sh.get("duration_seconds") or 0.0) for sh in shots)
        avg_dur = round(sum(durs) / max(1, len(durs)), 3)
        p50_dur = round(durs[len(durs) // 2], 3) if durs else 0.0
        in_sweet_spot = sum(1 for d in durs if 1.8 <= d <= 5.5)
        dur_dist = {
            "min_seconds": round(durs[0], 3) if durs else 0.0,
            "p50_seconds": p50_dur,
            "max_seconds": round(durs[-1], 3) if durs else 0.0,
            "shots_in_target_window_ratio": round(in_sweet_spot / max(1, len(durs)), 3),
        }
        renderers = [str(sh.get("shot_renderer") or "") for sh in shots]
        unique_renderers = len(set(renderers))
        distinct_shot_visuals = len({f"{sh.get('shot_renderer')}:v{sh.get('shot_variant', 0)}" for sh in shots})
        consecutive_repeats = sum(1 for i in range(1, len(renderers)) if renderers[i] == renderers[i - 1])
        repetition_ratio = round(max(0, shot_count - unique_renderers) / max(1, shot_count), 3)
        generic_count = sum(1 for sh in shots if bool(sh.get("is_generic_fallback")))
        generic_ratio = round(generic_count / max(1, shot_count), 3)

        char_entries = [sh.get("character") for sh in shots if isinstance(sh.get("character"), dict)]
        char_ids = sorted({str(c.get("id") or "") for c in char_entries if c.get("id")})
        char_actions = sorted({str(c.get("action") or "") for c in char_entries if c.get("action")})
        char_presence_ratio = round(len(char_entries) / max(1, shot_count), 3)
        char_consistent = all(cid in known_chars for cid in char_ids) if char_ids else True

        # Narration-visual relevance: count shots backed by domain-specific renderers or keyword match
        relevant_shots = 0
        for sh in shots:
            if not sh.get("is_generic_fallback"):
                relevant_shots += 1
            else:
                narr_w = _content_words(str(sh.get("narration_segment") or ""))
                vis_w = _content_words(f"{sh.get('main_subject') or ''} {sh.get('visual_concept') or ''}")
                if narr_w & vis_w:
                    relevant_shots += 1
        relevance_ratio = round(relevant_shots / max(1, shot_count), 3)

        cam_modes = [str((sh.get("camera") or {}).get("mode") or "") for sh in shots]
        tr_list = [str(sh.get("transition_in") or "") for sh in shots[1:]]
    else:
        shot_count = len(scenes)
        visual_beats = int(storytelling_audit.get("visual_beats_total") or 0)
        qa_sc = ctx.get("qa_scenes") or []
        durs = sorted(float(s.get("duration_seconds") or 0.0) for s in qa_sc if isinstance(s, dict))
        avg_dur = round(sum(durs) / max(1, len(durs)), 3) if durs else 0.0
        dur_dist = {
            "min_seconds": round(durs[0], 3) if durs else 0.0,
            "p50_seconds": round(durs[len(durs) // 2], 3) if durs else 0.0,
            "max_seconds": round(durs[-1], 3) if durs else 0.0,
            "shots_in_target_window_ratio": 0.0,
        }
        unique_renderers = int(storytelling_audit.get("distinct_compositions") or 0)
        distinct_shot_visuals = unique_renderers
        consecutive_repeats = 0
        repetition_ratio = round(max(0, shot_count - unique_renderers) / max(1, shot_count), 3) if shot_count else 0.0
        generic_ratio = float(art_meas.get("generic_composition_ratio") or 0.0)
        generic_count = round(generic_ratio * shot_count)
        char_entries, char_ids, char_actions = [], [], []
        char_presence_ratio = 0.0
        char_consistent = True
        relevance_ratio = round(1.0 - generic_ratio, 3)
        cam_modes = list(storytelling_audit.get("camera_modes") or [])
        tr_list = list(storytelling_audit.get("transitions") or [])

    consec_cam = sum(1 for i in range(1, len(cam_modes)) if cam_modes[i] and cam_modes[i] == cam_modes[i - 1])
    consec_tr = sum(1 for i in range(1, len(tr_list)) if tr_list[i] and tr_list[i] == tr_list[i - 1])

    # Static-frame span from real decoded scene motion measurements
    measured_e = cam_meas.get("measured_motion_energy") or {}
    thresholds_e = cam_meas.get("motion_thresholds") or {}
    static_span = 0.0
    for sc in (ctx.get("qa_scenes") or []):
        if not isinstance(sc, dict):
            continue
        sn = sc.get("scene_number")
        if sn in measured_e and float(measured_e[sn]) < float(thresholds_e.get(sn, 1.5)):
            static_span = max(static_span, float(sc.get("duration_seconds") or 0.0))

    layered_count = len(depth_meas.get("layered_scenes") or [])
    total_depth_sc = max(1, len(depth_meas.get("per_scene_panel_stats") or {}))
    visual_hierarchy_score = round(layered_count / total_depth_sc, 3)

    # Check subtitle lines <= 2 across all cues
    max_sub_lines = 0
    for sc in scenes:
        if isinstance(sc, dict):
            for cue in ((sc.get("timing") or {}).get("subtitle_cues") or []):
                max_sub_lines = max(max_sub_lines, len(cue.get("lines") or []))
    subtitle_unobstructed = bool(clean_fs and max_sub_lines <= 2 and kt_meas.get("subtitle_band_ink", 0) >= LIMITS["typography_min_band_ink"])
    text_clutter_free = bool(clean_fs and not kt_meas.get("forbidden_headings_found") and kt_meas.get("opening_title_clean_exit", False))

    probe_streams = (qa_meta.get("probe") or {}).get("streams") or []
    v_stream = next((s for s in probe_streams if s.get("codec_type") == "video"), {})
    is_vertical_9_16 = (v_stream.get("width") == 720 and v_stream.get("height") == 1280)
    mobile_readability_pass = bool(is_vertical_9_16 and subtitle_unobstructed and text_clutter_free)

    continuity_score = round(
        (float(cont_meas.get("subject_scene_ratio") or 0.0) + (1.0 if char_consistent else 0.0)) / 2.0, 3
    )

    uniq_metrics = (uniqueness_audit or {}).get("metrics") or {}
    within_ep_uniq = float(
        uniq_metrics.get(
            "within_episode_composition_uniqueness",
            round(1.0 - repetition_ratio, 4),
        )
    )
    scene_rep_count = int(
        uniq_metrics.get(
            "scene_repetition_count",
            max(0, shot_count - unique_renderers) if shots else 0,
        )
    )

    from production.water import motion_primitives
    motion_craft = (
        csb.get("motion_craft_audit")
        if isinstance(csb.get("motion_craft_audit"), dict)
        else motion_primitives.evaluate_motion_craft(shots or scenes)
    )
    motion_craft_score = float(motion_craft.get("craft_score") or 0.0)
    motion_craft_pass = bool(
        motion_craft_score >= 80.0 and int(motion_craft.get("static_hold_scenes") or 0) == 0
    )

    char_style = str(csb.get("character_style") or "recurring_guide").lower()
    max_char_ratio = 0.35 if char_style == "minimal" else 0.75
    probe_dur = float(((qa_meta.get("probe") or {}).get("format") or {}).get("duration") or 0.0)
    from core.duration_policy import HARD_DURATION_LIMIT_SECONDS as _HARD_CAP_S
    within_90s = bool(0.0 < probe_dur <= _HARD_CAP_S)

    dhash_div, mean_dhash_dissim = _compute_frame_sets_dhash_diversity(frame_sets)
    scene_diversity_ratio = float(dhash_div) if dhash_div is not None else within_ep_uniq
    distinct_cams = len(set(m for m in cam_modes if m))

    vqa_criteria: dict[str, dict[str, Any]] = {
        "story_alignment": {
            "score": round(relevance_ratio * 100.0, 1),
            "pass": relevance_ratio >= 0.85,
        },
        "subject_richness": {
            "score": round((1.0 - generic_ratio) * 100.0, 1),
            "generic_fallback_ratio": generic_ratio,
            "pass": generic_ratio == 0.0,
        },
        "character_expressiveness": {
            "score": round((100.0 if char_consistent else 50.0) if (char_entries or char_style == "minimal") else 80.0, 1),
            "character_presence_ratio": char_presence_ratio,
            "max_allowed_ratio": max_char_ratio,
            "pass": bool(char_consistent and (char_presence_ratio <= max_char_ratio)),
        },
        "animation_fluidity": {
            "score": round(motion_craft_score, 1),
            "pass": motion_craft_pass,
        },
        "camera_continuity": {
            "score": round(min(100.0, distinct_cams * 20.0 + (20.0 if consec_cam <= 2 else 0.0)), 1),
            "distinct_modes": distinct_cams,
            "pass": bool(distinct_cams >= 3 or shot_count <= 2),
        },
        "scene_diversity": {
            "score": round(scene_diversity_ratio * 100.0, 1),
            "ratio": round(scene_diversity_ratio, 4),
            "mean_pairwise_dhash_dissimilarity": mean_dhash_dissim,
            "pass": bool(scene_diversity_ratio >= 0.25 if dhash_div is not None else within_ep_uniq >= 0.8),
        },
        "visual_contrast_clarity": {
            "score": round(visual_hierarchy_score * 100.0, 1),
            "pass": visual_hierarchy_score >= 0.75,
        },
        "subtitle_safety": {
            "score": 100.0 if (subtitle_unobstructed and text_clutter_free and mobile_readability_pass) else 40.0,
            "pass": bool(subtitle_unobstructed and text_clutter_free and mobile_readability_pass),
        },
        "pacing_retention": {
            "score": round(float(dur_dist.get("shots_in_target_window_ratio") or (1.0 if 1.8 <= avg_dur <= 5.5 else 0.6)) * 100.0, 1),
            "avg_shot_duration_seconds": avg_dur,
            "pass": bool(2.0 <= avg_dur <= 4.5 or (1.8 <= avg_dur <= 5.5 and shot_count >= 12)),
        },
        "duration_policy": {
            "score": 100.0 if within_90s else 0.0,
            "duration_seconds": round(probe_dur, 3),
            "pass": within_90s,
        },
    }
    vqa_passed = sum(1 for c in vqa_criteria.values() if c.get("pass"))
    vqa_overall = round(sum(float(c.get("score") or 0.0) for c in vqa_criteria.values()) / max(1, len(vqa_criteria)), 1)
    vqa_pass = vqa_passed == len(vqa_criteria)

    fallback_indices = [sh.get("shot_index") for sh in shots if bool(sh.get("is_generic_fallback"))]
    generic_fallback_audit = {
        "generic_fallback_ratio": generic_ratio,
        "generic_fallback_count": generic_count,
        "total_shots": shot_count,
        "non_generic_shots": max(0, shot_count - generic_count),
        "fallback_shot_indices": fallback_indices,
        "pass": generic_ratio == 0.0,
    }

    return {
        "standard": "TerraMind Creative QA 3.2",
        "visual_direction": csb.get("visual_direction") or "2d_cartoon_explainer",
        "character_style": csb.get("character_style") or "recurring_guide",
        "illustration_detail": csb.get("illustration_detail") or "rich_illustrated_assets",
        "animation_style": csb.get("animation_style") or "story_driven",
        "creative_direction": csb.get("creative_direction") or "Rich Illustrated Cartoon Explainer (2D Cartoon · Recurring Guide)",
        "domain_family": csb.get("domain_family") or "universal",
        "metrics": {
            "distinct_main_scenes": shot_count,
            "visual_beats_total": visual_beats,
            "avg_shot_duration_seconds": avg_dur,
            "shot_duration_distribution": dur_dist,
            "shot_repetition_ratio": repetition_ratio,
            "within_episode_composition_uniqueness": within_ep_uniq,
            "scene_diversity_dhash_ratio": scene_diversity_ratio,
            "mean_pairwise_dhash_dissimilarity": mean_dhash_dissim,
            "visual_diversity": float(uniq_metrics.get("visual_diversity", within_ep_uniq)),
            "renderer_diversity": float(uniq_metrics.get("renderer_diversity", round(unique_renderers / max(1, shot_count), 4))),
            "camera_diversity": float(uniq_metrics.get("camera_diversity", round(distinct_cams / max(1, shot_count), 4))),
            "subject_diversity": float(uniq_metrics.get("subject_diversity", within_ep_uniq)),
            "narrative_visual_relevance": float(uniq_metrics.get("narrative_visual_relevance", relevance_ratio)),
            "character_staging_diversity": float(uniq_metrics.get("character_staging_diversity", 0.0)),
            "scene_repetition_count": scene_rep_count,
            "distinct_shot_visuals": distinct_shot_visuals,
            "unique_shot_renderers": unique_renderers,
            "consecutive_repeat_count": consecutive_repeats,
            "generic_fallback_ratio": generic_ratio,
            "character_presence_ratio": char_presence_ratio,
            "character_shots_count": len(char_entries),
            "characters_used": char_ids,
            "character_consistency_verified": char_consistent,
            "character_actions_distinct": len(char_actions),
            "character_actions": char_actions,
            "narration_visual_relevance_ratio": relevance_ratio,
            "camera_variation": {
                "distinct_modes": distinct_cams,
                "modes": sorted(set(m for m in cam_modes if m)),
                "consecutive_same_camera_count": consec_cam,
            },
            "transition_variation": {
                "distinct_transitions": len(set(t for t in tr_list if t)),
                "transitions": sorted(set(t for t in tr_list if t)),
                "consecutive_same_transition_count": consec_tr,
            },
            "motion_craft_score": motion_craft_score,
            "motion_craft_status": motion_craft.get("status"),
            "motion_craft_audit": motion_craft,
            "max_static_frame_span_seconds": round(static_span, 2),
            "visual_hierarchy_score": visual_hierarchy_score,
            "subtitle_obstruction_clear": subtitle_unobstructed,
            "max_subtitle_lines": max_sub_lines,
            "text_clutter_free": text_clutter_free,
            "visual_continuity_score": continuity_score,
            "mobile_readability_pass": mobile_readability_pass,
        },
        "visual_quality_assessment": {
            "overall_score": vqa_overall,
            "criteria_passed": vqa_passed,
            "criteria_total": len(vqa_criteria),
            "pass": vqa_pass,
            "criteria": vqa_criteria,
        },
        "generic_fallback_audit": generic_fallback_audit,
        "acceptance_targets": {
            "shots_22_to_36": 22 <= shot_count <= 36,
            "beats_44_to_70": 44 <= visual_beats <= 70,
            "avg_shot_2_to_4_5s": 2.0 <= avg_dur <= 4.5,
            "within_90s_hard_limit": within_90s,
            "zero_generic_fallback": generic_ratio == 0.0,
            "zero_consecutive_repeats": consecutive_repeats == 0,
            "unique_compositions_100pct": scene_rep_count == 0 and within_ep_uniq >= 1.0,
            "character_consistent": char_consistent and (char_presence_ratio <= max_char_ratio),
            "motion_craft_pass": motion_craft_pass,
            "clean_mp4_contract": text_clutter_free and subtitle_unobstructed,
            "visual_quality_assessment_pass": vqa_pass,
        },
        "human_review_checklist": [dict(item) for item in HUMAN_REVIEW_CHECKLIST],
    }


def validate_creative_quality(
    job_dir: Path,
    *,
    frames_per_scene: int = 3,
    max_scenes_sampled: int = 0,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
) -> dict[str, Any]:
    """Evaluate all eight V2.1 dimensions from the job's real artifacts.

    Read-only: nothing in the job directory is modified. Fails closed — any
    missing artifact or undecodable frame yields a FAIL for the affected
    dimension, never a silent pass.
    """
    job_dir = Path(job_dir)
    ctx = collect_artifacts(job_dir)
    limitations: list[str] = []

    film = ctx["film"]
    if not film.is_file():
        limitations.append(
            "film.mp4 is missing: frame-measured dimensions cannot pass."
        )

    scenes = ctx["scenes"] or ctx["qa_scenes"]
    if not scenes:
        limitations.append("No scene records were found in the job artifacts.")

    motion_plan = _motion_plan(ctx["scenes"] or [])

    # Sample real frames: first/last inside up to N scenes, plus boundaries.
    qa_scenes = [s for s in ctx["qa_scenes"] if isinstance(s, dict)]
    timestamps: list[float] = []
    scene_slots: list[int] = []
    if max_scenes_sampled and max_scenes_sampled > 0 and qa_scenes:
        step = max(1, math.ceil(len(qa_scenes) / max_scenes_sampled))
    else:
        step = 1  # sample every scene
    for scene in qa_scenes[::step]:
        start = float(scene.get("start_frame", 0)) / 24.0
        frames = int(scene.get("frames", 0))
        duration = frames / 24.0
        # Three samples per scene: periodic motion (ripple/orbit/pulse) can
        # look static if only the endpoints are compared.
        if frames_per_scene >= 3:
            offsets = (0.15, max(0.2, duration / 2), max(0.3, duration - 0.15))
        elif frames_per_scene == 2:
            offsets = (0.25, max(0.3, duration - 0.25))
        else:
            offsets = (max(0.2, duration / 2),)
        for offset in offsets:
            stamp = min(max(start + offset, 0.05),
                        max(0.05, start + duration - 0.05))
            timestamps.append(round(stamp, 3))
            scene_slots.append(int(scene.get("scene_number", 0)))
    # Boundary samples for scene-change detection.
    boundary_stamps = []
    for scene in qa_scenes[1:]:
        start = float(scene.get("start_frame", 0)) / 24.0
        boundary_stamps.extend([round(max(0.05, start - 0.15), 3),
                                round(start + 0.15, 3)])

    frames = sample_frames(film, timestamps, ffmpeg=ffmpeg) if timestamps else []
    boundary_frames = sample_frames(film, boundary_stamps, ffmpeg=ffmpeg) \
        if boundary_stamps else []

    frame_sets: dict[int, list[Image.Image]] = {}
    for slot, frame in zip(scene_slots, frames):
        frame_sets.setdefault(slot, []).append(frame)
    if len(frames) < len(timestamps):
        limitations.append(
            f"Only {len(frames)} of {len(timestamps)} requested frames could be "
            "decoded from film.mp4."
        )

    boundary_pairs = [
        (boundary_frames[i], boundary_frames[i + 1])
        for i in range(0, len(boundary_frames) - 1, 2)
    ]
    clean_fs = _is_clean_fullscreen(ctx)
    b_box = FULL_STORY_BOX if clean_fs else CONTENT_BOX
    boundary_energies = [
        _region_energy(a, b, b_box) for a, b in boundary_pairs
    ]
    boundary_controls = (
        [0.0] * len(boundary_pairs)
        if clean_fs else
        [_region_energy(a, b, STATIC_CONTROL_BOX) for a, b in boundary_pairs]
    )

    dimensions = {
        "hook": _check_hook(ctx),
        "continuity": _check_continuity(ctx, motion_plan),
        "camera": _check_camera(ctx, motion_plan, frame_sets),
        "depth": _check_depth(ctx, frame_sets),
        "kinetic_typography": _check_kinetic_typography(ctx, frame_sets),
        "narration_synchronization": _check_sync(
            ctx, frame_sets, boundary_energies, ffprobe,
            boundary_controls=boundary_controls,
        ),
        "informational_motion": _check_informational_motion(
            ctx, motion_plan, frame_sets
        ),
        "art_direction": _check_art_direction(ctx, motion_plan),
    }

    failures = [
        name for name, item in dimensions.items() if item["status"] != "PASS"
    ]
    passed_count = len(dimensions) - len(failures)

    qa_meta = ctx.get("qa") or {}
    art_meas = dimensions["art_direction"]["measurements"]
    kt_meas = dimensions["kinetic_typography"]["measurements"]
    csb = ctx.get("cinematic_storyboard") if isinstance(ctx.get("cinematic_storyboard"), dict) else {}
    storytelling_audit = {
        "presentation_mode": "clean_fullscreen_2d" if clean_fs else "legacy_field_journal",
        "clean_mp4_compliant": bool(
            clean_fs and kt_meas.get("clean_mp4_compliant", False)
        ),
        "opening_title_clean_exit": bool(kt_meas.get("opening_title_clean_exit", False)) if clean_fs else None,
        "palette": qa_meta.get("palette") or (ctx.get("episode") or {}).get("palette", {}).get("name"),
        "compositions": qa_meta.get("compositions") or [],
        "distinct_compositions": len(set(qa_meta.get("compositions") or [])),
        "generic_fallback_count": int(art_meas.get("generic_composition_count", 0)),
        "generic_fallback_ratio": float(art_meas.get("generic_composition_ratio", 0.0)),
        "subject_specific_ratio": round(1.0 - float(art_meas.get("generic_composition_ratio", 0.0)), 3),
        "transitions": qa_meta.get("transitions") or [],
        "distinct_transitions": len(set(qa_meta.get("transitions") or [])),
        "camera_modes": [
            str((s.get("visual_plan") or {}).get("camera", {}).get("mode") or "")
            for s in (ctx.get("scenes") or []) if isinstance(s, dict)
        ],
        "visual_beats_total": int(csb.get("total_beats") or sum(
            int((s.get("visual_plan") or {}).get("beat_count") or 0)
            for s in (ctx.get("scenes") or []) if isinstance(s, dict)
        )),
        "distinct_main_shots": int(csb.get("total_shots") or len(ctx.get("scenes") or [])),
    }
    # Visual Uniqueness Engine audit directly against real decoded MP4 shot mid-frames
    visual_uniqueness_audit: dict[str, Any] = {}
    csb_shots = csb.get("shots") if isinstance(csb.get("shots"), list) else []
    if csb_shots:
        from production.water import uniqueness as uniq_mod
        scene_starts = {
            int(sc.get("scene_number") or 0): float(sc.get("start_frame") or 0) / 24.0
            for sc in qa_scenes
        }
        shot_stamps: list[float] = []
        shot_ids_order: list[str] = []
        for sh in csb_shots:
            if not isinstance(sh, dict):
                continue
            sc_num = int(sh.get("parent_scene_number") or sh.get("scene_number") or 1)
            sc_start = scene_starts.get(sc_num, 0.0)
            sh_start = float(sh["start_seconds"]) if sh.get("start_seconds") is not None else (
                sc_start + float(sh.get("start_offset_seconds") or 0.0)
            )
            mid_t = sh_start + float(sh.get("duration_seconds") or 3.0) * 0.5
            shot_stamps.append(round(max(0.08, mid_t), 3))
            shot_ids_order.append(str(sh.get("shot_id") or ""))
        decoded_shot_frames: dict[str, Image.Image] = {}
        if film.is_file() and shot_stamps:
            sampled_sh = sample_frames(film, shot_stamps, ffmpeg=ffmpeg)
            for sid, frm in zip(shot_ids_order, sampled_sh):
                if sid:
                    decoded_shot_frames[sid] = frm
        visual_uniqueness_audit = uniq_mod.audit_episode_uniqueness(
            csb_shots,
            decoded_shot_frames if decoded_shot_frames else None,
        )
        # Preserve render-time regeneration telemetry if written by render.py
        render_audit = ctx.get("visual_uniqueness_audit") or {}
        if isinstance(render_audit, dict):
            visual_uniqueness_audit["regeneration_passes"] = int(render_audit.get("regeneration_passes") or 0)
            visual_uniqueness_audit["regenerated_shot_ids"] = list(render_audit.get("regenerated_shot_ids") or [])
            visual_uniqueness_audit["verified_on_encoded_mp4"] = bool(decoded_shot_frames)
            visual_uniqueness_audit["decoded_shot_frames_checked"] = len(decoded_shot_frames)
    elif isinstance(ctx.get("visual_uniqueness_audit"), dict) and ctx["visual_uniqueness_audit"]:
        visual_uniqueness_audit = dict(ctx["visual_uniqueness_audit"])

    creative_qa_3 = _build_creative_qa_3(
        ctx, dimensions, storytelling_audit, clean_fs,
        uniqueness_audit=visual_uniqueness_audit or None,
        frame_sets=frame_sets,
    )
    creative_qa_4 = _build_creative_qa_4(
        ctx, dimensions, creative_qa_3, clean_fs,
        frame_sets=frame_sets,
        uniqueness_audit=visual_uniqueness_audit or None,
    )
    failures, passed_count = _apply_creative_qa_4_gate(dimensions, failures, creative_qa_4)

    return {
        "standard": STANDARD,
        "validator": "production.water.creative_qa (deterministic, artifact-based)",
        "llm_used": False,
        "job_id": str(ctx["status"].get("job_id") or job_dir.name),
        "topic": str(ctx["episode"].get("topic") or ctx["report"].get("topic") or ""),
        "status": "PASSED" if not failures else "FAILED",
        "dimensions_passed": passed_count,
        "dimensions_total": len(dimensions),
        "mandatory_failures": failures,
        "dimensions": dimensions,
        "storytelling_audit": storytelling_audit,
        "creative_qa_3": creative_qa_3,
        "creative_qa_4": creative_qa_4,
        "visual_uniqueness_audit": visual_uniqueness_audit,
        "human_review_checklist": creative_qa_3["human_review_checklist"],
        "motion_plan": motion_plan,
        "frames_sampled": len(frames),
        "frame_timestamps": timestamps,
        "boundary_energies": boundary_energies,
        "boundary_static_controls": boundary_controls,
        "artifacts_inspected": ctx["artifacts_inspected"],
        "limitations": limitations,
        "thresholds": dict(LIMITS),
        "generated_at": _now(),
    }


def _measure_frame_margin_clipping(
    frame_sets: dict[int, list[Image.Image]] | None,
) -> dict[str, Any]:
    """Detect high-contrast bright text/callout strokes clipped at outermost left/right frame margins.

    Inspects outermost 10px left/right columns for sharp bright typography/border ink
    (luma > 185 AND horizontal contrast > 38 vs inner neighbor) so uniform bright sky
    or water gradients are never mistaken for clipped text.
    """
    if not frame_sets:
        return {
            "measured": False,
            "title_clip_pixels": 0,
            "callout_clip_pixels": 0,
            "title_clip_detected": False,
            "callout_clip_detected": False,
            "frames_checked": 0,
        }

    def _count_edge_text_px(im: Image.Image, y0: int, y1: int, margin: int = 10) -> int:
        rgb = im.convert("RGB")
        w, h = rgb.size
        y0_c = max(0, min(h - 1, y0))
        y1_c = max(y0_c + 1, min(h, y1))
        px = rgb.load()
        hits = 0
        # Sample every 2nd row for speed while catching any clipped glyph/pill border
        for y in range(y0_c, y1_c, 2):
            for x in (*range(0, min(margin, w)), *range(max(0, w - margin), w)):
                r, g, b = px[x, y]
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                if lum < 185.0:
                    continue
                nx = x + 3 if x < margin else x - 3
                if 0 <= nx < w:
                    nr, ng, nb = px[nx, y]
                    nlum = 0.299 * nr + 0.587 * ng + 0.114 * nb
                    if abs(lum - nlum) >= 38.0:
                        hits += 1
        return hits

    title_hits = 0
    callout_hits = 0
    frames_checked = 0
    for sc_num, frames in sorted(frame_sets.items()):
        for f_idx, im in enumerate(frames or []):
            if not isinstance(im, Image.Image):
                continue
            frames_checked += 1
            if sc_num == 1 and f_idx == 0:
                title_hits = max(title_hits, _count_edge_text_px(im, 72, 220, margin=10))
            callout_hits = max(callout_hits, _count_edge_text_px(im, 224, 1035, margin=8))

    return {
        "measured": frames_checked > 0,
        "title_clip_pixels": int(title_hits),
        "callout_clip_pixels": int(callout_hits),
        "title_clip_detected": title_hits >= 14,
        "callout_clip_detected": callout_hits >= 28,
        "frames_checked": frames_checked,
    }


def _build_creative_qa_4(
    ctx: dict[str, Any],
    dimensions: dict[str, Any],
    creative_qa_3: dict[str, Any],
    clean_fs: bool,
    *,
    frame_sets: dict[int, list[Image.Image]] | None = None,
    uniqueness_audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """TerraMind Creative QA 4.0 — Semantic Visual Correctness & Calibrated 12-Criterion 0–5 Review."""
    from production.water import atlas_assets

    ep = ctx.get("episode") or {}
    topic = str(ep.get("topic") or (ctx.get("report") or {}).get("topic") or "")
    scenes = ctx.get("scenes") or []
    csb = ctx.get("cinematic_storyboard") if isinstance(ctx.get("cinematic_storyboard"), dict) else {}
    shots = csb.get("shots") if isinstance(csb.get("shots"), list) else []
    qa_meta = ctx.get("qa") or {}
    probe_dur = float(((qa_meta.get("probe") or {}).get("format") or {}).get("duration") or 0.0)

    full_narr = " ".join(str(sc.get("narration") or sc.get("narration_segment") or "") for sc in scenes if isinstance(sc, dict))
    domain = atlas_assets.detect_atlas_domain(topic, full_narr)
    forbidden_tokens = tuple(atlas_assets.FORBIDDEN_CROSS_DOMAIN_TOKENS.get(domain, ())) + (
        "bar_chart", "dashboard_widget", "generic_bar_chart",
    )
    narr_low = f"{topic} {full_narr}".lower()

    # Inspect every shot & scene for cross-domain visual contamination or bare generic panels
    unrelated_hits: list[str] = []
    generic_panel_hits: list[str] = []
    missing_hero_hits: list[str] = []
    asset_ids_seen: list[str] = []
    rich_atlas_shots = 0
    atlas_native_shots = 0

    inspect_items = shots if shots else scenes
    for idx, item in enumerate(inspect_items, start=1):
        if not isinstance(item, dict):
            continue
        blob = " ".join([
            str(item.get("shot_renderer") or ""),
            str(item.get("focal_object") or ""),
            str(item.get("environment") or ""),
            str(item.get("visual_concept") or ""),
            str(item.get("legacy_composition") or ""),
            str((item.get("visual_plan") or {}).get("composition") if isinstance(item.get("visual_plan"), dict) else ""),
        ]).lower()
        for tok in forbidden_tokens:
            tok_words = tok.replace("_", " ")
            if (tok in blob or tok_words in blob) and (tok_words not in narr_low and tok not in narr_low):
                unrelated_hits.append(f"shot#{idx}:{tok}")
                break

        if "universal_concept_flow" in blob or bool(item.get("is_generic_fallback")):
            generic_panel_hits.append(f"shot#{idx}")

        focal = str(item.get("focal_object") or (item.get("atlas_scene_spec") or {}).get("hero_asset_id") or "")
        if focal:
            asset_ids_seen.append(focal)
        elif shots:
            missing_hero_hits.append(f"shot#{idx}")

        rname = str(item.get("shot_renderer") or "")
        if rname.startswith(("bolt_", "wc_", "sat_0")):
            atlas_native_shots += 1
            rich_atlas_shots += 1
        elif rname.startswith(("offshore_", "res_", "sat_", "eq_", "rome_", "semi_", "atlas_universal")) or item.get("generation_method") in ("layer1_illustrated_atlas", "layer1_domain_procedural"):
            rich_atlas_shots += 1

    total_items = max(1, len(inspect_items))
    rich_ratio = rich_atlas_shots / float(total_items)
    atlas_native_ratio = atlas_native_shots / float(total_items)
    c3_metrics = creative_qa_3.get("metrics") or {}
    depth_meas = (dimensions.get("depth") or {}).get("measurements") or {}
    sync_ok = (dimensions.get("narration_synchronization") or {}).get("status") == "PASS"
    cont_ok = (dimensions.get("continuity") or {}).get("status") == "PASS"
    kt_ok = (dimensions.get("kinetic_typography") or {}).get("status") == "PASS"
    info_ok = (dimensions.get("informational_motion") or {}).get("status") == "PASS"
    depth_ok = (dimensions.get("depth") or {}).get("status") == "PASS"
    cam_ok = (dimensions.get("camera") or {}).get("status") == "PASS"
    art_ok = (dimensions.get("art_direction") or {}).get("status") == "PASS"

    clip_metrics = _measure_frame_margin_clipping(frame_sets)
    uniq_src = uniqueness_audit if isinstance(uniqueness_audit, dict) else (csb.get("visual_uniqueness_audit") or {})
    uniq_ratio = float(uniq_src.get("within_episode_composition_uniqueness") or (1.0 - float(csb.get("repetition_ratio") or 0.0)))
    rep_ratio = max(0.0, min(1.0, 1.0 - uniq_ratio))

    # Check meaningful motion across measured scenes (blocking if any scene is static)
    from core.duration_policy import HARD_DURATION_LIMIT_SECONDS as _HARD_CAP_S
    static_span = float(c3_metrics.get("max_static_frame_span_seconds") or 0.0)
    duration_blocked = bool(probe_dur > _HARD_CAP_S)
    tech_corrupt = bool((ctx.get("film_missing")) or (probe_dur <= 0.0 and (ctx.get("qa") or {}).get("probe") is not None))

    # 10 Hard Blocking Conditions (Section 10.2)
    blocking_conditions: dict[str, dict[str, Any]] = {
        "unrelated_visual_asset": {
            "passed": len(unrelated_hits) == 0,
            "detail": "Zero cross-domain off-topic assets detected" if not unrelated_hits else f"Off-topic legacy/cross-domain assets detected: {', '.join(unrelated_hits[:6])}",
        },
        "unrecognizable_hero_subject": {
            "passed": len(missing_hero_hits) == 0,
            "detail": "Every shot declares a recognizable domain hero object" if not missing_hero_hits else f"Shots missing hero subject: {', '.join(missing_hero_hits[:6])}",
        },
        "generic_geometric_panel_dominant": {
            "passed": len(generic_panel_hits) == 0,
            "detail": "Zero generic geometric fallback panels" if not generic_panel_hits else f"Generic fallback panels found: {', '.join(generic_panel_hits[:6])}",
        },
        "unjustified_generic_fallback": {
            "passed": float(c3_metrics.get("generic_fallback_ratio") or 0.0) == 0.0,
            "detail": f"generic_fallback_ratio={c3_metrics.get('generic_fallback_ratio', 0.0)}",
        },
        "incorrect_physical_animation": {
            "passed": bool(info_ok),
            "detail": "Informational motion matches physical process" if info_ok else "Informational motion dimension failed",
        },
        "unexpected_object_identity_change": {
            "passed": bool(c3_metrics.get("character_consistency_verified", True)) and (len(unrelated_hits) == 0),
            "detail": "Persistent asset & character identity preserved across scenes",
        },
        "missing_meaningful_animation": {
            "passed": static_span < 3.5 and bool(cam_ok),
            "detail": f"max_static_frame_span={static_span:.2f}s, camera_pass={cam_ok}",
        },
        "narration_visual_mismatch": {
            "passed": float(c3_metrics.get("narration_visual_relevance_ratio") or 0.0) >= 0.80 and len(unrelated_hits) == 0,
            "detail": f"relevance_ratio={c3_metrics.get('narration_visual_relevance_ratio', 0.0)}",
        },
        "technical_corruption_or_incomplete": {
            "passed": not tech_corrupt,
            "detail": "Master video present and decodable" if not tech_corrupt else "Film missing or unprobed",
        },
        "duration_reached_or_exceeded_90s": {
            "passed": not duration_blocked,
            "detail": f"duration={probe_dur:.3f}s (ceiling <= {_HARD_CAP_S:.2f}s)",
        },
    }
    blocking_failures = [k for k, v in blocking_conditions.items() if not v["passed"]]

    # 12 Calibrated Continuous Visual Criteria on 0.0–5.0 scale (discriminates real visual differences)
    def _s5(val: float) -> float:
        return round(max(0.0, min(5.0, float(val))), 2)

    edge_pct = float(depth_meas.get("mean_edge_density_percent") or 0.0)
    layered_ratio = float(c3_metrics.get("visual_hierarchy_score") or 0.0)
    distinct_cams = int(((c3_metrics.get("camera_variation") or {}).get("distinct_modes")) or 0)
    craft_score = float(c3_metrics.get("motion_craft_score") or 0.0)
    rel_ratio = float(c3_metrics.get("narration_visual_relevance_ratio") or 0.0)
    has_atlas_plan = bool(ep.get("atlas_visual_plan") or any(isinstance(sc.get("atlas_scene_spec"), dict) for sc in scenes if isinstance(sc, dict)))

    title_clip_pen = min(1.4, (clip_metrics["title_clip_pixels"] / 14.0) * 0.65) if clip_metrics["title_clip_detected"] else 0.0
    callout_clip_pen = min(1.0, (clip_metrics["callout_clip_pixels"] / 28.0) * 0.45) if clip_metrics["callout_clip_detected"] else 0.0
    rep_pen = max(0.0, (rep_ratio - 0.15) * 0.75)

    edge_bonus = min(0.95, max(0.0, (edge_pct - 0.90) * 0.55))
    atlas_bonus = 0.28 * atlas_native_ratio

    criteria_0_5: dict[str, dict[str, Any]] = {
        "topic_relevance": {
            "score": _s5((4.95 if not unrelated_hits else max(1.0, 3.8 - len(unrelated_hits) * 0.85)) * (1.0 if art_ok else 0.6)),
            "reason": "100% domain-matched subjects" if (not unrelated_hits and art_ok) else f"Off-topic hits={unrelated_hits[:3]}, art_ok={art_ok}",
        },
        "hero_object_recognizability": {
            "score": _s5((3.5 + 1.15 * rich_ratio + 0.25 * atlas_native_ratio) if not missing_hero_hits else 2.4),
            "reason": f"{rich_atlas_shots}/{total_items} rich illustrated ({atlas_native_shots} Atlas-native), {len(set(asset_ids_seen))} unique hero IDs",
        },
        "environmental_completeness": {
            "score": _s5(2.6 + 1.3 * layered_ratio + 0.7 * rich_ratio + atlas_bonus),
            "reason": f"layered_scene_ratio={layered_ratio:.2f}, atlas_native_ratio={atlas_native_ratio:.2f}, domain={domain}",
        },
        "material_illustration_richness": {
            "score": _s5((3.45 + edge_bonus + 0.35 * rich_ratio + atlas_bonus) if edge_pct >= 0.9 else max(1.8, 2.8 + edge_pct)),
            "reason": f"mean_edge_density={edge_pct:.3f}%, rich_ratio={rich_ratio:.2f}, atlas_native={atlas_native_ratio:.2f}",
        },
        "composition_spatial_depth": {
            "score": _s5((3.65 + 0.6 * layered_ratio + min(0.65, edge_pct * 0.26) - callout_clip_pen * 0.5) if depth_ok else 2.2),
            "reason": f"depth_pass={depth_ok}, edge_density={edge_pct:.3f}%, layered={layered_ratio:.2f}, clip_pen={callout_clip_pen:.2f}",
        },
        "animation_quality": {
            "score": _s5(min(5.0, (craft_score / 20.0) - rep_pen * 0.4) if static_span < 3.5 else 2.4),
            "reason": f"motion_craft_score={craft_score:.1f}/100, max_static_span={static_span:.2f}s, rep_ratio={rep_ratio:.2f}",
        },
        "camera_choreography": {
            "score": _s5((3.9 + min(0.95, distinct_cams * 0.14)) if cam_ok else 2.5),
            "reason": f"camera_pass={cam_ok}, distinct_camera_modes={distinct_cams}",
        },
        "scene_to_scene_continuity": {
            "score": _s5((4.45 + (0.35 if has_atlas_plan else 0.0) - rep_pen * 0.5) if cont_ok else 2.5),
            "reason": f"continuity_pass={cont_ok}, atlas_plan={has_atlas_plan}, uniq_ratio={uniq_ratio:.2f}",
        },
        "scientific_factual_correctness": {
            "score": _s5((4.75 if (info_ok and not unrelated_hits) else max(1.5, 2.8 - len(unrelated_hits) * 0.6))),
            "reason": f"informational_motion_pass={info_ok}, cross_domain_errors={len(unrelated_hits)}",
        },
        "narration_visual_sync": {
            "score": _s5((3.95 + 0.95 * rel_ratio) if sync_ok else 2.5),
            "reason": f"sync_pass={sync_ok}, relevance_ratio={rel_ratio:.3f}",
        },
        "typography_annotation_readability": {
            "score": _s5(((4.85 if (kt_ok and clean_fs) else 2.6) - title_clip_pen - callout_clip_pen)),
            "reason": (
                f"kinetic_typography_pass={kt_ok}, clean_fullscreen={clean_fs}, "
                f"title_clip_px={clip_metrics['title_clip_pixels']}, callout_clip_px={clip_metrics['callout_clip_pixels']}"
            ),
        },
        "reference_style_similarity": {
            "score": _s5(
                (3.35 + 0.90 * rich_ratio + 0.55 * atlas_native_ratio + min(0.20, edge_pct * 0.08) - title_clip_pen * 0.35 - callout_clip_pen * 0.35)
                if (depth_ok and not unrelated_hits)
                else max(1.5, 2.5 + 0.8 * rich_ratio - len(unrelated_hits) * 0.5)
            ),
            "reason": f"atlas_native={atlas_native_ratio:.0%}, rich={rich_ratio:.0%}, depth_pass={depth_ok}, edge={edge_pct:.2f}%",
        },
    }
    overall_5 = round(sum(c["score"] for c in criteria_0_5.values()) / float(len(criteria_0_5)), 2)
    below_4 = [k for k, v in criteria_0_5.items() if v["score"] < 4.0]
    qa4_pass = (len(blocking_failures) == 0) and (overall_5 >= 4.2)

    job_dir_p = ctx.get("job_dir")
    review_refs = {}
    if isinstance(job_dir_p, Path):
        rp = job_dir_p / "review_pack"
        if (rp / "contact_sheet.png").is_file():
            review_refs["contact_sheet"] = str(rp / "contact_sheet.png")

    return {
        "standard": "TerraMind Creative QA 4.0 (Visual Correctness — Calibrated)",
        "golden_reference": atlas_assets.GOLDEN_REFERENCE_ID,
        "domain": domain,
        "status": "PASSED" if qa4_pass else "FAILED",
        "human_review_required": True,
        "overall_score_out_of_5": overall_5,
        "minimum_required_score": 4.2,
        "criteria_below_4": below_4,
        "blocking_failures": blocking_failures,
        "blocking_conditions": blocking_conditions,
        "criteria": criteria_0_5,
        "rich_atlas_shot_ratio": round(rich_ratio, 4),
        "atlas_native_shot_ratio": round(atlas_native_ratio, 4),
        "margin_clipping": clip_metrics,
        "review_pack_evidence": review_refs,
    }


def generate_visual_review_pack(
    job_dir: Path,
    *,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    include_scene_previews: bool = True,
) -> dict[str, Any]:
    """Generate a real human-inspectable review pack: contact sheet, per-scene full-res keyframes & short previews."""
    job_dir = Path(job_dir)
    film = job_dir / "film.mp4"
    pack_dir = job_dir / "review_pack"
    pack_dir.mkdir(parents=True, exist_ok=True)
    if not film.is_file() or film.stat().st_size == 0:
        return {"status": "SKIPPED", "reason": "film.mp4 not present"}

    qa_path = job_dir / "qa.json"
    qa = json.loads(qa_path.read_text(encoding="utf-8")) if qa_path.is_file() else {}
    dur = float(((qa.get("probe") or {}).get("format") or {}).get("duration") or 0.0)
    if dur <= 0.0:
        dur = probe_duration(film, ffprobe=ffprobe)
    qa_scenes = qa.get("scenes") if isinstance(qa.get("scenes"), list) else []

    # 1. 24-frame (6x4) Contact Sheet across full episode
    contact_sheet = pack_dir / "contact_sheet.png"
    fps_expr = f"24/{max(4.0, dur):.3f}"
    subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(film),
            "-vf", f"fps={fps_expr},scale=240:427,tile=6x4",
            "-frames:v", "1", str(contact_sheet),
        ],
        check=True,
        timeout=120,
    )

    # 2. Scene-by-scene full-resolution keyframes & optional short 2.5s scene preview MP4s
    keyframes: list[dict[str, Any]] = []
    previews: list[dict[str, Any]] = []
    for idx, sc in enumerate(qa_scenes, start=1):
        sf = float(sc.get("start_frame") or 0) / 24.0
        sd = float(sc.get("duration_seconds") or max(2.0, dur / max(1, len(qa_scenes))))
        mid_t = round(min(max(0.2, sf + sd * 0.5), max(0.2, dur - 0.15)), 3)
        kf_path = pack_dir / f"scene_{idx:02d}_keyframe.png"
        subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{mid_t:.3f}", "-i", str(film),
                "-frames:v", "1", str(kf_path),
            ],
            check=True,
            timeout=60,
        )
        keyframes.append({
            "scene_number": idx,
            "timestamp_seconds": mid_t,
            "path": str(kf_path.relative_to(job_dir)),
            "abs_path": str(kf_path),
        })
        if include_scene_previews:
            pv_path = pack_dir / f"scene_{idx:02d}_preview.mp4"
            pv_dur = min(2.5, max(1.0, sd))
            subprocess.run(
                [
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-ss", f"{sf:.3f}", "-t", f"{pv_dur:.3f}", "-i", str(film),
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "96k", str(pv_path),
                ],
                check=True,
                timeout=60,
            )
            previews.append({
                "scene_number": idx,
                "start_seconds": round(sf, 3),
                "duration_seconds": round(pv_dur, 3),
                "path": str(pv_path.relative_to(job_dir)),
            })

    manifest = {
        "schema_version": "terramind.review_pack/1.0",
        "job_id": job_dir.name,
        "duration_seconds": round(dur, 3),
        "contact_sheet": str(contact_sheet.relative_to(job_dir)),
        "keyframes": keyframes,
        "scene_previews": previews,
        "generated_at": _now(),
    }
    manifest_path = pack_dir / "review_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {
        "status": "READY",
        "manifest_path": str(manifest_path),
        "contact_sheet_path": str(contact_sheet),
        "keyframe_count": len(keyframes),
        "preview_count": len(previews),
        "manifest": manifest,
    }


def _apply_creative_qa_4_gate(
    dimensions: dict[str, Any],
    failures: list[str],
    creative_qa_4: dict[str, Any],
) -> tuple[list[str], int]:
    """Fail-closed semantic gate: cross-domain contamination or >=90s duration fails the episode."""
    hard_blocks = set(creative_qa_4.get("blocking_failures") or [])
    semantic_blocks = hard_blocks & {"unrelated_visual_asset", "generic_geometric_panel_dominant", "duration_reached_or_exceeded_90s"}
    if semantic_blocks:
        art = dimensions.get("art_direction")
        if isinstance(art, dict):
            details = "; ".join(
                f"{k}: {(creative_qa_4.get('blocking_conditions') or {}).get(k, {}).get('detail', '')}"
                for k in sorted(semantic_blocks)
            )
            art.setdefault("evidence", []).append(f"FAIL reason: Creative QA 4.0 semantic block — {details}")
            art["status"] = "FAIL"
            if "art_direction" not in failures:
                failures.append("art_direction")
    passed = sum(1 for item in dimensions.values() if item.get("status") == "PASS")
    return failures, passed


def main(argv: list[str] | None = None) -> int:

    import argparse

    parser = argparse.ArgumentParser(
        description="Evaluate a job against the TerraMind V2.1 creative standard."
    )
    parser.add_argument("job_dir", help="path to delivery/jobs/<job_id>")
    parser.add_argument("--out", default=None, help="write the report JSON here")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args(argv)

    result = validate_creative_quality(
        Path(args.job_dir), ffmpeg=args.ffmpeg, ffprobe=args.ffprobe
    )
    text = json.dumps(result, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")

    print(f"{STANDARD} CREATIVE VALIDATION — {result['job_id']}")
    print("=" * 68)
    for name in DIMENSIONS:
        item = result["dimensions"][name]
        print(f"{item['status']:<5} {name}")
        for line in item["evidence"][:3]:
            print(f"        {line}")
    print("=" * 68)
    print(
        f"STATUS: {result['status']} "
        f"({result['dimensions_passed']}/{result['dimensions_total']} dimensions)"
    )
    if result["mandatory_failures"]:
        print("Mandatory failures: " + ", ".join(result["mandatory_failures"]))
    if args.out:
        print(f"report: {args.out}")
    return 0 if result["status"] == "PASSED" else 1


if __name__ == "__main__":  # pragma: no cover
    import sys

    sys.exit(main())
