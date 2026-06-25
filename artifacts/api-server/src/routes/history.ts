import { Router, type IRouter } from "express";
import { eq, and, desc } from "drizzle-orm";
import { db, watchHistoryTable } from "@workspace/db";
import {
  GetHistoryQueryParams,
  GetHistoryResponse,
  SaveProgressBody,
  SaveProgressResponse,
  DeleteHistoryParams,
  DeleteHistoryQueryParams,
  DeleteHistoryResponse,
} from "@workspace/api-zod";

const router: IRouter = Router();

router.get("/history", async (req, res): Promise<void> => {
  const params = GetHistoryQueryParams.safeParse(req.query);
  if (!params.success || !params.data.userId) {
    res.status(400).json({ error: "Missing userId" });
    return;
  }
  const limit = params.data.limit ?? 20;

  const rows = await db
    .select()
    .from(watchHistoryTable)
    .where(eq(watchHistoryTable.userId, params.data.userId))
    .orderBy(desc(watchHistoryTable.updatedAt))
    .limit(limit);

  const result = rows.map((r) => ({
    userId: r.userId,
    animeId: r.animeId,
    title: r.title,
    poster: r.poster ?? null,
    episode: r.episode,
    totalEpisodes: r.totalEpisodes,
    voiceLabel: r.voiceLabel ?? null,
    translationId: r.translationId ?? null,
    quality: r.quality,
    updatedAt: r.updatedAt.toISOString(),
  }));

  res.json(GetHistoryResponse.parse(result));
});

router.post("/history", async (req, res): Promise<void> => {
  const body = SaveProgressBody.safeParse(req.body);
  if (!body.success) {
    res.status(400).json({ error: body.error.message });
    return;
  }
  const { userId, animeId, title, poster, episode, totalEpisodes, voiceLabel, translationId, quality } = body.data;

  await db
    .insert(watchHistoryTable)
    .values({
      userId,
      animeId,
      title,
      poster: poster ?? null,
      episode,
      totalEpisodes: totalEpisodes ?? 0,
      voiceLabel: voiceLabel ?? null,
      translationId: translationId ?? null,
      quality: quality ?? 720,
      genres: (body.data as { genres?: string[] }).genres ?? [],
    })
    .onConflictDoUpdate({
      target: [watchHistoryTable.userId, watchHistoryTable.animeId],
      set: {
        episode,
        totalEpisodes: totalEpisodes ?? 0,
        voiceLabel: voiceLabel ?? null,
        translationId: translationId ?? null,
        quality: quality ?? 720,
        updatedAt: new Date(),
      },
    });

  res.json(SaveProgressResponse.parse({ ok: true }));
});

router.delete("/history/:animeId", async (req, res): Promise<void> => {
  const rawId = Array.isArray(req.params.animeId) ? req.params.animeId[0] : req.params.animeId;
  const pathParams = DeleteHistoryParams.safeParse({ animeId: rawId });
  const queryParams = DeleteHistoryQueryParams.safeParse(req.query);

  if (!pathParams.success || !queryParams.success || !queryParams.data.userId) {
    res.status(400).json({ error: "Invalid request" });
    return;
  }

  await db
    .delete(watchHistoryTable)
    .where(
      and(
        eq(watchHistoryTable.userId, queryParams.data.userId),
        eq(watchHistoryTable.animeId, pathParams.data.animeId)
      )
    );

  res.json(DeleteHistoryResponse.parse({ ok: true }));
});

export default router;
