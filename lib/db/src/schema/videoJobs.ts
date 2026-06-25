import { pgTable, text, integer, timestamp } from "drizzle-orm/pg-core";
import { createInsertSchema } from "drizzle-zod";
import { z } from "zod/v4";

export const videoJobsTable = pgTable("video_jobs", {
  jobId: text("job_id").primaryKey(),
  userId: text("user_id").notNull(),
  animeId: text("anime_id").notNull(),
  animeTitle: text("anime_title").notNull(),
  episode: integer("episode").notNull(),
  translationId: text("translation_id").notNull(),
  quality: integer("quality").notNull().default(720),
  status: text("status").notNull().default("pending"),
  progress: integer("progress"),
  vkOwnerId: integer("vk_owner_id"),
  vkVideoId: integer("vk_video_id"),
  error: text("error"),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow().$onUpdate(() => new Date()),
});

export const insertVideoJobSchema = createInsertSchema(videoJobsTable).omit({ createdAt: true, updatedAt: true });
export type InsertVideoJob = z.infer<typeof insertVideoJobSchema>;
export type VideoJob = typeof videoJobsTable.$inferSelect;
