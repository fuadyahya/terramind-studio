#!/usr/bin/env python3
"""Create timestamped SRT subtitles from a voiceover using faster-whisper (CPU INT8)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def format_srt_time(seconds: float) -> str:
    total_ms = max(0, round(seconds * 1000))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, milliseconds = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{milliseconds:03}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path, help="Input WAV/MP3 audio file")
    parser.add_argument("--output", type=Path, required=True, help="Output SRT file")
    parser.add_argument("--model", default="base.en", help="Whisper model (default: base.en)")
    parser.add_argument("--threads", type=int, default=4, help="CPU threads (default: 4)")
    args = parser.parse_args()

    if not args.audio.is_file():
        print(f"ERROR: Audio file not found: {args.audio}", file=sys.stderr)
        return 2

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        print("ERROR: faster-whisper is not installed. Run scripts/install_optional_integrations.sh --asr", file=sys.stderr)
        return 2

    print(f"Loading {args.model} on CPU (INT8), {args.threads} threads...")
    model = WhisperModel(args.model, device="cpu", compute_type="int8", cpu_threads=args.threads)
    segments, info = model.transcribe(str(args.audio), beam_size=3, vad_filter=True)

    rows: list[str] = []
    for index, segment in enumerate(segments, start=1):
        text = segment.text.strip()
        if not text:
            continue
        rows.extend([
            str(index),
            f"{format_srt_time(segment.start)} --> {format_srt_time(segment.end)}",
            text,
            "",
        ])

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(rows), encoding="utf-8")
    print(f"Detected language: {info.language} (probability {info.language_probability:.2f})")
    print(f"Saved {len(rows) // 4} subtitle segments to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
