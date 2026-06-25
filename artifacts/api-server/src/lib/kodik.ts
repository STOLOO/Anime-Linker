import axios from "axios";
import { logger } from "./logger";

const KODIK_API = "https://kodikapi.com";
const KODIK_TOKEN = process.env.KODIK_TOKEN || "447d179e875ede35f7d82a9b9a7a2d58";

const ANILIBRIA_API = "https://api.anilibria.tv/v3";

export interface VoiceInfo {
  translationId: string;
  label: string;
  source: "kodik" | "anilibria";
  maxQuality: number;
  episodesCount: number;
}

export interface EpisodeStreamInfo {
  url: string;
  quality: number;
  availableQualities: number[];
}

interface KodikItem {
  id: string;
  type: string;
  title: string;
  title_orig: string;
  translation: {
    id: number;
    title: string;
    type: string;
  };
  episodes_count: number;
  seasons?: Record<string, { episodes: Record<string, { link: string; screenshots: string[] }> }>;
  link?: string;
}

interface KodikSearchResult {
  total: number;
  results: KodikItem[];
}

async function searchKodik(shikimoriId: string, title?: string): Promise<KodikItem[]> {
  try {
    const params: Record<string, string | boolean> = {
      token: KODIK_TOKEN,
      with_episodes: true,
      with_material_data: false,
      anime_status: "released,ongoing",
    };
    if (shikimoriId) {
      params.shikimori_id = shikimoriId;
    } else if (title) {
      params.title = title;
      params.only_anime = true;
    }

    const { data } = await axios.post<KodikSearchResult>(`${KODIK_API}/search`, null, {
      params,
      timeout: 8000,
    });
    return data.results || [];
  } catch (e) {
    logger.warn({ err: e }, "Kodik search failed");
    return [];
  }
}

async function getKodikM3u8(playerLink: string, quality = 720): Promise<string | null> {
  try {
    const iframeUrl = playerLink.startsWith("//") ? `https:${playerLink}` : playerLink;
    const { data: html } = await axios.get<string>(iframeUrl, {
      headers: {
        "Referer": "https://vk.com",
        "User-Agent": "Mozilla/5.0 (Linux; Android 11) AppleWebKit/537.36",
      },
      timeout: 10000,
    });

    const hashMatch = html.match(/videoLink\s*=\s*["']([^"']+)["']/);
    if (hashMatch) return hashMatch[1];

    const urlMatch = html.match(/src:\s*["']([^"']*\.m3u8[^"']*)["']/);
    if (urlMatch) return urlMatch[1];

    const m3uMatch = html.match(/["'](https?:\/\/[^"']*\.m3u8[^"']*)["']/);
    if (m3uMatch) return m3uMatch[1];

    return null;
  } catch (e) {
    logger.warn({ err: e }, "Failed to get Kodik m3u8");
    return null;
  }
}

async function getAnilibriaVoices(title: string): Promise<VoiceInfo[]> {
  try {
    const { data } = await axios.get(`${ANILIBRIA_API}/title/search`, {
      params: { search: title, limit: 5 },
      timeout: 8000,
    });
    const results = data?.list || data?.data?.list || [];
    return results.slice(0, 3).map((item: { id: number; names: { ru: string; en: string }; player: { episodes: { last: number } } }) => ({
      translationId: `anilibria_${item.id}`,
      label: "AniLibria (рус. озвучка)",
      source: "anilibria" as const,
      maxQuality: 1080,
      episodesCount: item.player?.episodes?.last || 0,
    }));
  } catch {
    return [];
  }
}

async function getAnilibriaStream(anilibriaId: string, episode: number, quality = 720): Promise<EpisodeStreamInfo | null> {
  try {
    const id = anilibriaId.replace("anilibria_", "");
    const { data } = await axios.get(`${ANILIBRIA_API}/title`, {
      params: { id },
      timeout: 8000,
    });
    const episodes = data?.player?.list || {};
    const ep = episodes[String(episode)];
    if (!ep) return null;

    const hls = ep.hls;
    const qualityMap: Record<string, number> = { fhd: 1080, hd: 720, sd: 480 };
    const available = Object.keys(hls || {})
      .filter((k) => hls[k])
      .map((k) => qualityMap[k] || 720);

    let url = "";
    if (quality >= 1080 && hls?.fhd) url = hls.fhd;
    else if (quality >= 720 && hls?.hd) url = hls.hd;
    else if (hls?.sd) url = hls.sd;
    else url = hls?.hd || hls?.fhd || hls?.sd || "";

    if (!url) return null;
    const fullUrl = url.startsWith("//") ? `https:${url}` : url;

    return { url: fullUrl, quality, availableQualities: available };
  } catch {
    return null;
  }
}

export async function getVoices(shikimoriId: string, title?: string, originalTitle?: string): Promise<VoiceInfo[]> {
  const voices: VoiceInfo[] = [];

  const kodikItems = await searchKodik(shikimoriId, title || originalTitle);
  for (const item of kodikItems) {
    voices.push({
      translationId: `kodik_${item.id}`,
      label: item.translation?.title || "Неизвестная озвучка",
      source: "kodik",
      maxQuality: 720,
      episodesCount: item.episodes_count || 0,
    });
  }

  if (title || originalTitle) {
    const anilibriaVoices = await getAnilibriaVoices(title || originalTitle || "");
    voices.push(...anilibriaVoices);
  }

  return voices;
}

export async function getEpisodeStream(
  shikimoriId: string,
  translationId: string,
  episode: number,
  quality = 720,
  title?: string,
  originalTitle?: string
): Promise<EpisodeStreamInfo | null> {
  if (translationId.startsWith("anilibria_")) {
    return getAnilibriaStream(translationId, episode, quality);
  }

  if (translationId.startsWith("kodik_")) {
    const kodikId = translationId.replace("kodik_", "");
    try {
      const { data } = await axios.post<KodikSearchResult>(
        `${KODIK_API}/search`,
        null,
        {
          params: { token: KODIK_TOKEN, id: kodikId, with_episodes: true },
          timeout: 8000,
        }
      );
      const item = data.results?.[0];
      if (!item) return null;

      const season = item.seasons ? Object.values(item.seasons)[0] : null;
      const epData = season?.episodes?.[String(episode)];
      const link = epData?.link || item.link;
      if (!link) return null;

      const m3u8 = await getKodikM3u8(link, quality);
      if (!m3u8) return null;

      return { url: m3u8, quality: 720, availableQualities: [360, 480, 720] };
    } catch (e) {
      logger.warn({ err: e }, "Kodik stream error");
    }
  }

  if (title || originalTitle) {
    return getAnilibriaStream(`anilibria_${shikimoriId}`, episode, quality);
  }

  return null;
}
