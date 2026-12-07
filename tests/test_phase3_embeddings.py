import gc
import json
import sys
from pathlib import Path

import chromadb
import pytest

from src.embed_store import (
    COLLECTION_NAME,
    EMBEDDING_DIMENSIONS,
    build_chroma_record_metadata,
    get_embedding_model,
    upsert_chunks_to_chroma,
)

ROOT = Path(__file__).resolve().parent.parent
CHROMA_DIR = ROOT / "artifacts" / "chroma_db"
PROCESSED_DIR = ROOT / "data" / "processed"


@pytest.fixture(scope="module")
def shared_model():
    return get_embedding_model()


def test_embedding_dimensions_and_no_pytorch(shared_model):
    vectors = list(shared_model.embed(["light friendship college comedy"]))
    assert len(vectors) == 1
    assert len(vectors[0]) == EMBEDDING_DIMENSIONS
    assert "torch" not in sys.modules
    assert "sentence_transformers" not in sys.modules


def test_insertion_persistence_and_metadata_without_inventing(shared_model, tmp_path):
    db_path = tmp_path / "chroma_persist"
    sample_chunks = [
        {
            "id": "m_1",
            "text": "Sample Hindi friendship road trip movie.",
            "metadata": {
                "title_id": "m_1",
                "type": "Movie",
                "language": "Hindi",
                "era": "2010s",
                "release_year": 2011,
                "runtime_min": 155.0,
                "certification_in": "UA",
                "intensity": "Light",
                "free_to_watch": False,
                "rating": 8.2,
            },
        },
        {
            "id": "tv_2",
            "text": "Sample Kannada mystery series with missing runtime and rating.",
            "metadata": {
                "title_id": "tv_2",
                "type": "Series",
                "language": "Kannada",
                "era": "2020s",
                "release_year": 2023,
                "certification_in": "Unknown",
                "intensity": "Medium",
                "free_to_watch": True,
            },
        },
    ]
    sample_lookup = {
        "m_1": {
            "title": "Zindagi Na Milegi Dobara",
            "genres": ["Drama", "Comedy"],
            "where_to_watch": [
                {"platform_group": "Netflix", "access_type": "Subscription"},
                {"platform_group": "Apple TV", "access_type": "Rent"},
            ],
        },
        "tv_2": {
            "title": "Mystery Series",
            "genres": [],
            "where_to_watch": [
                {"platform_group": "YouTube", "access_type": "Free with ads"},
            ],
        },
    }

    stats = upsert_chunks_to_chroma(
        chunks=sample_chunks,
        lookup_store=sample_lookup,
        chroma_dir=db_path,
        collection_name="test_persist_col",
        batch_size=1,
        model=shared_model,
    )
    assert stats["chunks_processed"] == 2
    assert stats["embeddings_generated"] == 2
    assert stats["embedding_dimensions"] == EMBEDDING_DIMENSIONS

    # Reopen from disk in a fresh client instance to verify persistence
    gc.collect()
    reopened_client = chromadb.PersistentClient(path=str(db_path))
    col = reopened_client.get_collection("test_persist_col")
    assert col.count() == 2

    res = col.get(ids=["m_1", "tv_2"], include=["metadatas", "documents", "embeddings"])
    meta_by_id = dict(zip(res["ids"], res["metadatas"]))
    assert meta_by_id["m_1"]["title"] == "Zindagi Na Milegi Dobara"
    assert meta_by_id["m_1"]["genres"] == "Drama, Comedy"
    assert meta_by_id["m_1"]["platform_group"] == "Netflix, Apple TV"
    assert meta_by_id["m_1"]["runtime_min"] == 155.0

    # Missing fields must not be invented; Unknown cert preserved
    assert meta_by_id["tv_2"]["certification_in"] == "Unknown"
    assert "runtime_min" not in meta_by_id["tv_2"]
    assert "rating" not in meta_by_id["tv_2"]
    assert "genres" not in meta_by_id["tv_2"]

    del reopened_client
    del col
    gc.collect()


def test_duplicate_prevention_and_empty_handling(shared_model, tmp_path):
    db_path = tmp_path / "chroma_dedup"
    chunks = [
        {"id": "m_10", "text": "Cozy family movie.", "metadata": {"title_id": "m_10"}},
        {"id": "m_10", "text": "Duplicate ID ignored.", "metadata": {"title_id": "m_10"}},
        {"id": "m_empty", "text": "   ", "metadata": {"title_id": "m_empty"}},
    ]

    first = upsert_chunks_to_chroma(
        chunks=chunks,
        chroma_dir=db_path,
        collection_name="test_dedup_col",
        model=shared_model,
    )
    second = upsert_chunks_to_chroma(
        chunks=[chunks[0]],
        chroma_dir=db_path,
        collection_name="test_dedup_col",
        model=shared_model,
    )
    empty_run = upsert_chunks_to_chroma(
        chunks=[],
        chroma_dir=db_path,
        collection_name="test_dedup_col",
        model=shared_model,
    )

    assert first["chunks_processed"] == 1
    assert first["skipped_empty"] == 1
    assert first["duplicates_skipped"] == 1
    assert second["collection_count"] == 1
    assert empty_run["chunks_processed"] == 0
    assert empty_run["collection_count"] == 1
    gc.collect()


def test_production_chroma_store_populated_and_queryable(shared_model):
    assert CHROMA_DIR.is_dir(), "Run `python -m src.embed_store` to build artifacts/chroma_db"
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    col = client.get_collection(COLLECTION_NAME)
    assert col.count() == 3000

    # Verify all 12 requested metadata fields on a known complete title
    rec = col.get(ids=["m_1726"], include=["metadatas", "documents", "embeddings"])
    assert len(rec["ids"]) == 1
    assert len(rec["embeddings"][0]) == EMBEDDING_DIMENSIONS
    meta = rec["metadatas"][0]
    for required_key in (
        "title_id",
        "title",
        "type",
        "language",
        "release_year",
        "genres",
        "era",
        "intensity",
        "rating",
        "runtime_min",
        "platform_group",
        "free_to_watch",
    ):
        assert required_key in meta, f"Missing metadata key {required_key}"

    # Verify semantic query retrieval from persisted DB
    q_vec = list(shared_model.embed(["superhero armored suit billionaire"]))[0].tolist()
    results = col.query(query_embeddings=[q_vec], n_results=5, include=["metadatas", "documents"])
    assert len(results["ids"][0]) == 5
    assert "m_1726" in results["ids"][0]
