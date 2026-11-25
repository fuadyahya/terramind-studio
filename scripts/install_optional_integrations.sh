#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PYTHON="${PROJECT_DIR}/.venv/bin/python"
VENV_PIP="${PROJECT_DIR}/.venv/bin/pip"

usage() {
  cat <<'EOF'
Curiosity Lab optional GitHub integrations

Usage:
  scripts/install_optional_integrations.sh [--tts] [--asr] [--youtube]

Options:
  --tts       Install Kyutai Pocket TTS with CPU-only PyTorch wheels.
  --asr       Install SYSTRAN faster-whisper for CPU transcription.
  --youtube   Install Google API + OAuth packages for future YouTube upload.
  --help      Show this help.

Run with the project virtual environment already created. Options may be combined.
No option is selected by default; nothing is installed without an explicit flag.
EOF
}

install_tts=false
install_asr=false
install_youtube=false

if [[ $# -eq 0 ]]; then
  usage
  exit 2
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tts) install_tts=true ;;
    --asr) install_asr=true ;;
    --youtube) install_youtube=true ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
  esac
  shift
done

if [[ ! -x "$VENV_PYTHON" || ! -x "$VENV_PIP" ]]; then
  echo "ERROR: .venv not found. Run scripts/bootstrap_ubuntu.sh first." >&2
  exit 1
fi

if [[ "$install_tts" == true ]]; then
  echo "[1/3] Installing Pocket TTS with CPU-only PyTorch wheels..."
  "$VENV_PIP" install --extra-index-url https://download.pytorch.org/whl/cpu pocket-tts
fi

if [[ "$install_asr" == true ]]; then
  echo "[2/3] Installing faster-whisper..."
  "$VENV_PIP" install faster-whisper
fi

if [[ "$install_youtube" == true ]]; then
  echo "[3/3] Installing Google YouTube API and OAuth dependencies..."
  "$VENV_PIP" install google-api-python-client google-auth-oauthlib google-auth-httplib2
fi

echo "Optional integration installation finished. Run: ${VENV_PYTHON} studio.py doctor"
