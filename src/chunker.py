"""Phase 2: Build enriched 1-per-title chunks and joined lookup store."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

DEFAULT_PROCESSED_DIR = Path("data/processed")

SCALAR_METADATA_KEYS = (
    "title_id",
    "type",
    "language",
    "industry",
    "era",
    "release_year",
    "runtime_min",
    "length_bucket",
    "seasons",
    "binge_hours",
    "certification_in",
    "intensity",
    "free_to_watch",
    "rating",
    "vote_count",
    "popularity",
)


def _fallback_base_text(title_row: dict[str, Any]) -> str:
    """Construct base text if search_text is ever missing."""
    parts = [
        f"{title_row.get('title') or ''} ({title_row.get('release_year') or ''}).".strip(),
        f"{title_row.get('language') or ''} {title_row.get('type') or ''}.".strip(),
    ]
    if title_row.get("genres"):
        parts.append(f"Genres: {', '.join(title_row['genres'])}.")
    if title_row.get("keywords"):
        parts.append(f"Keywords: {', '.join(title_row['keywords'])}.")
    if title_row.get("hook"):
        parts.append(str(title_row["hook"]))
    if title_row.get("overview"):
        parts.append(str(title_row["overview"]))
    return " ".join(p for p in parts if p)


def build_chunk_text(title_row: dict[str, Any]) -> str:
    """Build enriched embedding text for one title without duplicating raw fields needlessly."""
    base = (title_row.get("search_text") or "").strip() or _fallback_base_text(title_row)
    additions: list[str] = []

    if title_row.get("mood"):
        additions.append(f"Mood: {', '.join(title_row['mood'])}.")
    if title_row.get("themes"):
        additions.append(f"Themes: {', '.join(title_row['themes'])}.")
    if title_row.get("intensity"):
        additions.append(f"Intensity: {title_row['intensity']}.")
    if title_row.get("watch_with"):
        additions.append(f"Watch with: {', '.join(title_row['watch_with'])}.")
    if title_row.get("director_or_creator"):
        additions.append(f"Director/Creator: {title_row['director_or_creator']}.")
    if title_row.get("top_cast"):
        additions.append(f"Cast: {title_row['top_cast']}.")

    return f"{base} {' '.join(additions)}".strip() if additions else base


def build_chroma_metadata(title_row: dict[str, Any]) -> dict[str, str | int | float | bool]:
    """Extract Chroma-compatible scalar metadata (str, int, float, bool; no None)."""
    metadata: dict[str, str | int | float | bool] = {}
    for key in SCALAR_METADATA_KEYS:
        val = title_row.get(key)
        if val is not None:
            metadata[key] = val
    return metadata


def build_chunks_and_lookup(
    processed_dir: Path = DEFAULT_PROCESSED_DIR,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Generate 3,000 enriched chunks and a joined lookup store in data/processed."""
    titles = json.loads((processed_dir / "titles.json").read_text(encoding="utf-8"))
    w2w_rows = json.loads(
        (processed_dir / "where_to_watch.json").read_text(encoding="utf-8")
    )

    w2w_by_title: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in w2w_rows:
        w2w_by_title[row["title_id"]].append(
            {
                "platform_group": row["platform_group"],
                "access_type": row["access_type"],
                "region": row["region"],
                "as_of": row["as_of"],
            }
        )

    chunks: list[dict[str, Any]] = []
    lookup_store: dict[str, dict[str, Any]] = {}

    for title_row in titles:
        tid = title_row["title_id"]
        chunks.append(
            {
                "id": tid,
                "text": build_chunk_text(title_row),
                "metadata": build_chroma_metadata(title_row),
            }
        )
        record = dict(title_row)
        record["where_to_watch"] = w2w_by_title.get(tid, [])
        lookup_store[tid] = record

    (processed_dir / "chunks.json").write_text(
        json.dumps(chunks, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (processed_dir / "lookup_store.json").write_text(
        json.dumps(lookup_store, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return chunks, lookup_store


def main() -> None:
    """Run Phase 2 chunking and print summary + 2 sample chunks."""
    chunks, lookup_store = build_chunks_and_lookup()
    word_counts = [len(c["text"].split()) for c in chunks]
    print(f"Total chunks: {len(chunks)}")
    print(f"Total lookup_store entries: {len(lookup_store)}")
    print(
        f"Chunk word counts -> min: {min(word_counts)}, "
        f"median: {sorted(word_counts)[len(word_counts)//2]}, "
        f"max: {max(word_counts)}"
    )
    print("\n=== Sample Chunk 1 (Movie) ===")
    print(json.dumps(chunks[0], ensure_ascii=False, indent=2))
    series_chunk = next(c for c in chunks if c["metadata"].get("type") == "Series")
    print("\n=== Sample Chunk 2 (Series) ===")
    print(json.dumps(series_chunk, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
