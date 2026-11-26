# TerraMind Studio — Open-Source GitHub Agent & Tool Evaluation (`docs/GITHUB_AGENT_RESEARCH.md`)

**Policy:** Research and architectural evaluation ONLY during Phase 1. **Zero external repositories or new packages were installed or vendored in Phase 1.** Integration trials require clean venv compatibility & CPU/7.7 GiB WSL2 RAM benchmarking in Phase 2/3.

## Evaluation Rubric (Host Baseline: i7-8650U, CPU-only, 7.7 GiB WSL2 RAM, Python 3.10.12)

### 1. Multi-Agent Orchestration
- **Candidate:** **PydanticAI** — `https://github.com/pydantic/pydantic-ai`
  - **Activity & License:** Active (2024–2026+), MIT. **Python:** >=3.9 (3.10 OK). **CPU/RAM:** Pure Python asyncio overhead (<50 MB), CPU-friendly. **Conflicts/Risk:** Check `pydantic` v2 version compatibility with existing dependencies. **Complexity:** Low–Medium (modular dependency-injected agents). **Benefit:** Native schema-typed outputs & tool contracts replacing hand-rolled JSON dict prompts.
- **Alternative:** **LangGraph** (`https://github.com/langchain-ai/langgraph`, MIT) — strong graph checkpointing, higher dependency footprint (`langchain-core`).

### 2. Durable Workflows & Checkpoints
- **Candidate:** **DBOS Transact (SQLite backend)** — `https://github.com/dbos-inc/dbos-transact-py`
  - **Activity & License:** Active, MIT. **Python:** >=3.10. **CPU/RAM:** Low (~30–60 MB), runs locally on SQLite without external broker/Postgres (unlike Temporal). **Complexity:** Medium. **Benefit:** Durable step decorators and exactly-once crash recovery on top of SQLite.
  - *Note:* Temporal (`temporalio`) is powerful but too heavyweight (requires Go/Docker server stack) for a 7.7 GiB WSL2 laptop.

### 3. LLM Provider Routing
- **Candidate:** **LiteLLM** — `https://github.com/BerriAI/litellm`
  - **Activity & License:** Very active, MIT. **Python:** >=3.8. **CPU/RAM:** Light client SDK (skip heavy proxy server); watch transitive httpx/openai pins. **Complexity:** Low (can wrap inside `MultiProviderManager`). **Benefit:** Unified adapter interface for Gemini, Groq, OpenAI, Ollama, Anthropic, and DeepSeek with built-in cost/token accounting.

### 4. Local Model Execution
- **Already Active Baseline:** **Ollama (`qwen2.5:3b` / `qwen2.5:1.5b`)** — `https://github.com/ollama/ollama` (MIT, running on `127.0.0.1:11434`).
- **Candidate Add-on:** **llama-cpp-python** (`https://github.com/abetlen/llama-cpp-python`, MIT) for constrained JSON-grammar GBNF decoding on CPU when Ollama JSON repair fails. CPU-only AVX2 wheels match i7-8650U; install isolated check needed before Phase 2.

### 5. Structured Output Validation
- **Candidate:** **Pydantic v2** (`https://github.com/pydantic/pydantic`, MIT) + **Instructor** (`https://github.com/jxnl/instructor`, MIT)
  - **Python:** >=3.9. **CPU/RAM:** Minimal (<20 MB). **Complexity:** Low. **Benefit:** Declarative validation & automatic retry prompts for malformed 3B local model JSON outputs.

### 6. Research Retrieval
- **Candidate:** **pyalex** (`https://github.com/J535D165/pyalex`, MIT) & **habanero** (`https://github.com/sckott/habanero`, MIT, Crossref)
  - **Python:** >=3.9. **CPU/RAM:** Negligible HTTP wrapper. **Benefit:** Cleaner cursor pagination & polite-pool rate handling for OpenAlex/Crossref than raw `urllib` glue.

### 7. Fact-Checking & Source Verification
- **Candidate:** **SciFact / FEVER-style NLI lightweight cross-encoder (ONNX quantized `cross-encoder/nli-deberta-v3-small` via `onnxruntime`)** — Apache 2.0 / MIT.
  - **CPU/RAM:** Quantized ONNX (~180 MB RAM, CPU inference ~80–150 ms per claim-abstract pair — strictly evaluate memory footprint inside 7.7 GiB WSL2). **Benefit:** True semantic entailment/contradiction scoring between claim text and source abstract, replacing naive bag-of-words token overlap in `core/fact_check_integrity.py`.

### 8. Animation & Motion Graphics (70% 2D / 30% Low-Poly 3D)
- **2D Motion Graphics Candidate:** **Manim Community** (`https://github.com/ManimCommunity/manim`, MIT) or **Gizeh + Cairo / Skia-Python** (`https://github.com/kyamagu/skia-python`, BSD). **CPU/RAM:** CPU vector/anti-aliased rendering ~300–700 MB; Manim outputs crisp animated math/diagrams/equations/graphs.
- **Lightweight Low-Poly 3D Candidate (No Heavy GPU Needed):** **PyVista / Trimesh + Pyrender (OSMesa software OpenGL)** (`https://github.com/mikedh/trimesh`, MIT) OR headless **Blender LTS (`--background --python`)** with EEVEE/Workbench low-poly shading. **Warning:** Full Blender Cycles CPU rendering is too slow on i7-8650U for 2 videos/day; Workbench / lightweight OpenGL/numpy projected meshes fit CPU limits far better.

### 9. Video Rendering & Compositing
- **Current Verified Engine:** **FFmpeg 4.4.2 (`libx264`, `aac`)**.
- **Optional Candidate:** **MoviePy 2.x** (`https://github.com/Zulko/moviepy`, MIT) is unnecessary overhead vs TerraMind's already tuned direct FFmpeg filtergraphs (`render.py`), which avoid intermediate uncompressed frame bloat.

### 10. Automated Visual QA
- **Candidate:** **scikit-image (SSIM/PSNR) + OpenCV-headless (`opencv-python-headless`)** (`https://github.com/opencv/opencv-python`, Apache 2.0) + **PaddleOCR / EasyOCR** (verify kinetic typography legibility). **RAM Check:** Keep `opencv-python-headless` (<150 MB RAM) over heavy PyTorch vision models.

### 11. Audio Quality Assessment
- **Already Active Baseline:** **FFmpeg `ebur128` (`-16 LUFS`, `-2 dBTP`)** inside `technical_qa.py`.
- **Candidate Add-on:** **silero-vad (ONNX)** (`https://github.com/snakers4/silero-vad`, MIT, <50 MB RAM) + **faster-whisper `tiny.en` (`int8` CPU)** (`https://github.com/SYSTRAN/faster-whisper`, MIT, ~250 MB RAM) to automatically verify spoken-word ASR alignment against script captions!

### 12. Workflow Observability
- **Candidate:** **OpenTelemetry Python SDK** (`https://github.com/open-telemetry/opentelemetry-python`, Apache 2.0) writing local JSONL spans (zero cloud collector dependency) or **structlog** (`https://github.com/hynek/structlog`, MIT/Apache-2.0) for zero-overhead structured JSON logging in `core/observability.py`.
