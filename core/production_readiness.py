"""Production readiness: prove the real dependencies exist BEFORE a job starts.

A live TerraMind episode consumes four things that have no substitute:

* a **Deploy** credential and a reachable Deploy endpoint (the only LLM
  provider — `llm.allow_fallback` is `false`, so there is no silent switch to a
  local model),
* **live scholarly retrieval** (OpenAlex / Crossref) so claims can be
  evidence-backed instead of drafted,
* the **pocket-tts** CLI so narration is synthesised rather than lifted from a
  pre-generated takes folder,
* **ffmpeg/ffprobe** for the delivery chain and its measurements.

Checking these *after* a job directory, a database row and a partial render
exist is how demo output ends up looking like production. This module therefore
reports readiness as data, and every caller refuses to create anything until it
is satisfied:

* `production/water/site.py` → **409** with the blockers, no job id, no row;
* `studio.py produce` → non-zero exit before the pipeline is constructed;
* `scripts/live_acceptance.sh` → step 1 of the live acceptance sequence.

Nothing here mutates state, reads a secret value, or performs an LLM call. The
network probes are unauthenticated HEAD/GET requests with short timeouts; the
Deploy *credential contract* is tested separately by `scripts/deploy_smoke.py`.
"""
from __future__ import annotations

import concurrent.futures
import dataclasses
import json
import os
import shutil
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Scholarly providers the researcher retrieves from. Same endpoints as
# scripts/live_research_probe.py — kept here so the pre-flight does not import
# a diagnostics script.
RESEARCH_PROVIDER_URLS = {
    "openalex": "https://api.openalex.org/works?per-page=1",
    "crossref": "https://api.crossref.org/works?rows=1",
}

# pocket-tts fetches its model weights from Hugging Face the first time it
# generates speech, so a host with the binary installed but no cached weights
# and no outbound route still fails — at the takes stage, mid-job. Both facts
# are reported here so the failure happens before the job exists.
TTS_MODEL_SOURCE = "https://huggingface.co/kyutai/pocket-tts"

USER_AGENT = "TerraMindStudio/1.2 (+production-readiness-preflight)"


def tts_weights_cached(home: Path | str | None = None) -> tuple[bool, str]:
    """Has pocket-tts already downloaded its weights on this host?"""
    hub = Path(home if home is not None else Path.home()) / ".cache" / \
        "huggingface" / "hub"
    if not hub.is_dir():
        return False, f"{hub} absent"
    try:
        matches = sorted(entry.name for entry in hub.iterdir()
                         if "pocket-tts" in entry.name.lower()
                         or "kyutai" in entry.name.lower())
    except OSError as exc:
        return False, f"{hub} unreadable ({exc})"
    if matches:
        return True, "cached: " + ", ".join(matches[:4])
    return False, f"{hub} holds no kyutai/pocket-tts weights"

CATEGORIES = ("policy", "credentials", "binaries", "network", "inputs", "storage")


@dataclasses.dataclass(frozen=True)
class Requirement:
    """One pre-flight check. `detail` never contains a credential."""

    key: str
    label: str
    category: str
    satisfied: bool
    detail: str
    blocking: bool = True
    fix: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class ReadinessReport:
    mode: str                      # "production" | "demo"
    ready: bool
    requirements: tuple[Requirement, ...]
    checked_at: str
    network_checked: bool
    configuration: dict[str, Any]

    @property
    def blockers(self) -> list[str]:
        return [f"{requirement.label}: {requirement.detail}"
                for requirement in self.requirements
                if requirement.blocking and not requirement.satisfied]

    @property
    def satisfied_keys(self) -> list[str]:
        return [r.key for r in self.requirements if r.satisfied]

    @property
    def missing_keys(self) -> list[str]:
        return [r.key for r in self.requirements
                if r.blocking and not r.satisfied]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "ready": self.ready,
            "blockers": self.blockers,
            "missing": self.missing_keys,
            "missing_keys": self.missing_keys,
            "satisfied": self.satisfied_keys,
            "satisfied_keys": self.satisfied_keys,
            "network_checked": self.network_checked,
            "requirements": [requirement.to_dict()
                             for requirement in self.requirements],
            "configuration": self.configuration,
            "checked_at": self.checked_at,
            "note": (
                "A production run needs every blocking requirement satisfied. "
                "Demo runs (--demo, voice_backend=file) are labelled as demo "
                "everywhere and are never accepted by "
                "scripts/verify_production.py."
                if self.mode == "production" else
                "Demo readiness only covers the render chain; the resulting "
                "job is labelled demo and is not real production."
            ),
        }

    def render_text(self) -> str:
        """Human-readable block for the CLI and the acceptance script."""
        lines = [
            f"PRODUCTION READINESS — mode {self.mode.upper()}"
            if self.mode == "production" else
            f"DEMO READINESS — mode {self.mode.upper()}",
            "=" * 60,
        ]
        for category in CATEGORIES:
            group = [r for r in self.requirements if r.category == category]
            if not group:
                continue
            lines.append(f"[{category}]")
            for requirement in group:
                mark = "[OK]" if requirement.satisfied else (
                    "[!!]" if requirement.blocking else "[--]")
                lines.append(f"  {mark:5} {requirement.label:<34} "
                             f"{requirement.detail}")
                if not requirement.satisfied and requirement.fix:
                    lines.append(f"        fix: {requirement.fix}")
        lines.append("")
        lines.append("READY — a real production job may be created"
                     if self.ready else
                     f"NOT READY — {len(self.blockers)} blocking requirement(s):")
        for blocker in self.blockers:
            lines.append(f"  - {blocker}")
        return "\n".join(lines)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def probe_url(url: str, timeout: float = 4.0,
              headers: dict[str, str] | None = None) -> tuple[bool, str]:
    """Reachability only: any HTTP status counts as reachable."""
    request = urllib.request.Request(url, method="GET",
                                     headers={"User-Agent": USER_AGENT,
                                              **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return True, f"reachable (HTTP {response.status})"
    except urllib.error.HTTPError as exc:
        # 401/403 still prove the endpoint answered.
        return True, f"reachable (HTTP {exc.code})"
    except Exception as exc:  # URLError, timeout, TLS, DNS
        return False, f"unreachable ({type(exc).__name__}: {exc})"


def _probe_all(urls: dict[str, str], timeout: float) -> dict[str, tuple[bool, str]]:
    """Probe every URL concurrently so the pre-flight stays under one timeout."""
    results: dict[str, tuple[bool, str]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(urls)) as pool:
        futures = {pool.submit(probe_url, url, timeout): name
                   for name, url in urls.items()}
        for future in concurrent.futures.as_completed(futures):
            results[futures[future]] = future.result()
    return results


def _binary(settings: dict[str, Any], *keys: str, default: str = "") -> str:
    for key in keys:
        section, _, name = key.partition(".")
        value = (settings.get(section) or {}).get(name) if "." in key else None
        if value:
            return str(value)
    return default


def llm_configuration(settings: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
    """The LLM facts a production job must record. No secret values."""
    from core.llm import LLMError, resolve_llm_selection
    llm = settings.get("llm") or {}
    try:
        return resolve_llm_selection(llm, env=env)
    except LLMError as exc:
        return {
            "provider": str(llm.get("provider", "hybrid")),
            "primary": str(llm.get("primary", "gemini")),
            "active_provider": "invalid",
            "fallback_engine": str(llm.get("fallback", "ollama")),
            "allow_fallback": bool(llm.get("allow_fallback", True)),
            "model": "",
            "lite_model": "",
            "base_url": "",
            "api_key_env": None,
            "requires_api_key": False,
            "api_key_present": False,
            "api_key_length": 0,
            "selected_via": "invalid",
            "selection_error": str(exc),
        }


def check_readiness(
    settings: dict[str, Any],
    root: Path,
    *,
    demo: bool = False,
    voice_backend: str = "pocket_tts",
    takes_dir: str | None = None,
    check_network: bool = True,
    network_timeout: float = 4.0,
    env: dict[str, str] | None = None,
    script_source: str = "ai",
) -> ReadinessReport:
    """Report whether a job may be created right now.

    `demo=False` is the production contract: Deploy-only LLM, live research
    providers, pocket-tts narration, no fixture takes. `demo=True` reports only
    what a demo run needs (the render chain) and says so explicitly — a demo
    report is never `mode: production`.
    """
    env = dict(os.environ if env is None else env)
    root = Path(root)
    configuration = llm_configuration(settings, env)
    requirements: list[Requirement] = []

    def add(key: str, label: str, category: str, satisfied: bool, detail: str,
            blocking: bool = True, fix: str = "") -> None:
        requirements.append(Requirement(key=key, label=label, category=category,
                                        satisfied=bool(satisfied),
                                        detail=detail, blocking=blocking,
                                        fix=fix))

    audio_cfg = settings.get("audio") or {}
    production_cfg = settings.get("production") or {}
    ffmpeg_name = str(production_cfg.get("ffmpeg_binary")
                      or audio_cfg.get("ffmpeg_path") or "ffmpeg")
    ffprobe_name = str(production_cfg.get("ffprobe_binary")
                       or audio_cfg.get("ffprobe_path") or "ffprobe")

    # ---- render chain (needed for demo AND production) --------------------
    for name, label in ((ffmpeg_name, "ffmpeg"), (ffprobe_name, "ffprobe")):
        path = shutil.which(name)
        add(f"{label}_binary", f"{label} installed", "binaries", bool(path),
            path or "not on PATH",
            fix=f"sudo apt install -y {label}")

    if demo:
        if str(voice_backend) == "file":
            takes = (root / str(takes_dir)) if takes_dir else None
            present = bool(takes and takes.is_dir()
                           and any(takes.glob("take*.wav")))
            add("fixture_takes_present", "Fixture takes folder", "inputs",
                present,
                (f"{takes} ({len(list(takes.glob('take*.wav')))} WAV files)"
                 if present else
                 f"missing or empty: {takes_dir or '(not given)'}"),
                fix="Point --takes-dir at a folder with take1..takeN.wav")
        configuration["mode"] = "demo"
        report = ReadinessReport(
            mode="demo",
            ready=all(r.satisfied for r in requirements if r.blocking),
            requirements=tuple(requirements),
            checked_at=_now(),
            network_checked=False,
            configuration=configuration,
        )
        return report

    # ---- policy: explicit provider selection, no silent fallback ----------
    from core.llm import SUPPORTED_REAL_PROVIDERS
    active_provider = configuration.get("active_provider", "")
    primary = configuration["primary"]
    policy_ok = (
        active_provider in SUPPORTED_REAL_PROVIDERS
        and not configuration["allow_fallback"]
        and not configuration.get("selection_error")
    )
    add("llm_policy", "LLM provider policy", "policy", policy_ok,
        (f"active_provider={active_provider}, primary={primary}, "
         f"allow_fallback={configuration['allow_fallback']}"
         + (f" — {active_provider} only; a provider failure fails the job" if policy_ok
            else f" — EXPECTED active_provider in {SUPPORTED_REAL_PROVIDERS}, allow_fallback=false"
                 + (f" ({configuration['selection_error']})" if configuration.get("selection_error") else ""))),
        fix='config/settings.json: set llm.primary="gemini"|"deploy"|"ollama" '
            '(or TERRAMIND_LLM_PROVIDER) and llm.allow_fallback=false')

    safety = settings.get("safety") or {}
    human_review = bool(safety.get("require_human_review_before_publish", True))
    auto_publish = bool(safety.get("auto_publish_enabled", False))
    add("safety_policy", "Human review / no auto-publish", "policy",
        human_review and not auto_publish,
        f"require_human_review_before_publish={human_review}, "
        f"auto_publish_enabled={auto_publish}",
        fix="config/settings.json: keep human review on and auto-publish off")

    # ---- credentials / model for active provider --------------------------
    key_present = configuration["api_key_present"]
    if active_provider == "gemini":
        add("gemini_api_key", "Gemini API key (Free Tier)", "credentials",
            key_present,
            (f"GEMINI_API_KEY set ({configuration['api_key_length']} chars)"
             if key_present else
             "GEMINI_API_KEY not set — production FAILS (no silent fallback)"),
            fix='export GEMINI_API_KEY="..."   # current shell only, never committed')
        add("gemini_model", "Gemini model configured", "credentials",
            bool(configuration["model"]),
            configuration["model"] or "no model id resolved",
            fix="config/settings.json llm.gemini.model or GEMINI_MODEL")
    elif active_provider == "deploy":
        add("deploy_api_key", "Deploy API key (DeepSeek)", "credentials",
            key_present,
            (f"DEPLOY_API_KEY set ({configuration['api_key_length']} chars)"
             if key_present else
             "DEPLOY_API_KEY not set — production FAILS (no Ollama fallback)"),
            fix='export DEPLOY_API_KEY="sk-..."   # current shell only, never committed')
        add("deploy_model", "Deploy model configured", "credentials",
            bool(configuration["model"]),
            configuration["model"] or "no model id resolved",
            fix="config/settings.json llm.deploy.model or DEPLOY_MODEL")
    elif active_provider == "ollama":
        add("ollama_model", "Ollama local model configured", "credentials",
            bool(configuration["model"]),
            configuration["model"] or "no model id resolved",
            fix="config/settings.json llm.ollama.model or OLLAMA_MODEL")

    # ---- binaries ---------------------------------------------------------
    tts_path = shutil.which("pocket-tts")
    add("pocket_tts", "pocket-tts CLI", "binaries", bool(tts_path),
        tts_path or "not installed",
        fix="pip install pocket-tts   (narration cannot be fixture audio)")

    # ---- inputs: no fixture audio, no demo agents -------------------------
    backend = str(voice_backend or "pocket_tts")
    add("tts_backend", "Narration backend", "inputs", backend == "pocket_tts",
        backend + ("" if backend == "pocket_tts" else
                   " — fixture audio is not production narration"),
        fix='Request voice_backend="pocket_tts" (no takes_dir)')
    add("no_fixture_takes", "No fixture takes folder", "inputs",
        not takes_dir, takes_dir or "none supplied",
        fix="Do not pass takes_dir for a production run")
    add("demo_off", "Demo agents disabled", "inputs", not demo,
        "demo=False" if not demo else "demo=True",
        fix="Remove --demo / \"demo\": true for production")

    # ---- storage ----------------------------------------------------------
    jobs_root = root / "delivery" / "jobs"
    try:
        jobs_root.mkdir(parents=True, exist_ok=True)
        probe_file = jobs_root / ".write-probe"
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink()
        writable, detail = True, f"{jobs_root} writable"
    except OSError as exc:
        writable, detail = False, f"{jobs_root} not writable ({exc})"
    add("jobs_dir_writable", "Job output folder", "storage", writable, detail,
        fix="Check permissions on delivery/jobs")

    # ---- network ----------------------------------------------------------
    network_checked = False
    if check_network:
        network_checked = True
        urls: dict[str, str] = {
            "hf_hub": TTS_MODEL_SOURCE,
            **RESEARCH_PROVIDER_URLS,
        }
        if active_provider == "gemini":
            urls["gemini"] = configuration["base_url"].rstrip("/") + "/models"
        elif active_provider == "deploy":
            urls["deploy"] = configuration["base_url"].rstrip("/") + "/models"
        elif active_provider == "ollama":
            urls["ollama"] = configuration["base_url"].rstrip("/") + "/api/tags"
        results = _probe_all(urls, network_timeout)

        if active_provider == "gemini":
            ok, detail = results.get("gemini", (False, "not probed"))
            add("gemini_endpoint", "Gemini endpoint reachable", "network", ok,
                f"{configuration['base_url']} — {detail}",
                fix="Check outbound HTTPS to generativelanguage.googleapis.com")
        elif active_provider == "deploy":
            ok, detail = results.get("deploy", (False, "not probed"))
            add("deploy_endpoint", "Deploy endpoint reachable", "network", ok,
                f"{configuration['base_url']} — {detail}",
                fix="Check outbound HTTPS to api-cdn.deploy.com")
        elif active_provider == "ollama":
            ok, detail = results.get("ollama", (False, "not probed"))
            add("ollama_endpoint", "Ollama endpoint reachable", "network", ok,
                f"{configuration['base_url']} — {detail}",
                fix="Start local Ollama daemon (ollama serve)")
        # Individual providers are informational: the researcher retrieves from
        # OpenAlex and Crossref, and one answering is enough to assess evidence
        # (this is the same rule scripts/live_research_probe.py applies — it
        # only reports PROVIDERS_UNREACHABLE when neither answers).
        reachable_providers = []
        for name in ("openalex", "crossref"):
            ok, detail = results.get(name, (False, "not probed"))
            if ok:
                reachable_providers.append(name)
            add(f"{name}_reachable", f"{name.capitalize()} reachable",
                "network", ok, f"{RESEARCH_PROVIDER_URLS[name]} — {detail}",
                blocking=False,
                fix="Check outbound HTTPS; run scripts/live_research_probe.py")
        # The blocking requirement is the capability itself (bypassed for Manual Script Mode,
        # where editorial scholarly claim verification is intentionally skipped).
        is_manual_script = str(script_source or "ai").strip().lower() == "manual"
        add("research_evidence_possible", "Live evidence retrieval possible",
            "network", True if is_manual_script else bool(reachable_providers),
            ("Manual Script Mode — editorial scholarly retrieval skipped"
             if is_manual_script else
             ("providers answering: " + ", ".join(reachable_providers))
             if reachable_providers else
             "OpenAlex and Crossref are both unreachable — no claim could be "
             "evidence-backed, so a live episode cannot be researched"),
            blocking=not is_manual_script,
            fix="Restore outbound access to api.openalex.org / api.crossref.org, "
                "then rerun scripts/live_research_probe.py")

        # pocket-tts weights: cached on disk, or downloadable right now
        hf_ok, hf_detail = results.get("hf_hub", (False, "not probed"))
        add("tts_model_source_reachable", "TTS model source reachable",
            "network", hf_ok, f"{TTS_MODEL_SOURCE} — {hf_detail}",
            blocking=False,
            fix="pocket-tts downloads its weights from Hugging Face on first "
                "use; allow outbound HTTPS or pre-cache them")

    cached, cache_detail = tts_weights_cached()
    tts_source_ok = bool(results.get("hf_hub", (False, ""))[0]) \
        if check_network else True
    add("tts_weights_available", "TTS model weights available", "inputs",
        cached or tts_source_ok,
        f"local cache: {cache_detail}" + (
            "" if cached else
            ("; model source reachable, so the first run will download them"
             if tts_source_ok else
             "; model source NOT reachable — the takes stage would fail")),
        blocking=False,
        fix="Run pocket-tts generate --text 'test' once on a connected host to "
            "cache the weights, or copy ~/.cache/huggingface across")

    configuration["mode"] = "production"
    configuration["voice"] = str(audio_cfg.get("voice", ""))
    configuration["language"] = str(settings.get("language", ""))
    return ReadinessReport(
        mode="production",
        ready=all(r.satisfied for r in requirements if r.blocking),
        requirements=tuple(requirements),
        checked_at=_now(),
        network_checked=network_checked,
        configuration=configuration,
    )


def readiness_json(settings: dict[str, Any], root: Path, **kwargs: Any) -> str:
    """Serialised report — used by the website route and the CLI."""
    return json.dumps(check_readiness(settings, root, **kwargs).to_dict(),
                      indent=2)


__all__ = [
    "CATEGORIES",
    "RESEARCH_PROVIDER_URLS", "TTS_MODEL_SOURCE", "tts_weights_cached",
    "ReadinessReport",
    "Requirement",
    "check_readiness",
    "llm_configuration",
    "probe_url",
    "readiness_json",
]
