"""Monetization, Originality, Asset Rights, AI Disclosure & Advertiser Suitability Engine (Section 8).

Strict separation of statuses:
  - Monetization Readiness: MONETIZATION_READY | REVIEW_REQUIRED | BLOCKED | UNKNOWN
  - Never conflated with Production QA, Channel Monetization Eligibility,
    Human Publication Approval, or Platform Acceptance.
  - Never claims monetization is guaranteed.
  - Never assumes AI-generated assets are automatically free of third-party claims.
  - Supports YouTube Shorts (primary), Facebook Reels (secondary), and X (conditional).
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from core.google_quota import utc_now_iso
from core.utils import write_json
from database import DatabaseManager

MONETIZATION_STATUSES: frozenset[str] = frozenset({
    "MONETIZATION_READY",
    "REVIEW_REQUIRED",
    "BLOCKED",
    "UNKNOWN",
})

# Sensitive terms that require contextual educational review for advertiser suitability
SENSITIVE_TOPICS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("graphic_violence_or_self_harm", re.compile(r"\b(suicide|self-harm|gore|massacre|terrorism|bomb-making)\b", re.IGNORECASE)),
    ("explicit_profanity", re.compile(r"\b(fuck|shit|bitch|asshole)\b", re.IGNORECASE)),
    ("medical_misinformation_risk", re.compile(r"\b(miracle cure|cures cancer guaranteed|stop taking medication)\b", re.IGNORECASE)),
    ("disaster_or_conflict_context", re.compile(r"\b(earthquake|volcano|tsunami|war|battle|disease|virus|pandemic|death)\b", re.IGNORECASE)),
)

PHOTOREALISTIC_SYNTHETIC_CUES: tuple[str, ...] = (
    "photorealistic", "realistic footage", "deepfake", "historical figure speaking",
    "live-action", "synthetic person", "altered footage", "google_flow_veo",
)


def _tokenize(text: str) -> set[str]:
    return {
        w for w in re.findall(r"[a-z0-9]{4,}", str(text or "").lower())
        if w not in {"that", "this", "with", "from", "they", "have", "were", "what", "when", "where", "which", "about", "into", "their", "your"}
    }


def evaluate_originality(
    *,
    job_id: str,
    topic: str,
    narration: str,
    jobs_dir: Path | None = None,
    uniqueness_audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate substantive script & visual originality against prior episodes."""
    tokens = _tokenize(narration)
    words = len(str(narration or "").split())
    max_sim = 0.0
    closest_job = None

    if jobs_dir and Path(jobs_dir).is_dir() and tokens:
        for other in Path(jobs_dir).iterdir():
            if not other.is_dir() or other.name == job_id:
                continue
            sc_path = other / "04_script.json"
            if not sc_path.is_file():
                continue
            try:
                other_sc = json.loads(sc_path.read_text(encoding="utf-8"))
                other_toks = _tokenize(other_sc.get("narration") or "")
                if not other_toks:
                    continue
                sim = len(tokens & other_toks) / max(1, len(tokens | other_toks))
                if sim > max_sim:
                    max_sim = sim
                    closest_job = other.name
            except Exception:
                continue

    vis_uniq = None
    if isinstance(uniqueness_audit, dict) and uniqueness_audit.get("within_episode_composition_uniqueness") is not None:
        vis_uniq = float(uniqueness_audit["within_episode_composition_uniqueness"])

    issues: list[str] = []
    if words < 120:
        issues.append(f"Narration is thin ({words} words); verify substantive educational commentary.")
    if max_sim >= 0.45:
        issues.append(f"High script overlap ({max_sim:.2f}) with prior episode '{closest_job}'; risks repetitive-content policy flag.")
    elif max_sim >= 0.30:
        issues.append(f"Moderate script overlap ({max_sim:.2f}) with prior episode '{closest_job}'; review for narrative freshness.")
    if vis_uniq is not None and vis_uniq < 0.85:
        issues.append(f"Within-episode visual composition uniqueness is {vis_uniq * 100:.1f}% (<85%); risks repetitive-template classification.")

    score = 100.0
    score -= min(45.0, max_sim * 80.0)
    if vis_uniq is not None and vis_uniq < 1.0:
        score -= (1.0 - vis_uniq) * 40.0
    if words < 150:
        score -= 15.0
    score = round(max(0.0, min(100.0, score)), 1)

    if max_sim >= 0.45 or score < 60.0:
        status = "FAIL"
    elif issues:
        status = "WARNING"
    else:
        status = "PASS"

    return {
        "status": status,
        "originality_score": score,
        "max_prior_script_similarity": round(max_sim, 4),
        "closest_prior_job_id": closest_job,
        "visual_composition_uniqueness": vis_uniq,
        "word_count": words,
        "issues": issues,
        "rationale": (
            "Original educational script and varied Water 4.0 visual storytelling with low similarity to prior episodes."
            if status == "PASS"
            else "; ".join(issues)
        ),
    }


def evaluate_ai_disclosure(
    *,
    renderer: str,
    narration_engine: str = "pocket-tts",
    external_assets: list[dict[str, Any]] | None = None,
    topic: str = "",
    narration: str = "",
) -> dict[str, Any]:
    """Evaluate platform-specific altered/synthetic content disclosure requirements."""
    ext = external_assets or []
    has_photoreal_external = any(
        str(a.get("provider") or "").lower() in ("google_flow_veo", "flow_veo", "veo")
        or bool(a.get("photorealistic"))
        or any(c in str(a.get("prompt_text") or "").lower() for c in PHOTOREALISTIC_SYNTHETIC_CUES)
        for a in ext
    )
    text_probe = f"{topic} {narration}".lower()
    mentions_real_historical_person = any(
        cue in text_probe for cue in ("spoke these exact words", "footage of", "real video of")
    )

    if has_photoreal_external or mentions_real_historical_person:
        return {
            "disclosure_required": True,
            "content_category": "PHOTOREALISTIC_OR_SYNTHETIC_EVENT",
            "youtube_shorts_label": "REQUIRED — Enable 'Altered or synthetic content' label in YouTube Studio.",
            "facebook_reels_label": "REQUIRED — Enable Meta 'AI Info' label.",
            "x_label": "RECOMMENDED — Disclose realistic AI-generated visuals in post text.",
            "reasoning": (
                "Episode incorporates realistic/Flow-Veo synthetic video assets or realistic reconstructions "
                "that viewers could mistake for real footage."
            ),
        }

    return {
        "disclosure_required": False,
        "content_category": "ILLUSTRATIVE_STYLIZED_2D_EXPLAINER",
        "youtube_shorts_label": "OPTIONAL — Clearly stylized 2D educational animation generally falls outside realistic altered-media mandatory triggers, though AI-assisted voice/script disclosure is good practice.",
        "facebook_reels_label": "OPTIONAL — Stylized 2D motion graphics; verify if photorealistic overlays are added.",
        "x_label": "OPTIONAL — Standard educational animation.",
        "reasoning": (
            f"Rendered with {renderer or 'water-4.0-cinematic-2d'} stylized 2D flat-vector educational animation "
            f"and {narration_engine} narration (no photorealistic synthetic footage or impersonated real people)."
        ),
    }


def evaluate_advertiser_suitability(
    *,
    title: str,
    narration: str,
    description: str = "",
) -> dict[str, Any]:
    """Review educational text for advertiser-friendly content guidelines."""
    blob = f"{title}\n{narration}\n{description}"
    hard_flags: list[str] = []
    context_flags: list[str] = []

    for name, pat in SENSITIVE_TOPICS_PATTERNS:
        if pat.search(blob):
            if name in ("graphic_violence_or_self_harm", "explicit_profanity", "medical_misinformation_risk"):
                hard_flags.append(name)
            else:
                context_flags.append(name)

    if hard_flags:
        return {
            "status": "BLOCKED",
            "hard_flags": hard_flags,
            "contextual_flags": context_flags,
            "rationale": f"Hard advertiser-suitability flag(s) detected: {', '.join(hard_flags)}.",
        }
    if context_flags:
        return {
            "status": "REVIEW_REQUIRED",
            "hard_flags": [],
            "contextual_flags": context_flags,
            "rationale": (
                f"Sensitive educational topic terms ({', '.join(context_flags)}) detected; "
                "verify calm, non-sensational educational framing before monetization."
            ),
        }
    return {
        "status": "SUITABLE_FOR_REVIEW",
        "hard_flags": [],
        "contextual_flags": [],
        "rationale": "Clean educational framing with no profanity, shock imagery, or restricted claims detected.",
    }


class MonetizationRightsEngine:
    """Builds immutable Asset Rights Manifests and Monetization Readiness Audits."""

    def __init__(self, db: DatabaseManager, *, jobs_dir: Path) -> None:
        self.db = db
        self.jobs_dir = Path(jobs_dir)

    def build_rights_manifest(self, job_id: str, *, episode: dict[str, Any] | None = None) -> dict[str, Any]:
        """Assemble full provenance & commercial-use rights manifest for an episode."""
        entries: list[dict[str, Any]] = [
            {
                "asset_id": f"{job_id}_narration_alba",
                "asset_type": "narration_audio",
                "source": "Kyutai Pocket TTS — voice 'alba' (Alba MacKenna)",
                "generation_method": "local_cpu_tts",
                "license_reference": "CC BY 4.0 (https://huggingface.co/kyutai/tts-voices)",
                "commercial_use_status": "CLEARED_WITH_ATTRIBUTION",
                "attribution_requirements": "Include CC BY 4.0 attribution for Kyutai / Alba MacKenna voice in description.",
                "platform_restrictions": "None (attribution required)",
                "rights_review_status": "APPROVED",
                "content_id_risk": "LOW",
            },
            {
                "asset_id": f"{job_id}_visuals_water4",
                "asset_type": "2d_procedural_animation",
                "source": "TerraMind Water 4.0 Cinematic 2D Procedural Renderer",
                "generation_method": "deterministic_local_code",
                "license_reference": "Original TerraMind Studio Asset",
                "commercial_use_status": "CLEARED",
                "attribution_requirements": "None (original studio artwork)",
                "platform_restrictions": "None",
                "rights_review_status": "APPROVED",
                "content_id_risk": "NONE",
            },
            {
                "asset_id": f"{job_id}_fonts_dejavu",
                "asset_type": "typography_font",
                "source": "System DejaVu / Liberation Sans Fonts",
                "generation_method": "bundled_open_font",
                "license_reference": "Bitstream Vera / SIL Open Font License",
                "commercial_use_status": "CLEARED",
                "attribution_requirements": "None for rendered video frames",
                "platform_restrictions": "None",
                "rights_review_status": "APPROVED",
                "content_id_risk": "NONE",
            },
        ]

        # Append any external / Google Flow / Veo / stock / music assets registered in DB
        with self.db.transaction() as conn:
            ext_rows = conn.execute(
                "SELECT * FROM external_assets WHERE episode_job_id = ? ORDER BY scene_number ASC;",
                (job_id,),
            ).fetchall()

        unknown_or_pending = []
        blocked_assets = []
        for r in ext_rows:
            d = dict(r)
            item = {
                "asset_id": d["asset_id"],
                "asset_type": d["asset_type"],
                "source": d["source_origin"],
                "generation_method": d["generation_method"],
                "license_reference": d.get("license_reference") or "UNKNOWN",
                "commercial_use_status": d.get("commercial_use_status") or "UNKNOWN",
                "attribution_requirements": d.get("attribution_requirements") or "Verify before publishing",
                "platform_restrictions": d.get("platform_restrictions") or "Review platform terms",
                "rights_review_status": d.get("rights_review_status") or "PENDING_REVIEW",
                "content_id_risk": d.get("content_id_risk") or "UNKNOWN",
            }
            entries.append(item)
            if item["commercial_use_status"] in ("PROHIBITED", "BLOCKED") or item["rights_review_status"] == "REJECTED":
                blocked_assets.append(item["asset_id"])
            elif item["rights_review_status"] != "APPROVED" or item["commercial_use_status"] in ("UNKNOWN", "REVIEW_REQUIRED"):
                unknown_or_pending.append(item["asset_id"])

        # Also validate any Openverse / external provenance manifest stored on disk in the job directory
        prov_path = self.jobs_dir / job_id / "provenance_assets.json"
        if prov_path.is_file():
            try:
                from core.asset_provenance import validate_asset_provenance_list
                raw_prov = json.loads(prov_path.read_text(encoding="utf-8"))
                prov_list = raw_prov.get("assets") if isinstance(raw_prov, dict) else raw_prov
                prov_eval = validate_asset_provenance_list(prov_list, commercial_release=True)
                for pitem in prov_eval["assets"]:
                    entries.append({
                        "asset_id": pitem["asset_id"],
                        "asset_type": pitem["asset_type"],
                        "source": f"{pitem['source_provider']} ({pitem['source_url']})",
                        "generation_method": "external_licensed_asset",
                        "license_reference": f"{pitem['license']} {pitem['license_version']}".strip(),
                        "commercial_use_status": pitem["rights_status"],
                        "attribution_requirements": pitem["attribution_text"] or "None",
                        "platform_restrictions": pitem["rights_reason"],
                        "rights_review_status": "APPROVED" if pitem["safe_for_production"] else "REJECTED",
                        "content_id_risk": "LOW" if pitem["safe_for_production"] else "HIGH",
                    })
                for aid in prov_eval["blocked_assets"]:
                    if aid not in blocked_assets:
                        blocked_assets.append(aid)
                for aid in prov_eval["review_required_assets"]:
                    if aid not in unknown_or_pending:
                        unknown_or_pending.append(aid)
            except Exception:
                unknown_or_pending.append("provenance_assets_parse_error")

        if blocked_assets:
            overall_rights = "BLOCKED"
        elif unknown_or_pending:
            overall_rights = "REVIEW_REQUIRED"
        else:
            overall_rights = "CLEARED_WITH_ATTRIBUTION"

        return {
            "job_id": job_id,
            "overall_rights_status": overall_rights,
            "asset_count": len(entries),
            "pending_review_assets": unknown_or_pending,
            "blocked_assets": blocked_assets,
            "assets": entries,
            "generated_at": utc_now_iso(),
        }

    def audit_episode(
        self,
        *,
        job_id: str,
        job_dir: Path | None = None,
    ) -> dict[str, Any]:
        """Run full Monetization & Rights Readiness audit and persist to SQLite + JSON."""
        jdir = Path(job_dir) if job_dir else (self.jobs_dir / job_id)
        script = self._load_json(jdir / "04_script.json") or {}
        episode = self._load_json(jdir / "episode.json") or {}
        report = self._load_json(jdir / "production_report.json") or {}
        vua = self._load_json(jdir / "visual_uniqueness_audit.json") or {}
        tech = self._load_json(jdir / "technical_qa.json") or {}

        topic = str(episode.get("topic") or report.get("topic") or script.get("title") or job_id)
        title = str(script.get("title") or topic)
        narration = str(script.get("narration") or "").strip()
        if not narration:
            sc_list = (episode.get("scenes") or script.get("scenes") or [])
            narration = " ".join(
                str(s.get("narration") or s.get("narration_segment") or "").strip()
                for s in sc_list if isinstance(s, dict)
            ).strip()
        duration = float(report.get("duration_seconds") or 0.0)
        renderer = str(report.get("renderer") or "water-4.0-cinematic-2d")

        with self.db.transaction() as conn:
            ext_assets = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM external_assets WHERE episode_job_id = ?;", (job_id,)
                ).fetchall()
            ]

        originality = evaluate_originality(
            job_id=job_id, topic=topic, narration=narration,
            jobs_dir=self.jobs_dir, uniqueness_audit=vua,
        )
        rights = self.build_rights_manifest(job_id, episode=episode)
        ai_disc = evaluate_ai_disclosure(
            renderer=renderer,
            narration_engine="pocket-tts",
            external_assets=ext_assets,
            topic=topic,
            narration=narration,
        )
        ad_suit = evaluate_advertiser_suitability(title=title, narration=narration)

        # Platform-specific readiness (all enforce TerraMind's strict < 90.00s duration ceiling)
        from core.duration_policy import HARD_DURATION_LIMIT_SECONDS
        platforms = {
            "youtube_shorts": {
                "priority": "PRIMARY",
                "duration_compliant": 0 < duration < HARD_DURATION_LIMIT_SECONDS,
                "disclosure_required": ai_disc["disclosure_required"],
                "attribution_note": "Include CC BY 4.0 Kyutai Pocket TTS 'alba' voice attribution in description.",
                "status": "READY_FOR_HUMAN_APPROVAL" if (0 < duration < HARD_DURATION_LIMIT_SECONDS and ad_suit["status"] != "BLOCKED" and rights["overall_rights_status"] != "BLOCKED") else "REVIEW_REQUIRED",
            },
            "facebook_reels": {
                "priority": "SECONDARY",
                "duration_compliant": 0 < duration < HARD_DURATION_LIMIT_SECONDS,
                "disclosure_required": ai_disc["disclosure_required"],
                "attribution_note": "Include CC BY 4.0 voice attribution in caption.",
                "status": "READY_FOR_HUMAN_APPROVAL" if (0 < duration < HARD_DURATION_LIMIT_SECONDS and ad_suit["status"] != "BLOCKED" and rights["overall_rights_status"] != "BLOCKED") else "REVIEW_REQUIRED",
            },
            "x": {
                "priority": "CONDITIONAL",
                "duration_compliant": 0 < duration < HARD_DURATION_LIMIT_SECONDS,
                "disclosure_required": ai_disc["disclosure_required"],
                "attribution_note": "Pay-per-use API credits or manual upload; require explicit cost acknowledgment.",
                "status": "CONDITIONAL_MANUAL_OR_PAID_API",
            },
        }

        # Overall internal Monetization Readiness (strictly separate from QA & publication approval!)
        if not narration or not (jdir / "film.mp4").is_file():
            readiness = "UNKNOWN"
        elif (
            originality["status"] == "FAIL"
            or rights["overall_rights_status"] == "BLOCKED"
            or ad_suit["status"] == "BLOCKED"
            or (tech and tech.get("status") != "PASSED")
        ):
            readiness = "BLOCKED"
        elif (
            originality["status"] == "WARNING"
            or rights["overall_rights_status"] == "REVIEW_REQUIRED"
            or ad_suit["status"] == "REVIEW_REQUIRED"
            or ai_disc["disclosure_required"]
            or duration >= HARD_DURATION_LIMIT_SECONDS
        ):
            readiness = "REVIEW_REQUIRED"
        else:
            readiness = "MONETIZATION_READY"

        now = utc_now_iso()
        import uuid
        aid = f"mon_{uuid.uuid4().hex[:12]}"
        details = {
            "originality": originality,
            "rights_manifest": rights,
            "ai_disclosure": ai_disc,
            "advertiser_suitability": ad_suit,
            "monetization_guaranteed": False,
            "separation_notice": (
                "Monetization Readiness is an internal compliance assessment only — separate from "
                "Production QA, Channel Eligibility, Human Publication Approval, and Platform Acceptance."
            ),
        }

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO monetization_audits (
                    audit_id, job_id, readiness_status, originality_status,
                    originality_score, rights_status, ai_disclosure_required,
                    ai_disclosure_category, advertiser_suitability,
                    platforms_json, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    aid, job_id, readiness, originality["status"],
                    originality["originality_score"], rights["overall_rights_status"],
                    1 if ai_disc["disclosure_required"] else 0,
                    ai_disc["content_category"], ad_suit["status"],
                    json.dumps(platforms), json.dumps(details), now,
                ),
            )

        result = {
            "audit_id": aid,
            "job_id": job_id,
            "readiness_status": readiness,
            "originality": originality,
            "rights_manifest": rights,
            "ai_disclosure": ai_disc,
            "advertiser_suitability": ad_suit,
            "platforms": platforms,
            "monetization_guaranteed": False,
            "created_at": now,
        }
        if jdir.is_dir():
            write_json(jdir / "monetization_audit.json", result)
            write_json(jdir / "rights_manifest.json", rights)
        return result

    def get_latest_audit(self, job_id: str) -> dict[str, Any] | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM monetization_audits WHERE job_id = ? ORDER BY created_at DESC LIMIT 1;",
                (job_id,),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["platforms"] = json.loads(d.pop("platforms_json", "{}") or "{}")
        details = json.loads(d.pop("details_json", "{}") or "{}")
        d.update(details)
        return d

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None
