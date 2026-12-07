import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from groq import APIConnectionError, AuthenticationError, RateLimitError

from src.generator import MovieBuddyGenerator, load_groq_config, verify_groq_connection
from src.retriever import MovieBuddyRetriever, RetrievalFilters


def _make_fake_response(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")],
        usage=SimpleNamespace(total_tokens=150),
    )


def _mock_httpx_request() -> httpx.Request:
    return httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


def _mock_httpx_response(status_code: int) -> httpx.Response:
    return httpx.Response(status_code=status_code, request=_mock_httpx_request())


@pytest.fixture(scope="module")
def retriever() -> MovieBuddyRetriever:
    return MovieBuddyRetriever()


def test_load_groq_config_from_env(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "GROQ_API_KEY=gsk_test_dummy_123\nGROQ_MODEL=openai/gpt-oss-120b\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    key, model = load_groq_config(env_path=env_file)
    assert key == "gsk_test_dummy_123"
    assert model == "openai/gpt-oss-120b"


def test_verify_groq_connection_mocked(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_dummy_123")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")

    mock_client = MagicMock()
    mock_client.models.list.return_value = SimpleNamespace(
        data=[SimpleNamespace(id="openai/gpt-oss-120b"), SimpleNamespace(id="llama-3.1-8b-instant")]
    )
    ok_res = verify_groq_connection(client=mock_client)
    assert ok_res["ok"] is True
    assert ok_res["model_available"] is True

    mock_client.models.list.return_value = SimpleNamespace(
        data=[SimpleNamespace(id="llama-3.1-8b-instant")]
    )
    missing_res = verify_groq_connection(client=mock_client)
    assert missing_res["ok"] is False
    assert missing_res["model_available"] is False


def test_recommend_grounded_and_rejects_hallucinated_titles(retriever, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_dummy_123")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-120b")

    retrieved = retriever.retrieve("Kannada comedy movies under 2 hours")
    valid_ids = [item["title_id"] for item in retrieved["results"]]
    assert len(valid_ids) == 5

    llm_payload = {
        "intro": "Here are light Kannada comedies under 2 hours.",
        "picks": [
            {"title_id": valid_ids[0], "why_it_matches": "Funny Kannada comedy under 2 hours."},
            {"title_id": "m_99999999", "why_it_matches": "Invented fake movie outside dataset."},
            {"title_id": valid_ids[0], "why_it_matches": "Duplicate should be skipped."},
            {"title_id": valid_ids[1], "why_it_matches": "Another genuine Kannada comedy."},
        ],
    }

    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _make_fake_response(
        f"```json\n{json.dumps(llm_payload)}\n```"
    )

    gen = MovieBuddyGenerator(retriever=retriever, client=mock_client, max_retries=0)
    out = gen.recommend("Kannada comedy movies under 2 hours")

    assert out["used_llm"] is True
    assert out["llm_fallback"] is False
    assert out["total_returned"] == 2
    returned_ids = [r["title_id"] for r in out["recommendations"]]
    assert returned_ids == [valid_ids[0], valid_ids[1]]
    assert "m_99999999" not in returned_ids
    for rec in out["recommendations"]:
        assert rec["title_id"] in retriever.lookup_store
        assert rec["tmdb_url"] == retriever.lookup_store[rec["title_id"]]["tmdb_url"]


def test_empty_retrieval_skips_groq_call(retriever, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_dummy_123")
    mock_client = MagicMock()

    gen = MovieBuddyGenerator(retriever=retriever, client=mock_client)
    out = gen.recommend(
        "Kannada comedy movies under 2 hours on Netflix",
    )

    assert out["total_returned"] == 0
    assert out["recommendations"] == []
    assert out["used_llm"] is False
    assert len(out["relaxation_suggestions"]) >= 1
    mock_client.chat.completions.create.assert_not_called()


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: RateLimitError("rate limit", response=_mock_httpx_response(429), body=None),
        lambda: AuthenticationError("bad key", response=_mock_httpx_response(401), body=None),
        lambda: APIConnectionError(request=_mock_httpx_request()),
    ],
)
def test_groq_errors_fallback_gracefully(retriever, monkeypatch, exc_factory):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_dummy_123")
    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = exc_factory()

    gen = MovieBuddyGenerator(retriever=retriever, client=mock_client, max_retries=0)
    out = gen.recommend("Movies similar to Iron Man")

    assert out["llm_fallback"] is True
    assert 1 <= out["total_returned"] <= 5
    assert out["error"] is not None
    assert "gsk_test_dummy_123" not in str(out)
    for rec in out["recommendations"]:
        assert rec["title_id"] in retriever.lookup_store


def test_malformed_llm_json_and_missing_key_fallback(retriever, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_dummy_123")
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = _make_fake_response("not valid json at all")

    gen = MovieBuddyGenerator(retriever=retriever, client=mock_client, max_retries=0)
    out = gen.recommend("Emotional movies about family")
    assert out["llm_fallback"] is True
    assert out["total_returned"] == 5

    # Missing API key handled cleanly without network call
    monkeypatch.setenv("GROQ_API_KEY", "")
    no_key_gen = MovieBuddyGenerator(retriever=retriever, client=None)
    no_key_out = no_key_gen.recommend(
        "Hindi friendship",
        filters=RetrievalFilters(languages=["Hindi"]),
    )
    assert no_key_out["llm_fallback"] is True
    assert no_key_out["used_llm"] is False
    assert 1 <= no_key_out["total_returned"] <= 5
