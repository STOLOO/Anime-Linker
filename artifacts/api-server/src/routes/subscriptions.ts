import { Router, type IRouter } from "express";
import { eq, and } from "drizzle-orm";
import { db, subscriptionsTable } from "@workspace/db";
import {
  GetSubscriptionsQueryParams,
  GetSubscriptionsResponse,
  AddSubscriptionBody,
  AddSubscriptionResponse,
  RemoveSubscriptionParams,
  RemoveSubscriptionQueryParams,
  RemoveSubscriptionResponse,
} from "@workspace/api-zod";

const router: IRouter = Router();

router.get("/subscriptions", async (req, res): Promise<void> => {
  const params = GetSubscriptionsQueryParams.safeParse(req.query);
  if (!params.success || !params.data.userId) {
    res.status(400).json({ error: "Missing userId" });
    return;
  }

  const rows = await db
    .select()
    .from(subscriptionsTable)
    .where(eq(subscriptionsTable.userId, params.data.userId))
    .orderBy(subscriptionsTable.createdAt);

  const result = rows.map((r) => ({
    userId: r.userId,
    animeId: r.animeId,
    title: r.title,
    poster: r.poster ?? null,
    translationId: r.translationId,
    voiceLabel: r.voiceLabel,
    lastEpisode: r.lastEpisode,
    createdAt: r.createdAt.toISOString(),
  }));

  res.json(GetSubscriptionsResponse.parse(result));
});

router.post("/subscriptions", async (req, res): Promise<void> => {
  const body = AddSubscriptionBody.safeParse(req.body);
  if (!body.success) {
    res.status(400).json({ error: body.error.message });
    return;
  }
  const { userId, animeId, title, poster, translationId, voiceLabel, lastEpisode } = body.data;

  await db
    .insert(subscriptionsTable)
    .values({ userId, animeId, title, poster: poster ?? null, translationId, voiceLabel, lastEpisode })
    .onConflictDoUpdate({
      target: [subscriptionsTable.userId, subscriptionsTable.animeId],
      set: { translationId, voiceLabel, lastEpisode },
    });

  const [row] = await db
    .select()
    .from(subscriptionsTable)
    .where(and(eq(subscriptionsTable.userId, userId), eq(subscriptionsTable.animeId, animeId)));

  res.status(201).json(
    AddSubscriptionResponse.parse({
      userId: row.userId,
      animeId: row.animeId,
      title: row.title,
      poster: row.poster ?? null,
      translationId: row.translationId,
      voiceLabel: row.voiceLabel,
      lastEpisode: row.lastEpisode,
      createdAt: row.createdAt.toISOString(),
    })
  );
});

router.delete("/subscriptions/:animeId", async (req, res): Promise<void> => {
  const rawId = Array.isArray(req.params.animeId) ? req.params.animeId[0] : req.params.animeId;
  const pathParams = RemoveSubscriptionParams.safeParse({ animeId: rawId });
  const queryParams = RemoveSubscriptionQueryParams.safeParse(req.query);

  if (!pathParams.success || !queryParams.success || !queryParams.data.userId) {
    res.status(400).json({ error: "Invalid request" });
    return;
  }

  await db
    .delete(subscriptionsTable)
    .where(
      and(
        eq(subscriptionsTable.userId, queryParams.data.userId),
        eq(subscriptionsTable.animeId, pathParams.data.animeId)
      )
    );

  res.json(RemoveSubscriptionResponse.parse({ ok: true }));
});

export default router;
