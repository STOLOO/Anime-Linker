import axios from "axios";

const BASE = "https://shikimori.one/api";
const HEADERS = {
  "User-Agent": "AniLink VK Mini App (https://github.com/anilink)",
  "Accept": "application/json",
};

export interface ShikimoriAnime {
  id: number;
  name: string;
  russian: string;
  image: {
    original: string;
    preview: string;
    x96: string;
    x48: string;
  };
  url: string;
  kind: string;
  score: string;
  status: string;
  episodes: number;
  episodes_aired: number;
  aired_on: string | null;
  released_on: string | null;
  rating: string;
  genres: Array<{ id: number; name: string; russian: string; kind: string }>;
  description?: string;
  description_html?: string;
  screenshots?: Array<{ original: string; preview: string }>;
}

function posterUrl(path: string): string {
  if (!path) return "";
  if (path.startsWith("http")) return path;
  return `https://shikimori.one${path}`;
}

export function normalizeAnime(a: ShikimoriAnime) {
  return {
    id: String(a.id),
    title: a.russian || a.name,
    originalTitle: a.name !== a.russian ? a.name : null,
    poster: a.image?.original ? posterUrl(a.image.original) : null,
    rating: a.score ? parseFloat(a.score) : null,
    year: a.aired_on ? a.aired_on.slice(0, 4) : null,
    genres: (a.genres || []).map((g) => g.russian || g.name),
    description: a.description || null,
    episodes: a.episodes || a.episodes_aired || null,
    status: a.status || null,
  };
}

export async function fetchPopular(page = 1, limit = 20) {
  try {
    const { data } = await axios.get<ShikimoriAnime[]>(`${BASE}/animes`, {
      headers: HEADERS,
      params: {
        order: "popularity",
        limit,
        page,
        kind: "tv",
        status: "released,ongoing",
      },
      timeout: 10000,
    });
    return data.map(normalizeAnime);
  } catch {
    return [];
  }
}

export async function searchAnime(query: string, page = 1) {
  try {
    const { data } = await axios.get<ShikimoriAnime[]>(`${BASE}/animes`, {
      headers: HEADERS,
      params: { search: query, limit: 20, page },
      timeout: 10000,
    });
    return data.map(normalizeAnime);
  } catch {
    return [];
  }
}

export async function fetchByGenre(genre: string, page = 1) {
  const genreMap: Record<string, number> = {
    "Экшн": 1,
    "Приключения": 2,
    "Комедия": 4,
    "Драма": 8,
    "Фэнтези": 10,
    "Романтика": 22,
    "Триллер": 37,
    "Sci-Fi": 24,
    "Спорт": 30,
    "Мистика": 7,
    "Horror": 14,
  };
  const genreId = genreMap[genre];
  try {
    const { data } = await axios.get<ShikimoriAnime[]>(`${BASE}/animes`, {
      headers: HEADERS,
      params: {
        genre: genreId || "",
        limit: 20,
        page,
        order: "popularity",
        ...(genreId ? {} : { search: genre }),
      },
      timeout: 10000,
    });
    return data.map(normalizeAnime);
  } catch {
    return [];
  }
}

export async function fetchAnimeById(id: string) {
  try {
    const { data } = await axios.get<ShikimoriAnime>(`${BASE}/animes/${id}`, {
      headers: HEADERS,
      timeout: 10000,
    });
    const base = normalizeAnime(data);
    return {
      ...base,
      screenshots: (data.screenshots || []).map((s) => posterUrl(s.original)),
    };
  } catch {
    return null;
  }
}

export async function fetchAnimeByName(name: string): Promise<ShikimoriAnime | null> {
  try {
    const { data } = await axios.get<ShikimoriAnime[]>(`${BASE}/animes`, {
      headers: HEADERS,
      params: { search: name, limit: 5 },
      timeout: 10000,
    });
    return data[0] || null;
  } catch {
    return null;
  }
}
