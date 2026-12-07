import json
from pathlib import Path

from src.chunker import build_chunks_and_lookup

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"


def test_phase2_chunks_and_lookup_saved():
    chunks, lookup_store = build_chunks_and_lookup(processed_dir=PROCESSED_DIR)

    assert len(chunks) == 3000
    assert len(lookup_store) == 3000
    assert (PROCESSED_DIR / "chunks.json").is_file()
    assert (PROCESSED_DIR / "lookup_store.json").is_file()

    ids = [c["id"] for c in chunks]
    assert len(set(ids)) == 3000


def test_phase2_chunk_text_enrichment_and_metadata_types():
    chunks = json.loads((PROCESSED_DIR / "chunks.json").read_text(encoding="utf-8"))
    lookup_store = json.loads(
        (PROCESSED_DIR / "lookup_store.json").read_text(encoding="utf-8")
    )

    valid_types = (str, int, float, bool)
    for chunk in chunks:
        assert chunk["text"].strip()
        assert "Intensity:" in chunk["text"]
        assert "Watch with:" in chunk["text"]
        for key, val in chunk["metadata"].items():
            assert val is not None, f"None metadata found for {chunk['id']}.{key}"
            assert isinstance(val, valid_types), f"Bad type for {key}: {type(val)}"

    # Verify total joined Where to watch rows across lookup_store
    total_w2w = sum(len(rec["where_to_watch"]) for rec in lookup_store.values())
    assert total_w2w == 8886
    assert all(len(rec["where_to_watch"]) >= 1 for rec in lookup_store.values())
