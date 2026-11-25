#!/usr/bin/env bash
# Provision TerraMind Screening Room on Ubuntu 22.04 (WSL2 or bare metal).
#
#   scripts/bootstrap_ubuntu.sh              # system packages + venv + deps
#   scripts/bootstrap_ubuntu.sh --with-tts   # also install pocket-tts (torch)
#   scripts/bootstrap_ubuntu.sh --no-apt     # skip sudo apt (already installed)
#   scripts/bootstrap_ubuntu.sh --check      # verify an existing install
#
# Idempotent: safe to re-run after a partial install. It never writes a
# credential — DEPLOY_API_KEY stays in your environment or in .env, which is
# git-ignored and never packaged.
#
# What it installs
#   apt     python3 python3-venv python3-pip curl ffmpeg (ffmpeg + ffprobe are
#           required by the renderer and by the independent probe in
#           scripts/verify_production.py)
#   venv    .venv with requirements.txt (Flask, Pillow, pypdf, imageio-ffmpeg)
#   optional pocket-tts (real narration; pulls torch — use the CPU wheel index)
#   data    delivery/jobs, outputs/ and the jobs ledger (schema v3)
#
# Exit codes: 0 provisioned, 1 a step failed.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

WITH_TTS=0
USE_APT=1
CHECK_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --with-tts) WITH_TTS=1 ;;
    --no-apt)   USE_APT=0 ;;
    --check)    CHECK_ONLY=1 ;;
    --help|-h)  sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

step() { printf '\n\033[1m── %s\033[0m\n' "$1"; }
ok()   { printf '   \033[32mOK\033[0m   %s\n' "$1"; }
warn() { printf '   \033[33mWARN\033[0m %s\n' "$1"; }
die()  { printf '   \033[31mFAIL\033[0m %s\n' "$1" >&2; exit 1; }

echo "TerraMind Screening Room — provisioning"
echo "repository   $ROOT"
echo "host         $(uname -srm)"
if grep -qi microsoft /proc/version 2>/dev/null; then
  echo "platform     WSL2 detected"
fi

# ------------------------------------------------------- 1. system packages
if [ "$USE_APT" -eq 1 ] && [ "$CHECK_ONLY" -eq 0 ]; then
  step "system packages (apt)"
  command -v sudo >/dev/null || die "sudo is not available; install the packages manually"
  sudo apt-get update -y
  sudo apt-get install -y python3 python3-venv python3-pip curl ffmpeg
  ok "python3, venv, pip, curl, ffmpeg installed"
fi

command -v python3 >/dev/null || die "python3 not found"
PYTHON_VERSION="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
case "$PYTHON_VERSION" in
  3.1[0-9]) ok "python3 $PYTHON_VERSION" ;;
  *) warn "python3 $PYTHON_VERSION — 3.10+ is expected; 3.11 is validated" ;;
esac
command -v ffmpeg  >/dev/null && ok "ffmpeg  $(command -v ffmpeg)"  || warn "ffmpeg NOT on PATH — the renderer cannot encode"
command -v ffprobe >/dev/null && ok "ffprobe $(command -v ffprobe)" || warn "ffprobe NOT on PATH — verification cannot probe the master"

# ------------------------------------------------------- 2. virtualenv
step "Python virtualenv"
if [ ! -d .venv ]; then
  [ "$CHECK_ONLY" -eq 1 ] && die ".venv is missing"
  python3 -m venv .venv
  ok ".venv created"
else
  ok ".venv already present"
fi
VENV_PY="$ROOT/.venv/bin/python"
[ -x "$VENV_PY" ] || die ".venv/bin/python is not executable"
PATH="$ROOT/.venv/bin:$PATH"; export PATH

if [ "$CHECK_ONLY" -eq 0 ]; then
  "$VENV_PY" -m pip install --upgrade pip >/dev/null
  "$VENV_PY" -m pip install -r requirements.txt
  ok "requirements.txt installed:"
  "$VENV_PY" -c 'import flask, PIL; print(f"      flask {flask.__version__} | pillow {PIL.__version__}")'
  "$VENV_PY" -c 'import pypdf; print(f"      pypdf {pypdf.__version__} (PDF full text)")' 2>/dev/null \
    || warn "pypdf unavailable — PDF sources will be catalogued from metadata only"
fi

# ------------------------------------------------------- 3. pocket-tts
step "pocket-tts (real narration)"
if command -v pocket-tts >/dev/null; then
  ok "pocket-tts $(command -v pocket-tts)"
elif [ "$WITH_TTS" -eq 1 ] && [ "$CHECK_ONLY" -eq 0 ]; then
  # The CPU wheel index keeps torch small; the default index pulls CUDA wheels.
  "$VENV_PY" -m pip install pocket-tts \
    --extra-index-url https://download.pytorch.org/whl/cpu
  ok "pocket-tts installed"
  warn "first use downloads model weights from huggingface.co — that host must"
  warn "be reachable, or copy ~/.cache/huggingface from a connected machine"
else
  warn "pocket-tts NOT installed — production narration is unavailable and a"
  warn "production request is refused with 409 (demo runs still work)"
  warn "install with:  scripts/bootstrap_ubuntu.sh --with-tts"
fi

# ------------------------------------------------------- 4. data folders + ledger
step "data folders and jobs ledger"
mkdir -p delivery/jobs outputs
ok "delivery/jobs, outputs"
if [ "$CHECK_ONLY" -eq 0 ]; then
  "$VENV_PY" scripts/init_database.py --sync || die "jobs ledger initialisation failed"
else
  "$VENV_PY" scripts/init_database.py --check-only || die "jobs ledger is missing or behind"
fi

# ------------------------------------------------------- 5. credentials
step "credentials"
if [ -n "${DEPLOY_API_KEY:-}" ]; then
  ok "DEPLOY_API_KEY is set (${#DEPLOY_API_KEY} characters — value never printed)"
else
  warn "DEPLOY_API_KEY is not set. Production runs are refused until it is:"
  warn "    echo 'DEPLOY_API_KEY=...' >> .env    (never committed, never packaged)"
  warn "    set -a && . ./.env && set +a"
fi
[ -f .env ] && ok ".env present" || warn ".env absent — copy .env.example and fill in DEPLOY_API_KEY"

# ------------------------------------------------------- 6. verify
step "environment doctor"
"$VENV_PY" studio.py doctor || die "studio.py doctor failed"

step "production readiness pre-flight"
if "$VENV_PY" - <<'PY'
import sys
from pathlib import Path
from core.production_readiness import check_readiness
from core.utils import load_settings
report = check_readiness(load_settings(Path("config/settings.json")), Path.cwd())
print(report.render_text())
sys.exit(0 if report.ready else 1)
PY
then
  ok "this host can run REAL production now"
else
  warn "this host is NOT production-ready — every blocker above must be fixed."
  warn "Nothing is broken: demo runs work and are labelled demo everywhere, and"
  warn "a production request is refused before any job is created."
fi

cat <<'EOF'

Provisioning finished. Next:
  1. set DEPLOY_API_KEY (see .env.example — never commit it)
  2. scripts/live_acceptance.sh          # prove real production end to end
  3. scripts/start_screening_room.sh     # open the website on :8080

The Screening Room is the production interface. A job started in the browser
and one started with `python studio.py produce` write to the same
delivery/jobs folder and the same ledger.
EOF
