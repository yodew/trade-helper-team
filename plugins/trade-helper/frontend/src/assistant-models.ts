import { z } from "zod";

export const assistantSchema = z
  .object({
    state: z.enum([
      "disconnected",
      "unavailable",
      "needs_login",
      "ready",
      "running",
      "approval",
      "cancelling",
      "incompatible",
      "error",
    ]),
    login_directory: z.string().default(""),
    installed: z.boolean(),
    cli_version: z.string(),
    message: z.string(),
    revision: z.number().int(),
    messages: z
      .array(
        z
          .object({
            id: z.string(),
            role: z.enum(["user", "assistant", "notice"]),
            text: z.string(),
          })
          .readonly(),
      )
      .readonly(),
    approvals: z
      .array(
        z.object({ id: z.string(), kind: z.enum(["command", "file", "permissions"]) }).readonly(),
      )
      .readonly(),
  })
  .readonly();
export type Assistant = z.infer<typeof assistantSchema>;
export const stateLabels = {
  disconnected: "尚未连接",
  unavailable: "未安装 Codex",
  needs_login: "需要登录",
  ready: "可以提问",
  running: "正在回复",
  approval: "等待处理",
  cancelling: "正在取消",
  incompatible: "版本不兼容",
  error: "连接异常",
} as const satisfies Readonly<Record<Assistant["state"], string>>;
