import { useEffect, useRef, useState, useCallback } from "react";
import { useLocation, useParams } from "wouter";
import {
  useGetEpisodeStream,
  useGetAnimeById,
  useSaveProgress,
  useUploadVideoToVk,
  useGetVideoJobStatus,
  getGetHistoryQueryKey,
  getGetEpisodeStreamQueryKey,
  getGetVideoJobStatusQueryKey,
} from "@workspace/api-client-react";
import { useQueryClient } from "@tanstack/react-query";
import { useVkUser } from "@/hooks/use-vk-user";

function parseSearch(search: string): Record<string, string> {
  const params: Record<string, string> = {};
  const s = search.startsWith("?") ? search.slice(1) : search;
  for (const part of s.split("&")) {
    const [k, v] = part.split("=");
    if (k) params[decodeURIComponent(k)] = decodeURIComponent(v ?? "");
  }
  return params;
}

export default function Watch() {
  const { id } = useParams<{ id: string }>();
  const [location, navigate] = useLocation();
  const qs = parseSearch(typeof window !== "undefined" ? window.location.search : "");
  const episode = parseInt(qs.episode || "1", 10);
  const translationId = qs.translationId || "";
  const voiceLabel = qs.voiceLabel || "";

  const { userId } = useVkUser();
  const qc = useQueryClient();
  const videoRef = useRef<HTMLVideoElement>(null);
  const hlsRef = useRef<import("hls.js").default | null>(null);

  const [uploadJobId, setUploadJobId] = useState<string | null>(null);
  const [showUploadPanel, setShowUploadPanel] = useState(false);

  const { data: anime } = useGetAnimeById(id!);
  const streamParams = { episode, translationId, quality: 720 };
  const { data: stream, isLoading: streamLoading } = useGetEpisodeStream(
    id!,
    streamParams,
    { query: { enabled: !!id && !!translationId, queryKey: getGetEpisodeStreamQueryKey(id!, streamParams) } }
  );

  const saveProgress = useSaveProgress();
  const uploadMutation = useUploadVideoToVk();
  const { data: jobStatus } = useGetVideoJobStatus(
    uploadJobId ?? "",
    { query: { enabled: !!uploadJobId, queryKey: getGetVideoJobStatusQueryKey(uploadJobId ?? "") } }
  );

  const saveWatchProgress = useCallback(() => {
    if (!userId || !id || !anime) return;
    saveProgress.mutate(
      {
        data: {
          userId,
          animeId: id,
          title: anime.title,
          poster: anime.poster ?? null,
          episode,
          totalEpisodes: anime.episodes ?? 0,
          voiceLabel,
          translationId,
          quality: 720,
        },
      },
      { onSuccess: () => qc.invalidateQueries({ queryKey: getGetHistoryQueryKey({ userId }) }) }
    );
  }, [userId, id, anime, episode, voiceLabel, translationId]);

  useEffect(() => {
    if (!stream?.url || !videoRef.current) return;

    let hls: import("hls.js").default | null = null;

    const setup = async () => {
      const Hls = (await import("hls.js")).default;
      if (Hls.isSupported()) {
        hls = new Hls({ startLevel: -1 });
        hlsRef.current = hls;
        hls.loadSource(stream.url);
        hls.attachMedia(videoRef.current!);
        hls.on(Hls.Events.MANIFEST_PARSED, () => {
          videoRef.current?.play().catch(() => {});
        });
      } else if (videoRef.current?.canPlayType("application/vnd.apple.mpegurl")) {
        videoRef.current.src = stream.url;
        videoRef.current.play().catch(() => {});
      }
    };

    setup();
    saveWatchProgress();

    return () => {
      hls?.destroy();
    };
  }, [stream?.url]);

  useEffect(() => {
    if (jobStatus?.status === "done" && uploadJobId) {
      setUploadJobId(null);
    }
  }, [jobStatus?.status]);

  function handleUpload() {
    if (!userId || !id || !anime || !translationId) return;
    uploadMutation.mutate(
      {
        data: {
          userId,
          animeId: id,
          title: anime.title,
          episode,
          translationId,
          quality: 720,
        },
      },
      {
        onSuccess: (res) => {
          setUploadJobId(res.jobId);
        },
      }
    );
  }

  const uploadStatusLabel: Record<string, string> = {
    pending: "В очереди...",
    downloading: "Скачивание...",
    converting: "Конвертация...",
    uploading: "Загрузка в VK...",
    done: "Загружено в VK!",
    error: "Ошибка загрузки",
  };

  return (
    <div className="watch-page">
      <div className="watch-header">
        <button className="back-btn" onClick={() => navigate(`/anime/${id}`)}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="15 18 9 12 15 6" />
          </svg>
        </button>
        <div className="watch-title-wrap">
          <p className="watch-anime-title">{anime?.title ?? "Загрузка..."}</p>
          <p className="watch-episode-label">Эпизод {episode} · {voiceLabel}</p>
        </div>
      </div>

      <div className="video-container">
        {streamLoading && (
          <div className="video-placeholder">
            <div className="spinner" />
            <p>Загрузка видео...</p>
          </div>
        )}
        {!streamLoading && !stream && (
          <div className="video-placeholder">
            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
              <polygon points="5 3 19 12 5 21 5 3" />
            </svg>
            <p>Поток недоступен</p>
          </div>
        )}
        <video
          ref={videoRef}
          className={`video-player ${!stream ? "hidden" : ""}`}
          controls
          playsInline
          poster={anime?.poster ?? undefined}
        />
      </div>

      <div className="watch-controls">
        <button
          className="btn-secondary"
          onClick={() => setShowUploadPanel((v) => !v)}
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <polyline points="16 16 12 12 8 16" />
            <line x1="12" y1="12" x2="12" y2="21" />
            <path d="M20.39 18.39A5 5 0 0 0 18 9h-1.26A8 8 0 1 0 3 16.3" />
          </svg>
          Загрузить в VK
        </button>
      </div>

      {showUploadPanel && (
        <div className="upload-panel">
          {!uploadJobId && !uploadMutation.isPending && (
            <>
              <p className="upload-desc">
                Видео будет скачано и загружено в вашу группу VK как приватное. Это может занять несколько минут.
              </p>
              <button className="btn-primary" onClick={handleUpload}>
                Начать загрузку
              </button>
            </>
          )}
          {uploadMutation.isPending && (
            <div className="upload-status">
              <div className="spinner spinner-sm" />
              <p>Запуск задачи...</p>
            </div>
          )}
          {uploadJobId && jobStatus && (
            <div className="upload-status">
              {jobStatus.status !== "done" && jobStatus.status !== "error" && (
                <div className="spinner spinner-sm" />
              )}
              <div>
                <p className="upload-status-label">{uploadStatusLabel[jobStatus.status] ?? jobStatus.status}</p>
                {jobStatus.progress != null && (
                  <div className="progress-bar">
                    <div className="progress-fill" style={{ width: `${jobStatus.progress}%` }} />
                  </div>
                )}
                {jobStatus.status === "done" && jobStatus.vkOwnerId && jobStatus.vkVideoId && (
                  <a
                    className="vk-link"
                    href={`https://vk.com/video${jobStatus.vkOwnerId}_${jobStatus.vkVideoId}`}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Открыть в VK
                  </a>
                )}
                {jobStatus.status === "error" && (
                  <p className="upload-error">{jobStatus.error}</p>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
