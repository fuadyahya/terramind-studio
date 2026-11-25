"""Compliant Google AI Ecosystem Integrations for TerraMind (Sections 3.2 – 3.6).

Implements verified, honest, official or supported workflows for:
  - Google AI Studio / Gemini API: Model Evaluation Lab (Gemini vs Local Ollama)
  - Google Flow / Veo: Visual Provider Router + Flow Asset Workbench (import/validate/register)
  - Google NotebookLM: Research Dossier Export/Import Workbench (retains primary sources; never replaces fact-check)
  - Google Jules: Official REST API client (https://jules.googleapis.com/v1alpha) with invariant guardrails
  - Google Colab: Experimental Compute .ipynb Generator & Structured Artifact Importer

No unofficial auth bypasses, cookie extraction, CAPTCHA circumvention, or fake automation.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from core.google_quota import GoogleResourceCenter, utc_now_iso
from core.llm import GeminiClient, OllamaClient
from core.utils import parse_json_response, write_json
from database import DatabaseManager

# ---------------------------------------------------------------------------
# 3.2 Google AI Studio — Model Evaluation Lab
# ---------------------------------------------------------------------------

STANDARD_EVAL_TASKS: list[dict[str, Any]] = [
    {
        "task_id": "sci_refraction",
        "domain": "scientific_reasoning",
        "prompt": (
            "Return JSON {\"direction\": \"upward|downward\", \"cause\": \"...\", \"plain_explanation\": \"...\"}. "
            "In a desert inferior mirage over scorching hot sand, which direction do sky light rays curve as they pass through the hotter air layer near the ground?"
        ),
        "expected_key": "direction",
        "expected_value": "upward",
    },
    {
        "task_id": "ev_unresolved",
        "domain": "evidence_interpretation",
        "prompt": (
            "Return JSON {\"can_assert_as_fact\": true|false, \"reason\": \"...\"}. "
            "A scholarly abstract only studies literary water imagery in South Africa and never mentions atmospheric refraction. "
            "Can this source verify a physics claim about desert mirages?"
        ),
        "expected_key": "can_assert_as_fact",
        "expected_value": False,
    },
    {
        "task_id": "story_plain",
        "domain": "storytelling",
        "prompt": (
            "Return JSON {\"opening\": \"...\", \"uses_cliche\": true|false}. "
            "Write a 1-sentence vivid general-audience opening about why ice floats without starting with 'Have you ever wondered' or 'Did you know'."
        ),
        "expected_key": "uses_cliche",
        "expected_value": False,
    },
    {
        "task_id": "vis_prompt",
        "domain": "visual_prompt_generation",
        "prompt": (
            "Return JSON {\"scene_subject\": \"...\", \"camera_move\": \"...\", \"aspect_ratio\": \"9:16\"}. "
            "Design one scientifically accurate 2D explainer shot showing cooler dense air above a thin superheated air layer over a desert highway."
        ),
        "expected_key": "aspect_ratio",
        "expected_value": "9:16",
    },
]


class ModelEvaluationLab:
    """Benchmarks Gemini models vs Local Ollama models on TerraMind tasks."""

    def __init__(
        self,
        db: DatabaseManager,
        *,
        resource_center: GoogleResourceCenter | None = None,
        settings: dict[str, Any] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings if isinstance(settings, dict) else {}
        self.resource_center = resource_center or GoogleResourceCenter(db, settings=self.settings)

    def run_evaluation(
        self,
        *,
        provider: str,
        model: str,
        llm_client: Any | None = None,
        tasks: list[dict[str, Any]] | None = None,
        suite_name: str = "terramind_core_eval_v1",
        allow_paid_api: bool = False,
    ) -> dict[str, Any]:
        """Run standardized benchmark suite honestly; never silently enables paid billing."""
        eval_tasks = tasks or STANDARD_EVAL_TASKS
        prov = str(provider or "ollama").lower().strip()
        now = utc_now_iso()
        eid = f"eval_{hashlib.sha1(f'{prov}:{model}:{now}'.encode('utf-8')).hexdigest()[:12]}"

        if prov == "gemini":
            pstate = self.resource_center.get_provider("ai_studio")
            if llm_client is None:
                key = self.resource_center._get_env_value("GEMINI_API_KEY") or self.resource_center._get_env_value("GOOGLE_API_KEY")
                if not key:
                    return self._save_eval(
                        eid=eid, suite_name=suite_name, provider=prov, model=model,
                        mode="blocked", status="AUTH_REQUIRED",
                        scores={"reason": "GEMINI_API_KEY not configured."},
                        recommendation={"status": "AUTH_REQUIRED", "note": "Configure GEMINI_API_KEY to evaluate Gemini models live."},
                    )
                if allow_paid_api and not bool((pstate.get("budget_config") or {}).get("paid_api_authorized")):
                    return self._save_eval(
                        eid=eid, suite_name=suite_name, provider=prov, model=model,
                        mode="blocked", status="BILLING_AUTHORIZATION_REQUIRED",
                        scores={"reason": "Paid API evaluation blocked without explicit user budget authorization."},
                        recommendation={"status": "BLOCKED", "note": "Authorize paid API budget explicitly in Google Resource Center."},
                    )
                llm_client = GeminiClient({"api_key": key, "model": model})
        elif prov == "ollama":
            if llm_client is None:
                ocfg = dict((self.settings.get("llm") or {}).get("ollama") or {})
                ocfg["model"] = model
                ocfg.setdefault("timeout_seconds", 90)
                llm_client = OllamaClient(ocfg)
        else:
            raise ValueError(f"Unsupported evaluation provider: {provider}")

        domain_scores: dict[str, float] = {}
        latencies: list[float] = []
        valid_json_count = 0
        failures = 0
        total_tokens = 0

        for task in eval_tasks:
            t0 = time.perf_counter()
            try:
                raw = llm_client.chat_json(
                    "You are taking a concise evaluation benchmark. Return strict valid JSON only.",
                    {"task": task["prompt"]},
                )
                lat = round((time.perf_counter() - t0) * 1000.0, 2)
                latencies.append(lat)
                parsed = parse_json_response(raw)
                if not isinstance(parsed, dict):
                    raise ValueError("Non-object JSON")
                valid_json_count += 1
                exp_k = task.get("expected_key")
                exp_v = task.get("expected_value")
                got = parsed.get(exp_k)
                matched = (
                    (str(got).strip().lower() == str(exp_v).strip().lower())
                    if isinstance(exp_v, str)
                    else (got == exp_v)
                )
                domain_scores[task["domain"]] = 100.0 if matched else 40.0
                total_tokens += int(getattr(llm_client, "last_tokens_used", 0) or 0)
            except Exception:
                failures += 1
                latencies.append(round((time.perf_counter() - t0) * 1000.0, 2))
                domain_scores[task["domain"]] = 0.0

        n = max(1, len(eval_tasks))
        overall = round(sum(domain_scores.values()) / n, 2)
        reliability = round((valid_json_count / n) * 100.0, 1)
        failure_rate = round((failures / n) * 100.0, 1)
        avg_lat = round(sum(latencies) / max(1, len(latencies)), 2)

        if prov == "gemini":
            self.resource_center.record_usage("ai_studio", requests_delta=float(n), tokens_delta=total_tokens)

        rec = self._recommend_assignment(prov, model, overall, reliability, avg_lat)
        return self._save_eval(
            eid=eid,
            suite_name=suite_name,
            provider=prov,
            model=model,
            mode="live",
            status="COMPLETED" if failures < n else "FAILED",
            scores=domain_scores,
            overall_score=overall,
            structured_reliability=reliability,
            avg_latency_ms=avg_lat,
            total_tokens=total_tokens,
            estimated_cost_usd=0.0,
            failure_rate=failure_rate,
            recommendation=rec,
        )

    @staticmethod
    def _recommend_assignment(provider: str, model: str, overall: float, reliability: float, avg_lat_ms: float) -> dict[str, Any]:
        roles: list[str] = []
        if provider == "gemini" and overall >= 80.0 and reliability >= 90.0:
            roles = ["Independent Scientific Reviewer", "Scriptwriter", "Fact Checker"]
        elif provider == "ollama" and reliability >= 75.0:
            roles = ["Local Drafting (Researcher/Storyboard/Voice Director)", "Offline Fallback"]
        return {
            "provider": provider,
            "model": model,
            "recommended_roles": roles or ["Experimental / Human Review Only"],
            "rationale": f"Measured overall={overall}/100, JSON reliability={reliability}%, avg latency={avg_lat_ms}ms.",
        }

    def _save_eval(
        self,
        *,
        eid: str,
        suite_name: str,
        provider: str,
        model: str,
        mode: str,
        status: str,
        scores: dict[str, Any],
        overall_score: float = 0.0,
        structured_reliability: float = 0.0,
        avg_latency_ms: float = 0.0,
        total_tokens: int = 0,
        estimated_cost_usd: float = 0.0,
        failure_rate: float = 0.0,
        recommendation: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO model_eval_runs (
                    eval_id, suite_name, provider, model, mode, status,
                    scores_json, overall_score, structured_reliability,
                    avg_latency_ms, total_tokens, estimated_cost_usd,
                    failure_rate, recommendation_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    eid, suite_name, provider, model, mode, status,
                    json.dumps(scores), overall_score, structured_reliability,
                    avg_latency_ms, total_tokens, estimated_cost_usd,
                    failure_rate, json.dumps(recommendation or {}), now,
                ),
            )
        return {
            "eval_id": eid,
            "suite_name": suite_name,
            "provider": provider,
            "model": model,
            "mode": mode,
            "status": status,
            "scores": scores,
            "overall_score": overall_score,
            "structured_reliability": structured_reliability,
            "avg_latency_ms": avg_latency_ms,
            "total_tokens": total_tokens,
            "estimated_cost_usd": estimated_cost_usd,
            "failure_rate": failure_rate,
            "recommendation": recommendation or {},
            "created_at": now,
        }

    def list_runs(self, limit: int = 25) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM model_eval_runs ORDER BY created_at DESC LIMIT ?;",
                (int(limit),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["scores"] = json.loads(d.pop("scores_json", "{}") or "{}")
            d["recommendation"] = json.loads(d.pop("recommendation_json", "{}") or "{}")
            out.append(d)
        return out


# ---------------------------------------------------------------------------
# 3.3 Google Flow / Veo — Visual Provider Router & Flow Asset Workbench
# ---------------------------------------------------------------------------

class VisualProviderRouter:
    """Routes each scene to Water 4.0 (primary), local vector, licensed asset, or Flow/Veo."""

    FLOW_BENEFIT_CUES = (
        "historical", "ancient", "roman", "egypt", "cinematic", "aerial",
        "cityscape", "storm", "volcano", "ocean", "desert", "character",
        "crowd", "expedition", "reconstruction",
    )
    DIAGRAM_ACCURACY_CUES = (
        "cutaway", "diagram", "graph", "chart", "refraction", "angle",
        "wave", "equation", "circuit", "lattice", "molecule", "layer",
        "cross-section", "timeline", "map",
    )

    @classmethod
    def route_scene(
        cls,
        scene: dict[str, Any],
        *,
        flow_available: bool = False,
        licensed_assets: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Prioritize scientific accuracy & semantic relevance over spectacle."""
        text = " ".join([
            str(scene.get("title") or ""),
            str(scene.get("visual_description") or ""),
            str(scene.get("narration") or scene.get("narration_segment") or ""),
        ]).lower()

        # Check approved licensed/imported asset for this scene first
        snum = int(scene.get("scene_number") or 0)
        for asset in (licensed_assets or []):
            if (
                int(asset.get("scene_number") or -1) == snum
                and asset.get("status") == "APPROVED_FOR_TIMELINE"
                and asset.get("rights_review_status") == "APPROVED"
            ):
                return {
                    "scene_number": snum,
                    "selected_provider": asset.get("provider") or "licensed_asset",
                    "asset_id": asset.get("asset_id"),
                    "reason": "Approved & rights-verified external/Flow asset registered for this scene.",
                }

        # Scientific diagrams / cutaways / precise geometry ALWAYS belong to deterministic Water 4.0
        if any(cue in text for cue in cls.DIAGRAM_ACCURACY_CUES):
            return {
                "scene_number": snum,
                "selected_provider": "water_4_0",
                "reason": "Scientific cutaway/mechanism accuracy prioritized via deterministic Water 4.0 vector renderer.",
            }

        if any(cue in text for cue in cls.FLOW_BENEFIT_CUES):
            if flow_available:
                return {
                    "scene_number": snum,
                    "selected_provider": "flow_veo_workbench",
                    "fallback_provider": "water_4_0",
                    "reason": "Cinematic environmental/historical sequence benefits from optional Flow/Veo asset; falls back cleanly to Water 4.0.",
                }
            return {
                "scene_number": snum,
                "selected_provider": "water_4_0",
                "optional_upgrade": "flow_veo_workbench",
                "reason": "Water 4.0 primary renderer active; optional Flow Asset Workbench brief available for cinematic enhancement.",
            }

        return {
            "scene_number": snum,
            "selected_provider": "water_4_0",
            "reason": "Standard Water 4.0 Cinematic 2D flat-vector documentary composition.",
        }


class FlowAssetWorkbench:
    """User-assisted Google Flow / Veo Asset Workbench with FFprobe validation & Rights registration."""

    def __init__(self, db: DatabaseManager, *, assets_dir: Path, ffprobe_path: str = "ffprobe") -> None:
        self.db = db
        self.assets_dir = Path(assets_dir)
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self.ffprobe_path = ffprobe_path

    def create_scene_brief(
        self,
        *,
        episode_job_id: str,
        scene_number: int,
        topic: str,
        narration: str,
        visual_description: str,
        duration_seconds: float = 5.0,
    ) -> dict[str, Any]:
        """Generate a detailed Flow-ready scene brief & prompt for official Google Flow UI."""
        now = utc_now_iso()
        aid = f"flow_{hashlib.sha1(f'{episode_job_id}:{scene_number}:{now}'.encode('utf-8')).hexdigest()[:10]}"
        prompt = (
            f"Vertical 9:16 illustrated documentary cinematic shot for '{topic}'. "
            f"Visual action: {visual_description}. "
            f"Context: {narration[:220]}. "
            "Style: clean editorial illustrated documentary motion, natural lighting, "
            "scientifically accurate physics, zero embedded text, zero watermarks, smooth subtle camera move."
        )
        spec = {
            "aspect_ratio": "9:16",
            "target_resolution": "720x1280",
            "target_fps": 24,
            "duration_seconds": round(float(duration_seconds), 2),
            "official_tool_url": "https://labs.google/fx/tools/flow",
            "generation_mode": "USER_ASSISTED_OFFICIAL_UI",
        }
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO external_assets (
                    asset_id, episode_job_id, scene_number, provider, asset_type,
                    source_origin, generation_method, prompt_text, spec_json,
                    license_reference, commercial_use_status, attribution_requirements,
                    platform_restrictions, rights_review_status, content_id_risk,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, 'google_flow_veo', 'video_clip', 'Google Flow (Official UI)',
                          'user_assisted_flow_generation', ?, ?,
                          'Google AI Pro / Flow Terms — requires commercial review',
                          'REVIEW_REQUIRED', 'Verify synthetic/AI disclosure requirements',
                          'Review YouTube/Facebook altered/synthetic content policy',
                          'PENDING_REVIEW', 'UNKNOWN', 'BRIEF_CREATED', ?, ?);
                """,
                (aid, episode_job_id, int(scene_number), prompt, json.dumps(spec), now, now),
            )
        return self.get_asset(aid)

    def import_exported_clip(
        self,
        *,
        asset_id: str,
        source_file: Path | str,
        license_reference: str = "Google Flow Official Export",
        commercial_use_status: str = "REVIEW_REQUIRED",
        approve_rights: bool = False,
    ) -> dict[str, Any]:
        """Import a user-exported Flow/Veo clip, validate via FFprobe, and register in Asset Library."""
        src = Path(source_file)
        if not src.is_file() or src.stat().st_size == 0:
            raise FileNotFoundError(f"Exported clip not found or empty: {src}")

        probe = self._probe_video(src)
        if not probe.get("valid"):
            raise ValueError(f"Imported video failed FFprobe validation: {probe.get('error')}")

        dest = self.assets_dir / f"{asset_id}{src.suffix.lower() or '.mp4'}"
        shutil.copy2(src, dest)
        now = utc_now_iso()
        rights_st = "APPROVED" if (approve_rights and commercial_use_status == "CLEARED") else "PENDING_REVIEW"
        asset_st = "APPROVED_FOR_TIMELINE" if rights_st == "APPROVED" else "IMPORTED_PENDING_RIGHTS_REVIEW"

        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE external_assets
                SET file_path = ?, media_probe_json = ?, license_reference = ?,
                    commercial_use_status = ?, rights_review_status = ?,
                    status = ?, updated_at = ?
                WHERE asset_id = ?;
                """,
                (
                    str(dest), json.dumps(probe), license_reference,
                    commercial_use_status, rights_st, asset_st, now, asset_id,
                ),
            )
        return self.get_asset(asset_id)

    def _probe_video(self, path: Path) -> dict[str, Any]:
        try:
            out = subprocess.check_output(
                [self.ffprobe_path, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                timeout=30,
            )
            data = json.loads(out.decode("utf-8"))
            v = next((s for s in (data.get("streams") or []) if s.get("codec_type") == "video"), None)
            if not v:
                return {"valid": False, "error": "No video stream found."}
            w, h = int(v.get("width") or 0), int(v.get("height") or 0)
            dur = float((data.get("format") or {}).get("duration") or 0.0)
            return {
                "valid": w > 0 and h > 0 and dur > 0.1,
                "width": w,
                "height": h,
                "is_vertical_9_16": abs((w / max(1, h)) - (9.0 / 16.0)) <= 0.05,
                "codec": v.get("codec_name"),
                "fps": v.get("avg_frame_rate"),
                "duration_seconds": round(dur, 3),
                "size_bytes": path.stat().st_size,
            }
        except Exception as exc:
            return {"valid": False, "error": str(exc)}

    def get_asset(self, asset_id: str) -> dict[str, Any]:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM external_assets WHERE asset_id = ?;", (asset_id,)).fetchone()
        if not row:
            raise KeyError(f"Asset not found: {asset_id}")
        d = dict(row)
        d["spec"] = json.loads(d.pop("spec_json", "{}") or "{}")
        d["media_probe"] = json.loads(d.pop("media_probe_json", "{}") or "{}")
        return d

    def list_assets(self, *, episode_job_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            if episode_job_id:
                rows = conn.execute(
                    "SELECT * FROM external_assets WHERE episode_job_id = ? ORDER BY scene_number ASC, created_at DESC LIMIT ?;",
                    (episode_job_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM external_assets ORDER BY created_at DESC LIMIT ?;",
                    (int(limit),),
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["spec"] = json.loads(d.pop("spec_json", "{}") or "{}")
            d["media_probe"] = json.loads(d.pop("media_probe_json", "{}") or "{}")
            out.append(d)
        return out


# ---------------------------------------------------------------------------
# 3.4 Google NotebookLM — Research Dossier Export/Import Workbench
# ---------------------------------------------------------------------------

class NotebookLMWorkbench:
    """Compliant NotebookLM Research Dossier export/import workflow.

    Preserves primary scholarly URLs/DOIs and NEVER replaces primary evidence
    or independent fact-checking.
    """

    def __init__(self, db: DatabaseManager, *, dossiers_dir: Path) -> None:
        self.db = db
        self.dossiers_dir = Path(dossiers_dir)
        self.dossiers_dir.mkdir(parents=True, exist_ok=True)

    def export_source_pack(
        self,
        *,
        topic: str,
        pillar: str,
        research: dict[str, Any],
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Export a clean Markdown + JSON scholarly source pack ready for NotebookLM upload."""
        now = utc_now_iso()
        did = f"nlm_exp_{hashlib.sha1(f'{topic}:{now}'.encode('utf-8')).hexdigest()[:10]}"
        sources = [
            {
                "source_id": s.get("source_id"),
                "title": s.get("title"),
                "doi": s.get("doi"),
                "url": s.get("source_url") or s.get("landing_page"),
                "year": s.get("publication_year"),
                "abstract": str(s.get("abstract") or "")[:1200],
            }
            for s in (research.get("scholarly_sources") or [])
            if isinstance(s, dict)
        ]
        md_lines = [
            f"# TerraMind Research Source Pack — {topic}",
            f"- Pillar: {pillar}",
            f"- Exported: {now}",
            "- Policy: Upload to NotebookLM for synthesis & question exploration ONLY. Primary evidence & Fact Checker remain authoritative.",
            "",
            "## Primary Scholarly Sources",
        ]
        for idx, s in enumerate(sources, start=1):
            md_lines.append(f"### {idx}. {s.get('title') or s.get('source_id')}")
            md_lines.append(f"- Source ID: `{s.get('source_id')}`")
            if s.get("doi"):
                md_lines.append(f"- DOI: {s['doi']}")
            if s.get("url"):
                md_lines.append(f"- URL: {s['url']}")
            if s.get("abstract"):
                md_lines.append(f"\n{s['abstract']}\n")

        md_path = self.dossiers_dir / f"{did}.md"
        md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO research_dossiers (
                    dossier_id, topic, pillar, job_id, direction, source_tool,
                    summary_text, primary_sources_json, notes_json, file_path,
                    replaces_fact_check, created_at
                ) VALUES (?, ?, ?, ?, 'EXPORT', 'notebooklm', ?, ?, '[]', ?, 0, ?);
                """,
                (
                    did, topic, pillar, job_id,
                    f"Exported {len(sources)} primary scholarly source(s) for NotebookLM synthesis.",
                    json.dumps(sources), str(md_path), now,
                ),
            )
        return self.get_dossier(did)

    def import_dossier(
        self,
        *,
        topic: str,
        pillar: str,
        summary_text: str,
        primary_sources: list[dict[str, Any]],
        notes: list[str] | None = None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Import a NotebookLM research summary while requiring retained primary source references."""
        if not primary_sources:
            raise ValueError(
                "NotebookLM dossier import requires at least one retained primary source reference "
                "(NotebookLM summaries cannot replace primary scholarly evidence)."
            )
        now = utc_now_iso()
        did = f"nlm_imp_{hashlib.sha1(f'{topic}:{now}'.encode('utf-8')).hexdigest()[:10]}"
        json_path = self.dossiers_dir / f"{did}.json"
        write_json(json_path, {
            "dossier_id": did,
            "topic": topic,
            "pillar": pillar,
            "summary_text": summary_text,
            "primary_sources": primary_sources,
            "notes": notes or [],
            "replaces_fact_check": False,
            "imported_at": now,
        })
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO research_dossiers (
                    dossier_id, topic, pillar, job_id, direction, source_tool,
                    summary_text, primary_sources_json, notes_json, file_path,
                    replaces_fact_check, created_at
                ) VALUES (?, ?, ?, ?, 'IMPORT', 'notebooklm', ?, ?, ?, ?, 0, ?);
                """,
                (
                    did, topic, pillar, job_id, summary_text,
                    json.dumps(primary_sources), json.dumps(notes or []),
                    str(json_path), now,
                ),
            )
        return self.get_dossier(did)

    def get_dossier(self, dossier_id: str) -> dict[str, Any]:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM research_dossiers WHERE dossier_id = ?;", (dossier_id,)).fetchone()
        if not row:
            raise KeyError(f"Dossier not found: {dossier_id}")
        d = dict(row)
        d["primary_sources"] = json.loads(d.pop("primary_sources_json", "[]") or "[]")
        d["notes"] = json.loads(d.pop("notes_json", "[]") or "[]")
        d["replaces_fact_check"] = False
        return d

    def list_dossiers(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM research_dossiers ORDER BY created_at DESC LIMIT ?;",
                (int(limit),),
            ).fetchall()
        return [
            {
                **dict(r),
                "primary_sources": json.loads(r["primary_sources_json"] or "[]"),
                "notes": json.loads(r["notes_json"] or "[]"),
                "replaces_fact_check": False,
            }
            for r in rows
        ]


# ---------------------------------------------------------------------------
# 3.5 Google Jules — Official REST API Engineering Client
# ---------------------------------------------------------------------------

class JulesClient:
    """Official Google Jules REST API adapter (https://jules.googleapis.com/v1alpha).

    Strictly scoped to engineering review, bug investigation, and test/refactor
    proposals. Never executes git push/commit/reset or bypasses protected invariants.
    """

    BASE_URL = "https://jules.googleapis.com/v1alpha"
    FORBIDDEN_PROMPT_ACTIONS = ("git push", "git reset --hard", "disable fact checker", "bypass quality gate", "auto-publish")

    def __init__(
        self,
        *,
        api_key: str | None = None,
        resource_center: GoogleResourceCenter | None = None,
    ) -> None:
        self.resource_center = resource_center
        self._api_key = (
            api_key
            or os.environ.get("JULES_API_KEY", "").strip()
            or (resource_center._get_env_value("JULES_API_KEY") if resource_center else "")
        )

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def list_sessions(self) -> dict[str, Any]:
        if not self.is_configured():
            return {
                "status": "AUTH_REQUIRED",
                "sessions": [],
                "message": "Set JULES_API_KEY (generated at https://jules.google.com/settings) in .env to list Jules sessions.",
            }
        req = urllib.request.Request(
            f"{self.BASE_URL}/sessions",
            headers={"x-goog-api-key": self._api_key, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=12.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return {"status": "AVAILABLE", "sessions": data.get("sessions") or [], "raw": data}
        except urllib.error.HTTPError as exc:
            if self.resource_center:
                self.resource_center.record_error_status("jules", http_code=exc.code, error_message=str(exc.reason))
            return {"status": "AUTH_REQUIRED" if exc.code in (401, 403) else "ERROR", "http_code": exc.code, "sessions": [], "message": str(exc)}
        except Exception as exc:
            return {"status": "UNAVAILABLE", "sessions": [], "message": str(exc)}

    def create_review_session(self, *, source_repo: str, title: str, prompt: str) -> dict[str, Any]:
        low = prompt.lower()
        for bad in self.FORBIDDEN_PROMPT_ACTIONS:
            if bad in low:
                raise PermissionError(f"Blocked Jules engineering prompt violating safety guardrail: '{bad}'")
        if not self.is_configured():
            return {
                "status": "AUTH_REQUIRED",
                "message": "Set JULES_API_KEY in .env to launch an official Jules code-review session.",
                "official_setup_url": "https://jules.google.com/settings",
            }
        body = json.dumps({
            "prompt": (
                f"{prompt}\n\nSAFETY CONSTRAINTS: Proposal/review only. "
                "Never weaken scientific verification, quality gates, or human approvals."
            ),
            "title": title[:120],
            "sourceContext": {"source": source_repo},
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{self.BASE_URL}/sessions",
            data=body,
            method="POST",
            headers={
                "x-goog-api-key": self._api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if self.resource_center:
                    self.resource_center.record_usage("jules", requests_delta=1.0)
                return {"status": "CREATED", "session": data}
        except urllib.error.HTTPError as exc:
            if self.resource_center:
                self.resource_center.record_error_status("jules", http_code=exc.code, error_message=str(exc.reason))
            return {"status": "ERROR", "http_code": exc.code, "message": str(exc)}


# ---------------------------------------------------------------------------
# 3.6 Google Colab — Experimental Compute Notebook Generator & Artifact Importer
# ---------------------------------------------------------------------------

class ColabWorkbench:
    """Generates valid nbformat 4.5 Colab notebooks & imports JSON experiment results."""

    def __init__(self, *, work_dir: Path) -> None:
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)

    def generate_experiment_notebook(
        self,
        *,
        experiment_name: str,
        experiment_type: str = "model_benchmark",
        dataset: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create a standalone .ipynb ready to upload to Google Colab (no local runtime dependency)."""
        now = utc_now_iso()
        slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in experiment_name.lower()).strip("_")[:40] or "exp"
        nb_path = self.work_dir / f"terramind_colab_{slug}.ipynb"
        sample_data = dataset or STANDARD_EVAL_TASKS

        nb = {
            "nbformat": 4,
            "nbformat_minor": 5,
            "metadata": {
                "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                "colab": {"name": nb_path.name, "provenance": []},
            },
            "cells": [
                {
                    "cell_type": "markdown",
                    "metadata": {},
                    "source": [
                        f"# TerraMind Experimental Compute — {experiment_name}\n",
                        f"- Type: `{experiment_type}`\n",
                        f"- Generated: `{now}`\n",
                        "- Note: Offline experimental compute only. Local TerraMind production never depends on Colab runtime availability.\n",
                    ],
                },
                {
                    "cell_type": "code",
                    "execution_count": None,
                    "metadata": {},
                    "outputs": [],
                    "source": [
                        "import json, time\n",
                        f"EXPERIMENT_NAME = {json.dumps(experiment_name)}\n",
                        f"EXPERIMENT_TYPE = {json.dumps(experiment_type)}\n",
                        f"DATASET = {json.dumps(sample_data, indent=2)}\n",
                        "results = {'experiment_name': EXPERIMENT_NAME, 'experiment_type': EXPERIMENT_TYPE, 'task_count': len(DATASET), 'metrics': {}, 'generated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n",
                        "with open('terramind_colab_result.json', 'w') as f:\n",
                        "    json.dump(results, f, indent=2)\n",
                        "print('Saved terramind_colab_result.json for import back into TerraMind Screening Room.')\n",
                    ],
                },
            ],
        }
        write_json(nb_path, nb)
        return {
            "notebook_path": str(nb_path),
            "experiment_name": experiment_name,
            "experiment_type": experiment_type,
            "official_url": "https://colab.research.google.com/",
            "ephemeral_runtime_warning": "Colab runtimes and GPU allocations are ephemeral; upload exported JSON back into TerraMind.",
            "generated_at": now,
        }

    def import_result_artifact(self, artifact_path: Path | str) -> dict[str, Any]:
        src = Path(artifact_path)
        if not src.is_file():
            raise FileNotFoundError(f"Colab result artifact not found: {src}")
        data = json.loads(src.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "experiment_name" not in data:
            raise ValueError("Invalid Colab result JSON: missing 'experiment_name'.")
        dest = self.work_dir / f"imported_{src.name}"
        write_json(dest, data)
        return {"status": "IMPORTED", "stored_path": str(dest), "result": data}


# ---------------------------------------------------------------------------
# Modular Visual Generation Adapter Layer (Mandate Sections 8.2 & 9.2)
# ---------------------------------------------------------------------------


class VisualGenerationAdapter:
    """Modular adapter interface isolating visual engines from TerraMind's core pipeline."""

    adapter_id: str = "abstract"
    supports_public_api: bool = False
    requires_paid_billing: bool = False

    def capabilities(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "supports_public_api": self.supports_public_api,
            "requires_paid_billing": self.requires_paid_billing,
        }

    def prepare_scene(self, scene: dict[str, Any], *, context: dict[str, Any] | None = None) -> dict[str, Any]:
        raise NotImplementedError


class Water40Adapter(VisualGenerationAdapter):
    """Primary local deterministic 2D vector explainer renderer (zero external API cost)."""

    adapter_id = "water_4_0"
    supports_public_api = False
    requires_paid_billing = False

    def prepare_scene(self, scene: dict[str, Any], *, context: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "status": "READY_LOCAL",
            "adapter_id": self.adapter_id,
            "scene_number": int(scene.get("scene_number") or 0),
            "render_mode": "deterministic_local_2d",
            "estimated_cost_usd": 0.0,
        }


class OpenverseLicensedAdapter(VisualGenerationAdapter):
    """Optional Creative Commons / Public Domain archival asset adapter via Openverse API v1."""

    adapter_id = "openverse_licensed"
    supports_public_api = True
    requires_paid_billing = False

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def prepare_scene(self, scene: dict[str, Any], *, context: dict[str, Any] | None = None) -> dict[str, Any]:
        from integrations.openverse_client import OpenverseClient

        client = self._client or OpenverseClient()
        query = str(scene.get("visual_description") or scene.get("title") or "").strip()[:120]
        res = client.search_images(query, page_size=4, commercial_only=True)
        return {
            "status": res.get("status", "UNAVAILABLE"),
            "adapter_id": self.adapter_id,
            "scene_number": int(scene.get("scene_number") or 0),
            "query": query,
            "candidates": res.get("results") or [],
            "fallback_adapter": "water_4_0",
            "error": res.get("error"),
        }


class ManualFlowWorkbenchAdapter(VisualGenerationAdapter):
    """User-assisted official Google Flow web UI adapter (Flow has NO official public REST API)."""

    adapter_id = "google_flow_manual_ui"
    supports_public_api = False
    requires_paid_billing = False

    def __init__(self, workbench: FlowAssetWorkbench) -> None:
        self.workbench = workbench

    def prepare_scene(self, scene: dict[str, Any], *, context: dict[str, Any] | None = None) -> dict[str, Any]:
        ctx = context or {}
        brief = self.workbench.create_scene_brief(
            episode_job_id=str(ctx.get("job_id") or "unspecified_job"),
            scene_number=int(scene.get("scene_number") or 1),
            topic=str(ctx.get("topic") or scene.get("title") or "TerraMind Topic"),
            narration=str(scene.get("narration") or scene.get("narration_segment") or ""),
            visual_description=str(scene.get("visual_description") or ""),
            duration_seconds=float(scene.get("duration_seconds") or 5.0),
        )
        return {
            "status": "MANUAL_WORKFLOW_REQUIRED",
            "adapter_id": self.adapter_id,
            "official_tool_url": "https://labs.google/fx/tools/flow",
            "public_api_available": False,
            "note": (
                "Google Flow is a consumer web application without an official public REST API. "
                "Generate the clip manually in Flow and import via FlowAssetWorkbench.import_exported_clip()."
            ),
            "brief": brief,
            "fallback_adapter": "water_4_0",
        }


class VeoOfficialApiAdapter(VisualGenerationAdapter):
    """Official Google Veo 3.1 API adapter (Vertex AI & Gemini API) — strictly gated behind explicit auth & budget."""

    adapter_id = "gemini_veo_official_api"
    supports_public_api = True
    requires_paid_billing = True

    def __init__(
        self,
        resource_center: GoogleResourceCenter | None = None,
        *,
        model: str = "veo-3.1-generate-001",
        settings: dict[str, Any] | None = None,
    ) -> None:
        self.resource_center = resource_center
        self.model = model
        self.settings = settings

    def build_provider(self) -> Any:
        from integrations.veo_provider import GoogleVeoProvider, VeoConfig

        cfg = VeoConfig.from_env(settings=self.settings, resource_center=self.resource_center)
        if self.model:
            cfg.model = self.model
        return GoogleVeoProvider(cfg)

    def check_live_readiness(self) -> dict[str, Any]:
        return self.build_provider().check_live_readiness()

    def create_orchestrator(self, job_dir: Path, *, job_id: str | None = None) -> Any:
        from integrations.veo_provider import SceneGenerationOrchestrator

        return SceneGenerationOrchestrator(job_dir, provider=self.build_provider(), job_id=job_id)

    def prepare_scene(self, scene: dict[str, Any], *, context: dict[str, Any] | None = None) -> dict[str, Any]:
        provider = self.build_provider()
        readiness = provider.check_live_readiness()
        key = (
            self.resource_center._get_env_value("GEMINI_API_KEY")
            if self.resource_center is not None
            else os.environ.get("GEMINI_API_KEY", "").strip()
        )
        if not key and not readiness["vertex_ai_configured"]:
            return {
                "status": "AUTH_REQUIRED",
                "adapter_id": self.adapter_id,
                "model": self.model,
                "reason": "Neither GEMINI_API_KEY nor Google Cloud Vertex AI credentials are configured.",
                "readiness": readiness,
                "fallback_adapter": "water_4_0",
            }
        paid_ok = bool(readiness["paid_api_authorized"])
        if not paid_ok:
            return {
                "status": "BILLING_AUTHORIZATION_REQUIRED",
                "adapter_id": self.adapter_id,
                "model": self.model,
                "reason": (
                    "Official Google Veo 3.1 video generation is Paid Tier Only ($0.10-$0.40/s). "
                    "Blocked automatically until paid_api_authorized=True and TERRAMIND_VIDEO_MAX_COST_USD > 0 are enabled."
                ),
                "readiness": readiness,
                "fallback_adapter": "water_4_0",
            }
        surface = readiness["active_surface"]
        eff_model = provider.select_model(preview=False, surface=surface)
        submit_url, _ = provider._endpoint_urls(eff_model, surface)
        return {
            "status": "AUTHORIZED_NOT_DISPATCHED",
            "adapter_id": self.adapter_id,
            "model": eff_model,
            "surface": surface,
            "scene_number": int(scene.get("scene_number") or 0),
            "endpoint": submit_url,
            "readiness": readiness,
            "reason": "Paid billing authorization verified; use SceneGenerationOrchestrator.run_episode() with approved budget to dispatch.",
            "fallback_adapter": "water_4_0",
        }
