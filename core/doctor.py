from __future__ import annotations

import os
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from core.llm import (
    DeployClient,
    GeminiClient,
    LLMError,
    SUPPORTED_REAL_PROVIDERS,
    resolve_llm_selection,
)

# Base production binary hints required for delivery.
PRODUCTION_BINARY_HINTS = ("ffmpeg", "ffprobe")


def _active_provider_requirements(active_provider: str) -> tuple[str, ...]:
    """Return doctor check labels required for real production with active_provider."""
    if active_provider == "gemini":
        return ("LLM provider policy", "Gemini API key", "Optional pocket-tts")
    if active_provider == "deploy":
        return ("LLM provider policy", "Deploy API key (DeepSeek)", "Optional pocket-tts")
    if active_provider == "ollama":
        return ("LLM provider policy", "Ollama API reachable", "Optional pocket-tts")
    return ("LLM provider policy", "Optional pocket-tts")


def run_doctor(settings: dict[str, Any], root: Path,
               require_production: bool = False) -> int:
    """Environment + configuration check.

    require_production=True additionally fails when a real (non-demo) episode
    could not be produced right now for the explicitly selected provider
    (Gemini API Free Tier, DeepSeek Deploy, or local Ollama), plus ffmpeg/
    ffprobe and pocket-tts. Demo runs are unaffected either way.
    """
    print("\nTERRAMIND AI CONTENT FACTORY — ENVIRONMENT CHECK\n" + "=" * 48)
    checks: list[tuple[str, bool, str]] = []

    checks.append(("Python >= 3.10", __import__("sys").version_info >= (3, 10), __import__("sys").version.split()[0]))
    checks.append(("Project config", (root / "config" / "settings.json").exists(), "config/settings.json"))
    checks.append(("Output folder writable", (root / "outputs").exists(), str(root / "outputs")))

    # Database check
    from database import DatabaseManager
    db_path = root / settings.get("database", {}).get("path", "database/terramind.db")
    try:
        db = DatabaseManager(db_path)
        with db.transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table';")
            count = cursor.fetchone()[0]
        checks.append(("SQLite database", count > 0, f"{db_path.name} ({count} tables)"))
    except Exception as exc:
        checks.append(("SQLite database", False, str(exc)))

    # Binaries
    for binary in [settings["production"].get("blender_binary", "blender"), settings["production"].get("ffmpeg_binary", "ffmpeg"), "ffprobe", "ollama"]:
        found = shutil.which(binary)
        checks.append((f"{binary} installed", found is not None, found or "not found"))

    llm = settings.get("llm", {})
    try:
        selection = resolve_llm_selection(llm)
        selection_error = None
    except LLMError as exc:
        selection = {
            "provider": str(llm.get("provider", "hybrid")).lower(),
            "primary": str(llm.get("primary", "gemini")).lower(),
            "active_provider": "invalid",
            "allow_fallback": bool(llm.get("allow_fallback", True)),
            "selected_via": "invalid",
        }
        selection_error = str(exc)

    allow_fallback = bool(selection["allow_fallback"])
    active_provider = str(selection["active_provider"])
    primary_provider = str(selection["primary"])
    policy_ok = (
        selection_error is None
        and active_provider in SUPPORTED_REAL_PROVIDERS
        and not allow_fallback
    )

    absent_detail = (
        "Not set — production FAILS (Ollama fallback disabled)"
        if not allow_fallback
        else "Not set (Ollama fallback active)"
    )

    checks.append((
        "LLM provider policy",
        policy_ok,
        (
            f"active={active_provider}, primary={primary_provider}, "
            f"allow_fallback={allow_fallback}"
            + (
                f" — {active_provider} only; a provider failure fails the job"
                if policy_ok
                else f" — EXPECTED: active in {SUPPORTED_REAL_PROVIDERS}, allow_fallback=false"
                     + (f" ({selection_error})" if selection_error else "")
            )
        ),
    ))

    # Gemini check (preferred cloud option)
    gemini_cfg = llm.get("gemini", {}) if isinstance(llm.get("gemini"), dict) else {}
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    preferred_model = (
        os.environ.get("GEMINI_MODEL", "").strip()
        or str(gemini_cfg.get("model", "")).strip()
        or GeminiClient.DEFAULT_MODEL
    )
    gemini_base = (
        os.environ.get("GEMINI_BASE_URL", "").strip()
        or str(gemini_cfg.get("base_url", "")).strip()
        or GeminiClient.DEFAULT_BASE_URL
    ).rstrip("/")
    checks.append((
        "Gemini API key",
        bool(gemini_key),
        f"Configured ({preferred_model})" if gemini_key else absent_detail,
    ))
    if gemini_key:
        try:
            req = urllib.request.Request(
                f"{gemini_base}/models",
                headers={"x-goog-api-key": gemini_key},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                checks.append(("Gemini API reachable", response.status == 200, gemini_base))
        except urllib.error.HTTPError as exc:
            checks.append(("Gemini API reachable", False, f"HTTP {exc.code} from {gemini_base}"))
        except Exception:
            checks.append(("Gemini API reachable", False, f"Cannot reach {gemini_base}"))

    # Deploy Models (DeepSeek) check — key presence only; never print the key.
    deploy_cfg = llm.get("deploy", {}) if isinstance(llm.get("deploy"), dict) else {}
    deploy_key = os.environ.get("DEPLOY_API_KEY", "").strip()
    deploy_model = (
        os.environ.get("DEPLOY_MODEL", "").strip()
        or str(deploy_cfg.get("model", "")).strip()
        or DeployClient.DEFAULT_MODEL
    )
    deploy_base = (
        os.environ.get("DEPLOY_BASE_URL", "").strip()
        or str(deploy_cfg.get("base_url", "")).strip()
        or DeployClient.DEFAULT_BASE_URL
    ).rstrip("/")
    checks.append((
        "Deploy API key (DeepSeek)",
        bool(deploy_key),
        f"Configured ({deploy_model})" if deploy_key else absent_detail,
    ))
    if deploy_key:
        try:
            req = urllib.request.Request(
                f"{deploy_base}/models",
                headers={"Authorization": f"Bearer {deploy_key}"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                checks.append(("Deploy API reachable", response.status == 200, deploy_base))
        except urllib.error.HTTPError as exc:
            checks.append(("Deploy API reachable", False, f"HTTP {exc.code} from {deploy_base}"))
        except Exception:
            checks.append(("Deploy API reachable", False, f"Cannot reach {deploy_base}"))

    # Ollama check
    ollama_cfg = llm.get("ollama", llm) if isinstance(llm.get("ollama"), dict) else llm
    base_url = (
        os.environ.get("OLLAMA_BASE_URL", "").strip()
        or str(ollama_cfg.get("base_url", "http://127.0.0.1:11434")).strip()
    ).rstrip("/")
    try:
        req = urllib.request.Request(f"{base_url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=3) as response:
            checks.append(("Ollama API reachable", response.status == 200, base_url))
    except (urllib.error.URLError, TimeoutError):
        checks.append((
            "Ollama API reachable", False,
            "Start Ollama first"
            + ("" if allow_fallback or active_provider == "ollama"
               else " (not required: fallback disabled)"),
        ))

    # Optional packages
    optional_commands = ["pocket-tts"]
    for binary in optional_commands:
        found = shutil.which(binary)
        checks.append((f"Optional {binary}", found is not None, found or "not installed"))

    import importlib.util
    for module_name, label in [
        ("faster_whisper", "Optional faster-whisper package"),
        ("googleapiclient", "Optional Google API package"),
    ]:
        installed = importlib.util.find_spec(module_name) is not None
        checks.append((label, installed, "installed" if installed else "not installed"))

    for name, ok, detail in checks:
        mark = "[OK]" if ok else "[--]"
        print(f"{mark:5} {name:<30} {detail}")

    # ---- real production readiness (active provider + pocket-tts + ffmpeg) --
    required_names = list(_active_provider_requirements(active_provider)) + [
        name for name, _ok, _detail in checks
        if any(hint in name for hint in PRODUCTION_BINARY_HINTS)
    ]
    by_name = {name: (ok, detail) for name, ok, detail in checks}
    missing = [(name, by_name[name][1]) for name in required_names
               if name in by_name and not by_name[name][0]]
    print("\nREAL PRODUCTION READINESS (non-demo episode)")
    print("-" * 48)
    for name in required_names:
        ok, detail = by_name.get(name, (False, "check not run"))
        print(f"{'[OK]' if ok else '[--]':5} {name:<30} {detail}")
    if missing:
        print(f"\n  {len(missing)} requirement(s) missing — a real production "
              "run cannot proceed:")
        for name, detail in missing:
            print(f"    - {name}: {detail}")
    else:
        print(f"\n  All production requirements met: {active_provider} LLM "
              "(no fallback), pocket-tts narration, ffmpeg/ffprobe delivery chain.")

    print("\nDemo mode works without Ollama, Blender, or FFmpeg:")
    print("  python studio.py run --demo --topic \"Why is space silent?\" --pillar science")
    if require_production and missing:
        print("\n--production requested: failing because the requirements "
              "above are missing.")
        return 1
    core_names = {
        "Python >= 3.10", "Project config", "Output folder writable",
        "SQLite database", "LLM provider policy",
    }
    missing_core = [item for item in checks if item[0] in core_names
                    and not item[1]]
    if missing_core:
        print("\nBlocking issues:")
        for name, _ok, detail in missing_core:
            print(f"  - {name}: {detail}")
    return 1 if missing_core else 0
