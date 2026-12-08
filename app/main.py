"""Phase 6: FastAPI backend connecting Phase 4 retriever and Phase 5 Groq generator."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from src.generator import MovieBuddyGenerator
from src.retriever import MAX_RESULTS, MovieBuddyRetriever, parse_query

FRONTEND_DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"


class ChatRequest(BaseModel):
    """Validated user chat request."""

    query: str = Field(..., min_length=1, max_length=1000)
    max_results: int = Field(default=MAX_RESULTS, ge=1, le=MAX_RESULTS)

    @field_validator("query")
    @classmethod
    def query_must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Query must not be empty or whitespace.")
        return cleaned


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize singleton retriever and generator once at startup."""
    if not hasattr(app.state, "retriever"):
        app.state.retriever = MovieBuddyRetriever()
    if not hasattr(app.state, "generator"):
        app.state.generator = MovieBuddyGenerator(retriever=app.state.retriever)
    yield


app = FastAPI(
    title="Movie Buddy API",
    description="Vibe-based movie and series finder for India",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health(request: Request) -> dict[str, Any]:
    """Lightweight health check endpoint for Render and monitoring."""
    retriever: MovieBuddyRetriever | None = getattr(request.app.state, "retriever", None)
    titles_count = len(retriever.lookup_store) if retriever is not None else 0
    return {
        "status": "ok",
        "service": "movie-buddy",
        "titles_indexed": titles_count,
    }


@app.post("/chat")
def chat(payload: ChatRequest, request: Request) -> dict[str, Any]:
    """Accept a user query and return grounded recommendations, explanations, filters, and availability."""
    generator: MovieBuddyGenerator | None = getattr(request.app.state, "generator", None)
    if generator is None:
        raise HTTPException(status_code=503, detail="Recommendation service is not initialized.")

    try:
        result = generator.recommend(query=payload.query, max_results=payload.max_results)
        applied_filters = asdict(parse_query(payload.query))
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred while processing your request.",
        )

    return {
        "query": result["query"],
        "intro": result["intro"],
        "applied_filters": applied_filters,
        "recommendations": result["recommendations"],
        "total_returned": result["total_returned"],
        "relaxation_suggestions": result.get("relaxation_suggestions", []),
        "used_llm": result.get("used_llm", False),
        "llm_fallback": result.get("llm_fallback", False),
        "model": result.get("model"),
        "error": result.get("error"),
    }


def _resolve_frontend_file(relative_path: str) -> Path | None:
    """Resolve a static file safely inside frontend/dist without allowing path traversal."""
    if not FRONTEND_DIST_DIR.is_dir():
        return None
    base = FRONTEND_DIST_DIR.resolve()
    candidate = (base / relative_path.lstrip("/")).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


if (FRONTEND_DIST_DIR / "assets").is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")),
        name="frontend-assets",
    )


@app.get("/", include_in_schema=False)
def serve_root():
    """Serve the built React/Vite frontend at the root URL."""
    index_file = _resolve_frontend_file("index.html")
    if index_file is not None:
        return FileResponse(index_file)
    return JSONResponse(
        status_code=503,
        content={"detail": "Frontend build not found. Run npm run build inside frontend/."},
    )


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend_files(full_path: str):
    """Serve static public files (posters.json, catalog_rows.json, images) or SPA fallback."""
    target = _resolve_frontend_file(full_path)
    if target is not None:
        return FileResponse(target)
    index_file = _resolve_frontend_file("index.html")
    if index_file is not None:
        return FileResponse(index_file)
    raise HTTPException(status_code=404, detail="Not Found")
