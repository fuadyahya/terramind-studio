"""Regression tests for Ollama generation limits and error taxonomy.

Job 20261116T162707Z failed because the Ollama request carried no
num_predict/num_ctx: generation ran unbounded, the context window
(2048) overflowed and shifted, and the client eventually timed out and
cancelled while the model was still generating.
"""

import json
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from core.llm import (
    HybridLLMClient,
    LLMTruncatedError,
    OllamaClient,
    OllamaError,
)


def _ok_payload(done_reason="stop", content='{"narration": "ok"}'):
    return {
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": done_reason,
        "prompt_eval_count": 512,
        "eval_count": 640,
        "eval_duration": 100_000_000_000,
        "total_duration": 110_000_000_000,
    }


def _mock_response(payload_bytes):
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = payload_bytes
    return response


def _capture_body(client, payload, method="chat_json"):
    body_holder = {}

    def fake_urlopen(request, timeout=None):
        body_holder["body"] = json.loads(request.data.decode("utf-8"))
        body_holder["timeout"] = timeout
        return _mock_response(json.dumps(payload).encode("utf-8"))

    with patch("core.llm.urllib.request.urlopen", side_effect=fake_urlopen):
        client.chat_json("system prompt", {"hello": "world"})
    return body_holder


SCRIPTWRITER_LIMITS = {
    "Scriptwriter": {"num_predict": 2304, "num_ctx": 8192},
    "Researcher": {"num_predict": 1920, "num_ctx": 8192},
    "Fact Checker": {"num_predict": 2304, "num_ctx": 8192},
    "Quality Controller": {"num_predict": 1280, "num_ctx": 8192},
}


def _client(**overrides):
    config = {
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen2.5:3b",
        "temperature": 0.55,
        "timeout_seconds": 900,
    }
    config.update(overrides)
    return OllamaClient(config)


def test_request_includes_configured_generation_limits():
    client = _client(num_predict=1600, num_ctx=8192)
    captured = _capture_body(client, _ok_payload())

    options = captured["body"]["options"]
    assert options["num_predict"] == 1600
    assert options["num_ctx"] == 8192
    assert options["temperature"] == 0.55
    assert captured["body"]["format"] == "json"
    assert captured["timeout"] == 900


def test_generation_limits_are_not_one_hardcoded_value():
    client = _client(
        num_predict=1600,
        num_ctx=8192,
        generation_limits=SCRIPTWRITER_LIMITS,
    )

    client.set_agent_context("Scriptwriter")
    scriptwriter = _capture_body(client, _ok_payload())["body"]["options"]

    client.set_agent_context("Quality Controller")
    qc = _capture_body(client, _ok_payload())["body"]["options"]

    client.set_agent_context("Researcher")
    researcher = _capture_body(client, _ok_payload())["body"]["options"]

    assert scriptwriter["num_predict"] == 2304
    assert qc["num_predict"] == 1280
    assert researcher["num_predict"] == 1920
    # Same budget family, but not one value for every agent.
    assert len({
        scriptwriter["num_predict"],
        qc["num_predict"],
        researcher["num_predict"],
    }) == 3
    # Every agent gets the enlarged context window.
    assert qc["num_ctx"] == 8192


def test_unlisted_agent_falls_back_to_default_budget():
    client = _client(
        num_predict=1600,
        num_ctx=8192,
        generation_limits=SCRIPTWRITER_LIMITS,
    )
    client.set_agent_context("Trend Scout")
    options = _capture_body(client, _ok_payload())["body"]["options"]

    assert options["num_predict"] == 1600
    assert options["num_ctx"] == 8192


def test_per_call_limits_override_role_and_default():
    client = _client(
        num_predict=1600,
        num_ctx=8192,
        generation_limits=SCRIPTWRITER_LIMITS,
    )
    client.set_agent_context("Scriptwriter")

    with patch("core.llm.urllib.request.urlopen") as mocked:
        mocked.return_value = _mock_response(
            json.dumps(_ok_payload()).encode("utf-8")
        )
        client.chat_json(
            "system",
            {"hello": "world"},
            generation_limits={"num_predict": 777, "num_ctx": 4096},
        )

    request = mocked.call_args.args[0]
    options = json.loads(request.data.decode("utf-8"))["options"]
    assert options["num_predict"] == 777
    assert options["num_ctx"] == 4096


def test_hybrid_client_forwards_role_specific_budget():
    hybrid = HybridLLMClient({
        "provider": "ollama",
        "ollama": {
            "model": "qwen2.5:3b",
            "timeout_seconds": 900,
            "num_predict": 1600,
            "num_ctx": 8192,
            "generation_limits": SCRIPTWRITER_LIMITS,
        },
    })
    hybrid.set_agent_context("Scriptwriter")

    with patch("core.llm.urllib.request.urlopen") as mocked:
        mocked.return_value = _mock_response(
            json.dumps(_ok_payload()).encode("utf-8")
        )
        hybrid.chat_json("system", {"hello": "world"})

    request = mocked.call_args.args[0]
    options = json.loads(request.data.decode("utf-8"))["options"]
    assert options["num_predict"] == 2304
    assert options["num_ctx"] == 8192


def test_done_reason_length_raises_truncated_error():
    client = _client(
        num_predict=1600,
        num_ctx=8192,
        generation_limits=SCRIPTWRITER_LIMITS,
    )
    client.set_agent_context("Scriptwriter")

    # Truncated generation: invalid JSON cut off mid-stream, exactly the
    # failure mode that used to be retried/cancelled until timeout.
    truncated = _ok_payload(
        done_reason="length",
        content='{"narration": "The quick brown fox jumps over the laz',
    )
    with patch(
        "core.llm.urllib.request.urlopen",
        return_value=_mock_response(json.dumps(truncated).encode("utf-8")),
    ):
        with pytest.raises(LLMTruncatedError) as excinfo:
            client.chat_json("system", {"hello": "world"})

    message = str(excinfo.value)
    assert "num_predict=2304" in message
    assert client.last_metrics["status"] == "FAILED"
    assert "num_predict" in client.last_metrics["error"]


def test_done_reason_length_with_valid_json_is_still_rejected():
    client = _client(generation_limits=SCRIPTWRITER_LIMITS)
    client.set_agent_context("Scriptwriter")

    payload = _ok_payload(
        done_reason="length",
        content='{"narration": "looks complete but was cut"}',
    )
    with patch(
        "core.llm.urllib.request.urlopen",
        return_value=_mock_response(json.dumps(payload).encode("utf-8")),
    ):
        with pytest.raises(LLMTruncatedError):
            client.chat_json("system", {"hello": "world"})


def test_empty_output_rejected_distinctly():
    client = _client()
    payload = _ok_payload(done_reason="stop", content="")

    with patch(
        "core.llm.urllib.request.urlopen",
        return_value=_mock_response(json.dumps(payload).encode("utf-8")),
    ):
        with pytest.raises(OllamaError) as excinfo:
            client.chat_json("system", {"hello": "world"})

    message = str(excinfo.value)
    assert "empty" in message
    assert "timed out" not in message
    assert "malformed" not in message
    assert client.last_metrics["status"] == "FAILED"


def test_malformed_json_rejected_distinctly():
    client = _client()

    with patch(
        "core.llm.urllib.request.urlopen",
        return_value=_mock_response(b"not valid json"),
    ):
        with pytest.raises(OllamaError) as excinfo:
            client.chat_json("system", {"hello": "world"})

    message = str(excinfo.value)
    assert "malformed" in message
    assert "timed out" not in message
    assert client.last_metrics["status"] == "FAILED"


def test_timeout_reported_distinctly():
    client = _client(timeout_seconds=900)

    with patch(
        "core.llm.urllib.request.urlopen",
        side_effect=TimeoutError("simulated timeout"),
    ):
        with pytest.raises(OllamaError) as excinfo:
            client.chat_json("system", {"hello": "world"})

    message = str(excinfo.value)
    assert "timed out after 900s" in message
    assert "malformed" not in message
    assert "empty" not in message
    assert client.last_metrics["status"] == "FAILED"
    assert "timed out" in client.last_metrics["error"]


def test_http_500_reported_distinctly():
    client = _client()
    http_error = urllib.error.HTTPError(
        "http://127.0.0.1:11434/api/chat",
        500,
        "Internal Server Error",
        None,
        None,
    )

    with patch(
        "core.llm.urllib.request.urlopen",
        side_effect=http_error,
    ):
        with pytest.raises(OllamaError) as excinfo:
            client.chat_json("system", {"hello": "world"})

    message = str(excinfo.value)
    assert "HTTP 500" in message
    assert "timed out" not in message
    assert client.last_metrics["status"] == "FAILED"


def test_valid_scriptwriter_json_accepted_and_measured():
    client = _client(
        generation_limits=SCRIPTWRITER_LIMITS,
    )
    client.set_agent_context("Scriptwriter")
    content = json.dumps({
        "narration": "Complete narration well within budget.",
        "title": "Test",
    })

    with patch("core.llm.urllib.request.urlopen") as mocked:
        mocked.return_value = _mock_response(
            json.dumps(_ok_payload("stop", content)).encode("utf-8")
        )
        result = client.chat_json("system", {"hello": "world"})

    assert result == content
    assert json.loads(result)["narration"].startswith("Complete narration")

    metrics = client.last_metrics
    assert metrics["status"] == "SUCCESS"
    assert metrics["done_reason"] == "stop"
    assert metrics["output_tokens"] == 640
    assert metrics["input_tokens"] == 512
    assert metrics["tokens_per_second"] == pytest.approx(6.4)
    assert metrics["total_duration_s"] == pytest.approx(110.0)
    assert metrics["num_predict"] == 2304
    assert metrics["num_ctx"] == 8192


def test_scriptwriter_output_cannot_pass_gate_when_truncated():
    """A truncated Scriptwriter response must fail loudly, never reach QC."""
    client = _client(generation_limits=SCRIPTWRITER_LIMITS)
    client.set_agent_context("Scriptwriter")
    truncated = _ok_payload(done_reason="length", content='{"narration": "The qu')

    with patch(
        "core.llm.urllib.request.urlopen",
        return_value=_mock_response(json.dumps(truncated).encode("utf-8")),
    ):
        with pytest.raises(LLMTruncatedError):
            client.chat_json("system", {"hello": "world"})

    assert client.last_metrics["status"] == "FAILED"
    assert "incomplete" in client.last_metrics["error"].lower()
