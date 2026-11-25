"""Copyright, License & Asset Provenance Tracking for TerraMind (Mandate Section 12).

Ensures every external visual, audio, or archival asset entering a TerraMind episode
carries explicit, verifiable provenance and license metadata before compositing or
monetized distribution:
  - CC0 / PDM (Public Domain): CLEARED for commercial & derivative use.
  - CC-BY / CC-BY-SA: CLEARED_WITH_ATTRIBUTION (requires non-empty attribution text).
  - Any NC (NonCommercial) license: BLOCKED for monetized commercial releases
    (status REVIEW_REQUIRED_NONCOMMERCIAL).
  - Any ND (NoDerivatives) license: BLOCKED for video compositing/adaptation
    (status REVIEW_REQUIRED_NO_DERIVATIVES).
  - Unknown / missing / unlicensed assets: BLOCKED_UNLICENSED (fail-closed).
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Canonical rights statuses
RIGHTS_CLEARED = "CLEARED"
RIGHTS_CLEARED_WITH_ATTRIBUTION = "CLEARED_WITH_ATTRIBUTION"
RIGHTS_REVIEW_MISSING_ATTRIBUTION = "REVIEW_REQUIRED_MISSING_ATTRIBUTION"
RIGHTS_REVIEW_NONCOMMERCIAL = "REVIEW_REQUIRED_NONCOMMERCIAL"
RIGHTS_REVIEW_NO_DERIVATIVES = "REVIEW_REQUIRED_NO_DERIVATIVES"
RIGHTS_BLOCKED_UNLICENSED = "BLOCKED_UNLICENSED"

# Licenses safe for commercial derivative explainer videos (with/without attribution)
COMMERCIAL_DERIVATIVE_SAFE_LICENSES: frozenset[str] = frozenset({
    "cc0", "pdm", "publicdomain", "by", "by-sa", "mit", "apache-2.0", "bsd-3-clause",
})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_license_code(raw_license: Any) -> str:
    """Normalize license labels like 'CC BY-SA 4.0', 'cc-by', 'PDM', 'CC0' to canonical slug."""
    text = str(raw_license or "").strip().lower()
    if not text:
        return "unknown"
    # Strip trailing version numbers (e.g. '4.0', '3.0', '1.0')
    text = re.sub(r"\s+\d+\.\d+(?:\s+unported|\s+international|\s+generic)?$", "", text).strip()
    text = text.replace("_", "-")
    text = re.sub(r"\s+", "-", text)
    if text in {"cc0", "cc-0", "cc0-1.0", "zero"}:
        return "cc0"
    if text in {"pdm", "public-domain", "publicdomain", "public-domain-mark"}:
        return "pdm"
    if text.startswith("cc-"):
        text = text[3:]
    if text in {"by", "by-sa", "by-nc", "by-nd", "by-nc-sa", "by-nc-nd"}:
        return text
    if text in {"mit", "apache-2.0", "bsd-3-clause", "original", "studio-original"}:
        return text
    return text or "unknown"


def compute_file_sha256(path: Path | str | None) -> str | None:
    """Compute SHA-256 hex digest of an existing file (None if missing)."""
    if not path:
        return None
    fp = Path(path)
    if not fp.is_file():
        return None
    h = hashlib.sha256()
    with fp.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_attribution_text(
    *,
    title: str = "",
    creator: str = "",
    license_code: str = "",
    license_version: str = "",
    source_url: str = "",
) -> str:
    """Format standardized attribution text for video descriptions & rights manifests."""
    lic = normalize_license_code(license_code)
    if lic in {"cc0", "pdm", "original", "studio-original"}:
        return ""
    label = f"CC {lic.upper()}" if lic.startswith("by") else lic.upper()
    if license_version:
        label = f"{label} {str(license_version).strip()}"
    parts: list[str] = []
    if title.strip():
        parts.append(f'"{title.strip()}"')
    if creator.strip():
        parts.append(f"by {creator.strip()}")
    parts.append(f"licensed under {label}")
    if source_url.strip():
        parts.append(f"({source_url.strip()})")
    return " ".join(parts).strip()


def evaluate_asset_license(
    license_code: Any,
    *,
    license_version: str = "",
    attribution_text: str = "",
    commercial_release: bool = True,
) -> dict[str, Any]:
    """Deterministically evaluate copyright & commercial-use clearance for an asset."""
    lic = normalize_license_code(license_code)
    attr = str(attribution_text or "").strip()

    if lic in {"cc0", "pdm", "original", "studio-original"}:
        return {
            "normalized_license": lic,
            "license_version": str(license_version or "").strip(),
            "rights_status": RIGHTS_CLEARED,
            "commercial_allowed": True,
            "derivatives_allowed": True,
            "attribution_required": False,
            "share_alike_required": False,
            "safe_for_production": True,
            "reason": f"License '{lic}' permits unrestricted commercial and derivative educational use.",
        }

    if lic in {"by", "by-sa", "mit", "apache-2.0", "bsd-3-clause"}:
        share_alike = lic == "by-sa"
        if not attr:
            return {
                "normalized_license": lic,
                "license_version": str(license_version or "").strip(),
                "rights_status": RIGHTS_REVIEW_MISSING_ATTRIBUTION,
                "commercial_allowed": True,
                "derivatives_allowed": True,
                "attribution_required": True,
                "share_alike_required": share_alike,
                "safe_for_production": False,
                "reason": f"License '{lic}' requires explicit attribution text before use.",
            }
        note = (
            "Share-Alike obligation applies if adapted directly; review video licensing compatibility."
            if share_alike
            else "Permits commercial & derivative use with required attribution credit."
        )
        return {
            "normalized_license": lic,
            "license_version": str(license_version or "").strip(),
            "rights_status": RIGHTS_CLEARED_WITH_ATTRIBUTION,
            "commercial_allowed": True,
            "derivatives_allowed": True,
            "attribution_required": True,
            "share_alike_required": share_alike,
            "safe_for_production": True,
            "reason": note,
        }

    if "nc" in lic:
        return {
            "normalized_license": lic,
            "license_version": str(license_version or "").strip(),
            "rights_status": RIGHTS_REVIEW_NONCOMMERCIAL,
            "commercial_allowed": False,
            "derivatives_allowed": "nd" not in lic,
            "attribution_required": True,
            "share_alike_required": "sa" in lic,
            "safe_for_production": not commercial_release,
            "reason": f"License '{lic}' restricts commercial/monetized use (NonCommercial).",
        }

    if "nd" in lic:
        return {
            "normalized_license": lic,
            "license_version": str(license_version or "").strip(),
            "rights_status": RIGHTS_REVIEW_NO_DERIVATIVES,
            "commercial_allowed": True,
            "derivatives_allowed": False,
            "attribution_required": True,
            "share_alike_required": False,
            "safe_for_production": False,
            "reason": f"License '{lic}' prohibits derivative edits/compositing (NoDerivatives).",
        }

    return {
        "normalized_license": lic,
        "license_version": str(license_version or "").strip(),
        "rights_status": RIGHTS_BLOCKED_UNLICENSED,
        "commercial_allowed": False,
        "derivatives_allowed": False,
        "attribution_required": True,
        "share_alike_required": False,
        "safe_for_production": False,
        "reason": f"Unknown or unlicensed source ('{lic}'); fail-closed until rights are verified.",
    }


def build_asset_provenance(
    *,
    asset_id: str,
    source_provider: str,
    source_url: str,
    license_code: str,
    title: str = "",
    creator: str = "",
    creator_url: str = "",
    license_version: str = "",
    license_url: str = "",
    attribution_text: str | None = None,
    local_path: Path | str | None = None,
    checksum_sha256: str | None = None,
    retrieved_at: str | None = None,
    asset_type: str = "image",
    commercial_release: bool = True,
) -> dict[str, Any]:
    """Construct a complete, rights-evaluated provenance record for an external asset."""
    attr = (
        str(attribution_text).strip()
        if attribution_text is not None
        else build_attribution_text(
            title=title,
            creator=creator,
            license_code=license_code,
            license_version=license_version,
            source_url=source_url,
        )
    )
    ev = evaluate_asset_license(
        license_code,
        license_version=license_version,
        attribution_text=attr,
        commercial_release=commercial_release,
    )
    digest = checksum_sha256 or compute_file_sha256(local_path)
    return {
        "asset_id": str(asset_id).strip(),
        "asset_type": str(asset_type or "image").strip(),
        "source_provider": str(source_provider or "unknown").strip(),
        "source_url": str(source_url or "").strip(),
        "title": str(title or "").strip(),
        "creator": str(creator or "").strip(),
        "creator_url": str(creator_url or "").strip(),
        "license": ev["normalized_license"],
        "license_version": ev["license_version"],
        "license_url": str(license_url or "").strip(),
        "attribution_required": ev["attribution_required"],
        "attribution_text": attr,
        "commercial_allowed": ev["commercial_allowed"],
        "derivatives_allowed": ev["derivatives_allowed"],
        "share_alike_required": ev["share_alike_required"],
        "rights_status": ev["rights_status"],
        "safe_for_production": ev["safe_for_production"],
        "rights_reason": ev["reason"],
        "retrieved_at": retrieved_at or _utc_now_iso(),
        "checksum_sha256": digest,
        "local_path": str(local_path) if local_path else None,
    }


def validate_asset_provenance_list(
    assets: list[dict[str, Any]] | None,
    *,
    commercial_release: bool = True,
) -> dict[str, Any]:
    """Validate a collection of provenance records before compositing or publishing."""
    items = assets if isinstance(assets, list) else []
    evaluated: list[dict[str, Any]] = []
    blocked: list[str] = []
    review_required: list[str] = []
    attributions: list[str] = []

    for idx, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            aid = f"invalid_{idx}"
            blocked.append(aid)
            continue
        aid = str(raw.get("asset_id") or f"asset_{idx}").strip()
        rec = build_asset_provenance(
            asset_id=aid,
            source_provider=str(raw.get("source_provider") or raw.get("provider") or "unknown"),
            source_url=str(raw.get("source_url") or ""),
            license_code=str(raw.get("license") or raw.get("license_reference") or ""),
            title=str(raw.get("title") or ""),
            creator=str(raw.get("creator") or ""),
            creator_url=str(raw.get("creator_url") or ""),
            license_version=str(raw.get("license_version") or ""),
            license_url=str(raw.get("license_url") or ""),
            attribution_text=raw.get("attribution_text"),
            local_path=raw.get("local_path"),
            checksum_sha256=raw.get("checksum_sha256"),
            retrieved_at=raw.get("retrieved_at"),
            asset_type=str(raw.get("asset_type") or "image"),
            commercial_release=commercial_release,
        )
        evaluated.append(rec)
        st = rec["rights_status"]
        if st in {RIGHTS_BLOCKED_UNLICENSED, RIGHTS_REVIEW_NO_DERIVATIVES} or (
            commercial_release and st == RIGHTS_REVIEW_NONCOMMERCIAL
        ):
            blocked.append(aid)
        elif st in {RIGHTS_REVIEW_MISSING_ATTRIBUTION, RIGHTS_REVIEW_NONCOMMERCIAL}:
            review_required.append(aid)
        elif rec["attribution_required"] and rec["attribution_text"]:
            if rec["attribution_text"] not in attributions:
                attributions.append(rec["attribution_text"])

    if blocked:
        overall = "BLOCKED"
    elif review_required:
        overall = "REVIEW_REQUIRED"
    elif attributions:
        overall = RIGHTS_CLEARED_WITH_ATTRIBUTION
    else:
        overall = RIGHTS_CLEARED

    return {
        "overall_status": overall,
        "commercial_release": bool(commercial_release),
        "asset_count": len(evaluated),
        "blocked_assets": blocked,
        "review_required_assets": review_required,
        "attribution_lines": attributions,
        "assets": evaluated,
    }
