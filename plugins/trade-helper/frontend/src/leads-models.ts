import { z } from "zod";

const sourceUrl = z.string().regex(/^https?:\/\//i);
const batchSummary = z.object({
  id: z.string().regex(/^[a-f0-9]{32}$/),
  product: z.string(),
  staged_at: z.string(),
  count: z.number(),
});
export const leadBatchesSchema = z.object({ batches: z.array(batchSummary) });
export const leadSchema = z.object({
  candidate_id: z.string(),
  company: z.string(),
  country: z.string(),
  website: z.union([z.literal(""), sourceUrl]),
  score: z.number(),
  confidence: z.enum(["high", "medium", "review", "insufficient"]),
  email_status: z.enum(["verified", "not_found", "conflict", "not_attempted"]),
  contact_research: z.object({ searched_at: z.string() }),
  most_recent_demand_date: z.string(),
  evidence: z.array(
    z.object({ url: sourceUrl, title: z.string(), summary: z.string(), event_date: z.string() }),
  ),
  contacts: z.array(
    z.object({ value: z.string(), source_url: sourceUrl, last_verified_date: z.string() }),
  ),
  gaps: z.array(z.string()),
  risk_flags: z.array(z.string()),
});
export type Lead = z.infer<typeof leadSchema>;
export const leadBatchSchema = z.object({
  id: batchSummary.shape.id,
  request: z.object({ as_of_date: z.string(), timeframe_months: z.number() }),
  candidates: z.array(leadSchema),
  deduplicated: z.number(),
});
export const leadPreviewSchema = z.object({
  selection: z.object({ batch_id: z.string(), candidate_id: z.string() }),
  revision: z.string(),
  fields: z.record(z.string(), z.string()),
  duplicates: z.array(
    z.object({ id: z.number(), company: z.string(), reasons: z.array(z.string()) }),
  ),
  warnings: z.array(z.string()),
  imported_customer_id: z.number().nullable(),
});
export const leadConfirmationSchema = z.object({ customer_id: z.number() });

export const confidence = {
  high: "高置信度",
  medium: "中置信度",
  review: "需复核",
  insufficient: "证据不足",
} as const;

export const emailStatus = {
  verified: "找到公开业务邮箱",
  not_found: "已查找，未找到邮箱",
  conflict: "邮箱状态待核对",
  not_attempted: "未完成邮箱查找",
} as const;
