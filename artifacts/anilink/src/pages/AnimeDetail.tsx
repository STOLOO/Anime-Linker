import { useState } from "react";
import { useLocation, useParams } from "wouter";
import {
  useGetAnimeById,
  useGetAnimeVoices,
  useGetFavorites,
  useAddFavorite,
  useRemoveFavorite,
  useAddSubscription,
  useRemoveSubscription,
  useGetSubscriptions,
  getGetFavoritesQueryKey,
  getGetSubscriptionsQueryKey,
  getGetAnimeVoicesQueryKey,
} from "@workspace/api-client-react";
import { useQueryClient } from "@tanstack/react-query";
import { useVkUser } from "@/hooks/use-vk-user";
import { SkeletonDetail } from "@/components/Skeleton";

export default function AnimeDetail() {
  const { id } = useParams<{ id: string }>();
  const [, navigate] = useLocation();
  const { userId } = useVkUser();
  const qc = useQueryClient();

  const [selectedEpisode, setSelectedEpisode] = useState(1);
  const [selectedTranslation, setSelectedTranslation] = useState<string | null>(null);

  const { data: anime, isLoading } = useGetAnimeById(id!);
  const voicesParams = { title: anime?.title, originalTitle: anime?.originalTitle ?? undefined };
  const { data: voices } = useGetAnimeVoices(
    id!,
    voicesParams,
    { query: { enabled: !!anime, queryKey: getGetAnimeVoicesQueryKey(id!, voicesParams) } }
  );

  const activeTranslation = selectedTranslation ?? voices?.[0]?.translationId ?? null;
  const activeVoice = voices?.find((v) => v.translationId === activeTranslation);

  const favKey = getGetFavoritesQueryKey({ userId: userId ?? "" });
  const subKey = getGetSubscriptionsQueryKey({ userId: userId ?? "" });

  const { data: favorites } = useGetFavorites(
    { userId: userId ?? "" },
    { query: { enabled: !!userId, queryKey: favKey } }
  );
  const { data: subscriptions } = useGetSubscriptions(
    { userId: userId ?? "" },
    { query: { enabled: !!userId, queryKey: subKey } }
  );

  const isFavorited = favorites?.some((f) => f.animeId === id);
  const isSubscribed = subscriptions?.some((s) => s.animeId === id);

  const addFav = useAddFavorite();
  const removeFav = useRemoveFavorite();
  const addSub = useAddSubscription();
  const removeSub = useRemoveSubscription();

  function toggleFavorite() {
    if (!userId || !anime) return;
    if (isFavorited) {
      removeFav.mutate(
        { animeId: id!, params: { userId } },
        { onSuccess: () => qc.invalidateQueries({ queryKey: favKey }) }
      );
    } else {
      addFav.mutate(
        {
          data: {
            userId,
            animeId: id!,
            title: anime.title,
            poster: anime.poster ?? null,
            genres: anime.genres ?? [],
          },
        },
        { onSuccess: () => qc.invalidateQueries({ queryKey: favKey }) }
      );
    }
  }

  function toggleSubscription() {
    if (!userId || !anime || !activeTranslation || !activeVoice) return;
    if (isSubscribed) {
      removeSub.mutate(
        { animeId: id!, params: { userId } },
        { onSuccess: () => qc.invalidateQueries({ queryKey: subKey }) }
      );
    } else {
      addSub.mutate(
        {
          data: {
            userId,
            animeId: id!,
            title: anime.title,
            poster: anime.poster ?? null,
            translationId: activeTranslation,
            voiceLabel: activeVoice.label,
            lastEpisode: selectedEpisode,
          },
        },
        { onSuccess: () => qc.invalidateQueries({ queryKey: subKey }) }
      );
    }
  }

  function watchEpisode() {
    if (!activeTranslation) return;
    navigate(
      `/watch/${id}?episode=${selectedEpisode}&translationId=${encodeURIComponent(activeTranslation)}&voiceLabel=${encodeURIComponent(activeVoice?.label ?? "")}`
    );
  }

  if (isLoading) return <SkeletonDetail />;
  if (!anime) return (
    <div className="page">
      <div className="empty-state">
        <p>Аниме не найдено</p>
      </div>
    </div>
  );

  const episodeCount = activeVoice?.episodesCount || anime.episodes || 12;

  return (
    <div className="page page-detail">
      <div className="detail-hero">
        {anime.poster && (
          <img className="detail-hero-bg" src={anime.poster} alt="" aria-hidden />
        )}
        <button className="back-btn" onClick={() => navigate("/")}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="15 18 9 12 15 6" />
          </svg>
        </button>
        <div className="detail-hero-content">
          {anime.poster && <img className="detail-poster" src={anime.poster} alt={anime.title} />}
          <div className="detail-meta">
            <h1 className="detail-title">{anime.title}</h1>
            {anime.originalTitle && <p className="detail-original">{anime.originalTitle}</p>}
            <div className="detail-tags">
              {anime.rating != null && anime.rating > 0 && (
                <span className="tag tag-rating">
                  <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor">
                    <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
                  </svg>
                  {anime.rating.toFixed(1)}
                </span>
              )}
              {anime.year && <span className="tag">{anime.year}</span>}
              {anime.status && <span className="tag">{anime.status === "released" ? "Завершён" : anime.status === "ongoing" ? "Онгоинг" : anime.status}</span>}
            </div>
          </div>
        </div>
      </div>

      <div className="detail-body">
        <div className="detail-actions">
          <button
            className={`action-btn ${isFavorited ? "action-btn-active" : ""}`}
            onClick={toggleFavorite}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill={isFavorited ? "currentColor" : "none"} stroke="currentColor" strokeWidth="2">
              <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
            </svg>
            {isFavorited ? "В списке" : "В список"}
          </button>
          <button
            className={`action-btn ${isSubscribed ? "action-btn-active" : ""}`}
            onClick={toggleSubscription}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill={isSubscribed ? "currentColor" : "none"} stroke="currentColor" strokeWidth="2">
              <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
              <path d="M13.73 21a2 2 0 0 1-3.46 0" />
            </svg>
            {isSubscribed ? "Подписан" : "Подписка"}
          </button>
        </div>

        {anime.genres && anime.genres.length > 0 && (
          <div className="genre-chips">
            {anime.genres.map((g) => (
              <span key={g} className="genre-chip">{g}</span>
            ))}
          </div>
        )}

        {anime.description && (
          <div className="detail-section">
            <h2 className="section-title">Описание</h2>
            <p className="detail-description">{anime.description}</p>
          </div>
        )}

        {voices && voices.length > 0 && (
          <div className="detail-section">
            <h2 className="section-title">Озвучка</h2>
            <div className="voice-list">
              {voices.map((v) => (
                <button
                  key={v.translationId}
                  className={`voice-btn ${activeTranslation === v.translationId ? "voice-btn-active" : ""}`}
                  onClick={() => setSelectedTranslation(v.translationId)}
                >
                  {v.label}
                  <span className="voice-ep-count">{v.episodesCount} эп.</span>
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="detail-section">
          <h2 className="section-title">Эпизоды</h2>
          <div className="episode-grid">
            {Array.from({ length: episodeCount }, (_, i) => i + 1).map((ep) => (
              <button
                key={ep}
                className={`ep-btn ${selectedEpisode === ep ? "ep-btn-active" : ""}`}
                onClick={() => setSelectedEpisode(ep)}
              >
                {ep}
              </button>
            ))}
          </div>
        </div>

        <button
          className="btn-primary btn-watch"
          onClick={watchEpisode}
          disabled={!activeTranslation}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
            <polygon points="5 3 19 12 5 21 5 3" />
          </svg>
          Смотреть эпизод {selectedEpisode}
        </button>
      </div>
    </div>
  );
}
