import pytest

from src.retriever import MovieBuddyRetriever, RetrievalFilters, parse_query

REQUIRED_OUTPUT_KEYS = {
    "title_id",
    "title",
    "type",
    "release_year",
    "language",
    "runtime_min",
    "seasons",
    "rating",
    "certification_in",
    "hook",
    "overview",
    "genres",
    "similarity_score",
    "why_it_matches",
    "streaming_availability",
    "platform_information",
    "access_type",
    "availability_check_date",
    "tmdb_url",
}


@pytest.fixture(scope="module")
def retriever() -> MovieBuddyRetriever:
    return MovieBuddyRetriever()


def _assert_valid_dataset_results(retriever: MovieBuddyRetriever, out: dict):
    results = out["results"]
    assert len(results) <= 5
    seen_ids = set()
    for item in results:
        tid = item["title_id"]
        assert tid in retriever.lookup_store, f"Title outside dataset: {tid}"
        assert tid not in seen_ids, f"Duplicate title returned: {tid}"
        seen_ids.add(tid)
        assert REQUIRED_OUTPUT_KEYS.issubset(item.keys())
        assert 0.0 <= item["similarity_score"] <= 1.0
        assert item["tmdb_url"] == retriever.lookup_store[tid]["tmdb_url"]
        assert item["availability_check_date"]
        assert item["platform_information"]
        assert item["access_type"]


def test_basic_semantic_search_and_schema(retriever):
    out = retriever.retrieve("Emotional movies about family")
    _assert_valid_dataset_results(retriever, out)
    assert out["total_returned"] == 5
    assert all(item["type"] == "Movie" for item in out["results"])


def test_kannada_language_filtering(retriever):
    out = retriever.retrieve("Kannada comedy movies under 2 hours")
    _assert_valid_dataset_results(retriever, out)
    assert 1 <= out["total_returned"] <= 5
    for item in out["results"]:
        assert item["language"] == "Kannada"
        assert item["type"] == "Movie"
        assert item["runtime_min"] is not None and item["runtime_min"] <= 120.0
        assert "Comedy" in item["genres"]


def test_hindi_language_filtering(retriever):
    out = retriever.retrieve("Hindi friendship drama", filters=RetrievalFilters(languages=["Hindi"]))
    _assert_valid_dataset_results(retriever, out)
    assert out["total_returned"] == 5
    assert all(item["language"] == "Hindi" for item in out["results"])


def test_movie_and_series_only_filtering(retriever):
    movies_out = retriever.retrieve("crime mystery", filters=RetrievalFilters(type="Movie"))
    _assert_valid_dataset_results(retriever, movies_out)
    assert movies_out["total_returned"] == 5
    assert all(item["type"] == "Movie" for item in movies_out["results"])

    series_out = retriever.retrieve("crime mystery", filters=RetrievalFilters(type="Series"))
    _assert_valid_dataset_results(retriever, series_out)
    assert series_out["total_returned"] == 5
    assert all(item["type"] == "Series" for item in series_out["results"])


def test_runtime_filtering_excludes_missing_or_over_limit(retriever):
    out = retriever.retrieve(
        "fun adventure",
        filters=RetrievalFilters(type="Movie", max_runtime_min=95.0),
    )
    _assert_valid_dataset_results(retriever, out)
    assert out["total_returned"] >= 1
    for item in out["results"]:
        assert item["runtime_min"] is not None
        assert item["runtime_min"] <= 95.0


def test_free_to_watch_and_platform_filtering(retriever):
    free_out = retriever.retrieve("comedy", filters=RetrievalFilters(free_to_watch=True))
    _assert_valid_dataset_results(retriever, free_out)
    assert free_out["total_returned"] == 5
    for item in free_out["results"]:
        assert any(a in {"Free", "Free with ads"} for a in item["access_type"])

    plat_out = retriever.retrieve(
        "thriller",
        filters=RetrievalFilters(platform_groups=["Netflix"]),
    )
    _assert_valid_dataset_results(retriever, plat_out)
    assert plat_out["total_returned"] == 5
    for item in plat_out["results"]:
        assert "Netflix" in item["platform_information"]

    # Combined platform + free must hold on the SAME Where-to-watch row
    yt_free = retriever.retrieve(
        "comedy drama",
        filters=RetrievalFilters(platform_groups=["YouTube"], free_to_watch=True),
    )
    _assert_valid_dataset_results(retriever, yt_free)
    assert yt_free["total_returned"] >= 1
    for item in yt_free["results"]:
        assert any(
            e["platform_group"] == "YouTube" and e["access_type"] in {"Free", "Free with ads"}
            for e in item["streaming_availability"]
        )


def test_certification_and_unknown_safety(retriever):
    kids_out = retriever.retrieve(
        "animated family movie",
        filters=RetrievalFilters(family_safe_only=True),
    )
    _assert_valid_dataset_results(retriever, kids_out)
    assert kids_out["total_returned"] >= 1
    for item in kids_out["results"]:
        assert item["certification_in"] in {"U", "U/A 7+"}
        assert item["certification_in"] != "Unknown"

    # Explicit unknown certification check on real dataset record lacking cert
    unknown_tid = next(
        tid
        for tid, rec in retriever.lookup_store.items()
        if rec["certification_in"] == "Unknown" and rec["rating"] is None
    )
    rec = retriever.lookup_store[unknown_tid]
    out = retriever.retrieve(rec["title"])
    _assert_valid_dataset_results(retriever, out)
    # If missing-rating record appears, rating remains None (never invented)
    for item in out["results"]:
        if item["title_id"] == unknown_tid:
            assert item["certification_in"] == "Unknown"
            assert item["rating"] is None


def test_intensity_and_combined_filters(retriever):
    out = retriever.retrieve(
        "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"
    )
    _assert_valid_dataset_results(retriever, out)
    assert 1 <= out["total_returned"] <= 5
    for item in out["results"]:
        assert item["language"] in {"Kannada", "Hindi"}
        assert item["intensity"] == "Light"
        assert item["runtime_min"] is not None and item["runtime_min"] <= 120.0
        assert any(a in {"Free", "Free with ads"} for a in item["access_type"])


def test_content_avoid_and_watch_with(retriever):
    out = retriever.retrieve(
        "space adventure",
        filters=RetrievalFilters(avoid_content=["Suicide or self harm", "Gore"], watch_with="Family"),
    )
    _assert_valid_dataset_results(retriever, out)
    for item in out["results"]:
        notes = set(retriever.lookup_store[item["title_id"]]["content_notes"])
        assert not notes.intersection({"Suicide or self harm", "Gore"})
        ww = set(retriever.lookup_store[item["title_id"]]["watch_with"])
        assert "Family" in ww or "Anyone" in ww


def test_similar_title_search_in_and_out_of_dataset(retriever):
    in_ds = retriever.retrieve("Movies similar to Iron Man")
    _assert_valid_dataset_results(retriever, in_ds)
    assert in_ds["anchor_title"] == "Iron Man"
    assert in_ds["anchor_in_dataset"] is True
    assert in_ds["total_returned"] == 5
    returned_ids = {item["title_id"] for item in in_ds["results"]}
    assert "m_1726" not in returned_ids
    assert any("Iron Man" in item["title"] or "Avengers" in item["title"] for item in in_ds["results"])

    out_ds = retriever.retrieve("Movies similar to Nonexistent Fake Movie 99999")
    _assert_valid_dataset_results(retriever, out_ds)
    assert out_ds["anchor_in_dataset"] is False
    assert all("Nonexistent Fake Movie 99999" not in item["title"] for item in out_ds["results"])


def test_no_result_scenario_and_relaxation(retriever):
    out = retriever.retrieve(
        "Japanese series on aha from 1950s",
        filters=RetrievalFilters(
            languages=["Japanese"],
            type="Series",
            eras=["1950s"],
            platform_groups=["aha"],
            free_to_watch=True,
        ),
    )
    assert out["total_returned"] == 0
    assert out["results"] == []
    assert "No titles in the 3,000-title dataset matched" in out["message"]
    assert isinstance(out["relaxation_suggestions"], list)


def test_parse_query_and_max_results_enforcement(retriever):
    parsed = parse_query("Suspenseful movies with unexpected twists")
    assert parsed.type == "Movie"
    out = retriever.retrieve("comedy movies", max_results=20)
    _assert_valid_dataset_results(retriever, out)
    assert out["total_returned"] == 5
