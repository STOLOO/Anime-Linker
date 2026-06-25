import { useLocation } from "wouter";
import {
  useGetSubscriptions,
  useRemoveSubscription,
  getGetSubscriptionsQueryKey,
} from "@workspace/api-client-react";
import { useQueryClient } from "@tanstack/react-query";
import { useVkUser } from "@/hooks/use-vk-user";
import { SkeletonList } from "@/components/Skeleton";

export default function Subscriptions() {
  const [, navigate] = useLocation();
  const { userId } = useVkUser();
  const qc = useQueryClient();

  const { data, isLoading } = useGetSubscriptions(
    { userId: userId ?? "" },
    { query: { enabled: !!userId, queryKey: getGetSubscriptionsQueryKey({ userId: userId ?? "" }) } }
  );

  const removeSub = useRemoveSubscription();

  function handleRemove(animeId: string) {
    if (!userId) return;
    removeSub.mutate(
      { animeId, params: { userId } },
      { onSuccess: () => qc.invalidateQueries({ queryKey: getGetSubscriptionsQueryKey({ userId }) }) }
    );
  }

  function handleWatch(item: { animeId: string; translationId?: string; voiceLabel?: string; lastEpisode?: number }) {
    const nextEp = (item.lastEpisode ?? 0) + 1;
    navigate(
      `/watch/${item.animeId}?episode=${nextEp}&translationId=${encodeURIComponent(item.translationId ?? "")}&voiceLabel=${encodeURIComponent(item.voiceLabel ?? "")}`
    );
  }

  if (!userId || isLoading) return (
    <div className="page">
      <header className="page-header">
        <h1 className="page-title">Подписки</h1>
      </header>
      <SkeletonList />
    </div>
  );

  return (
    <div className="page">
      <header className="page-header">
        <h1 className="page-title">Подписки</h1>
        {data && data.length > 0 && (
          <span className="header-count">{data.length}</span>
        )}
      </header>

      {(!data || data.length === 0) && (
        <div className="empty-state">
          <svg width="56" height="56" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.2">
            <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
            <path d="M13.73 21a2 2 0 0 1-3.46 0" />
          </svg>
          <p>Нет подписок</p>
          <p className="empty-hint">Подписывайтесь на аниме, чтобы не пропустить новые серии</p>
        </div>
      )}

      {data && data.length > 0 && (
        <div className="list-stack">
          {data.map((item) => (
            <div key={item.animeId} className="list-item">
              <div
                className="list-item-thumb"
                onClick={() => navigate(`/anime/${item.animeId}`)}
              >
                {item.poster ? (
                  <img src={item.poster} alt={item.title} />
                ) : (
                  <div className="list-item-no-thumb" />
                )}
              </div>
              <div className="list-item-info" onClick={() => navigate(`/anime/${item.animeId}`)}>
                <p className="list-item-title">{item.title}</p>
                {item.voiceLabel && <p className="list-item-meta">{item.voiceLabel}</p>}
                <p className="list-item-date">
                  Просмотрено: {item.lastEpisode ?? 0} эп.
                </p>
              </div>
              <div className="list-item-actions">
                <button
                  className="btn-icon btn-play"
                  onClick={() => handleWatch(item)}
                  title="Смотреть следующую серию"
                >
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
                    <polygon points="5 3 19 12 5 21 5 3" />
                  </svg>
                </button>
                <button
                  className="list-item-remove"
                  onClick={() => handleRemove(item.animeId)}
                >
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <polyline points="3 6 5 6 21 6" />
                    <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
                  </svg>
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
