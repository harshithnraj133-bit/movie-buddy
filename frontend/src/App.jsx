import { useEffect, useRef, useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

const EXAMPLE_PROMPTS = [
  "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch",
  "Emotional movies about family",
  "Suspenseful movies with unexpected twists",
  "Movies similar to Iron Man",
];

const QUICK_LANGUAGES = ["All", "Kannada", "Hindi", "Tamil", "Telugu", "Malayalam", "English"];
const QUICK_GENRES = ["All", "Comedy", "Thriller", "Romance", "Action", "Drama", "Horror"];

function formatDuration(item) {
  if (item.type === "Series" && item.seasons) {
    return `${item.seasons} season${item.seasons > 1 ? "s" : ""}`;
  }
  if (item.runtime_min) {
    return `${Math.round(item.runtime_min)} min`;
  }
  return "Runtime N/A";
}

function buildEffectiveQuery(rawText, language, genre) {
  const parts = [rawText.trim()];
  if (language !== "All" && !rawText.toLowerCase().includes(language.toLowerCase())) {
    parts.push(`in ${language}`);
  }
  if (genre !== "All" && !rawText.toLowerCase().includes(genre.toLowerCase())) {
    parts.push(`${genre} genre`);
  }
  return parts.filter(Boolean).join(", ");
}

function PosterMedia({ title, posterUrl, className = "" }) {
  const [failed, setFailed] = useState(false);

  if (!posterUrl || failed) {
    return (
      <div className={`poster-placeholder ${className}`} aria-label={`${title} poster unavailable`}>
        <span className="placeholder-title">{title}</span>
        <span className="placeholder-note">Poster unavailable</span>
      </div>
    );
  }

  return (
    <img
      src={posterUrl}
      alt={`${title} poster`}
      className={`poster-img ${className}`}
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}

export default function App() {
  const [query, setQuery] = useState("");
  const [selectedLang, setSelectedLang] = useState("All");
  const [selectedGenre, setSelectedGenre] = useState("All");
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState([]);
  const [postersMap, setPostersMap] = useState({});
  const [catalog, setCatalog] = useState({ featured: null, rows: [] });
  const [selectedItem, setSelectedItem] = useState(null);

  const feedEndRef = useRef(null);
  const inputRef = useRef(null);
  const finderRef = useRef(null);

  useEffect(() => {
    fetch("/posters.json")
      .then((r) => (r.ok ? r.json() : {}))
      .then((data) => setPostersMap(data || {}))
      .catch(() => {});

    fetch("/catalog_rows.json")
      .then((r) => (r.ok ? r.json() : { featured: null, rows: [] }))
      .then((data) => setCatalog(data || { featured: null, rows: [] }))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (messages.length > 0 || loading) {
      feedEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages, loading]);

  async function submitQuery(textToSend, { skipFilters = false } = {}) {
    const raw = (textToSend ?? query).trim();
    if (!raw || loading) return;

    const effectiveQuery = skipFilters
      ? raw
      : buildEffectiveQuery(raw, selectedLang, selectedGenre);

    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: "user", text: effectiveQuery },
    ]);
    setQuery("");
    setLoading(true);
    setSelectedItem(null);

    try {
      const res = await fetch(`${API_BASE}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: effectiveQuery, max_results: 5 }),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(
          data.detail || "Something went wrong while fetching recommendations."
        );
      }

      setMessages((prev) => [
        ...prev,
        { id: `a-${Date.now()}`, role: "assistant", data },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "error",
          retryQuery: effectiveQuery,
          text:
            err.message ||
            "Could not reach Movie Buddy right now. Please check that the backend is running and try again.",
        },
      ]);
    } finally {
      setLoading(false);
    }
  }

  function handleSubmit(e) {
    e.preventDefault();
    submitQuery(query);
  }

  function handleClearChat() {
    setMessages([]);
    setQuery("");
    setSelectedLang("All");
    setSelectedGenre("All");
    inputRef.current?.focus();
  }

  function handleInputKeyDown(e) {
    if (e.key === "Escape" && query) {
      setQuery("");
    }
  }

  function resolvePoster(item) {
    return item.poster_url || postersMap[item.title_id] || null;
  }

  const featured = catalog.featured;

  return (
    <div className="nf-shell">
      <nav className="nf-nav" aria-label="Primary navigation">
        <div className="nav-inner">
          <a href="#top" className="nf-brand">
            MOVIE BUDDY
          </a>
          <div className="nav-links">
            <a href="#finder">AI Finder</a>
            <a href="#row-trending-now">Trending</a>
            <a href="#row-kannada">Kannada</a>
            <a href="#row-hindi">Hindi</a>
            <a href="#row-series">Series</a>
          </div>
        </div>
      </nav>

      {featured && (
        <header id="top" className="featured-hero">
          <div
            className="featured-bg"
            style={{
              backgroundImage: featured.poster_url
                ? `url(${featured.poster_url})`
                : undefined,
            }}
            aria-hidden="true"
          />
          <div className="featured-scrim" aria-hidden="true" />
          <div className="featured-content">
            <div className="featured-main">
              <span className="featured-badge">
                Featured in India · 3,000-Title Dataset
              </span>
              <h1>{featured.title}</h1>
              <p className="featured-meta">
                {featured.type} · {featured.release_year} · {featured.language} ·{" "}
                {formatDuration(featured)} ·{" "}
                {featured.rating != null ? `★ ${featured.rating}/10` : "Rating N/A"} ·{" "}
                Cert: {featured.certification_in || "Unknown"}
              </p>
              {featured.hook && <p className="featured-hook">{featured.hook}</p>}
              <p className="featured-overview">{featured.overview}</p>
              <div className="featured-actions">
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => {
                    finderRef.current?.scrollIntoView({ behavior: "smooth" });
                    submitQuery(`Movies similar to ${featured.title}`, {
                      skipFilters: true,
                    });
                  }}
                >
                  More Like This
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setSelectedItem(featured)}
                >
                  Where to Watch
                </button>
              </div>
            </div>
            <div className="featured-poster-wrap">
              <PosterMedia
                title={featured.title}
                posterUrl={resolvePoster(featured)}
                className="featured-poster"
              />
            </div>
          </div>
        </header>
      )}

      <section id="finder" ref={finderRef} className="finder-section">
        <div className="finder-card">
          <div className="finder-head">
            <h2>Ask Movie Buddy</h2>
            <p>
              Describe your vibe, language, runtime, or watch-with preference—get up
              to 5 verified picks with legal India streaming availability.
            </p>
          </div>

          <div className="prompts-grid" aria-label="Example prompts">
            {EXAMPLE_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                className="prompt-chip"
                disabled={loading}
                onClick={() => submitQuery(prompt, { skipFilters: true })}
              >
                {prompt}
              </button>
            ))}
          </div>

          <div className="quick-filters" aria-label="Quick filters">
            <div className="filter-group" role="group" aria-label="Language filter">
              <span className="filter-label">Language:</span>
              {QUICK_LANGUAGES.map((lang) => (
                <button
                  key={lang}
                  type="button"
                  className={`filter-chip ${selectedLang === lang ? "active" : ""}`}
                  aria-pressed={selectedLang === lang}
                  disabled={loading}
                  onClick={() => setSelectedLang(lang)}
                >
                  {lang}
                </button>
              ))}
            </div>

            <div className="filter-group" role="group" aria-label="Genre filter">
              <span className="filter-label">Genre:</span>
              {QUICK_GENRES.map((genre) => (
                <button
                  key={genre}
                  type="button"
                  className={`filter-chip ${selectedGenre === genre ? "active" : ""}`}
                  aria-pressed={selectedGenre === genre}
                  disabled={loading}
                  onClick={() => setSelectedGenre(genre)}
                >
                  {genre}
                </button>
              ))}
            </div>
          </div>

          <form className="chat-form" onSubmit={handleSubmit}>
            <input
              ref={inputRef}
              type="text"
              className="chat-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={handleInputKeyDown}
              placeholder="e.g. Lighthearted Kannada comedy under 2 hours..."
              maxLength={1000}
              aria-label="Ask Movie Buddy"
            />
            <button
              type="submit"
              className="btn-primary"
              disabled={loading || !query.trim()}
            >
              {loading ? "Finding..." : "Find Picks"}
            </button>
            {messages.length > 0 && (
              <button
                type="button"
                className="btn-secondary"
                onClick={handleClearChat}
                disabled={loading}
                aria-label="Clear chat history"
              >
                Clear
              </button>
            )}
          </form>
        </div>

        <div className="results-area" aria-live="polite">
          {messages.length === 0 && !loading && (
            <div className="status-box empty-welcome">
              Try an example prompt above, toggle a language or genre chip, or browse the
              posters below.
            </div>
          )}

          <div className="chat-feed">
            {messages.map((msg) => {
              if (msg.role === "user") {
                return (
                  <div key={msg.id} className="chat-bubble user-bubble">
                    <span className="bubble-label">You</span>
                    <p>{msg.text}</p>
                  </div>
                );
              }

              if (msg.role === "error") {
                return (
                  <div key={msg.id} className="status-box error-box" role="alert">
                    <p>{msg.text}</p>
                    {msg.retryQuery && (
                      <button
                        type="button"
                        className="retry-btn"
                        disabled={loading}
                        onClick={() => submitQuery(msg.retryQuery, { skipFilters: true })}
                      >
                        Retry
                      </button>
                    )}
                  </div>
                );
              }

              const resp = msg.data;
              return (
                <div key={msg.id} className="assistant-turn">
                  <p className="intro-banner">{resp.intro}</p>

                  {resp.recommendations?.length === 0 && (
                    <div className="status-box empty-box">
                      <p>No exact matches found in the 3,000-title catalog.</p>
                      {resp.relaxation_suggestions?.length > 0 && (
                        <ul className="relax-list">
                          {resp.relaxation_suggestions.map((s) => (
                            <li key={s.relax_filter}>{s.suggestion}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}

                  <div className="rec-grid">
                    {resp.recommendations?.map((rec) => (
                      <article key={rec.title_id} className="rec-card">
                        <div className="rec-poster-col">
                          <PosterMedia
                            title={rec.title}
                            posterUrl={resolvePoster(rec)}
                            className="rec-poster"
                          />
                        </div>

                        <div className="rec-body">
                          <div className="rec-top">
                            <span className="type-pill">{rec.type}</span>
                            <span className="cert-pill">
                              Cert: {rec.certification_in || "Unknown"}
                            </span>
                          </div>

                          <h3>{rec.title}</h3>
                          <p className="rec-meta">
                            {rec.release_year || "Year N/A"} · {rec.language} ·{" "}
                            {formatDuration(rec)} ·{" "}
                            {rec.rating != null ? `★ ${rec.rating}/10` : "Rating N/A"}
                          </p>

                          {rec.hook && <p className="rec-hook">&ldquo;{rec.hook}&rdquo;</p>}

                          <p className="rec-why">
                            <strong>Why it matches:</strong> {rec.why_it_matches}
                          </p>

                          <div className="platforms-block">
                            <div className="platforms-header">
                              <span>Where to watch (India)</span>
                              <span>Checked: {rec.availability_check_date || "Unknown"}</span>
                            </div>
                            <div className="platforms-list">
                              {(rec.streaming_availability || []).map((entry, idx) => (
                                <span
                                  key={`${rec.title_id}-${entry.platform_group}-${entry.access_type}-${idx}`}
                                  className="platform-badge"
                                >
                                  {entry.platform_group} · {entry.access_type}
                                </span>
                              ))}
                            </div>
                          </div>

                          {rec.tmdb_url && (
                            <a
                              className="tmdb-link"
                              href={rec.tmdb_url}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              View on TMDB ↗
                            </a>
                          )}
                        </div>
                      </article>
                    ))}
                  </div>
                </div>
              );
            })}

            {loading && (
              <div className="status-box loading-box" role="status">
                <span className="typing-dots" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </span>
                <span>Searching 3,000 titles and India availability...</span>
              </div>
            )}

            <div ref={feedEndRef} />
          </div>
        </div>
      </section>

      <section className="catalog-rows" aria-label="Browse catalog">
        {catalog.rows.map((row) => (
          <div key={row.id} id={`row-${row.id}`} className="poster-row-block">
            <h2 className="row-title">{row.title}</h2>
            <div className="poster-row">
              {row.items.map((item) => (
                <button
                  key={`${row.id}-${item.title_id}`}
                  type="button"
                  className="poster-tile"
                  onClick={() => setSelectedItem(item)}
                  aria-label={`View details for ${item.title}`}
                >
                  <PosterMedia
                    title={item.title}
                    posterUrl={resolvePoster(item)}
                    className="tile-img"
                  />
                  <div className="tile-overlay">
                    <span className="tile-title">{item.title}</span>
                    <span className="tile-meta">
                      {item.release_year} · {item.language} ·{" "}
                      {item.rating != null ? `★ ${item.rating}` : "N/A"}
                    </span>
                  </div>
                </button>
              ))}
            </div>
          </div>
        ))}
      </section>

      {selectedItem && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={selectedItem.title}
          onClick={() => setSelectedItem(null)}
        >
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <button
              type="button"
              className="modal-close"
              onClick={() => setSelectedItem(null)}
              aria-label="Close details"
            >
              ×
            </button>
            <div className="modal-grid">
              <PosterMedia
                title={selectedItem.title}
                posterUrl={resolvePoster(selectedItem)}
                className="modal-poster"
              />
              <div className="modal-info">
                <span className="type-pill">{selectedItem.type}</span>
                <h2>{selectedItem.title}</h2>
                <p className="rec-meta">
                  {selectedItem.release_year} · {selectedItem.language} ·{" "}
                  {formatDuration(selectedItem)} ·{" "}
                  {selectedItem.rating != null
                    ? `★ ${selectedItem.rating}/10`
                    : "Rating N/A"}{" "}
                  · Cert: {selectedItem.certification_in || "Unknown"}
                </p>
                {selectedItem.hook && <p className="rec-hook">{selectedItem.hook}</p>}
                <p className="modal-overview">{selectedItem.overview}</p>
                <div className="platforms-block">
                  <div className="platforms-header">
                    <span>Where to watch (India)</span>
                    <span>
                      Checked:{" "}
                      {selectedItem.streaming_availability?.[0]?.as_of || "Unknown"}
                    </span>
                  </div>
                  <div className="platforms-list">
                    {(selectedItem.streaming_availability || []).map((entry, idx) => (
                      <span
                        key={`${selectedItem.title_id}-modal-${idx}`}
                        className="platform-badge"
                      >
                        {entry.platform_group} · {entry.access_type}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="modal-actions">
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={() => {
                      const title = selectedItem.title;
                      setSelectedItem(null);
                      finderRef.current?.scrollIntoView({ behavior: "smooth" });
                      submitQuery(`Movies similar to ${title}`, { skipFilters: true });
                    }}
                  >
                    More Like This
                  </button>
                  {selectedItem.tmdb_url && (
                    <a
                      className="tmdb-link"
                      href={selectedItem.tmdb_url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      View on TMDB ↗
                    </a>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      <footer className="app-footer">
        This product uses the TMDB API but is not endorsed or certified by TMDB.
        Streaming availability by JustWatch.
      </footer>
    </div>
  );
}
