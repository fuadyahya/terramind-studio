#!/usr/bin/env python3
"""Deploy Models (DeepSeek V4.1 Flash) API smoke test — P0 acceptance check.

Runs one real, minimal OpenAI-compatible chat completion through
core.llm.DeployClient and reports redacted telemetry. The API key is never
printed and is redacted from any error text.

WSL usage:
    cd ~/curiosity_lab_studio          # or wherever the project lives
    source .venv/bin/activate
    export DEPLOY_API_KEY='your-key'   # never commit this
    # optional overrides:
    # export DEPLOY_BASE_URL='https://api-cdn.deploy.com/api/v1'
    # export DEPLOY_MODEL='deepseek-ai/deepseek-v4.1-flash-1017'
    python scripts/deploy_smoke.py

Exit codes: 0 = smoke OK, 1 = provider/contract failure, 2 = not configured.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.llm import DeployClient, DeployError  # noqa: E402
from core.utils import load_settings  # noqa: E402


def main() -> int:
    settings = load_settings(ROOT / "config" / "settings.json")
    client = DeployClient(settings.get("llm", {}).get("deploy", {}))

    print("TERRAMIND — DEPLOY (DEEPSEEK) API SMOKE TEST")
    print("=" * 48)
    print(f"base_url : {client.base_url}")
    print(f"model    : {client.default_model}")
    print(f"lite     : {client.lite_model}")
    print(f"timeout  : {client.timeout}s, retries: {client.max_retries}")
    print(
        "api key  : "
        + ("configured (value redacted)" if client.is_configured()
           else "MISSING — export DEPLOY_API_KEY first")
    )
    if not client.is_configured():
        return 2

    try:
        raw = client.chat_json(
            "You are a connectivity smoke test for the TerraMind studio. "
            "Return exactly one JSON object and nothing else.",
            {
                "task": (
                    "Reply with a JSON object: {\"ok\": true, \"model\": \"<the model "
                    "name you are serving>\"}. No other keys."
                )
            },
        )
    except DeployError as exc:
        print(f"SMOKE FAILED: [{exc.category}] {exc}")
        return 1

    metrics = client.last_metrics
    print("response :", raw[:400])
    print(
        "metrics  :",
        json.dumps({
            key: metrics.get(key)
            for key in (
                "provider", "model", "status", "latency_ms",
                "input_tokens", "output_tokens", "total_tokens",
            )
        }),
    )

    try:
        parsed = json.loads(raw)
    except ValueError:
        print("SMOKE FAILED: response was not valid JSON (structured-output contract).")
        return 1
    if not isinstance(parsed, dict):
        print("SMOKE FAILED: response JSON was not an object.")
        return 1

    print("SMOKE OK: Deploy provider answered with structured JSON output.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
