"""Phase 3: Generate ONNX embeddings with FastEmbed and persist to local ChromaDB."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import chromadb
from fastembed import TextEmbedding

DEFAULT_PROCESSED_DIR = Path("data/processed")
DEFAULT_CHROMA_DIR = Path("artifacts/chroma_db")
COLLECTION_NAME = "movie_buddy_titles"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIMENSIONS = 384
DEFAULT_BATCH_SIZE = 128


def get_embedding_model(model_name: str = EMBEDDING_MODEL) -> TextEmbedding:
    """Load the FastEmbed ONNX model, preferring cached local files when available."""
    try:
        return TextEmbedding(model_name=model_name, local_files_only=True)
    except Exception:
        return TextEmbedding(model_name=model_name)


def _dedup_join(values: list[str]) -> str | None:
    """Join unique non-empty strings in order; return None if empty."""
    seen: set[str] = set()
    ordered: list[str] = []
    for val in values:
        cleaned = str(val).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return ", ".join(ordered) if ordered else None


def build_chroma_record_metadata(
    chunk: dict[str, Any],
    lookup_record: dict[str, Any] | None = None,
) -> dict[str, str | int | float | bool]:
    """Assemble Chroma-safe scalar metadata without inventing missing values."""
    meta: dict[str, str | int | float | bool] = {}
    raw_meta = chunk.get("metadata") or {}

    for key, val in raw_meta.items():
        if val is not None and isinstance(val, (str, int, float, bool)):
            meta[key] = val

    if "title_id" not in meta and chunk.get("id"):
        meta["title_id"] = str(chunk["id"])

    if lookup_record:
        if lookup_record.get("title") and "title" not in meta:
            meta["title"] = str(lookup_record["title"])

        genres = lookup_record.get("genres") or []
        genres_str = _dedup_join(genres) if isinstance(genres, list) else None
        if genres_str:
            meta["genres"] = genres_str

        w2w_entries = lookup_record.get("where_to_watch") or []
        platforms = [
            entry["platform_group"]
            for entry in w2w_entries
            if isinstance(entry, dict) and entry.get("platform_group")
        ]
        platform_str = _dedup_join(platforms)
        if platform_str:
            meta["platform_group"] = platform_str

    return meta


def get_or_create_collection(
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    collection_name: str = COLLECTION_NAME,
) -> tuple[chromadb.ClientAPI, chromadb.Collection]:
    """Open persistent ChromaDB client and return the cosine-similarity collection."""
    chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_dir))
    collection = client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
    )
    return client, collection


def upsert_chunks_to_chroma(
    chunks: list[dict[str, Any]],
    lookup_store: dict[str, dict[str, Any]] | None = None,
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    collection_name: str = COLLECTION_NAME,
    batch_size: int = DEFAULT_BATCH_SIZE,
    model: TextEmbedding | None = None,
) -> dict[str, Any]:
    """Embed non-empty unique chunks in batches and upsert into persistent ChromaDB."""
    lookup_store = lookup_store or {}
    _, collection = get_or_create_collection(
        chroma_dir=chroma_dir, collection_name=collection_name
    )

    valid_items: list[tuple[str, str, dict[str, str | int | float | bool]]] = []
    seen_ids: set[str] = set()
    skipped_empty = 0
    duplicates_skipped = 0

    for chunk in chunks:
        cid = str(chunk.get("id") or "").strip()
        text = str(chunk.get("text") or "").strip()
        if not cid or not text:
            skipped_empty += 1
            continue
        if cid in seen_ids:
            duplicates_skipped += 1
            continue
        seen_ids.add(cid)
        meta = build_chroma_record_metadata(chunk, lookup_store.get(cid))
        valid_items.append((cid, text, meta))

    if not valid_items:
        return {
            "chunks_processed": 0,
            "skipped_empty": skipped_empty,
            "duplicates_skipped": duplicates_skipped,
            "embeddings_generated": 0,
            "embedding_dimensions": EMBEDDING_DIMENSIONS,
            "collection_name": collection_name,
            "collection_count": collection.count(),
            "chroma_dir": str(chroma_dir).replace("\\", "/"),
        }

    embedder = model or get_embedding_model()
    embeddings_generated = 0
    detected_dim = EMBEDDING_DIMENSIONS

    for start in range(0, len(valid_items), batch_size):
        batch = valid_items[start : start + batch_size]
        batch_ids = [item[0] for item in batch]
        batch_texts = [item[1] for item in batch]
        batch_metas = [item[2] for item in batch]

        vectors = [vec.tolist() for vec in embedder.embed(batch_texts)]
        if vectors:
            detected_dim = len(vectors[0])
        embeddings_generated += len(vectors)

        collection.upsert(
            ids=batch_ids,
            embeddings=vectors,
            documents=batch_texts,
            metadatas=batch_metas,
        )

    return {
        "chunks_processed": len(valid_items),
        "skipped_empty": skipped_empty,
        "duplicates_skipped": duplicates_skipped,
        "embeddings_generated": embeddings_generated,
        "embedding_dimensions": detected_dim,
        "collection_name": collection_name,
        "collection_count": collection.count(),
        "chroma_dir": str(chroma_dir).replace("\\", "/"),
    }


def build_vector_store(
    processed_dir: Path = DEFAULT_PROCESSED_DIR,
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    collection_name: str = COLLECTION_NAME,
    batch_size: int = DEFAULT_BATCH_SIZE,
    model: TextEmbedding | None = None,
) -> dict[str, Any]:
    """Read Phase 2 chunks + lookup_store and persist embeddings into ChromaDB."""
    chunks_path = processed_dir / "chunks.json"
    lookup_path = processed_dir / "lookup_store.json"

    chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
    lookup_store = (
        json.loads(lookup_path.read_text(encoding="utf-8"))
        if lookup_path.is_file()
        else {}
    )
    return upsert_chunks_to_chroma(
        chunks=chunks,
        lookup_store=lookup_store,
        chroma_dir=chroma_dir,
        collection_name=collection_name,
        batch_size=batch_size,
        model=model,
    )


def main() -> None:
    """Run Phase 3 offline embedding & ChromaDB persistence and print 3 sample records."""
    stats = build_vector_store()
    print("=== Phase 3 Embedding & ChromaDB Summary ===")
    print(json.dumps(stats, indent=2))

    _, collection = get_or_create_collection()
    sample = collection.get(
        ids=["m_1726", "m_687163", "tv_1434"],
        include=["documents", "metadatas", "embeddings"],
    )
    print("\n=== Sample Stored Records (3) ===")
    for idx, cid in enumerate(sample["ids"]):
        vec = sample["embeddings"][idx]
        preview = {
            "id": cid,
            "embedding_dim": len(vec),
            "embedding_preview": [round(float(x), 6) for x in vec[:5]],
            "metadata": sample["metadatas"][idx],
            "document_preview": sample["documents"][idx][:180] + "...",
        }
        print(json.dumps(preview, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
