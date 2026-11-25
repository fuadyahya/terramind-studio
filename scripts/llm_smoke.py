#!/usr/bin/env python3
"""Unified LLM provider smoke test and health diagnostic — TerraMind Phase 1.

Supports all three explicitly selectable providers with ZERO silent fallback:
  - gemini  (Google Gemini API Free Tier — preferred cloud option)
  - deploy  (DeepSeek via Deploy Models — selectable cloud alternative)
  - ollama  (Local Ollama daemon — selectable local option)
  - auto    (Uses config/settings.json + TERRAMIND_LLM_PROVIDER override)

Never prints credentials. Stdlib + project modules only.

Usage:
    python scripts/llm_smoke.py --provider ollama
    python scripts/llm_smoke.py --provider gemini --list-models
    python scripts/llm_smoke.py --provider deploy --health-only
    python scripts/llm_smoke.py --json

Exit codes:
    0  provider healthy and structured JSON smoke call succeeded (or --health-only healthy)
    1  provider/contract failure
    2  provider not configured (missing required API key)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.llm import (  # noqa: E402
    DeployClient,
    GeminiClient,
    LLMError,
    OllamaClient,
    resolve_llm_selection,
)
from core.utils import load_settings, parse_json_response  # noqa: E402


def _build_client(provider: str, llm_cfg: dict):
    if provider == "gemini":
        return GeminiClient(llm_cfg.get("gemini", llm_cfg))
    if provider == "deploy":
        return DeployClient(llm_cfg.get("deploy", llm_cfg))
    if provider == "ollama":
        return OllamaClient(llm_cfg.get("ollama", llm_cfg))
    raise LLMError(f"Unsupported provider for smoke test: {provider!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="TerraMind LLM provider health diagnostic & structured JSON smoke test"
    )
    parser.add_argument(
        "--provider",
        choices=["auto", "gemini", "deploy", "ollama"],
        default="auto",
        help="Explicit provider to test (default: auto from config/env)",
    )
    parser.add_argument(
        "--model",
        help="Optional explicit model override for this smoke call",
    )
    parser.add_argument(
        "--health-only",
        action="store_true",
        help="Run health and model availability diagnostics without a generation call",
    )
    parser.add_argument(
        "--list-models",
        action="store_true",
        help="Include available model IDs from the provider's model catalog",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Timeout in seconds for health/model-catalog requests (default: 10)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON only",
    )
    args = parser.parse_args(argv)

    settings = load_settings(ROOT / "config" / "settings.json")
    llm_cfg = settings.get("llm", {})
    selection = resolve_llm_selection(llm_cfg)
    provider = selection["active_provider"] if args.provider == "auto" else args.provider

    client = _build_client(provider, llm_cfg)
    client.set_agent_context("LLM Smoke Test")
    health = client.check_health(verify_model=True, timeout=args.timeout)

    output: dict = {
        "provider": provider,
        "selected_via": "cli" if args.provider != "auto" else selection["selected_via"],
        "health": health,
        "smoke": None,
    }

    if not args.json:
        print(f"TERRAMIND — LLM PROVIDER DIAGNOSTIC ({provider.upper()})")
        print("=" * 56)
        print(f"base_url        : {health.get('base_url')}")
        print(f"model           : {args.model or health.get('model')}")
        print(f"configured      : {health.get('configured')}")
        print(f"reachable       : {health.get('reachable')}")
        print(f"model_available : {health.get('model_available')}")
        if health.get("error"):
            print(f"health_error    : {health['error']}")
        if args.list_models:
            models = health.get("available_models") or health.get("available_models_sample") or []
            print(f"models ({len(models)})     : {', '.join(models[:20])}")

    if not health.get("configured"):
        output["status"] = "NOT_CONFIGURED"
        if args.json:
            print(json.dumps(output, indent=2))
        else:
            print("RESULT: NOT_CONFIGURED (export required API key; no silent fallback)")
        return 2

    if args.health_only:
        output["status"] = "HEALTHY" if health.get("healthy") else "UNHEALTHY"
        if args.json:
            print(json.dumps(output, indent=2))
        else:
            print(f"RESULT: {output['status']}")
        return 0 if health.get("healthy") else 1

    try:
        raw = client.chat_json(
            "You are a connectivity and structured-output smoke test for TerraMind Studio. "
            "Return exactly one JSON object and nothing else.",
            {
                "task": (
                    "Reply with a JSON object containing keys: "
                    "\"ok\" (boolean true), \"provider\" (string), and \"echo\" (\"terramind-phase1\")."
                )
            },
            model=args.model,
        )
    except LLMError as exc:
        output["status"] = "FAILED"
        output["smoke"] = {
            "ok": False,
            "error_type": type(exc).__name__,
            "category": getattr(exc, "category", None),
            "error": str(exc),
            "metrics": client.last_metrics,
        }
        if args.json:
            print(json.dumps(output, indent=2))
        else:
            print(f"SMOKE FAILED: [{type(exc).__name__}] {exc}")
        return 1

    try:
        parsed = parse_json_response(raw)
    except ValueError as exc:
        output["status"] = "FAILED"
        output["smoke"] = {
            "ok": False,
            "error_type": "InvalidJSONContract",
            "error": str(exc),
            "raw_excerpt": raw[:300],
            "metrics": client.last_metrics,
        }
        if args.json:
            print(json.dumps(output, indent=2))
        else:
            print(f"SMOKE FAILED: invalid JSON contract: {exc}")
        return 1

    metrics = {
        k: client.last_metrics.get(k)
        for k in (
            "provider",
            "model",
            "agent_role",
            "status",
            "finish_reason",
            "latency_ms",
            "input_tokens",
            "output_tokens",
            "total_tokens",
        )
    }
    output["status"] = "OK"
    output["smoke"] = {
        "ok": True,
        "parsed": parsed,
        "metrics": metrics,
    }
    if args.json:
        print(json.dumps(output, indent=2))
    else:
        print("response        :", json.dumps(parsed, ensure_ascii=False)[:300])
        print("metrics         :", json.dumps(metrics))
        print(f"SMOKE OK: {provider} ({metrics['model']}) answered with valid structured JSON.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
