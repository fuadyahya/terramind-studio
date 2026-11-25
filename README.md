# CURIOSITY LAB — AI YouTube Shorts Automation Studio

**Version:** 0.2
**Tagline:** Big Questions. Tiny Videos.
**Pillars:** Science • History • Space
**Format target:** English-language, stylized 3D cartoon, 9:16, 100–130 seconds (target 115), 3 Shorts/day.

This is the first runnable foundation of the automation studio. See `CHANGELOG.md` for project updates. It creates a complete **content-production package** (idea, research brief, fact-check notes, script, storyboard, 3D plan, voice plan, edit plan, QC report, YouTube metadata draft, and analytics plan).

> Current milestone: the project does **not** yet render the full story into a finished MP4, generate final TTS audio, or upload to YouTube. Those stages are deliberately gated until the source, media, and publishing checks are implemented and tested.

## 1. Team structure

| ID | Agent | Main responsibility |
|---|---|---|
| 00 | Studio Director | Coordinates the workflow and sets the release gate |
| 01 | Trend Scout | Suggests ideas and content angles; no live-trend claims yet |
| 02 | Researcher | Prepares claims and candidate sources |
| 03 | Fact Checker | Flags overclaims and source gaps |
| 04 | Scriptwriter | Writes a 100–130 second (roughly 270–350 word) English narration |
| 05 | Creative Director | Converts narration into 6 compact storyboard scenes |
| 06 | 3D Animator | Prepares Blender production instructions |
| 07 | Voice Director | Prepares English TTS text and voice direction |
| 08 | Video Editor | Prepares timeline, subtitle style, and export plan |
| 09 | Quality Controller | Checks quality and blocks unverified releases |
| 10 | SEO & Publisher | Creates metadata; upload is disabled |
| 11 | Growth Analyst | Defines metrics and future experiments |

Each hand-off is saved as JSON in the job folder. This makes agent work auditable and easier to rerun.

## 2. Recommended computer setup

Primary environment: **Ubuntu 22.04**. Windows 11 can remain available for browsing, design, and administration.

The initial workflow uses Python's standard library and a local Ollama model. It does not require an OpenAI API key. The default local fallback model is `qwen2.5:3b` (configured in `config/settings.json`) to keep the download and memory footprint modest. Its listed license is Apache 2.0. The model is much smaller than frontier hosted models, so expect lower writing and reasoning quality; always review facts and scripts. <https://ollama.com/library/qwen2.5:3b>

## 3. Install on Ubuntu 22.04

Cara ringkasnya, jalankan `scripts/bootstrap_ubuntu.sh` dari folder proyek, atau jalankan langkah manual di bawah.

Open Terminal and run:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip curl ffmpeg
```

Extract this ZIP, then enter the project folder. For example:

```bash
cd ~/Downloads/curiosity_lab_studio
python3 -m venv .venv
source .venv/bin/activate
python studio.py doctor
```

The demo does not need Ollama. Run it first:

```bash
python studio.py run --demo --topic "Why is space silent?" --pillar space
```

Then inspect the newest job folder inside `outputs/`.

## 4. Enable the local AI agents

Install Ollama using the official Linux install command:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

Download the configured model:

```bash
ollama pull qwen2.5:3b
```

Check the model is available:

```bash
ollama list
```

Then run one local-model job:

```bash
source .venv/bin/activate
python studio.py run --topic "Why does the Moon have craters?" --pillar space
```

The first request can take longer while the local model loads. Ollama's local chat endpoint is `http://127.0.0.1:11434/api/chat`.

## 5. Commands

```bash
# Environment check
python studio.py doctor

# Free demo, no model required
python studio.py run --demo --topic "Why is space silent?" --pillar space

# Real local-model workflow
python studio.py run --topic "How did Roman concrete last so long?" --pillar history

# Show recent jobs
python studio.py status
```

Pillars accepted: `science`, `history`, `space`.

## 6. Output files

Every production run creates a unique folder under `outputs/` with:

- `00_studio_brief.json`
- `01_idea.json`
- `02_research.json`
- `03_fact_check.json`
- `04_script.json` and `narration.txt`
- `05_storyboard.json`
- `06_animation_plan.json`
- `07_voice_plan.json` and `voiceover.txt`
- `08_edit_plan.json` and `subtitles_draft.srt`
- `09_quality_report.json`
- `10_youtube_metadata.json`
- `11_analytics_plan.json`
- `package_index.json`

## 7. First Blender preview

A reusable cartoon space look-development scene is included. Once Blender is installed and available in PATH:

```bash
blender -b --python production/blender/render_cartoon_preview.py -- \
  --output outputs/blender_preview.mp4 --seconds 8 --preview
```

This makes an 8-second, 360×640, 12-fps preview with an original astronaut mascot and space scene. Inspect this proof before attempting a 100–130 second render. It is not yet a storyboard-driven renderer; connecting individual storyboard scenes is the next milestone.

## 8. Important release gates

The system intentionally does not publish automatically in this milestone:

1. Candidate sources are not treated as verified sources.
2. The final MP4 must exist and pass visual/audio checks.
3. Music, sound effects, fonts, models, and other assets need usage-rights checks.
4. YouTube API credentials and explicit publication settings are not configured.
5. The first few videos should be reviewed by a human before any automated publishing is enabled.

A small local language model can make mistakes, particularly with historical dates, scientific numbers, and citations. Do not rely on generated references without checking them.

## 9. GitHub integrations (new)

A curated registry of upstream projects is in `integrations/github_repos.json`, with installation guidance in `integrations/README.md`.

Core repositories: Ollama for the local LLM and FFmpeg for media assembly. Optional repositories/packages:

- Pocket TTS for local English voiceover: `scripts/install_optional_integrations.sh --tts`
- faster-whisper for CPU transcription and subtitle timecodes: `scripts/install_optional_integrations.sh --asr`
- Google API Python Client and OAuth packages for a future YouTube uploader: `scripts/install_optional_integrations.sh --youtube`
- MCP for Blender for interactive scene prototyping (manual opt-in only; not part of the automated release path)

Example voiceover generation after installing Pocket TTS:

```bash
python studio.py tts \
  --input outputs/JOB_ID/voiceover.txt \
  --output outputs/JOB_ID/voiceover.wav \
  --voice alba \
  --language english_7m_2026-10
```

Example subtitle timing after installing faster-whisper:

```bash
python integrations/transcribe_audio.py outputs/JOB_ID/voiceover.wav \
  --output outputs/JOB_ID/voiceover_transcript.srt --model base.en
```

**Voice license:** the Pocket TTS code is MIT, but each voice has a separate license. The example `alba` voice is listed under CC BY 4.0; add attribution when using it. Verify voice/model terms before monetized use. The Pocket TTS Linux instructions specifically recommend CPU-only PyTorch wheels to avoid downloading unnecessary CUDA runtime packages.

**Blender MCP privacy:** the third-party addon has a separate terms/privacy document. Its documentation states that minimal anonymous usage telemetry is sent by default; use `DISABLE_TELEMETRY=true` when running its MCP server to disable telemetry completely. Keep this tool optional and do not connect it to unattended publishing until tested.

YouTube upload remains disabled until OAuth credentials, release approval and upload safeguards are implemented.

## 10. Next build milestones

1. Test this package on the Ubuntu laptop and confirm Ollama/Blender compatibility.
2. Add source retrieval and URL/content verification for Researcher and Fact Checker.
3. Connect storyboard scenes to Blender's camera, props, and shot generation.
4. Add local English TTS and audio QC.
5. Add FFmpeg assembly, subtitle timing, and final MP4 QC.
6. Add YouTube OAuth/API upload behind an explicit release switch.
7. Add analytics import and improve content decisions from real channel data.

## 11. Folder layout

```text
curiosity_lab_studio/
├── studio.py
├── config/settings.json
├── agents/                 # 12 role-based agents
├── core/                   # LLM client, orchestrator, checks
├── production/blender/     # 3D cartoon preview template
├── integrations/           # GitHub repo registry and optional adapters
├── outputs/                # generated production packages
├── logs/                   # execution logs
└── tests/
```
