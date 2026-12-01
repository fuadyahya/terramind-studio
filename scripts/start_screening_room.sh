#!/usr/bin/env bash
# Start the Screening Room — the production interface for this studio.
#
# The website and `studio.py produce` run the same pipeline, write to the same
# delivery/jobs folder and mirror into the same SQLite ledger, so a job started
# from the browser and one started from the CLI are indistinguishable in the
# history. Nothing here rebuilds or replaces that implementation.
#
# Usage:
#   scripts/start_screening_room.sh                 # http://127.0.0.1:8080
#   HOST=127.0.0.1 PORT=9000 scripts/start_screening_room.sh
#   TERRAMIND_API_TOKEN=... HOST=0.0.0.0 scripts/start_screening_room.sh
#   scripts/start_screening_room.sh --foreground    # same, but no backgrounding
#
# Environment:
#   HOST           bind address (default 127.0.0.1 loopback; non-loopback LAN
#                  binds require TERRAMIND_API_TOKEN per SEC-01)
#   PORT           port (default 8080)
#   VENV           virtualenv directory (default .venv)
#   DEPLOY_API_KEY read from the environment; production runs refuse without it
#
# This script never prints a credential value.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8080}"
VENV="${VENV:-.venv}"
FOREGROUND=0
for arg in "$@"; do
  case "$arg" in
    --foreground|-f) FOREGROUND=1 ;;
    --host=*) HOST="${arg#*=}" ;;
    --port=*) PORT="${arg#*=}" ;;
    --help|-h) sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

if [ ! -x "$VENV/bin/python" ]; then
  echo "No virtualenv at $VENV." >&2
  echo "Create it first:  scripts/bootstrap_ubuntu.sh" >&2
  exit 1
fi

# ffmpeg/ffprobe must be resolvable by the renderer and by the independent
# probe in scripts/verify_production.py.
if [ -d "$VENV/bin" ]; then
  PATH="$ROOT/$VENV/bin:$PATH"
fi
export PATH

PYTHON="$VENV/bin/python"

# Load local .env safely (without overriding already-exported env vars or printing secrets).
if [ -f "$ROOT/.env" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in
      ''|'#'*) continue ;;
      *=*)
        key="${line%%=*}"
        val="${line#*=}"
        key="$(printf '%s' "$key" | xargs)"
        val="${val%\"}"; val="${val#\"}"
        val="${val%\'}"; val="${val#\'}"
        if [ -n "$key" ] && [ -z "${!key:-}" ] && [ -n "$val" ]; then
          export "$key=$val"
        fi
        ;;
    esac
  done < "$ROOT/.env"
fi

echo "Screening Room"
echo "----------------------------------------------------------------------"
echo "root            $ROOT"
echo "python          $($PYTHON -V 2>&1)"
echo "bind            http://$HOST:$PORT"
echo "jobs folder     $ROOT/delivery/jobs"
echo "database        $ROOT/database/terramind.db"
echo "ffmpeg          $(command -v ffmpeg || echo 'NOT FOUND')"
echo "ffprobe         $(command -v ffprobe || echo 'NOT FOUND')"
echo "pocket-tts      $(command -v pocket-tts || echo 'NOT FOUND (production narration unavailable)')"
"$PYTHON" - <<'PY' || true
from pathlib import Path
import os, sys
sys.path.insert(0, str(Path.cwd()))
from core.llm import resolve_llm_selection
from core.utils import load_settings
settings = load_settings(Path("config/settings.json"))
sel = resolve_llm_selection(settings.get("llm") or {})
active = sel["active_provider"]
print(f"llm provider    {active} (selected via {sel['selected_via']}, allow_fallback={sel['allow_fallback']})")
if active == "ollama":
    model = os.environ.get("OLLAMA_MODEL") or ((settings.get("llm") or {}).get("ollama") or {}).get("model", "qwen2.5:3b")
    print(f"ollama model    {model}")
elif active == "gemini":
    print(f"GEMINI_API_KEY  {'set (value never printed)' if os.environ.get('GEMINI_API_KEY') else 'NOT SET — production runs refused'}")
elif active == "deploy":
    print(f"DEPLOY_API_KEY  {'set (value never printed)' if os.environ.get('DEPLOY_API_KEY') else 'NOT SET — production runs refused'}")
PY
echo "----------------------------------------------------------------------"

# Fail fast if the ledger is missing or behind; it is cheap and it prevents a
# website that silently runs without job history.
if ! "$PYTHON" scripts/init_database.py --check-only >/dev/null 2>&1; then
  echo "Jobs ledger is missing or behind the required schema. Initialising…"
  "$PYTHON" scripts/init_database.py --sync || {
    echo "Ledger initialisation failed — fix it before serving." >&2
    exit 1
  }
fi

# Show the operator whether this host can run real production right now. This
# is informational: the API enforces it independently on every request.
"$PYTHON" - <<'PY' || true
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd()))
from core.llm import resolve_llm_selection
from core.production_readiness import check_readiness
from core.utils import load_settings
settings = load_settings(Path("config/settings.json"))
sel = resolve_llm_selection(settings.get("llm") or {})
report = check_readiness(settings, Path.cwd())
print(f"production readiness: {'READY' if report.ready else 'NOT READY'}"
      f" ({len(report.blockers)} blocking)")
for blocker in report.blockers:
    print(f"  - {blocker}")
if report.ready:
    print(f"  A production job started from this host will use {sel['active_provider']} + live "
          "retrieval + pocket-tts.")
else:
    print("  Demo runs stay available and are labelled demo everywhere; a "
          "production request is refused with 409 before any job is created.")
PY

echo "----------------------------------------------------------------------"
if [ "$FOREGROUND" -eq 1 ]; then
  exec "$PYTHON" -m production.water.site --host "$HOST" --port "$PORT"
fi

LOG="delivery/screening_room.log"
mkdir -p "$(dirname "$LOG")"
nohup "$PYTHON" -m production.water.site --host "$HOST" --port "$PORT" \
  >>"$LOG" 2>&1 &
PID=$!
echo "$PID" > delivery/screening_room.pid
sleep 2
if kill -0 "$PID" 2>/dev/null; then
  echo "started (pid $PID, log $LOG)"
  echo "open            http://$HOST:$PORT"
  echo "health          curl -s http://127.0.0.1:$PORT/api/providers"
  echo "readiness       curl -s http://127.0.0.1:$PORT/api/production-readiness"
  echo "stop            kill \$(cat delivery/screening_room.pid)"
else
  echo "the server exited immediately — see $LOG" >&2
  tail -20 "$LOG" >&2 || true
  exit 1
fi
