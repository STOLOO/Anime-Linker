import { pgTable, text, integer, timestamp, primaryKey } from "drizzle-orm/pg-core";
import { createInsertSchema } from "drizzle-zod";
import { z } from "zod/v4";

export const watchHistoryTable = pgTable(
  "watch_history",
  {
    userId: text("user_id").notNull(),
    animeId: text("anime_id").notNull(),
    title: text("title").notNull(),
    poster: text("poster"),
    episode: integer("episode").notNull().default(1),
    totalEpisodes: integer("total_episodes").notNull().default(0),
    voiceLabel: text("voice_label"),
    translationId: text("translation_id"),
    quality: integer("quality").notNull().default(720),
    genres: text("genres").array().notNull().default([]),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [primaryKey({ columns: [table.userId, table.animeId] })]
);

export const insertHistorySchema = createInsertSchema(watchHistoryTable).omit({ updatedAt: true });
export type InsertHistory = z.infer<typeof insertHistorySchema>;
export type WatchHistory = typeof watchHistoryTable.$inferSelect;
