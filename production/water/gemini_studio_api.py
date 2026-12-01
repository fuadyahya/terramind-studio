"""Multi-Provider LLM & Local TTS Helper for TerraMind 4-Mode Studio.

Supports automatic fallback or explicit provider selection (zero extra pip dependencies):
  1. Google Gemini API (`GEMINI_API_KEY`): gemini-3.8-flash -> gemini-3.5-flash-lite -> gemini-2.5-flash
  2. Groq Free Tier (`GROQ_API_KEY`): OpenAI-compatible, llama-3.3-70b-versatile (ultra-fast)
  3. OpenRouter Free (`OPENROUTER_API_KEY`): OpenAI-compatible, openrouter/free
  4. DeepSeek Deploy (`DEPLOY_API_KEY`): OpenAI-compatible, deepseek-ai/deepseek-v4.1-flash-1017
  5. Local Ollama (`http://127.0.0.1:11434`): 100% local CPU (`qwen2.5:3b`), zero API key & zero internet
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from production.water.omni_flow_studio import export_flow_kit

DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_GROQ_BASE = "https://api.groq.com/openai/v1"
DEFAULT_OPENROUTER_BASE = "https://openrouter.ai/api/v1"
DEFAULT_DEPLOY_BASE = "https://api-cdn.deploy.com/api/v1"
DEFAULT_OLLAMA_BASE = "http://127.0.0.1:11434"


def _get_api_key() -> str:
    return (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()


def _get_base_url() -> str:
    return (os.environ.get("GEMINI_BASE_URL") or DEFAULT_GEMINI_BASE).rstrip("/")


def _get_ollama_base() -> str:
    return (os.environ.get("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_BASE).rstrip("/")


def _probe_ollama() -> tuple[bool, list[str]]:
    """Fast 1.2s check whether local Ollama daemon is listening and which models are pulled."""
    try:
        req = urllib.request.Request(f"{_get_ollama_base()}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = [str(m.get("name") or "") for m in (data.get("models") or []) if m.get("name")]
        return True, models
    except Exception:
        return False, []


def check_studio_connections() -> dict[str, Any]:
    """Return safe presence flags (never raw secrets) for localhost UI status pills."""
    key = _get_api_key()
    groq_ok = bool((os.environ.get("GROQ_API_KEY") or "").strip())
    openrouter_ok = bool((os.environ.get("OPENROUTER_API_KEY") or "").strip())
    deploy_ok = bool((os.environ.get("DEPLOY_API_KEY") or "").strip())
    ollama_ok, ollama_models = _probe_ollama()
    return {
        "gemini_api_connected": bool(key),
        "groq_connected": groq_ok,
        "openrouter_connected": openrouter_ok,
        "deploy_connected": deploy_ok,
        "ollama_ready": ollama_ok,
        "ollama_models": ollama_models[:6],
        "ollama_model": os.environ.get("OLLAMA_MODEL", "qwen2.5:3b"),
        "text_model": os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"),
        "lite_model": os.environ.get("GEMINI_LITE_MODEL", "gemini-3.5-flash-lite"),
        "image_model": os.environ.get("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image"),
        "video_model": os.environ.get("GEMINI_VIDEO_MODEL", "gemini-omni-1.2-flash"),
        "pocket_tts_ready": bool(shutil.which("pocket-tts")),
        "ffmpeg_ready": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
        "google_flow_url": "https://flow.google.com/",
    }


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", str(text or "").strip().lower()).strip("_")
    return (s[:40] or "episode").strip("_")


def _probe_audio_duration(audio_path: Path) -> float | None:
    if not audio_path.is_file():
        return None
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    try:
        return round(float(proc.stdout.strip()), 2)
    except ValueError:
        return None


def _post_gemini_json(model: str, payload: dict[str, Any], *, timeout: int = 90) -> dict[str, Any]:
    key = _get_api_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY belum diatur di file .env Anda.")
    url = f"{_get_base_url()}/models/{model}:generateContent?key={key}"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        body = body.replace(key, "[REDACTED]")
        raise RuntimeError(f"Gemini HTTP {exc.code} ({model}): {body}") from exc
    except Exception as exc:
        msg = str(exc).replace(key, "[REDACTED]")
        raise RuntimeError(f"Gemini error ({model}): {msg}") from exc


def _post_openai_compat_json(
    *,
    provider_name: str,
    base_url: str,
    api_key: str,
    model: str,
    system_instruction: str,
    user_prompt: str,
    timeout: int = 90,
    extra_headers: dict[str, str] | None = None,
) -> str:
    if not api_key:
        raise RuntimeError(f"{provider_name} API key belum diatur di .env.")
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.6,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt},
        ],
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "User-Agent": "TerraMind-Studio/6.2",
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400].replace(api_key, "[REDACTED]")
        raise RuntimeError(f"{provider_name} HTTP {exc.code} ({model}): {body}") from exc
    except Exception as exc:
        msg = str(exc).replace(api_key, "[REDACTED]")
        raise RuntimeError(f"{provider_name} error ({model}): {msg}") from exc

    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"{provider_name} ({model}) tidak mengembalikan choices.")
    content = ((choices[0].get("message") or {}).get("content") or "").strip()
    if not content:
        raise RuntimeError(f"{provider_name} ({model}) mengembalikan teks kosong.")
    return content


def _post_ollama_json(
    *,
    system_instruction: str,
    user_prompt: str,
    timeout: int = 600,
) -> tuple[str, str]:
    ok, installed = _probe_ollama()
    if not ok:
        raise RuntimeError("Ollama lokal tidak aktif di http://127.0.0.1:11434 (jalankan `ollama serve`).")
    model = (os.environ.get("OLLAMA_MODEL") or "qwen2.5:3b").strip()
    if installed and model not in installed:
        # Pick matching prefix or first installed model if default isn't pulled yet
        prefix = model.split(":")[0]
        matched = [m for m in installed if m.startswith(prefix)]
        model = matched[0] if matched else installed[0]
    url = f"{_get_ollama_base()}/api/chat"
    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {
            "temperature": 0.55,
            "num_ctx": 8192,
            "num_predict": 2560,
        },
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"Ollama HTTP {exc.code} ({model}): {body}") from exc
    except Exception as exc:
        raise RuntimeError(f"Ollama error ({model}): {exc}") from exc

    content = ((data.get("message") or {}).get("content") or "").strip()
    if not content:
        raise RuntimeError(f"Ollama ({model}) mengembalikan respons kosong.")
    return content, f"ollama/{model}"


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(raw_text or "").strip(), flags=re.IGNORECASE).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def _generate_json_with_fallback(
    system_instruction: str,
    user_prompt: str,
    *,
    provider: str = "auto",
) -> tuple[dict[str, Any], str]:
    """Run requested LLM provider or cascade automatically: Gemini -> Groq -> OpenRouter -> Deploy -> Ollama."""
    choice = (provider or os.environ.get("TERRAMIND_FLOW_LLM") or "auto").strip().lower()
    errors: list[str] = []

    def try_gemini() -> tuple[dict[str, Any], str]:
        payload = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.6, "responseMimeType": "application/json"},
        }
        models: list[str] = []
        for m in [
            os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"),
            os.environ.get("GEMINI_LITE_MODEL", "gemini-3.5-flash-lite"),
            "gemini-2.5-flash",
        ]:
            m = (m or "").strip()
            if m and m not in models:
                models.append(m)
        last_err = None
        for m in models:
            try:
                raw_resp = _post_gemini_json(m, payload)
                candidates = raw_resp.get("candidates") or []
                parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
                text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")).strip()
                if not text:
                    raise RuntimeError(f"Gemini ({m}) mengembalikan teks kosong.")
                return _extract_json_object(text), f"gemini/{m}"
            except Exception as exc:
                last_err = str(exc)
        raise RuntimeError(last_err or "Semua model Gemini gagal.")

    def try_groq() -> tuple[dict[str, Any], str]:
        key = (os.environ.get("GROQ_API_KEY") or "").strip()
        model = (os.environ.get("GROQ_MODEL") or "llama-3.3-70b-versatile").strip()
        base = (os.environ.get("GROQ_BASE_URL") or DEFAULT_GROQ_BASE).strip()
        text = _post_openai_compat_json(
            provider_name="Groq",
            base_url=base,
            api_key=key,
            model=model,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
        )
        return _extract_json_object(text), f"groq/{model}"

    def try_openrouter() -> tuple[dict[str, Any], str]:
        key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
        model = (os.environ.get("OPENROUTER_MODEL") or "openrouter/free").strip()
        base = (os.environ.get("OPENROUTER_BASE_URL") or DEFAULT_OPENROUTER_BASE).strip()
        text = _post_openai_compat_json(
            provider_name="OpenRouter",
            base_url=base,
            api_key=key,
            model=model,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            extra_headers={"HTTP-Referer": "http://127.0.0.1:8080", "X-Title": "TerraMind Studio"},
        )
        return _extract_json_object(text), f"openrouter/{model}"

    def try_deploy() -> tuple[dict[str, Any], str]:
        key = (os.environ.get("DEPLOY_API_KEY") or "").strip()
        model = (os.environ.get("DEPLOY_MODEL") or "deepseek-ai/deepseek-v4.1-flash-1017").strip()
        base = (os.environ.get("DEPLOY_BASE_URL") or DEFAULT_DEPLOY_BASE).strip()
        text = _post_openai_compat_json(
            provider_name="Deploy",
            base_url=base,
            api_key=key,
            model=model,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
        )
        return _extract_json_object(text), f"deploy/{model}"

    def try_ollama() -> tuple[dict[str, Any], str]:
        text, label = _post_ollama_json(
            system_instruction=system_instruction,
            user_prompt=user_prompt,
        )
        return _extract_json_object(text), label

    dispatch = {
        "gemini": try_gemini,
        "groq": try_groq,
        "openrouter": try_openrouter,
        "deploy": try_deploy,
        "ollama": try_ollama,
    }

    if choice in dispatch:
        return dispatch[choice]()

    # Auto cascade: try every configured/active provider in order
    plan: list[tuple[str, Any]] = []
    if _get_api_key():
        plan.append(("gemini", try_gemini))
    if (os.environ.get("GROQ_API_KEY") or "").strip():
        plan.append(("groq", try_groq))
    if (os.environ.get("OPENROUTER_API_KEY") or "").strip():
        plan.append(("openrouter", try_openrouter))
    if (os.environ.get("DEPLOY_API_KEY") or "").strip():
        plan.append(("deploy", try_deploy))
    # Always check local Ollama as final zero-API-key fallback
    ollama_ok, _ = _probe_ollama()
    if ollama_ok:
        plan.append(("ollama", try_ollama))

    if not plan:
        raise RuntimeError(
            "Belum ada provider LLM yang aktif. Isi GEMINI_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY "
            "di .env, atau jalankan Ollama lokal (`ollama serve` + `ollama pull qwen2.5:3b`)."
        )

    for name, fn in plan:
        try:
            return fn()
        except Exception as exc:
            errors.append(f"[{name}] {exc}")

    hint = ""
    if not ollama_ok:
        hint = " | Tips: aktifkan Ollama lokal (`ollama serve`) atau tambah `GROQ_API_KEY` gratis di `.env` sebagai cadangan instan."
    raise RuntimeError("Semua provider gagal: " + " || ".join(errors) + hint)


def generate_episode_via_gemini(
    jobs_root: Path,
    topic: str,
    *,
    pillar: str = "history",
    language: str = "English",
    style_preset: str = "viral_history_25d",
    provider: str = "auto",
) -> dict[str, Any]:
    """Create a complete 70-80s 14-16 scene viral episode + Flow Kit using multi-provider fallback."""
    clean_topic = str(topic or "").strip()
    if not clean_topic:
        raise ValueError("Topik tidak boleh kosong.")

    system_instruction = (
        "You are an elite viral short-form documentary director creating 70-78 second vertical 9:16 "
        "animated history/science shorts (strictly under 90 seconds, 170-195 spoken words total). "
        "Structure: (1) Instant physical action hook in seconds 0-5, (2) Rapid escalation with visual "
        "transformations, (3) Shocking twist or betrayal, (4) High-stakes reversal, (5) Memorable "
        "factual payoff with a striking real number. Every historical/scientific fact MUST be accurate. "
        "Return ONLY valid JSON matching the exact schema requested."
    )

    MIN_SCENES = 12
    MIN_WORDS = 150
    MAX_WORDS = 225
    MIN_DURATION_S = 60.0
    MAX_DURATION_S = 90.0

    user_prompt = f"""Create a complete viral animated short episode in {language} for topic: "{clean_topic}" (pillar: {pillar}).

STRICT LENGTH CONTRACT (HARD REQUIREMENT — WILL BE REJECTED IF VIOLATED):
- Final video duration MUST be between 65 and 82 seconds (STRICTLY >= 60s and <= 90s).
- You MUST output 14 to 16 distinct scene objects inside "scenes" (numbered 1 through 14..16).
- Total spoken words across ALL narration_segment fields MUST be 170 to 200 words (11 to 15 words per scene).
- Follow this 5-act pacing:
  * Scenes 1-2: Instant physical hook (seconds 0-9)
  * Scenes 3-6: Escalation & setup (seconds 10-29)
  * Scenes 7-10: Shocking twist / turning point (seconds 30-50)
  * Scenes 11-13: High-stakes climax (seconds 51-65)
  * Scenes 14-15: Real-number payoff & punchy closing line (seconds 66-78)

Return a single valid JSON object with keys:
- "title": catchy short title
- "topic": "{clean_topic}"
- "pillar": "{pillar}"
- "mascot_bible": {{
    "character_policy": "recurring_guide",
    "character": "detailed visual description of main protagonist (exaggerated editorial 2D cartoon silhouette, thick black ink outlines, specific costume colors)",
    "secondary_characters": ["brief visual description of antagonist or key figure"]
  }}
- "scenes": array of 14 to 16 scene objects (each 4.0 to 5.5 seconds). Each scene MUST have:
  - "scene_number": int (1..15)
  - "duration_seconds": float (4.0..5.5)
  - "narration_segment": punchy spoken sentence(s) in {language} (11-15 words per scene)
  - "visual_description": concrete 2.5D scene description (2D cel-shaded characters in stylized 3D environment with volumetric lighting)
  - "character_action": expressive physical gesture/emotion
  - "camera": dynamic 3D camera move (snap zoom-in, 3D orbital sweep, low-angle dolly-in, bird's-eye crane, corridor dolly-out)
  - "motion": concrete motion event
  - "transition": one of "whip_pan", "zoom_through", "wipe_left", "cut", "dip_to_dark", "dissolve"
  - "sound_effect": crisp foley + orchestral cue
"""

    ep_data = None
    used_model = ""
    scenes = []
    full_narration = ""
    word_count = 0
    current_prompt = user_prompt

    # Up to 3 attempts so small local models (e.g. Ollama qwen2.5:3b) cannot slip through with 5-second scripts
    for attempt in range(1, 4):
        ep_data, used_model = _generate_json_with_fallback(
            system_instruction,
            current_prompt,
            provider=provider,
        )
        raw_scenes = ep_data.get("scenes") if isinstance(ep_data.get("scenes"), list) else []
        scenes = [s for s in raw_scenes if isinstance(s, dict) and str(s.get("narration_segment") or "").strip()]
        full_narration = " ".join(str(s.get("narration_segment") or "").strip() for s in scenes).strip()
        word_count = len(full_narration.split())

        if len(scenes) >= MIN_SCENES and MIN_WORDS <= word_count <= MAX_WORDS:
            break

        if attempt < 3:
            if word_count < MIN_WORDS or len(scenes) < MIN_SCENES:
                current_prompt = (
                    user_prompt
                    + f"\n\nCORRECTION (Attempt {attempt + 1}): Your previous output only had {len(scenes)} scenes "
                    f"and {word_count} words (too short — under 60 seconds!). DO NOT summarize. "
                    f"Write ALL 15 scenes (scene_number 1 to 15) with 12-15 spoken words in EVERY scene so total words = 180-195 words."
                )
            else:
                current_prompt = (
                    user_prompt
                    + f"\n\nCORRECTION (Attempt {attempt + 1}): Your previous output had {word_count} words "
                    f"(too long — risks exceeding 90 seconds!). Trim it to 14 scenes totaling 175-195 words."
                )

    if len(scenes) < 10 or word_count < 130:
        raise RuntimeError(
            f"Skrip dari {used_model} ditolak oleh pagar durasi 60–90 detik: hanya {len(scenes)} adegan / {word_count} kata "
            f"(estimasi ~{round(word_count / 2.5, 1)} detik, minimal 150 kata / 60 detik). "
            f"Tips: coba ulangi atau pilih Groq Gratis / Gemini API untuk skrip 15 adegan yang lebih konsisten."
        )

    for idx, sc in enumerate(scenes, start=1):
        sc["scene_number"] = idx
        sc["duration_seconds"] = round(max(3.5, min(6.5, float(sc.get("duration_seconds") or 4.8))), 2)

    total_dur = round(sum(s["duration_seconds"] for s in scenes), 2)
    # Normalize scene duration hints into [65.0, 82.0]s so flow_kit plan always stays strictly within 60-90s
    if total_dur < MIN_DURATION_S or total_dur > (MAX_DURATION_S - 4.0):
        target_total = max(66.0, min(82.0, round(word_count / 2.45, 1)))
        scale = target_total / max(1.0, total_dur)
        for sc in scenes:
            sc["duration_seconds"] = round(max(3.0, min(6.5, sc["duration_seconds"] * scale)), 2)
        total_dur = round(sum(s["duration_seconds"] for s in scenes), 2)

    from datetime import datetime, timezone
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    job_id = f"{stamp}_{_slugify(clean_topic)}"
    jdir = Path(jobs_root) / job_id
    jdir.mkdir(parents=True, exist_ok=True)
    (jdir / "flow_kit" / "clips").mkdir(parents=True, exist_ok=True)
    (jdir / "flow_kit" / "references").mkdir(parents=True, exist_ok=True)

    episode = {
        "episode_id": job_id,
        "title": str(ep_data.get("title") or clean_topic),
        "topic": clean_topic,
        "pillar": pillar,
        "language": language,
        "generated_by_model": used_model,
        "target_duration_seconds": total_dur,
        "word_count": len(full_narration.split()),
        "mascot_bible": ep_data.get("mascot_bible") or {},
        "narration": full_narration,
        "scenes": scenes,
    }
    (jdir / "episode.json").write_text(json.dumps(episode, indent=2, ensure_ascii=False), encoding="utf-8")
    (jdir / "narration_full.txt").write_text(full_narration + "\n", encoding="utf-8")
    kit = export_flow_kit(jdir, episode, style_preset=style_preset)

    return {
        "job_id": job_id,
        "job_dir": str(jdir),
        "model_used": used_model,
        "scene_count": len(scenes),
        "word_count": episode["word_count"],
        "target_duration_seconds": total_dur,
        "flow_kit": kit,
    }


def generate_voiceover_for_job(job_dir: Path, *, voice: str = "alba") -> dict[str, Any]:
    """Run local Pocket TTS on `narration_full.txt` to produce `voiceover.wav`."""
    jdir = Path(job_dir)
    txt_path = jdir / "narration_full.txt"
    if not txt_path.is_file():
        ep_path = jdir / "episode.json"
        if not ep_path.is_file():
            raise FileNotFoundError("episode.json atau narration_full.txt tidak ditemukan.")
        ep = json.loads(ep_path.read_text(encoding="utf-8"))
        narr = str(ep.get("narration") or "").strip()
        if not narr:
            narr = " ".join(str(s.get("narration_segment") or "").strip() for s in (ep.get("scenes") or []))
        txt_path.write_text(narr.strip() + "\n", encoding="utf-8")

    out_wav = jdir / "voiceover.wav"
    from integrations.pocket_tts import generate_voiceover
    rc = generate_voiceover(txt_path, out_wav, voice, "english_7m_2026-10")
    if rc != 0 or not out_wav.is_file():
        raise RuntimeError(f"Pocket TTS gagal dengan kode keluar {rc}. Pastikan pocket-tts terpasang di .venv.")

    dur = _probe_audio_duration(out_wav)
    return {
        "voiceover_path": str(out_wav),
        "duration_seconds": dur,
        "within_90s_policy": (dur is not None and 60.0 <= dur <= 90.0),
        "within_60_90s_policy": (dur is not None and 60.0 <= dur <= 90.0),
    }


def generate_reference_image_via_gemini(prompt: str, output_path: Path) -> dict[str, Any]:
    """Generate a Character Bible reference PNG directly via Gemini Image API."""
    model = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image")
    payload = {
        "contents": [{"role": "user", "parts": [{"text": str(prompt)}]}],
        "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
    }
    resp = _post_gemini_json(model, payload, timeout=120)
    candidates = resp.get("candidates") or []
    for cand in candidates:
        parts = ((cand.get("content") or {}).get("parts") or [])
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict) and inline.get("data"):
                raw_bytes = base64.b64decode(inline["data"])
                out = Path(output_path)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(raw_bytes)
                return {"path": str(out), "bytes": len(raw_bytes), "model_used": model}
    raise RuntimeError(
        f"Model {model} tidak mengembalikan data gambar. Cek kuota/model GEMINI_IMAGE_MODEL di .env "
        "atau gunakan tombol 'Copy Prompt & Buka Gemini' secara manual."
    )
