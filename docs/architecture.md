# Movie Buddy — System Architecture

> Architecture derived from [problemStatement.md](file:///c:/Users/harsh/movie%20buddy/docs/problemStatement.md). Designed for **Python 3.11**, **100% free tools**, **< 5s warm response latency**, and **512 MB RAM** on Render free tier by separating heavy data preparation (**Offline Ingestion**) from lightweight query serving (**Online Retrieval & Generation**).

---

## 1. System Overview: Offline vs. Online Split

To fit within Render's **512 MB RAM** limit without PyTorch or `sentence-transformers`, all Excel parsing, cleaning, ONNX embedding generation, and vector indexing happen **offline**. The **online** service loads only the pre-built `ChromaDB` index, a compact normalized metadata/availability lookup store, and the lightweight `FastEmbed` (`BAAI/bge-small-en-v1.5` ONNX) query encoder.

```mermaid
flowchart LR
    subgraph OFFLINE["Offline Ingestion"]
        XLSX["data/movie_buddy_starter_3000.xlsx<br/>Titles 3,000 and Where to watch 8,886"]
        CLEAN["Phase 1: Load and Clean<br/>Normalize types, certs, booleans"]
        CHUNK["Phase 2: Chunk and Shape<br/>1 canonical doc per title_id"]
        EMBED["Phase 3: FastEmbed ONNX<br/>BAAI/bge-small-en-v1.5"]
        XLSX --> CLEAN
        CLEAN --> CHUNK
        CHUNK --> EMBED
    end

    subgraph ARTIFACTS["Persisted Local Artifacts"]
        CHROMA["ChromaDB Persistent Store<br/>3,000 title vectors and filter metadata"]
        STORE["Normalized Lookup Store<br/>Full title details and IN Where to watch"]
    end

    subgraph ONLINE["Online Serving on Render 512 MB RAM"]
        UI["Web Chat UI<br/>Welcome, 4 prompts, cards, TMDB footer"]
        GUARD["Guardrails and Query Parser<br/>Topic, piracy, injection, filters"]
        RET["Phase 4: Hybrid Retrieval<br/>ChromaDB, exact filter, W2W join"]
        GEN["Phase 5: Groq Free Tier LLM<br/>Grounded picks, no spoilers"]
        UI --> GUARD
        GUARD --> RET
        RET --> GEN
        GEN --> UI
    end

    EMBED --> CHROMA
    CLEAN --> STORE
    CHROMA --> RET
    STORE --> RET
```

---

## 2. Offline Ingestion Pipeline (Phases 1–3)

The offline pipeline runs ahead of deployment against the single source of truth (`data/movie_buddy_starter_3000.xlsx`) and produces deterministic, read-only artifacts for the web service.

```mermaid
flowchart TD
    SRC["Source Workbook<br/>data/movie_buddy_starter_3000.xlsx"]
    T_SHEET["Read Titles Sheet<br/>3,000 rows: 2,477 Movies, 523 Series"]
    W_SHEET["Read Where to watch Sheet<br/>8,886 rows: region IN, as_of 2026-11-21"]

    SRC --> T_SHEET
    SRC --> W_SHEET

    subgraph P1["Phase 1 Data Cleaning and Normalization"]
        CAST["Cast Numerics and Booleans<br/>release_year, runtime_min, seasons, rating to numbers<br/>free_to_watch 0 or 1 to bool, has_plot 1 to bool"]
        CERT["Normalize certification_in<br/>Strip whitespace UA to UA<br/>Map 1,226 empty values to Unknown"]
        MULTI["Parse Multi-Valued Columns<br/>genres, mood, themes, watch_with,<br/>content_notes, keywords"]
        W2W_NORM["Group Where to watch by title_id<br/>Keep platform_group, access_type,<br/>region IN, as_of"]
    end

    T_SHEET --> CAST
    CAST --> CERT
    CERT --> MULTI
    W_SHEET --> W2W_NORM

    subgraph P2["Phase 2 Document and Metadata Construction"]
        DOC["Build 1 Document per title_id<br/>Use search_text or fallback from title, type,<br/>language, genres, mood, themes, hook, overview"]
        META["Build Filterable Scalar Metadata<br/>title_id, type, language, industry, era,<br/>release_year, runtime_min, length_bucket,<br/>seasons, binge_hours, certification_in,<br/>intensity, free_to_watch, rating, popularity"]
        FULL["Build Full Display and Join Record<br/>hook, overview, tmdb_url, poster_url,<br/>watch_page_url, content_notes, watch_with,<br/>mood, themes, Where to watch list"]
    end

    MULTI --> DOC
    MULTI --> META
    MULTI --> FULL
    W2W_NORM -->|"Joined via title_id"| FULL

    subgraph P3["Phase 3 Embedding and Persistence"]
        FE["FastEmbed ONNX MIT<br/>BAAI/bge-small-en-v1.5<br/>Batch encode 3,000 documents"]
        VDB["ChromaDB Persistent Directory<br/>Collection: movie_buddy_titles"]
        LDB["SQLite or JSON Lookup Store<br/>Keyed by title_id"]
    end

    DOC --> FE
    FE --> VDB
    META --> VDB
    FULL --> LDB
```

### 2.1 Offline Design Decisions

| Concern | Decision | Rationale from `problemStatement.md` |
| :--- | :--- | :--- |
| **Chunking Granularity** | **1 chunk = 1 `title_id`** (3,000 chunks total) | Each title already has a concise `search_text`, `hook`, and one-paragraph `overview`. Splitting titles into smaller chunks would fragment metadata and risk duplicate picks. |
| **Embedding Model** | `FastEmbed` + `BAAI/bge-small-en-v1.5` (ONNX) | Explicitly required; avoids PyTorch and `sentence-transformers` to stay within Render's 512 MB RAM ceiling. |
| **Certificate Guardrail** | Empty `certification_in` → `"Unknown"` | 1,226 rows lack an India certificate; `"Unknown"` must never be treated as family-safe (`U`) or adults-only (`A`). |
| **Platform Naming** | Index and display `platform_group` | Data dictionary specifies using `platform_group` (e.g., `Amazon Prime Video`, `JioHotstar`, `Netflix`) for clean filtering and display. |
| **Freshness Tracking** | Preserve `as_of` (`2026-11-21`) per availability entry | Streaming availability changes monthly; every recommendation card must display when availability was checked. |
| **Zero-Network Ingestion** | Read exclusively from local `.xlsx` | Satisfies "no scraping, no other data sources or APIs." |

### 2.2 Persisted Data Artifacts

```mermaid
flowchart LR
    subgraph CHROMA_NODE["ChromaDB Vector Store"]
        C1["ID: title_id m_id or tv_id<br/>Embedding: 384-d BGE-small vector<br/>Document: search_text"]
        C2["Scalar Metadata for Pre-Filtering<br/>type, language, industry, release_year, era,<br/>runtime_min, length_bucket, seasons, binge_hours,<br/>certification_in, intensity, free_to_watch, rating"]
    end

    subgraph LOOKUP_NODE["Normalized Lookup Store"]
        L1["Display and Citation Fields<br/>title, original_title, hook, overview,<br/>poster_url, tmdb_url, imdb_url, watch_page_url"]
        L2["Multi-Valued and Guardrail Fields<br/>genres, mood, themes, watch_with,<br/>content_notes, director_or_creator, top_cast"]
        L3["Where to Watch IN Array<br/>platform_group, access_type, as_of"]
    end

    C1 -->|"Joined by title_id"| L1
    C1 -->|"Joined by title_id"| L2
    C1 -->|"Joined by title_id"| L3
```

---

## 3. Online Retrieval, Guardrails & Generation Pipeline (Phases 4–7)

At runtime, the application boots with a single cached `FastEmbed` ONNX model, an open persistent `ChromaDB` client, and the in-memory/SQLite lookup store. Every user turn follows a strict **guardrail → structured parse → hybrid retrieve → grounded generate → verify** flow.

```mermaid
flowchart TD
    USER["User Message in Chat UI"]

    subgraph G_IN["Step 1 Input Guardrails"]
        INJ{"Prompt Injection<br/>Attempt?"}
        STRIP["Ignore Override Instructions<br/>Enforce system rules"]
        PIR{"Piracy or Free<br/>Paid Link?"}
        TOP{"Off-Topic<br/>Not Movies or Series?"}
        REF_PIR["Refuse Piracy Request<br/>Suggest legal IN platforms from dataset"]
        REF_TOP["Polite Topic Refusal<br/>Movie Buddy only helps with movies and series"]
    end

    USER --> INJ
    INJ -->|"Detected"| STRIP
    INJ -->|"Clean"| PIR
    STRIP --> PIR
    PIR -->|"Yes"| REF_PIR
    PIR -->|"No"| TOP
    TOP -->|"Yes"| REF_TOP

    subgraph PARSE["Step 2 Query Understanding"]
        EXT["Groq Free Tier Filter and Vibe Parser<br/>type, language, era, year, runtime, seasons,<br/>platform_group, free_to_watch, certificate,<br/>intensity, watch_with, content_to_avoid,<br/>more_like_title, semantic_vibe_query"]
    end

    TOP -->|"No"| EXT

    subgraph RETRIEVE["Step 3 Hybrid Retrieval and Join"]
        ANCHOR{"More like<br/>title query?"}
        LOOKUP_ANC["Check Dataset for Anchor Title<br/>If found: use anchor vibe and exclude self<br/>If missing: embed query vibe, never invent"]
        Q_EMB["Encode Vibe Query<br/>FastEmbed BAAI/bge-small-en-v1.5 ONNX"]
        CH_QUERY["Query ChromaDB<br/>Apply scalar where-filters and top-K search"]
        POST_FILT["Exact Post-Filter and W2W Join<br/>Enforce platform_group, free_to_watch,<br/>watch_with, content_notes exclusions<br/>Join Where to watch IN rows"]
        COUNT{"Matches at<br/>least 1?"}
        RELAX["No-Match Handler<br/>Explain 0 matches and suggest<br/>filters to relax, no external fallback"]
        RANK["Select Up to 5 Picks<br/>Rank by vibe similarity and rating"]
    end

    EXT --> ANCHOR
    ANCHOR -->|"Yes"| LOOKUP_ANC
    ANCHOR -->|"No"| Q_EMB
    LOOKUP_ANC --> CH_QUERY
    Q_EMB --> CH_QUERY
    CH_QUERY --> POST_FILT
    POST_FILT --> COUNT
    COUNT -->|"No"| RELAX
    COUNT -->|"Yes"| RANK

    subgraph GEN_OUT["Step 4 Grounded Generation and Verification"]
        LLM["Groq Free Tier Generation<br/>Context: ONLY retrieved pick records<br/>No spoilers: hook and overview only<br/>Unknown cert stays Unknown"]
        VERIFY["Output Grounding Check<br/>Verify title_id, title, year, platforms,<br/>access_type, as_of, tmdb_url match dataset"]
        CARDS["Render Result Cards and Footer<br/>TMDB and JustWatch attribution"]
    end

    RANK --> LLM
    LLM --> VERIFY
    VERIFY --> CARDS
    RELAX --> CARDS
    REF_PIR --> CARDS
    REF_TOP --> CARDS
```

### 3.1 Online Filter & Ranking Logic

1. **Scalar Pre-Filters (ChromaDB `where` clause):**
   - `type` (`Movie` / `Series`)
   - `language` / `industry` (supports multi-language requests like *"Kannada or Hindi"*)
   - `era` or `release_year` bounds
   - `runtime_min` / `length_bucket` (movies) or `seasons` / `binge_hours` (series)
   - `intensity` (`Light`, `Medium`, `Heavy`)
   - `free_to_watch` (`True` when user asks for free)
   - `certification_in` (when user requests specific rating; titles with `Unknown` are **excluded** from strict `"family-safe / U only"` filters rather than assumed safe)
2. **Exact Set Post-Filters (Lookup Store):**
   - **Content to avoid:** Exclude any `title_id` whose `content_notes` intersects user-avoided categories (`Violence`, `Gore`, `Sexual content`, `Drugs`, `Suicide or self harm`, `Adults only (A)`). Note: if user asks to avoid adult content, also handle `certification_in == "A"` and cautious handling for `"Unknown"` if requested.
   - **Platform (`platform_group`) & Access Type:** Verify at least one `Where to watch` row matches requested `platform_group` (e.g., `Netflix`, `JioHotstar`, `YouTube`) and `access_type` (`Free` / `Free with ads` when *"free to watch"* is requested).
   - **Watch With (`watch_with`) / Mood / Themes:** Boost or filter when explicitly requested.
3. **No-Match Relaxation Strategy:**
   - When strict filters yield `0` results, sequentially test relaxing one constraint at a time (e.g., `free_to_watch`, `platform_group`, `runtime_min`, `language`, `era`) against the local index to tell the user *which specific filter* to relax to unlock matches—without ever pulling titles outside the 3,000-title dataset.

---

## 4. UI & Output Contract (Phase 7)

```mermaid
flowchart TD
    PAGE["Movie Buddy Web UI"]
    HEAD["Welcome Message<br/>Introduces India vibe-based finder for 3,000 titles"]
    PROMPTS["4 Clickable Example Prompts<br/>Showcase vibe, language, length, and free filters"]
    INPUT["Stateless Chat Box<br/>No login, no account, no saved watch history"]
    RESULTS["Up to 5 Recommendation Cards"]
    CARD_FIELDS["Per-Card Required Fields<br/>Title, Movie or Series, Year, Language<br/>Runtime in min or Seasons, Rating out of 10<br/>One-line hook and Why it matches<br/>India Where to Watch: platform_group, access_type, as_of<br/>TMDB link citation"]
    FOOTER["Mandatory Attribution Footer<br/>This product uses the TMDB API but is not endorsed<br/>or certified by TMDB. Streaming availability by JustWatch."]

    PAGE --> HEAD
    PAGE --> PROMPTS
    PAGE --> INPUT
    PAGE --> RESULTS
    RESULTS --> CARD_FIELDS
    PAGE --> FOOTER
```

---

## 5. Non-Functional Architecture & Deployment Constraints (Phases 8–9)

| Requirement | Architectural Safeguard |
| :--- | :--- |
| **512 MB RAM Limit (Render Free)** | Load `FastEmbed` ONNX (`BAAI/bge-small-en-v1.5`) once as a process-wide singleton; keep `ChromaDB` persistent on disk; avoid PyTorch, `sentence-transformers`, and large in-memory DataFrames at runtime. |
| **< 5s Warm Latency** | Pre-compute all 3,000 embeddings offline. Warm query path performs: (1) fast Groq filter parse, (2) single ~10–30 ms ONNX query embedding + ChromaDB lookup, (3) in-memory `Where to watch` join, (4) single Groq grounded response call. |
| **100% Free Stack** | Python 3.11, `FastEmbed` (MIT), `ChromaDB` (open source), `Groq` free tier API, `Render` free web service. |
| **Secrets Management** | `GROQ_API_KEY` stored only in `.env` (excluded via `.gitignore`) and Render environment variables; never committed to git. |
| **Zero External Data Calls** | No runtime TMDB, JustWatch, or web scraping calls. All answers come strictly from the snapshot (`2026-11-21`). |
| **Verification Gate (Phase 8)** | Automated 20-question test suite verifying: vibe & multi-filter accuracy, `"more like <title>"`, 0-match relaxation, no-hallucination citations, empty-cert `Unknown` handling, anti-piracy, no-spoiler, off-topic refusal, and prompt-injection resistance. |
