import { pgTable, text, timestamp, primaryKey } from "drizzle-orm/pg-core";
import { createInsertSchema } from "drizzle-zod";
import { z } from "zod/v4";

export const favoritesTable = pgTable(
  "favorites",
  {
    userId: text("user_id").notNull(),
    animeId: text("anime_id").notNull(),
    title: text("title").notNull(),
    poster: text("poster"),
    genres: text("genres").array().notNull().default([]),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [primaryKey({ columns: [table.userId, table.animeId] })]
);

export const insertFavoriteSchema = createInsertSchema(favoritesTable).omit({ createdAt: true });
export type InsertFavorite = z.infer<typeof insertFavoriteSchema>;
export type Favorite = typeof favoritesTable.$inferSelect;
