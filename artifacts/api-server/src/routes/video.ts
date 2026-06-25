import { Router, type IRouter } from "express";
import { eq } from "drizzle-orm";
import { db, videoJobsTable } from "@workspace/db";
import {
  UploadVideoToVkBody,
  UploadVideoToVkResponse,
  GetVideoJobStatusParams,
  GetVideoJobStatusResponse,
} from "@workspace/api-zod";
import { getEpisodeStream } from "../lib/kodik";
import { processVideoJob } from "../lib/vk-upload";
import { logger } from "../lib/logger";

function randomId(): string {
  return `${Date.now()}_${Math.random().toString(36).slice(2, 9)}`;
}

const router: IRouter = Router();

router.post("/video/upload", async (req, res): Promise<void> => {
  const body = UploadVideoToVkBody.safeParse(req.body);
  if (!body.success) {
    res.status(400).json({ error: body.error.message });
    return;
  }

  const { userId, animeId, title, episode, translationId, quality, vkAccessToken } = body.data;

  const stream = await getEpisodeStream(animeId, translationId, episode, quality ?? 720);
  if (!stream) {
    res.status(404).json({ error: "Stream not found — cannot upload" });
    return;
  }

  const jobId = randomId();
  await db.insert(videoJobsTable).values({
    jobId,
    userId,
    animeId,
    animeTitle: title,
    episode,
    translationId,
    quality: quality ?? 720,
    status: "pending",
    progress: 0,
  });

  processVideoJob(jobId, stream.url, `${title} - Эпизод ${episode}`, vkAccessToken ?? undefined).catch(
    (e) => logger.error({ err: e, jobId }, "Background job error")
  );

  res.status(202).json(
    UploadVideoToVkResponse.parse({
      jobId,
      status: "pending",
      progress: 0,
      vkOwnerId: null,
      vkVideoId: null,
      error: null,
    })
  );
});

router.get("/video/status/:jobId", async (req, res): Promise<void> => {
  const rawId = Array.isArray(req.params.jobId) ? req.params.jobId[0] : req.params.jobId;
  const params = GetVideoJobStatusParams.safeParse({ jobId: rawId });
  if (!params.success) {
    res.status(400).json({ error: "Invalid jobId" });
    return;
  }

  const [job] = await db.select().from(videoJobsTable).where(eq(videoJobsTable.jobId, params.data.jobId));
  if (!job) {
    res.status(404).json({ error: "Job not found" });
    return;
  }

  res.json(
    GetVideoJobStatusResponse.parse({
      jobId: job.jobId,
      status: job.status,
      progress: job.progress ?? null,
      vkOwnerId: job.vkOwnerId ?? null,
      vkVideoId: job.vkVideoId ?? null,
      error: job.error ?? null,
    })
  );
});

export default router;
