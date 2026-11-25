#!/usr/bin/env python3
"""Run Kyutai Pocket TTS via its official CLI and save a WAV next to the job."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def generate_voiceover(input_path: Path, output_path: Path, voice: str = "alba",
                       language: str = "english") -> int:
    input_path = Path(input_path)
    output_path = Path(output_path)
    if not input_path.is_file():
        print(f"ERROR: Narration file not found: {input_path}", file=sys.stderr)
        return 2
    narration = input_path.read_text(encoding="utf-8").strip()
    if not narration:
        print("ERROR: Narration file is empty.", file=sys.stderr)
        return 2

    cli = shutil.which("pocket-tts")
    if not cli:
        print("ERROR: pocket-tts command not found. Run scripts/install_optional_integrations.sh --tts", file=sys.stderr)
        return 2

    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="curiosity_pocket_tts_") as temp_dir:
            temp_path = Path(temp_dir)
            generated = output_path.resolve()
            command = [
                cli, "generate",
                "--text", narration,
                "--language", language,
                "--output-path", str(generated),
                "--device", "cpu",
            ]

            # Built-in Alba is selected by omitting --voice.
            # Other values must point to an actual conditioning audio file.
            if voice and voice.lower() != "alba":
                voice_path = Path(voice).expanduser()
                if not voice_path.is_file():
                    print(
                        f"ERROR: Custom voice conditioning file not found: {voice_path}",
                        file=sys.stderr,
                    )
                    return 2
                command.extend(["--voice", str(voice_path.resolve())])

            print(f"Generating English voiceover with voice={voice}, preset={language}...")
            subprocess.run(command, cwd=temp_path, check=True)

            if not generated.is_file() or generated.stat().st_size == 0:
                print(f"ERROR: Pocket TTS did not create a valid WAV: {generated}", file=sys.stderr)
                return 1
    except subprocess.CalledProcessError as exc:
        print(f"ERROR: Pocket TTS failed with exit code {exc.returncode}.", file=sys.stderr)
        return exc.returncode or 1

    print(f"Voiceover saved: {output_path}")
    if voice.lower() == "alba":
        attribution = (
            "Voice attribution\n"
            "Voice: Alba MacKenna (alba), from Kyutai's tts-voices collection\n"
            "License: Creative Commons Attribution 4.0 International (CC BY 4.0)\n"
            "Source: https://huggingface.co/kyutai/tts-voices\n"
            "Please include attribution when publishing or monetizing this audio.\n"
        )
        attribution_path = output_path.with_suffix(output_path.suffix + ".attribution.txt")
        attribution_path.write_text(attribution, encoding="utf-8")
        print(f"Voice attribution note saved: {attribution_path}")
    else:
        print("Reminder: verify this voice asset's license and create the required attribution before publishing.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Approved narration text file")
    parser.add_argument("--output", required=True, type=Path, help="Destination WAV file")
    parser.add_argument("--voice", default="alba", help="Pocket TTS voice (default: alba)")
    parser.add_argument("--language", default="english", help="Pocket TTS language/model preset")
    args = parser.parse_args(argv)
    return generate_voiceover(args.input, args.output, args.voice, args.language)


if __name__ == "__main__":
    raise SystemExit(main())
