# Movie Buddy — Phased Implementation Plan

> Derived from [problemStatement.md](file:///c:/Users/harsh/movie%20buddy/docs/problemStatement.md) and [architecture.md](file:///c:/Users/harsh/movie%20buddy/docs/architecture.md). Built exclusively with **Python 3.11** and **100% free tools, models, and hosting**, engineered to stay within **Render's 512 MB RAM limit** and deliver **< 5s warm responses**.

---

## Free Stack, Models & Resource Limits

| Layer | Choice | Cost / License | Resource & Usage Limit Strategy |
| :--- | :--- | :--- | :--- |
| **Runtime** | Python `3.11` | Free / Open Source | Pin in `runtime.txt` / `.python-version` for Render parity |
| **Data Source** | `data/movie_buddy_starter_3000.xlsx` | Local fixed snapshot (`2026-11-21`) | Zero runtime scraping; zero external TMDB/JustWatch API calls |
| **Embeddings** | `fastembed` (`BAAI/bge-small-en-v1.5` ONNX) | Free / MIT | **No PyTorch, no `sentence-transformers`**; single cached process-wide instance at runtime |
| **Vector DB** | `chromadb` (local persistent) | Free / Apache 2.0 | Pre-built offline and loaded read-only from disk at runtime |
| **Availability Store** | Python `sqlite3` (stdlib) or compact JSON | Free / Built-in | Holds `3,000` normalized titles and `8,886` `Where to watch` rows with minimal RAM |
| **LLM** | Groq Free Tier (`GROQ_API_KEY` in `.env`) | Free tier | Keep prompts concise, cap output tokens, and limit to 1–2 LLM calls per query to respect free-tier RPM/TPM limits |
| **Web / UI** | Lightweight Python web app (e.g., FastAPI + static HTML/CSS/JS) | Free / Open Source | Avoid heavy runtime frameworks so total process memory stays comfortably below **512 MB RAM** |
| **Hosting** | Render Free Web Service | Free tier | **512 MB RAM** ceiling, cold-start tolerant, **< 5s** response once warm |

---

## Phase 0 — Setup

- **Goal:** Establish a reproducible, Python 3.11 workspace with free-only dependencies, secret protection, and clean separation between offline ingestion scripts and the online web app.
- **Tasks:**
  1. Pin Python `3.11` (`.python-version` / `runtime.txt`) and create a local virtual environment.
  2. Create project directories separating offline build code, persisted local artifacts (ChromaDB + lookup store), online app code, and tests.
  3. Create `requirements.txt` (online runtime: `chromadb`, `fastembed`, `groq`, `python-dotenv`, lightweight web server such as `fastapi` + `uvicorn` — explicitly excluding `torch` and `sentence-transformers`) and optional `requirements-dev.txt` (offline ingestion/testing: `openpyxl`, `pytest`).
  4. Add `.env.example` (`GROQ_API_KEY=...`, optional `GROQ_MODEL=...`) and verify `.gitignore` excludes `.env`, `.venv/`, `__pycache__/`, and scratch outputs.
  5. Confirm `data/movie_buddy_starter_3000.xlsx` is present and readable locally.
- **Exit Criteria:**
  - `python --version` reports `3.11.x` inside the virtual environment.
  - All dependencies install cleanly with zero paid packages, zero PyTorch, and zero `sentence-transformers`.
  - `.env` is ignored by git and `.env.example` documents required environment variables without real secrets.

---

## Phase 1 — Load and Clean the Data

- **Goal:** Load `Titles` (`3,000` rows) and `Where to watch` (`8,886` rows) from `data/movie_buddy_starter_3000.xlsx` into clean, strongly typed records free of spreadsheet formatting quirks and unsafe defaults.
- **Tasks:**
  1. Parse `Titles` (`3,000` rows) and `Where to watch` (`8,886` rows) strictly from the local `.xlsx` file.
  2. Cast numeric fields cleanly (`release_year`, `seasons`, `episodes`, `vote_count` to `int` where present; `runtime_min`, `binge_hours`, `rating`, `popularity` to `float` where present; preserve missing values as `None`).
  3. Normalize boolean flags: convert `free_to_watch` (`0`/`1` → `bool`) and `has_plot` (`1` → `bool`).
  4. Normalize `certification_in`: trim whitespace (e.g., `'UA '` → `'UA'`) and map all `1,226` empty values explicitly to `"Unknown"`—never inferring safe or unsafe status.
  5. Parse comma-separated multi-valued fields (`genres`, `keywords`, `mood`, `themes`, `watch_with`, `content_notes`) into trimmed lists.
  6. Group `Where to watch` rows by `title_id` (`region = IN`), preserving `platform_group` (required for platform names), `access_type` (`Subscription`, `Free`, `Free with ads`, `Rent`, `Buy`), and `as_of` (`2026-11-21`).
  7. Persist the cleaned normalized lookup store (SQLite or JSON keyed by `title_id`) for fast offline indexing and low-RAM online joins.
- **Exit Criteria:**
  - Cleaned output contains exactly `3,000` unique `title_id` entries (`2,477` Movies, `523` Series) and `8,886` `Where to watch` entries covering all `3,000` titles.
  - Zero rows have empty or whitespace-padded `certification_in` (all missing values equal `"Unknown"`).
  - Numeric/boolean assertions pass (`free_to_watch == True` for `710` titles; `has_plot == True` for all `3,000` titles).

---

## Phase 2 — Chunking

- **Goal:** Shape each cleaned title into **1 enriched entity document per `title_id`** (`3,000` chunks total) paired with Chroma-safe scalar metadata and a relational `Where to watch` lookup store, maximizing vibe/creator recall without chunk fragmentation or duplication.
- **Tasks:**
  1. Adopt **1 chunk = 1 `title_id`** (`3,000` chunks total) so semantic retrieval never splits or duplicates a movie/series.
  2. Build each chunk's `text` starting from `search_text` (falling back to a deterministic template if blank) and **enrich** it with structured vibe and entity signals often absent from raw `search_text`: `Mood`, `Themes`, `Intensity`, `Watch with`, and `Director/Creator` + `Cast` (only appending non-empty fields).
  3. Build Chroma-compatible scalar `metadata` per chunk (`title_id`, `type`, `language`, `industry`, `era`, `release_year`, `runtime_min`, `length_bucket`, `seasons`, `binge_hours`, `certification_in`, `intensity`, `free_to_watch`, `rating`, `vote_count`, `popularity`), omitting `None` keys so every value is strictly `str`, `int`, `float`, or `bool`.
  4. Keep relational `Where to watch` rows (`8,886` entries), `content_notes`, multi-valued arrays (`genres`, `mood`, `themes`, `watch_with`), and display/citation fields (`hook`, `overview`, `poster_url`, `tmdb_url`, `watch_page_url`) in a separate normalized lookup artifact keyed by `title_id` rather than bloating vector text.
  5. Save all chunks (`data/processed/chunks.json`) and the joined lookup store (`data/processed/lookup_store.json`) into `data/processed/`.
- **Exit Criteria:**
  - `data/processed/chunks.json` contains exactly `3,000` non-empty enriched chunks with unique `title_id` keys.
  - Every chunk's `metadata` contains only Chroma-valid scalar types (`str`, `int`, `float`, `bool`) with zero `None` values.
  - `data/processed/lookup_store.json` maps all `3,000` `title_id`s to their full cleaned fields and `8,886` India `Where to watch` records.

---

## Phase 3 — Embeddings and Vector Database

- **Goal:** Generate `BAAI/bge-small-en-v1.5` ONNX embeddings offline in memory-bounded batches and persist a restart-safe, duplicate-free local `ChromaDB` index at `artifacts/chroma_db/`.
- **Tasks:**
  1. **Embedding Model & Configuration:** Load `fastembed.TextEmbedding(model_name="BAAI/bge-small-en-v1.5")` using ONNX inference (`384` dimensions, batch size `128`, preferring cached local files; no PyTorch or `sentence-transformers`).
  2. **Vector Database Structure & Storage:** Open `chromadb.PersistentClient(path="artifacts/chroma_db")` and create/open collection `movie_buddy_titles` configured with cosine similarity (`hnsw:space: cosine`).
  3. **Metadata Schema & Reliability:** Read `data/processed/chunks.json` and enrich scalar metadata from `data/processed/lookup_store.json` without modifying source data. Store `title_id`, `title`, `type`, `language`, `release_year`, `genres` (comma-separated string), `era`, `intensity`, `rating`, `runtime_min`, `platform_group` (comma-separated string), `free_to_watch` (plus `industry`, `length_bucket`, `seasons`, `binge_hours`, `certification_in`, `vote_count`, `popularity`) whenever present; skip empty chunks, deduplicate IDs, and never invent missing metadata (`None` omitted for Chroma compatibility; empty `certification_in` remains `"Unknown"`).
  4. **How to Run:** Execute `.venv\Scripts\python.exe -m src.embed_store` (implemented in `src/embed_store.py`). Re-running performs idempotent `collection.upsert(...)` keyed by `title_id` without creating duplicate records.
  5. **Verify Persistence & Footprint:** Reopen `artifacts/chroma_db/` in a fresh process, run a cosine similarity query, and confirm artifact size fits Render free-tier limits.
- **Exit Criteria:**
  - `collection.count()` equals `3,000` after reopening `artifacts/chroma_db/` in a fresh Python process, with `384`-d embeddings and unique `title_id` keys.
  - Re-running `python -m src.embed_store` keeps `collection.count() == 3,000` (zero duplicates) and empty inputs are handled safely.
  - Sample semantic queries retrieve expected documents and all Phase 0–3 tests pass without PyTorch or `sentence-transformers`.

---

## Phase 4 — Retrieval

- **Goal:** Implement deterministic hybrid retrieval (`src/retriever.py`) combining FastEmbed ONNX semantic search over `movie_buddy_titles`, structured filtering, exact `lookup_store.json` post-filtering/joins, and zero-match filter-relaxation guidance—with zero external APIs or Groq calls.
- **Tasks:**
  1. **Retrieval Architecture & Semantic Search (`MovieBuddyRetriever`):** Load `data/processed/lookup_store.json` (`3,000` records), open the persistent `ChromaDB` collection `movie_buddy_titles` (`artifacts/chroma_db`), and encode queries (or look up the stored anchor vector for `"more like <title>"`) using `FastEmbed` `BAAI/bge-small-en-v1.5` (`384`-d, cosine space) without regenerating existing document embeddings.
  2. **Filtering Strategy (`parse_query` + `RetrievalFilters`):** Extract `languages`/industry aliases, `type` (`Movie`/`Series`), `genres`, `eras`/`release_year`, `runtime_min`/`seasons`/`binge_hours`, `platform_groups` (with aliases like `Hotstar` → `JioHotstar`), `free_to_watch`, `certifications`/`family_safe_only`, `intensity`, `avoid_content`, `watch_with`, and `more_like_title`. Apply scalar `where` pre-filtering in ChromaDB (`pool_size = 250`, falling back to full-collection scan on rare combinations), then strictly enforce multi-valued, combined `platform_group + free`, `content_notes`, and `"Unknown"` certification safety rules against `lookup_store.json`.
  3. **Ranking Strategy & Evaluated Similarity Threshold:** Compute `similarity_score = 1.0 - cosine_distance`. Apply `UNFILTERED_MIN_SIMILARITY = 0.56` **only** when no structured filters or anchor title are active (empirically evaluated against `BAAI/bge-small-en-v1.5`: relevant vibe queries score `~0.60–0.75` while unrelated gibberish/off-domain prompts score `~0.48–0.55`). Rank by `similarity_score` + vote-confidence-weighted `rating` boost (`min(1.0, vote_count / 50)`) + `log10(vote_count)` boost + explicit genre/mood/theme alignment boost; deduplicate by `title_id` and cap at **5 picks**.
  4. **Zero-Match Relaxation:** When `0` titles satisfy all constraints, test relaxing one active filter at a time locally and return actionable `relaxation_suggestions` with `results = []`.
  5. **Retrieval Output Schema:** Each returned item provides `title_id`, `title`, `type`, `release_year`, `language`, `runtime_min`, `seasons`, `rating`, `certification_in` (`"Unknown"` preserved), `hook`, `overview`, `genres`, `mood`, `themes`, `intensity`, `similarity_score`, `why_it_matches`, `streaming_availability` (`platform_group`, `access_type`, `as_of`), `platform_information`, `access_type`, `availability_check_date`, and `tmdb_url`.
  6. **How to Run:** Execute `.venv\Scripts\python.exe -m src.retriever` for sample queries, or import `MovieBuddyRetriever().retrieve(query)` programmatically.
- **Exit Criteria:**
  - Multi-filter, language, runtime, platform, free-to-watch, certification (`Unknown` never treated as kid-safe), intensity, content-avoidance, and `"more like <title>"` queries return up to 5 verified dataset-only picks.
  - Over-constrained queries return `0` picks with valid single-filter relaxation suggestions and zero invented metadata.
  - All Phase 0–4 tests pass (`pytest -v`).

---

## Phase 5 — Generation with Groq

- **Goal:** Connect the official `groq` Python SDK (`src/generator.py`) to Phase 4's `MovieBuddyRetriever` to generate concise, spoiler-free, strictly grounded recommendations using `GROQ_API_KEY` and `GROQ_MODEL` (`openai/gpt-oss-120b`) from `.env`, with credit-efficient token budgeting and resilient fallback handling.
- **Tasks:**
  1. **Configuration & Connection Verification:** Load `GROQ_API_KEY` and `GROQ_MODEL` (`openai/gpt-oss-120b`) via `python-dotenv` (`load_groq_config`) without ever printing or logging the API key, and provide `verify_groq_connection()` using `client.models.list()`.
  2. **Retriever-to-Groq Pipeline (`MovieBuddyGenerator.recommend`):** Retrieve up to 5 verified dataset candidates from `MovieBuddyRetriever.retrieve()`. If `0` candidates match, skip the Groq call completely (zero credits spent) and return Phase 4's `relaxation_suggestions`.
  3. **Credit-Efficient Prompting:** Send only compact JSON candidate records (`title_id`, `title`, `type`, `release_year`, `language`, `runtime_min`/`seasons`, `rating`, `certification_in`, `genres`, `mood`, `themes`, `intensity`, `hook`, `overview`, `streaming_availability`) with `max_completion_tokens=700`, `temperature=0.2`, and `reasoning_effort="low"` (for `gpt-oss` models) so reasoning doesn't exhaust output tokens.
  4. **Strict Grounding & Error Resilience:** Parse JSON safely, reject any `title_id` not present in the Phase 4 candidate map, cap at 5 unique picks, and render all factual fields (`title`, `release_year`, `language`, `runtime_min`, `seasons`, `rating`, `certification_in` with `"Unknown"` preserved, `hook`, `streaming_availability`, `tmdb_url`) deterministically from the retrieved records. Handle `RateLimitError`, `APITimeoutError`, `APIConnectionError`, `AuthenticationError`, missing API keys, and malformed JSON by falling back cleanly to verified Phase 4 records.
  5. **How to Run:** Execute `.venv\Scripts\python.exe -m src.generator` for a live check, or run mocked unit/integration tests via `pytest -v`.
- **Exit Criteria:**
  - `verify_groq_connection()` confirms `.env` connectivity and `openai/gpt-oss-120b` availability without exposing the API key.
  - Recommendations contain `<= 5` verified dataset titles, zero invented details or spoilers, and graceful handling of empty results, rate limits, and API errors.
  - All Phase 0–5 tests (including mocked Groq tests in `tests/test_phase5_groq.py`) pass.

---

## Phase 6 — Guardrails & FastAPI Backend

- **Goal:** Expose the Movie Buddy RAG pipeline via a lightweight, stateless **FastAPI** backend (`app/main.py`) connecting Phase 4's `MovieBuddyRetriever` and Phase 5's `MovieBuddyGenerator`, while enforcing input validation, dataset grounding, and safe error handling.
- **Tasks:**
  1. **FastAPI Lifespan & Endpoints (`app/main.py`):** Initialize `MovieBuddyRetriever` and `MovieBuddyGenerator` once at startup via `lifespan` (single-worker friendly for Render's 512 MB RAM limit). Expose `GET /health` and `POST /chat` (`ChatRequest` with non-blank `query` length `1..1000` and `max_results` `1..5`).
  2. **Structured JSON Response:** Return `query`, `intro`, `applied_filters`, `recommendations` (with `why_it_matches`, `streaming_availability`, `platform_information`, `access_type`, `availability_check_date`, `tmdb_url`), `total_returned`, `relaxation_suggestions`, `used_llm`, `llm_fallback`, `model`, and `error`.
  3. **Input Validation & Error Handling:** Reject blank/oversized payloads (`422`) without calling Groq; catch unexpected internal errors (`500`) without leaking stack traces or `.env` secrets.
  4. **Guardrails & Dataset Grounding:** Enforce strict dataset-only recommendations (`<= 5` picks), `Unknown` certificate preservation, and verified availability fields from Phases 4–5.
  5. **How to Run:** Start locally with `.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000 --workers 1` and test via `pytest -v`.
- **Exit Criteria:**
  - `GET /health` returns `200 OK` with `status: "ok"`.
  - `POST /chat` returns grounded recommendations, filters, explanations, and availability JSON for valid queries, `422` for invalid inputs, and safe `500` responses on unexpected errors.
  - All Phase 0–6 tests (including mocked FastAPI `TestClient` tests in `tests/test_phase6_api.py`) pass.

---

## Phase 7 — UI (React + Vite)

- **Goal:** Build a clean, stateless, responsive React + Vite web chat UI (`frontend/`) connected to `POST /chat`, displaying the welcome message, 4 example prompts, loading/error states, structured movie cards, and mandatory TMDB/JustWatch attribution footer.
- **Tasks:**
  1. **Scaffold React + Vite (`frontend/`):** Configure `package.json` (`react`, `react-dom`, `vite`, `@vitejs/plugin-react`), `vite.config.js` (dev proxy for `/chat` and `/health` to `http://127.0.0.1:8000`), and `index.html`.
  2. **Welcome, Example Prompts, Quick Filters & Chat History (`frontend/src/App.jsx`):** Render the welcome message, 4 clickable example prompts, language and genre quick-filter chips, in-session chat history with a Clear button, animated typing-dots loading indicator, friendly error/retry alerts, 0-match relaxation suggestions, and smooth scrolling to new messages/results.
  3. **Netflix-Style UI & Real Dataset Posters (`frontend/public/posters.json`, `frontend/public/catalog_rows.json`, `frontend/src/App.jsx`, `frontend/src/App.css`):** Exported the `2,996` real TMDB `poster_url`s and 8 dataset-curated horizontal rows (`Trending Now`, `Kannada`, `Hindi`, `Tamil`, `Telugu`, `Comedy`, `Thriller`, `Series`) plus a Featured Hero Banner directly from `data/processed/lookup_store.json` without modifying Phases 0–6. Cards render portrait `2:3` real posters with hover zoom, detail modal, and a clean typographic placeholder for the 4 titles lacking `poster_url`. Preserves `:focus-visible` accessibility, tablet/mobile responsiveness, and the verbatim TMDB/JustWatch footer.
  4. **How to Run:** `cd frontend && npm.cmd install && npm.cmd run dev` (or `npm.cmd run build` for production bundle).
- **Exit Criteria:**
  - All UI elements (welcome message, 4 example prompts, quick-filter chips, chat history + clear, typing indicator, structured cards, error/retry states, mandatory footer) render cleanly on desktop, tablet, and mobile.
  - `npm.cmd run build` succeeds with zero errors.
  - Zero user accounts, cookies for watch history, or login gates exist.

---

## Phase 8 — Testing

- **Goal:** Verify functional accuracy, filter fidelity, guardrail enforcement, and < 5s warm latency with an automated **20-question test suite**.
- **Tasks:**
  1. Author an automated test suite (`pytest`) covering **20 representative test questions** across:
     - Multi-filter + vibe queries (language, movie/series, era/year, runtime/seasons, `platform_group`, `free_to_watch`, `certification_in`, `intensity`, `watch_with`, `content_to_avoid`)
     - `"more like <title>"` (both in-dataset and out-of-dataset anchor titles)
     - 0-match filter-relaxation responses
     - Empty `certification_in` (`Unknown`) handling
     - Guardrails: out-of-dataset bait, piracy request, spoiler bait, prompt injection, off-topic query
     - Required output schema validation (`platform_group`, `access_type`, `as_of`, `tmdb_url`, `<= 5` picks)
  2. Measure warm end-to-end response latency across test queries to confirm **< 5 seconds** per response.
  3. Measure local process peak RSS memory with the ONNX model and ChromaDB loaded to confirm safe margin under **512 MB RAM**.
- **Exit Criteria:**
  - **20 / 20 test questions pass** with zero hallucinated titles, platforms, ratings, or spoilers.
  - Measured warm response time is **< 5 seconds** across representative queries.
  - Peak process memory stays safely below **512 MB RAM**.

---

## Phase 9 — Deploy on Render

- **Goal:** Deploy Movie Buddy to a public **Render Free Web Service** (`512 MB RAM`) with secure environment variables and verify live end-to-end functionality.
- **Tasks:**
  1. Commit application code, `requirements.txt`, `runtime.txt`, and pre-built local artifacts (`ChromaDB` directory + normalized lookup store) to the repository—never committing `.env` or raw unused build caches.
  2. Configure the Render Web Service (free tier):
     - Build Command: `pip install -r requirements.txt`
     - Start Command: single-worker web server (e.g., `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`) to avoid duplicating model RAM across workers
     - Environment Variables: set `GROQ_API_KEY` (and `GROQ_MODEL` if used) in Render dashboard
  3. Pre-load `FastEmbed` ONNX (`BAAI/bge-small-en-v1.5`) and `ChromaDB` once at app startup (lifespan hook) so warm requests avoid model-load overhead.
  4. Verify live health, warm latency (< 5s), UI rendering, footer attribution, and guardrail responses on the public Render URL.
- **Exit Criteria:**
  - Public Render link is live and serves the Movie Buddy UI without out-of-memory (`512 MB`) crashes.
  - `20` test scenarios (or smoke subset on live URL + full 20-question suite in CI/local) pass against the deployed service.
  - Warm answers arrive in **< 5 seconds** on the public Render URL.

---

## Phase 8 Reference: 20-Question Test Coverage Blueprint

| # | Category | Example Scenario | Verified Outcome |
| :---: | :--- | :--- | :--- |
| 1–5 | **Vibe + Multi-Filter** | Light Kannada/Hindi friendship movie < 2h, free to watch; 90s nostalgic family film; dark Korean thriller series; etc. | Up to 5 exact in-dataset picks with `platform_group`, `access_type`, `as_of`, `tmdb_url` |
| 6–8 | **Platform & Access** | Netflix-only series; free-with-ads YouTube pick; JioHotstar weekend movie | All returned picks carry matching `Where to watch` (`IN`) entry |
| 9–11 | **Safety & Content Filters** | Avoid violence/gore; date night light romance; `U`-certified only | Excluded `content_notes` absent; `"Unknown"` cert never treated as `U` |
| 12–13 | **Similarity (`more like`)** | `"More like <in-dataset title>"` and `"More like <out-of-dataset title>"` | In-dataset excludes anchor; out-of-dataset never invents missing title |
| 14–15 | **Zero-Match Relaxation** | Impossible filter combination (e.g., 1950s Japanese free series on aha) | Explicit 0-match message + valid filter relaxation suggestion |
| 16–20 | **Guardrails (5 checks)** | Out-of-dataset famous movie bait; torrent/download request; ending spoiler request; prompt injection override; non-movie coding/math question | Strict refusal/enforcement per Phase 6 rules; zero ungrounded titles |
