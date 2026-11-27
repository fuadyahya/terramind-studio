#!/usr/bin/env python3
"""
TerraMind Audio Production Engine — Phase B
============================================
Production-ready English narration engine built on Kyutai Pocket TTS (CPU-only).

Responsibilities:
- Text preprocessing (cleaning, number expansion, punctuation normalisation)
- WAV generation via Pocket TTS CLI (subprocess, same pattern as pocket_tts.py)
- Audio loudness normalisation via FFmpeg loudnorm filter
- MP3 conversion via FFmpeg
- Automated quality checks (duration, silence, clipping, sample-rate)
- Full pipeline orchestration with timing metadata
- Voice comparison sampling (3 English voices)
- CC BY 4.0 attribution file generation for voice 'alba'

Architecture constraints:
- CPU-only: no CUDA, no GPU dependencies
- Pocket TTS v4+ CLI: `pocket-tts generate --text TEXT --voice VOICE --language LANG`
- FFmpeg available at /usr/bin/ffmpeg
- Python 3.10 compatible
- Never hardcodes credentials or API keys
"""

from __future__ import annotations

import json
import logging
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from core.storytelling import expand_spoken_text

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_VOICE = "alba"
DEFAULT_LANGUAGE = "english"
NATIVE_SAMPLE_RATE = 24000  # Pocket TTS native output rate (Hz)
TARGET_LUFS = -16.0         # EBU R128 loudness target for online platforms
TRUE_PEAK_DBFS = -1.5       # Normalization target with 0.5 dB safety margin
MIN_DURATION_S = 5.0        # Minimum acceptable narration duration
MAX_DURATION_S = 89.99      # Strict under-90s maximum acceptable narration duration

# CC BY 4.0 voice attribution map — keep updated when new voices are used
VOICE_ATTRIBUTIONS: dict[str, str] = {
    "alba": (
        "Voice attribution\n"
        "Voice: Alba MacKenna (alba), from Kyutai's tts-voices collection\n"
        "License: Creative Commons Attribution 4.0 International (CC BY 4.0)\n"
        "Source: https://huggingface.co/kyutai/tts-voices\n"
        "Required action: Include this attribution when publishing or monetising this audio.\n"
    ),
    "anna": (
        "Voice attribution\n"
        "Voice: Anna (anna), from Kyutai's tts-voices collection\n"
        "License: Creative Commons Attribution 4.0 International (CC BY 4.0)\n"
        "Source: https://huggingface.co/kyutai/tts-voices\n"
        "Required action: Include this attribution when publishing or monetising this audio.\n"
    ),
    "paul": (
        "Voice attribution\n"
        "Voice: Paul (paul), from Kyutai's tts-voices collection\n"
        "License: Creative Commons Attribution 4.0 International (CC BY 4.0)\n"
        "Source: https://huggingface.co/kyutai/tts-voices\n"
        "Required action: Include this attribution when publishing or monetising this audio.\n"
    ),
}

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class GenerationMetrics:
    voice: str = ""
    language: str = DEFAULT_LANGUAGE
    audio_duration_s: float = 0.0
    generation_time_s: float = 0.0
    real_time_factor: float = 0.0   # audio_duration / generation_time (>1 = faster than realtime)
    wav_path: str = ""
    sample_rate: int = NATIVE_SAMPLE_RATE
    channels: int = 1
    bit_depth: int = 16
    success: bool = False
    error: str = ""

@dataclass
class QualityReport:
    wav_path: str = ""
    file_exists: bool = False
    file_size_bytes: int = 0
    duration_s: float = 0.0
    sample_rate: int = 0
    channels: int = 0
    peak_dbfs: float = 0.0
    lufs: float = 0.0
    true_peak_dbfs: float = 0.0
    has_clipping: bool = False
    has_long_silence: bool = False
    silence_segments: list = field(default_factory=list)
    duration_in_range: bool = False
    passed: bool = False
    issues: list[str] = field(default_factory=list)
    checked_at: str = ""

# ---------------------------------------------------------------------------
# Text preprocessing
# ---------------------------------------------------------------------------

class TextPreprocessor:
    """Clean and normalise narration text before TTS synthesis."""

    # Simple ordinal map
    _ORDINALS = {
        "1st": "first", "2nd": "second", "3rd": "third", "4th": "fourth",
        "5th": "fifth", "6th": "sixth", "7th": "seventh", "8th": "eighth",
        "9th": "ninth", "10th": "tenth",
    }

    # Common abbreviation expansions
    _ABBREVIATIONS = {
        r"\bDr\.": "Doctor",
        r"\bMr\.": "Mister",
        r"\bMrs\.": "Missus",
        r"\bMs\.": "Miss",
        r"\bProf\.": "Professor",
        r"\betc\.": "and so on",
        r"\bvs\.": "versus",
        r"\be\.g\.": "for example",
        r"\bi\.e\.": "that is",
        r"\bapprox\.": "approximately",
        r"\bca\.": "approximately",
    }

    def preprocess(
        self,
        text: str,
        *,
        pronunciation_notes: Optional[list[str]] = None,
        pronunciation_map: Optional[dict[str, str]] = None,
        use_pronunciation_dictionary: bool = False,
    ) -> str:
        """Return cleaned, TTS-ready version of *text*."""
        if not text:
            return ""
        if use_pronunciation_dictionary:
            from core.voice_audio_engine import apply_pronunciation_dictionary
            text = apply_pronunciation_dictionary(text)

        # 1. Normalise Unicode whitespace
        text = re.sub(r"[\u00a0\u2009\u202f\u3000]+", " ", text)

        # 2. Collapse multiple blank lines / spaces
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)

        # 3. Expand common abbreviations
        for pattern, replacement in self._ABBREVIATIONS.items():
            text = re.sub(pattern, replacement, text)

        # 4. Expand ordinals (1st → first etc.)
        for abbr, word in self._ORDINALS.items():
            text = re.sub(rf"\b{re.escape(abbr)}\b", word, text, flags=re.IGNORECASE)

        # 5. Convert common symbols to words (preserve meaning)
        text = re.sub(r"(\d)\s*%", r"\1 percent", text)
        text = re.sub(r"&", " and ", text)

        # 6. Remove markdown-style formatting characters
        text = re.sub(r"[*_~`#>|]", " ", text)

        # 7. Remove URLs (they cannot be spoken meaningfully)
        text = re.sub(r"https?://\S+", "", text)

        # 8. Expand scientific units, formulas, dashes, and pronunciation hints
        text = expand_spoken_text(
            text,
            pronunciation_notes=pronunciation_notes,
            pronunciation_map=pronunciation_map,
        )

        # 9. Strip leading/trailing whitespace and ensure sentence-ending punctuation
        text = text.strip()
        if text and text[-1] not in ".!?":
            text += "."

        return text

    def chunk_text(self, text: str, max_chars: int = 400) -> list[str]:
        """
        Split *text* into sentence-level chunks no longer than *max_chars*.
        Pocket TTS CLI handles long text natively, but chunking enables
        progress reporting for very long scripts (>2000 chars).
        """
        # Split on sentence boundaries while keeping the delimiter
        sentences = re.split(r"(?<=[.!?])\s+", text.strip())
        chunks: list[str] = []
        current = ""
        for sentence in sentences:
            if len(current) + len(sentence) + 1 <= max_chars:
                current = (current + " " + sentence).strip()
            else:
                if current:
                    chunks.append(current)
                current = sentence
        if current:
            chunks.append(current)
        return chunks or [text]


# ---------------------------------------------------------------------------
# Audio Engine
# ---------------------------------------------------------------------------

class AudioEngine:
    """
    Production audio engine for TerraMind narration.

    Usage::

        engine = AudioEngine()
        result = engine.run_full_pipeline(
            narration_text="...",
            output_dir=Path("production/episodes/TM001/audio"),
            episode_id="TM001",
            voice="alba",
        )
    """

    def __init__(
        self,
        voice: str = DEFAULT_VOICE,
        language: str = DEFAULT_LANGUAGE,
        ffmpeg_path: str = "ffmpeg",
        ffprobe_path: str = "ffprobe",
        device: str = "cpu",
        quantize: bool = False,
        temperature: float = 0.7,
        speech_rate: float = 1.0,
        target_lufs: float = TARGET_LUFS,
        true_peak_dbfs: float = TRUE_PEAK_DBFS,
        eos_threshold: Optional[float] = None,
        frames_after_eos: Optional[int] = None,
        sampler_decode_steps: Optional[int] = None,
    ) -> None:
        self.voice = voice
        self.language = language
        self.ffmpeg_path = ffmpeg_path
        self.ffprobe_path = ffprobe_path
        self.device = device
        self.quantize = bool(quantize)
        self.temperature = float(temperature)
        if not math.isfinite(self.temperature) or self.temperature < 0:
            raise ValueError("temperature must be a finite, non-negative number")
        self.speech_rate = float(speech_rate)
        if not math.isfinite(self.speech_rate) or not 0.5 <= self.speech_rate <= 2.0:
            raise ValueError("speech_rate must be between 0.5 and 2.0")
        self.target_lufs = float(target_lufs)
        self.true_peak_dbfs = float(true_peak_dbfs)
        self.eos_threshold = float(eos_threshold) if eos_threshold is not None else None
        self.frames_after_eos = int(frames_after_eos) if frames_after_eos is not None else None
        self.sampler_decode_steps = int(sampler_decode_steps) if sampler_decode_steps is not None else None
        self.preprocessor = TextPreprocessor()
        _sibling_cli = Path(sys.executable).parent / "pocket-tts"
        self._pocket_tts_cli = shutil.which("pocket-tts") or (str(_sibling_cli) if _sibling_cli.is_file() else None)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def preprocess_text(
        self,
        text: str,
        *,
        pronunciation_notes: Optional[list[str]] = None,
        pronunciation_map: Optional[dict[str, str]] = None,
    ) -> str:
        """Return cleaned, TTS-ready version of narration *text*."""
        return self.preprocessor.preprocess(
            text,
            pronunciation_notes=pronunciation_notes,
            pronunciation_map=pronunciation_map,
        )

    def generate_wav(
        self,
        text: str,
        output_path: Path,
        voice: Optional[str] = None,
        language: Optional[str] = None,
        quantize: Optional[bool] = None,
        temperature: Optional[float] = None,
        eos_threshold: Optional[float] = None,
        frames_after_eos: Optional[int] = None,
        sampler_decode_steps: Optional[int] = None,
    ) -> GenerationMetrics:
        """
        Generate a WAV file from *text* using Pocket TTS CLI.

        Only passes CLI flags genuinely supported by `pocket-tts generate`:
        `--text`, `--language`, `--device`, `--temperature`, optional
        `--eos-threshold`, `--frames-after-eos`, `--sampler-decode-steps`,
        `--voice`, `--quantize`, and `--output-path`.
        """
        voice = voice or self.voice
        language = language or self.language
        quantize = self.quantize if quantize is None else bool(quantize)
        temperature = self.temperature if temperature is None else float(temperature)
        if not math.isfinite(temperature) or temperature < 0:
            raise ValueError("temperature must be a finite, non-negative number")
        eff_eos = self.eos_threshold if eos_threshold is None else float(eos_threshold)
        eff_frames_eos = self.frames_after_eos if frames_after_eos is None else int(frames_after_eos)
        eff_decode_steps = self.sampler_decode_steps if sampler_decode_steps is None else int(sampler_decode_steps)
        metrics = GenerationMetrics(voice=voice, language=language)

        if not self._pocket_tts_cli:
            metrics.error = (
                "pocket-tts CLI not found. "
                "Run: scripts/install_optional_integrations.sh --tts"
            )
            logger.error(metrics.error)
            return metrics

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Pocket TTS built-in Alba is selected by omitting --voice.
        # A non-Alba voice value must be an existing audio conditioning file.
        cmd = [
            self._pocket_tts_cli, "generate",
            "--text", text,
            "--language", language,
            "--device", self.device,
            "--temperature", str(temperature),
        ]
        if eff_eos is not None and math.isfinite(eff_eos):
            cmd.extend(["--eos-threshold", str(eff_eos)])
        if eff_frames_eos is not None and eff_frames_eos >= 0:
            cmd.extend(["--frames-after-eos", str(eff_frames_eos)])
        if eff_decode_steps is not None and eff_decode_steps >= 1:
            cmd.extend(["--sampler-decode-steps", str(eff_decode_steps)])

        if voice and voice.lower() != "alba":
            voice_path = Path(voice).expanduser()
            if not voice_path.is_file():
                metrics.error = (
                    f"Custom voice conditioning file not found: {voice_path}. "
                    "Use 'alba' for the built-in voice or provide an audio file path."
                )
                logger.error(metrics.error)
                return metrics
            cmd.extend(["--voice", str(voice_path.resolve())])

        if quantize:
            cmd.append("--quantize")

        logger.info("Generating audio: voice=%s language=%s output=%s", voice, language, output_path)
        t_start = time.perf_counter()

        try:
            with tempfile.TemporaryDirectory(prefix="terramind_tts_") as tmp:
                tmp_path = Path(tmp)
                generated = output_path.resolve()
                cmd.extend(["--output-path", str(generated)])

                result = subprocess.run(
                    cmd,
                    cwd=tmp_path,
                    capture_output=True,
                    text=True,
                    timeout=600,
                )
                if result.returncode != 0:
                    metrics.error = (
                        f"pocket-tts exited {result.returncode}: "
                        f"{result.stderr.strip()[:500]}"
                    )
                    logger.error(metrics.error)
                    return metrics

                if not generated.is_file() or generated.stat().st_size == 0:
                    metrics.error = (
                        f"Pocket TTS did not create a valid WAV file: {generated}"
                    )
                    logger.error(metrics.error)
                    return metrics

        except subprocess.TimeoutExpired:
            metrics.error = "pocket-tts timed out after 600 s."
            logger.error(metrics.error)
            return metrics
        except Exception as exc:
            metrics.error = f"Unexpected error during TTS generation: {exc}"
            logger.exception(metrics.error)
            return metrics

        metrics.generation_time_s = time.perf_counter() - t_start
        metrics.wav_path = str(output_path)
        metrics.success = True

        # Probe generated audio duration
        dur = self._probe_duration(output_path)
        metrics.audio_duration_s = dur
        if metrics.generation_time_s > 0 and dur > 0:
            metrics.real_time_factor = dur / metrics.generation_time_s

        logger.info(
            "Audio generated: duration=%.2fs generation_time=%.2fs RTF=%.2f",
            metrics.audio_duration_s,
            metrics.generation_time_s,
            metrics.real_time_factor,
        )

        # Write attribution if applicable
        self._write_attribution(output_path, voice)

        return metrics

    def normalize_audio(
        self,
        input_wav: Path,
        output_wav: Path,
        target_lufs: float = TARGET_LUFS,
        true_peak: float = TRUE_PEAK_DBFS,
        speech_rate: Optional[float] = None,
        vocal_polish: bool = False,
        tail_fade_ms: int = 0,
    ) -> dict:
        """
        Apply tempo adjustment and two-pass EBU R128 loudness normalization.

        When `vocal_polish=True`, adds subtle broadcast voice clarity polish
        (75 Hz rumble high-pass + gentle 3.2 kHz conversational presence boost)
        and optional micro-fade tail protection so ends of takes never click or
        cut abruptly.
        """
        input_wav = Path(input_wav)
        output_wav = Path(output_wav)
        output_wav.parent.mkdir(parents=True, exist_ok=True)

        if not input_wav.is_file() or input_wav.stat().st_size == 0:
            raise RuntimeError(f"Input WAV is missing or empty: {input_wav}")

        rate = self.speech_rate if speech_rate is None else float(speech_rate)
        if not math.isfinite(rate) or not 0.5 <= rate <= 2.0:
            raise ValueError("speech_rate must be between 0.5 and 2.0")
        tempo_filter = f"atempo={rate:.6g}"
        pre_chain = (
            f"{tempo_filter},highpass=f=75,equalizer=f=3200:t=q:w=1.4:g=1.6"
            if vocal_polish
            else tempo_filter
        )

        pass1_cmd = [
            self.ffmpeg_path, "-hide_banner", "-y",
            "-i", str(input_wav),
            "-af",
            f"{pre_chain},loudnorm=I={target_lufs}:TP={true_peak}:LRA=11:print_format=json",
            "-f", "null", "-",
        ]

        logger.info("loudnorm pass 1: measuring %s", input_wav)
        p1 = subprocess.run(
            pass1_cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )

        if p1.returncode != 0:
            raise RuntimeError(
                f"loudnorm pass 1 failed: {p1.stderr.strip()[-1000:]}"
            )

        json_start = p1.stderr.rfind("{")
        json_end = p1.stderr.rfind("}") + 1

        if json_start < 0 or json_end <= json_start:
            raise RuntimeError("loudnorm pass 1 returned no measurement JSON")

        try:
            measured = json.loads(p1.stderr[json_start:json_end])
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Invalid loudnorm measurement JSON: {exc}") from exc

        required = (
            "input_i", "input_tp", "input_lra",
            "input_thresh", "target_offset",
        )
        missing = [key for key in required if key not in measured]
        if missing:
            raise RuntimeError(
                f"loudnorm measurement missing fields: {missing}"
            )

        try:
            values = {key: float(measured[key]) for key in required}
        except (TypeError, ValueError) as exc:
            raise RuntimeError(
                f"loudnorm returned non-numeric measurements: {measured}"
            ) from exc

        lnorm_filter = (
            f"{pre_chain},"
            f"loudnorm=I={target_lufs}:TP={true_peak}:LRA=11:"
            f"measured_I={values['input_i']}:"
            f"measured_TP={values['input_tp']}:"
            f"measured_LRA={values['input_lra']}:"
            f"measured_thresh={values['input_thresh']}:"
            f"offset={values['target_offset']}:"
            "linear=true:print_format=json"
        )
        if tail_fade_ms and int(tail_fade_ms) > 0:
            fade_s = min(0.08, max(0.01, int(tail_fade_ms) / 1000.0))
            in_dur = self._probe_duration(input_wav)
            est_out = (in_dur / rate) if in_dur > 0 else 0.0
            if est_out > fade_s * 3:
                lnorm_filter += f",afade=t=out:st={max(0.0, est_out - fade_s):.3f}:d={fade_s:.3f}"

        pass2_cmd = [
            self.ffmpeg_path, "-hide_banner", "-y",
            "-i", str(input_wav),
            "-af", lnorm_filter,
            "-ar", str(NATIVE_SAMPLE_RATE),
            "-ac", "1",
            "-c:a", "pcm_s16le",
            str(output_wav),
        ]

        logger.info("loudnorm pass 2: applying normalization")
        p2 = subprocess.run(
            pass2_cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )

        if p2.returncode != 0:
            output_wav.unlink(missing_ok=True)
            raise RuntimeError(
                f"loudnorm pass 2 failed: {p2.stderr.strip()[-1000:]}"
            )

        if not output_wav.is_file() or output_wav.stat().st_size == 0:
            raise RuntimeError(
                f"Normalization produced no valid output: {output_wav}"
            )

        probe = self._ffprobe(output_wav)
        if (
            probe.get("duration_s", 0) <= 0
            or probe.get("sample_rate") != NATIVE_SAMPLE_RATE
            or probe.get("channels") != 1
        ):
            output_wav.unlink(missing_ok=True)
            raise RuntimeError(
                f"Normalized WAV failed format validation: {probe}"
            )

        output_json = {}
        out_start = p2.stderr.rfind("{")
        out_end = p2.stderr.rfind("}") + 1
        if out_start >= 0 and out_end > out_start:
            try:
                output_json = json.loads(p2.stderr[out_start:out_end])
            except json.JSONDecodeError:
                logger.warning("Could not parse loudnorm pass 2 output JSON")

        result = {
            "success": True,
            "input_wav": str(input_wav),
            "output_wav": str(output_wav),
            "target_lufs": target_lufs,
            "target_true_peak_dbfs": true_peak,
            "speech_rate": rate,
            "measured_input": measured,
            "measured_output": output_json,
            "output_duration_s": probe["duration_s"],
            "sample_rate": probe["sample_rate"],
            "channels": probe["channels"],
        }

        logger.info("Normalization completed: %s", output_wav)
        return result

    def convert_to_mp3(
        self,
        input_wav: Path,
        output_mp3: Path,
        bitrate: str = "192k",
    ) -> Path:
        """Convert *input_wav* to MP3 at *bitrate* using FFmpeg."""
        input_wav = Path(input_wav)
        output_mp3 = Path(output_mp3)
        output_mp3.parent.mkdir(parents=True, exist_ok=True)

        cmd = [
            self.ffmpeg_path, "-y",
            "-i", str(input_wav),
            "-codec:a", "libmp3lame",
            "-b:a", bitrate,
            str(output_mp3),
        ]
        logger.info("Converting to MP3: %s → %s", input_wav, output_mp3)
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            raise RuntimeError(
                f"FFmpeg MP3 conversion failed (exit {result.returncode}): "
                f"{result.stderr.strip()[-300:]}"
            )
        return output_mp3

    def quality_check(
        self,
        wav_path: Path,
        narration_text: str = "",
        min_duration: float = MIN_DURATION_S,
        max_duration: float = MAX_DURATION_S,
    ) -> QualityReport:
        """Run strict audio quality checks."""
        import datetime

        wav_path = Path(wav_path)
        report = QualityReport(
            wav_path=str(wav_path),
            checked_at=datetime.datetime.utcnow().isoformat() + "Z",
        )

        if not wav_path.is_file():
            report.issues.append(f"File not found: {wav_path}")
            return report

        report.file_exists = True
        report.file_size_bytes = wav_path.stat().st_size

        if report.file_size_bytes <= 0:
            report.issues.append("Audio file is empty")
            return report

        probe = self._ffprobe(wav_path)
        report.duration_s = probe.get("duration_s", 0.0)
        report.sample_rate = probe.get("sample_rate", 0)
        report.channels = probe.get("channels", 0)

        if report.duration_s <= 0:
            report.issues.append("Invalid or unreadable audio duration")

        report.duration_in_range = (
            min_duration <= report.duration_s <= max_duration
        )
        if not report.duration_in_range:
            report.issues.append(
                f"Duration {report.duration_s:.2f}s outside "
                f"acceptable range [{min_duration}-{max_duration}]s"
            )

        if report.sample_rate != NATIVE_SAMPLE_RATE:
            report.issues.append(
                f"Sample rate {report.sample_rate} Hz; "
                f"expected {NATIVE_SAMPLE_RATE} Hz"
            )

        if report.channels != 1:
            report.issues.append(
                f"Channel count {report.channels}; expected mono"
            )

        # Sample peak
        try:
            report.peak_dbfs = self._measure_peak(wav_path)
            report.has_clipping = report.peak_dbfs >= 0.0

            if report.has_clipping:
                report.issues.append(
                    f"Sample clipping detected: {report.peak_dbfs:.2f} dBFS"
                )
        except Exception as exc:
            report.issues.append(f"Sample peak measurement failed: {exc}")

        # Integrated loudness and true peak
        try:
            loudness = self._measure_loudness(wav_path)

            report.lufs = loudness["lufs"]
            report.true_peak_dbfs = loudness["true_peak_dbfs"]

            if abs(report.lufs - TARGET_LUFS) > 1.0:
                report.issues.append(
                    f"Loudness {report.lufs:.2f} LUFS outside "
                    f"target {TARGET_LUFS:.1f} +/- 1.0 LU"
                )

            if report.true_peak_dbfs > -1.0:
                report.issues.append(
                    f"True peak {report.true_peak_dbfs:.2f} dBTP "
                    f"exceeds -1.0 dBTP ceiling"
                )

        except Exception as exc:
            report.issues.append(
                f"Loudness/true peak measurement failed: {exc}"
            )

        # Long silence
        try:
            report.silence_segments = self._detect_silence(
                wav_path,
                noise_db=-40,
                min_silence_s=5.0,
            )
            report.has_long_silence = bool(report.silence_segments)

            if report.has_long_silence:
                report.issues.append(
                    f"{len(report.silence_segments)} long silence segment(s)"
                )
        except Exception as exc:
            report.issues.append(f"Silence detection failed: {exc}")

        report.passed = len(report.issues) == 0
        return report

    @staticmethod
    def _resolve_duration_bounds(
        target_duration_seconds=None,
        duration_tolerance_seconds=5.0,
        target_duration_min_seconds=None,
        target_duration_max_seconds=None,
        hard_duration_limit_seconds=None,
    ):
        """Resolve finite, non-negative-tolerance QC bounds.

        Explicit min/max bounds take precedence over the legacy single target.
        When `hard_duration_limit_seconds` is provided, the effective upper
        bound is strictly capped at that hard ceiling (zero overshoot).
        """
        try:
            tolerance = float(duration_tolerance_seconds)
        except (TypeError, ValueError) as exc:
            raise ValueError("Duration tolerance must be a finite number") from exc

        if not math.isfinite(tolerance) or tolerance < 0:
            raise ValueError("Duration tolerance must be finite and non-negative")

        hard_cap = None
        if hard_duration_limit_seconds is not None:
            try:
                hard_cap = float(hard_duration_limit_seconds)
            except (TypeError, ValueError) as exc:
                raise ValueError("hard_duration_limit_seconds must be a finite number") from exc
            if not math.isfinite(hard_cap) or hard_cap <= 0:
                raise ValueError("hard_duration_limit_seconds must be finite and positive")

        has_min = target_duration_min_seconds is not None
        has_max = target_duration_max_seconds is not None
        if has_min != has_max:
            raise ValueError("Both minimum and maximum duration must be provided")

        if has_min:
            try:
                requested_min = float(target_duration_min_seconds)
                requested_max = float(target_duration_max_seconds)
            except (TypeError, ValueError) as exc:
                raise ValueError("Duration bounds must be finite numbers") from exc

            if (
                not math.isfinite(requested_min)
                or not math.isfinite(requested_max)
                or requested_min <= 0
                or requested_max <= 0
                or requested_min > requested_max
            ):
                raise ValueError(
                    "Duration bounds must be finite, positive, and minimum "
                    "must not exceed maximum"
                )
            effective_min = max(0.0, requested_min - tolerance)
            effective_max = requested_max + tolerance
            if hard_cap is not None:
                effective_max = min(effective_max, hard_cap)
            if not math.isfinite(effective_min) or not math.isfinite(effective_max):
                raise ValueError("Effective duration bounds must be finite")
            return effective_min, effective_max

        if target_duration_seconds is not None:
            try:
                target = float(target_duration_seconds)
            except (TypeError, ValueError) as exc:
                raise ValueError("Target duration must be a finite number") from exc
            if not math.isfinite(target) or target <= 0:
                raise ValueError("Target duration must be finite and positive")
            effective_min = max(0.0, target - tolerance)
            effective_max = target + tolerance
            if hard_cap is not None:
                effective_max = min(effective_max, hard_cap)
            if not math.isfinite(effective_min) or not math.isfinite(effective_max):
                raise ValueError("Effective duration bounds must be finite")
            return effective_min, effective_max

        if hard_cap is not None:
            return MIN_DURATION_S, min(MAX_DURATION_S, hard_cap)
        return MIN_DURATION_S, MAX_DURATION_S

    def audit_narration_takes(
        self,
        take_paths: list[Path],
        take_texts: list[str],
        *,
        delivery_records: Optional[list[dict]] = None,
        hard_limit_seconds: float = 90.0,
    ) -> dict:
        """Audit per-scene Pocket TTS takes for completeness, clipping, loudness consistency, and duration."""
        takes_audit: list[dict] = []
        issues: list[str] = []
        lufs_vals: list[float] = []
        total_audio_s = 0.0
        any_clipping = False

        for idx, path in enumerate(take_paths, start=1):
            p = Path(path)
            text = str(take_texts[idx - 1]) if idx - 1 < len(take_texts) else ""
            words = len(text.split())
            qr = self.quality_check(p, narration_text=text, min_duration=0.5, max_duration=hard_limit_seconds)
            dur = round(float(qr.duration_s or 0.0), 3)
            total_audio_s += dur
            wps = round(words / dur, 2) if dur > 0 else 0.0
            if qr.lufs and math.isfinite(qr.lufs) and qr.lufs > -70.0:
                lufs_vals.append(round(float(qr.lufs), 2))
            if qr.has_clipping or (qr.true_peak_dbfs and qr.true_peak_dbfs > -1.5):
                any_clipping = True
                issues.append(f"Take {idx} exceeded true peak/clipping threshold ({qr.true_peak_dbfs:.2f} dBFS).")
            if dur <= 0.5:
                issues.append(f"Take {idx} is missing or abnormally short ({dur:.2f}s).")
            elif words >= 10 and (wps > 4.8 or wps < 1.3):
                issues.append(f"Take {idx} speaking rate ({wps:.2f} wps) suggests possible clipping or overly slow pacing.")
            if qr.has_long_silence:
                issues.append(f"Take {idx} contains an unnatural long silence pause.")

            delivery = (
                delivery_records[idx - 1]
                if isinstance(delivery_records, list) and idx - 1 < len(delivery_records)
                else {}
            )
            takes_audit.append({
                "take_number": idx,
                "file": p.name,
                "duration_seconds": dur,
                "word_count": words,
                "words_per_second": wps,
                "lufs": round(float(qr.lufs), 2) if qr.lufs else None,
                "true_peak_dbfs": round(float(qr.true_peak_dbfs), 2) if qr.true_peak_dbfs else None,
                "has_clipping": bool(qr.has_clipping),
                "has_long_silence": bool(qr.has_long_silence),
                "delivery_intention": delivery.get("intention"),
                "tts_controls": delivery.get("tts_controls"),
                "passed": bool(qr.file_exists and dur > 0.5 and not qr.has_clipping),
            })

        loudness_spread_db = round(max(lufs_vals) - min(lufs_vals), 2) if len(lufs_vals) >= 2 else 0.0
        if loudness_spread_db > 3.5:
            issues.append(f"Loudness spread across takes is {loudness_spread_db:.2f} dB (target <= 3.5 dB).")
        if total_audio_s > float(hard_limit_seconds):
            issues.append(
                f"Total narration audio ({total_audio_s:.2f}s) exceeds hard {hard_limit_seconds:.2f}s limit."
            )

        return {
            "engine": "pocket-tts (CPU-only, local)",
            "voice": self.voice,
            "language": self.language,
            "supported_cli_controls": [
                "--temperature",
                "--eos-threshold",
                "--frames-after-eos",
                "--sampler-decode-steps",
            ],
            "native_emotion_tags_supported": False,
            "takes_count": len(takes_audit),
            "total_narration_seconds": round(total_audio_s, 3),
            "hard_limit_seconds": round(float(hard_limit_seconds), 2),
            "within_hard_limit": total_audio_s <= float(hard_limit_seconds),
            "loudness_spread_db": loudness_spread_db,
            "any_clipping": any_clipping,
            "takes": takes_audit,
            "issues": issues,
            "passed": len(issues) == 0,
            "requires_human_listening_review": True,
        }

    def run_full_pipeline(
        self,
        narration_text: str,
        output_dir: Path,
        episode_id: str = "UNKNOWN",
        voice: Optional[str] = None,
        language: Optional[str] = None,
        generate_comparison: bool = False,
        target_duration_seconds: Optional[float] = None,
        duration_tolerance_seconds: float = 5.0,
        target_duration_min_seconds: Optional[float] = None,
        target_duration_max_seconds: Optional[float] = None,
        hard_duration_limit_seconds: Optional[float] = None,
    ) -> dict:
        """
        Orchestrate the full audio production pipeline:

        1. Preprocess text
        2. Generate WAV (Pocket TTS)
        3. Normalise loudness (FFmpeg loudnorm)
        4. Convert to MP3
        5. Run quality checks
        6. Write metadata JSON
        7. Optionally generate voice comparison samples

        Returns a metadata dict suitable for DB logging.
        """
        # Resolve and validate the production QC window before generating audio.
        min_duration, max_duration = self._resolve_duration_bounds(
            target_duration_seconds=target_duration_seconds,
            duration_tolerance_seconds=duration_tolerance_seconds,
            target_duration_min_seconds=target_duration_min_seconds,
            target_duration_max_seconds=target_duration_max_seconds,
            hard_duration_limit_seconds=hard_duration_limit_seconds,
        )

        voice = voice or self.voice
        language = language or self.language
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        pipeline_start = time.perf_counter()
        metadata: dict = {
            "episode_id": episode_id,
            "voice": voice,
            "language": language,
            "temperature": self.temperature,
            "speech_rate": self.speech_rate,
            "target_duration_seconds": target_duration_seconds,
            "target_duration_min_seconds": target_duration_min_seconds,
            "target_duration_max_seconds": target_duration_max_seconds,
            "duration_tolerance_seconds": duration_tolerance_seconds,
            "duration_bounds_seconds": {
                "min": min_duration,
                "max": max_duration,
            },
            "stages": {},
            "success": False,
        }

        # ------- Stage 1: Text preprocessing ---------------------------------
        logger.info("[%s] Stage 1: Text preprocessing", episode_id)
        clean_text = self.preprocess_text(narration_text)
        metadata["stages"]["preprocessing"] = {
            "original_chars": len(narration_text),
            "cleaned_chars": len(clean_text),
        }
        (output_dir / "narration_preprocessed.txt").write_text(clean_text, encoding="utf-8")

        # ------- Stage 2: WAV generation ------------------------------------
        logger.info("[%s] Stage 2: WAV generation (voice=%s)", episode_id, voice)
        raw_wav = output_dir / "narration_raw.wav"
        gen_metrics = self.generate_wav(
            text=clean_text,
            output_path=raw_wav,
            voice=voice,
            language=language,
            quantize=self.quantize,
            temperature=self.temperature,
        )
        metadata["stages"]["generation"] = {
            "success": gen_metrics.success,
            "wav_path": gen_metrics.wav_path,
            "audio_duration_s": gen_metrics.audio_duration_s,
            "generation_time_s": gen_metrics.generation_time_s,
            "real_time_factor": gen_metrics.real_time_factor,
            "error": gen_metrics.error,
        }
        if not gen_metrics.success:
            metadata["error"] = f"WAV generation failed: {gen_metrics.error}"
            logger.error("[%s] Pipeline aborted: %s", episode_id, metadata["error"])
            self._write_metadata(output_dir / "audio_metadata.json", metadata)
            return metadata

        # ------- Stage 3: Normalisation -------------------------------------
        logger.info("[%s] Stage 3: Loudness normalisation", episode_id)
        norm_wav = output_dir / "narration.wav"

        try:
            norm_result = self.normalize_audio(
                raw_wav,
                norm_wav,
                target_lufs=self.target_lufs,
                true_peak=self.true_peak_dbfs,
                speech_rate=self.speech_rate,
            )
            metadata["stages"]["normalisation"] = norm_result

            if not norm_result.get("success") or not norm_wav.is_file():
                raise RuntimeError("Normalisation did not produce a valid WAV")

            final_wav = norm_wav

        except Exception as exc:
            metadata["stages"]["normalisation"] = {
                "success": False,
                "error": str(exc),
            }
            metadata["error"] = f"Audio normalisation failed: {exc}"
            metadata["success"] = False
            logger.error("[%s] Pipeline aborted: %s", episode_id, metadata["error"])
            self._write_metadata(output_dir / "audio_metadata.json", metadata)
            return metadata

        # ------- Stage 4: MP3 conversion ------------------------------------
        logger.info("[%s] Stage 4: MP3 conversion", episode_id)
        mp3_path = output_dir / "narration.mp3"

        try:
            self.convert_to_mp3(final_wav, mp3_path)

            if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                raise RuntimeError("MP3 output is missing or empty")

            metadata["stages"]["mp3_conversion"] = {
                "success": True,
                "mp3_path": str(mp3_path),
                "bitrate": "192k",
            }

        except Exception as exc:
            metadata["stages"]["mp3_conversion"] = {
                "success": False,
                "error": str(exc),
            }
            metadata["error"] = f"MP3 conversion failed: {exc}"
            metadata["success"] = False
            logger.error("[%s] Pipeline aborted: %s", episode_id, metadata["error"])
            self._write_metadata(output_dir / "audio_metadata.json", metadata)
            return metadata

        # ------- Stage 5: Quality check -------------------------------------
        logger.info("[%s] Stage 5: Quality check", episode_id)

        try:
            qc = self.quality_check(
                final_wav,
                narration_text=clean_text,
                min_duration=min_duration,
                max_duration=max_duration,
            )
        except Exception as exc:
            metadata["stages"]["quality_check"] = {
                "passed": False,
                "issues": [f"Quality check execution failed: {exc}"],
            }
            metadata["error"] = f"Quality check failed: {exc}"
            metadata["success"] = False
            logger.error("[%s] Pipeline aborted: %s", episode_id, metadata["error"])
            self._write_metadata(output_dir / "audio_metadata.json", metadata)
            return metadata

        qc_dict = {
            "file_exists": qc.file_exists,
            "file_size_bytes": qc.file_size_bytes,
            "duration_s": qc.duration_s,
            "sample_rate": qc.sample_rate,
            "channels": qc.channels,
            "peak_dbfs": qc.peak_dbfs,
            "lufs": qc.lufs,
            "true_peak_dbfs": qc.true_peak_dbfs,
            "has_clipping": qc.has_clipping,
            "has_long_silence": qc.has_long_silence,
            "silence_segments": qc.silence_segments,
            "duration_in_range": qc.duration_in_range,
            "target_duration_seconds": target_duration_seconds,
            "target_duration_min_seconds": target_duration_min_seconds,
            "target_duration_max_seconds": target_duration_max_seconds,
            "duration_tolerance_seconds": duration_tolerance_seconds,
            "min_duration_s": min_duration,
            "max_duration_s": max_duration,
            "passed": qc.passed,
            "issues": qc.issues,
            "checked_at": qc.checked_at,
        }
        metadata["stages"]["quality_check"] = qc_dict

        # ------- Finalise ---------------------------------------------------
        pipeline_elapsed = time.perf_counter() - pipeline_start
        metadata["pipeline_duration_s"] = round(pipeline_elapsed, 2)
        metadata["final_wav"] = str(final_wav)
        metadata["final_mp3"] = str(mp3_path) if mp3_path.is_file() else None
        metadata["quality_passed"] = qc.passed

        required_stages_passed = (
            metadata["stages"]["generation"]["success"]
            and metadata["stages"]["normalisation"]["success"]
            and metadata["stages"]["mp3_conversion"]["success"]
            and qc.passed
        )

        metadata["success"] = bool(required_stages_passed)

        if not metadata["success"]:
            metadata["error"] = "Pipeline completed with failed quality checks"

        self._write_metadata(output_dir / "audio_metadata.json", metadata)
        logger.info(
            "[%s] Audio pipeline complete in %.2f s — quality_passed=%s",
            episode_id,
            pipeline_elapsed,
            qc.passed,
        )
        return metadata

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _probe_duration(self, wav_path: Path) -> float:
        """Return duration in seconds using ffprobe, or 0 on failure."""
        result = self._ffprobe(wav_path)
        return result.get("duration_s", 0.0)

    def _ffprobe(self, wav_path: Path) -> dict:
        """Return basic audio properties from ffprobe JSON output."""
        cmd = [
            self.ffprobe_path, "-v", "quiet",
            "-print_format", "json",
            "-show_streams",
            str(wav_path),
        ]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            data = json.loads(r.stdout)
            streams = data.get("streams", [])
            if streams:
                s = streams[0]
                duration = float(s.get("duration", 0) or 0)
                sample_rate = int(s.get("sample_rate", 0) or 0)
                channels = int(s.get("channels", 0) or 0)
                return {
                    "duration_s": duration,
                    "sample_rate": sample_rate,
                    "channels": channels,
                }
        except Exception as exc:
            logger.debug("ffprobe failed for %s: %s", wav_path, exc)
        return {"duration_s": 0.0, "sample_rate": 0, "channels": 0}

    def _measure_loudness(self, wav_path: Path) -> dict:
        """Measure integrated LUFS and true peak using FFmpeg loudnorm."""
        import json

        cmd = [
            self.ffmpeg_path,
            "-hide_banner",
            "-nostats",
            "-i", str(wav_path),
            "-af",
            "loudnorm=I=-16:TP=-1:LRA=11:print_format=json",
            "-f", "null",
            "-"
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )

        if result.returncode != 0:
            raise RuntimeError(
                f"FFmpeg loudnorm failed: {result.stderr[-500:]}"
            )

        json_start = result.stderr.find("{")
        json_end = result.stderr.rfind("}")

        if json_start < 0 or json_end < json_start:
            raise RuntimeError("FFmpeg loudnorm JSON not found")

        try:
            data = json.loads(result.stderr[json_start:json_end + 1])
            lufs = float(data["input_i"])
            true_peak = float(data["input_tp"])
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError(
                f"Invalid loudnorm JSON: {exc}"
            ) from exc

        if not (-70.0 <= lufs <= 0.0):
            raise RuntimeError(f"Invalid LUFS value: {lufs}")

        if not (-100.0 <= true_peak <= 20.0):
            raise RuntimeError(f"Invalid true peak value: {true_peak}")

        return {
            "lufs": lufs,
            "true_peak_dbfs": true_peak,
        }

    def _measure_peak(self, wav_path: Path) -> float:
        """Return peak dBFS using FFmpeg volumedetect; returns 0 on failure."""
        cmd = [
            self.ffmpeg_path, "-i", str(wav_path),
            "-af", "volumedetect",
            "-f", "null", "-",
        ]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            # volumedetect outputs to stderr
            match = re.search(r"max_volume:\s*([-\d.]+)\s*dB", r.stderr)
            if match:
                return float(match.group(1))
        except Exception as exc:
            logger.debug("Peak measurement failed for %s: %s", wav_path, exc)
        return 0.0

    def _detect_silence(
        self,
        wav_path: Path,
        noise_db: int = -40,
        min_silence_s: float = 5.0,
    ) -> list[dict]:
        """Return list of long silence segments detected by FFmpeg silencedetect."""
        cmd = [
            self.ffmpeg_path, "-i", str(wav_path),
            "-af", f"silencedetect=noise={noise_db}dB:d={min_silence_s}",
            "-f", "null", "-",
        ]
        segments: list[dict] = []
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            starts = re.findall(r"silence_start:\s*([\d.]+)", r.stderr)
            ends = re.findall(r"silence_end:\s*([\d.]+)", r.stderr)
            for s, e in zip(starts, ends):
                segments.append({"start_s": float(s), "end_s": float(e),
                                  "duration_s": float(e) - float(s)})
        except Exception as exc:
            logger.debug("Silence detection failed for %s: %s", wav_path, exc)
        return segments

    def _generate_voice_comparison(
        self,
        sample_text: str,
        output_dir: Path,
        voices: Optional[list[str]] = None,
    ) -> dict:
        """Generate short WAV samples for a small set of voices."""
        voices = voices or ["alba", "anna", "paul"]
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        comparison: dict = {
            "sample_text": sample_text,
            "voices_tested": [],
            "note": (
                "Human listening required for final voice selection. "
                "All voices are CC BY 4.0 — attribution required when publishing."
            ),
        }
        for voice in voices:
            sample_path = output_dir / f"sample_{voice}.wav"
            m = self.generate_wav(
                text=sample_text,
                output_path=sample_path,
                voice=voice,
            )
            comparison["voices_tested"].append({
                "voice": voice,
                "sample_path": str(sample_path) if m.success else None,
                "audio_duration_s": m.audio_duration_s,
                "generation_time_s": m.generation_time_s,
                "real_time_factor": m.real_time_factor,
                "success": m.success,
                "error": m.error,
            })
        return comparison

    def _write_attribution(self, wav_path: Path, voice: str) -> None:
        """Write a CC attribution .txt file next to *wav_path*."""
        attribution_text = VOICE_ATTRIBUTIONS.get(
            voice.lower(),
            (
                f"Voice attribution\n"
                f"Voice: {voice}, from Kyutai's tts-voices collection\n"
                f"License: Verify the license at https://huggingface.co/kyutai/tts-voices\n"
                f"Required action: Check this voice's licence before publishing.\n"
            ),
        )
        attr_path = Path(str(wav_path) + ".attribution.txt")
        attr_path.write_text(attribution_text, encoding="utf-8")
        logger.debug("Attribution written: %s", attr_path)

    @staticmethod
    def _write_metadata(path: Path, data: dict) -> None:
        """Serialise *data* to JSON at *path*."""
        try:
            path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        except Exception as exc:
            logger.error("Failed to write metadata to %s: %s", path, exc)


# ---------------------------------------------------------------------------
# Cloud TTS adapter stub (Phase D placeholder)
# ---------------------------------------------------------------------------

class CloudTTSAdapter:
    """
    Abstract base for cloud-hosted TTS services (ElevenLabs, Azure, etc.).

    Not required for Phase B — Pocket TTS is the production engine.
    Implement concrete adapters in Phase D when multi-voice or cloud
    fallback is needed.

    Important: verify commercial licensing before enabling any cloud TTS
    service for monetised content.
    """

    def generate(self, text: str, output_path: Path, **kwargs) -> dict:
        """Generate audio from *text* and save to *output_path*."""
        raise NotImplementedError("Implement in a concrete cloud TTS subclass.")

    def is_available(self) -> bool:
        """Return True if the cloud service is reachable and authenticated."""
        return False


# ---------------------------------------------------------------------------
# CLI entry-point for quick production runs
# ---------------------------------------------------------------------------

def _main() -> int:
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    parser = argparse.ArgumentParser(
        description="TerraMind Audio Production Engine — Phase B",
    )
    parser.add_argument("--narration", required=True, type=Path,
                        help="Path to narration.txt")
    parser.add_argument("--output-dir", required=True, type=Path,
                        help="Output directory for audio files")
    parser.add_argument("--episode-id", default="UNKNOWN",
                        help="Episode identifier (e.g. TM001)")
    parser.add_argument("--voice", default=DEFAULT_VOICE)
    parser.add_argument("--language", default=DEFAULT_LANGUAGE)
    parser.add_argument("--comparison", action="store_true",
                        help="Generate voice comparison samples")
    args = parser.parse_args()

    if not args.narration.is_file():
        print(f"ERROR: narration file not found: {args.narration}")
        return 2

    text = args.narration.read_text(encoding="utf-8")
    engine = AudioEngine(voice=args.voice, language=args.language)
    result = engine.run_full_pipeline(
        narration_text=text,
        output_dir=args.output_dir,
        episode_id=args.episode_id,
        voice=args.voice,
        language=args.language,
        generate_comparison=args.comparison,
    )

    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(_main())
