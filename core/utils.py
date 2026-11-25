from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def load_settings(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def utc_job_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def slugify(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")[:60] or "short"


def word_count(value: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", value))


def optional_int(value: Any) -> int | None:
    """Best-effort integral coercion for JSON scene numbers.

    Rejects booleans (JSON true/false) and non-integral floats; accepts
    ints, integral floats, and decimal strings like "3" or "3.0".
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"[+-]?\d+", text):
            try:
                return int(text)
            except ValueError:
                return None
        try:
            number = float(text)
        except ValueError:
            return None
        return int(number) if number.is_integer() else None
    return None


def optional_float(value: Any) -> float | None:
    """Best-effort float coercion for JSON durations."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    if number != number or number in (float("inf"), float("-inf")):  # NaN/inf
        return None
    return number


def parse_json_response(text: str) -> dict[str, Any]:
    """Parse a JSON object from plain text, Markdown fences, or surrounding commentary."""
    if not isinstance(text, str):
        raise ValueError("Model response must be a string.")

    candidate = text.strip()
    if not candidate:
        raise ValueError("Model response is empty.")

    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*", "", candidate, count=1, flags=re.IGNORECASE)
        candidate = re.sub(r"\s*```$", "", candidate, count=1)

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        parsed = None
    else:
        if isinstance(parsed, dict):
            return parsed
        raise ValueError("Model response must contain a JSON object, not another JSON type.")

    # Check fenced JSON blocks embedded inside prose commentary.
    for match in re.finditer(r"```(?:json)?\s*([\s\S]*?)\s*```", candidate, flags=re.IGNORECASE):
        block = match.group(1).strip()
        if not block:
            continue
        try:
            parsed = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed

    # Scan for the first valid JSON object via JSONDecoder.raw_decode so
    # trailing prose containing stray braces cannot corrupt valid JSON.
    decoder = json.JSONDecoder()
    pos = candidate.find("{")
    saw_brace = pos >= 0
    while pos >= 0:
        try:
            parsed, _end = decoder.raw_decode(candidate, pos)
        except json.JSONDecodeError:
            pos = candidate.find("{", pos + 1)
            continue
        if isinstance(parsed, dict):
            return parsed
        pos = candidate.find("{", pos + 1)

    if saw_brace and candidate.rfind("}") > candidate.find("{"):
        raise ValueError("Model response contains malformed JSON object content.")

    raise ValueError("Model response did not contain a valid JSON object.")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))
