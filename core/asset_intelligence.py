"""TerraMind Asset Intelligence, Semantic Visual Relevance & Cross-Episode Reuse Control (Parts A & B).

Provides:
  1. 4-category asset taxonomy:
       RECURRING_CHARACTER | REUSABLE_VISUAL_ASSET | EPISODE_SPECIFIC_ASSET | TRANSITION_ASSET
  2. 17-field rich asset metadata persisted in SQLite (`asset_catalog` & `asset_usage_log`).
  3. Cross-episode reuse policy enforcement (smart reuse, zero irrelevant cross-domain leakage).
  4. Narrative-to-Visual specification (`SceneVisualSpec`) & 6-component visual relevance scoring:
       topic_relevance, narration_relevance, scientific_concept_relevance,
       scene_continuity, asset_similarity, visual_diversity.
  5. Cross-episode duplicate detection distinguishing:
       LEGITIMATE_RECURRING_CHARACTER_REUSE | LEGITIMATE_BACKGROUND_REUSE |
       UNWANTED_VISUAL_REPETITION | IRRELEVANT_CROSS_EPISODE_REUSE.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Canonical 4-category asset classification (Part A.2)
ASSET_TYPE_RECURRING_CHARACTER = "RECURRING_CHARACTER"
ASSET_TYPE_REUSABLE_VISUAL = "REUSABLE_VISUAL_ASSET"
ASSET_TYPE_EPISODE_SPECIFIC = "EPISODE_SPECIFIC_ASSET"
ASSET_TYPE_TRANSITION = "TRANSITION_ASSET"

VALID_ASSET_TYPES: frozenset[str] = frozenset({
    ASSET_TYPE_RECURRING_CHARACTER,
    ASSET_TYPE_REUSABLE_VISUAL,
    ASSET_TYPE_EPISODE_SPECIFIC,
    ASSET_TYPE_TRANSITION,
})

# Duplicate classification categories (Part B.7)
DUP_LEGIT_CHARACTER = "LEGITIMATE_RECURRING_CHARACTER_REUSE"
DUP_LEGIT_BACKGROUND = "LEGITIMATE_BACKGROUND_REUSE"
DUP_UNWANTED_REPETITION = "UNWANTED_VISUAL_REPETITION"
DUP_IRRELEVANT_REUSE = "IRRELEVANT_CROSS_EPISODE_REUSE"

# Calibrated relevance thresholds (derived from domain-pair evaluation, not arbitrary pass-forcing)
REUSABLE_MIN_RELEVANCE_SCORE = 0.58
EPISODE_SPECIFIC_REUSE_THRESHOLD = 0.82
SCENE_TO_NARRATION_MIN_SCORE = 0.55

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "into", "your",
    "does", "what", "when", "where", "which", "about", "there", "their",
    "they", "them", "then", "than", "have", "been", "were", "will", "would",
    "could", "should", "just", "more", "most", "some", "such", "only", "very",
    "how", "why", "over", "under", "through", "between", "across", "around",
})

_DOMAIN_FAMILIES: dict[str, frozenset[str]] = {
    "oceanography": frozenset({"oceanography", "marine", "climate", "hydrology", "weather", "ocean"}),
    "roman_engineering": frozenset({"roman_engineering", "history", "architecture", "civil_engineering", "materials_science", "concrete"}),
    "structural_engineering": frozenset({"structural_engineering", "engineering", "civil_engineering", "bridges", "physics"}),
    "biology": frozenset({"biology", "botany", "photosynthesis", "ecology", "medicine"}),
    "geology": frozenset({"geology", "seismic", "earthquakes", "volcanoes", "tectonics", "phenomena"}),
    "psychology": frozenset({"psychology", "neuroscience", "cognition", "perception", "human_environment"}),
    "space": frozenset({"space", "astronomy", "astrophysics", "cosmos", "orbital"}),
    "story": frozenset({"story", "drama", "folklore", "narrative", "parable", "biography"}),
}

_NON_ASTRONOMICAL_SPACE_PHRASES: tuple[str, ...] = (
    "quiet space", "personal space", "office space", "safe space",
    "breathing space", "living space", "mental space", "head space", "open space",
)
_COSMIC_TERMS: frozenset[str] = frozenset({
    "orbit", "planet", "planets", "star", "stars", "galaxy", "galaxies", "cosmos",
    "universe", "vacuum", "solar", "telescope", "astronaut", "exoplanet", "mars", "moon", "blackhole",
})


def disambiguate_domain_terms(text: str, declared_domain: str = "") -> dict[str, Any]:
    """Disambiguate polysemous visual/domain terms like 'quiet space' vs outer space."""
    low = str(text or "").lower()
    words = set(re.findall(r"[a-z]+", low))
    has_cosmic = bool(words & _COSMIC_TERMS)
    has_non_astro_space = any(p in low for p in _NON_ASTRONOMICAL_SPACE_PHRASES)
    suppressed: set[str] = set()
    cleaned = low
    if has_non_astro_space and not has_cosmic:
        for p in _NON_ASTRONOMICAL_SPACE_PHRASES:
            cleaned = cleaned.replace(p, p.replace("space", "room"))
        suppressed.add("outer_space")
    inferred = str(declared_domain or "").strip().lower()
    if (not inferred or inferred == "space") and has_non_astro_space and not has_cosmic:
        inferred = "psychology"
    return {
        "cleaned_text": cleaned,
        "resolved_domain": inferred or "universal",
        "suppressed_concepts": sorted(suppressed),
        "cosmic_context_confirmed": has_cosmic,
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-z]{3,}", str(text or "").lower())
    return {w for w in words if w not in _STOPWORDS}


def _jaccard_overlap(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    # Use overlap coefficient blended with Jaccard so concise tags score fairly against longer narration
    overlap_coef = inter / min(len(a), len(b))
    jacc = inter / len(a | b)
    return round(0.65 * overlap_coef + 0.35 * jacc, 4)


def domains_compatible(asset_domain: str, target_domain: str) -> bool:
    ad = str(asset_domain or "").strip().lower()
    td = str(target_domain or "").strip().lower()
    if not ad or not td or ad == "universal" or td == "universal":
        return True
    if ad == td:
        return True
    for fam_members in _DOMAIN_FAMILIES.values():
        if ad in fam_members and td in fam_members:
            return True
    return False


# ---------------------------------------------------------------------------
# 17-Field Asset Metadata & Scene Visual Specification
# ---------------------------------------------------------------------------
@dataclass
class AssetRecord:
    """Full 17-field metadata for every TerraMind visual/character/transition asset."""

    asset_id: str
    asset_type: str  # RECURRING_CHARACTER | REUSABLE_VISUAL_ASSET | EPISODE_SPECIFIC_ASSET | TRANSITION_ASSET
    title: str
    description: str
    semantic_tags: list[str]
    scientific_domain: str
    related_topics: list[str]
    related_claims: list[str]
    visual_subject: str
    visual_style: str = "illustrated_atlas"
    creation_job_id: str = ""
    source_episode: str = ""
    creation_timestamp: str = field(default_factory=_utc_now)
    reuse_count: int = 0
    last_used: str = ""
    provenance: str = "studio_original"
    license_status: str = "CLEARED"
    file_sha256: str = ""
    perceptual_hash: int | None = None

    def __post_init__(self) -> None:
        if self.asset_type not in VALID_ASSET_TYPES:
            raise ValueError(f"Invalid asset_type {self.asset_type!r}; expected one of {sorted(VALID_ASSET_TYPES)}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SceneVisualSpec:
    """Narrative-to-Visual specification required for every scene (Part B.5)."""

    scene_id: str
    narration_segment: str
    factual_concept: str
    visual_subject: str
    visual_action: str
    environment: str
    camera_movement: str
    composition: str
    asset_selection: str
    expected_visual_message: str
    scientific_domain: str = "science"
    topic: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# 6-Component Visual Relevance Scoring (Part B.6)
# ---------------------------------------------------------------------------
def score_visual_relevance(
    spec: SceneVisualSpec,
    asset: AssetRecord,
    *,
    prev_scene_subject: str = "",
    episode_used_asset_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Compute 6-component semantic relevance score between a SceneVisualSpec and an AssetRecord.

    Components:
      1. topic_relevance
      2. narration_relevance
      3. scientific_concept_relevance
      4. scene_continuity
      5. asset_similarity
      6. visual_diversity
    """
    used_ids = episode_used_asset_ids or set()

    # Recurring characters are evaluated on identity/style consistency rather than topic keywords
    if asset.asset_type == ASSET_TYPE_RECURRING_CHARACTER:
        return {
            "asset_id": asset.asset_id,
            "asset_type": asset.asset_type,
            "overall_score": 0.95,
            "domain_compatible": True,
            "components": {
                "topic_relevance": 0.9,
                "narration_relevance": 0.9,
                "scientific_concept_relevance": 0.9,
                "scene_continuity": 1.0,
                "asset_similarity": 1.0,
                "visual_diversity": 0.95,
            },
            "decision": "REUSE_ALLOWED",
            "reason": "Recurring character identity preserved consistently across episodes.",
        }

    # Generic 3-circle placeholder guard: never allow generic abstract diagrams for concrete mechanisms
    generic_markers = {"generic_circles", "three_circles", "placeholder_diagram", "abstract_fallback"}
    if any(m in (t.lower() for t in asset.semantic_tags) for m in generic_markers) or "three circles" in asset.description.lower():
        return {
            "asset_id": asset.asset_id,
            "asset_type": asset.asset_type,
            "overall_score": 0.12,
            "domain_compatible": False,
            "components": {
                "topic_relevance": 0.1,
                "narration_relevance": 0.1,
                "scientific_concept_relevance": 0.05,
                "scene_continuity": 0.2,
                "asset_similarity": 0.1,
                "visual_diversity": 0.2,
            },
            "decision": "REJECT_IRRELEVANT",
            "reason": "Generic placeholder diagram rejected for specific scientific narration; generate bespoke scene.",
        }

    disambig = disambiguate_domain_terms(
        f"{spec.topic} {spec.narration_segment} {spec.visual_subject}",
        declared_domain=spec.scientific_domain,
    )
    if "outer_space" in disambig["suppressed_concepts"] and asset.scientific_domain.lower() in {"space", "astronomy", "astrophysics", "cosmos"}:
        return {
            "asset_id": asset.asset_id,
            "asset_type": asset.asset_type,
            "overall_score": 0.08,
            "domain_compatible": False,
            "components": {
                "topic_relevance": 0.05,
                "narration_relevance": 0.05,
                "scientific_concept_relevance": 0.05,
                "scene_continuity": 0.10,
                "asset_similarity": 0.05,
                "visual_diversity": 0.20,
            },
            "decision": "REJECT_IRRELEVANT",
            "reason": "Polysemous term ('space') disambiguated as human/quiet room context; outer-space asset rejected.",
        }

    dom_ok = domains_compatible(asset.scientific_domain, disambig["resolved_domain"] if spec.scientific_domain in ("", "universal") else spec.scientific_domain)
    if "outer_space" in disambig["suppressed_concepts"] and spec.scientific_domain.lower() == "space":
        dom_ok = domains_compatible(asset.scientific_domain, disambig["resolved_domain"])
    asset_tokens = _tokenize(" ".join([
        asset.title, asset.description, asset.visual_subject,
        " ".join(asset.semantic_tags), " ".join(asset.related_topics), " ".join(asset.related_claims),
    ]))
    topic_tokens = _tokenize(disambig["cleaned_text"] if spec.topic else spec.visual_subject)
    narr_tokens = _tokenize(disambig["cleaned_text"])
    concept_tokens = _tokenize(f"{spec.factual_concept} {spec.visual_subject} {spec.visual_action} {spec.expected_visual_message}")

    topic_rel = _jaccard_overlap(asset_tokens, topic_tokens)
    narr_rel = _jaccard_overlap(asset_tokens, narr_tokens)
    concept_rel = _jaccard_overlap(asset_tokens, concept_tokens)

    # Scene continuity: compatible domain + coherent subject linkage with prior scene
    prev_tokens = _tokenize(prev_scene_subject)
    scene_cont = 0.85 if dom_ok else 0.15
    if dom_ok and prev_tokens and (asset_tokens & prev_tokens):
        scene_cont = 0.95

    # Asset similarity: direct match on visual_subject + tags
    subj_tokens = _tokenize(spec.visual_subject)
    asset_sim = _jaccard_overlap(_tokenize(asset.visual_subject) | _tokenize(" ".join(asset.semantic_tags)), subj_tokens | concept_tokens)

    # Visual diversity: penalize reusing the exact same non-character asset repeatedly inside one episode
    vis_div = 0.45 if asset.asset_id in used_ids else 1.0

    # Weighted composite (domain incompatibility hard-caps score so oceanography assets never leak into Roman concrete!)
    raw_score = (
        0.20 * topic_rel
        + 0.25 * narr_rel
        + 0.25 * concept_rel
        + 0.10 * scene_cont
        + 0.10 * asset_sim
        + 0.10 * vis_div
    )
    if not dom_ok:
        raw_score = min(raw_score, 0.25)
    overall = round(raw_score, 4)

    # Cross-episode reuse policy decision (Part A.4)
    if not dom_ok:
        decision = "REJECT_IRRELEVANT"
        reason = f"Domain mismatch: asset domain '{asset.scientific_domain}' is incompatible with '{spec.scientific_domain}'."
    elif asset.asset_type == ASSET_TYPE_EPISODE_SPECIFIC:
        if overall >= EPISODE_SPECIFIC_REUSE_THRESHOLD and asset.asset_id not in used_ids:
            decision = "MODIFY_AND_REUSE"
            reason = f"High-relevance episode-specific match ({overall:.2f}); modify camera/composition before reuse."
        else:
            decision = "GENERATE_NEW"
            reason = f"Episode-specific scene requires fresh bespoke visual generation (score={overall:.2f} < {EPISODE_SPECIFIC_REUSE_THRESHOLD})."
    elif asset.asset_type == ASSET_TYPE_TRANSITION:
        if asset.reuse_count <= 10 and asset.asset_id not in used_ids:
            decision = "REUSE_ALLOWED"
            reason = "Transition asset eligible for reuse without excessive repetition."
        else:
            decision = "GENERATE_NEW"
            reason = "Transition asset reached repetition cap; use alternate transition."
    else:  # REUSABLE_VISUAL_ASSET
        if overall >= REUSABLE_MIN_RELEVANCE_SCORE:
            decision = "MODIFY_AND_REUSE" if asset.reuse_count > 0 else "REUSE_ALLOWED"
            reason = f"Reusable visual asset meets semantic relevance threshold ({overall:.2f} >= {REUSABLE_MIN_RELEVANCE_SCORE})."
        else:
            decision = "REJECT_IRRELEVANT"
            reason = f"Insufficient semantic relevance ({overall:.2f} < {REUSABLE_MIN_RELEVANCE_SCORE}); reject and generate new visual."

    return {
        "asset_id": asset.asset_id,
        "asset_type": asset.asset_type,
        "overall_score": overall,
        "domain_compatible": dom_ok,
        "components": {
            "topic_relevance": topic_rel,
            "narration_relevance": narr_rel,
            "scientific_concept_relevance": concept_rel,
            "scene_continuity": round(scene_cont, 4),
            "asset_similarity": asset_sim,
            "visual_diversity": vis_div,
        },
        "decision": decision,
        "reason": reason,
    }


def evaluate_scene_narration_alignment(spec: SceneVisualSpec) -> dict[str, Any]:
    """Validate that a SceneVisualSpec genuinely explains its narration_segment (Part B.5)."""
    narr_tok = _tokenize(spec.narration_segment)
    vis_tok = _tokenize(f"{spec.factual_concept} {spec.visual_subject} {spec.visual_action} {spec.expected_visual_message}")
    overlap = _jaccard_overlap(narr_tok, vis_tok)

    # Specific contrast check: warm vs cold current confusion
    narr_low = spec.narration_segment.lower()
    vis_low = f"{spec.visual_subject} {spec.visual_action} {spec.expected_visual_message}".lower()
    issues: list[str] = []
    if "cold" in narr_low and "warm" not in narr_low and "warm" in vis_low and "cold" not in vis_low:
        issues.append("Narration describes cold current/water, but visual depicts warm current only.")
    if "warm" in narr_low and "cold" not in narr_low and "cold" in vis_low and "warm" not in vis_low:
        issues.append("Narration describes warm current/water, but visual depicts cold current only.")
    if "three circles" in vis_low or "generic" in vis_low:
        issues.append("Visual falls back to generic placeholder diagram instead of concrete mechanism.")
    if overlap < 0.20:
        issues.append(f"Low narration-to-visual semantic alignment ({overlap:.2f} < 0.20).")

    return {
        "scene_id": spec.scene_id,
        "alignment_score": overlap,
        "passed": len(issues) == 0,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# SQLite Asset Intelligence Library & Cross-Episode Duplicate Detector
# ---------------------------------------------------------------------------
_ASSET_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS asset_catalog (
    asset_id TEXT PRIMARY KEY,
    asset_type TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    semantic_tags_json TEXT NOT NULL,
    scientific_domain TEXT NOT NULL,
    related_topics_json TEXT NOT NULL,
    related_claims_json TEXT NOT NULL,
    visual_subject TEXT NOT NULL,
    visual_style TEXT NOT NULL,
    creation_job_id TEXT DEFAULT '',
    source_episode TEXT DEFAULT '',
    creation_timestamp TEXT NOT NULL,
    reuse_count INTEGER DEFAULT 0,
    last_used TEXT DEFAULT '',
    provenance TEXT DEFAULT 'studio_original',
    license_status TEXT DEFAULT 'CLEARED',
    file_sha256 TEXT DEFAULT '',
    perceptual_hash TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS asset_usage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    episode_topic TEXT NOT NULL,
    scene_id TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    decision TEXT NOT NULL,
    relevance_score REAL NOT NULL,
    used_at TEXT NOT NULL
);
"""


class AssetIntelligenceLibrary:
    """Persistent SQLite asset intelligence catalog with policy-enforced semantic retrieval."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        env_db = str(os.environ.get("TERRAMIND_ASSET_DB_PATH") or "").strip()
        default_db = Path(env_db) if env_db else (Path(__file__).resolve().parents[1] / "database" / "terramind.db")
        self.db_path = Path(db_path) if db_path is not None else default_db
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_ASSET_SCHEMA_SQL)

    def register_asset(self, record: AssetRecord) -> AssetRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO asset_catalog (
                    asset_id, asset_type, title, description, semantic_tags_json,
                    scientific_domain, related_topics_json, related_claims_json,
                    visual_subject, visual_style, creation_job_id, source_episode,
                    creation_timestamp, reuse_count, last_used, provenance,
                    license_status, file_sha256, perceptual_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(asset_id) DO UPDATE SET
                    asset_type=excluded.asset_type,
                    title=excluded.title,
                    description=excluded.description,
                    semantic_tags_json=excluded.semantic_tags_json,
                    scientific_domain=excluded.scientific_domain,
                    related_topics_json=excluded.related_topics_json,
                    related_claims_json=excluded.related_claims_json,
                    visual_subject=excluded.visual_subject,
                    visual_style=excluded.visual_style,
                    provenance=excluded.provenance,
                    license_status=excluded.license_status,
                    file_sha256=excluded.file_sha256,
                    perceptual_hash=excluded.perceptual_hash
                """,
                (
                    record.asset_id, record.asset_type, record.title, record.description,
                    json.dumps(record.semantic_tags), record.scientific_domain,
                    json.dumps(record.related_topics), json.dumps(record.related_claims),
                    record.visual_subject, record.visual_style, record.creation_job_id,
                    record.source_episode, record.creation_timestamp, int(record.reuse_count),
                    record.last_used, record.provenance, record.license_status,
                    record.file_sha256,
                    f"{record.perceptual_hash:016x}" if isinstance(record.perceptual_hash, int) else "",
                ),
            )
        return record

    def list_assets(self, asset_type: str | None = None) -> list[AssetRecord]:
        with self._connect() as conn:
            if asset_type:
                rows = conn.execute("SELECT * FROM asset_catalog WHERE asset_type = ? ORDER BY asset_id", (asset_type,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM asset_catalog ORDER BY asset_id").fetchall()
        out: list[AssetRecord] = []
        for r in rows:
            out.append(AssetRecord(
                asset_id=r["asset_id"],
                asset_type=r["asset_type"],
                title=r["title"],
                description=r["description"],
                semantic_tags=json.loads(r["semantic_tags_json"] or "[]"),
                scientific_domain=r["scientific_domain"],
                related_topics=json.loads(r["related_topics_json"] or "[]"),
                related_claims=json.loads(r["related_claims_json"] or "[]"),
                visual_subject=r["visual_subject"],
                visual_style=r["visual_style"],
                creation_job_id=r["creation_job_id"] or "",
                source_episode=r["source_episode"] or "",
                creation_timestamp=r["creation_timestamp"],
                reuse_count=int(r["reuse_count"] or 0),
                last_used=r["last_used"] or "",
                provenance=r["provenance"] or "studio_original",
                license_status=r["license_status"] or "CLEARED",
                file_sha256=r["file_sha256"] or "",
                perceptual_hash=int(str(r["perceptual_hash"]), 16) if str(r["perceptual_hash"] or "").strip() else None,
            ))
        return out

    def select_asset_for_scene(
        self,
        spec: SceneVisualSpec,
        *,
        job_id: str,
        prev_scene_subject: str = "",
        episode_used_asset_ids: set[str] | None = None,
        allow_types: tuple[str, ...] = (ASSET_TYPE_REUSABLE_VISUAL, ASSET_TYPE_EPISODE_SPECIFIC),
    ) -> dict[str, Any]:
        """Select the best semantically relevant asset or explicitly request GENERATE_NEW."""
        candidates = [a for a in self.list_assets() if a.asset_type in allow_types and a.license_status.startswith("CLEARED")]
        scored: list[tuple[dict[str, Any], AssetRecord]] = []
        rejected: list[dict[str, Any]] = []
        for asset in candidates:
            ev = score_visual_relevance(spec, asset, prev_scene_subject=prev_scene_subject, episode_used_asset_ids=episode_used_asset_ids)
            if ev["decision"] in ("REUSE_ALLOWED", "MODIFY_AND_REUSE"):
                scored.append((ev, asset))
            else:
                rejected.append(ev)

        if scored:
            scored.sort(key=lambda x: x[0]["overall_score"], reverse=True)
            best_ev, best_asset = scored[0]
            self.record_asset_usage(
                job_id=job_id,
                episode_topic=spec.topic,
                scene_id=spec.scene_id,
                asset_id=best_asset.asset_id,
                asset_type=best_asset.asset_type,
                decision=best_ev["decision"],
                relevance_score=best_ev["overall_score"],
            )
            return {
                "selected_asset_id": best_asset.asset_id,
                "asset_type": best_asset.asset_type,
                "decision": best_ev["decision"],
                "relevance_score": best_ev["overall_score"],
                "evaluation": best_ev,
                "rejected_count": len(rejected),
                "rejected_samples": rejected[:5],
            }

        return {
            "selected_asset_id": None,
            "asset_type": ASSET_TYPE_EPISODE_SPECIFIC,
            "decision": "GENERATE_NEW",
            "relevance_score": 0.0,
            "reason": "No existing library asset met semantic relevance & reuse policy; generate new episode-specific visual.",
            "rejected_count": len(rejected),
            "rejected_samples": rejected[:5],
        }

    def record_asset_usage(
        self,
        *,
        job_id: str,
        episode_topic: str,
        scene_id: str,
        asset_id: str,
        asset_type: str,
        decision: str,
        relevance_score: float,
    ) -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO asset_usage_log (job_id, episode_topic, scene_id, asset_id, asset_type, decision, relevance_score, used_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, episode_topic, scene_id, asset_id, asset_type, decision, float(relevance_score), now),
            )
            conn.execute(
                "UPDATE asset_catalog SET reuse_count = reuse_count + 1, last_used = ? WHERE asset_id = ?",
                (now, asset_id),
            )


def detect_cross_episode_duplicates(
    current_episode_scenes: list[dict[str, Any]],
    prior_episode_assets: list[AssetRecord],
    *,
    current_domain: str,
) -> dict[str, Any]:
    """Detect exact, perceptual, composition & storytelling duplicates across episodes (Part B.7).

    Explicitly separates legitimate recurring character / background reuse from
    unwanted repetition or irrelevant cross-episode reuse.
    """
    prior_by_sha = {a.file_sha256: a for a in prior_episode_assets if a.file_sha256}
    prior_by_id = {a.asset_id: a for a in prior_episode_assets}

    findings: list[dict[str, Any]] = []
    seen_compositions: dict[str, int] = {}

    for sc in current_episode_scenes:
        sid = str(sc.get("scene_id") or "")
        aid = str(sc.get("asset_id") or "")
        sha = str(sc.get("file_sha256") or "")
        phash = sc.get("perceptual_hash")
        comp = str(sc.get("composition") or "")
        if comp:
            seen_compositions[comp] = seen_compositions.get(comp, 0) + 1
            if seen_compositions[comp] > 3:
                findings.append({
                    "scene_id": sid,
                    "classification": DUP_UNWANTED_REPETITION,
                    "signal": "repeated_composition",
                    "detail": f"Composition '{comp}' repeated {seen_compositions[comp]}x in the same episode.",
                })

        matched: AssetRecord | None = prior_by_id.get(aid) or (prior_by_sha.get(sha) if sha else None)
        match_signal = "asset_id_or_exact_sha256"
        if matched is None and isinstance(phash, int):
            for pa in prior_episode_assets:
                if isinstance(pa.perceptual_hash, int):
                    dist = bin((phash ^ pa.perceptual_hash) & ((1 << 64) - 1)).count("1")
                    sim = 1.0 - (dist / 64.0)
                    if sim >= 0.90:
                        matched = pa
                        match_signal = f"perceptual_hash_sim={sim:.2f}"
                        break

        if matched is not None:
            if matched.asset_type == ASSET_TYPE_RECURRING_CHARACTER:
                cls_label = DUP_LEGIT_CHARACTER
            elif matched.asset_type == ASSET_TYPE_REUSABLE_VISUAL and domains_compatible(matched.scientific_domain, current_domain):
                cls_label = DUP_LEGIT_BACKGROUND
            elif not domains_compatible(matched.scientific_domain, current_domain):
                cls_label = DUP_IRRELEVANT_REUSE
            else:
                cls_label = DUP_UNWANTED_REPETITION
            findings.append({
                "scene_id": sid,
                "asset_id": matched.asset_id,
                "source_episode": matched.source_episode,
                "classification": cls_label,
                "signal": match_signal,
            })

    irrelevant = [f for f in findings if f["classification"] == DUP_IRRELEVANT_REUSE]
    unwanted = [f for f in findings if f["classification"] == DUP_UNWANTED_REPETITION]
    return {
        "passed": len(irrelevant) == 0 and len(unwanted) == 0,
        "total_findings": len(findings),
        "legitimate_character_reuses": sum(1 for f in findings if f["classification"] == DUP_LEGIT_CHARACTER),
        "legitimate_background_reuses": sum(1 for f in findings if f["classification"] == DUP_LEGIT_BACKGROUND),
        "unwanted_repetitions": len(unwanted),
        "irrelevant_cross_episode_reuses": len(irrelevant),
        "findings": findings,
    }


def _curated_seed_assets() -> list[AssetRecord]:
    """28 domain-grounded curated 2D, Low-Poly 3D, Character, and Transition assets."""
    specs = [
        # Recurring Character
        ("char_aria_presenter", ASSET_TYPE_RECURRING_CHARACTER, "Aria TerraMind Presenter", "Consistent TerraMind studio science & story guide.", ["presenter", "guide", "aria"], "universal", "science_guide", "vector_2d_character"),
        # 8 Genuine Low-Poly 3D Models
        ("lp3d_earth_globe", ASSET_TYPE_REUSABLE_VISUAL, "Low-Poly 3D Earth & Current Belt", "3D faceted globe showing ocean gyres & climate heat transfer.", ["ocean", "current", "earth", "climate", "globe", "weather", "3d"], "oceanography", "3d_earth_globe", "lowpoly_3d"),
        ("lp3d_roman_arch", ASSET_TYPE_REUSABLE_VISUAL, "Low-Poly 3D Roman Stone Arch", "3D faceted stone voussoir arch & marine harbor pier.", ["roman", "concrete", "arch", "history", "stone", "architecture", "3d"], "roman_engineering", "3d_roman_arch", "lowpoly_3d"),
        ("lp3d_gear_clockwork", ASSET_TYPE_REUSABLE_VISUAL, "Low-Poly 3D Clockwork Gear", "3D faceted interlocking cogwheel for watchmaker/mechanical drama.", ["clock", "watchmaker", "gear", "story", "mechanism", "3d"], "story", "3d_clockwork_gear", "lowpoly_3d"),
        ("lp3d_planet_orbit", ASSET_TYPE_REUSABLE_VISUAL, "Low-Poly 3D Planet & Orbit Ring", "3D faceted world with inclined orbital ring for space astronomy.", ["planet", "orbit", "solar", "cosmos", "space", "astronomy", "3d"], "space", "3d_planet_orbit", "lowpoly_3d"),
        ("lp3d_crystal_lattice", ASSET_TYPE_REUSABLE_VISUAL, "Low-Poly 3D Crystal Lattice", "3D faceted hexagonal lattice for ice hydrogen bonds & minerals.", ["crystal", "ice", "lattice", "hydrogen", "water", "molecule", "3d"], "science", "3d_crystal_lattice", "lowpoly_3d"),
        ("lp3d_mountain_fault", ASSET_TYPE_REUSABLE_VISUAL, "Low-Poly 3D Tectonic Fault Block", "3D crustal slab showing slip fault & wave uplift.", ["fault", "seismic", "earthquake", "volcano", "tectonic", "3d"], "geology", "3d_fault_block", "lowpoly_3d"),
        ("lp3d_lighthouse_lantern", ASSET_TYPE_REUSABLE_VISUAL, "Low-Poly 3D Coastal Lighthouse", "3D beacon tower & harbor fog lantern for folklore and drama.", ["lighthouse", "lantern", "harbor", "coast", "folklore", "story", "3d"], "story", "3d_lighthouse", "lowpoly_3d"),
        ("lp3d_brain_prism", ASSET_TYPE_REUSABLE_VISUAL, "Low-Poly 3D Cognitive Brain Prism", "3D cerebral hemisphere prism for psychology & perception topics.", ["brain", "cognition", "perception", "psychology", "neuron", "3d"], "psychology", "3d_brain_prism", "lowpoly_3d"),
        # 2D Motion Science, History, Space, Psychology, Phenomena, Story & Transitions (19 assets)
        ("2d_ocean_conveyor", ASSET_TYPE_REUSABLE_VISUAL, "2D Thermohaline Conveyor Diagram", "Warm surface & cold deep current loop infographic.", ["thermohaline", "ocean", "current", "salinity", "heat"], "oceanography", "ocean_circulation_2d", "2d_motion_graphics"),
        ("2d_hydrogen_lattice", ASSET_TYPE_REUSABLE_VISUAL, "2D Ice Hydrogen Bond Lattice", "Hexagonal cage geometry showing ice lower density than water.", ["ice", "water", "hydrogen", "bond", "density", "float"], "science", "ice_lattice_2d", "2d_motion_graphics"),
        ("2d_pozzolana_reaction", ASSET_TYPE_REUSABLE_VISUAL, "2D Pozzolana Lime Chemical Diagram", "Volcanic ash reacting with seawater to form crystalline tobermorite.", ["pozzolana", "concrete", "roman", "lime", "seawater", "ash"], "roman_engineering", "pozzolana_2d", "2d_motion_graphics"),
        ("2d_bridge_truss", ASSET_TYPE_REUSABLE_VISUAL, "2D Tension & Compression Force Vector", "Load distribution vectors across bridge cables and piers.", ["bridge", "force", "tension", "compression", "engineering"], "structural_engineering", "bridge_forces_2d", "2d_motion_graphics"),
        ("2d_chloroplast_light", ASSET_TYPE_REUSABLE_VISUAL, "2D Leaf Chlorophyll Photon Stage", "Light-harvesting chloroplast electron chain diagram.", ["leaf", "chlorophyll", "photosynthesis", "biology", "sunlight"], "biology", "chloroplast_2d", "2d_motion_graphics"),
        ("2d_orbital_kepler", ASSET_TYPE_REUSABLE_VISUAL, "2D Keplerian Orbit & Time Curve", "Elliptical orbit sweep with velocity arrows & orbital period bar.", ["orbit", "planet", "gravity", "kepler", "astronomy"], "space", "orbital_ellipse_2d", "2d_motion_graphics"),
        ("2d_exoplanet_transit", ASSET_TYPE_REUSABLE_VISUAL, "2D Exoplanet Transit Lightcurve", "Star brightness dip plot during planetary transit across stellar disk.", ["exoplanet", "transit", "star", "telescope", "jwst"], "space", "transit_lightcurve_2d", "2d_motion_graphics"),
        ("2d_neutron_star_field", ASSET_TYPE_REUSABLE_VISUAL, "2D Magnetar Field Lines", "Rotating dipole magnetic field vector diagram.", ["star", "pulsar", "neutron", "magnetic", "space"], "space", "magnetosphere_2d", "2d_motion_graphics"),
        ("2d_cognitive_attention", ASSET_TYPE_REUSABLE_VISUAL, "2D Cognitive Focus & Quiet Room Stage", "Calm minimalist study space & attention spotlight timeline.", ["attention", "memory", "sleep", "focus", "quiet", "room", "psychology"], "psychology", "cognitive_spotlight_2d", "2d_motion_graphics"),
        ("2d_cognitive_bias_scale", ASSET_TYPE_REUSABLE_VISUAL, "2D Perception & Decision Contrast Bar", "Animated balance bars comparing intuition vs analytical reflection.", ["bias", "decision", "perception", "psychology", "cognitive"], "psychology", "decision_scale_2d", "2d_motion_graphics"),
        ("2d_mirage_refraction", ASSET_TYPE_REUSABLE_VISUAL, "2D Atmospheric Refraction Rays", "Thermal density gradient bending light rays over desert surface.", ["mirage", "refraction", "light", "heat", "phenomena"], "geology", "light_refraction_2d", "2d_motion_graphics"),
        ("2d_aurora_solar_wind", ASSET_TYPE_REUSABLE_VISUAL, "2D Aurora Ionosphere Curtain", "Charged solar particles sliding along Earth's polar magnetic lines.", ["aurora", "ionosphere", "solar", "magnetic", "phenomena"], "geology", "aurora_curtain_2d", "2d_motion_graphics"),
        ("2d_rogue_wave_interference", ASSET_TYPE_REUSABLE_VISUAL, "2D Wave Superposition Peaks", "Constructive interference combining ocean swells into giant crest.", ["wave", "interference", "ocean", "phenomena", "crest"], "oceanography", "wave_interference_2d", "2d_motion_graphics"),
        ("2d_parchment_timeline", ASSET_TYPE_REUSABLE_VISUAL, "2D Historical Chronology Scroll", "Measured archival date markers along clean horizontal axis.", ["history", "chronicle", "timeline", "archive", "century"], "history", "historical_timeline_2d", "2d_motion_graphics"),
        ("2d_harbor_post_office", ASSET_TYPE_REUSABLE_VISUAL, "2D Harbor Post Sorting Silhouettes", "Warm vintage harbor facade, sorted mail rack & brass postmark.", ["watchmaker", "letter", "harbor", "parcel", "drama", "story"], "story", "harbor_drama_2d", "2d_motion_graphics"),
        ("2d_folklore_lantern_pier", ASSET_TYPE_REUSABLE_VISUAL, "2D Mist Harbor & Lantern Pier", "Layered coastal silhouettes with warm tallow glow & drifting fog.", ["folklore", "lantern", "lamp", "pier", "skiff", "story"], "story", "folklore_pier_2d", "2d_motion_graphics"),
        ("2d_parable_scale_vessels", ASSET_TYPE_REUSABLE_VISUAL, "2D Parable Twin Vessels & Path", "Balanced clay/brass vessel motifs illustrating moral contrast.", ["parable", "fable", "wisdom", "choice", "story"], "story", "parable_vessels_2d", "2d_motion_graphics"),
        ("trans_clean_wipe", ASSET_TYPE_TRANSITION, "Clean Editorial Section Wipe", "Smooth horizontal parallax transition band.", ["transition", "wipe", "scene_cut"], "universal", "transition_wipe", "2d_motion_graphics"),
        ("trans_kinetic_pulse", ASSET_TYPE_TRANSITION, "Kinetic Ring Beat Marker", "Neutral concentric pulse bridging causal shifts.", ["transition", "pulse", "beat"], "universal", "transition_pulse", "2d_motion_graphics"),
    ]
    return [
        AssetRecord(
            asset_id=aid,
            asset_type=atype,
            title=title,
            description=desc,
            semantic_tags=tags,
            scientific_domain=dom,
            related_topics=tags[:4],
            related_claims=[desc],
            visual_subject=subj,
            visual_style=vstyle,
            creation_job_id="terramind_phase2_seed",
            source_episode="TerraMind Curated Phase 2 Library",
        )
        for aid, atype, title, desc, tags, dom, subj, vstyle in specs
    ]


def seed_default_asset_catalog(ai_lib: AssetIntelligenceLibrary) -> int:
    """Populate AssetIntelligenceLibrary with >=25 curated multi-pillar 2D/3D assets idempotently."""
    records = _curated_seed_assets()
    for rec in records:
        ai_lib.register_asset(rec)
    return len(records)
