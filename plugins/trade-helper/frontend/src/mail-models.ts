import { z } from "zod";

export const mailPreviewSchema = z.object({
  plan_id: z.string(),
  expires_at: z.string(),
  messages: z.array(
    z.object({
      customer_id: z.number(),
      email: z.string(),
      name: z.string().nullable(),
      company: z.string().nullable(),
      subject: z.string(),
      body: z.string(),
    }),
  ),
  files: z.array(z.string()),
  total_bytes: z.number(),
  skipped: z.array(z.number()),
});
export const mailHistorySchema = z.object({
  items: z.array(
    z.object({
      plan_id: z.string(),
      status: z.string(),
      created_at: z.string(),
      sent: z.number(),
      failed: z.number(),
      uncertain: z.number(),
      unattempted: z.number(),
      deliveries: z.array(z.object({ customer_id: z.number(), status: z.string() })),
    }),
  ),
});
export const mailResultSchema = z.object({
  status: z.string(),
  counts: z.record(z.string(), z.number()),
});
export type MailPreview = z.infer<typeof mailPreviewSchema>;
export const outcomeLabels: Readonly<Record<string, string>> = {
  previewed: "仅预览",
  preview_unavailable: "预览不可用",
  expired: "预览已过期",
  completed: "发送完成",
  partial: "部分发送成功",
  failed: "发送未完成",
  needs_review: "进度或结果待核实",
};

export const deliveryLabels: Readonly<Record<string, string>> = {
  pending: "未尝试",
  sent: "已发送",
  failed: "投递失败",
  unknown: "待核实",
};
