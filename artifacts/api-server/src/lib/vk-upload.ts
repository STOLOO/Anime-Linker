import axios from "axios";
import FormData from "form-data";
import { spawn } from "child_process";
import fs from "fs";
import path from "path";
import os from "os";
import { db } from "@workspace/db";
import { videoJobsTable } from "@workspace/db";
import { eq } from "drizzle-orm";
import { logger } from "./logger";

const VK_API = "https://api.vk.com/method";
const VK_VERSION = "5.199";
const GROUP_TOKEN = process.env.VK_GROUP_TOKEN || "";
const USER_TOKEN = process.env.VK_USER_TOKEN || "";
const STORAGE_GROUP_ID = parseInt(process.env.VK_STORAGE_GROUP_ID || "239591719", 10);

async function updateJob(jobId: string, updates: Partial<typeof videoJobsTable.$inferInsert>) {
  await db.update(videoJobsTable).set(updates).where(eq(videoJobsTable.jobId, jobId));
}

async function downloadM3u8(m3u8Url: string, outputPath: string, onProgress?: (pct: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const args = [
      "-y",
      "-i", m3u8Url,
      "-c", "copy",
      "-bsf:a", "aac_adtstoasc",
      "-movflags", "+faststart",
      outputPath,
    ];

    const proc = spawn("ffmpeg", args, { stdio: ["ignore", "pipe", "pipe"] });

    let duration = 0;
    proc.stderr?.on("data", (chunk: Buffer) => {
      const text = chunk.toString();
      const durMatch = text.match(/Duration:\s*(\d+):(\d+):(\d+\.\d+)/);
      if (durMatch) {
        duration = parseInt(durMatch[1]) * 3600 + parseInt(durMatch[2]) * 60 + parseFloat(durMatch[3]);
      }
      const timeMatch = text.match(/time=(\d+):(\d+):(\d+\.\d+)/);
      if (timeMatch && duration > 0) {
        const current = parseInt(timeMatch[1]) * 3600 + parseInt(timeMatch[2]) * 60 + parseFloat(timeMatch[3]);
        onProgress?.(Math.min(90, Math.round((current / duration) * 90)));
      }
    });

    proc.on("close", (code) => {
      if (code === 0) resolve();
      else reject(new Error(`ffmpeg exited with code ${code}`));
    });
  });
}

async function uploadToVk(filePath: string, title: string, token?: string): Promise<{ ownerId: number; videoId: number }> {
  const useToken = token || USER_TOKEN || GROUP_TOKEN;
  if (!useToken) throw new Error("No VK token configured");

  const saveRes = await axios.post(`${VK_API}/video.save`, null, {
    params: {
      access_token: useToken,
      v: VK_VERSION,
      name: title,
      group_id: STORAGE_GROUP_ID,
      is_private: 1,
      no_comments: 1,
    },
    timeout: 15000,
  });

  const uploadData = saveRes.data?.response;
  if (!uploadData?.upload_url) throw new Error("Failed to get VK upload URL");

  const fileStream = fs.createReadStream(filePath);
  const fileSize = fs.statSync(filePath).size;

  const form = new FormData();
  form.append("video_file", fileStream, {
    filename: "video.mp4",
    contentType: "video/mp4",
    knownLength: fileSize,
  });

  await axios.post(uploadData.upload_url, form, {
    headers: form.getHeaders(),
    maxContentLength: Infinity,
    maxBodyLength: Infinity,
    timeout: 300000,
  });

  const ownerId = uploadData.owner_id as number;
  const videoId = uploadData.video_id as number;
  return { ownerId, videoId };
}

export async function processVideoJob(
  jobId: string,
  m3u8Url: string,
  title: string,
  vkAccessToken?: string
): Promise<void> {
  const tmpDir = os.tmpdir();
  const outputFile = path.join(tmpDir, `anilink_${jobId}.mp4`);

  try {
    await updateJob(jobId, { status: "downloading", progress: 0 });

    await downloadM3u8(m3u8Url, outputFile, async (pct) => {
      await updateJob(jobId, { progress: pct });
    });

    await updateJob(jobId, { status: "uploading", progress: 90 });

    const { ownerId, videoId } = await uploadToVk(outputFile, title, vkAccessToken);

    await updateJob(jobId, {
      status: "done",
      progress: 100,
      vkOwnerId: ownerId,
      vkVideoId: videoId,
    });

    logger.info({ jobId, ownerId, videoId }, "Video upload complete");
  } catch (e) {
    const error = e instanceof Error ? e.message : String(e);
    await updateJob(jobId, { status: "error", error });
    logger.error({ jobId, error }, "Video job failed");
  } finally {
    if (fs.existsSync(outputFile)) {
      fs.unlinkSync(outputFile);
    }
  }
}
