"""Word-level viral short-form ASS subtitle engine for TerraMind Studio.

Generates high-retention 9:16 burned-in subtitles matching viral animated history
shorts:
  - 2 to 4 words per visual block (never dense multi-line paragraphs)
  - Bold sans-serif typography with crisp black outline & subtle drop shadow
  - Active-word yellow highlight (#FFD84D) over clean white text (#FFFFFF)
  - Safe bottom margin (~18% from bottom edge on 1080x1920 / 720x1280) so text
    never collides with YouTube Shorts, TikTok, or Reels UI overlays

Supports two timing sources:
  1. `faster-whisper` word-level timestamps (preferred when installed in WSL)
  2. Deterministic proportional word-timing alignment from `episode.json` scene
     narration + measured audio durations (zero extra dependencies fallback)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class WordTiming:
    word: str
    start: float
    end: float


@dataclass
class CaptionStyle:
    font_name: str = "DejaVu Sans"
    font_size: int = 68
    primary_ass: str = "&H00FFFFFF"       # White (BGR in ASS: &HAABBGGRR)
    highlight_ass: str = "&H004DD8FF"     # Warm viral gold/yellow (#FFD84D -> 4DD8FF)
    outline_ass: str = "&H00000000"       # Solid black outline
    shadow_ass: str = "&H80000000"        # 50% black drop shadow
    outline_width: float = 5.0
    shadow_depth: float = 2.5
    play_res_x: int = 1080
    play_res_y: int = 1920
    bottom_safe_ratio: float = 0.18       # 18% above bottom edge
    max_words_per_chunk: int = 3
    max_chars_per_chunk: int = 24

    @property
    def margin_v(self) -> int:
        return max(80, int(round(self.play_res_y * self.bottom_safe_ratio)))


def format_ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp `H:MM:SS.cc` (centiseconds)."""
    s = max(0.0, float(seconds))
    total_cs = int(round(s * 100))
    hours, rem = divmod(total_cs, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return (
        str(text or "")
        .replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
        .replace("\n", " ")
        .strip()
    )


def extract_word_timings_whisper(
    audio_path: Path,
    *,
    model_name: str = "base.en",
    cpu_threads: int = 4,
) -> list[WordTiming]:
    """Extract word-level timestamps using `faster-whisper` on CPU INT8."""
    from faster_whisper import WhisperModel  # optional dependency

    model = WhisperModel(
        model_name,
        device="cpu",
        compute_type="int8",
        cpu_threads=max(1, int(cpu_threads)),
    )
    segments, _info = model.transcribe(
        str(audio_path),
        beam_size=3,
        vad_filter=True,
        word_timestamps=True,
    )
    timings: list[WordTiming] = []
    for seg in segments:
        words = getattr(seg, "words", None) or []
        if words:
            for w in words:
                token = str(getattr(w, "word", "") or "").strip()
                if not token:
                    continue
                start = float(getattr(w, "start", seg.start))
                end = max(start + 0.05, float(getattr(w, "end", seg.end)))
                timings.append(WordTiming(word=token, start=start, end=end))
        else:
            timings.extend(
                align_words_proportionally(
                    str(seg.text or "").strip(),
                    float(seg.start),
                    float(seg.end),
                )
            )
    return timings


def align_words_proportionally(
    text: str,
    start_sec: float,
    end_sec: float,
) -> list[WordTiming]:
    """Deterministically align words across `[start_sec, end_sec]` by character weight."""
    tokens = [t for t in re.split(r"\s+", str(text or "").strip()) if t]
    if not tokens:
        return []
    span = max(0.20, float(end_sec) - float(start_sec))
    weights = [max(2.0, float(len(re.sub(r"[^\w]", "", t)) + 1.5)) for t in tokens]
    total_w = sum(weights)
    cursor = float(start_sec)
    out: list[WordTiming] = []
    for tok, w in zip(tokens, weights):
        dur = span * (w / total_w)
        out.append(WordTiming(word=tok, start=cursor, end=cursor + dur))
        cursor += dur
    if out:
        out[-1].end = float(end_sec)
    return out


def align_episode_words(
    scenes: list[dict[str, Any]],
    scene_durations: list[float] | None = None,
) -> list[WordTiming]:
    """Build full-episode word timings directly from `episode.json` scenes."""
    cursor = 0.0
    timings: list[WordTiming] = []
    for idx, scene in enumerate(scenes):
        if scene_durations and idx < len(scene_durations):
            dur = max(0.5, float(scene_durations[idx]))
        else:
            dur = max(0.5, float(scene.get("duration_seconds") or scene.get("duration") or 4.0))
        text = str(
            scene.get("narration_segment")
            or scene.get("narration")
            or scene.get("spoken_text")
            or ""
        ).strip()
        if text:
            timings.extend(align_words_proportionally(text, cursor, cursor + dur))
        cursor += dur
    return timings


def chunk_word_timings(
    words: list[WordTiming],
    *,
    max_words: int = 3,
    max_chars: int = 24,
) -> list[list[WordTiming]]:
    """Group words into punchy 2-4 word visual chunks respecting punctuation pauses."""
    chunks: list[list[WordTiming]] = []
    buf: list[WordTiming] = []
    for wt in words:
        candidate_len = sum(len(x.word) for x in buf) + len(buf) + len(wt.word)
        if buf and (len(buf) >= max_words or candidate_len > max_chars):
            chunks.append(buf)
            buf = []
        buf.append(wt)
        if re.search(r"[.!?]$", wt.word):
            chunks.append(buf)
            buf = []
    if buf:
        chunks.append(buf)
    return chunks


def build_ass_content(
    words: list[WordTiming],
    *,
    style: CaptionStyle | None = None,
    title: str = "TerraMind Viral Captions",
) -> str:
    """Render styled ASS subtitle script with per-word active yellow highlight."""
    st = style or CaptionStyle()
    header = "\n".join([
        "[Script Info]",
        f"Title: {title}",
        "ScriptType: v4.00+",
        f"PlayResX: {st.play_res_x}",
        f"PlayResY: {st.play_res_y}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Viral,{st.font_name},{st.font_size},{st.primary_ass},{st.highlight_ass},"
        f"{st.outline_ass},{st.shadow_ass},-1,0,0,0,100,100,0,0,1,{st.outline_width:.1f},"
        f"{st.shadow_depth:.1f},2,64,64,{st.margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])

    chunks = chunk_word_timings(
        words,
        max_words=st.max_words_per_chunk,
        max_chars=st.max_chars_per_chunk,
    )
    events: list[str] = []
    for chunk in chunks:
        for active_idx, active_word in enumerate(chunk):
            start_str = format_ass_time(active_word.start)
            end_str = format_ass_time(active_word.end)
            rendered_tokens: list[str] = []
            for j, wt in enumerate(chunk):
                escaped = _escape_ass_text(wt.word)
                if j == active_idx:
                    rendered_tokens.append(f"{{\\c{st.highlight_ass}}}{escaped}{{\\c{st.primary_ass}}}")
                else:
                    rendered_tokens.append(escaped)
            line_text = " ".join(rendered_tokens)
            events.append(f"Dialogue: 0,{start_str},{end_str},Viral,,0,0,0,,{line_text}")

    return header + "\n" + "\n".join(events) + "\n"


def generate_viral_ass(
    output_ass: Path,
    *,
    audio_path: Path | None = None,
    scenes: list[dict[str, Any]] | None = None,
    scene_durations: list[float] | None = None,
    prefer_whisper: bool = True,
    whisper_model: str = "base.en",
    style: CaptionStyle | None = None,
) -> dict[str, Any]:
    """Generate an ASS subtitle file using Whisper if available, else episode alignment."""
    words: list[WordTiming] = []
    source = "none"
    whisper_error = None

    if prefer_whisper and audio_path is not None and Path(audio_path).is_file():
        try:
            words = extract_word_timings_whisper(Path(audio_path), model_name=whisper_model)
            if words:
                source = f"faster_whisper:{whisper_model}"
        except Exception as exc:
            whisper_error = str(exc)

    if not words and scenes:
        words = align_episode_words(scenes, scene_durations=scene_durations)
        source = "episode_proportional_alignment"

    ass_text = build_ass_content(words, style=style)
    out = Path(output_ass)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(ass_text, encoding="utf-8")
    return {
        "ass_path": str(out),
        "word_count": len(words),
        "source": source,
        "whisper_fallback_reason": whisper_error,
    }
