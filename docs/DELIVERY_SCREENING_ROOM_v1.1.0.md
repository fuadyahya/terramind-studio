# TerraMind Screening Room v1.1.0 — Delivery Report

**Date:** 2026-11-20 · **Branch:** `arena/024486bc-curiosity-lab-studio` · **Base:** `e92a69c` → **HEAD:** `209dc40`
**Upstream baseline:** TerraMind Water v1.0.0 (`TerraMind-Water-v1.0.0.zip`, SHA-256 `2878bd05cba70f7c74a3bb6df92cb23e77ed27ae7fcdfac7f32f1fea74494dbb` — verified before use)

## 1. What was delivered

A working automated production pipeline behind the existing local website: **enter a topic → get a completed, previewable 9:16 MP4 episode.**

| Phase | Deliverable | Status |
|---|---|---|
| P0 | Deploy Models DeepSeek V4.1 Flash provider in `core/llm.py` (configurable primary, Ollama fallback, metrics/retry/structured output preserved) | ✅ committed `912dcd1`, 32 mocked tests pass |
| P1 | `ScreeningRoomPipeline` — orchestrates the **existing** agent chain (no duplicate agents): StudioManager → TrendScout → Researcher → FactChecker → Scriptwriter → CreativeDirector → VoiceDirector → voice takes → episode assembly → Water renderer → FFprobe QA → production report | ✅ committed `209dc40` |
| P2 | Dynamic storyboard → voice → renderer input: `production/water/render.py` accepts a generated `episode` dict; Water v1.0.0 fixture path preserved byte-for-byte (timing, sync, encode, QA) | ✅ committed `8ea8db3` |
| P3 | Screening-room website: topic input, per-stage live progress, script/storyboard inspection, structured agent errors, MP4 preview (HTTP range), QA + production reports; `studio.py produce` CLI | ✅ committed `209dc40` |
| P4 | Real new-topic end-to-end run | ✅ two new topics rendered through real FFmpeg in the sandbox with the offline demo brain and **labelled fixture audio** (see §6/§8); a full live-LLM + pocket-tts run requires the user's WSL machine (§7) — exact commands provided |

**Preserved from Water v1.0.0 (unchanged semantics):** 24 FPS frame-accurate audio sync (`n = ceil(sec·24)+8` frames per take), zero-padded 48 kHz master, `-c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p -c:a aac -b:a 128k -movflags +faststart`, FFprobe delivery assertions (h264+aac, 720×1280, `24/1`, `nb_frames`, audio within 0.05 s), `silencedetect`/`volumedetect` audit, the 95–135 s delivery gate, the fixture screening-room endpoints (`/`, `POST /produce`, `/status`, `/film.mp4`, `/qa.json`), and all fixture assets (SHA-256-pinned in `tests/test_water_fixture_preserved.py`).

## 2. Changed-file manifest (31 files, +4,400 / −38)

**Modified:** `.env.example` · `.gitignore` · `agents/creative_director.py` · `agents/scriptwriter.py` · `config/settings.json` · `core/doctor.py` · `core/llm.py` · `studio.py`
**Added (code):** `production/water/pipeline.py` · `production/water/episode.py` · `production/water/render.py`* · `production/water/site.py`* · `production/water/index.html`* · `scripts/deploy_smoke.py` (* = vendored Water file extended, fixture behavior preserved)
**Added (vendored Water v1.0.0 assets):** `production/water/{story.json, atlas.png, cycle.svg, take1–take5.mp3, requirements.txt, README.md}` · `outputs/.gitkeep`
**Added (tests):** `tests/test_deploy_provider.py` (32) · `tests/test_episode_contract.py` · `tests/test_water_fixture_preserved.py` · `tests/test_water_renderer_dynamic.py` · `tests/test_screening_room_pipeline.py` (10) · `tests/test_site_api.py` (15)

Full patch: `PATCH.diff` in the delivery ZIP (`git diff e92a69c..209dc40`).

## 3. How a topic becomes a film

1. `POST /api/episodes {"topic": ...}` (website) or `studio.py produce --topic ...` (CLI) → `ScreeningRoomPipeline.run()`.
2. Agents execute in order with the existing `HybridLLMClient` (or the offline demo brain). Every handoff is checked by the existing `HandoffValidator`; one revision round, then fail-closed. Results persist as the agents' own artifacts (`00_studio_brief.json` … `07_voice_plan.json`).
3. **Fact gate:** `PASS_WITH_SOURCES` proceeds; `NEEDS_HUMAN_SOURCE_REVIEW` proceeds with an explicit human-review note (publication decisions stay human-gated — nothing auto-publishes); any other verdict fails the job.
4. Voice: `pocket_tts` backend = AudioEngine (pocket-tts CLI → EBU R128 normalize −16 LUFS / −1.5 dBTP → 192k MP3 → quality check), fails closed if the CLI is absent; `file` backend = user-supplied takes, always labelled as fixture audio.
5. **Duration gate before rendering:** measured takes → `ceil(s·24)+8` frames each → total must fall inside the configured window (95–135 s), else `DurationGate` (renderer never starts).
6. `episode.py` assembles the renderer contract (narration verbatim, derived titles/subtitles/tags, evidence-based source line, deterministic motif art) and `render.py` builds the film with the preserved Water timing/encode/QA code.
7. QA re-verifies with FFprobe + audio audit; `production_report.json` + `status.json` + `handoff_validation.json` are written into `delivery/jobs/<job_id>/`; the website previews the MP4.

## 4. P0 DeepSeek provider (Deploy Models)

- `core/llm.py`: `DeployClient` (OpenAI-compatible `POST {base}/chat/completions`), default base `https://api-cdn.deploy.com/api/v1`, default model `deepseek-ai/deepseek-v4.1-flash`.
- Env: `DEPLOY_API_KEY` (required, never logged — redaction verified by test), `DEPLOY_BASE_URL`, `DEPLOY_MODEL`, `DEPLOY_LITE_MODEL`. Config fallback: `config/settings.json → llm.deploy`. `llm.primary` selects `deploy` (default) / `gemini` / `ollama`; `HybridLLMClient` interface, token metrics, timeouts, exponential-backoff retries, JSON structured output, and Ollama fallback all preserved. `finish_reason == "length"` is rejected as truncation, never retried.
- `config/settings.json` ships `"primary": "deploy"`. `core/doctor.py` checks the key, base URL reachability and model list.
- **Test evidence (sandbox, mocked):** `tests/test_deploy_provider.py` — 32 passed (auth headers, retryable status set, truncation rejection, redaction, fallback-to-Ollama, metrics).
- **Live API smoke test (run on WSL — the sandbox has no key and no route to `api-cdn.deploy.com`):**
  ```bash
  export DEPLOY_API_KEY="sk-..."          # never commit this
  python scripts/deploy_smoke.py          # exit 0 = contract OK, 1 = contract failure, 2 = unconfigured
  ```

## 5. Regression tests

```bash
source .venv/bin/activate
pytest -q                                  # 770 passed, 2 skipped (fast; encoders stubbed)
TERRAMIND_RENDER_TESTS=1 pytest -q \
  tests/test_water_renderer_dynamic.py \
  tests/test_screening_room_pipeline.py    # 21 passed — REAL FFmpeg encode + FFprobe QA (~30 s)
```
Captured output: `EVIDENCE/regression.txt` in the delivery ZIP (sandbox: Python 3.11.2, ffmpeg n9.0.2, ffprobe N-66595 static).

## 6. Sandbox evidence runs (real encoder, labelled fixture audio)

Both topics are **new** (absent from the Water release, whose only episode is "Where did the puddle go?"). No script, storyboard, or voice takes were supplied by the user.

| | Job A (CLI) | Job B (website HTTP API) |
|---|---|---|
| Topic | Why is the night sky dark? | How do sea turtles navigate across entire oceans? |
| Command | `python studio.py produce --topic "..." --pillar space --demo --voice-backend file --takes-dir delivery/fixture_takes` | `POST /api/episodes` (same backend) |
| Pipeline | 11/11 stages PASSED | 11/11 stages PASSED, live per-stage polling observed |
| Result | **VERIFIED**, 102.25 s, 720×1280, `24/1`, h264 High + aac LC 48 kHz mono, sync Δ0.000 s, 2,454 frames, 3,161,229 B, SHA-256 `84e2ae7a5cda…`, 15.5 s processing | **VERIFIED**, 102.25 s, same contract, 3,607,885 B; motifs `water, water, …` |

**Honest labelling:** in the sandbox these runs use the offline demo brain (template agents, zero LLM calls — recorded in `status.json → mode.llm`) and `delivery/fixture_takes/` sine-wave WAVs (recorded as `mode.tts = "file"`; `README.txt` in that folder states *FIXTURE AUDIO — NOT TTS OUTPUT*). They prove the orchestration, gates, renderer, encoder and website; they are **not** the final editorial product.

## 7. WSL Ubuntu 22.04 — real production run (live LLM + pocket-tts)

Target: Python 3.10.12, Intel UHD 620 (CPU-only), existing TerraMind venv, FFmpeg, Ollama.

```bash
# 0. Unpack the delivery ZIP (or pull the branch), then:
cd curiosity_lab_studio
sudo apt update && sudo apt install -y python3-venv ffmpeg          # or: bash scripts/bootstrap_ubuntu.sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt                                 # core is stdlib; adds pytest/pypdf
pip install -r production/water/requirements.txt                    # Flask + Pillow for renderer/site

# 1. Voice engine (CPU wheels, PyTorch CPU index — no CUDA on Intel UHD 620)
bash scripts/install_optional_integrations.sh --tts                 # pocket-tts + alba voice

# 2. LLM provider — pick one (or both; deploy is primary, ollama is fallback)
export DEPLOY_API_KEY="sk-..."                                      # Deploy Models DeepSeek V4.1 Flash
#   optional overrides: DEPLOY_BASE_URL, DEPLOY_MODEL
ollama serve && ollama pull qwen2.5:3b                              # local fallback

# 3. Health check — every row should be [OK] for a full live run
python studio.py doctor
python scripts/deploy_smoke.py                                      # live API contract test

# 4a. Website (recommended): screening room with live progress + preview
python -m production.water.site
#     open http://localhost:8080 → type a topic → Start production
#     demo/offline mode: tick "demo" and choose the file backend

# 4b. CLI equivalent
python studio.py produce --topic "Why do octopuses have three hearts?" --pillar science
#     real LLM + real pocket-tts narration; add --demo and/or
#     --voice-backend file --takes-dir DIR only for offline rehearsals
```

Expected: 95–135 s, 720×1280 @ 24 FPS, H.264 + AAC, English expressive narration (pocket-tts `alba`), frame-accurate sync, FFprobe-verified; preview in the website's Finished episodes list; QA in `delivery/jobs/<job_id>/{qa.json, production_report.json}`.

## 8. Remaining limitations (stated plainly)

1. **Expressive English narration requires pocket-tts on the user's machine.** The sandbox has no TTS runtime, so the two evidence films use labelled sine-wave fixture audio. The acceptance criterion "English expressive narration" is met only by a WSL run (`--voice-backend pocket_tts`, the default).
2. **No live Deploy API call was made** — `api-cdn.deploy.com` is unreachable from the sandbox. Provider behavior is proven by 32 mocked contract tests; the live smoke test is one command (§4). Nothing was fabricated.
3. **Demo-brain scripts are template prose** (fixed narrative skeleton around the topic). Editorial quality, real sources and better scene tags need the live LLM path; the fact-checker's demo verdict is `NEEDS_HUMAN_SOURCE_REVIEW` by design, and the production report always carries the human-review note.
4. **One production at a time** (encoder lock, 409 on overlap) — inherited from Water v1.0.0 and kept deliberately for the single-laptop target.
5. **No publication features exist** (by requirement). `production_report.json` status is `VERIFIED_TECHNICAL_DELIVERY`; editorial review remains human-gated.
6. Fixture-audio runs need a takes count matching the scene count; the `file` backend fails closed with a clear message otherwise.
7. Visual review of the new motif art (deterministic per-topic panels) is pending human eyes; technical QA (encode/sync/audio audit) is automated and passing.

## 9. Delivery ZIP contents

```
TerraMind-ScreeningRoom-v1.1.0.zip
├── DELIVERY_REPORT.md          (this document)
├── PATCH.diff                  (git diff e92a69c..209dc40 — full source patch)
├── <full tracked source tree>  (runnable as-is: unzip → §7 commands)
└── EVIDENCE/
    ├── regression.txt          (770 + 21 + 32 test output, encoder versions)
    ├── fixture_takes_README.txt(audio labelling)
    ├── night-sky/              (Job A: film.mp4, qa.json, production_report.json, status.json, episode.json)
    └── sea-turtles/            (Job B: same set — produced through the website API)
```
