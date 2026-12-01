"""Expressive Multi-Engine Narrator TTS for CPU-First WSL2 TerraMind Studio.

Upgrades beyond flat local TTS by supporting three narrator engines selectable
directly from `/flow-studio`:
  1. `edge_tts` (GitHub: rany2/edge-tts) — Expressive Microsoft Neural storytelling
     voices (Andrew, Brian, Christopher, Ardi ID) with rate/pitch control and 0%
     local CPU load. Install: `./.venv/bin/pip install edge-tts`
  2. `kokoro_onnx` (GitHub: thewh1teagle/kokoro-onnx, Apache 2.0) — Top-rated 82M
     offline CPU neural TTS with rich English storytelling intonation (am_adam,
     am_michael, bm_george, af_heart). Install: `./.venv/bin/pip install kokoro-onnx soundfile`
  3. `pocket_tts` (Built-in TerraMind `.venv`) — Offline fallback always available.
"""
from __future__ import annotations

import asyncio
import importlib.util
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

TTS_ENGINES: dict[str, dict[str, Any]] = {
    "edge_tts": {
        "label": "Edge-TTS Neural (Paling Ekspresif · 0% Beban CPU · Gratis)",
        "github": "https://github.com/rany2/edge-tts",
        "install_cmd": "./.venv/bin/pip install edge-tts",
        "voices": [
            {"id": "en-US-AndrewMultilingualNeural", "label": "Andrew (EN · Hangat & Storytelling Viral)"},
            {"id": "en-US-BrianMultilingualNeural", "label": "Brian (EN · Bariton Dokumenter)"},
            {"id": "en-US-ChristopherNeural", "label": "Christopher (EN · Dramatis & Tegas)"},
            {"id": "en-GB-RyanNeural", "label": "Ryan (UK · Narator Sejarah Klasik)"},
            {"id": "id-ID-ArdiNeural", "label": "Ardi (ID · Narator Indonesia Natural)"},
            {"id": "id-ID-GadisNeural", "label": "Gadis (ID · Ekspresif & Jernih)"},
        ],
    },
    "kokoro_onnx": {
        "label": "Kokoro-82M ONNX (Offline 100% CPU · Apache 2.0)",
        "github": "https://github.com/thewh1teagle/kokoro-onnx",
        "install_cmd": "./.venv/bin/pip install kokoro-onnx soundfile",
        "voices": [
            {"id": "am_adam", "label": "am_adam (EN · Bariton Storytelling)"},
            {"id": "am_michael", "label": "am_michael (EN · Tegas & Sinematik)"},
            {"id": "bm_george", "label": "bm_george (UK · Dokumenter Sejarah)"},
            {"id": "af_heart", "label": "af_heart (EN · Hangat & Ekspresif)"},
        ],
    },
    "pocket_tts": {
        "label": "Pocket TTS (Bawaan TerraMind .venv · Offline)",
        "github": "https://github.com/kyutai-labs/pocket-tts",
        "install_cmd": "bash scripts/install_optional_integrations.sh --tts",
        "voices": [
            {"id": "alba", "label": "alba (EN · Default TerraMind)"},
        ],
    },
}



_ONES = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")

_PHONETIC_OVERRIDES: tuple[tuple[str, str], ...] = (
    (r"\bHideyoshi\b", "Hee-day-oh-shee"),
    (r"\bNobunaga\b", "Noh-boo-nah-gah"),
    (r"\bAkechi\b", "Ah-keh-chee"),
    (r"\bMitsuhide\b", "Meet-soo-hee-day"),
    (r"\bHonn[oō]-ji\b", "Hon-noh-jee"),
    (r"\bKyoto\b", "Kee-oh-toh"),
    (r"\bYamazaki\b", "Yah-mah-zah-kee"),
    (r"\bSunomata\b", "Soo-noh-mah-tah"),
    (r"\bOsaka\b", "Oh-sah-kah"),
    (r"\bZheng Yi Sao\b", "Jung Yee Sow"),
    (r"\bArkhipov\b", "Ar-kee-pov"),
    (r"\bTarrare\b", "Tah-rahr"),
    (r"\bMansa Musa\b", "Mahn-sah Moo-sah"),
)


def _two_digit_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    t, o = divmod(n, 10)
    return _TENS[t] if o == 0 else f"{_TENS[t]}-{_ONES[o]}"


def _year_to_spoken(match: re.Match[str]) -> str:
    yr = int(match.group(0))
    hi, lo = divmod(yr, 100)
    if lo == 0:
        return f"{_two_digit_words(hi)} hundred"
    if lo < 10:
        return f"{_two_digit_words(hi)} oh {_ONES[lo]}"
    return f"{_two_digit_words(hi)} {_two_digit_words(lo)}"


def prepare_text_for_tts(text: str) -> str:
    """Normalize years (1582 -> fifteen eighty-two) and foreign names for natural TTS."""
    s = str(text or "").strip()
    s = re.sub(r"\b(1[1-9]\d{2})\b", _year_to_spoken, s)
    for pat, repl in _PHONETIC_OVERRIDES:
        s = re.sub(pat, repl, s, flags=re.IGNORECASE)
    return s


def detect_available_engines() -> dict[str, Any]:
    """Check which TTS engines are installed in the active Python environment."""
    edge_ok = importlib.util.find_spec("edge_tts") is not None
    kokoro_ok = importlib.util.find_spec("kokoro_onnx") is not None
    pocket_ok = bool(shutil.which("pocket-tts"))
    out = {}
    for key, meta in TTS_ENGINES.items():
        installed = edge_ok if key == "edge_tts" else kokoro_ok if key == "kokoro_onnx" else pocket_ok
        out[key] = {**meta, "installed": installed}
    return out


def _probe_duration(path: Path) -> float | None:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        return None
    try:
        return round(float(proc.stdout.strip()), 2)
    except ValueError:
        return None


def _convert_to_wav(src: Path, dst_wav: Path) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-y", "-i", str(src), "-af", "adelay=150|150,apad=pad_dur=0.15", "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(dst_wav)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg konversi WAV gagal: {proc.stderr[-300:]}")


def synthesize_voiceover(
    text: str,
    output_wav: Path,
    *,
    engine: str = "edge_tts",
    voice: str = "en-US-AndrewMultilingualNeural",
    rate: str = "+4%",
    pitch: str = "+0Hz",
) -> dict[str, Any]:
    """Synthesize expressive narration WAV using the selected engine."""
    clean_text = prepare_text_for_tts(text)
    if not clean_text:
        raise ValueError("Teks narasi kosong.")

    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    eng = str(engine or "edge_tts").strip().lower()

    if eng == "edge_tts":
        try:
            import edge_tts
        except ImportError as exc:
            raise RuntimeError(
                "edge-tts belum terpasang. Jalankan di WSL: ./.venv/bin/pip install edge-tts"
            ) from exc

        tmp_mp3 = out.with_suffix(".edge.mp3")

        async def _run_edge() -> None:
            comm = edge_tts.Communicate(clean_text, voice=voice, rate=rate, pitch=pitch)
            await comm.save(str(tmp_mp3))

        asyncio.run(_run_edge())
        _convert_to_wav(tmp_mp3, out)
        tmp_mp3.unlink(missing_ok=True)

    elif eng == "kokoro_onnx":
        try:
            import soundfile as sf
            from kokoro_onnx import Kokoro
        except ImportError as exc:
            raise RuntimeError(
                "kokoro-onnx belum terpasang. Jalankan di WSL: ./.venv/bin/pip install kokoro-onnx soundfile "
                "dan unduh kokoro-v1.0.onnx + voices-v1.0.bin ke models/kokoro/."
            ) from exc

        model_dir = Path("models/kokoro")
        onnx_path = model_dir / "kokoro-v1.0.onnx"
        voices_path = model_dir / "voices-v1.0.bin"
        if not onnx_path.is_file() or not voices_path.is_file():
            raise RuntimeError(
                "File bobot Kokoro belum ada di models/kokoro/ (kokoro-v1.0.onnx & voices-v1.0.bin). "
                "Unduh dari rilis GitHub thewh1teagle/kokoro-onnx atau pilih Edge-TTS Neural."
            )
        kokoro = Kokoro(str(onnx_path), str(voices_path))
        speed = 1.05 if "+" in str(rate) else 1.0
        samples, sample_rate = kokoro.create(clean_text, voice=voice, speed=speed, lang="en-us")
        tmp_raw = out.with_suffix(".kokoro.wav")
        sf.write(str(tmp_raw), samples, sample_rate)
        _convert_to_wav(tmp_raw, out)
        tmp_raw.unlink(missing_ok=True)

    elif eng == "pocket_tts":
        tmp_txt = out.with_suffix(".narration.txt")
        tmp_txt.write_text(clean_text + "\n", encoding="utf-8")
        from integrations.pocket_tts import generate_voiceover
        tmp_raw = out.with_suffix(".pocket.raw.wav")
        rc = generate_voiceover(tmp_txt, tmp_raw, voice or "alba", "english_7m_2026-10")
        tmp_txt.unlink(missing_ok=True)
        if rc != 0 or not tmp_raw.is_file():
            raise RuntimeError(f"Pocket TTS gagal (exit code {rc}).")
        _convert_to_wav(tmp_raw, out)
        tmp_raw.unlink(missing_ok=True)
    else:
        raise ValueError(f"Engine TTS tidak dikenal: {eng}")

    dur = _probe_duration(out)
    return {
        "voiceover_path": str(out),
        "engine": eng,
        "voice": voice,
        "duration_seconds": dur,
        "within_90s_policy": (dur is not None and 60.0 <= dur <= 90.0),
        "within_60_90s_policy": (dur is not None and 60.0 <= dur <= 90.0),
    }
