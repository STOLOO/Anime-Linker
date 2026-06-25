import { useGetPopularAnime } from "@workspace/api-client-react";
import AnimeCard from "@/components/AnimeCard";
import { SkeletonGrid } from "@/components/Skeleton";

export default function Home() {
  const { data, isLoading, isError } = useGetPopularAnime({ limit: 24 });

  return (
    <div className="page">
      <header className="page-header">
        <h1 className="page-title">AniLink</h1>
        <p className="page-subtitle">Популярное аниме</p>
      </header>

      {isLoading && <SkeletonGrid count={12} />}

      {isError && (
        <div className="empty-state">
          <p>Не удалось загрузить аниме</p>
        </div>
      )}

      {data && data.length > 0 && (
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
      )}

      {data && data.length === 0 && !isLoading && (
        <div className="empty-state">
          <p>Нет данных</p>
        </div>
      )}
    </div>
  );
}
