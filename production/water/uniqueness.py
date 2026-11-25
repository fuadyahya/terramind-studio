"""TerraMind Water 4.0 Evolution — Visual Uniqueness Engine & Multi-Signal Similarity Audit.

Enforces **zero repeated visual compositions within an episode** (including non-adjacent shots
separated by many scenes) while explicitly permitting and encouraging reusable assets
(characters, outfits, props, environments, scientific objects, textures).

Combines four independent signals:
  1. Renderer & template identity check (exact renderer or archetype+layout collision).
  2. Structural composition metadata similarity (staging, framing, camera angle, environment,
     foreground/background arrangement, visual metaphor, action — ignoring pure asset ID reuse).
  3. Perceptual image hashing (64-bit dHash + 64-bit aHash) over rendered/decoded frames.
  4. Spatial 8x8 luminance & quadrant edge-density structural correlation over visual canvas.

When collisions are detected, automatically redesigns & regenerates the weaker colliding shot
and re-runs the full pairwise audit (up to `max_passes`), flagging any unresolved edge cases
for human review rather than lowering thresholds.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Callable

from PIL import Image

from production.water import ai_illustration, asset_library as assets_lib

# Visual canvas excluding top wordmark & bottom subtitle zone (720x1280 master)
VISUAL_CANVAS_BOX = (24, 96, 696, 1020)

# Calibrated thresholds — never lowered to force a pass
META_COLLISION_THRESHOLD = 0.72
PIXEL_COMBINED_COLLISION_THRESHOLD = 0.86
PHASH_HIGH_THRESHOLD = 0.88
STRUCT_HIGH_THRESHOLD = 0.90


# ---------------------------------------------------------------------------
# Lightweight Perceptual Hash (dHash + aHash) & Spatial Structure Signals
# ---------------------------------------------------------------------------

def _crop_visual_canvas(im: Image.Image) -> Image.Image:
    w, h = im.size
    if w >= 720 and h >= 1280:
        return im.crop(VISUAL_CANVAS_BOX).convert("L")
    return im.convert("L")


def compute_dhash(im: Image.Image) -> int:
    """64-bit difference hash (horizontal gradient across 9x8 grayscale thumbnail)."""
    gray = _crop_visual_canvas(im).resize((9, 8), Image.Resampling.BILINEAR)
    px = list(gray.tobytes())
    bits = 0
    for y in range(8):
        row = y * 9
        for x in range(8):
            bits = (bits << 1) | (1 if px[row + x] < px[row + x + 1] else 0)
    return bits


def compute_ahash(im: Image.Image) -> int:
    """64-bit average hash (8x8 mean-thresholded luminance signature)."""
    gray = _crop_visual_canvas(im).resize((8, 8), Image.Resampling.BILINEAR)
    px = list(gray.tobytes())
    mean_v = sum(px) / max(1, len(px))
    bits = 0
    for v in px:
        bits = (bits << 1) | (1 if v >= mean_v else 0)
    return bits


def hamming_similarity_64(h1: int, h2: int) -> float:
    """Normalized similarity in [0.0, 1.0] between two 64-bit hashes."""
    dist = bin((h1 ^ h2) & ((1 << 64) - 1)).count("1")
    return round(1.0 - (dist / 64.0), 4)


def compute_spatial_signature(im: Image.Image) -> tuple[list[float], list[float]]:
    """Compute 8x8 normalized luminance vector + 4-quadrant edge-density vector."""
    gray = _crop_visual_canvas(im).resize((32, 32), Image.Resampling.BILINEAR)
    px = list(gray.tobytes())

    # 8x8 spatial block averages (4x4 pixels per block -> 64 spatial brightness values)
    blocks: list[float] = []
    for by in range(8):
        for bx in range(8):
            tot = 0
            for dy in range(4):
                row = (by * 4 + dy) * 32
                for dx in range(4):
                    tot += px[row + bx * 4 + dx]
            blocks.append(tot / 16.0)

    # 4-quadrant gradient energy (captures foreground/midground structural balance)
    quads: list[float] = []
    for qy in (0, 16):
        for qx in (0, 16):
            g_tot = 0
            cnt = 0
            for y in range(qy, qy + 15):
                row = y * 32
                for x in range(qx, qx + 15):
                    g_tot += abs(px[row + x] - px[row + x + 1])
                    g_tot += abs(px[row + x] - px[row + x + 32])
                    cnt += 2
            quads.append(g_tot / max(1, cnt))
    return blocks, quads


def _pearson_corr(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    if n < 2:
        return 0.0
    ma = sum(a[:n]) / n
    mb = sum(b[:n]) / n
    num = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    da = math.sqrt(sum((a[i] - ma) ** 2 for i in range(n)))
    db = math.sqrt(sum((b[i] - mb) ** 2 for i in range(n)))
    if da < 1e-6 and db < 1e-6:
        return 1.0
    if da < 1e-6 or db < 1e-6:
        return 0.0
    return max(0.0, min(1.0, (num / (da * db) + 1.0) * 0.5 if num < 0 else num / (da * db)))


def _cosine_sim(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    if n == 0:
        return 0.0
    dot = sum(a[i] * b[i] for i in range(n))
    na = math.sqrt(sum(a[i] * a[i] for i in range(n)))
    nb = math.sqrt(sum(b[i] * b[i] for i in range(n)))
    if na < 1e-6 and nb < 1e-6:
        return 1.0
    if na < 1e-6 or nb < 1e-6:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def compute_image_features(im: Image.Image) -> dict[str, Any]:
    blocks, quads = compute_spatial_signature(im)
    return {
        "dhash": compute_dhash(im),
        "ahash": compute_ahash(im),
        "blocks": blocks,
        "quads": quads,
    }


def compare_image_features(f1: dict[str, Any], f2: dict[str, Any]) -> tuple[float, float]:
    """Return `(phash_similarity, structural_correlation)` in [0.0, 1.0]."""
    d_sim = hamming_similarity_64(f1["dhash"], f2["dhash"])
    a_sim = hamming_similarity_64(f1["ahash"], f2["ahash"])
    phash_sim = round(0.65 * d_sim + 0.35 * a_sim, 4)
    block_corr = _pearson_corr(f1["blocks"], f2["blocks"])
    quad_sim = _cosine_sim(f1["quads"], f2["quads"])
    struct_sim = round(0.75 * block_corr + 0.25 * quad_sim, 4)
    return phash_sim, struct_sim


# ---------------------------------------------------------------------------
# Composition Feature Representation & Metadata Similarity
# ---------------------------------------------------------------------------

def composition_features(shot: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized composition-structure features (distinct from reused asset IDs)."""
    cam = shot.get("camera") if isinstance(shot.get("camera"), dict) else {}
    char = shot.get("character") if isinstance(shot.get("character"), dict) else {}
    renderer = str(shot.get("shot_renderer") or "")
    archetype = str(shot.get("archetype") or renderer)
    env = str(shot.get("environment") or "")
    framing = str(cam.get("framing") or shot.get("framing") or "")
    angle = str(shot.get("camera_angle") or cam.get("angle") or framing)
    cam_mode = str(cam.get("mode") or "")
    staging = str(shot.get("character_staging") or ("present_default" if char else "none_subject_focus"))
    action = str(char.get("action") or shot.get("object_animation") or "")
    subject = str(shot.get("main_subject") or "").lower().strip()
    focal = str(shot.get("focal_object") or "")
    fg = sorted(str(x) for x in (shot.get("foreground_elements") or []))
    bg = sorted(str(x) for x in (shot.get("background_elements") or []))
    layout = str(shot.get("layout") or archetype)
    return {
        "renderer": renderer,
        "archetype": archetype,
        "layout": layout,
        "environment": env,
        "framing": framing,
        "camera_angle": angle,
        "camera_mode": cam_mode,
        "character_staging": staging,
        "action": action,
        "main_subject": subject,
        "focal_object": focal,
        "foreground_elements": fg,
        "background_elements": bg,
    }


def compute_composition_fingerprint(shot: dict[str, Any]) -> str:
    """Deterministic SHA-256 composition fingerprint (excludes shot_id & zoom tweaks)."""
    feat = composition_features(shot)
    # Exclude camera_mode/zoom so changing only zoom cannot fake uniqueness!
    core = {
        "renderer": feat["renderer"],
        "archetype": feat["archetype"],
        "layout": feat["layout"],
        "environment": feat["environment"],
        "framing": feat["framing"],
        "camera_angle": feat["camera_angle"],
        "character_staging": feat["character_staging"],
        "action": feat["action"],
        "main_subject": feat["main_subject"],
        "focal_object": feat["focal_object"],
        "foreground_elements": feat["foreground_elements"],
        "background_elements": feat["background_elements"],
    }
    raw = json.dumps(core, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 0.0
    return len(sa & sb) / max(1, len(sa | sb))


def _token_sim(s1: str, s2: str) -> float:
    t1 = {w for w in "".join(c if c.isalnum() else " " for c in s1.lower()).split() if len(w) >= 3}
    t2 = {w for w in "".join(c if c.isalnum() else " " for c in s2.lower()).split() if len(w) >= 3}
    if not t1 or not t2:
        return 0.0
    return len(t1 & t2) / max(1, len(t1 | t2))


def compare_composition_metadata(shot_a: dict[str, Any], shot_b: dict[str, Any]) -> tuple[float, list[str]]:
    """Compare two shots structurally while explicitly allowing legitimate character/prop reuse."""
    fa = composition_features(shot_a)
    fb = composition_features(shot_b)
    reasons: list[str] = []

    # 1. Exact handcrafted renderer collision (e.g., eq_global_plates_map used twice in same episode!)
    ra, rb = fa["renderer"], fb["renderer"]
    is_composed_a = ra.startswith("composed:")
    is_composed_b = rb.startswith("composed:")
    if ra and ra == rb and not is_composed_a:
        reasons.append(f"shared_renderer:{ra}")
        return 0.96, reasons

    # 2. Exact archetype + layout + environment collision on composed scenes
    same_arch = bool(fa["archetype"] and fa["archetype"] == fb["archetype"])
    same_env = bool(fa["environment"] and fa["environment"] == fb["environment"])
    same_angle = bool(fa["camera_angle"] and fa["camera_angle"] == fb["camera_angle"])
    same_framing = bool(fa["framing"] and fa["framing"] == fb["framing"])
    same_staging = bool(fa["character_staging"] and fa["character_staging"] == fb["character_staging"])
    same_action = bool(fa["action"] and fa["action"] == fb["action"])
    same_focal = bool(fa["focal_object"] and fa["focal_object"] == fb["focal_object"])
    subj_sim = _token_sim(fa["main_subject"], fb["main_subject"])
    fg_sim = _jaccard(fa["foreground_elements"], fb["foreground_elements"])
    bg_sim = _jaccard(fa["background_elements"], fb["background_elements"])

    # Weighted structural composition similarity (intentionally does NOT penalize shared character.id alone!)
    score = (
        (0.28 if same_arch else 0.0)
        + (0.16 if same_env else 0.0)
        + (0.12 if same_angle else 0.0)
        + (0.08 if same_framing else 0.0)
        + (0.10 if same_staging else 0.0)
        + (0.06 if same_action else 0.0)
        + (0.08 if same_focal else 0.0)
        + 0.06 * subj_sim
        + 0.03 * fg_sim
        + 0.03 * bg_sim
    )

    if same_arch and same_env and (same_angle or same_focal):
        score = max(score, 0.82)
        reasons.append(f"same_archetype_and_environment:{fa['archetype']}+{fa['environment']}")
    elif same_arch and same_framing and same_staging and (same_focal or subj_sim >= 0.5):
        score = max(score, 0.78)
        reasons.append(f"same_archetype_and_staging:{fa['archetype']}")
    elif score >= META_COLLISION_THRESHOLD:
        reasons.append("high_composition_metadata_similarity")

    return round(min(1.0, score), 4), reasons


# ---------------------------------------------------------------------------
# Full-Episode Pairwise Visual Similarity Audit
# ---------------------------------------------------------------------------

def audit_episode_uniqueness(
    shots: list[dict[str, Any]],
    frame_images: dict[str, Image.Image] | list[Image.Image] | None = None,
) -> dict[str, Any]:
    """Run an all-pairs within-episode Visual Similarity Audit across metadata + rendered frames."""
    total = len(shots)
    if total == 0:
        return {
            "standard": "TerraMind Visual Uniqueness Audit 1.0",
            "audit_status": "FAILED",
            "evaluated_with_frames": False,
            "total_shots": 0,
            "unique_compositions": 0,
            "within_episode_composition_uniqueness": 0.0,
            "scene_repetition_count": 0,
            "flagged_pairs": [],
            "duplicate_shot_ids": [],
            "human_review_exceptions": [],
            "legitimate_asset_reuses": {},
            "metrics": {},
        }

    # Resolve optional frame image map keyed by shot_id
    img_by_id: dict[str, Image.Image] = {}
    if isinstance(frame_images, dict):
        img_by_id = frame_images
    elif isinstance(frame_images, list):
        for sh, im in zip(shots, frame_images):
            if im is not None:
                img_by_id[str(sh.get("shot_id") or "")] = im

    img_feats = {sid: compute_image_features(im) for sid, im in img_by_id.items()}
    evaluated_with_frames = len(img_feats) >= max(2, total // 2)

    flagged_pairs: list[dict[str, Any]] = []
    duplicate_shot_ids: set[str] = set()
    fps: list[str] = []
    for sh in shots:
        fp = compute_composition_fingerprint(sh)
        sh["composition_fingerprint"] = fp
        fps.append(fp)

    for i in range(total):
        sid_a = str(shots[i].get("shot_id") or f"S{i + 1:02d}")
        for j in range(i + 1, total):
            sid_b = str(shots[j].get("shot_id") or f"S{j + 1:02d}")
            meta_sim, reasons = compare_composition_metadata(shots[i], shots[j])
            if fps[i] == fps[j] and "identical_composition_fingerprint" not in reasons:
                reasons.append("identical_composition_fingerprint")
                meta_sim = max(meta_sim, 0.95)

            phash_sim = None
            struct_sim = None
            pixel_collision = False
            if sid_a in img_feats and sid_b in img_feats:
                phash_sim, struct_sim = compare_image_features(img_feats[sid_a], img_feats[sid_b])
                pixel_combined = round(0.55 * phash_sim + 0.45 * struct_sim, 4)
                # Catch visually identical scenes even if metadata strings were renamed!
                if (phash_sim >= PHASH_HIGH_THRESHOLD and struct_sim >= STRUCT_HIGH_THRESHOLD) or pixel_combined >= 0.92:
                    pixel_collision = True
                    reasons.append(f"pixel_structural_duplicate(phash={phash_sim:.2f},struct={struct_sim:.2f})")
                elif pixel_combined >= PIXEL_COMBINED_COLLISION_THRESHOLD and meta_sim >= 0.55:
                    pixel_collision = True
                    reasons.append(f"hybrid_metadata_and_pixel_duplicate(meta={meta_sim:.2f},px={pixel_combined:.2f})")

            is_collision = (meta_sim >= META_COLLISION_THRESHOLD) or pixel_collision
            if is_collision:
                duplicate_shot_ids.add(sid_b)
                combined = round(
                    max(meta_sim, (0.55 * phash_sim + 0.45 * struct_sim) if (phash_sim is not None and struct_sim is not None) else 0.0),
                    4,
                )
                flagged_pairs.append({
                    "shot_a": sid_a,
                    "shot_b": sid_b,
                    "index_a": i,
                    "index_b": j,
                    "separation": j - i,
                    "metadata_similarity": meta_sim,
                    "phash_similarity": phash_sim,
                    "structural_correlation": struct_sim,
                    "combined_similarity": combined,
                    "reasons": reasons,
                })

    unique_count = max(0, total - len(duplicate_shot_ids))
    uniqueness_ratio = round(unique_count / max(1, total), 4)

    # Diversity metrics
    renderers = [str(sh.get("shot_renderer") or "") for sh in shots]
    archetypes = [str(sh.get("archetype") or sh.get("shot_renderer") or "") for sh in shots]
    cam_angles = [str(sh.get("camera_angle") or (sh.get("camera") or {}).get("framing") or "") for sh in shots]
    cam_modes = [str((sh.get("camera") or {}).get("mode") or "") for sh in shots]
    subjects = [str(sh.get("main_subject") or "").lower().strip() for sh in shots]
    stagings = [str(sh.get("character_staging") or "none") for sh in shots]
    relevant = sum(1 for sh in shots if not sh.get("is_generic_fallback"))

    # Explicitly track legitimate asset reuses (characters & scientific objects shared across unique shots)
    char_uses: dict[str, int] = {}
    obj_uses: dict[str, int] = {}
    for sh in shots:
        c = sh.get("character")
        if isinstance(c, dict) and c.get("id"):
            cid = str(c["id"])
            char_uses[cid] = char_uses.get(cid, 0) + 1
        fo = sh.get("focal_object")
        if fo:
            obj_uses[str(fo)] = obj_uses.get(str(fo), 0) + 1

    status = "PASSED" if len(flagged_pairs) == 0 else "NEEDS_HUMAN_REVIEW"
    return {
        "standard": "TerraMind Visual Uniqueness Audit 1.0",
        "audit_status": status,
        "requires_human_review": bool(flagged_pairs),
        "evaluated_with_frames": evaluated_with_frames,
        "frames_evaluated": len(img_feats),
        "total_shots": total,
        "unique_compositions": unique_count,
        "within_episode_composition_uniqueness": uniqueness_ratio,
        "scene_repetition_count": len(duplicate_shot_ids),
        "flagged_pairs": flagged_pairs,
        "duplicate_shot_ids": sorted(duplicate_shot_ids),
        "human_review_exceptions": [
            {
                "shot_a": p["shot_a"],
                "shot_b": p["shot_b"],
                "reasons": p["reasons"],
                "requires_human_approval": True,
            }
            for p in flagged_pairs
        ],
        "legitimate_asset_reuses": {
            "characters": {k: v for k, v in sorted(char_uses.items()) if v > 1},
            "scientific_objects": {k: v for k, v in sorted(obj_uses.items()) if v > 1},
        },
        "metrics": {
            "within_episode_composition_uniqueness": uniqueness_ratio,
            "visual_diversity": round(len(set(fps)) / max(1, total), 4),
            "renderer_diversity": round(len(set(renderers)) / max(1, total), 4),
            "archetype_diversity": round(len(set(archetypes)) / max(1, total), 4),
            "camera_diversity": round(len(set(f"{a}:{m}" for a, m in zip(cam_angles, cam_modes))) / max(1, total), 4),
            "subject_diversity": round(len(set(subjects)) / max(1, total), 4),
            "character_staging_diversity": round(len(set(stagings)) / max(1, len(assets_lib.CHARACTER_STAGINGS)), 4),
            "narrative_visual_relevance": round(relevant / max(1, total), 4),
            "scene_repetition_count": len(duplicate_shot_ids),
            "distinct_renderers": len(set(renderers)),
            "distinct_archetypes": len(set(archetypes)),
            "distinct_camera_angles": len(set(cam_angles)),
        },
    }


# ---------------------------------------------------------------------------
# Automatic Shot Redesign & Regeneration Loop
# ---------------------------------------------------------------------------

def _redesign_colliding_shot(
    shot: dict[str, Any],
    topic: str,
    used_archetypes: set[str],
    used_env_angle_pairs: set[tuple[str, str]],
    used_objects: dict[str, int],
    attempt_seed: int,
) -> dict[str, Any]:
    """Redesign one colliding shot into a genuinely distinct composition without cross-domain drift."""
    old_fp = compute_composition_fingerprint(shot)
    r_cur = str(shot.get("shot_renderer") or "")
    base_r, _, _ = r_cur.partition(":")
    # Keep ALL rich Illustrated Atlas & domain illustrated arcs strictly inside their
    # domain-authentic illustrations, varying base beat & cinematic camera framing cleanly
    # instead of ever overwriting them with generic dark geometric cards!
    if base_r.startswith(("bolt_", "wc_", "sat_", "offshore_", "res_", "eq_", "rome_", "semi_", "atlas_universal")):
        stage_pool = ("open", "mid", "detail", "focus", "payoff", "close", "left", "right")
        cam_modes = ("push_in", "pan_right", "zoom_detail", "pan_left", "pull_back", "tilt_down", "track_focus", "cutaway_reveal")
        cam_angles = ("wide_eye_level", "macro_closeup", "side_cross_section", "top_down_aerial", "low_angle_hero", "high_angle_overview")
        sn = int(shot.get("parent_scene_number") or 1)
        gn = int(shot.get("global_shot_number") or 1)
        chosen_base = base_r
        if base_r.startswith("sat_0"):
            sat_beats = (
                "sat_01_cosmic_dance", "sat_02_swing_physics", "sat_03_orbital_velocity",
                "sat_04_angular_momentum", "sat_05_vacuum_altitude", "sat_06_orbital_synthesis",
                "sat_07_solar_hardware", "sat_08_gravity_curvature",
            )
            cur_i = sat_beats.index(base_r) if base_r in sat_beats else 0
            chosen_base = sat_beats[(cur_i + attempt_seed) % len(sat_beats)]
        new_stage = stage_pool[(gn + attempt_seed) % len(stage_pool)]
        new_cam = cam_modes[(gn + attempt_seed) % len(cam_modes)]
        new_angle = cam_angles[(gn + attempt_seed) % len(cam_angles)]
        new_rname = f"{chosen_base}:s{sn}_{new_stage}_v{attempt_seed}"
        shot["shot_renderer"] = new_rname
        shot["archetype"] = new_rname
        shot["layout"] = new_rname
        shot["camera_angle"] = new_angle
        cam = dict(shot.get("camera") or {})
        cam["mode"] = new_cam
        cam["angle"] = new_angle
        cam["zoom_start"] = round(1.02 + 0.05 * ((gn + attempt_seed) % 4), 3)
        cam["zoom_end"] = round(1.14 + 0.05 * (((gn + attempt_seed + 1) % 4)), 3)
        cam["pan_x_start"] = round(-0.06 + 0.04 * ((gn + attempt_seed) % 4), 3)
        cam["pan_x_end"] = round(0.06 - 0.04 * ((gn + attempt_seed) % 4), 3)
        shot["camera"] = cam
        shot["shot_variant"] = int(shot.get("shot_variant") or 0) + attempt_seed
        shot["composition_fingerprint"] = compute_composition_fingerprint(shot)
        shot["redesigned_from_fingerprint"] = old_fp
        return shot

    narration = str(shot.get("narration_segment") or "")
    bp = ai_illustration.synthesize_illustration_blueprint(
        narration=narration,
        topic=topic,
        shot_index=int(shot.get("global_shot_number") or 1) + attempt_seed * 7,
        used_archetypes=used_archetypes,
        used_env_angle_pairs=used_env_angle_pairs,
        used_objects=used_objects,
        allow_ollama=False,
    )
    arch_id = bp["archetype"]
    env_id = bp["environment"]
    focal_obj = bp["focal_object"]
    sec_obj = bp["secondary_object"]
    cam_angle = bp["camera_angle"]
    cam_mode = bp["camera_mode"]
    staging = bp["character_staging"]
    lighting = bp["lighting_preset"]

    prim_c, sec_c = assets_lib.select_domain_characters(topic)
    char_spec = None
    if staging != "none_subject_focus":
        cid = prim_c if (attempt_seed % 2 == 0) else sec_c
        from production.water.cinematic_2d import CHARACTER_BIBLE
        c_meta = CHARACTER_BIBLE.get(cid, CHARACTER_BIBLE["terra_guide"])
        actions = ("explaining", "pointing_diagram", "inspecting", "walking", "looking_up", "holding_phone")
        act = actions[(int(shot.get("global_shot_number") or 1) + attempt_seed) % len(actions)]
        char_spec = {
            "id": cid,
            "name": c_meta["name"],
            "role": c_meta["role"],
            "action": act,
            "expression": "focused" if act in ("inspecting", "pointing_diagram") else "curious",
            "prop": "smartphone" if act == "holding_phone" else "clipboard",
        }

    cam_params = {
        "push_in":     (1.00, 1.15,  0.00,  0.00,  0.00, -0.01),
        "pull_out":    (1.18, 1.00,  0.00,  0.00,  0.00,  0.01),
        "pull_back":   (1.18, 1.00,  0.00,  0.00,  0.00,  0.01),
        "pan_right":   (1.08, 1.12, -0.05,  0.05,  0.00,  0.00),
        "pan_left":    (1.08, 1.12,  0.05, -0.05,  0.00,  0.00),
        "tilt_down":   (1.06, 1.12,  0.00,  0.00, -0.04,  0.05),
        "zoom_detail": (1.02, 1.20,  0.01, -0.01,  0.00,  0.00),
        "track_focus": (1.05, 1.15, -0.03,  0.04, -0.01,  0.01),
    }.get(cam_mode, (1.00, 1.14, 0.0, 0.0, 0.0, 0.0))

    obj_label = assets_lib.SCIENTIFIC_OBJECTS[focal_obj]["label"]
    env_label = assets_lib.ENVIRONMENT_ASSETS[env_id]["label"]

    shot["shot_renderer"] = f"composed:{arch_id}:{focal_obj}:s{int(shot.get('global_shot_number') or 0)}"
    shot["generation_method"] = bp["generation_method"]
    shot["archetype"] = arch_id
    shot["layout"] = bp["layout"]
    shot["environment"] = env_id
    shot["focal_object"] = focal_obj
    shot["secondary_object"] = sec_obj
    shot["lighting_preset"] = lighting
    shot["camera_angle"] = cam_angle
    shot["character_staging"] = staging
    shot["character"] = char_spec
    shot["visual_tag"] = bp["visual_tag"]
    shot["main_subject"] = f"{obj_label.lower()} ({arch_id.replace('_', ' ')})"
    shot["visual_concept"] = f"{obj_label} staged in {env_label} via {arch_id.replace('_', ' ')} ({cam_angle})"
    shot["foreground_elements"] = [f"obj:{focal_obj}", *([f"char:{char_spec['id']}"] if char_spec else [])]
    shot["background_elements"] = [f"env:{env_id}", f"lighting:{lighting}"]
    shot["object_animation"] = f"animate_{focal_obj}_in_{arch_id}"
    shot["camera"] = {
        "framing": bp["framing"],
        "angle": cam_angle,
        "mode": cam_mode,
        "zoom_start": cam_params[0],
        "zoom_end": cam_params[1],
        "pan_x_start": cam_params[2],
        "pan_x_end": cam_params[3],
        "pan_y_start": cam_params[4],
        "pan_y_end": cam_params[5],
    }
    shot["motion_description"] = (
        f"{cam_mode} ({cam_angle}) across {env_id} animating {obj_label}"
        + (f" with {char_spec['name']} {char_spec['action']}" if char_spec else "")
    )
    shot["required_assets"] = [
        f"env:{env_id}",
        f"obj:{focal_obj}",
        f"obj:{sec_obj}",
        *([f"char:{char_spec['id']}:{char_spec['action']}"] if char_spec else []),
    ]
    shot["is_generic_fallback"] = False
    new_fp = compute_composition_fingerprint(shot)
    shot["composition_fingerprint"] = new_fp
    shot["redesigned_from_fingerprint"] = old_fp
    return shot


def enforce_episode_uniqueness(
    episode: dict[str, Any],
    *,
    render_shot_preview: Callable[[dict[str, Any]], Image.Image] | None = None,
    max_passes: int = 3,
) -> dict[str, Any]:
    """Audit all shots in `episode`, automatically redesign colliding shots, and re-audit."""
    csb = episode.get("cinematic_storyboard")
    if not isinstance(csb, dict) or not isinstance(csb.get("shots"), list):
        return audit_episode_uniqueness([])

    shots: list[dict[str, Any]] = csb["shots"]
    topic = str(episode.get("topic") or "")
    frame_map: dict[str, Image.Image] = {}
    if render_shot_preview is not None:
        for sh in shots:
            sid = str(sh.get("shot_id") or "")
            frame_map[sid] = render_shot_preview(sh)

    regenerated_ids: list[str] = []
    passes_run = 0
    audit = audit_episode_uniqueness(shots, frame_map if frame_map else None)

    for pass_num in range(1, max_passes + 1):
        if not audit["flagged_pairs"]:
            break
        passes_run = pass_num
        used_archetypes = {str(sh.get("archetype") or sh.get("shot_renderer") or "") for sh in shots}
        used_env_angles = {
            (str(sh.get("environment") or ""), str(sh.get("camera_angle") or (sh.get("camera") or {}).get("framing") or ""))
            for sh in shots
        }
        used_objects: dict[str, int] = {}
        for sh in shots:
            fo = str(sh.get("focal_object") or "")
            if fo:
                used_objects[fo] = used_objects.get(fo, 0) + 1

        # Redesign each duplicate shot once per pass
        targets = sorted({p["index_b"] for p in audit["flagged_pairs"]})
        for idx_b in targets:
            sh = shots[idx_b]
            before_fp = compute_composition_fingerprint(sh)
            _redesign_colliding_shot(sh, topic, used_archetypes, used_env_angles, used_objects, attempt_seed=pass_num + idx_b)
            after_fp = compute_composition_fingerprint(sh)
            if after_fp != before_fp:
                used_archetypes.add(str(sh.get("archetype") or ""))
                used_env_angles.add((str(sh.get("environment") or ""), str(sh.get("camera_angle") or "")))
                fo = str(sh.get("focal_object") or "")
                if fo:
                    used_objects[fo] = used_objects.get(fo, 0) + 1
                sid = str(sh.get("shot_id") or "")
                if sid not in regenerated_ids:
                    regenerated_ids.append(sid)
                if render_shot_preview is not None:
                    frame_map[sid] = render_shot_preview(sh)

        audit = audit_episode_uniqueness(shots, frame_map if frame_map else None)

    audit["regeneration_passes"] = passes_run
    audit["regenerated_shot_ids"] = regenerated_ids
    audit["layer3_ai_capabilities"] = ai_illustration.probe_local_ai_capabilities(check_ollama=False)

    # Refresh top-level storyboard stats cleanly
    csb["total_shots"] = len(shots)
    csb["unique_shot_renderers"] = len({str(sh.get("shot_renderer") or "") for sh in shots})
    csb["distinct_shot_visuals"] = audit["unique_compositions"]
    csb["within_episode_composition_uniqueness"] = audit["within_episode_composition_uniqueness"]
    csb["repetition_ratio"] = round(1.0 - audit["within_episode_composition_uniqueness"], 4)
    csb["generic_fallback_count"] = sum(1 for sh in shots if sh.get("is_generic_fallback"))
    csb["generic_fallback_ratio"] = round(csb["generic_fallback_count"] / max(1, len(shots)), 4)
    csb["characters_used"] = sorted({sh["character"]["id"] for sh in shots if isinstance(sh.get("character"), dict) and sh["character"].get("id")})
    csb["visual_uniqueness_audit"] = audit
    episode["visual_uniqueness_audit"] = audit
    return audit
