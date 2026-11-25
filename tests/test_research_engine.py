from integrations.research_engine import ResearchEngine


def test_openalex_extracts_open_access_metadata(monkeypatch):
    engine = ResearchEngine()

    payload = {
        "results": [{
            "title": "Test Open Access Paper",
            "doi": "https://doi.org/10.1234/test",
            "open_access": {
                "is_oa": True,
                "oa_status": "gold",
                "oa_url": "https://example.org/article",
            },
            "best_oa_location": {
                "landing_page_url": "https://example.org/article",
                "pdf_url": "https://example.org/paper.pdf",
            },
            "locations": [
                {
                    "landing_page_url": "https://example.org/article",
                    "pdf_url": "https://example.org/paper.pdf",
                },
                {
                    "landing_page_url": "https://repository.org/paper",
                    "pdf_url": None,
                },
            ],
            "abstract_inverted_index": {
                "Earthquake": [0],
                "research": [1],
            },
        }]
    }

    monkeypatch.setattr(engine, "_get_json", lambda url: payload)

    results = engine.search_openalex("earthquake", limit=5)

    assert len(results) == 1
    source = results[0]

    assert source["is_oa"] is True
    assert source["oa_status"] == "gold"
    assert source["oa_url"] == "https://example.org/article"
    assert source["pdf_url"] == "https://example.org/paper.pdf"
    assert len(source["oa_locations"]) == 2

    # OA availability must never imply evidence verification.
    assert source["evidence_status"] == "NOT_YET_CHECKED"


def test_openalex_handles_missing_open_access_metadata(monkeypatch):
    engine = ResearchEngine()

    payload = {
        "results": [{
            "title": "Closed Access Paper",
            "doi": "10.1234/closed",
            "abstract_inverted_index": None,
        }]
    }

    monkeypatch.setattr(engine, "_get_json", lambda url: payload)

    results = engine.search_openalex("test", limit=5)

    assert len(results) == 1
    source = results[0]

    assert source["is_oa"] is False
    assert source["oa_status"] is None
    assert source["oa_url"] is None
    assert source["pdf_url"] is None
    assert source["oa_locations"] == []
    assert source["evidence_status"] == "NOT_YET_CHECKED"


def test_openalex_handles_malformed_location_metadata(monkeypatch):
    engine = ResearchEngine()

    payload = {
        "results": [{
            "title": "Malformed Location Paper",
            "open_access": "invalid",
            "best_oa_location": "invalid",
            "locations": "invalid",
        }]
    }

    monkeypatch.setattr(engine, "_get_json", lambda url: payload)

    results = engine.search_openalex("test", limit=5)

    assert len(results) == 1
    source = results[0]

    assert source["is_oa"] is False
    assert source["pdf_url"] is None
    assert source["oa_locations"] == []
