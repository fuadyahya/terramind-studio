"""SQLite Schema definitions and migrations for TerraMind Content Factory."""
from __future__ import annotations

CURRENT_SCHEMA_VERSION = 6

SCHEMA_V1 = """
-- Schema migrations table
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    description TEXT
);

-- Episodes tracking table
CREATE TABLE IF NOT EXISTS episodes (
    episode_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    pillar TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    target_date TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Topic backlog and scheduling table
CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT UNIQUE NOT NULL,
    pillar TEXT NOT NULL,
    angle TEXT,
    status TEXT NOT NULL DEFAULT 'BACKLOG',
    scheduled_date TEXT,
    created_at TEXT NOT NULL
);

-- Production jobs table
CREATE TABLE IF NOT EXISTS production_jobs (
    job_id TEXT PRIMARY KEY,
    episode_id TEXT REFERENCES episodes(episode_id),
    topic TEXT NOT NULL,
    pillar TEXT NOT NULL,
    status TEXT NOT NULL,
    run_mode TEXT NOT NULL,
    job_directory TEXT NOT NULL,
    quality_status TEXT,
    quality_score INTEGER,
    word_count INTEGER,
    error_message TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    duration_seconds REAL
);

-- Agent execution logs
CREATE TABLE IF NOT EXISTS agent_executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES production_jobs(job_id),
    agent_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    latency_ms REAL DEFAULT 0.0,
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    status TEXT NOT NULL,
    error_message TEXT,
    created_at TEXT NOT NULL
);

-- Model usage and cost tracking
CREATE TABLE IF NOT EXISTS model_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT REFERENCES production_jobs(job_id),
    agent_name TEXT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    total_tokens INTEGER DEFAULT 0,
    latency_ms REAL NOT NULL,
    estimated_cost_usd REAL DEFAULT 0.0,
    created_at TEXT NOT NULL
);

-- Multi-platform publishing records
CREATE TABLE IF NOT EXISTS publishing_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES production_jobs(job_id),
    episode_id TEXT REFERENCES episodes(episode_id),
    platform TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    title TEXT,
    caption TEXT,
    post_id TEXT,
    post_url TEXT,
    scheduled_at TEXT,
    published_at TEXT,
    approved_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Platform configuration and health status
CREATE TABLE IF NOT EXISTS platform_status (
    platform TEXT PRIMARY KEY,
    is_enabled INTEGER DEFAULT 0,
    auth_status TEXT DEFAULT 'NOT_CONFIGURED',
    last_checked_at TEXT,
    notes TEXT
);

-- Analytics records
CREATE TABLE IF NOT EXISTS analytics_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES production_jobs(job_id),
    platform TEXT NOT NULL,
    views INTEGER DEFAULT 0,
    watch_time_seconds REAL DEFAULT 0.0,
    retention_percentage REAL DEFAULT 0.0,
    likes INTEGER DEFAULT 0,
    shares INTEGER DEFAULT 0,
    comments INTEGER DEFAULT 0,
    raw_metrics_json TEXT,
    recorded_at TEXT NOT NULL
);

-- Indexes for optimal lookup performance
CREATE INDEX IF NOT EXISTS idx_episodes_pillar ON episodes(pillar);
CREATE INDEX IF NOT EXISTS idx_episodes_status ON episodes(status);
CREATE INDEX IF NOT EXISTS idx_topics_status ON topics(status);
CREATE INDEX IF NOT EXISTS idx_production_jobs_episode ON production_jobs(episode_id);
CREATE INDEX IF NOT EXISTS idx_production_jobs_status ON production_jobs(status);
CREATE INDEX IF NOT EXISTS idx_agent_executions_job ON agent_executions(job_id);
CREATE INDEX IF NOT EXISTS idx_model_usage_job ON model_usage(job_id);
CREATE INDEX IF NOT EXISTS idx_publishing_records_job ON publishing_records(job_id);
CREATE INDEX IF NOT EXISTS idx_publishing_records_platform ON publishing_records(platform);
"""

DEFAULT_PLATFORMS = [
    ("youtube_shorts", 0, "NOT_CONFIGURED", "Vertical 9:16 Shorts via YouTube Data API"),
    ("x", 0, "NOT_CONFIGURED", "Video clip and caption via X/Twitter API v2"),
    ("facebook_reels", 0, "NOT_CONFIGURED", "Vertical 9:16 Reels via Meta Graph API")
]

SCHEMA_V2 = """
-- Audio productions table
CREATE TABLE IF NOT EXISTS audio_productions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT REFERENCES episodes(episode_id),
    job_id TEXT REFERENCES production_jobs(job_id),
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    voice TEXT NOT NULL,
    audio_path_wav TEXT NOT NULL,
    audio_path_mp3 TEXT NOT NULL,
    sample_rate INTEGER NOT NULL,
    duration_seconds REAL NOT NULL,
    generation_time_seconds REAL NOT NULL,
    real_time_factor REAL NOT NULL,
    peak_dbfs REAL,
    integrated_lufs REAL,
    status TEXT NOT NULL,
    qc_report_json TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audio_productions_episode ON audio_productions(episode_id);
"""

# ---------------------------------------------------------------------------
# v3 — screening-room review: creative QA results and the human approval ledger
# ---------------------------------------------------------------------------
SCHEMA_V3 = """
-- Human approval gates. Publishing itself is out of scope: the only
-- publication-related row is the publication APPROVAL decision, recorded here
-- so no episode can ever claim an approval that a human did not make.
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES production_jobs(job_id),
    gate TEXT NOT NULL,               -- creative_review | publication
    decision TEXT NOT NULL,           -- APPROVED | REJECTED
    reviewer TEXT NOT NULL,
    notes TEXT,
    creative_qa_status TEXT,
    dimensions_passed INTEGER,
    evidence_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_approvals_job ON approvals(job_id);
CREATE INDEX IF NOT EXISTS idx_approvals_gate ON approvals(job_id, gate);
"""

# ALTER statements are issued one at a time (SQLite allows a single column per
# ALTER TABLE ... ADD COLUMN). Existing databases keep every prior row.
SCHEMA_V3_ALTERS = [
    "ALTER TABLE production_jobs ADD COLUMN creative_qa_status TEXT",
    "ALTER TABLE production_jobs ADD COLUMN creative_dimensions_passed INTEGER",
    "ALTER TABLE production_jobs ADD COLUMN approval_status TEXT",
]

# ---------------------------------------------------------------------------
# v4 — Water 4.0 Evolution: Visual Uniqueness, Topic Radar, Multi-Platform
#      Publishing Manager, and Honest Performance Analytics
# ---------------------------------------------------------------------------
SCHEMA_V4 = """
-- Topic Radar suggestions across all 5 TerraMind pillars
CREATE TABLE IF NOT EXISTS topic_suggestions (
    suggestion_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    normalized_title TEXT NOT NULL,
    hook TEXT NOT NULL,
    synopsis TEXT NOT NULL,
    why_interesting TEXT NOT NULL,
    visual_potential REAL NOT NULL DEFAULT 0.0,
    source_availability TEXT NOT NULL DEFAULT 'CURATED_REFERENCES',
    source_refs_json TEXT NOT NULL DEFAULT '[]',
    novelty_score REAL NOT NULL DEFAULT 0.0,
    overall_score REAL NOT NULL DEFAULT 0.0,
    score_breakdown_json TEXT NOT NULL DEFAULT '{}',
    narrative_angle TEXT NOT NULL DEFAULT '',
    trend_status TEXT NOT NULL DEFAULT 'UNAVAILABLE',
    status TEXT NOT NULL DEFAULT 'SUGGESTED',
    job_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_topic_suggestions_cat_status ON topic_suggestions(category, status);
CREATE INDEX IF NOT EXISTS idx_topic_suggestions_norm ON topic_suggestions(normalized_title);
CREATE INDEX IF NOT EXISTS idx_topic_suggestions_batch ON topic_suggestions(batch_id);

-- Topic Radar immutable lifecycle & deduplication history
CREATE TABLE IF NOT EXISTS topic_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    suggestion_id TEXT,
    normalized_title TEXT NOT NULL,
    category TEXT NOT NULL,
    event_type TEXT NOT NULL,
    job_id TEXT,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_topic_history_norm ON topic_history(normalized_title);

-- Visual Uniqueness Audit snapshots per production job
CREATE TABLE IF NOT EXISTS scene_composition_audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    audit_status TEXT NOT NULL,
    total_shots INTEGER NOT NULL DEFAULT 0,
    unique_compositions INTEGER NOT NULL DEFAULT 0,
    within_episode_uniqueness REAL NOT NULL DEFAULT 0.0,
    scene_repetition_count INTEGER NOT NULL DEFAULT 0,
    regeneration_passes INTEGER NOT NULL DEFAULT 0,
    requires_human_review INTEGER NOT NULL DEFAULT 0,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    flagged_pairs_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scene_comp_audits_job ON scene_composition_audits(job_id);

-- Connected platform accounts (1 account per platform; encrypted credentials never exposed to UI)
CREATE TABLE IF NOT EXISTS platform_accounts (
    platform TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    account_id TEXT,
    account_handle TEXT,
    account_type TEXT,
    connection_status TEXT NOT NULL DEFAULT 'DISCONNECTED',
    scopes_json TEXT NOT NULL DEFAULT '[]',
    token_expires_at TEXT,
    encrypted_credentials TEXT,
    capabilities_json TEXT NOT NULL DEFAULT '{}',
    policy_notes TEXT,
    last_checked_at TEXT,
    connected_at TEXT,
    updated_at TEXT NOT NULL
);

-- Multi-platform publication queue & schedule (independent per-platform lifecycle)
CREATE TABLE IF NOT EXISTS publication_jobs (
    pub_job_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    episode_id TEXT,
    platform TEXT NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL,
    status TEXT NOT NULL DEFAULT 'AWAITING_REVIEW',
    mode TEXT NOT NULL DEFAULT 'NOW',
    human_approved_by TEXT,
    approval_id INTEGER,
    scheduled_for_utc TEXT,
    scheduled_for_local TEXT,
    local_timezone TEXT,
    title TEXT,
    caption TEXT,
    description TEXT,
    hashtags_json TEXT NOT NULL DEFAULT '[]',
    visibility TEXT NOT NULL DEFAULT 'private',
    platform_options_json TEXT NOT NULL DEFAULT '{}',
    export_file_path TEXT,
    export_profile TEXT,
    external_post_id TEXT,
    external_post_url TEXT,
    error_message TEXT,
    manual_instructions_json TEXT NOT NULL DEFAULT '{}',
    cost_acknowledged INTEGER NOT NULL DEFAULT 0,
    published_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pub_jobs_job_platform ON publication_jobs(job_id, platform);
CREATE INDEX IF NOT EXISTS idx_pub_jobs_status_sched ON publication_jobs(status, scheduled_for_utc);

-- Immutable per-attempt publication audit trail
CREATE TABLE IF NOT EXISTS publication_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pub_job_id TEXT NOT NULL REFERENCES publication_jobs(pub_job_id),
    attempt_number INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL,
    http_status INTEGER,
    response_summary TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pub_attempts_job ON publication_attempts(pub_job_id);

-- Honest multi-platform performance analytics (distinguishes UNAVAILABLE / NOT_CONNECTED from 0)
CREATE TABLE IF NOT EXISTS platform_analytics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    pub_job_id TEXT,
    platform TEXT NOT NULL,
    external_post_id TEXT,
    availability_status TEXT NOT NULL DEFAULT 'NOT_CONNECTED',
    views INTEGER,
    watch_time_seconds REAL,
    average_view_duration REAL,
    retention_pct REAL,
    likes INTEGER,
    comments INTEGER,
    shares INTEGER,
    saves INTEGER,
    raw_json TEXT NOT NULL DEFAULT '{}',
    notes TEXT,
    collected_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_platform_analytics_job ON platform_analytics(job_id, platform);
"""

EVOLUTION_PLATFORMS = (
    ("youtube_shorts", "YouTube Shorts"),
    ("tiktok", "TikTok"),
    ("facebook_reels", "Facebook Reels"),
    ("instagram_reels", "Instagram Reels"),
    ("x", "X"),
)

# ---------------------------------------------------------------------------
# v5 — Production Readiness & Google AI Ecosystem Integration:
#      Google Provider Capability & Quota Monitor, Persistent Notifications,
#      Independent Gemini Scientific Review, Model Evaluation Lab,
#      External Assets & Rights Registry (Flow/Veo Workbench),
#      NotebookLM Research Dossiers, 3-Slot Daily Production Queue,
#      Monetization Readiness Audits, and Autonomous Improvement Engine
# ---------------------------------------------------------------------------
SCHEMA_V5 = """
-- Google AI Provider Capability Registry & Quota / Budget Monitor
CREATE TABLE IF NOT EXISTS google_provider_state (
    provider_id TEXT PRIMARY KEY,
    product_name TEXT NOT NULL,
    integration_type TEXT NOT NULL,
    connection_status TEXT NOT NULL DEFAULT 'AUTH_REQUIRED',
    availability TEXT NOT NULL DEFAULT 'UNAVAILABLE',
    quota_state TEXT NOT NULL DEFAULT 'UNKNOWN',
    quota_source TEXT NOT NULL DEFAULT 'UNKNOWN',
    usage_count REAL NOT NULL DEFAULT 0.0,
    usage_tokens INTEGER NOT NULL DEFAULT 0,
    quota_limit REAL,
    remaining_quota REAL,
    quota_unit TEXT NOT NULL DEFAULT 'requests',
    quota_period TEXT NOT NULL DEFAULT 'daily',
    reset_at_utc TEXT,
    reset_is_estimate INTEGER NOT NULL DEFAULT 0,
    reset_basis TEXT,
    rate_limit_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    billing_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    budget_config_json TEXT NOT NULL DEFAULT '{}',
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    models_json TEXT NOT NULL DEFAULT '[]',
    commercial_notes TEXT,
    limitations_json TEXT NOT NULL DEFAULT '[]',
    fallback_behavior TEXT,
    last_verified_at TEXT,
    last_refresh_at TEXT,
    last_error TEXT,
    updated_at TEXT NOT NULL
);

-- Persistent Screening Room Provider & Resource Notifications
CREATE TABLE IF NOT EXISTS provider_notifications (
    notification_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,
    capability TEXT NOT NULL,
    notification_type TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'warning',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    reason TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    expected_reset_utc TEXT,
    recommended_action TEXT NOT NULL,
    affected_jobs_json TEXT NOT NULL DEFAULT '[]',
    acknowledged_at TEXT,
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_prov_notif_status ON provider_notifications(status, detected_at);
CREATE INDEX IF NOT EXISTS idx_prov_notif_provider ON provider_notifications(provider_id, status);

-- Immutable Claim-Level Independent Gemini Scientific Review Records
CREATE TABLE IF NOT EXISTS gemini_scientific_reviews (
    review_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    claims_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    reviewer_provider TEXT NOT NULL DEFAULT 'gemini',
    reviewer_model TEXT,
    reviewer_model_version TEXT,
    claims_total INTEGER NOT NULL DEFAULT 0,
    claims_supported INTEGER NOT NULL DEFAULT 0,
    claims_unsupported INTEGER NOT NULL DEFAULT 0,
    claims_contradicted INTEGER NOT NULL DEFAULT 0,
    claims_ambiguous INTEGER NOT NULL DEFAULT 0,
    claims_reviewed_json TEXT NOT NULL DEFAULT '[]',
    source_refs_json TEXT NOT NULL DEFAULT '[]',
    issues_json TEXT NOT NULL DEFAULT '[]',
    error_class TEXT,
    error_message TEXT,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_gemini_rev_job ON gemini_scientific_reviews(job_id, created_at);

-- Google AI Studio & Local Ollama Model Evaluation Lab Runs
CREATE TABLE IF NOT EXISTS model_eval_runs (
    eval_id TEXT PRIMARY KEY,
    suite_name TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'live',
    status TEXT NOT NULL,
    scores_json TEXT NOT NULL DEFAULT '{}',
    overall_score REAL NOT NULL DEFAULT 0.0,
    structured_reliability REAL NOT NULL DEFAULT 0.0,
    avg_latency_ms REAL NOT NULL DEFAULT 0.0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    failure_rate REAL NOT NULL DEFAULT 0.0,
    recommendation_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

-- External Assets & Asset Rights Registry (Flow/Veo Workbench + Licensed Media + Fonts + Narration)
CREATE TABLE IF NOT EXISTS external_assets (
    asset_id TEXT PRIMARY KEY,
    episode_job_id TEXT,
    scene_number INTEGER,
    provider TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    source_origin TEXT NOT NULL,
    generation_method TEXT NOT NULL,
    prompt_text TEXT,
    spec_json TEXT NOT NULL DEFAULT '{}',
    file_path TEXT,
    media_probe_json TEXT NOT NULL DEFAULT '{}',
    license_reference TEXT,
    commercial_use_status TEXT NOT NULL DEFAULT 'REVIEW_REQUIRED',
    attribution_requirements TEXT,
    platform_restrictions TEXT,
    rights_review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    content_id_risk TEXT NOT NULL DEFAULT 'UNKNOWN',
    status TEXT NOT NULL DEFAULT 'BRIEF_CREATED',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ext_assets_job ON external_assets(episode_job_id, scene_number);

-- NotebookLM & External Research Dossiers (never replaces primary evidence/fact-checking)
CREATE TABLE IF NOT EXISTS research_dossiers (
    dossier_id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    pillar TEXT NOT NULL,
    job_id TEXT,
    direction TEXT NOT NULL,
    source_tool TEXT NOT NULL DEFAULT 'notebooklm',
    summary_text TEXT,
    primary_sources_json TEXT NOT NULL DEFAULT '[]',
    notes_json TEXT NOT NULL DEFAULT '[]',
    file_path TEXT,
    replaces_fact_check INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

-- Human-Approved 3-Slot Daily Production Queue & Durable Checkpoint Orchestration
CREATE TABLE IF NOT EXISTS daily_production_queue (
    queue_id TEXT PRIMARY KEY,
    queue_date TEXT NOT NULL,
    slot_number INTEGER NOT NULL,
    topic TEXT NOT NULL,
    pillar TEXT NOT NULL,
    suggestion_id TEXT,
    approved_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'QUEUED',
    job_id TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 2,
    failure_class TEXT,
    last_error TEXT,
    checkpoint_stage TEXT,
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    carryover_from_date TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_daily_queue_date_slot ON daily_production_queue(queue_date, slot_number);
CREATE INDEX IF NOT EXISTS idx_daily_queue_status ON daily_production_queue(status);

-- Monetization, Originality, AI Disclosure & Advertiser Suitability Audits
CREATE TABLE IF NOT EXISTS monetization_audits (
    audit_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    readiness_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    originality_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    originality_score REAL NOT NULL DEFAULT 0.0,
    rights_status TEXT NOT NULL DEFAULT 'REVIEW_REQUIRED',
    ai_disclosure_required INTEGER NOT NULL DEFAULT 0,
    ai_disclosure_category TEXT,
    advertiser_suitability TEXT NOT NULL DEFAULT 'REVIEW_REQUIRED',
    platforms_json TEXT NOT NULL DEFAULT '{}',
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_monetization_job ON monetization_audits(job_id, created_at);

-- Autonomous Improvement Engine: Immutable Baseline History & Isolated Experiments
CREATE TABLE IF NOT EXISTS baseline_versions (
    version_id TEXT PRIMARY KEY,
    parent_version_id TEXT,
    is_active INTEGER NOT NULL DEFAULT 0,
    config_snapshot_json TEXT NOT NULL DEFAULT '{}',
    benchmark_summary_json TEXT NOT NULL DEFAULT '{}',
    promoted_by TEXT NOT NULL DEFAULT 'system',
    promotion_reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS improvement_experiments (
    experiment_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    target_module TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    baseline_version_id TEXT NOT NULL,
    candidate_version_id TEXT,
    candidate_patch_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'PROPOSED',
    invariant_check_passed INTEGER NOT NULL DEFAULT 1,
    invariant_violations_json TEXT NOT NULL DEFAULT '[]',
    benchmark_results_json TEXT NOT NULL DEFAULT '{}',
    regression_results_json TEXT NOT NULL DEFAULT '{}',
    canary_results_json TEXT NOT NULL DEFAULT '{}',
    deployment_decision TEXT NOT NULL DEFAULT 'PENDING',
    rollback_target_version_id TEXT,
    audit_trail_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_impr_exp_status ON improvement_experiments(status, created_at);
"""

# ---------------------------------------------------------------------------
# v6 — Phase 2 Topic Radar Live Discovery & Refresh Lifecycle
# ---------------------------------------------------------------------------
SCHEMA_V6 = """
CREATE TABLE IF NOT EXISTS topic_refresh_requests (
    refresh_request_id TEXT PRIMARY KEY,
    requested_at TEXT NOT NULL,
    completed_at TEXT,
    category_scope TEXT NOT NULL,
    strategies_json TEXT NOT NULL DEFAULT '[]',
    source_status_json TEXT NOT NULL DEFAULT '{}',
    provider_used TEXT NOT NULL DEFAULT 'hybrid',
    candidates_discovered INTEGER NOT NULL DEFAULT 0,
    duplicates_filtered INTEGER NOT NULL DEFAULT 0,
    saved_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'RUNNING',
    error_details TEXT
);

CREATE INDEX IF NOT EXISTS idx_topic_refresh_req_time ON topic_refresh_requests(requested_at DESC);
"""

SCHEMA_V6_ALTERS = [
    "ALTER TABLE topic_suggestions ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'",
]
