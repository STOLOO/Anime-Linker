import { useLocation } from "wouter";
import { useGetHistory, useDeleteHistory, getGetHistoryQueryKey } from "@workspace/api-client-react";
import { useQueryClient } from "@tanstack/react-query";
import { useVkUser } from "@/hooks/use-vk-user";
import { SkeletonList } from "@/components/Skeleton";

export default function History() {
  const [, navigate] = useLocation();
  const { userId } = useVkUser();
  const qc = useQueryClient();

  const histKey = getGetHistoryQueryKey({ userId: userId ?? "", limit: 30 });
  const { data, isLoading } = useGetHistory(
    { userId: userId ?? "", limit: 30 },
    { query: { enabled: !!userId, queryKey: histKey } }
  );

  const deleteHistory = useDeleteHistory();

  function handleDelete(animeId: string) {
    if (!userId) return;
    deleteHistory.mutate(
      { animeId, params: { userId } },
      { onSuccess: () => qc.invalidateQueries({ queryKey: getGetHistoryQueryKey({ userId }) }) }
    );
  }

  function handleContinue(item: { animeId: string; episode: number; translationId?: string | null; voiceLabel?: string | null }) {
    if (!item.translationId) {
      navigate(`/anime/${item.animeId}`);
      return;
    }
    navigate(
      `/watch/${item.animeId}?episode=${item.episode}&translationId=${encodeURIComponent(item.translationId)}&voiceLabel=${encodeURIComponent(item.voiceLabel ?? "")}`
    );
  }

  if (!userId || isLoading) return (
    <div className="page">
      <header className="page-header">
        <h1 className="page-title">История</h1>
      </header>
      <SkeletonList />
    </div>
  );

  return (
    <div className="page">
      <header className="page-header">
        <h1 className="page-title">История</h1>
        {data && data.length > 0 && (
          <span className="header-count">{data.length}</span>
        )}
      </header>

      {(!data || data.length === 0) && (
        <div className="empty-state">
          <svg width="56" height="56" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.2">
            <circle cx="12" cy="12" r="10" />
            <polyline points="12 6 12 12 16 14" />
          </svg>
          <p>История просмотров пуста</p>
          <p className="empty-hint">Здесь будут отображаться просмотренные серии</p>
        </div>
      )}

      {data && data.length > 0 && (
        <div className="list-stack">
          {data.map((item) => (
            <div key={item.animeId} className="list-item">
              <div
                className="list-item-thumb"
                onClick={() => handleContinue(item)}
              >
                {item.poster ? (
                  <img src={item.poster} alt={item.title} />
                ) : (
                  <div className="list-item-no-thumb" />
                )}
                <div className="continue-overlay">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
                    <polygon points="5 3 19 12 5 21 5 3" />
                  </svg>
                </div>
              </div>
              <div className="list-item-info" onClick={() => handleContinue(item)}>
                <p className="list-item-title">{item.title}</p>
                <p className="list-item-meta">
                  Эпизод {item.episode}
                  {(item.totalEpisodes ?? 0) > 0 && ` / ${item.totalEpisodes}`}
                  {item.voiceLabel && ` · ${item.voiceLabel}`}
                </p>
                {(item.totalEpisodes ?? 0) > 0 && (
                  <div className="progress-bar progress-bar-sm">
                    <div
                      className="progress-fill"
                      style={{ width: `${Math.min(100, (item.episode / (item.totalEpisodes ?? 1)) * 100)}%` }}
                    />
                  </div>
                )}
                <p className="list-item-date">
                  {item.updatedAt ? new Date(item.updatedAt).toLocaleDateString("ru-RU", { day: "numeric", month: "long" }) : ""}
                </p>
              </div>
              <button
                className="list-item-remove"
                onClick={() => handleDelete(item.animeId)}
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
