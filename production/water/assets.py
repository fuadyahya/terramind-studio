"""Visual asset management, provenance, and validation for TerraMind episodes.

Every generated episode persists its per-scene visual assets (720x1280 full
plates and 620x620 art panels) alongside a machine-readable `asset_manifest.json`
inside `<job_dir>/assets/`.

Guarantees:
  - Stable episode/scene naming (`scene_01_plate.png`, `scene_01_art.png`, ...).
  - Atomic writes via temporary sibling files so crashes never leave half-written PNGs.
  - SHA-256 provenance, resolution, aspect-ratio, and Pillow readability verification.
  - Fail-closed validation: missing, empty, corrupt, or wrong-aspect assets fail
    explicitly instead of silently substituting placeholder imagery.
  - Safe temporary-file cleanup that never deletes valuable production artifacts.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

ASSETS_DIRNAME = "assets"
MANIFEST_FILENAME = "asset_manifest.json"
EXPECTED_PLATE_SIZE = (720, 1280)
EXPECTED_ART_SIZE = (620, 620)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _aspect_label(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "invalid"
    ratio = width / height
    if abs(ratio - (9 / 16)) < 0.01:
        return "9:16"
    if abs(ratio - 1.0) < 0.01:
        return "1:1"
    if abs(ratio - (16 / 9)) < 0.01:
        return "16:9"
    return f"{width}:{height}"


def save_image_atomic(image: Image.Image, dest: Path) -> Path:
    """Write a PNG atomically so interrupted renders never leave corrupt files."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp.{os.getpid()}")
    try:
        image.save(tmp, format="PNG", optimize=True)
        tmp.replace(dest)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return dest


def register_scene_assets(
    job_dir: Path,
    *,
    topic: str,
    renderer_version: str,
    scene_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Persist `assets/asset_manifest.json` from rendered scene asset entries."""
    job_dir = Path(job_dir)
    assets_dir = job_dir / ASSETS_DIRNAME
    assets_dir.mkdir(parents=True, exist_ok=True)

    manifest_assets: list[dict[str, Any]] = []
    for entry in scene_records:
        path = Path(entry["abs_path"])
        rel = str(path.relative_to(job_dir))
        with Image.open(path) as img:
            width, height = img.size
            img_format = img.format or "PNG"
        manifest_assets.append({
            "asset_id": entry["asset_id"],
            "scene_id": entry["scene_id"],
            "scene_number": int(entry["scene_number"]),
            "role": entry["role"],
            "path": rel,
            "format": img_format,
            "width": int(width),
            "height": int(height),
            "aspect_ratio": _aspect_label(width, height),
            "size_bytes": path.stat().st_size,
            "sha256": _sha256_file(path),
            "motif_family": entry.get("motif_family"),
            "motion_directive": entry.get("motion_directive"),
            "accent_3d": entry.get("accent_3d"),
            "provenance": entry.get("provenance", "procedural_2d_3d_renderer"),
            "generated_at": _now(),
        })

    manifest = {
        "manifest_version": 1,
        "topic": str(topic or "").strip(),
        "renderer": renderer_version,
        "asset_count": len(manifest_assets),
        "scene_count": len({a["scene_number"] for a in manifest_assets}),
        "assets": manifest_assets,
        "generated_at": _now(),
    }

    manifest_path = assets_dir / MANIFEST_FILENAME
    tmp_path = manifest_path.with_name(f".{MANIFEST_FILENAME}.tmp.{os.getpid()}")
    try:
        tmp_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        tmp_path.replace(manifest_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return manifest


def validate_asset_manifest(
    job_dir: Path,
    *,
    expected_scenes: int | None = None,
) -> dict[str, Any]:
    """Validate every declared asset in `<job_dir>/assets/asset_manifest.json`.

    Checks existence, non-zero size, Pillow integrity, resolution/aspect ratio,
    and SHA-256 hash match. Fails closed with structured issues if any check fails.
    """
    job_dir = Path(job_dir)
    manifest_path = job_dir / ASSETS_DIRNAME / MANIFEST_FILENAME
    issues: list[str] = []

    if not manifest_path.is_file():
        return {
            "status": "FAILED",
            "manifest_path": str(manifest_path),
            "asset_count": 0,
            "verified_count": 0,
            "issues": ["Missing assets/asset_manifest.json"],
            "checked_at": _now(),
        }

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {
            "status": "FAILED",
            "manifest_path": str(manifest_path),
            "asset_count": 0,
            "verified_count": 0,
            "issues": [f"Unreadable asset_manifest.json: {exc}"],
            "checked_at": _now(),
        }

    assets = manifest.get("assets")
    if not isinstance(assets, list) or not assets:
        return {
            "status": "FAILED",
            "manifest_path": str(manifest_path),
            "asset_count": 0,
            "verified_count": 0,
            "issues": ["asset_manifest.json declares zero assets"],
            "checked_at": _now(),
        }

    verified = 0
    seen_plate_scenes: set[int] = set()
    for asset in assets:
        if not isinstance(asset, dict):
            issues.append("Non-object asset entry in manifest")
            continue
        asset_id = str(asset.get("asset_id") or "unknown")
        rel_path = str(asset.get("path") or "")
        role = str(asset.get("role") or "")
        full_path = job_dir / rel_path if rel_path else None

        if not full_path or not full_path.is_file():
            issues.append(f"Missing asset file for {asset_id}: {rel_path}")
            continue
        size = full_path.stat().st_size
        if size <= 0:
            issues.append(f"Empty asset file for {asset_id}: {rel_path}")
            continue

        # Integrity + geometry check via Pillow
        try:
            with Image.open(full_path) as img:
                img.verify()
            with Image.open(full_path) as img:
                width, height = img.size
        except Exception as exc:
            issues.append(f"Corrupt image asset {asset_id}: {exc}")
            continue

        if role == "plate":
            if (width, height) != EXPECTED_PLATE_SIZE:
                issues.append(
                    f"Plate {asset_id} has invalid resolution {width}x{height} "
                    f"(expected {EXPECTED_PLATE_SIZE[0]}x{EXPECTED_PLATE_SIZE[1]})"
                )
                continue
            seen_plate_scenes.add(int(asset.get("scene_number") or 0))
        elif role == "art_panel":
            if (width, height) != EXPECTED_ART_SIZE:
                issues.append(
                    f"Art panel {asset_id} has invalid resolution {width}x{height} "
                    f"(expected {EXPECTED_ART_SIZE[0]}x{EXPECTED_ART_SIZE[1]})"
                )
                continue

        declared_sha = str(asset.get("sha256") or "")
        actual_sha = _sha256_file(full_path)
        if declared_sha and actual_sha != declared_sha:
            issues.append(
                f"SHA-256 mismatch on {asset_id}: declared {declared_sha[:12]} "
                f"vs actual {actual_sha[:12]}"
            )
            continue

        verified += 1

    if expected_scenes is not None and len(seen_plate_scenes) < expected_scenes:
        issues.append(
            f"Incomplete scene plates: found {len(seen_plate_scenes)}, "
            f"expected {expected_scenes}"
        )

    return {
        "status": "PASSED" if not issues else "FAILED",
        "manifest_path": str(manifest_path),
        "asset_count": len(assets),
        "verified_count": verified,
        "scene_plates_verified": len(seen_plate_scenes),
        "issues": issues,
        "checked_at": _now(),
    }


def cleanup_temp_artifacts(job_dir: Path) -> list[str]:
    """Remove only `.tmp.*` scratch files without touching production artifacts."""
    job_dir = Path(job_dir)
    removed: list[str] = []
    if not job_dir.is_dir():
        return removed
    for path in job_dir.rglob("*.tmp.*"):
        if path.is_file():
            try:
                path.unlink()
                removed.append(str(path.relative_to(job_dir)))
            except OSError:
                pass
    return removed


def cleanup_stale_temp_dirs(jobs_root: Path, *, max_age_seconds: float = 3600.0) -> list[str]:
    """Remove leftover crashed render `tmp*` staging directories older than `max_age_seconds`."""
    import shutil
    import time

    root = Path(jobs_root)
    removed: list[str] = []
    if not root.is_dir():
        return removed
    now = time.time()
    for p in root.rglob("tmp*"):
        if p.is_dir() and not p.is_symlink():
            try:
                if (now - p.stat().st_mtime) >= max(0.0, float(max_age_seconds)):
                    shutil.rmtree(p, ignore_errors=True)
                    removed.append(str(p))
            except OSError:
                pass
    return removed


__all__ = [
    "ASSETS_DIRNAME",
    "EXPECTED_ART_SIZE",
    "EXPECTED_PLATE_SIZE",
    "MANIFEST_FILENAME",
    "cleanup_stale_temp_dirs",
    "cleanup_temp_artifacts",
    "register_scene_assets",
    "save_image_atomic",
    "validate_asset_manifest",
]
