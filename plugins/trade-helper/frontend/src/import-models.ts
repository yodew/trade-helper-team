import { z } from "zod";

export const importPreviewSchema = z.object({
  id: z.string(),
  source: z.string(),
  headers: z.array(z.string()),
  mapping: z.array(z.string().nullable()),
  offset: z.number(),
  limit: z.number(),
  total: z.number(),
  rows: z.array(
    z.object({
      number: z.number(),
      revision: z.string(),
      archived_tags: z.number(),
      archived_events: z.number(),
      values: z.record(z.string(), z.string()),
      errors: z.array(z.string()),
      duplicates: z.array(
        z.object({
          customer_id: z.number(),
          name: z.string(),
          company: z.string(),
          reasons: z.array(z.string()),
        }),
      ),
      same_file_rows: z.array(z.number()),
    }),
  ),
});
export type ImportPreview = z.infer<typeof importPreviewSchema>;
export type ImportRow = ImportPreview["rows"][number];

export const importReceiptSchema = z.object({
  id: z.string(),
  created_at: z.string(),
  undone_at: z.string().nullable(),
  inserted: z.number(),
  merged: z.number(),
  skipped: z.number(),
});
export const importHistorySchema = z.object({ items: z.array(importReceiptSchema) });
export type ImportReceipt = z.infer<typeof importReceiptSchema>;
