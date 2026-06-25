import { Router, type IRouter } from "express";
import { eq, and } from "drizzle-orm";
import { db, favoritesTable } from "@workspace/db";
import {
  GetFavoritesQueryParams,
  GetFavoritesResponse,
  AddFavoriteBody,
  AddFavoriteResponse,
  RemoveFavoriteParams,
  RemoveFavoriteQueryParams,
  RemoveFavoriteResponse,
} from "@workspace/api-zod";

const router: IRouter = Router();

router.get("/favorites", async (req, res): Promise<void> => {
  const params = GetFavoritesQueryParams.safeParse(req.query);
  if (!params.success || !params.data.userId) {
    res.status(400).json({ error: "Missing userId" });
    return;
  }
  const rows = await db
    .select()
    .from(favoritesTable)
    .where(eq(favoritesTable.userId, params.data.userId))
    .orderBy(favoritesTable.createdAt);

  const result = rows.map((r) => ({
    userId: r.userId,
    animeId: r.animeId,
    title: r.title,
    poster: r.poster ?? null,
    genres: r.genres ?? [],
    createdAt: r.createdAt.toISOString(),
  }));
  res.json(GetFavoritesResponse.parse(result));
});

router.post("/favorites", async (req, res): Promise<void> => {
  const body = AddFavoriteBody.safeParse(req.body);
  if (!body.success) {
    res.status(400).json({ error: body.error.message });
    return;
  }
  const { userId, animeId, title, poster, genres } = body.data;

  await db
    .insert(favoritesTable)
    .values({ userId, animeId, title, poster: poster ?? null, genres: genres ?? [] })
    .onConflictDoNothing();

  const [row] = await db
    .select()
    .from(favoritesTable)
    .where(and(eq(favoritesTable.userId, userId), eq(favoritesTable.animeId, animeId)));

  res.status(201).json(
    AddFavoriteResponse.parse({
      userId: row.userId,
      animeId: row.animeId,
      title: row.title,
      poster: row.poster ?? null,
      genres: row.genres ?? [],
      createdAt: row.createdAt.toISOString(),
    })
  );
});

router.delete("/favorites/:animeId", async (req, res): Promise<void> => {
  const rawId = Array.isArray(req.params.animeId) ? req.params.animeId[0] : req.params.animeId;
  const pathParams = RemoveFavoriteParams.safeParse({ animeId: rawId });
  const queryParams = RemoveFavoriteQueryParams.safeParse(req.query);

  if (!pathParams.success || !queryParams.success || !queryParams.data.userId) {
    res.status(400).json({ error: "Invalid request" });
    return;
  }

  await db
    .delete(favoritesTable)
    .where(
      and(
        eq(favoritesTable.userId, queryParams.data.userId),
        eq(favoritesTable.animeId, pathParams.data.animeId)
      )
    );

  res.json(RemoveFavoriteResponse.parse({ ok: true }));
});

export default router;
