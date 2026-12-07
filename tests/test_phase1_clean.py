import json
from pathlib import Path

from src.ingest_clean import load_and_clean_workbook

ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = ROOT / "data" / "processed"


def test_phase1_outputs_and_counts():
    datasets = load_and_clean_workbook(
        xlsx_path=ROOT / "data" / "movie_buddy_starter_3000.xlsx",
        output_dir=PROCESSED_DIR,
    )

    assert len(datasets["titles"]) == 3000
    assert len(datasets["where_to_watch"]) == 8886
    assert len(datasets["data_dictionary"]) == 46
    assert len(datasets["sources_and_credits"]) == 5

    for fname in (
        "titles.json",
        "where_to_watch.json",
        "data_dictionary.json",
        "sources_and_credits.json",
        "cleaning_summary.json",
    ):
        assert (PROCESSED_DIR / fname).is_file()


def test_phase1_cleaning_rules():
    titles = json.loads((PROCESSED_DIR / "titles.json").read_text(encoding="utf-8"))
    w2w = json.loads((PROCESSED_DIR / "where_to_watch.json").read_text(encoding="utf-8"))

    # Unique title_ids and type breakdown
    assert len({r["title_id"] for r in titles}) == 3000
    assert sum(1 for r in titles if r["type"] == "Movie") == 2477
    assert sum(1 for r in titles if r["type"] == "Series") == 523

    # EC-DATA-01 & EC-DATA-02: empty -> Unknown, whitespace stripped
    certs = [r["certification_in"] for r in titles]
    assert all(c and c == c.strip() for c in certs)
    assert certs.count("Unknown") == 1226

    # EC-DATA-03 & EC-DATA-06: clean types
    assert all(isinstance(r["release_year"], int) for r in titles)
    assert sum(1 for r in titles if r["free_to_watch"] is True) == 710
    assert sum(1 for r in titles if r["has_plot"] is True) == 3000

    # EC-DATA-08 & EC-DATA-09: Where to watch coverage and platform_group
    assert all(r["platform_group"] for r in w2w)
    assert all(r["region"] == "IN" for r in w2w)
    assert len({r["title_id"] for r in w2w}) == 3000
