import { pgTable, text, integer, timestamp, primaryKey } from "drizzle-orm/pg-core";
import { createInsertSchema } from "drizzle-zod";
import { z } from "zod/v4";

export const subscriptionsTable = pgTable(
  "subscriptions",
  {
    userId: text("user_id").notNull(),
    animeId: text("anime_id").notNull(),
    title: text("title").notNull(),
    poster: text("poster"),
    translationId: text("translation_id").notNull(),
    voiceLabel: text("voice_label").notNull(),
    lastEpisode: integer("last_episode").notNull().default(0),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (table) => [primaryKey({ columns: [table.userId, table.animeId] })]
);

export const insertSubscriptionSchema = createInsertSchema(subscriptionsTable).omit({ createdAt: true });
export type InsertSubscription = z.infer<typeof insertSubscriptionSchema>;
export type Subscription = typeof subscriptionsTable.$inferSelect;
