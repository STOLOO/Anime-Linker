import { useLocation } from "wouter";
import { useGetFavorites, useRemoveFavorite, getGetFavoritesQueryKey } from "@workspace/api-client-react";
import { useQueryClient } from "@tanstack/react-query";
import { useVkUser } from "@/hooks/use-vk-user";
import { SkeletonList } from "@/components/Skeleton";

export default function Favorites() {
  const [, navigate] = useLocation();
  const { userId } = useVkUser();
  const qc = useQueryClient();

  const favKey = getGetFavoritesQueryKey({ userId: userId ?? "" });
  const { data, isLoading } = useGetFavorites(
    { userId: userId ?? "" },
    { query: { enabled: !!userId, queryKey: favKey } }
  );

  const removeFav = useRemoveFavorite();

  function handleRemove(animeId: string) {
    if (!userId) return;
    removeFav.mutate(
      { animeId, params: { userId } },
      { onSuccess: () => qc.invalidateQueries({ queryKey: getGetFavoritesQueryKey({ userId }) }) }
    );
  }

  if (!userId || isLoading) return (
    <div className="page">
      <header className="page-header">
        <h1 className="page-title">Список</h1>
      </header>
      <SkeletonList />
    </div>
  );

  return (
    <div className="page">
      <header className="page-header">
        <h1 className="page-title">Список</h1>
        {data && data.length > 0 && (
          <span className="header-count">{data.length}</span>
        )}
      </header>

      {(!data || data.length === 0) && (
        <div className="empty-state">
          <svg width="56" height="56" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.2">
            <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
          </svg>
          <p>Список пуст</p>
          <p className="empty-hint">Добавляйте аниме со страницы просмотра</p>
        </div>
      )}

      {data && data.length > 0 && (
        <div className="list-stack">
          {data.map((item) => (
            <div key={item.animeId} className="list-item" onClick={() => navigate(`/anime/${item.animeId}`)}>
              <div className="list-item-thumb">
                {item.poster ? (
                  <img src={item.poster} alt={item.title} />
                ) : (
                  <div className="list-item-no-thumb" />
                )}
              </div>
              <div className="list-item-info">
                <p className="list-item-title">{item.title}</p>
                {item.genres && item.genres.length > 0 && (
                  <p className="list-item-meta">{item.genres.slice(0, 2).join(", ")}</p>
                )}
                <p className="list-item-date">
                  {item.createdAt ? new Date(item.createdAt).toLocaleDateString("ru-RU", { day: "numeric", month: "long" }) : ""}
                </p>
              </div>
              <button
                className="list-item-remove"
                onClick={(e) => { e.stopPropagation(); handleRemove(item.animeId); }}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <polyline points="3 6 5 6 21 6" />
                  <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
                </svg>
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
