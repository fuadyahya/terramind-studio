"""Copyright-Safe Stock & Public Domain Archive Fetcher (Pexels, Pixabay, NASA)."""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def check_stock_providers() -> dict[str, Any]:
    return {
        "nasa_ready": True,
        "pexels_configured": bool(os.environ.get("PEXELS_API_KEY", "").strip()),
        "pixabay_configured": bool(os.environ.get("PIXABAY_API_KEY", "").strip()),
    }


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 20) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "TerraMindStudio/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _clean_query(raw: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", str(raw or ""))
    stop = {"the", "and", "with", "into", "from", "that", "this", "scene", "shot", "vertical", "cartoon", "style"}
    kept = [w for w in words if w.lower() not in stop and len(w) > 2]
    return " ".join(kept[:5]) or "earth space science"


def search_stock_media(query: str, *, limit: int = 6) -> list[dict[str, Any]]:
    """Search Pexels (if key), Pixabay (if key), and NASA Public Domain archive."""
    q = _clean_query(query)
    results: list[dict[str, Any]] = []

    pexels_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if pexels_key:
        try:
            url = (
                f"https://api.pexels.com/videos/search?query={urllib.parse.quote(q)}"
                f"&orientation=portrait&per_page={min(6, limit)}"
            )
            data = _http_get_json(url, headers={"Authorization": pexels_key, "User-Agent": "TerraMindStudio/1.0"})
            for v in (data.get("videos") or []):
                files = v.get("video_files") or []
                mp4s = [f for f in files if f.get("file_type") == "video/mp4" and f.get("link")]
                mp4s.sort(key=lambda f: abs(int(f.get("width") or 0) - 720))
                if not mp4s:
                    continue
                results.append({
                    "source": "Pexels (Commercial-Safe)",
                    "media_type": "video",
                    "title": f"Pexels #{v.get('id')} ({v.get('duration')}s)",
                    "thumb_url": v.get("image") or "",
                    "download_url": mp4s[0]["link"],
                    "ext": ".mp4",
                })
        except Exception:
            pass

    pixabay_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if pixabay_key:
        try:
            url = (
                f"https://pixabay.com/api/videos/?key={urllib.parse.quote(pixabay_key)}"
                f"&q={urllib.parse.quote(q)}&per_page={min(6, limit)}"
            )
            data = _http_get_json(url)
            for hit in (data.get("hits") or []):
                vids = hit.get("videos") or {}
                chosen = vids.get("medium") or vids.get("small") or vids.get("large") or {}
                if not chosen.get("url"):
                    continue
                results.append({
                    "source": "Pixabay (Commercial-Safe)",
                    "media_type": "video",
                    "title": (hit.get("tags") or f"Pixabay #{hit.get('id')}")[:50],
                    "thumb_url": f"https://i.vimeocdn.com/video/{hit.get('picture_id')}_295x166.jpg" if hit.get("picture_id") else "",
                    "download_url": chosen["url"],
                    "ext": ".mp4",
                })
        except Exception:
            pass

    try:
        nasa_url = (
            f"https://images-api.nasa.gov/search?q={urllib.parse.quote(q)}"
            f"&media_type=image&page_size={min(6, limit)}"
        )
        data = _http_get_json(nasa_url)
        for item in ((data.get("collection") or {}).get("items") or [])[:limit]:
            meta = (item.get("data") or [{}])[0]
            links = item.get("links") or []
            img_link = next((l.get("href") for l in links if l.get("href")), "")
            if not img_link:
                continue
            results.append({
                "source": "NASA Public Domain (0-Kredit)",
                "media_type": "image",
                "title": str(meta.get("title") or "NASA Archive")[:55],
                "thumb_url": img_link,
                "download_url": img_link,
                "ext": ".jpg",
            })
    except Exception:
        pass

    return results[:limit]


def download_stock_to_scene(
    download_url: str,
    job_dir: Path,
    scene_number: int,
    *,
    ext: str = ".mp4",
) -> Path:
    """Download a selected stock video/image directly into `flow_kit/clips/scene_XX.*`."""
    clean_ext = ext if ext in {".mp4", ".mov", ".webm", ".jpg", ".jpeg", ".png"} else ".mp4"
    clips_dir = Path(job_dir) / "flow_kit" / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    for old in clips_dir.glob(f"scene_{int(scene_number):02d}.*"):
        old.unlink(missing_ok=True)

    dest = clips_dir / f"scene_{int(scene_number):02d}{clean_ext}"
    req = urllib.request.Request(download_url, headers={"User-Agent": "TerraMindStudio/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        dest.write_bytes(resp.read())
    return dest
