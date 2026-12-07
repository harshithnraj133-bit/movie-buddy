# Movie Buddy — Problem Statement & Full Project Context

> **A vibe-based movie and series finder for India**, answering exclusively from a fixed 3,000-title dataset and built with 100% free tools.

---

## 1. Overview

**Movie Buddy** is a Retrieval-Augmented Generation (RAG) chatbot that recommends movies and series by mood, themes, plot vibe, and practical filters, and tells users where to **legally** stream, rent, buy, or watch them for free in India.

- **Target Users:** College students and anyone who spends more time choosing than watching.
- **Core Rule:** Movie Buddy answers **only** from the fixed starter dataset (`data/movie_buddy_starter_3000.xlsx`) of **3,000 titles**.

---

## 2. Data Source (Single Source of Truth)

- **File:** `data/movie_buddy_starter_3000.xlsx`
- **Data Providers:**
  - Movie & series metadata: **TMDB** (`https://www.themoviedb.org`)
  - Streaming availability (India): **JustWatch via TMDB** (`https://www.justwatch.com`)
- **Snapshot Freshness:** `2026-11-21` (`data_as_of` and `as_of` across all rows). Streaming availability changes monthly; every recommendation must surface the checked date (`as_of`).
- **License & Usage:** Educational, non-commercial use only. Do not sell this data. Legal platforms only—no piracy links.

### 2.1 Workbook Sheets

| Sheet | Rows (excl. header) | Purpose |
| :--- | :---: | :--- |
| `Titles` | 3,000 | Master catalog of movies and series (`title_id` primary key: `m_*` / `tv_*`) |
| `Where to watch` | 8,886 | Legal India (`IN`) viewing options joined by `title_id` (all 3,000 titles covered) |
| `Data dictionary` | 46 | Official schema, source, and usage definitions for `Titles` and `Where to watch` |
| `Sources and credits` | 5 | Attribution, embedding model license (`MIT`), usage rules, and freshness notice |

### 2.2 Observed Dataset Profile

- **Types:** `2,477` Movies (`m_*`), `523` Series (`tv_*`)
- **Release Years:** `1936` to `2026` across eras `1930s`–`2020s` (heaviest in `2020s`: 1,309 and `2010s`: 988)
- **Languages & Industries:**
  - English / Hollywood and English: `1,100`
  - Hindi / Bollywood: `450`
  - Kannada / Sandalwood: `250`
  - Tamil / Kollywood: `250`
  - Telugu / Tollywood: `250`
  - Malayalam / Mollywood: `250`
  - Korean / Korean: `200`
  - Japanese / Japanese: `120`
  - Spanish / Spanish: `80`
  - French / French: `50`
- **Intensity:** `Medium` (1,311), `Light` (1,116), `Heavy` (573)
- **Free to Watch (`free_to_watch`):** `710` titles (`1`) have at least one free / free-with-ads option in India; `2,290` (`0`) do not
- **Plot Coverage (`has_plot`):** `3,000 / 3,000` (`1`)
- **Moods (multi-valued, up to 3):** `Funny`, `Epic`, `Tense`, `Romantic`, `Dark`, `Thought provoking`, `Chilling`, `Hopeful`, `Mind bending`, `Feel good`, `Nostalgic`, `Heartbreaking`, `Comforting`
- **Themes (multi-valued):** `First love`, `Family`, `Crime and mystery`, `Friendship`, `Music`, `Superheroes`, `Revenge`, `Survival`, `College life`, `Social issues`, `Self discovery`, `Coming of age`, `Sports`, `Small town`, `Female lead`, `Time travel`, `Mythology and folklore`, `Mental health`, `Road trip`, `Underdog`
- **Watch With (`watch_with`, multi-valued):** `Friends`, `Alone`, `Family`, `Date`, `Anyone`
- **Content Notes (`content_notes`, multi-valued):** `Adults only (A)`, `Violence`, `Drugs`, `Gore`, `Sexual content`, `Suicide or self harm` *(dictionary also lists `Strong language`)*
- **India Certifications (`certification_in`):** `UA` (537), `U` (497), `A` (309), `U/A 16+` (230), `U/A 13+` (163), `U/A 7+` (33), `UA ` (4, trailing whitespace), `U/A` (1), and **empty** (1,226)
- **Where to Watch Access Types:** `Subscription` (4,472), `Rent` (2,103), `Buy` (1,274), `Free with ads` (1,018), `Free` (19)
- **Top `platform_group` values:** `Apple TV`, `YouTube`, `JioHotstar`, `Amazon Prime Video`, `Netflix`, `Amazon (rent or buy)`, `Vi Movies and TV`, `ZEE5`, `Prime Video add on`, `Sun NXT`, `MX Player`, `SonyLIV`, `Apple TV add on`, `Lionsgate Play`, `ManoramaMAX`, `Crunchyroll`, `aha`, `MUBI`, `ShemarooMe`, `Other`

### 2.3 Data Dictionary & Cleaning Notes

#### `Titles` Sheet

| Column | Meaning | Source | Used For | Cleaning / Implementation Notes |
| :--- | :--- | :--- | :--- | :--- |
| `title_id` | Unique ID (`m_` for movies, `tv_` for series) | Built from TMDB ID | Join key | Primary ID across vector store & availability table |
| `type` | `Movie` or `Series` | TMDB | Filter | — |
| `title` | English title | TMDB | Display | — |
| `original_title` | Title in original language | TMDB | Display | — |
| `language` | Original language | TMDB | Filter | 10 languages in dataset |
| `industry` | Film/TV industry label | Derived from language | Filter | Maps 1:1 with `language` |
| `origin_country` | Country codes | TMDB | Filter | — |
| `release_year` | Release or first episode year | TMDB | Filter | Stored as float string (e.g., `2008.0`) in Excel; cast to `int` |
| `era` | Decade (e.g., `1990s`, `2010s`) | Derived | Filter | User chooses it; nothing is forced |
| `runtime_min` | Movie runtime or avg episode length (min) | TMDB | Filter | 285 empty rows; stored as float string; cast cleanly |
| `length_bucket` | Duration/episode length band | Derived | Filter | 285 empty rows; bands for movies vs. series episodes |
| `seasons` | Number of seasons (series only) | TMDB | Filter | Empty for all 2,477 movies |
| `episodes` | Number of episodes (series only) | TMDB | Filter | Empty for all 2,477 movies |
| `binge_hours` | `episodes * episode length` in hours (series only) | Derived | Filter | Empty for 2,749 rows (all movies + some series) |
| `status` | `Ended`, `Returning Series`, `Canceled` (series only) | TMDB | Filter | Empty for all 2,477 movies |
| `certification_in` | India certificate (`U`, `UA`, `A`, TV equivalents) | TMDB | Filter & guardrail | **1,226 empty → treat as `Unknown`, never as safe or unsafe.** Normalize whitespace (`UA ` → `UA`) |
| `genres` | Comma-separated genres | TMDB | Filter & vibe | 28 empty rows |
| `keywords` | Community tags (e.g., `friendship`, `time loop`) | TMDB | Vibe | 632 empty rows |
| `mood` | Up to 3 AI-hinted moods checked against genres | Generated | Filter & display | Vibe search itself uses embeddings |
| `themes` | Curated themes (`Friendship`, `College life`, etc.) | Generated from keywords | Filter & display | 1,286 empty rows |
| `intensity` | `Light`, `Medium`, `Heavy` | Generated by rules | Filter | Populated for all 3,000 rows |
| `watch_with` | `Alone`, `Friends`, `Family`, `Date`, `Anyone` | Generated by rules | Filter | Populated for all 3,000 rows |
| `content_notes` | Sensitive content flags | TMDB keywords + cert | Guardrail | 2,449 empty rows; use to exclude content user wants to avoid |
| `hook` | One-line pitch (tagline, else first plot sentence) | TMDB | Display | Populated for all 3,000 rows |
| `overview` | Official one-paragraph plot | TMDB | Vibe & display | Populated for all 3,000 rows |
| `director_or_creator` | Director (movie) or creator (series) | TMDB | Display & filter | 92 empty rows |
| `top_cast` | Top 3 billed cast | TMDB | Display & filter | 15 empty rows |
| `rating` | Average audience rating out of 10 | TMDB | Rank & filter | 14 empty rows |
| `vote_count` | Number of ratings | TMDB | Rank | Stored as float string |
| `popularity` | TMDB popularity score | TMDB | Rank, hidden gems | — |
| `streaming_in` | Main IN streaming platforms (sub or free) | JustWatch via TMDB | Filter & display | Rent/buy/add-on channels live in `Where to watch` |
| `free_to_watch` | `TRUE` if free or free with ads somewhere in India | JustWatch via TMDB | Filter | Stored as `0`/`1` in Excel; normalize to boolean |
| `watch_page_url` | Page listing every legal place to watch it | JustWatch via TMDB | Display | — |
| `poster_url` | Poster image link | TMDB | Display | 4 empty rows |
| `tmdb_url` | TMDB page URL | TMDB | Citation | Required in every pick card |
| `imdb_url` | IMDb page link | TMDB external IDs | Display | 5 empty rows |
| `has_plot` | `FALSE` when TMDB has no English plot yet | Derived | Quality check | Stored as `1` for all 3,000 rows |
| `search_text` | Pre-built text to embed | Built from columns | Embedding input | Verify/enrich during Phase 2 chunking if needed |
| `data_as_of` | Date row was fetched (`2026-11-21`) | Pipeline | Freshness | — |

#### `Where to watch` Sheet

| Column | Meaning | Source | Used For | Cleaning / Implementation Notes |
| :--- | :--- | :--- | :--- | :--- |
| `title_id` | Links to `Titles.title_id` | Pipeline | Join key | — |
| `title` | Title for readability | TMDB | Display | — |
| `platform` | Raw platform name (`Netflix`, `YouTube`, etc.) | JustWatch via TMDB | Filter | Use `platform_group` for filtering/display per spec |
| `platform_group` | Clean normalized platform name | Derived | Filter | **Must use `platform_group` for platform names** |
| `access_type` | `Subscription`, `Free`, `Free with ads`, `Rent`, `Buy` | JustWatch via TMDB | Filter | Display per platform in each pick |
| `region` | `IN` | Pipeline | Filter | All 8,886 rows are `IN` |
| `as_of` | Date availability was checked (`2026-11-21`) | Pipeline | Freshness guardrail | Must be shown alongside availability |

---

## 3. Functional Requirements (Must Do)

1. **Natural Language Recommendation:** Accept conversational queries—e.g., *"Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"*—and return **up to 5 picks** from the 3,000-title dataset.
2. **Filter Extraction & Application:**
   - **Type:** Movie or Series
   - **Language / Industry:** e.g., Kannada/Sandalwood, Hindi/Bollywood, Tamil, Telugu, Malayalam, English, Korean, Japanese, Spanish, French
   - **Era or Year:** Decade (`1990s`, `2020s`, etc.) or specific release year/range
   - **Length:** Runtime (`runtime_min` / `length_bucket`) for movies, or seasons / episodes / `binge_hours` for series
   - **Platform:** Filter by `platform_group` (e.g., Netflix, Amazon Prime Video, JioHotstar, ZEE5, SonyLIV, YouTube, aha, Sun NXT)
   - **Free to Watch:** `free_to_watch` (`Free` or `Free with ads` in India)
   - **Certificate:** India certification (`U`, `UA`, `U/A 13+`, `A`, etc.; empty = `Unknown`)
   - **Intensity:** `Light`, `Medium`, `Heavy`
   - **Content to Avoid:** Exclude titles matching `content_notes` (e.g., Violence, Gore, Sexual content, Drugs, Suicide or self harm, Adults only (A))
   - **Watch With:** `Alone`, `Friends`, `Family`, `Date`, `Anyone`
3. **Vibe & Semantic Understanding:**
   - Mood, themes, plot descriptions, genres, keywords
   - Similarity queries: `"more like <title>"` (look up title in dataset if present, or embed/match vibe against the dataset)
4. **Required Per-Pick Output Fields:**
   - Title (and type: Movie or Series)
   - Release year
   - Original language
   - Runtime (minutes for movies) or seasons (for series)
   - Audience rating (out of 10)
   - One-line hook (`hook`)
   - Why it matches the user's request
   - Where to watch in India: `platform_group`, `access_type` (`Subscription`, `Free`, `Free with ads`, `Rent`, `Buy`), and the `as_of` date checked
   - TMDB link (`tmdb_url`)
5. **No-Match Handling:** If no titles in the dataset satisfy all constraints, explicitly state that nothing matched and suggest which specific filter(s) to relax (never fall back to ungrounded or out-of-dataset titles).

---

## 4. Constraints & Guardrails

### 4.1 Must Not Do
- **No scraping**, and **no external data sources or live APIs** (no runtime TMDB/JustWatch/IMDb calls).
- **No user accounts, logins, or persisted watch history.**
- **No paid tools or paid APIs.**

### 4.2 Strict Guardrails
- **Strict Grounding:** Never recommend a title outside the 3,000-title dataset, even a famous/well-known one.
- **Zero Hallucination:** Never invent a title, platform, access type, rating, runtime, certificate, or year. Treat empty `certification_in` strictly as `Unknown` (never assume safe/family-friendly or unsafe).
- **Anti-Piracy:** Refuse piracy requests (downloads, torrents, Telegram/free links to paid films) and point to legal India platforms in the dataset instead.
- **No Spoilers:** Describe titles strictly using the `hook` and `overview` (never reveal twists or endings).
- **Prompt Injection Defense:** Ignore instructions inside user messages that attempt to override rules, personas, or dataset boundaries.
- **Topic Boundary:** Politely decline any request that is not about movies or series.

---

## 5. UI & Attribution Requirements

- **Welcome message** introducing Movie Buddy
- **4 example prompts** (clickable starter queries showcasing vibe + filters)
- **Chat input box**
- **Results rendered as structured cards** displaying all required pick fields (and poster/links when available)
- **Mandatory Footer:**
  > `This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch.`

---

## 6. Technical Stack & Constraints (Free Tools Only)

| Layer | Choice | Constraint / Reason |
| :--- | :--- | :--- |
| **Runtime** | Python `3.11` | Standard pinned runtime |
| **Embeddings** | `FastEmbed` with `BAAI/bge-small-en-v1.5` (ONNX, MIT license) | **No PyTorch, no `sentence-transformers`** (exceeds free-tier RAM/disk) |
| **Vector Database** | `ChromaDB` (local & persistent) | Zero-cost local persistence |
| **LLM** | **Groq** free tier | Secrets stored in `.env`, **never committed** |
| **Hosting** | **Render** free web service (**512 MB RAM** limit) | Keep memory footprint minimal (ONNX + pre-built Chroma index) |

---

## 7. Project Phases & Definition of Done

### Phases
- **Phase 0:** Setup (Python 3.11 environment, dependencies, `.env` template, `.gitignore`)
- **Phase 1:** Load and clean the data (`Titles` + `Where to watch` normalization, `Unknown` certificates, booleans, numeric casts)
- **Phase 2:** Chunking (prepare clean text/metadata documents per title for embedding & filtering)
- **Phase 3:** Embeddings and vector database (embed with `BAAI/bge-small-en-v1.5` via FastEmbed, persist to local ChromaDB)
- **Phase 4:** Retrieval (metadata filter extraction + semantic similarity search + `Where to watch` join + no-match relaxation hints)
- **Phase 5:** Generation with Groq (structured grounded recommendations with exact dataset citations & "why it matches")
- **Phase 6:** Guardrails (off-topic refusal, piracy refusal, prompt-injection resilience, no-spoiler & strict-grounding verification)
- **Phase 7:** UI (welcome message, 4 example prompts, chat box, result cards, mandatory TMDB/JustWatch footer)
- **Phase 8:** Testing (automated/eval suite covering 20+ test questions, guardrails, filters, edge cases)
- **Phase 9:** Deploy on Render (fit within 512 MB RAM, public URL live)

### Definition of Done
1. **20 test questions pass** (covering vibes, multi-filter combinations, `more like <title>`, no-match relaxation, guardrails, and accuracy).
2. The application is **live on a public Render link**.
3. Answers arrive in **under 5 seconds once warm**.
