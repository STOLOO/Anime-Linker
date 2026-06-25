import { useState } from "react";
import { useSearchAnime, getSearchAnimeQueryKey } from "@workspace/api-client-react";
import AnimeCard from "@/components/AnimeCard";
import { SkeletonGrid } from "@/components/Skeleton";

export default function Search() {
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");

  const { data, isLoading } = useSearchAnime(
    { q: submitted },
    { query: { enabled: submitted.length > 1, queryKey: getSearchAnimeQueryKey({ q: submitted }) } }
  );

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitted(query.trim());
  }

  return (
    <div className="page">
      <header className="page-header">
        <h1 className="page-title">Поиск</h1>
      </header>

      <form onSubmit={handleSubmit} className="search-form">
        <div className="search-input-wrap">
          <svg className="search-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="11" cy="11" r="8" />
            <path d="m21 21-4.35-4.35" />
          </svg>
          <input
            className="search-input"
            type="search"
            placeholder="Название аниме..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleSubmit(e as unknown as React.FormEvent)}
            autoFocus
          />
          {query && (
            <button type="button" className="search-clear" onClick={() => { setQuery(""); setSubmitted(""); }}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <line x1="18" y1="6" x2="6" y2="18" />
                <line x1="6" y1="6" x2="18" y2="18" />
              </svg>
            </button>
          )}
        </div>
        <button type="submit" className="btn-primary search-btn">Найти</button>
      </form>

      {isLoading && submitted && <SkeletonGrid count={8} />}

      {!isLoading && submitted && data && data.length === 0 && (
        <div className="empty-state">
          <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
            <circle cx="11" cy="11" r="8" />
            <path d="m21 21-4.35-4.35" />
          </svg>
          <p>По запросу <strong>«{submitted}»</strong> ничего не найдено</p>
        </div>
      )}

      {!submitted && (
        <div className="empty-state">
          <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
            <circle cx="11" cy="11" r="8" />
            <path d="m21 21-4.35-4.35" />
          </svg>
          <p>Введите название для поиска</p>
        </div>
      )}

      {data && data.length > 0 && (
        <>
          <p className="results-count">Найдено: {data.length}</p>
          <div className="anime-grid">
            {data.map((anime) => (
              <AnimeCard
                key={anime.id}
                id={anime.id}
                title={anime.title}
                poster={anime.poster}
                rating={anime.rating}
                year={anime.year}
                genres={anime.genres}
              />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
