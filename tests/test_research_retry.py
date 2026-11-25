"""Regression tests for research-provider 429/5xx handling.

Job 20261116T162707Z saw OpenAlex return HTTP 429, which aborted the
entire presearch (Crossref was never tried), left zero candidate
sources, and pushed the Fact Checker to NEEDS_HUMAN_SOURCE_REVIEW.
Retries must be bounded, respect Retry-After, and never fabricate
success.
"""

import json
import random
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from integrations.research_engine import ResearchEngine, ResearchRateLimited


def _http_error(code, retry_after=None, url="https://api.openalex.org/works"):
    headers = {}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return urllib.error.HTTPError(url, code, "error", headers, None)


def _ok_response(payload):
    response = MagicMock()
    response.status = 200
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(payload).encode("utf-8")
    return response


def _engine(**overrides):
    config = {
        "timeout": 20,
        "max_retries": 2,
        "backoff_base": 1.0,
        "max_sleep": 8.0,
        "sleep": lambda _seconds: None,
        "rng": random.Random(1234),
    }
    config.update(overrides)
    return ResearchEngine(**config)


def test_429_retried_and_succeeds_with_retry_after_respected():
    sleeps = []
    engine = _engine(sleep=sleeps.append)

    good = _ok_response({"results": []})
    side_effect = [
        _http_error(429, retry_after=3),
        _http_error(429, retry_after=3),
        good,
    ]

    with patch("integrations.research_engine.urllib.request.urlopen",
               side_effect=side_effect) as mocked:
        result = engine._get_json("https://api.openalex.org/works?search=x")

    assert result == {"results": []}
    assert mocked.call_count == 3
    # Each sleep must honour the server-provided Retry-After exactly.
    assert sleeps == [3.0, 3.0]


def test_429_exhaustion_raises_rate_limited_with_details():
    sleeps = []
    engine = _engine(sleep=sleeps.append)

    with patch(
        "integrations.research_engine.urllib.request.urlopen",
        side_effect=_http_error(429, retry_after=2),
    ) as mocked:
        with pytest.raises(ResearchRateLimited) as excinfo:
            engine._get_json("https://api.openalex.org/works?search=x")

    assert mocked.call_count == 3  # 1 initial + 2 retries, never more
    assert sleeps == [2.0, 2.0]
    assert excinfo.value.status == 429
    assert excinfo.value.retry_after == 2.0
    assert "429" in str(excinfo.value)


def test_429_without_retry_after_uses_bounded_backoff():
    sleeps = []
    engine = _engine(sleep=sleeps.append, rng=random.Random(1234))

    with patch(
        "integrations.research_engine.urllib.request.urlopen",
        side_effect=_http_error(429),
    ):
        with pytest.raises(ResearchRateLimited):
            engine._get_json("https://api.openalex.org/works?search=x")

    # Exponential backoff with jitter, bounded by max_sleep, never zero.
    assert len(sleeps) == 2
    assert 1.0 <= sleeps[0] <= 1.5
    assert 2.0 <= sleeps[1] <= 2.5
    assert all(0 < s <= 8.5 for s in sleeps)


def test_non_429_4xx_is_not_retried():
    sleeps = []
    engine = _engine(sleep=sleeps.append)

    with patch(
        "integrations.research_engine.urllib.request.urlopen",
        side_effect=_http_error(404),
    ) as mocked:
        with pytest.raises(RuntimeError) as excinfo:
            engine._get_json("https://api.openalex.org/works?search=x")

    assert mocked.call_count == 1
    assert sleeps == []
    assert "404" in str(excinfo.value)
    assert not isinstance(excinfo.value, ResearchRateLimited)


def test_5xx_retried_but_capped():
    sleeps = []
    engine = _engine(sleep=sleeps.append, max_retries=2)

    with patch(
        "integrations.research_engine.urllib.request.urlopen",
        side_effect=_http_error(500),
    ) as mocked:
        with pytest.raises(RuntimeError) as excinfo:
            engine._get_json("https://api.openalex.org/works?search=x")

    assert mocked.call_count == 3  # capped, not infinite
    assert len(sleeps) == 2
    assert not isinstance(excinfo.value, ResearchRateLimited)


def test_one_provider_failing_does_not_sink_the_other():
    engine = _engine()

    def fake_search_openalex(query, limit=5):
        raise ResearchRateLimited("429 from openalex", status=429)

    def fake_search_crossref(query, limit=5):
        return [{"title": "Surviving crossref result", "doi": "10.1/x"}]

    engine.search_openalex = fake_search_openalex
    engine.search_crossref = fake_search_crossref

    result = engine.search("earthquakes", limit=5)

    assert result["crossref"] == [
        {"title": "Surviving crossref result", "doi": "10.1/x"}
    ]
    assert result["openalex"] == []
    assert "openalex" in result["provider_errors"]
    assert result["source_status"] == "candidate_not_checked"


def test_both_providers_failing_raises_summarized_error():
    engine = _engine()

    def boom(provider):
        def _inner(query, limit=5):
            raise ResearchRateLimited(f"429 from {provider}", status=429)

        return _inner

    engine.search_openalex = boom("openalex")
    engine.search_crossref = boom("crossref")

    with pytest.raises(RuntimeError) as excinfo:
        engine.search("earthquakes", limit=5)

    message = str(excinfo.value)
    assert "all providers" in message.lower()
    assert "openalex" in message
    assert "crossref" in message


def test_retry_after_http_date_is_parsed():
    from email.utils import formatdate
    import time as _time

    from integrations.research_engine import _parse_retry_after

    future = formatdate(_time.time() + 120, usegmt=True)
    parsed = _parse_retry_after(future)
    assert parsed is not None
    assert 100 < parsed <= 130
    assert _parse_retry_after("not-a-date") is None
    assert _parse_retry_after("5") == 5.0
    assert _parse_retry_after(None) is None


class _FailingResearchEngine:
    """Simulates a total literature-search failure (all providers 429)."""

    def search(self, query, limit=5):
        raise RuntimeError(
            "Literature search failed for all providers: "
            "openalex: Research API HTTP error 429; "
            "crossref: Research API HTTP error 429"
        )


def test_exhausted_retries_preserve_failed_status_and_gates():
    """With research unavailable, nothing may be fabricated or published."""
    from agents.researcher import Researcher
    from agents.fact_checker import FactChecker

    class FakeResearchLLM:
        def chat_json(self, prompt, payload):
            return json.dumps({
                "research_question": "Earthquake rupture mechanisms",
                "key_claims": [{"claim": "Earthquake rupture mechanisms"}],
                "uncertainty_notes": [],
            })

    class FakeFactCheckerLLM:
        def __init__(self):
            self.prompts = []

        def chat_json(self, prompt, payload):
            self.prompts.append(prompt)
            # The fact checker must not even reach evidence assessment
            # with zero eligible sources.
            if prompt == FactChecker.CLAIM_PROMPT:
                return json.dumps({
                    "claim_assessments": [{
                        "claim": "Earthquake rupture mechanisms",
                        "assessment": "ACCURATE",
                        "reason": "Mock assessment.",
                        "safe_wording": "",
                    }],
                    "issues": [],
                    "claims_that_must_not_be_used": [],
                    "safe_wording": [],
                })
            if prompt == FactChecker.EVIDENCE_PROMPT:
                raise AssertionError(
                    "EVIDENCE_PROMPT must not be called without sources"
                )
            raise AssertionError("Unexpected evaluator prompt")

    researcher = Researcher(
        llm=FakeResearchLLM(),
        demo=False,
        research_engine=_FailingResearchEngine(),
    )

    research = researcher.execute({
        "topic": "Earthquake rupture mechanisms",
        "idea": {"topic": "Earthquake rupture mechanisms"},
    })

    assert research["scholarly_search_status"] == "FAILED"
    assert research["scholarly_search_error"]
    # No sources, no verification reports, no invented abstracts/DOIs.
    assert research["scholarly_sources"] == []
    assert research["source_verification_reports"] == []
    assert research["evidence_map"] == []
    assert research["source_status"] == "candidate_not_checked"

    fact_llm = FakeFactCheckerLLM()
    fact = FactChecker(llm=fact_llm, demo=False).execute({
        "idea": {"topic": "Earthquake rupture mechanisms"},
        "research": research,
    })

    assert fact["verdict"] == "NEEDS_HUMAN_SOURCE_REVIEW"
    assert fact["source_review_required"] is True


def test_publishing_safeguards_remain_disabled():
    """auto_publish must stay disabled and human review mandatory."""
    import pathlib

    settings_path = (
        pathlib.Path(__file__).resolve().parent.parent
        / "config" / "settings.json"
    )
    safety = json.loads(settings_path.read_text(encoding="utf-8"))["safety"]

    assert safety["require_human_review_before_publish"] is True
    assert safety["auto_publish_enabled"] is False
    assert safety["require_sources"] is True
