"""Phase 4: Hybrid semantic + structured retrieval over local ChromaDB and lookup_store."""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import chromadb
from fastembed import TextEmbedding

from src.embed_store import (
    COLLECTION_NAME,
    DEFAULT_CHROMA_DIR,
    DEFAULT_PROCESSED_DIR,
    get_embedding_model,
)

MAX_RESULTS = 5
CANDIDATE_POOL_SIZE = 250
# Empirical floor from BAAI/bge-small-en-v1.5 cosine evaluation on 3,000 titles:
# relevant vibe queries score ~0.60-0.75 while unrelated gibberish/off-domain text scores ~0.48-0.55.
# Applied only when no explicit structured filters or anchor title are active.
UNFILTERED_MIN_SIMILARITY = 0.56

LANGUAGE_ALIASES: dict[str, str] = {
    "english": "English",
    "hollywood": "English",
    "hindi": "Hindi",
    "bollywood": "Hindi",
    "kannada": "Kannada",
    "sandalwood": "Kannada",
    "tamil": "Tamil",
    "kollywood": "Tamil",
    "telugu": "Telugu",
    "tollywood": "Telugu",
    "malayalam": "Malayalam",
    "mollywood": "Malayalam",
    "korean": "Korean",
    "kdrama": "Korean",
    "k-drama": "Korean",
    "japanese": "Japanese",
    "anime": "Japanese",
    "spanish": "Spanish",
    "french": "French",
}

PLATFORM_ALIASES: dict[str, str] = {
    "netflix": "Netflix",
    "amazon prime video": "Amazon Prime Video",
    "amazon prime": "Amazon Prime Video",
    "prime video": "Amazon Prime Video",
    "prime video add on": "Prime Video add on",
    "jiohotstar": "JioHotstar",
    "jio hotstar": "JioHotstar",
    "disney+ hotstar": "JioHotstar",
    "disney hotstar": "JioHotstar",
    "hotstar": "JioHotstar",
    "youtube": "YouTube",
    "zee5": "ZEE5",
    "sonyliv": "SonyLIV",
    "sony liv": "SonyLIV",
    "sun nxt": "Sun NXT",
    "sunnxt": "Sun NXT",
    "mx player": "MX Player",
    "mxplayer": "MX Player",
    "aha": "aha",
    "mubi": "MUBI",
    "crunchyroll": "Crunchyroll",
    "lionsgate play": "Lionsgate Play",
    "manoramamax": "ManoramaMAX",
    "shemaroome": "ShemarooMe",
    "apple tv+": "Apple TV",
    "apple tv": "Apple TV",
    "vi movies and tv": "Vi Movies and TV",
    "hungama play": "Hungama Play",
    "google play movies": "Google Play Movies",
}

ERA_DECADE_MAP: dict[str, str] = {
    "30s": "1930s",
    "1930s": "1930s",
    "40s": "1940s",
    "1940s": "1940s",
    "50s": "1950s",
    "1950s": "1950s",
    "60s": "1960s",
    "1960s": "1960s",
    "70s": "1970s",
    "1970s": "1970s",
    "80s": "1980s",
    "1980s": "1980s",
    "90s": "1990s",
    "1990s": "1990s",
    "2000s": "2000s",
    "2010s": "2010s",
    "2020s": "2020s",
}

GENRE_ALIASES: dict[str, list[str]] = {
    "comedy": ["Comedy"],
    "comedies": ["Comedy"],
    "horror": ["Horror"],
    "thriller": ["Thriller"],
    "thrillers": ["Thriller"],
    "action": ["Action", "Action & Adventure"],
    "romance": ["Romance"],
    "romantic": ["Romance"],
    "sci-fi": ["Science Fiction", "Sci-Fi & Fantasy"],
    "scifi": ["Science Fiction", "Sci-Fi & Fantasy"],
    "science fiction": ["Science Fiction", "Sci-Fi & Fantasy"],
    "animation": ["Animation"],
    "animated": ["Animation"],
    "documentary": ["Documentary"],
    "documentaries": ["Documentary"],
    "mystery": ["Mystery"],
    "crime": ["Crime"],
    "fantasy": ["Fantasy", "Sci-Fi & Fantasy"],
    "drama": ["Drama"],
    "adventure": ["Adventure", "Action & Adventure"],
    "western": ["Western"],
}

CONTENT_AVOID_ALIASES: dict[str, str] = {
    "violence": "Violence",
    "violent": "Violence",
    "gore": "Gore",
    "gory": "Gore",
    "blood": "Gore",
    "drugs": "Drugs",
    "drug": "Drugs",
    "sexual content": "Sexual content",
    "sexual": "Sexual content",
    "nudity": "Sexual content",
    "suicide": "Suicide or self harm",
    "self harm": "Suicide or self harm",
    "self-harm": "Suicide or self harm",
    "adults only": "Adults only (A)",
    "adult content": "Adults only (A)",
}

SAFE_KID_CERTIFICATIONS = {"U", "U/A 7+"}


@dataclass
class RetrievalFilters:
    """Structured constraints extracted from a query or supplied directly."""

    languages: list[str] = field(default_factory=list)
    type: str | None = None
    genres: list[str] = field(default_factory=list)
    eras: list[str] = field(default_factory=list)
    release_year_min: int | None = None
    release_year_max: int | None = None
    max_runtime_min: float | None = None
    min_runtime_min: float | None = None
    max_seasons: int | None = None
    max_binge_hours: float | None = None
    platform_groups: list[str] = field(default_factory=list)
    free_to_watch: bool | None = None
    certifications: list[str] = field(default_factory=list)
    family_safe_only: bool = False
    intensity: str | None = None
    avoid_content: list[str] = field(default_factory=list)
    watch_with: str | None = None
    more_like_title: str | None = None

    def active_filter_names(self) -> list[str]:
        """Return names of active constraints for relaxation diagnostics."""
        names: list[str] = []
        if self.languages:
            names.append("languages")
        if self.type:
            names.append("type")
        if self.genres:
            names.append("genres")
        if self.eras:
            names.append("eras")
        if self.release_year_min is not None or self.release_year_max is not None:
            names.append("release_year")
        if self.max_runtime_min is not None or self.min_runtime_min is not None:
            names.append("runtime")
        if self.max_seasons is not None or self.max_binge_hours is not None:
            names.append("series_length")
        if self.platform_groups:
            names.append("platform_groups")
        if self.free_to_watch is True:
            names.append("free_to_watch")
        if self.certifications or self.family_safe_only:
            names.append("certification")
        if self.intensity:
            names.append("intensity")
        if self.avoid_content:
            names.append("avoid_content")
        if self.watch_with:
            names.append("watch_with")
        return names

    def without_filter(self, filter_name: str) -> RetrievalFilters:
        """Return a copy of RetrievalFilters with one filter relaxed."""
        data = asdict(self)
        if filter_name in {
            "languages",
            "genres",
            "eras",
            "platform_groups",
            "certifications",
            "avoid_content",
        }:
            data[filter_name] = []
            if filter_name == "certifications":
                data["family_safe_only"] = False
        elif filter_name == "certification":
            data["certifications"] = []
            data["family_safe_only"] = False
        elif filter_name == "release_year":
            data["release_year_min"] = None
            data["release_year_max"] = None
        elif filter_name == "runtime":
            data["max_runtime_min"] = None
            data["min_runtime_min"] = None
        elif filter_name == "series_length":
            data["max_seasons"] = None
            data["max_binge_hours"] = None
        elif filter_name in data:
            data[filter_name] = None
        return RetrievalFilters(**data)


def _normalize_title_key(text: str) -> str:
    """Normalize a title string for case- and punctuation-tolerant matching."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _extract_more_like_title(query: str) -> str | None:
    """Extract target title from phrases like 'Movies similar to Iron Man'."""
    patterns = (
        r"(?:more like|similar to|movies like|series like|shows like)\s+[\"']?([^\"',.?;\n]+)",
    )
    for pat in patterns:
        match = re.search(pat, query, flags=re.IGNORECASE)
        if match:
            candidate = match.group(1).strip()
            candidate = re.split(
                r"\b(?:but|in|on|under|over|from|with|without|that|which)\b",
                candidate,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0].strip()
            if candidate:
                return candidate
    return None


def parse_query(query: str) -> RetrievalFilters:
    """Extract structured filters and 'more like' intent deterministically without external APIs."""
    text = query.strip()
    lower = text.lower()
    filters = RetrievalFilters()

    # Languages / industries
    seen_langs: set[str] = set()
    for alias, canonical in LANGUAGE_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower) and canonical not in seen_langs:
            seen_langs.add(canonical)
            filters.languages.append(canonical)

    # Type: Movie vs Series
    wants_series = bool(
        re.search(r"\b(series|tv shows?|web series|shows|kdrama|k-drama|mini-?series)\b", lower)
    )
    wants_movie = bool(re.search(r"\b(movies?|films?|cinema)\b", lower))
    if wants_series and not wants_movie:
        filters.type = "Series"
    elif wants_movie and not wants_series:
        filters.type = "Movie"

    # Explicit genres
    for alias, mapped_genres in GENRE_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            for genre in mapped_genres:
                if genre not in filters.genres:
                    filters.genres.append(genre)

    # Eras & release year bounds
    for token, era in ERA_DECADE_MAP.items():
        if re.search(rf"\b{re.escape(token)}\b", lower) and era not in filters.eras:
            filters.eras.append(era)

    after_match = re.search(r"\b(?:after|since|from)\s+(19\d{2}|20\d{2})\b", lower)
    before_match = re.search(r"\b(?:before|until|pre)\s+(19\d{2}|20\d{2})\b", lower)
    if after_match and not re.search(r"\bfrom\s+(?:the\s+)?\d{2,4}s\b", lower):
        filters.release_year_min = int(after_match.group(1))
    if before_match:
        filters.release_year_max = int(before_match.group(1))
    exact_year = re.search(r"\b(?:in|released in|year)\s+(19\d{2}|20\d{2})\b", lower)
    if exact_year:
        yr = int(exact_year.group(1))
        filters.release_year_min = yr
        filters.release_year_max = yr

    # Runtime / length
    under_hr = re.search(
        r"\b(?:under|less than|below|within|max)\s+(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b",
        lower,
    )
    under_min = re.search(
        r"\b(?:under|less than|below|within|max)\s+(\d+)\s*(?:minutes?|mins?)\b",
        lower,
    )
    over_hr = re.search(
        r"\b(?:over|more than|above|at least)\s+(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b",
        lower,
    )
    if under_hr:
        filters.max_runtime_min = float(under_hr.group(1)) * 60.0
    elif under_min:
        filters.max_runtime_min = float(under_min.group(1))
    if over_hr:
        filters.min_runtime_min = float(over_hr.group(1)) * 60.0

    seasons_match = re.search(r"\b(?:under|max|up to)\s+(\d+)\s+seasons?\b", lower)
    if seasons_match:
        filters.max_seasons = int(seasons_match.group(1))
    elif re.search(r"\b(?:1|single|one)\s+season\b", lower):
        filters.max_seasons = 1

    # Platforms (longest alias first so 'amazon prime video' matches before 'apple tv' etc.)
    seen_platforms: set[str] = set()
    for alias in sorted(PLATFORM_ALIASES.keys(), key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            canonical = PLATFORM_ALIASES[alias]
            if canonical not in seen_platforms:
                seen_platforms.add(canonical)
                filters.platform_groups.append(canonical)

    # Free to watch
    if re.search(
        r"\b(free to watch|watch for free|free movies?|free series|free with ads|for free|free on)\b",
        lower,
    ):
        filters.free_to_watch = True

    # Certification & kid safety
    if re.search(r"\b(safe for kids|kid friendly|kids friendly|children)\b", lower):
        filters.family_safe_only = True
    for cert_pat, cert_val in (
        (r"\bu/a\s*16\+\b", "U/A 16+"),
        (r"\bu/a\s*13\+\b", "U/A 13+"),
        (r"\bu/a\s*7\+\b", "U/A 7+"),
        (r"\bua\s+rated\b|\bcertificate\s+ua\b", "UA"),
        (r"\bu\s+rated\b|\bu\s+certified\b|\bcertificate\s+u\b", "U"),
        (r"\ba\s+rated\b|\badults?\s+only\s+rated\b", "A"),
    ):
        if re.search(cert_pat, lower) and cert_val not in filters.certifications:
            filters.certifications.append(cert_val)

    # Intensity
    if re.search(r"\b(light|lighthearted|light-hearted|easy watch)\b", lower):
        filters.intensity = "Light"
    elif re.search(r"\b(heavy|gritty|brutal|intense)\b", lower):
        filters.intensity = "Heavy"
    elif re.search(r"\bmedium\s+intensity\b", lower):
        filters.intensity = "Medium"

    # Content to avoid
    for phrase, note in CONTENT_AVOID_ALIASES.items():
        if re.search(rf"\b(?:no|avoid|without)\s+{re.escape(phrase)}\b", lower):
            if note not in filters.avoid_content:
                filters.avoid_content.append(note)

    # Watch with
    if re.search(r"\b(?:with\s+family|family\s+watch|watch\s+with\s+family)\b", lower):
        filters.watch_with = "Family"
    elif re.search(r"\b(?:with\s+friends|friends\s+night)\b", lower):
        filters.watch_with = "Friends"
    elif re.search(r"\b(?:date\s+night|with\s+(?:partner|girlfriend|boyfriend|date))\b", lower):
        filters.watch_with = "Date"
    elif re.search(r"\b(?:watch\s+alone|solo\s+watch)\b", lower):
        filters.watch_with = "Alone"

    # More like <title>
    filters.more_like_title = _extract_more_like_title(text)
    return filters


def _build_chroma_where(filters: RetrievalFilters) -> dict[str, Any] | None:
    """Build a ChromaDB metadata where-clause for exact scalar pre-filtering."""
    clauses: list[dict[str, Any]] = []

    if filters.type:
        clauses.append({"type": filters.type})
    if filters.languages:
        if len(filters.languages) == 1:
            clauses.append({"language": filters.languages[0]})
        else:
            clauses.append({"language": {"$in": filters.languages}})
    if filters.eras:
        if len(filters.eras) == 1:
            clauses.append({"era": filters.eras[0]})
        else:
            clauses.append({"era": {"$in": filters.eras}})
    if filters.release_year_min is not None:
        clauses.append({"release_year": {"$gte": filters.release_year_min}})
    if filters.release_year_max is not None:
        clauses.append({"release_year": {"$lte": filters.release_year_max}})
    if filters.max_runtime_min is not None:
        clauses.append({"runtime_min": {"$lte": filters.max_runtime_min}})
    if filters.min_runtime_min is not None:
        clauses.append({"runtime_min": {"$gte": filters.min_runtime_min}})
    if filters.max_seasons is not None:
        clauses.append({"seasons": {"$lte": filters.max_seasons}})
    if filters.max_binge_hours is not None:
        clauses.append({"binge_hours": {"$lte": filters.max_binge_hours}})
    if filters.intensity:
        clauses.append({"intensity": filters.intensity})
    if filters.free_to_watch is True:
        clauses.append({"free_to_watch": True})

    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def _matching_watch_entries(
    record: dict[str, Any],
    filters: RetrievalFilters,
) -> list[dict[str, Any]]:
    """Return Where to watch entries satisfying platform/free constraints, or all entries if unfiltered."""
    entries = record.get("where_to_watch") or []
    if not filters.platform_groups and filters.free_to_watch is not True:
        return entries

    matched: list[dict[str, Any]] = []
    for entry in entries:
        platform_ok = (
            not filters.platform_groups
            or entry.get("platform_group") in filters.platform_groups
        )
        free_ok = (
            filters.free_to_watch is not True
            or entry.get("access_type") in {"Free", "Free with ads"}
        )
        if platform_ok and free_ok:
            matched.append(entry)
    return matched


def _record_matches_filters(record: dict[str, Any], filters: RetrievalFilters) -> bool:
    """Strictly verify all dataset constraints against the normalized lookup_store record."""
    if filters.type and record.get("type") != filters.type:
        return False
    if filters.languages and record.get("language") not in filters.languages:
        return False
    if filters.genres:
        rec_genres = set(record.get("genres") or [])
        if not rec_genres.intersection(filters.genres):
            return False
    if filters.eras and record.get("era") not in filters.eras:
        return False

    year = record.get("release_year")
    if filters.release_year_min is not None and (year is None or year < filters.release_year_min):
        return False
    if filters.release_year_max is not None and (year is None or year > filters.release_year_max):
        return False

    runtime = record.get("runtime_min")
    if filters.max_runtime_min is not None and (runtime is None or runtime > filters.max_runtime_min):
        return False
    if filters.min_runtime_min is not None and (runtime is None or runtime < filters.min_runtime_min):
        return False

    seasons = record.get("seasons")
    if filters.max_seasons is not None and (seasons is None or seasons > filters.max_seasons):
        return False

    binge_hours = record.get("binge_hours")
    if filters.max_binge_hours is not None and (
        binge_hours is None or binge_hours > filters.max_binge_hours
    ):
        return False

    if filters.intensity and record.get("intensity") != filters.intensity:
        return False

    cert = record.get("certification_in") or "Unknown"
    if filters.family_safe_only and cert not in SAFE_KID_CERTIFICATIONS:
        return False
    if filters.certifications and cert not in filters.certifications:
        return False

    if filters.avoid_content:
        notes = set(record.get("content_notes") or [])
        if notes.intersection(filters.avoid_content):
            return False
        if "Adults only (A)" in filters.avoid_content and cert == "A":
            return False

    if filters.watch_with:
        ww = set(record.get("watch_with") or [])
        if filters.watch_with not in ww and "Anyone" not in ww:
            return False

    if filters.free_to_watch is True and not record.get("free_to_watch"):
        return False

    if (filters.platform_groups or filters.free_to_watch is True) and not _matching_watch_entries(
        record, filters
    ):
        return False

    return True


def _compute_rank_score(
    record: dict[str, Any],
    similarity: float,
    query_lower: str,
) -> float:
    """Combine cosine similarity with vote-weighted quality and tag alignment tie-breakers."""
    rating = record.get("rating")
    vote_count = max(0, int(record.get("vote_count") or 0))
    vote_confidence = min(1.0, vote_count / 50.0)
    rating_boost = 0.03 * (float(rating) / 10.0) * vote_confidence if rating is not None else 0.0
    vote_boost = 0.02 * min(1.0, math.log10(vote_count + 1) / 5.0)

    tag_boost = 0.0
    for tag in (record.get("genres") or []) + (record.get("mood") or []) + (record.get("themes") or []):
        if tag.lower() in query_lower:
            tag_boost += 0.025
    tag_boost = min(tag_boost, 0.075)

    return similarity + rating_boost + vote_boost + tag_boost


def _build_why_it_matches(
    record: dict[str, Any],
    filters: RetrievalFilters,
    anchor_title: str | None,
    query_lower: str,
) -> str:
    """Build a concise, strictly grounded explanation using only dataset fields."""
    reasons: list[str] = []
    if anchor_title:
        reasons.append(f"Shares similar vibe and themes with {anchor_title}")

    matched_genres = [g for g in (record.get("genres") or []) if g.lower() in query_lower]
    matched_moods = [m for m in (record.get("mood") or []) if m.lower() in query_lower]
    matched_themes = [t for t in (record.get("themes") or []) if t.lower() in query_lower]

    if matched_moods or record.get("mood"):
        mood_list = matched_moods or record["mood"][:2]
        reasons.append(f"Mood: {', '.join(mood_list)}")
    if matched_themes or record.get("themes"):
        theme_list = matched_themes or record["themes"][:2]
        reasons.append(f"Themes: {', '.join(theme_list)}")
    if matched_genres or record.get("genres"):
        genre_list = matched_genres or record["genres"][:3]
        reasons.append(f"Genres: {', '.join(genre_list)}")

    if filters.intensity and record.get("intensity"):
        reasons.append(f"{record['intensity']} intensity")
    if filters.watch_with and record.get("watch_with"):
        reasons.append(f"Good to watch with {', '.join(record['watch_with'])}")
    if filters.free_to_watch is True:
        free_plats = sorted(
            {
                e["platform_group"]
                for e in (record.get("where_to_watch") or [])
                if e.get("access_type") in {"Free", "Free with ads"}
            }
        )
        if free_plats:
            reasons.append(f"Free in India on {', '.join(free_plats)}")

    return "; ".join(reasons) if reasons else "Matches your requested vibe and filters."


def _format_result(
    record: dict[str, Any],
    similarity: float,
    filters: RetrievalFilters,
    anchor_title: str | None,
    query_lower: str,
) -> dict[str, Any]:
    """Assemble the Phase 4 output schema strictly from verified lookup_store fields."""
    w2w = record.get("where_to_watch") or []
    relevant_w2w = _matching_watch_entries(record, filters) if (
        filters.platform_groups or filters.free_to_watch is True
    ) else w2w

    platform_names = list(
        dict.fromkeys(
            e.get("platform_group") or "Unknown"
            for e in (relevant_w2w or w2w)
        )
    )
    access_types = list(
        dict.fromkeys(
            e.get("access_type") or "Unknown"
            for e in (relevant_w2w or w2w)
        )
    )
    checked_dates = list(
        dict.fromkeys(
            e.get("as_of") or "Unknown"
            for e in (relevant_w2w or w2w)
        )
    )

    if not w2w:
        streaming_entries = [
            {
                "platform_group": "Unknown",
                "access_type": "Unknown",
                "as_of": record.get("data_as_of") or "Unknown",
            }
        ]
        platform_names = ["Unknown"]
        access_types = ["Unknown"]
        availability_checked_date = record.get("data_as_of") or "Unknown"
    else:
        streaming_entries = [
            {
                "platform_group": e.get("platform_group") or "Unknown",
                "access_type": e.get("access_type") or "Unknown",
                "as_of": e.get("as_of") or "Unknown",
            }
            for e in w2w
        ]
        availability_checked_date = (
            checked_dates[0] if len(checked_dates) == 1 else ", ".join(checked_dates)
        )

    return {
        "title_id": record["title_id"],
        "title": record["title"],
        "type": record["type"],
        "release_year": record.get("release_year"),
        "language": record.get("language") or "Unknown",
        "runtime_min": record.get("runtime_min"),
        "seasons": record.get("seasons"),
        "rating": record.get("rating"),
        "certification_in": record.get("certification_in") or "Unknown",
        "hook": record.get("hook") or "",
        "overview": record.get("overview") or "",
        "genres": record.get("genres") or [],
        "mood": record.get("mood") or [],
        "themes": record.get("themes") or [],
        "intensity": record.get("intensity") or "Unknown",
        "similarity_score": round(similarity, 4),
        "why_it_matches": _build_why_it_matches(record, filters, anchor_title, query_lower),
        "streaming_availability": streaming_entries,
        "platform_information": platform_names,
        "access_type": access_types,
        "availability_check_date": availability_checked_date,
        "tmdb_url": record.get("tmdb_url"),
    }


class MovieBuddyRetriever:
    """Stateless hybrid retriever backed by local ChromaDB, FastEmbed ONNX, and lookup_store."""

    def __init__(
        self,
        chroma_dir: Path = DEFAULT_CHROMA_DIR,
        processed_dir: Path = DEFAULT_PROCESSED_DIR,
        collection_name: str = COLLECTION_NAME,
        model: TextEmbedding | None = None,
    ) -> None:
        lookup_path = processed_dir / "lookup_store.json"
        self.lookup_store: dict[str, dict[str, Any]] = json.loads(
            lookup_path.read_text(encoding="utf-8")
        )
        self.title_index: dict[str, str] = {}
        for tid, rec in self.lookup_store.items():
            for key_field in ("title", "original_title"):
                raw_name = rec.get(key_field)
                if raw_name:
                    norm = _normalize_title_key(raw_name)
                    if norm and norm not in self.title_index:
                        self.title_index[norm] = tid

        self.client = chromadb.PersistentClient(path=str(chroma_dir))
        self.collection = self.client.get_collection(collection_name)
        self.model = model or get_embedding_model()

    def resolve_anchor_title(self, title_query: str) -> tuple[str | None, dict[str, Any] | None]:
        """Look up a title in the 3,000-title dataset by normalized English or original title."""
        norm = _normalize_title_key(title_query)
        tid = self.title_index.get(norm)
        if tid:
            return tid, self.lookup_store[tid]
        return None, None

    def _query_candidates(
        self,
        query_vector: list[float],
        filters: RetrievalFilters,
        exclude_id: str | None = None,
        pool_size: int = CANDIDATE_POOL_SIZE,
    ) -> list[tuple[str, float]]:
        """Query ChromaDB with scalar where-clause and return (title_id, similarity) pairs."""
        total = self.collection.count()
        if total == 0:
            return []

        where = _build_chroma_where(filters)
        n_results = min(pool_size, total)

        try:
            raw = self.collection.query(
                query_embeddings=[query_vector],
                n_results=n_results,
                where=where,
                include=["distances"],
            )
        except Exception:
            # Fallback if a combined where-clause hits fewer than n_results or edge syntax
            raw = self.collection.query(
                query_embeddings=[query_vector],
                n_results=total,
                include=["distances"],
            )

        ids = raw["ids"][0] if raw.get("ids") else []
        distances = raw["distances"][0] if raw.get("distances") else []

        candidates: list[tuple[str, float]] = []
        seen: set[str] = set()
        for tid, dist in zip(ids, distances):
            if tid in seen or tid == exclude_id:
                continue
            if tid not in self.lookup_store:
                continue
            seen.add(tid)
            sim = max(0.0, min(1.0, 1.0 - float(dist)))
            candidates.append((tid, sim))
        return candidates

    def _filter_and_rank(
        self,
        candidates: list[tuple[str, float]],
        filters: RetrievalFilters,
        anchor_title: str | None,
        query_lower: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Filter candidates strictly against lookup_store and rank up to limit."""
        has_constraints = bool(filters.active_filter_names()) or anchor_title is not None
        scored: list[tuple[float, dict[str, Any]]] = []

        for tid, sim in candidates:
            if not has_constraints and sim < UNFILTERED_MIN_SIMILARITY:
                continue
            rec = self.lookup_store[tid]
            if not _record_matches_filters(rec, filters):
                continue
            rank_score = _compute_rank_score(rec, sim, query_lower)
            formatted = _format_result(rec, sim, filters, anchor_title, query_lower)
            scored.append((rank_score, formatted))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:limit]]

    def _suggest_relaxations(
        self,
        query_vector: list[float],
        filters: RetrievalFilters,
        exclude_id: str | None,
        anchor_title: str | None,
        query_lower: str,
    ) -> list[dict[str, Any]]:
        """Test relaxing one active filter at a time to suggest how to unlock matches."""
        suggestions: list[dict[str, Any]] = []
        for fname in filters.active_filter_names():
            relaxed = filters.without_filter(fname)
            cands = self._query_candidates(
                query_vector=query_vector,
                filters=relaxed,
                exclude_id=exclude_id,
                pool_size=CANDIDATE_POOL_SIZE,
            )
            hits = self._filter_and_rank(
                candidates=cands,
                filters=relaxed,
                anchor_title=anchor_title,
                query_lower=query_lower,
                limit=MAX_RESULTS,
            )
            if hits:
                suggestions.append(
                    {
                        "relax_filter": fname,
                        "unlocked_sample_count": len(hits),
                        "suggestion": f"Try relaxing the '{fname}' filter.",
                    }
                )
        return suggestions

    def retrieve(
        self,
        query: str,
        filters: RetrievalFilters | None = None,
        max_results: int = MAX_RESULTS,
    ) -> dict[str, Any]:
        """Run end-to-end Phase 4 retrieval and return up to 5 dataset-grounded picks."""
        cap = min(max(1, max_results), MAX_RESULTS)
        cleaned_query = (query or "").strip()
        if not cleaned_query and filters is None:
            return {
                "query": query,
                "applied_filters": asdict(RetrievalFilters()),
                "anchor_title": None,
                "anchor_in_dataset": None,
                "results": [],
                "total_returned": 0,
                "relaxation_suggestions": [],
                "message": "Please enter a mood, theme, or filter to search the 3,000-title catalog.",
            }

        active_filters = filters if filters is not None else parse_query(cleaned_query)
        query_lower = cleaned_query.lower()

        exclude_id: str | None = None
        anchor_title: str | None = None
        anchor_in_dataset: bool | None = None
        query_vector: list[float] | None = None

        if active_filters.more_like_title:
            tid, anchor_rec = self.resolve_anchor_title(active_filters.more_like_title)
            if tid and anchor_rec:
                exclude_id = tid
                anchor_title = anchor_rec["title"]
                anchor_in_dataset = True
                stored = self.collection.get(ids=[tid], include=["embeddings"])
                if stored.get("embeddings") is not None and len(stored["embeddings"]) > 0:
                    query_vector = [float(x) for x in stored["embeddings"][0]]
            else:
                anchor_in_dataset = False

        if query_vector is None:
            embed_input = cleaned_query or "movie or series recommendation"
            query_vector = [float(x) for x in list(self.model.embed([embed_input]))[0]]

        candidates = self._query_candidates(
            query_vector=query_vector,
            filters=active_filters,
            exclude_id=exclude_id,
            pool_size=CANDIDATE_POOL_SIZE,
        )
        results = self._filter_and_rank(
            candidates=candidates,
            filters=active_filters,
            anchor_title=anchor_title,
            query_lower=query_lower,
            limit=cap,
        )

        # If Chroma pre-filter pool missed rare combinations, do a full-collection scan before returning 0
        if not results and active_filters.active_filter_names():
            full_candidates = self._query_candidates(
                query_vector=query_vector,
                filters=RetrievalFilters(),
                exclude_id=exclude_id,
                pool_size=self.collection.count(),
            )
            results = self._filter_and_rank(
                candidates=full_candidates,
                filters=active_filters,
                anchor_title=anchor_title,
                query_lower=query_lower,
                limit=cap,
            )

        relaxation_suggestions: list[dict[str, Any]] = []
        message = "Found matching recommendations from the dataset."
        if not results:
            relaxation_suggestions = self._suggest_relaxations(
                query_vector=query_vector,
                filters=active_filters,
                exclude_id=exclude_id,
                anchor_title=anchor_title,
                query_lower=query_lower,
            )
            if relaxation_suggestions:
                hints = " ".join(item["suggestion"] for item in relaxation_suggestions)
                message = f"No titles in the 3,000-title dataset matched all your filters. {hints}"
            else:
                message = "No titles in the 3,000-title dataset matched your query."

        return {
            "query": cleaned_query,
            "applied_filters": asdict(active_filters),
            "anchor_title": anchor_title,
            "anchor_in_dataset": anchor_in_dataset,
            "results": results,
            "total_returned": len(results),
            "relaxation_suggestions": relaxation_suggestions,
            "message": message,
        }


def main() -> None:
    """Run 5 sample Phase 4 retrieval queries and print structured results."""
    retriever = MovieBuddyRetriever()
    sample_queries = [
        "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch",
        "Emotional movies about family",
        "Suspenseful movies with unexpected twists",
        "Movies similar to Iron Man",
        "Kannada comedy movies under 2 hours",
    ]
    for q in sample_queries:
        out = retriever.retrieve(q)
        print(f"\n=== QUERY: {q} ===")
        print("Filters:", json.dumps(out["applied_filters"], ensure_ascii=False))
        print("Total returned:", out["total_returned"])
        for idx, item in enumerate(out["results"], start=1):
            print(
                f"  {idx}. {item['title']} ({item['type']}, {item['release_year']}, "
                f"{item['language']}, sim={item['similarity_score']}, "
                f"platforms={item['platform_information']}, access={item['access_type']}, "
                f"as_of={item['availability_check_date']})"
            )


if __name__ == "__main__":
    main()
