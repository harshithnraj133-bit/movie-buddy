from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import ValidationError

from app.main import (
    ChatRequest,
    _resolve_frontend_file,
    app,
    chat,
    health,
    serve_frontend_files,
    serve_root,
)


def _sample_recommendation() -> dict:
    return {
        "title_id": "m_1726",
        "title": "Iron Man",
        "type": "Movie",
        "release_year": 2008,
        "language": "English",
        "runtime_min": 126.0,
        "seasons": None,
        "rating": 7.7,
        "certification_in": "UA",
        "hook": "Heroes aren't born. They're built.",
        "overview": "After being held captive in an Afghan cave, billionaire engineer Tony Stark creates a unique weaponized suit of armor to fight evil.",
        "genres": ["Action", "Science Fiction", "Adventure"],
        "mood": ["Epic"],
        "themes": ["Superheroes"],
        "intensity": "Medium",
        "similarity_score": 0.85,
        "why_it_matches": "Matches your superhero action vibe.",
        "streaming_availability": [
            {
                "platform_group": "JioHotstar",
                "access_type": "Subscription",
                "as_of": "2026-11-21",
            }
        ],
        "platform_information": ["JioHotstar"],
        "access_type": ["Subscription"],
        "availability_check_date": "2026-11-21",
        "tmdb_url": "https://www.themoviedb.org/movie/1726",
    }


def _fake_request(mock_generator: MagicMock) -> SimpleNamespace:
    mock_retriever = MagicMock()
    mock_retriever.lookup_store = {"m_1726": {}}
    app.state.retriever = mock_retriever
    app.state.generator = mock_generator
    return SimpleNamespace(app=app)


def test_health_endpoint():
    req = _fake_request(MagicMock())
    data = health(req)
    assert data["status"] == "ok"
    assert data["service"] == "movie-buddy"
    assert data["titles_indexed"] == 1


def test_chat_endpoint_returns_recommendations_filters_and_availability():
    mock_gen = MagicMock()
    mock_gen.recommend.return_value = {
        "query": "Kannada comedy movies under 2 hours",
        "intro": "Here is a verified pick.",
        "recommendations": [_sample_recommendation()],
        "total_returned": 1,
        "relaxation_suggestions": [],
        "used_llm": True,
        "llm_fallback": False,
        "model": "openai/gpt-oss-120b",
        "error": None,
    }
    req = _fake_request(mock_gen)

    body = chat(ChatRequest(query="Kannada comedy movies under 2 hours"), req)
    assert body["total_returned"] == 1
    assert body["applied_filters"]["languages"] == ["Kannada"]
    assert body["applied_filters"]["max_runtime_min"] == 120.0
    rec = body["recommendations"][0]
    assert rec["title_id"] == "m_1726"
    assert rec["why_it_matches"]
    assert rec["streaming_availability"][0]["platform_group"] == "JioHotstar"
    assert rec["availability_check_date"] == "2026-11-21"
    mock_gen.recommend.assert_called_once_with(
        query="Kannada comedy movies under 2 hours", max_results=5
    )


def test_chat_endpoint_rejects_invalid_and_blank_queries():
    for bad_payload in (
        {},
        {"query": ""},
        {"query": "   "},
        {"query": "x" * 1001},
        {"query": "ok", "max_results": 9},
    ):
        with pytest.raises(ValidationError):
            ChatRequest(**bad_payload)


def test_chat_endpoint_handles_internal_errors_safely():
    mock_gen = MagicMock()
    mock_gen.recommend.side_effect = RuntimeError("secret_key_should_not_leak")
    req = _fake_request(mock_gen)

    with pytest.raises(HTTPException) as exc_info:
        chat(ChatRequest(query="light comedy"), req)
    assert exc_info.value.status_code == 500
    assert "secret_key_should_not_leak" not in str(exc_info.value.detail)
    assert exc_info.value.detail == "An unexpected error occurred while processing your request."


def test_root_and_static_frontend_serving():
    root_resp = serve_root()
    assert isinstance(root_resp, FileResponse)
    assert root_resp.path.name == "index.html"

    posters_resp = serve_frontend_files("posters.json")
    assert isinstance(posters_resp, FileResponse)
    assert posters_resp.path.name == "posters.json"

    rows_resp = serve_frontend_files("catalog_rows.json")
    assert isinstance(rows_resp, FileResponse)
    assert rows_resp.path.name == "catalog_rows.json"

    # Path traversal outside frontend/dist must never resolve .env
    assert _resolve_frontend_file("../.env") is None
    assert _resolve_frontend_file("../../.env") is None
