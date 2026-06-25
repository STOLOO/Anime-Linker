import { Router, type IRouter } from "express";
import {
  GetPopularAnimeQueryParams,
  GetPopularAnimeResponse,
  SearchAnimeQueryParams,
  SearchAnimeResponse,
  GetAnimeByGenreQueryParams,
  GetAnimeByGenreResponse,
  GetAnimeByIdParams,
  GetAnimeByIdResponse,
  GetAnimeVoicesParams,
  GetAnimeVoicesQueryParams,
  GetAnimeVoicesResponse,
  GetEpisodeStreamParams,
  GetEpisodeStreamQueryParams,
  GetEpisodeStreamResponse,
} from "@workspace/api-zod";
import { fetchPopular, searchAnime, fetchByGenre, fetchAnimeById } from "../lib/shikimori";
import { getVoices, getEpisodeStream } from "../lib/kodik";

const router: IRouter = Router();

router.get("/anime/popular", async (req, res): Promise<void> => {
  const params = GetPopularAnimeQueryParams.safeParse(req.query);
  const page = params.success ? (params.data.page ?? 1) : 1;
  const limit = params.success ? (params.data.limit ?? 20) : 20;
  const results = await fetchPopular(page, limit);
  res.json(GetPopularAnimeResponse.parse(results));
});

router.get("/anime/search", async (req, res): Promise<void> => {
  const params = SearchAnimeQueryParams.safeParse(req.query);
  if (!params.success || !params.data.q) {
    res.status(400).json({ error: "Missing query parameter 'q'" });
    return;
  }
  const results = await searchAnime(params.data.q, params.data.page ?? 1);
  res.json(SearchAnimeResponse.parse(results));
});

router.get("/anime/genre", async (req, res): Promise<void> => {
  const params = GetAnimeByGenreQueryParams.safeParse(req.query);
  if (!params.success || !params.data.genre) {
    res.status(400).json({ error: "Missing query parameter 'genre'" });
    return;
  }
  const results = await fetchByGenre(params.data.genre, params.data.page ?? 1);
  res.json(GetAnimeByGenreResponse.parse(results));
});

router.get("/anime/:id", async (req, res): Promise<void> => {
  const rawId = Array.isArray(req.params.id) ? req.params.id[0] : req.params.id;
  const params = GetAnimeByIdParams.safeParse({ id: rawId });
  if (!params.success) {
    res.status(400).json({ error: "Invalid anime id" });
    return;
  }
  const anime = await fetchAnimeById(params.data.id);
  if (!anime) {
    res.status(404).json({ error: "Anime not found" });
    return;
  }
  res.json(GetAnimeByIdResponse.parse(anime));
});

router.get("/anime/:id/voices", async (req, res): Promise<void> => {
  const rawId = Array.isArray(req.params.id) ? req.params.id[0] : req.params.id;
  const pathParams = GetAnimeVoicesParams.safeParse({ id: rawId });
  if (!pathParams.success) {
    res.status(400).json({ error: "Invalid anime id" });
    return;
  }
  const query = GetAnimeVoicesQueryParams.safeParse(req.query);
  const title = query.success ? query.data.title : undefined;
  const originalTitle = query.success ? query.data.originalTitle : undefined;

  const voices = await getVoices(pathParams.data.id, title, originalTitle);
  res.json(GetAnimeVoicesResponse.parse(voices));
});

router.get("/anime/:id/episode", async (req, res): Promise<void> => {
  const rawId = Array.isArray(req.params.id) ? req.params.id[0] : req.params.id;
  const pathParams = GetEpisodeStreamParams.safeParse({ id: rawId });
  if (!pathParams.success) {
    res.status(400).json({ error: "Invalid anime id" });
    return;
  }
  const query = GetEpisodeStreamQueryParams.safeParse(req.query);
  if (!query.success || !query.data.episode || !query.data.translationId) {
    res.status(400).json({ error: "Missing episode or translationId" });
    return;
  }

  const stream = await getEpisodeStream(
    pathParams.data.id,
    query.data.translationId,
    query.data.episode,
    query.data.quality ?? 720,
  );

  if (!stream) {
    res.status(404).json({ error: "Stream not found" });
    return;
  }

  res.json(GetEpisodeStreamResponse.parse(stream));
});

export default router;
