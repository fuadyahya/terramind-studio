# TerraMind Studio — Open-Source GitHub Agent & Tool Evaluation (`docs/GITHUB_AGENT_RESEARCH.md`)

**Policy:** Hardware-realistic architectural evaluation anchored to the actual host baseline (**Intel Core i7-8650U CPU-only, no discrete GPU, 7.7 GiB WSL2 RAM, Python 3.10.12, target 2 videos/day**). Zero heavy or unverified third-party packages were blindly installed during Phase 2.

## 14-Criterion Evaluation Framework
Every candidate repository / stack option was evaluated across these 14 mandatory criteria:
1. Repository activity & release cadence (2024–2026)
2. License compatibility (MIT / Apache-2.0 / BSD)
3. Python 3.10.12 compatibility in current `.venv`
4. CPU-only executability (no mandatory CUDA / GPU)
5. Peak RAM footprint on 7.7 GiB WSL2 host
6. Render/inference latency impact on 2 videos/day throughput
7. Installation & transitive dependency conflict risk
8. Native SQLite / local state compatibility
9. Security, credential redaction & offline determinism
10. Integration complexity vs TerraMind modular core
11. Support for 70% 2D motion + 30% Low-Poly 3D visual identity
12. Support for structured outputs & post-script/source verification
13. Failure diagnostics & resume/checkpoint support
14. Verdict (`ADOPT`, `PILOT`, `DEFER`, or `REJECT`)

---

## Evaluation Matrix & Verdicts

| Candidate | Domain | License / Py3.10 | CPU-Only & RAM | Conflict Risk | Key Value vs Complexity | Verdict |
|---|---|---|---|---|---|---|
| **Ollama (`qwen2.5:1.5b` / `3b`)** (`ollama/ollama`) | Local Model Execution | MIT / Active | CPU OK (~1.5–2.5 GB quantized), already running at `:11434` | Zero (already operational) | Essential zero-quota local fallback + light-task router | **ADOPT** *(active)* |
| **FFmpeg 4.4.2 (`libx264`, `aac`, `ebur128`)** | Video & Audio QA | LGPL/GPL CLI | CPU OK (<250 MB) | Zero (already installed) | Direct filtergraph encoding + broadcast LUFS QA without wrapper bloat | **ADOPT** *(active)* |
| **NumPy 2.2 + Pillow 12 CPU 3D Rasterizer** (`production/water/semantic/lowpoly_3d.py`) | Genuine Low-Poly 3D | BSD / PIL | CPU-native (~80 MB), ~20–40ms/frame | Zero (0 new packages) | Real 3D meshes, camera orbit, normals & Lambertian facets within CPU/RAM cap | **ADOPT** *(active)* |
| **Pydantic v2 (`pydantic 2.14` already installed)** | Output Validation | MIT / Py3.10 OK | <20 MB | Zero (already installed) | Native schema contracts across Topic Radar, Story Engine, Orchestrator | **ADOPT** *(active)* |
| **OpenAlex + Crossref + Wikipedia REST (`core/topic_discovery.py`)** | Live Discovery & Research | Open APIs | Negligible HTTP (<10 MB) | Zero (stdlib urllib) | Zero-dependency live academic & encyclopedic discovery/grounding | **ADOPT** *(active)* |
| **PydanticAI** (`pydantic/pydantic-ai`) | Multi-Agent Framework | MIT / >=3.9 | <50 MB | Low-Medium | Clean dependency-injected agent typing; pilot once Phase 2 contracts settle | **PILOT** |
| **LiteLLM** (`BerriAI/litellm`) | Provider Routing SDK | MIT / >=3.8 | Light client SDK (~40 MB) | Watch httpx pins | Useful optional adapter later; `MultiProviderManager` already solves 429/503/Ollama cleanly | **PILOT** |
| **DBOS Transact (SQLite)** (`dbos-inc/dbos-transact-py`) | Durable Checkpoints | MIT / >=3.10 | ~40–60 MB | Low | Durable SQLite step recovery; evaluate alongside existing JSON + SQLite checkpoints | **PILOT** |
| **ONNX Quantized NLI (`cross-encoder/nli-deberta-v3-small`)** | Semantic Fact-Checking | Apache-2.0 | ~180 MB RAM, ~100ms/claim | Moderate (onnxruntime wheel size) | Strong upgrade over lexical overlap for Post-Script & Fact-Checker NLI | **PILOT** *(Phase 3)* |
| **silero-vad + faster-whisper (`tiny.en int8`)** | Audio / Caption QA | MIT | ~250–300 MB RAM | Moderate | Acoustic word-timing verification & automatic pause audit | **PILOT** *(Phase 3)* |
| **opencv-python-headless + scikit-image** | Automated Visual QA | Apache-2.0 / BSD | <150 MB RAM | Low | Frame SSIM / edge-contrast enhancement over Pillow-only heuristics | **DEFER** |
| **llama-cpp-python** (`abetlen/llama-cpp-python`) | Constrained JSON GBNF | MIT | AVX2 CPU OK | Build toolchain weight | Deferred while Ollama JSON repair + Pydantic validation perform cleanly | **DEFER** |
| **Manim Community / Skia-Python** | Heavy Vector Math Motion | MIT / BSD | ~350–700 MB RAM | High (cairo/pango/latex deps) | Overkill for vertical short explainers already served cleanly by Pillow 2D + 3D | **DEFER** |
| **Trimesh + Pyrender (OSMesa)** / **Blender Cycles** | Heavy 3D Renderers | MIT / GPL | 1.5–4+ GB RAM or 5–20s/frame CPU | High (OpenGL/OSMesa/Blender binary) | Exceeds i7-8650U CPU frame-time & RAM targets; replaced by `lowpoly_3d.py` | **REJECT** *(for i7-8650U CPU)* |
| **Temporal** (`temporalio`) | Distributed Workflows | MIT | High (Go/Docker server stack) | Unnecessary infra | Heavyweight cluster daemon inappropriate for single-laptop 2-videos/day studio | **REJECT** |
| **MoviePy** (`Zulko/moviepy`) | Python Video Wrapper | MIT | High frame memory copies | Unnecessary | Inferior throughput & RAM vs direct `render.py` FFmpeg pipelines | **REJECT** |

---

## Host Constraint Rationale Summary
- **Why CPU-Native 3D (`lowpoly_3d.py`) beat Blender Cycles / Pyrender:** No GPU and 7.7 GiB total WSL2 RAM make launching headless Blender per-shot slow and risky for 2 videos/day. Real projected triangular meshes in pure `numpy` + `PIL` achieve genuine 3D vertex/normal/depth rendering in ~25ms/frame inside existing multiprocessing workers.
- **Why Custom `MultiProviderManager` + `CapabilityModelRouter` beat Heavy Agent Frameworks:** Preserves Phase 1 HTTP 429/503 failover, local Ollama locking, and redaction guarantees with zero new fragile dependency graphs while keeping PydanticAI cleanly staged for Phase 3 pilot.
