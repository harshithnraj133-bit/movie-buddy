"""Phase 1: Load and clean all sheets from movie_buddy_starter_3000.xlsx."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import openpyxl

DEFAULT_XLSX_PATH = Path("data/movie_buddy_starter_3000.xlsx")
DEFAULT_OUTPUT_DIR = Path("data/processed")


def _clean_str(value: Any) -> str | None:
    """Return a trimmed string, or None when empty."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _clean_int(value: Any) -> int | None:
    """Cast numeric values (including Excel float strings) to int."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return int(round(float(value)))


def _clean_float(value: Any) -> float | None:
    """Cast numeric values to float."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return float(value)


def _clean_bool(value: Any) -> bool:
    """Normalize Excel booleans, 0/1 ints, and boolean strings."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(int(value))
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return False


def _clean_certification(value: Any) -> str:
    """Normalize India certificates; empty values strictly become 'Unknown'."""
    text = _clean_str(value)
    return text if text is not None else "Unknown"


def _split_csv_list(value: Any) -> list[str]:
    """Split comma-separated metadata into a list of trimmed non-empty strings."""
    text = _clean_str(value)
    if text is None:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def _iter_non_empty_rows(ws: Any) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Extract header and non-empty data rows from an openpyxl read-only worksheet."""
    rows_iter = ws.iter_rows(values_only=True)
    raw_header = next(rows_iter, None)
    if raw_header is None:
        return [], []
    header = [str(col).strip() for col in raw_header]
    data_rows = [
        row
        for row in rows_iter
        if any(cell is not None and str(cell).strip() != "" for cell in row)
    ]
    return header, data_rows


def _row_to_dict(header: list[str], row: tuple[Any, ...]) -> dict[str, Any]:
    """Map a worksheet row tuple onto header keys."""
    return {
        col: row[idx] if idx < len(row) else None
        for idx, col in enumerate(header)
    }


def clean_titles(header: list[str], rows: list[tuple[Any, ...]]) -> list[dict[str, Any]]:
    """Clean the Titles sheet according to the Data dictionary."""
    int_cols = ("release_year", "seasons", "episodes", "vote_count")
    float_cols = ("runtime_min", "binge_hours", "rating", "popularity")
    list_cols = (
        "genres",
        "keywords",
        "mood",
        "themes",
        "watch_with",
        "content_notes",
        "streaming_in",
    )
    str_cols = (
        "title_id",
        "type",
        "title",
        "original_title",
        "language",
        "industry",
        "origin_country",
        "era",
        "length_bucket",
        "status",
        "intensity",
        "hook",
        "overview",
        "director_or_creator",
        "top_cast",
        "watch_page_url",
        "poster_url",
        "tmdb_url",
        "imdb_url",
        "search_text",
        "data_as_of",
    )

    cleaned: list[dict[str, Any]] = []
    for raw_row in rows:
        record = _row_to_dict(header, raw_row)
        item: dict[str, Any] = {}
        for col in str_cols:
            item[col] = _clean_str(record.get(col))
        for col in int_cols:
            item[col] = _clean_int(record.get(col))
        for col in float_cols:
            item[col] = _clean_float(record.get(col))
        for col in list_cols:
            item[col] = _split_csv_list(record.get(col))

        item["certification_in"] = _clean_certification(record.get("certification_in"))
        item["free_to_watch"] = _clean_bool(record.get("free_to_watch"))
        item["has_plot"] = _clean_bool(record.get("has_plot"))
        cleaned.append(item)
    return cleaned


def clean_where_to_watch(
    header: list[str], rows: list[tuple[Any, ...]]
) -> list[dict[str, Any]]:
    """Clean the Where to watch sheet, preserving platform_group for filtering/display."""
    cleaned: list[dict[str, Any]] = []
    for raw_row in rows:
        record = _row_to_dict(header, raw_row)
        cleaned.append(
            {
                "title_id": _clean_str(record.get("title_id")),
                "title": _clean_str(record.get("title")),
                "platform": _clean_str(record.get("platform")),
                "platform_group": _clean_str(record.get("platform_group")),
                "access_type": _clean_str(record.get("access_type")),
                "region": _clean_str(record.get("region")),
                "as_of": _clean_str(record.get("as_of")),
            }
        )
    return cleaned


def clean_generic_sheet(
    header: list[str], rows: list[tuple[Any, ...]]
) -> list[dict[str, Any]]:
    """Clean reference sheets (Data dictionary, Sources and credits) by trimming strings."""
    cleaned: list[dict[str, Any]] = []
    for raw_row in rows:
        record = _row_to_dict(header, raw_row)
        cleaned.append({col: _clean_str(val) for col, val in record.items()})
    return cleaned


def _write_json(path: Path, payload: Any) -> None:
    """Write UTF-8 JSON with readable indentation."""
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def load_and_clean_workbook(
    xlsx_path: Path = DEFAULT_XLSX_PATH,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> dict[str, list[dict[str, Any]]]:
    """Load all 4 workbook sheets, clean them per Data dictionary, and save to data/processed."""
    output_dir.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        t_hdr, t_rows = _iter_non_empty_rows(wb["Titles"])
        w_hdr, w_rows = _iter_non_empty_rows(wb["Where to watch"])
        d_hdr, d_rows = _iter_non_empty_rows(wb["Data dictionary"])
        s_hdr, s_rows = _iter_non_empty_rows(wb["Sources and credits"])
    finally:
        wb.close()

    datasets = {
        "titles": clean_titles(t_hdr, t_rows),
        "where_to_watch": clean_where_to_watch(w_hdr, w_rows),
        "data_dictionary": clean_generic_sheet(d_hdr, d_rows),
        "sources_and_credits": clean_generic_sheet(s_hdr, s_rows),
    }

    _write_json(output_dir / "titles.json", datasets["titles"])
    _write_json(output_dir / "where_to_watch.json", datasets["where_to_watch"])
    _write_json(output_dir / "data_dictionary.json", datasets["data_dictionary"])
    _write_json(
        output_dir / "sources_and_credits.json", datasets["sources_and_credits"]
    )

    summary = {
        "source_file": str(xlsx_path).replace("\\", "/"),
        "row_counts": {name: len(rows) for name, rows in datasets.items()},
        "titles_breakdown": {
            "movies": sum(1 for r in datasets["titles"] if r["type"] == "Movie"),
            "series": sum(1 for r in datasets["titles"] if r["type"] == "Series"),
            "unknown_certification": sum(
                1 for r in datasets["titles"] if r["certification_in"] == "Unknown"
            ),
            "free_to_watch_true": sum(
                1 for r in datasets["titles"] if r["free_to_watch"]
            ),
            "has_plot_true": sum(1 for r in datasets["titles"] if r["has_plot"]),
        },
        "where_to_watch_distinct_titles": len(
            {r["title_id"] for r in datasets["where_to_watch"]}
        ),
    }
    _write_json(output_dir / "cleaning_summary.json", summary)
    return datasets


def main() -> None:
    """Run Phase 1 cleaning from CLI and print row counts and sample rows."""
    datasets = load_and_clean_workbook()
    print("=== Phase 1 Row Counts ===")
    for name, rows in datasets.items():
        print(f"{name}: {len(rows)} rows")
    print("\n=== Sample Cleaned Titles (first 3) ===")
    for row in datasets["titles"][:3]:
        print(json.dumps(row, ensure_ascii=False))
    print("\n=== Sample Cleaned Where to watch (first 3) ===")
    for row in datasets["where_to_watch"][:3]:
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
