"""Phase 5: Grounded recommendation generation using Groq Python SDK and Phase 4 retriever."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from groq import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    Groq,
    RateLimitError,
)

from src.retriever import MAX_RESULTS, MovieBuddyRetriever, RetrievalFilters

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
MAX_COMPLETION_TOKENS = 700
REQUEST_TIMEOUT_SECONDS = 15.0

SYSTEM_PROMPT = """You are Movie Buddy, a grounded movie and series recommender for India.
Rules you MUST follow:
1. Recommend ONLY from the provided JSON candidates. Never mention or invent any title outside the candidates.
2. Never invent or alter years, languages, runtimes, seasons, ratings, certifications, platforms, access types, or URLs.
3. Describe plots strictly using the provided hook and overview. Never reveal plot twists or endings (no spoilers).
4. If certification_in is "Unknown", keep it as "Unknown" (never claim it is safe or unsafe).
5. Return valid JSON ONLY with this exact schema:
{
  "intro": "One short friendly sentence introducing the picks.",
  "picks": [
    {
      "title_id": "exact title_id from candidates",
      "why_it_matches": "1-2 concise, spoiler-free sentences explaining why this title fits the user's request."
    }
  ]
}
Return at most 5 picks."""


def load_groq_config(env_path: Path | None = None) -> tuple[str, str]:
    """Load GROQ_API_KEY and GROQ_MODEL from .env / environment without exposing the key."""
    if env_path is not None:
        load_dotenv(dotenv_path=env_path, override=False)
    else:
        load_dotenv(override=False)

    api_key = (os.getenv("GROQ_API_KEY") or "").strip()
    model = (os.getenv("GROQ_MODEL") or DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL
    return api_key, model


def verify_groq_connection(
    client: Groq | None = None,
    env_path: Path | None = None,
) -> dict[str, Any]:
    """Verify Groq API connectivity and configured model availability without printing secrets."""
    api_key, model = load_groq_config(env_path=env_path)
    if not api_key and client is None:
        return {
            "ok": False,
            "model": model,
            "model_available": False,
            "error": "GROQ_API_KEY is not configured.",
        }

    groq_client = client or Groq(api_key=api_key, timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        models_resp = groq_client.models.list()
        available_ids = [m.id for m in (models_resp.data or [])]
        return {
            "ok": model in available_ids,
            "model": model,
            "model_available": model in available_ids,
            "total_models": len(available_ids),
            "error": None if model in available_ids else f"Model '{model}' not listed by Groq API.",
        }
    except (AuthenticationError, RateLimitError, APIConnectionError, APITimeoutError, APIError) as exc:
        return {
            "ok": False,
            "model": model,
            "model_available": False,
            "error": f"{type(exc).__name__}: failed to verify Groq connection.",
        }


def _strip_code_fences(raw_text: str) -> str:
    """Remove optional markdown code fences around JSON output."""
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _extract_json_payload(raw_text: str) -> dict[str, Any] | None:
    """Parse JSON safely from LLM text output."""
    cleaned = _strip_code_fences(raw_text)
    if not cleaned:
        return None
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def _compact_candidate_for_llm(item: dict[str, Any]) -> dict[str, Any]:
    """Send only compact, necessary fields to Groq to minimize token usage."""
    return {
        "title_id": item["title_id"],
        "title": item["title"],
        "type": item["type"],
        "release_year": item["release_year"],
        "language": item["language"],
        "runtime_min": item["runtime_min"],
        "seasons": item["seasons"],
        "rating": item["rating"],
        "certification_in": item["certification_in"],
        "genres": item["genres"],
        "mood": item["mood"],
        "themes": item["themes"],
        "intensity": item["intensity"],
        "hook": item["hook"],
        "overview": item["overview"],
        "streaming_availability": item["streaming_availability"],
    }


def _build_card_from_retrieved(
    item: dict[str, Any],
    why_it_matches: str | None = None,
) -> dict[str, Any]:
    """Build final recommendation card strictly from verified Phase 4 retrieval fields."""
    card = dict(item)
    if why_it_matches and why_it_matches.strip():
        card["why_it_matches"] = why_it_matches.strip()
    return card


class MovieBuddyGenerator:
    """Connects Phase 4 MovieBuddyRetriever to Groq LLM for grounded recommendations."""

    def __init__(
        self,
        retriever: MovieBuddyRetriever | None = None,
        client: Groq | None = None,
        model: str | None = None,
        env_path: Path | None = None,
        max_retries: int = 1,
    ) -> None:
        self.retriever = retriever or MovieBuddyRetriever()
        api_key, configured_model = load_groq_config(env_path=env_path)
        self.model = model or configured_model
        self.max_retries = max_retries
        self.api_key_configured = bool(api_key)
        self.client = client or (
            Groq(api_key=api_key, timeout=REQUEST_TIMEOUT_SECONDS) if api_key else None
        )

    def _call_groq(self, query: str, candidates: list[dict[str, Any]]) -> str:
        """Invoke Groq chat completions with credit-efficient token limits and single retry."""
        if self.client is None:
            raise ValueError("GROQ_API_KEY is missing from environment.")

        compact = [_compact_candidate_for_llm(c) for c in candidates[:MAX_RESULTS]]
        user_payload = json.dumps(
            {"user_query": query, "candidates": compact},
            ensure_ascii=False,
        )

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_payload},
            ],
            "temperature": 0.2,
            "max_completion_tokens": MAX_COMPLETION_TOKENS,
        }
        if "gpt-oss" in self.model:
            kwargs["reasoning_effort"] = "low"

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.client.chat.completions.create(**kwargs)
                return (resp.choices[0].message.content or "").strip()
            except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(0.5)
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def recommend(
        self,
        query: str,
        filters: RetrievalFilters | None = None,
        max_results: int = MAX_RESULTS,
    ) -> dict[str, Any]:
        """Retrieve up to 5 dataset matches and generate grounded recommendations via Groq."""
        cap = min(max(1, max_results), MAX_RESULTS)
        retrieved = self.retriever.retrieve(query=query, filters=filters, max_results=cap)
        candidates = retrieved.get("results") or []

        # Empty retrieval fast-path: spend zero Groq credits
        if not candidates:
            return {
                "query": retrieved["query"],
                "intro": retrieved["message"],
                "recommendations": [],
                "total_returned": 0,
                "relaxation_suggestions": retrieved.get("relaxation_suggestions", []),
                "used_llm": False,
                "llm_fallback": False,
                "model": self.model,
                "error": None,
            }

        by_id = {item["title_id"]: item for item in candidates}

        try:
            raw_output = self._call_groq(retrieved["query"], candidates)
        except ValueError as exc:
            return {
                "query": retrieved["query"],
                "intro": "Showing verified dataset matches (Groq API key not configured).",
                "recommendations": [_build_card_from_retrieved(c) for c in candidates[:cap]],
                "total_returned": min(len(candidates), cap),
                "relaxation_suggestions": [],
                "used_llm": False,
                "llm_fallback": True,
                "model": self.model,
                "error": str(exc),
            }
        except RateLimitError:
            return {
                "query": retrieved["query"],
                "intro": "Showing verified dataset matches (Groq rate limit reached; try again shortly).",
                "recommendations": [_build_card_from_retrieved(c) for c in candidates[:cap]],
                "total_returned": min(len(candidates), cap),
                "relaxation_suggestions": [],
                "used_llm": False,
                "llm_fallback": True,
                "model": self.model,
                "error": "RateLimitError: Groq free-tier rate limit reached.",
            }
        except (AuthenticationError, APITimeoutError, APIConnectionError, APIError) as exc:
            return {
                "query": retrieved["query"],
                "intro": "Showing verified dataset matches (Groq API temporarily unavailable).",
                "recommendations": [_build_card_from_retrieved(c) for c in candidates[:cap]],
                "total_returned": min(len(candidates), cap),
                "relaxation_suggestions": [],
                "used_llm": False,
                "llm_fallback": True,
                "model": self.model,
                "error": f"{type(exc).__name__}: Groq request failed.",
            }

        parsed = _extract_json_payload(raw_output)
        if not parsed or not isinstance(parsed.get("picks"), list):
            return {
                "query": retrieved["query"],
                "intro": "Here are the best verified matches from the 3,000-title catalog.",
                "recommendations": [_build_card_from_retrieved(c) for c in candidates[:cap]],
                "total_returned": min(len(candidates), cap),
                "relaxation_suggestions": [],
                "used_llm": True,
                "llm_fallback": True,
                "model": self.model,
                "error": "Malformed LLM JSON output; used verified dataset formatting.",
            }

        # Strict grounding gate: accept ONLY title_ids present in Phase 4 retrieved candidates
        grounded_recs: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for pick in parsed["picks"]:
            if not isinstance(pick, dict):
                continue
            tid = str(pick.get("title_id") or "").strip()
            if tid not in by_id or tid in seen_ids:
                continue
            seen_ids.add(tid)
            grounded_recs.append(
                _build_card_from_retrieved(
                    by_id[tid],
                    why_it_matches=str(pick.get("why_it_matches") or ""),
                )
            )
            if len(grounded_recs) >= cap:
                break

        # If LLM dropped valid retrieved items or returned none valid, fall back cleanly
        if not grounded_recs:
            grounded_recs = [_build_card_from_retrieved(c) for c in candidates[:cap]]

        intro = str(parsed.get("intro") or "").strip() or (
            f"Here are {len(grounded_recs)} verified picks from the Movie Buddy catalog."
        )
        return {
            "query": retrieved["query"],
            "intro": intro,
            "recommendations": grounded_recs,
            "total_returned": len(grounded_recs),
            "relaxation_suggestions": [],
            "used_llm": True,
            "llm_fallback": False,
            "model": self.model,
            "error": None,
        }


def main() -> None:
    """Verify Groq connectivity and run one credit-efficient live sample query."""
    status = verify_groq_connection()
    print("=== Groq Connection Check ===")
    print(json.dumps(status, indent=2))
    if not status["ok"]:
        return

    generator = MovieBuddyGenerator()
    result = generator.recommend("Kannada comedy movies under 2 hours")
    print("\n=== Live Sample Recommendation ===")
    print("Intro:", result["intro"])
    print("Total returned:", result["total_returned"], "| used_llm:", result["used_llm"])
    for idx, rec in enumerate(result["recommendations"], start=1):
        print(
            f"  {idx}. {rec['title']} ({rec['release_year']}, {rec['language']}) "
            f"- {rec['why_it_matches']} | Platforms: {rec['platform_information']} "
            f"({rec['availability_check_date']})"
        )


if __name__ == "__main__":
    main()
