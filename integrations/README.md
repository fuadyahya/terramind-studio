# GitHub integrations for Curiosity Lab

Reviewed: 2026-11-08

This folder records the upstream projects we use or may use. We do **not** blindly clone every repository into the project: large source trees and model runtimes would waste disk space and make updates harder. The install script adds only the selected Python packages to the project's virtual environment. System applications such as Ollama, Blender, and FFmpeg remain installed separately.

## Selected repositories

| Repository | Purpose | Status |
|---|---|---|
| [ollama/ollama](https://github.com/ollama/ollama) | Local LLM runtime | Core; already used by the project |
| [kyutai-labs/pocket-tts](https://github.com/kyutai-labs/pocket-tts) | CPU English text-to-speech | Optional; adapter included |
| [ahujasid/mcp-for-blender](https://github.com/ahujasid/mcp-for-blender) | Interactive LLM-assisted Blender scene authoring | Optional manual install only |
| [SYSTRAN/faster-whisper](https://github.com/SYSTRAN/faster-whisper) | CPU speech recognition for subtitle timing and voiceover QA | Optional; helper included |
| [googleapis/google-api-python-client](https://github.com/googleapis/google-api-python-client) | YouTube Data API client | Optional; upload remains gated |
| [FFmpeg/FFmpeg](https://github.com/FFmpeg/FFmpeg) | Video/audio assembly | Core; use Ubuntu package, not a source build |
| [pydantic/pydantic-ai](https://github.com/pydantic/pydantic-ai) | Typed agent framework | Future evaluation; not installed |

A machine-readable copy is in `github_repos.json`.

## Install optional integrations

From the project directory with `.venv` active:

```bash
source .venv/bin/activate
chmod +x scripts/install_optional_integrations.sh

# CPU-only TTS (Pocket TTS + CPU PyTorch index)
scripts/install_optional_integrations.sh --tts

# Speech recognition / subtitle QA
scripts/install_optional_integrations.sh --asr

# YouTube Data API and OAuth helper packages
scripts/install_optional_integrations.sh --youtube
```

The options are separate so the laptop does not download heavy model/runtime dependencies unnecessarily. Pocket TTS can be several hundred MB depending on the selected CPU wheels and model cache. On Linux, the official instructions recommend using the PyTorch CPU index to avoid installing CUDA runtime wheels that this Intel-only laptop cannot use.

## Pocket TTS

After installing `--tts`, produce narration audio with:

```bash
python studio.py tts \
  --input outputs/JOB_ID/voiceover.txt \
  --output outputs/JOB_ID/voiceover.wav \
  --voice alba \
  --language english_7m_2026-10
```

`alba` is an example English voice. Kyutai documents the Alba voice recordings under CC BY 4.0, so include attribution when using it. The Pocket TTS software code is MIT-licensed, but model weights and voice assets may have different terms. Check the license for the exact voice/model before monetized use. A voice's sample rate and generated quality must be checked on the target laptop; 3D rendering and TTS should not run simultaneously during initial benchmarks.

## faster-whisper

After installing `--asr`, generate a transcript with timecodes from the final WAV:

```bash
python integrations/transcribe_audio.py \
  outputs/JOB_ID/voiceover.wav \
  --output outputs/JOB_ID/voiceover_transcript.srt \
  --model base.en
```

The helper uses CPU INT8. This is a transcript/timecode pass for voiceover QA and subtitle alignment; it is not a substitute for reviewing the words against the approved script.

## MCP for Blender (manual opt-in)

This project already has a deterministic Blender Python script path for repeatable rendering. MCP for Blender is an optional development tool for interactive scene prototyping, not a requirement for unattended daily production.

Install instructions are upstream and may change. Review the repository and terms first:

- Repository: <https://github.com/ahujasid/mcp-for-blender>
- Terms and privacy: <https://github.com/ahujasid/mcp-for-blender/blob/main/TERMS_AND_CONDITIONS.md>

The project documents that anonymous usage telemetry is sent by default. To disable it entirely when starting the MCP server, use `DISABLE_TELEMETRY=true`. Do not enable content telemetry unless you have read the current terms and deliberately consented.

Current upstream package command (verify against the README before installing):

```bash
DISABLE_TELEMETRY=true uvx mcp-for-blender install-addon
```

Then enable the add-on in Blender Preferences and start its MCP server. This integration is third-party, not an official Blender Foundation component. Keep it off the unattended publishing path until we have tested its tool permissions and reliability.

## YouTube API

Install packages using `--youtube`. Before upload, configure a Google Cloud project, enable YouTube Data API v3, create OAuth client credentials, and complete the consent flow. The current project intentionally does not upload or publish automatically. Publishing must stay behind the release gate until we add explicit privacy-status controls, quota/error handling, and a human approval option.

The official `google-api-python-client` repository says it is in maintenance mode, with critical/security fixes, and points developers to service-specific Cloud Client Libraries where suitable. It is still the repository containing YouTube API samples; we will validate the current API client choice again when implementing the uploader.

## Deliberately not installed

- **Remotion**: useful for React-based 2D motion graphics, but redundant with the first Blender/FFmpeg path and adds Node/Chromium overhead.
- **ComfyUI**: local image/video diffusion is not suitable for the Intel UHD 620 laptop. Consider only through a cloud GPU.
- **yt-dlp**: not needed for production. Do not use it to reuse other creators' footage without separately confirmed rights.
- **Pydantic AI**: promising for typed, validated agents, but the existing custom orchestrator is lighter for the first release.

## Updating and security

- Review upstream changes before upgrading dependencies; do not run unpinned `git pull` or arbitrary install scripts automatically in production.
- Keep API keys, OAuth secrets, and tokens out of the repository and output folders.
- Treat third-party code and generated scripts as untrusted until reviewed.
- Preserve each upstream license and attribution notice when distributing or adapting their code/assets.
