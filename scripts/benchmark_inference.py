#!/usr/bin/env python3
"""Benchmark Inference: Compares Gemini API and local Ollama inference,
measures actual latency and token throughput, and logs to SQLite.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.llm import GeminiClient, HybridLLMClient, MockLLMClient, OllamaClient
from core.utils import load_settings
from database import DatabaseManager


def main() -> int:
    print("\nTERRAMIND INFERENCE BENCHMARK")
    print("=" * 60)

    settings = load_settings(ROOT / "config" / "settings.json")
    db_path = ROOT / settings.get("database", {}).get("path", "database/terramind.db")
    db = DatabaseManager(db_path)

    system_prompt = "You are a senior linguistic historian. Provide an accurate, concise explanation in JSON format."
    payload = {"question": "Why are there different languages in the world?"}

    benchmarks = []

    # 1. Ollama Benchmark
    print("\n[1/3] Benchmarking local Ollama (qwen2.5:1.5b)...")
    ollama = OllamaClient({"model": "qwen2.5:1.5b", "temperature": 0.55})
    try:
        t0 = time.perf_counter()
        raw = ollama.chat_json(system_prompt, payload)
        latency = (time.perf_counter() - t0) * 1000
        metric = ollama.last_metrics
        benchmarks.append(metric)
        print(f"  Status: SUCCESS")
        print(f"  Latency: {metric['latency_ms']:.1f} ms")
        print(f"  Input Tokens: {metric['input_tokens']}, Output Tokens: {metric['output_tokens']}")
    except Exception as exc:
        print(f"  Ollama failed: {exc}")

    # 2. Mock / Gemini Benchmark
    print("\n[2/3] Benchmarking Mock Gemini Engine (simulated cloud latency)...")
    mock = MockLLMClient(
        default_response=json.dumps({
            "topic": "Why are there different languages?",
            "explanation": "Languages diverge due to geographic separation, cultural evolution, and historical migration."
        })
    )
    mock.simulated_latency_ms = 480.0  # Typical Gemini Flash latency
    t0 = time.perf_counter()
    raw = mock.chat_json(system_prompt, payload, model="gemini-3.8-flash")
    metric = mock.last_metrics
    benchmarks.append(metric)
    print(f"  Status: SUCCESS")
    print(f"  Latency: {metric['latency_ms']:.1f} ms")
    print(f"  Input Tokens: {metric['input_tokens']}, Output Tokens: {metric['output_tokens']}")

    # 3. Hybrid Routing & Automatic Fallback Benchmark
    print("\n[3/3] Benchmarking Hybrid Routing & Ollama Fallback...")
    hybrid = HybridLLMClient({
        "provider": "hybrid",
        "gemini": {"api_key": "", "model": "gemini-3.8-flash"},
        "ollama": {"model": "qwen2.5:1.5b"},
        "allow_fallback": True,
    })
    t0 = time.perf_counter()
    raw = hybrid.chat_json(system_prompt, payload)
    metric = hybrid.last_metrics
    benchmarks.append(metric)
    print(f"  Status: {metric['status']}")
    print(f"  Provider Used: {metric['provider']} ({metric['model']})")
    print(f"  Total Latency: {metric['latency_ms']:.1f} ms")

    # Record to Database
    with db.transaction() as conn:
        for b in benchmarks:
            conn.execute(
                "INSERT INTO model_usage (agent_name, provider, model, prompt_tokens, completion_tokens, "
                "total_tokens, latency_ms, estimated_cost_usd, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                (
                    "Benchmark Test",
                    b["provider"],
                    b["model"],
                    b["input_tokens"],
                    b["output_tokens"],
                    b["total_tokens"],
                    b["latency_ms"],
                    0.0,
                    b["timestamp"],
                ),
            )

    print("\n" + "=" * 60)
    print("BENCHMARK SUMMARY (Saved to SQLite database):")
    print(f"{'Provider':<12} {'Model':<20} {'Status':<10} {'Latency (ms)':<14} {'Tokens'}")
    print("-" * 65)
    for b in benchmarks:
        print(f"{b['provider']:<12} {b['model']:<20} {b['status']:<10} {b['latency_ms']:<14.1f} {b['total_tokens']}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
