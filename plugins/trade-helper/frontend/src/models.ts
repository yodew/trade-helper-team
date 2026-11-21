import { z } from "zod";

export const fields = [
  ["name", "姓名"],
  ["company", "公司"],
  ["email", "邮箱"],
  ["phone", "电话"],
  ["whatsapp", "WhatsApp"],
  ["country", "国家"],
  ["region", "地区"],
  ["city", "城市"],
  ["source", "来源"],
  ["stage", "客户阶段"],
  ["priority", "优先级"],
  ["interested_products", "意向产品"],
  ["target_price", "目标价格"],
  ["quantity", "数量"],
  ["packaging_requirements", "包装要求"],
  ["certification_requirements", "认证要求"],
  ["payment_terms", "付款方式"],
  ["trade_terms", "贸易条款"],
  ["destination_port", "目的港"],
  ["next_follow_up_at", "下次跟进"],
  ["notes", "备注"],
] as const;
export type CustomerField = (typeof fields)[number][0];
const nullableText = z.string().nullable();
export const eventSchema = z
  .object({ event_type: z.string(), content: z.string(), event_at: nullableText })
  .readonly();
export const customerSchema = z
  .object({
    id: z.number().int().positive().brand<"CustomerId">(),
    name: nullableText,
    company: nullableText,
    email: nullableText,
    phone: nullableText,
    whatsapp: nullableText,
    country: nullableText,
    region: nullableText,
    city: nullableText,
    source: nullableText,
    stage: nullableText,
    priority: nullableText,
    interested_products: nullableText,
    target_price: nullableText,
    quantity: nullableText,
    packaging_requirements: nullableText,
    certification_requirements: nullableText,
    payment_terms: nullableText,
    trade_terms: nullableText,
    destination_port: nullableText,
    next_follow_up_at: nullableText,
    notes: nullableText,
    created_at: z.string(),
    updated_at: z.string(),
    tags: z.array(z.string()).readonly(),
    events: z.array(eventSchema).readonly(),
  })
  .readonly();
export type Customer = z.infer<typeof customerSchema>;
export type CustomerId = Customer["id"];
export const pageSchema = z
  .object({
    total: z.number(),
    limit: z.number(),
    offset: z.number(),
    customers: z.array(customerSchema).readonly(),
  })
  .readonly();
export const followupSchema = pageSchema
  .unwrap()
  .extend({
    reference_date: z.string(),
    timezone_name: z.string(),
    summary: z
      .object({
        overdue: z.number(),
        today: z.number(),
        next7: z.number(),
        later: z.number(),
        invalid: z.number(),
        unscheduled: z.number(),
      })
      .readonly(),
  })
  .readonly();
export const historySchema = z
  .object({
    total: z.number(),
    limit: z.number(),
    offset: z.number(),
    events: z.array(eventSchema.unwrap().extend({ id: z.number().int() }).readonly()).readonly(),
  })
  .readonly();
export type Page = z.infer<typeof pageSchema>;
export type FollowupPage = z.infer<typeof followupSchema>;
export type History = z.infer<typeof historySchema>;
export type View = "followups" | "customers";
export type Bucket = "all" | "overdue" | "today" | "next7" | "invalid";
export const bucketLabels = [
  ["all", "全部"],
  ["overdue", "逾期"],
  ["today", "今日"],
  ["next7", "未来七天"],
  ["invalid", "日期待检查"],
] as const;
export function unreachable(value: never): never {
  throw new TypeError(`Unexpected variant: ${String(value)}`);
}
export function priorityLabel(value: string | null): string {
  return ({ high: "高", medium: "中", low: "低" }[value ?? ""] ?? value) || "未设置";
}
