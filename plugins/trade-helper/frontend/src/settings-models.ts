import { z } from "zod";

export const themeSchema = z.enum(["light", "dark"]);
export type Theme = z.infer<typeof themeSchema>;
export const preferencesSchema = z.object({ theme: themeSchema, revision: z.string() }).readonly();
export const statusSchema = z
  .object({
    version: z.string(),
    service_url: z.string(),
    customer_db: z.string(),
    backups_dir: z.string(),
    business_timezone: z.string(),
    database_status: z.enum(["ready", "missing", "needs_attention"]),
    database_message: z.string(),
  })
  .readonly();
export const transportSchema = z.enum(["starttls", "ssl", "plain"]);
export const senderSchema = z
  .object({
    configured: z.boolean(),
    revision: z.string(),
    host: z.string(),
    port: z.number(),
    username: z.string(),
    from_email: z.string(),
    from_name: z.string(),
    reply_to: z.string(),
    sender_company: z.string(),
    transport: transportSchema,
    has_password: z.boolean(),
    environment_available: z.boolean(),
  })
  .readonly();
export type Sender = z.infer<typeof senderSchema>;
export const backupSchema = z
  .object({ id: z.string(), created_at: z.string(), byte_count: z.number() })
  .readonly();
export const backupsSchema = z.object({ items: z.array(backupSchema).readonly() }).readonly();
const countSchema = z.object({ table: z.string(), rows: z.number() }).readonly();
export const restoreSchema = z
  .object({
    backup_id: z.string(),
    preview_id: z.string(),
    current_counts: z.array(countSchema).readonly(),
    backup_counts: z.array(countSchema).readonly(),
  })
  .readonly();
export type Restore = z.infer<typeof restoreSchema>;
export const restoredSchema = z
  .object({ restored_backup_id: z.string(), safety_backup_id: z.string() })
  .readonly();
