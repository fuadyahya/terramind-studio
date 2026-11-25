#!/usr/bin/env python3
"""Live research-retrieval probe — real OpenAlex/Crossref, zero fixtures.

Answers one question honestly: does the topic-aware retrieval layer find
REAL relevant literature for a topic, and does it reject the generic
keyword matches that broke production job
``outputs/20261121T033422Z_why-is-space-silent`` (eight candidates sharing
only "silent"/"space", every claim UNRESOLVED, script stage failed closed)?

Stages
  1. reachability   HTTPS probe of api.openalex.org and api.crossref.org.
  2. retrieval      the REAL ``Researcher._retrieve_relevant`` (bounded
                    multi-query plan + semantic relevance gate) against
                    live providers. No LLM is used here, so this stage
                    works without DEPLOY_API_KEY. Nothing is mocked: every
                    candidate listed came back from a provider.
  3. researcher     (needs --with-llm and a configured provider) the full
                    non-demo ``Researcher.execute``: claim generation,
                    evidence mapping, classification, compound splitting.
  4. gates          (needs stage 3) ``FactChecker`` verdict + claim
                    accounting, ``HandoffValidator`` research/fact_check
                    reports, and whether the script gate would even open.

This probe NEVER writes a script, renders an episode, or publishes
anything: it stops at the gates, as production must.

WSL usage (repo root):
    source .venv/bin/activate
    python scripts/live_research_probe.py
    python scripts/live_research_probe.py --topic "Why Is Space Silent?"
    export DEPLOY_API_KEY='your-key'          # never commit this
    python scripts/live_research_probe.py --with-llm
    python scripts/live_research_probe.py --with-llm \
        --out outputs/live_research_probe.json

Exit codes
    0  live relevant sources retrieved and the research handoff is not
       BLOCKED (WARNING is the designed state: candidates are never
       "verified evidence" automatically)
    1  providers reachable but zero relevant sources, retrieval FAILED, or
       the research handoff is BLOCKED
    2  providers unreachable — no live verification was possible
    3  --with-llm requested but no LLM provider is configured

Never prints credentials. Stdlib + project modules only.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.fact_checker import FactChecker                     # noqa: E402
from agents.researcher import Researcher                        # noqa: E402
from agents.scriptwriter import (                               # noqa: E402
    ScriptSchemaError,
    _ensure_usable_evidence,
)
from core.handoff_validator import HandoffValidator             # noqa: E402
from core.llm import (                                          # noqa: E402
    DeployClient,
    GeminiClient,
    HybridLLMClient,
    OllamaClient,
    resolve_llm_selection,
)
from core.utils import load_settings                            # noqa: E402
from integrations.research_engine import USER_AGENT             # noqa: E402

DEFAULT_TOPIC = "Why Is Space Silent?"

PROVIDERS = {
    "openalex": "https://api.openalex.org/works?per-page=1",
    "crossref": "https://api.crossref.org/works?rows=1",
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _excerpt(value, limit=240) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------- stage 1


def probe_reachability(timeout: int) -> dict:
    results = {}
    for name, url in PROVIDERS.items():
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        entry = {"url": url, "http_status": None, "reachable": False}
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                entry["http_status"] = getattr(response, "status", None)
                entry["reachable"] = True
        except HTTPError as exc:
            entry["http_status"] = exc.code
            # A 4xx still proves the provider answered us.
            entry["reachable"] = exc.code < 500
            entry["error"] = f"HTTPError {exc.code}"
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"[:200]
        results[name] = entry
    return results


# --------------------------------------------------------------- stage 2


def _compact_source(source: dict) -> dict:
    report = source.get("relevance_report") or {}
    return {
        "source_id": source.get("source_id"),
        "provider": source.get("provider"),
        "title": _excerpt(source.get("title"), 200),
        "doi": source.get("doi"),
        "publication_year": source.get("publication_year"),
        "journal": _excerpt(source.get("journal"), 120),
        "domain_concept_hits": report.get("domain_concept_hits") or [],
        "concept_hits": report.get("concept_hits") or [],
        "strong_topic_hits": report.get("strong_topic_hits") or [],
        "retrieved_for_queries": source.get("retrieved_for_queries") or [],
        "identity_verification_status": (
            source.get("identity_verification_status")
        ),
        "evidence_status": source.get("evidence_status"),
        "abstract_excerpt": _excerpt(source.get("abstract")),
    }


def _compact_rejection(item: dict) -> dict:
    report = item.get("relevance_report") or {}
    return {
        "source_id": item.get("source_id"),
        "title": _excerpt(item.get("title"), 200),
        "rejection_stage": item.get("rejection_stage"),
        "domain_concept_hits": report.get("domain_concept_hits") or [],
        "phenomenon_concept_hits": report.get("phenomenon_concept_hits") or [],
        "strong_topic_hits": report.get("strong_topic_hits") or [],
        "rule": report.get("rule"),
        "reason": _excerpt(item.get("reason"), 300),
    }


def stage_retrieval(topic: str, timeout: int, mailto: str | None) -> dict:
    """Run the production retrieval path against live providers.

    ``llm=None`` on purpose: the deterministic query plan and the semantic
    relevance gate need no model, so this stage verifies real retrieval
    even when no LLM key is configured. The LLM query planner is therefore
    skipped (reported as such) — expansion bounds are still exercised.
    """
    researcher = Researcher(llm=None, demo=False)
    researcher.research_engine.timeout = timeout
    if mailto:
        researcher.research_engine.mailto = mailto

    profile = researcher._build_topic_profile(topic)
    plan = researcher._deterministic_queries(topic, profile)
    relevant, dropped, report = researcher._retrieve_relevant(topic, profile)

    return {
        "stage": "retrieval",
        "mode": "live",
        "fixtures_used": False,
        "llm_used": False,
        "topic": topic,
        "query_core": profile.get("query_core"),
        "requires_domain_concept": profile.get("requires_domain_concept"),
        "domain_concept_terms": profile.get("domain_concept_terms"),
        "phenomenon_concept_terms": profile.get("phenomenon_concept_terms"),
        "planned_queries": plan,
        "queries_used": report.get("queries_used"),
        "rounds": report.get("rounds"),
        "planner_status": report.get("planner_status"),
        "status": report.get("status"),
        "provider_errors": report.get("provider_errors"),
        "search_errors": report.get("search_errors"),
        "relevant_count": len(relevant),
        "rejected_count": len(dropped),
        "relevant_sources": [_compact_source(s) for s in relevant],
        "rejected_candidates": [_compact_rejection(d) for d in dropped],
    }


# --------------------------------------------------------------- stage 3


def build_llm(settings: dict):
    llm_cfg = settings.get("llm", {})
    selection = resolve_llm_selection(llm_cfg)
    provider = selection["provider"]
    llm = OllamaClient(llm_cfg.get("ollama", llm_cfg)) if provider == "ollama" else (
        HybridLLMClient(llm_cfg)
    )
    deploy = DeployClient(llm_cfg.get("deploy", llm_cfg))
    gemini = GeminiClient(llm_cfg.get("gemini", llm_cfg))
    info = {
        "provider_mode": getattr(llm, "provider_mode", provider),
        "primary": selection["primary"],
        "active_provider": selection["active_provider"],
        "selected_via": selection["selected_via"],
        "allow_fallback": getattr(llm, "allow_fallback", selection["allow_fallback"]),
        "active_configured": (
            True if selection["active_provider"] == "ollama"
            else selection["api_key_present"]
        ),
        "active_model": selection["model"],
        "active_base_url": selection["base_url"],
        "active_api_key_env": selection["api_key_env"],
        "gemini_configured": bool(gemini.is_configured()),
        "gemini_model": gemini.default_model,
        "deploy_configured": bool(deploy.is_configured()),
        "deploy_base_url": deploy.base_url,
        "deploy_model": deploy.default_model,
    }
    return llm, info


def stage_researcher(topic: str, llm) -> dict:
    researcher = Researcher(llm, demo=False)
    result = researcher.execute({"topic": topic, "idea": {"topic": topic}})

    counts: dict[str, int] = {}
    for claim in result.get("key_claims", []):
        key = str(claim.get("research_classification") or "UNCLASSIFIED")
        counts[key] = counts.get(key, 0) + 1

    return {
        "stage": "researcher",
        "mode": "live",
        "fixtures_used": False,
        "llm_used": True,
        "scholarly_search_status": result.get("scholarly_search_status"),
        "semantic_assessment_status": result.get("semantic_assessment_status"),
        "source_status": result.get("source_status"),
        "relevant_source_count": result.get("relevant_source_count"),
        "queries_used": result.get("search_queries_used"),
        "classification_counts": counts,
        "source_verification_summary": result.get("source_verification_summary"),
        "research_provider_errors": result.get("research_provider_errors"),
        "split_claims": result.get("split_claims"),
        "dropped_candidate_count": len(result.get("dropped_candidates") or []),
        "dropped_claim_count": len(result.get("dropped_claims") or []),
        "evidence_backed_claims": [
            {
                "claim": _excerpt(claim.get("claim"), 300),
                "evidence_source_ids": claim.get("evidence_source_ids"),
                "direct_evidence_source_ids": (
                    claim.get("direct_evidence_source_ids")
                ),
                "source_name": _excerpt(claim.get("source_name"), 200),
                "source_url": claim.get("source_url"),
                "evidence_status": claim.get("evidence_status"),
            }
            for claim in result.get("key_claims", [])
            if str(claim.get("research_classification")) == "EVIDENCE_BACKED"
        ],
        "scholarly_sources": [
            _compact_source(s) for s in result.get("scholarly_sources", [])
        ],
        "uncertainty_notes": result.get("uncertainty_notes"),
        "_raw": result,
    }


# --------------------------------------------------------------- stage 4


def stage_gates(topic: str, research: dict, llm) -> dict:
    fact = FactChecker(llm, demo=False).execute({"research": research})
    validator = HandoffValidator()
    research_report = validator.validate("research", topic, {}, research)
    fact_report = validator.validate(
        "fact_check", topic, {"research": research}, fact
    )

    script_gate = {"opens": True, "error": None}
    try:
        _ensure_usable_evidence({"research": research})
    except ScriptSchemaError as exc:
        script_gate = {"opens": False, "error": str(exc)}

    return {
        "stage": "gates",
        "mode": "live",
        "fixtures_used": False,
        "fact_check": {
            "verdict": fact.get("verdict"),
            "source_review_required": fact.get("source_review_required"),
            "insufficient_evidence": fact.get("insufficient_evidence"),
            "claim_accounting": fact.get("claim_accounting"),
            "issues": fact.get("issues"),
        },
        "handoff_research_report": {
            "status": research_report.get("status"),
            "issues": research_report.get("issues"),
            "warnings": research_report.get("warnings"),
            "source_verification": research_report.get("source_verification"),
        },
        "handoff_fact_check_report": {
            "status": fact_report.get("status"),
            "issues": fact_report.get("issues"),
            "warnings": fact_report.get("warnings"),
        },
        "script_gate": script_gate,
        "produced_script": False,
        "produced_episode": False,
        "published": False,
    }


# --------------------------------------------------------------- reporting


def _print_retrieval(stage: dict) -> None:
    print("\nSTAGE 2 — LIVE RETRIEVAL (real providers, no LLM, no fixtures)")
    print("-" * 68)
    print(f"topic              : {stage['topic']}")
    print(f"query core         : {stage['query_core']}")
    print(
        "domain concepts    : "
        + ", ".join((stage.get("domain_concept_terms") or [])[:12])
    )
    print(f"domain gate active : {stage['requires_domain_concept']}")
    print(f"queries used       : {len(stage.get('queries_used') or [])}")
    for query in stage.get("queries_used") or []:
        print(f"    - {query}")
    print(f"planner status     : {stage.get('planner_status')}")
    print(f"retrieval status   : {stage.get('status')}")
    print(
        f"relevant / rejected: {stage['relevant_count']} / "
        f"{stage['rejected_count']}"
    )
    if stage.get("provider_errors"):
        print(f"provider errors    : {stage['provider_errors']}")
    if stage.get("search_errors"):
        for item in stage["search_errors"][:3]:
            print(f"search error       : {item['query']}: {item['error'][:160]}")

    if stage["relevant_sources"]:
        print("\n  RELEVANT (kept for evidence assessment):")
        for source in stage["relevant_sources"]:
            print(f"    + {source['title']}")
            print(
                f"      {source['source_id']} | {source['provider']} | "
                f"{source['publication_year']}"
            )
            print(
                "      domain concepts: "
                + ", ".join(source["domain_concept_hits"][:8])
            )
    if stage["rejected_candidates"]:
        print("\n  REJECTED before claim generation:")
        for item in stage["rejected_candidates"][:12]:
            print(
                f"    - [{item['rejection_stage']}] {item['title']}"
            )
            print(
                f"      topic terms: {item['strong_topic_hits']} | "
                f"domain concepts: {item['domain_concept_hits']}"
            )
        extra = len(stage["rejected_candidates"]) - 12
        if extra > 0:
            print(f"    … and {extra} more (see JSON output)")


def _print_researcher(stage: dict) -> None:
    print("\nSTAGE 3 — LIVE RESEARCHER (configured LLM provider)")
    print("-" * 68)
    print(f"search status      : {stage['scholarly_search_status']}")
    print(f"assessment status  : {stage['semantic_assessment_status']}")
    print(f"source status      : {stage['source_status']}")
    print(f"relevant sources   : {stage['relevant_source_count']}")
    print(f"classifications    : {stage['classification_counts']}")
    print(f"split claims       : {len(stage.get('split_claims') or [])}")
    summary = stage.get("source_verification_summary") or {}
    print(
        "evidence verified  : "
        f"{summary.get('evidence_verification')} "
        f"(identity: {summary.get('identity_status_counts')})"
    )
    for claim in stage["evidence_backed_claims"]:
        print(f"\n  EVIDENCE_BACKED: {claim['claim']}")
        print(f"      ids  : {claim['evidence_source_ids']}")
        print(f"      name : {claim['source_name']}")
        print(f"      url  : {claim['source_url']}")
        print(f"      state: {claim['evidence_status']}")
    for note in (stage.get("uncertainty_notes") or [])[-4:]:
        print(f"  note: {_excerpt(note, 220)}")


def _print_gates(stage: dict) -> None:
    print("\nSTAGE 4 — LIVE GATES (fact check + handoff validation)")
    print("-" * 68)
    fact = stage["fact_check"]
    print(f"fact verdict       : {fact['verdict']}")
    print(f"human review needed: {fact['source_review_required']}")
    print(f"insufficient evid. : {fact['insufficient_evidence']}")
    accounting = fact.get("claim_accounting") or {}
    print(
        "claim accounting   : "
        f"research={accounting.get('research_claim_count')} "
        f"eligible={accounting.get('eligible_factual_claim_count')} "
        f"assessed={accounting.get('claims_assessed_count')} "
        f"verified={accounting.get('claims_verified_count')} "
        f"rejected={accounting.get('claims_rejected_count')} "
        f"unresolved={accounting.get('unresolved_count')}"
    )
    research_report = stage["handoff_research_report"]
    print(f"research handoff   : {research_report['status']}")
    for issue in research_report.get("issues") or []:
        print(f"    issue  : {_excerpt(issue, 200)}")
    for warning in research_report.get("warnings") or []:
        print(f"    warning: {_excerpt(warning, 200)}")
    print(f"fact_check handoff : {stage['handoff_fact_check_report']['status']}")
    gate = stage["script_gate"]
    print(
        "script gate opens  : "
        + ("yes" if gate["opens"] else f"no — {gate['error']}")
    )
    print("script/episode/pub : none produced by this probe")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Live research-retrieval probe (real OpenAlex/Crossref)."
    )
    parser.add_argument("--topic", default=DEFAULT_TOPIC)
    parser.add_argument(
        "--with-llm",
        action="store_true",
        help="also run the full non-demo Researcher, FactChecker, and gates",
    )
    parser.add_argument("--timeout", type=int, default=25)
    parser.add_argument(
        "--mailto",
        default=None,
        help="contact e-mail for the OpenAlex polite pool (optional)",
    )
    parser.add_argument(
        "--settings", default=str(ROOT / "config" / "settings.json")
    )
    parser.add_argument(
        "--out", default=None, help="write the full JSON report to this path"
    )
    parser.add_argument("--json", action="store_true", help="print JSON only")
    args = parser.parse_args()

    settings = load_settings(Path(args.settings))

    report: dict = {
        "probe": "live_research_probe",
        "generated_at": _now(),
        "topic": args.topic,
        "mode": "live",
        "fixtures_used": False,
        "python": sys.version.split()[0],
    }

    if not args.json:
        print("TERRAMIND — LIVE RESEARCH RETRIEVAL PROBE")
        print("=" * 68)
        print(f"topic   : {args.topic}")
        print(f"started : {report['generated_at']}")

    # ------------------------------------------------ stage 1
    reachability = probe_reachability(args.timeout)
    report["reachability"] = reachability
    if not args.json:
        print("\nSTAGE 1 — PROVIDER REACHABILITY")
        print("-" * 68)
        for name, entry in reachability.items():
            print(
                f"{name:<10}: "
                f"{'REACHABLE' if entry['reachable'] else 'UNREACHABLE'} "
                f"(http={entry['http_status']})"
                + (f" {entry.get('error', '')}" if entry.get("error") else "")
            )

    if not any(entry["reachable"] for entry in reachability.values()):
        report["outcome"] = "PROVIDERS_UNREACHABLE"
        report["note"] = (
            "No scholarly provider answered, so NO live verification was "
            "possible. This is not a pass and not a code failure: rerun on a "
            "host with outbound access to api.openalex.org/api.crossref.org."
        )
        if args.out:
            Path(args.out).write_text(json.dumps(report, indent=2))
        if not args.json:
            print(f"\nOUTCOME: {report['outcome']} — {report['note']}")
        else:
            print(json.dumps(report, indent=2))
        return 2

    # ------------------------------------------------ stage 2
    retrieval = stage_retrieval(args.topic, args.timeout, args.mailto)
    report["retrieval"] = retrieval
    if not args.json:
        _print_retrieval(retrieval)

    # ------------------------------------------------ stages 3-4
    llm_info = None
    if args.with_llm:
        llm, llm_info = build_llm(settings)
        report["llm"] = llm_info
        if not args.json:
            active_provider = llm_info.get("active_provider") or llm_info.get("primary") or llm_info.get("provider_mode")
            active_configured = llm_info.get("active_configured", llm_info.get("deploy_configured", False))
            active_key_env = llm_info.get("active_api_key_env", "DEPLOY_API_KEY")
            print("\nLLM PROVIDER (credentials never printed)")
            print("-" * 68)
            print(f"provider mode      : {llm_info.get('provider_mode')}")
            print(f"active provider    : {active_provider} (via {llm_info.get('selected_via', 'config')})")
            print(f"primary            : {llm_info.get('primary')}")
            print(f"allow_fallback     : {llm_info.get('allow_fallback')}")
            print(f"active model       : {llm_info.get('active_model') or llm_info.get('deploy_model')}")
            print(f"active base url    : {llm_info.get('active_base_url') or llm_info.get('deploy_base_url')}")
            if active_key_env:
                print(
                    f"{active_key_env:<18} : "
                    + (
                        "configured (value redacted)"
                        if active_configured
                        else f"MISSING — export {active_key_env} first"
                    )
                )
            if llm_info.get("allow_fallback"):
                print(
                    "WARNING: llm.allow_fallback is true in "
                    "config/settings.json; production runs are expected to "
                    "keep it false so a provider failure cannot silently "
                    "switch models."
                )

        active_provider = llm_info.get("active_provider") or llm_info.get("primary") or llm_info.get("provider_mode")
        active_configured = llm_info.get("active_configured", llm_info.get("deploy_configured", False))
        if not active_configured and active_provider != "ollama" and llm_info.get("provider_mode") != "ollama":
            needed_env = llm_info.get("active_api_key_env") or "GEMINI_API_KEY"
            report["outcome"] = "LLM_NOT_CONFIGURED"
            report["note"] = (
                "Live retrieval was verified, but the full non-demo "
                f"Researcher needs a configured provider: export {needed_env} "
                "or select TERRAMIND_LLM_PROVIDER=ollama and rerun with --with-llm."
            )
            if args.out:
                Path(args.out).write_text(json.dumps(report, indent=2))
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                print(f"\nOUTCOME: {report['outcome']} — {report['note']}")
            return 3

        researcher_stage = stage_researcher(args.topic, llm)
        raw_research = researcher_stage.pop("_raw")
        report["researcher"] = researcher_stage
        if not args.json:
            _print_researcher(researcher_stage)

        gates = stage_gates(args.topic, raw_research, llm)
        report["gates"] = gates
        if not args.json:
            _print_gates(gates)

    # ------------------------------------------------ outcome
    blocked = False
    if args.with_llm and "gates" in report:
        blocked = (
            report["gates"]["handoff_research_report"]["status"] == "BLOCKED"
        )

    if retrieval["status"] != "COMPLETED" or retrieval["relevant_count"] == 0:
        report["outcome"] = "NO_RELEVANT_LIVE_SOURCES"
        code = 1
    elif blocked:
        report["outcome"] = "RESEARCH_HANDOFF_BLOCKED"
        code = 1
    else:
        report["outcome"] = (
            "LIVE_RETRIEVAL_VERIFIED_WITH_LLM_GATES"
            if args.with_llm else "LIVE_RETRIEVAL_VERIFIED"
        )
        code = 0

    report["exit_code"] = code
    report["live_verification_scope"] = {
        "retrieval_and_relevance_gate": True,
        "llm_claim_generation_and_evidence_mapping": bool(args.with_llm),
        "script_generation": False,
        "episode_render": False,
        "publication": False,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2))

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("\n" + "=" * 68)
        print(f"OUTCOME: {report['outcome']} (exit {code})")
        if args.out:
            print(f"report : {args.out}")
        print(
            "Reminder: retrieved candidates are never verified evidence. "
            "Identity/metadata checks do not establish support for a claim."
        )

    return code


if __name__ == "__main__":
    sys.exit(main())
