import { useLocation } from "wouter";

interface AnimeCardProps {
  id: string;
  title: string;
  poster?: string | null;
  rating?: number | null;
  year?: string | null;
  genres?: string[];
  size?: "normal" | "large";
}

export default function AnimeCard({ id, title, poster, rating, year, genres, size = "normal" }: AnimeCardProps) {
  const [, navigate] = useLocation();

  return (
    <div
      className={`anime-card ${size === "large" ? "anime-card-large" : ""}`}
      onClick={() => navigate(`/anime/${id}`)}
    >
      <div className="anime-card-poster">
        {poster ? (
          <img src={poster} alt={title} loading="lazy" />
        ) : (
          <div className="anime-card-no-poster">
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
              <rect x="2" y="2" width="20" height="20" rx="2" />
              <circle cx="8.5" cy="8.5" r="1.5" />
              <polyline points="21 15 16 10 5 21" />
            </svg>
          </div>
        )}
        {rating != null && rating > 0 && (
          <div className="anime-card-rating">
            <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor">
              <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
            </svg>
            {rating.toFixed(1)}
          </div>
        )}
      </div>
      <div className="anime-card-info">
        <p className="anime-card-title">{title}</p>
        {year && <p className="anime-card-year">{year}</p>}
        {genres && genres.length > 0 && (
          <p className="anime-card-genre">{genres.slice(0, 2).join(", ")}</p>
        )}
      </div>
    </div>
  );
}
