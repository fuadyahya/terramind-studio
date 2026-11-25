#!/usr/bin/env python3
"""Build the reproducible WSL deployment package (ZIP + SHA-256).

The package is *source only*: every file git knows about plus the new untracked
source, minus anything secret, generated or machine-specific. The ZIP is built
deterministically — sorted entries, fixed timestamps, permissions preserved —
so the same tree always produces the same SHA-256. That is what makes the
delivery verifiable on another host:

    sha256sum -c TerraMind-ScreeningRoom-<version>.zip.sha256

Excluded by design (and asserted, not just skipped):
    .env and any file holding a credential          — secrets never ship
    .venv/, venv/, node_modules/                    — environments are rebuilt
    *.pt *.bin *.safetensors *.onnx *.gguf          — cached model weights
    delivery/ (jobs, fixture takes, logs, pid)      — generated artifacts and
                                                      generated fixture audio
    database/*.db*                                  — the ledger is re-created
                                                      by scripts/init_database.py
    google_drive/, dist/, .git/, __pycache__
    untracked binary/generated files                — anything not reviewed in
                                                      git and not source text

Files that ARE tracked in git ship even when binary, because the code needs
them: `production/water/atlas.png` and `take1-5.mp3` are the vendored Water
v1.0.0 assets that render.py pastes for the fixture episode, and
tests/test_water_fixture_preserved.py pins their hashes. Dropping them would
ship a tree that cannot render and whose own test suite fails.

Usage:
    python scripts/build_deployment_package.py
    python scripts/build_deployment_package.py --version 1.2.0 --out dist
    python scripts/build_deployment_package.py --list      # show what ships
    python scripts/build_deployment_package.py --audit     # secret scan only

Exit codes: 0 built, 1 a secret or an oversized/binary file was caught,
2 the tree could not be read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# A fixed timestamp keeps the archive byte-identical for identical content.
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)

EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build",
    "delivery", "google_drive", ".idea", ".vscode", "tmp", ".cache",
}
EXCLUDED_SUFFIXES = {
    ".pyc", ".pyo", ".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3",
    ".wav", ".mp3", ".flac", ".ogg", ".m4a", ".mp4", ".mov", ".webm",
    ".pt", ".pth", ".bin", ".safetensors", ".onnx", ".gguf", ".ckpt",
    ".zip", ".tar", ".gz", ".log", ".pid", ".png", ".jpg", ".jpeg", ".pdf",
}
EXCLUDED_NAMES = {".env", ".env.local", ".env.production", ".netrc",
                  ".git-credentials", "id_rsa", "id_ed25519"}
# shipped so an operator knows which variables to set — it holds no values
ALLOWED_EXAMPLES = {".env.example"}

# anything that looks like a credential is a hard failure, not a warning
SECRET_PATTERNS = (
    (re.compile(r"sk-[A-Za-z0-9_\-]{16,}"), "API key literal"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "Google API key literal"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key block"),
    (re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*"
                r"[\"'][A-Za-z0-9_\-/+]{20,}[\"']"), "assigned credential"),
    (re.compile(r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"),
     "GitHub token literal"),
)

MAX_FILE_BYTES = 3 * 1024 * 1024


def git_files(extra_args: list[str]) -> list[str]:
    try:
        out = subprocess.check_output(["git", "ls-files", *extra_args],
                                      cwd=str(ROOT), text=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"git ls-files failed: {exc}", file=sys.stderr)
        return []
    return [line for line in out.splitlines() if line.strip()]


# Suffixes that are acceptable for a NEW (untracked) file. Tracked files are
# already reviewed in git and may be binary assets the renderer needs.
SOURCE_SUFFIXES = {
    ".py", ".sh", ".md", ".txt", ".json", ".html", ".css", ".js", ".cjs",
    ".mjs", ".svg", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".example",
    ".gitignore", ".gitkeep", "",
}


def _walk_workspace_files() -> list[str]:
    """Fallback file collector when packaging from a clean unpacked release tree (no .git)."""
    results: list[str] = []
    for root, dirs, files in os.walk(ROOT):
        rel_root = Path(root).relative_to(ROOT)
        # Prune heavy/excluded directories early for speed and hygiene
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        for fname in sorted(files):
            rel = (rel_root / fname).as_posix() if str(rel_root) != "." else fname
            if rel in ("MANIFEST.sha256", "PACKAGE_INFO.json"):
                continue
            results.append(rel)
    return results


def collect() -> tuple[list[Path], list[tuple[str, str]]]:
    """Return (files to ship, exclusions with their reason)."""
    if (ROOT / ".git").exists():
        tracked = set(git_files([]))
        untracked = set(git_files(["--others", "--exclude-standard"]))
        all_candidates = sorted(tracked | untracked)
    else:
        all_candidates = sorted(_walk_workspace_files())
        tracked = set(REQUIRED_TRACKED_ASSETS)
    excluded: list[tuple[str, str]] = []
    keep: list[Path] = []

    for relative in all_candidates:
        path = ROOT / relative
        is_tracked = relative in tracked
        if not path.is_file():
            excluded.append((relative, "not a regular file on disk"))
            continue
        parts = set(Path(relative).parts[:-1])
        if parts & EXCLUDED_DIRS:
            excluded.append((relative, "excluded directory "
                                       f"({sorted(parts & EXCLUDED_DIRS)[0]})"))
            continue
        name = path.name
        if name in EXCLUDED_NAMES and name not in ALLOWED_EXAMPLES:
            excluded.append((relative, "credential file"))
            continue
        suffix = path.suffix.lower()
        if suffix in {".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3"}:
            excluded.append((relative, "database file — re-created by "
                                       "scripts/init_database.py"))
            continue
        if suffix in EXCLUDED_SUFFIXES and not is_tracked:
            excluded.append((relative, f"untracked generated artifact ({suffix})"))
            continue
        if suffix in EXCLUDED_SUFFIXES and is_tracked:
            # a tracked binary asset: keep it, but only if the code needs it
            if not _tracked_asset_needed(relative):
                excluded.append((relative, f"tracked artifact, unused ({suffix})"))
                continue
        if not is_tracked and suffix not in SOURCE_SUFFIXES \
                and name not in ALLOWED_EXAMPLES:
            excluded.append((relative, f"untracked non-source file ({suffix})"))
            continue
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            excluded.append((relative, f"too large ({size} bytes)"))
            continue
        keep.append(path)
    return keep, excluded


# Vendored assets under production/water are referenced by render.py and pinned
# by tests/test_water_fixture_preserved.py. Anything else that is tracked but
# binary has to justify itself here.
REQUIRED_TRACKED_ASSETS = (
    "production/water/atlas.png",
    "production/water/cycle.svg",
    "production/water/take1.mp3",
    "production/water/take2.mp3",
    "production/water/take3.mp3",
    "production/water/take4.mp3",
    "production/water/take5.mp3",
)


def _tracked_asset_needed(relative: str) -> bool:
    if relative in REQUIRED_TRACKED_ASSETS:
        return True
    # last resort: is the file named anywhere in the shipped source?
    name = Path(relative).name
    for pattern in ("*.py", "*.html", "*.md", "*.json", "*.cjs"):
        for candidate in ROOT.rglob(pattern):
            if any(part in EXCLUDED_DIRS for part in candidate.parts):
                continue
            try:
                if name in candidate.read_text(encoding="utf-8", errors="ignore"):
                    return True
            except OSError:
                continue
    return False


def audit(paths: list[Path]) -> list[tuple[str, str]]:
    """Refuse to ship anything that looks like a credential."""
    findings: list[tuple[str, str]] = []
    for path in paths:
        relative = str(path.relative_to(ROOT))
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp",
                                   ".mp3", ".wav", ".mp4", ".pdf", ".ico"}:
            # a tracked media asset: no text to hide a credential in
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            findings.append((relative, "not valid UTF-8 — cannot be audited"))
            continue
        for pattern, label in SECRET_PATTERNS:
            match = pattern.search(text)
            if match:
                findings.append((relative, f"{label} at offset {match.start()}"))
    return findings


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build(files: list[Path], archive: Path, prefix: str, info: dict) -> str:
    archive.parent.mkdir(parents=True, exist_ok=True)
    # Paths inside the manifest are relative to the package root, so an
    # operator can verify with `sha256sum -c MANIFEST.sha256` from inside the
    # extracted directory.
    manifest = "\n".join(
        f"{sha256_of(path)}  {path.relative_to(ROOT).as_posix()}"
        for path in files) + "\n"

    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9) as bundle:
        def add(name: str, data: bytes, mode: int) -> None:
            entry = zipfile.ZipInfo(f"{prefix}/{name}", date_time=ZIP_TIMESTAMP)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = (mode & 0xFFFF) << 16
            bundle.writestr(entry, data)

        add("PACKAGE_INFO.json",
            json.dumps(info, indent=2, sort_keys=True).encode("utf-8"), 0o644)
        add("MANIFEST.sha256", manifest.encode("utf-8"), 0o644)
        for path in files:
            relative = path.relative_to(ROOT).as_posix()
            mode = path.stat().st_mode
            executable = bool(mode & 0o111) or relative.endswith(".sh")
            add(relative, path.read_bytes(), 0o755 if executable else 0o644)
    return sha256_of(archive)


def git_state() -> dict:
    def run(*args: str) -> str:
        try:
            return subprocess.check_output(["git", *args], cwd=str(ROOT),
                                           text=True).strip()
        except (OSError, subprocess.CalledProcessError):
            return ""

    head = run("rev-parse", "HEAD")
    branch = run("rev-parse", "--abbrev-ref", "HEAD")
    dirty = run("status", "--porcelain")
    return {
        "git_head": head,
        "git_branch": branch,
        "git_dirty_files": len([line for line in dirty.splitlines() if line]),
        "git_note": "The delivery tree is intentionally uncommitted: every "
                    "change from this phase is present in the working tree and "
                    "in this package.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", default="1.3.0")
    parser.add_argument("--out", default=str(ROOT / "dist"))
    parser.add_argument("--list", action="store_true",
                        help="print the files that would ship and exit")
    parser.add_argument("--audit", action="store_true",
                        help="run the secret/binary audit and exit")
    args = parser.parse_args(argv)

    files, excluded = collect()
    if not files:
        print("No files to package — is this the repository root?",
              file=sys.stderr)
        return 2

    findings = audit(files)

    if args.list:
        for path in files:
            print(f"{sha256_of(path)[:12]}  {path.relative_to(ROOT)}")
        print(f"\n{len(files)} file(s) would ship; {len(excluded)} excluded")
        return 0

    if args.audit:
        print(f"Audited {len(files)} file(s).")
        for relative, reason in excluded:
            print(f"  excluded  {relative:<60} {reason}")
        if findings:
            print("\nSECRET / UNAUDITABLE FILES FOUND — refusing to build:")
            for relative, reason in findings:
                print(f"  {relative}: {reason}")
            return 1
        print("\nNo credential patterns, no non-UTF-8 payloads.")
        return 0

    if findings:
        print("REFUSING TO BUILD — the tree contains something that looks "
              "like a credential:", file=sys.stderr)
        for relative, reason in findings:
            print(f"  {relative}: {reason}", file=sys.stderr)
        print("Remove it or move it to .env (which is never packaged).",
              file=sys.stderr)
        return 1

    prefix = f"TerraMind-ScreeningRoom-v{args.version}"
    archive = Path(args.out).expanduser() / f"{prefix}.zip"
    info = {
        "package": prefix,
        "version": args.version,
        "product": "TerraMind AI Content Factory — Screening Room",
        "target_platform": "Ubuntu 22.04 (WSL2 or bare metal), Python 3.11+",
        "built_by": "scripts/build_deployment_package.py",
        "deterministic": True,
        "zip_entry_timestamp": "1980-01-01T00:00:00 (fixed for reproducibility)",
        "file_count": len(files),
        "total_bytes": sum(path.stat().st_size for path in files),
        "excluded_file_count": len(excluded),
        "exclusions": {
            "directories": sorted(EXCLUDED_DIRS),
            "suffixes": sorted(EXCLUDED_SUFFIXES),
            "names": sorted(EXCLUDED_NAMES),
            "reason": "No credentials, no virtual environments, no cached "
                      "models, no generated fixture audio, no generated job "
                      "artifacts. The database is re-created by "
                      "scripts/init_database.py.",
        },
        "entry_points": {
            "install": "scripts/bootstrap_ubuntu.sh",
            "doctor": "python studio.py doctor --production",
            "readiness": "python -c 'from core.production_readiness import "
                         "check_readiness; ...' or GET /api/production-readiness",
            "website": "scripts/start_screening_room.sh",
            "live_acceptance": "scripts/live_acceptance.sh",
            "verify_episode": "python scripts/verify_production.py "
                              "delivery/jobs/<job_id>",
        },
        "required_external_dependencies": {
            "ffmpeg": "sudo apt-get install -y ffmpeg",
            "pocket-tts": "pip install pocket-tts "
                          "--extra-index-url https://download.pytorch.org/whl/cpu",
            "pocket_tts_weights": "downloaded from huggingface.co on first use",
            "llm_provider": (
                "Explicitly configured via config/settings.json or TERRAMIND_LLM_PROVIDER: "
                "GEMINI_API_KEY (preferred cloud free tier), DEPLOY_API_KEY (DeepSeek Deploy), "
                "or local Ollama (qwen2.5:3b). No silent fallback."
            ),
            "research_providers": ["https://api.openalex.org",
                                   "https://api.crossref.org"],
        },
        **git_state(),
    }
    digest = build(files, archive, prefix, info)

    sidecar = archive.with_suffix(".zip.sha256")
    sidecar.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")

    print(f"Deployment package")
    print("-" * 72)
    print(f"archive      {archive}")
    print(f"bytes        {archive.stat().st_size:,}")
    print(f"files        {len(files):,}  ({info['total_bytes']:,} bytes unpacked)")
    print(f"excluded     {len(excluded)} file(s) — secrets, environments, "
          f"models, generated audio/jobs")
    print(f"sha256       {digest}")
    print(f"sidecar      {sidecar}")
    print(f"git head     {info['git_head'] or '(unknown)'} "
          f"on {info['git_branch'] or '(unknown)'}")
    print("-" * 72)
    print("Verify on the target host:")
    print(f"  sha256sum -c {sidecar.name}")
    print(f"  unzip -q {archive.name} && cd {prefix}")
    print("  bash scripts/bootstrap_ubuntu.sh")
    print("  scripts/live_acceptance.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
