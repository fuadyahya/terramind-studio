"""Openverse API v1 Client with Local Caching & Strict License Provenance (Repo #14 / Section 12).

Uses Python stdlib `urllib` only (zero mandatory external dependencies).
Features:
  - Queries official Openverse REST API v1 (`https://api.openverse.org/v1/images/` and `/audio/`).
  - Enforces commercial-safe Creative Commons / Public Domain filtering (`cc0,pdm,by,by-sa`)
    by default so NC/ND/unlicensed assets are excluded from monetized production runs.
  - Maps every returned item directly into `core.asset_provenance.build_asset_provenance()`.
  - Caches responses on disk under a configurable cache directory to reduce repeated API calls
    and survive transient upstream outages (e.g., HTTP 504 Gateway Timeout).
  - Fails gracefully with structured diagnostics (`status="UNAVAILABLE"`) rather than crashing
    the production pipeline when Openverse is slow, rate-limited, or unreachable.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from core.asset_provenance import build_asset_provenance

OPENVERSE_API_BASE = "https://api.openverse.org/v1"
DEFAULT_COMMERCIAL_LICENSES = ("cc0", "pdm", "by", "by-sa")
DEFAULT_USER_AGENT = "TerraMind-Educational-Studio/1.4 (+https://terramind.local)"


class OpenverseClient:
    """Bounded, fault-tolerant Openverse v1 media search & provenance client."""

    def __init__(
        self,
        *,
        base_url: str = OPENVERSE_API_BASE,
        cache_dir: Path | str | None = None,
        cache_ttl_seconds: int = 86400,
        timeout_seconds: float = 8.0,
        api_token: str | None = None,
        http_get: Callable[[str, dict[str, str], float], tuple[int, bytes]] | None = None,
    ) -> None:
        self.base_url = str(base_url or OPENVERSE_API_BASE).rstrip("/")
        self.cache_dir = Path(cache_dir) if cache_dir else None
        if self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_seconds = max(0, int(cache_ttl_seconds))
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        self.api_token = str(api_token or "").strip() or None
        self._http_get = http_get or self._default_http_get

    @staticmethod
    def _default_http_get(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(getattr(resp, "status", 200)), resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read() if hasattr(exc, "read") else b""
            return int(exc.code), body

    def _cache_file(self, cache_key: str) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:24]
        return self.cache_dir / f"openverse_{digest}.json"

    def _read_cache(self, cache_key: str) -> dict[str, Any] | None:
        fp = self._cache_file(cache_key)
        if fp is None or not fp.is_file():
            return None
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            ts = float(data.get("_cached_at_epoch") or 0.0)
            if self.cache_ttl_seconds > 0 and (time.time() - ts) > self.cache_ttl_seconds:
                return None
            return data
        except Exception:
            return None

    def _write_cache(self, cache_key: str, payload: dict[str, Any]) -> None:
        fp = self._cache_file(cache_key)
        if fp is None:
            return
        try:
            record = dict(payload)
            record["_cached_at_epoch"] = time.time()
            fp.write_text(json.dumps(record, indent=2), encoding="utf-8")
        except Exception:
            pass

    def search_media(
        self,
        query: str,
        *,
        media_type: str = "images",
        page_size: int = 8,
        commercial_only: bool = True,
        licenses: tuple[str, ...] | list[str] | None = None,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Search Openverse images or audio and return provenance-validated records."""
        q = " ".join(str(query or "").strip().split())
        mtype = "audio" if str(media_type or "").lower().strip() == "audio" else "images"
        if not q:
            return {
                "status": "INVALID_QUERY",
                "provider": "openverse",
                "media_type": mtype,
                "query": "",
                "cached": False,
                "results": [],
                "error": "Search query must be non-empty.",
            }

        lic_list = list(licenses) if licenses else (list(DEFAULT_COMMERCIAL_LICENSES) if commercial_only else [])
        params: dict[str, Any] = {
            "q": q,
            "page_size": max(1, min(20, int(page_size))),
        }
        if lic_list:
            params["license"] = ",".join(lic_list)
        if commercial_only:
            params["license_type"] = "commercial,modification"

        qs = urllib.parse.urlencode(params)
        url = f"{self.base_url}/{mtype}/?{qs}"

        if use_cache:
            cached = self._read_cache(url)
            if cached is not None:
                out = {k: v for k, v in cached.items() if not k.startswith("_")}
                out["cached"] = True
                return out

        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "application/json",
        }
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"

        try:
            status_code, raw_bytes = self._http_get(url, headers, self.timeout_seconds)
        except Exception as exc:
            return {
                "status": "UNAVAILABLE",
                "provider": "openverse",
                "media_type": mtype,
                "query": q,
                "cached": False,
                "http_status": None,
                "results": [],
                "error": f"Openverse request failed ({type(exc).__name__}): {exc}",
                "fallback_guidance": "Proceed with Water 4.0 procedural vector illustration.",
            }

        if status_code != 200:
            return {
                "status": "RATE_LIMITED" if status_code == 429 else "UNAVAILABLE",
                "provider": "openverse",
                "media_type": mtype,
                "query": q,
                "cached": False,
                "http_status": status_code,
                "results": [],
                "error": f"Openverse HTTP {status_code}",
                "fallback_guidance": "Proceed with Water 4.0 procedural vector illustration.",
            }

        try:
            parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        except Exception as exc:
            return {
                "status": "UNAVAILABLE",
                "provider": "openverse",
                "media_type": mtype,
                "query": q,
                "cached": False,
                "http_status": status_code,
                "results": [],
                "error": f"Invalid JSON from Openverse: {exc}",
            }

        raw_results = parsed.get("results") if isinstance(parsed, dict) else []
        if not isinstance(raw_results, list):
            raw_results = []

        items: list[dict[str, Any]] = []
        skipped_unlicensed = 0
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            oid = str(item.get("id") or "").strip()
            src_url = str(item.get("foreign_landing_url") or item.get("url") or "").strip()
            media_url = str(item.get("url") or "").strip()
            prov = build_asset_provenance(
                asset_id=f"openverse_{mtype}_{oid or hashlib.sha1(media_url.encode()).hexdigest()[:10]}",
                source_provider=f"openverse:{item.get('source') or 'unknown'}",
                source_url=src_url,
                license_code=str(item.get("license") or ""),
                license_version=str(item.get("license_version") or ""),
                license_url=str(item.get("license_url") or ""),
                title=str(item.get("title") or ""),
                creator=str(item.get("creator") or ""),
                creator_url=str(item.get("creator_url") or ""),
                asset_type="audio" if mtype == "audio" else "image",
                commercial_release=commercial_only,
            )
            if commercial_only and not prov["safe_for_production"]:
                skipped_unlicensed += 1
                continue
            items.append({
                "openverse_id": oid,
                "media_url": media_url,
                "thumbnail_url": str(item.get("thumbnail") or ""),
                "width": item.get("width"),
                "height": item.get("height"),
                "duration_ms": item.get("duration"),
                "provenance": prov,
            })

        result = {
            "status": "OK",
            "provider": "openverse",
            "media_type": mtype,
            "query": q,
            "cached": False,
            "http_status": 200,
            "result_count": len(items),
            "skipped_unlicensed_count": skipped_unlicensed,
            "results": items,
        }
        if use_cache:
            self._write_cache(url, result)
        return result

    def search_images(self, query: str, **kwargs: Any) -> dict[str, Any]:
        return self.search_media(query, media_type="images", **kwargs)

    def search_audio(self, query: str, **kwargs: Any) -> dict[str, Any]:
        return self.search_media(query, media_type="audio", **kwargs)
