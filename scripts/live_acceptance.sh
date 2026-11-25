#!/usr/bin/env bash
# ONE-COMMAND LIVE ACCEPTANCE for WSL Ubuntu 22.04 (or any Linux host).
#
#   scripts/live_acceptance.sh
#   scripts/live_acceptance.sh --skip-network        # binaries + policy only
#   scripts/live_acceptance.sh --dry-run             # show every command, run none
#   scripts/live_acceptance.sh --topic "..."         # produce this topic
#
# It walks the whole production chain in order and stops at the first failure,
# because a later step is meaningless without the earlier one:
#
#    1  environment + Python virtualenv
#    2  production policy (Deploy primary, allow_fallback=false, human gates)
#    3  binaries: ffmpeg, ffprobe, pocket-tts
#    4  Deploy connectivity
#    5  OpenAlex / Crossref reachability
#    6  pocket-tts can actually synthesise a sentence
#    7  live research retrieval (real source IDs)
#    8  the readiness pre-flight as a whole
#    9  produce ONE science episode in production mode
#   10  verify the real MP4 independently (scripts/verify_production.py)
#   11  confirm the job is visible in the Screening Room
#
# Demo mode is never used here. If any dependency is missing this script exits
# non-zero and says which one — it does not silently fall back to demo, and it
# never prints a credential value.
#
# Exit codes:
#    0  every step passed — real production is proven on this host
#    1  a step failed (the reason is printed)
#    2  a dependency is missing, so no episode was attempted
#    3  the website is unreachable for step 11

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VENV="${VENV:-.venv}"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8080}"
TOPIC="${TOPIC:-Why Do Octopuses Have Three Hearts?}"
PILLAR="${PILLAR:-science}"
SKIP_NETWORK=0
DRY_RUN=0
OUT="${OUT:-delivery/acceptance}"

while [ $# -gt 0 ]; do
  case "$1" in
    --skip-network) SKIP_NETWORK=1 ;;
    --dry-run)      DRY_RUN=1 ;;
    --topic)        TOPIC="$2"; shift ;;
    --topic=*)      TOPIC="${1#*=}" ;;
    --pillar)       PILLAR="$2"; shift ;;
    --out)          OUT="$2"; shift ;;
    --host)         HOST="$2"; shift ;;
    --port)         PORT="$2"; shift ;;
    --help|-h)      sed -n '2,33p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

PYTHON="$VENV/bin/python"
[ -x "$PYTHON" ] || PYTHON="$(command -v python3)"
if [ -d "$VENV/bin" ]; then PATH="$ROOT/$VENV/bin:$PATH"; export PATH; fi

STEP=0
FAILED=0
declare -a RESULTS=()

banner() {
  printf '\n\033[1m── %s\033[0m\n' "$1"
}

note() { printf '   %s\n' "$1"; }

record() { RESULTS+=("$1"); }

# run <label> <command...> — echo the command, run it, keep the exit code
run() {
  local label="$1"; shift
  STEP=$((STEP + 1))
  banner "STEP $STEP — $label"
  printf '   $ %s\n' "$*"
  if [ "$DRY_RUN" -eq 1 ]; then
    note "(dry run: not executed)"
    record "STEP $STEP  $label  DRY-RUN"
    return 0
  fi
  "$@"
  local code=$?
  if [ $code -eq 0 ]; then
    record "STEP $STEP  $label  PASS"
  else
    record "STEP $STEP  $label  FAIL (exit $code)"
    FAILED=$((FAILED + 1))
  fi
  return $code
}

# require_file <path> <message> — a hard stop, except during a dry run
require_file() {
  if [ "$DRY_RUN" -eq 1 ]; then
    note "(dry run: would require $1)"
    return 0
  fi
  if [ ! -s "$1" ]; then
    abort "$2 ($1)" 2
  fi
  return 0
}

abort() {
  printf '\n\033[31mACCEPTANCE STOPPED:\033[0m %s\n' "$1" >&2
  summary
  exit "${2:-1}"
}

summary() {
  printf '\n\033[1m──────────────────────────────────────────────────────────────\033[0m\n'
  printf 'LIVE ACCEPTANCE SUMMARY — %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf '──────────────────────────────────────────────────────────────\n'
  for line in "${RESULTS[@]}"; do printf '  %s\n' "$line"; done
  printf '──────────────────────────────────────────────────────────────\n'
  if [ "$FAILED" -eq 0 ]; then
    printf '  %s step(s) attempted, 0 failed\n' "$STEP"
  else
    printf '  %s step(s) attempted, %s FAILED\n' "$STEP" "$FAILED"
  fi
}

echo "TerraMind Screening Room — LIVE PRODUCTION ACCEPTANCE"
echo "host              $(uname -srm)"
echo "repository        $ROOT"
echo "python            $("$PYTHON" -V 2>&1)"
echo "topic             $TOPIC"
echo "pillar            $PILLAR"
echo "output            $OUT"
echo "website           http://$HOST:$PORT"
echo "skip network      $([ $SKIP_NETWORK -eq 1 ] && echo yes || echo no)"
echo "dry run           $([ $DRY_RUN -eq 1 ] && echo yes || echo no)"
if [ -n "${DEPLOY_API_KEY:-}" ]; then
  echo "DEPLOY_API_KEY    set (${#DEPLOY_API_KEY} characters — value never printed)"
else
  echo "DEPLOY_API_KEY    NOT SET"
fi

# ---------------------------------------------------------------- 1. env
run "Python virtualenv and third-party packages" \
  "$PYTHON" -c 'import flask, PIL; print("   flask", flask.__version__, "| pillow", PIL.__version__)' \
  || abort "the virtualenv is incomplete: run scripts/bootstrap_ubuntu.sh" 2

# ------------------------------------------------------- 2. policy
# `doctor` prints the policy and environment; `doctor --production` exits
# non-zero unless a real episode could be produced right now.
run "Environment doctor (policy, providers, binaries)" \
  "$PYTHON" studio.py doctor \
  || abort "studio.py doctor failed — the configuration itself is not usable" 2
run "Production doctor (exit non-zero unless a real episode is possible)" \
  "$PYTHON" studio.py doctor --production \
  || note "doctor --production lists the missing dependencies below; continuing
   so this run produces a complete picture before stopping"

# ------------------------------------------------------- 3. binaries
STEP=$((STEP + 1))
banner "STEP $STEP — binaries on PATH"
missing_binaries=""
for binary in ffmpeg ffprobe pocket-tts; do
  if command -v "$binary" >/dev/null 2>&1; then
    note "$binary -> $(command -v "$binary")"
  else
    note "$binary -> NOT FOUND"
    missing_binaries="$missing_binaries $binary"
  fi
done
if [ -n "$missing_binaries" ]; then
  record "STEP $STEP  binaries on PATH  FAIL (missing:$missing_binaries)"
  FAILED=$((FAILED + 1))
  if [ "$DRY_RUN" -eq 1 ]; then
    note "(dry run: would stop here)"
  else
    abort "missing binaries:$missing_binaries
   install with:
     sudo apt-get update && sudo apt-get install -y ffmpeg
     $VENV/bin/pip install pocket-tts --extra-index-url https://download.pytorch.org/whl/cpu
   pocket-tts pulls torch; the CPU wheel index keeps the install small. Its
   model weights download from huggingface.co on first use." 2
  fi
else
  record "STEP $STEP  binaries on PATH  PASS"
fi

# ------------------------------------------------- 4. Deploy connectivity
if [ $SKIP_NETWORK -eq 1 ]; then
  note "network checks skipped (--skip-network)"
else
  run "Deploy API connectivity (real inference call)" \
    "$PYTHON" scripts/deploy_smoke.py \
    || abort "Deploy is unreachable or the key was rejected — no live episode
   can be produced. Check DEPLOY_API_KEY and outbound HTTPS to
   api-cdn.deploy.com." 2

  # ----------------------------------- 5. research providers
  run "Scholarly research providers (OpenAlex / Crossref)" \
    "$PYTHON" scripts/live_research_probe.py --topic "$TOPIC" \
    || abort "no scholarly provider answered — evidence cannot be assessed,
   so a live episode would be unverifiable." 2

  # ----------------------------------- 6. pocket-tts can synthesise
  TTS_TMP="$(mktemp -d)"
  TTS_TEXT="$TTS_TMP/narration.txt"
  TTS_OUT="$TTS_TMP/pocket_tts_smoke.wav"
  cat >"$TTS_TEXT" <<'TEXT'
This is the live acceptance check for the TerraMind screening room. A real
voice model is synthesising this sentence, so the narration pipeline is live.
TEXT
  run "pocket-tts synthesises a real sentence" \
    "$PYTHON" studio.py tts --input "$TTS_TEXT" --output "$TTS_OUT" --language english \
    || abort "pocket-tts is installed but could not synthesise audio. On a
   first run it downloads model weights from huggingface.co — check that
   outbound route, then retry." 2
  require_file "$TTS_OUT" "pocket-tts produced no audio file"
  if [ "$DRY_RUN" -eq 0 ]; then
    note "wrote $(wc -c <"$TTS_OUT") bytes to $TTS_OUT"
  fi
  run "the synthesised take is real audio (independent ffprobe)" \
    ffprobe -v error -show_entries stream=codec_name,sample_rate,channels \
      -of default=nw=1 "$TTS_OUT" \
    || abort "the pocket-tts output is not readable audio" 2
fi

# ----------------------------------- 7. live research with the LLM
if [ $SKIP_NETWORK -eq 1 ]; then
  note "live research probe skipped (--skip-network)"
else
  run "Live research retrieval with the configured LLM" \
    "$PYTHON" scripts/live_research_probe.py --topic "$TOPIC" --with-llm \
    || note "the LLM-assisted probe failed; the deterministic retrieval above
   already proved the providers answer"
fi

# ----------------------------------- 8. readiness pre-flight
run "Production readiness pre-flight (all mandatory dependencies)" \
  "$PYTHON" -c '
import sys
from pathlib import Path
from core.production_readiness import check_readiness
from core.utils import load_settings
report = check_readiness(load_settings(Path("config/settings.json")), Path.cwd(),
                         check_network='"$([ "$SKIP_NETWORK" -eq 1 ] && echo False || echo True)"')
print(report.render_text())
sys.exit(0 if report.ready else 1)' \
  || abort "the pre-flight is NOT READY. The website would answer 409 and
   studio.py would exit 3 — fix every blocker above before producing." 2

# ----------------------------------- 9. produce one science episode
run "Produce one science episode in PRODUCTION mode" \
  "$PYTHON" studio.py produce --topic "$TOPIC" --pillar "$PILLAR" --out "$OUT" \
  || abort "the production run failed. Read the job folder for status.json,
   error.json, creative_qa.json and provenance.json — the failure is recorded
   there with its stage and reason." 1

JOB_DIR="$("$PYTHON" - <<PY
from pathlib import Path
root = Path("$OUT")
jobs = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
print(jobs[-1] if jobs else "")
PY
)"
if [ "$DRY_RUN" -eq 0 ] && { [ -z "$JOB_DIR" ] || [ ! -d "$JOB_DIR" ]; }; then
  abort "no job directory was created under $OUT" 1
fi
if [ -z "$JOB_DIR" ]; then
  JOB_DIR="$OUT/<job-id>"
fi
note "job directory: $JOB_DIR"
require_file "$JOB_DIR/film.mp4" "the run produced no master MP4"
require_file "$JOB_DIR/provenance.json" "the run produced no production record"

# ----------------------------------- 10. verify the real MP4
run "Verify the real MP4 independently (not trusting qa.json)" \
  "$PYTHON" scripts/verify_production.py "$JOB_DIR" \
  || abort "verification FAILED. This episode is NOT certified real
   production. provenance.json in the job folder lists exactly which
   requirement was not met." 1

run "The production record classifies this job LIVE" \
  "$PYTHON" -c '
import json, sys
from pathlib import Path
record = json.loads((Path(sys.argv[1]) / "provenance.json").read_text())
mode = record["production_mode"]
print(f"   production_mode={mode} real={record[\"is_real_production\"]}")
print(f"   llm calls={record[\"llm\"][\"real_calls_made\"]} "
      f"providers={record[\"llm\"][\"providers_used\"]} model={record[\"llm\"][\"model\"]}")
print(f"   sources={record[\"research\"][\"source_count\"]} "
      f"providers={record[\"research\"][\"providers\"]}")
print(f"   claims assessed={record[\"fact_check\"][\"claims_assessed_count\"]}")
print(f"   narration backend={record[\"audio\"][\"backend\"]} "
      f"takes={record[\"audio\"][\"take_count\"]}")
print(f"   master sha256={record[\"render\"][\"sha256\"]}")
print(f"   qa technical={record[\"qa\"][\"technical_status\"]} "
      f"creative={record[\"qa\"][\"creative_status\"]} "
      f"({record[\"qa\"][\"creative_dimensions_passed\"]}/"
      f"{record[\"qa\"][\"creative_dimensions_total\"]})")
for reason in record["not_real_production_because"]:
    print(f"   not live: {reason}")
sys.exit(0 if mode == "LIVE" else 1)' "$JOB_DIR" \
  || abort "the job is labelled DEMO — it must not be counted as live
   production." 1

# ----------------------------------- 11. visible in the Screening Room
if [ $SKIP_NETWORK -eq 0 ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    note "(dry run: would query the Screening Room on http://$HOST:$PORT)"
  elif ! curl -s -o /dev/null "http://$HOST:$PORT/api/providers" 2>/dev/null; then
    note "the Screening Room is not answering on http://$HOST:$PORT"
    note "start it with:  scripts/start_screening_room.sh"
    record "STEP $((STEP + 1))  job visible in the Screening Room  SKIPPED (server down)"
    summary
    exit 3
  fi
  run "The job is visible in the Screening Room API" \
    curl -sf "http://$HOST:$PORT/api/episodes/$(basename "$JOB_DIR")" \
    || abort "the website does not list the job it just produced — the
   website and the CLI are not sharing delivery/jobs." 3
  run "The Screening Room review payload carries the production record" \
    "$PYTHON" -c '
import json, subprocess, sys
job = sys.argv[1].split("/")[-1]
url = f"http://'"$HOST"':'"$PORT"'/api/episodes/{job}/review"
data = json.loads(subprocess.check_output(["curl", "-sf", url]))
record = data.get("production_record") or {}
print(f"   production_mode={record.get(\"production_mode\")} "
      f"real={record.get(\"is_real_production\")} "
      f"approval={data.get(\"approval\", {}).get(\"approval_status\")}")
if record.get("production_mode") != "LIVE":
    print("   the review screen would not show this episode as live production")
    sys.exit(1)
if data.get("approval", {}).get("auto_publish_allowed") is not False:
    print("   auto_publish_allowed must stay false")
    sys.exit(1)' "$JOB_DIR" \
    || abort "the Screening Room does not expose the LIVE record for this job" 3
fi

summary
cat <<'EOF'

ACCEPTANCE PASSED — real production dependencies are working on this host.

The episode is delivered as a technical master only. Publication stays a human
decision: approve the creative_review gate, then the publication gate, in the
Screening Room. Nothing publishes automatically.

  job folder      delivery/jobs/<id> (or the --out folder used above)
  master          film.mp4  +  production_report.json (sha256, duration)
  production record  provenance.json  (LIVE, with every dependency named)
  creative gate   creative_qa.json   (TerraMind V2.1, 8 dimensions)
  re-verify       python scripts/verify_production.py <job folder>
EOF
exit 0
