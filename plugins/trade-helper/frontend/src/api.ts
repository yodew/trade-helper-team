import ky from "ky";
import type { Options } from "ky";
import { z } from "zod";

export class ApiFailure extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiFailure";
  }
}
const errorSchema = z.object({ error: z.object({ code: z.string(), message: z.string() }) });
const http = ky.create({
  credentials: "same-origin",
  mode: "same-origin",
  redirect: "error",
  timeout: 15000,
  retry: 0,
  throwHttpErrors: false,
});
async function request(path: string, options: Options): Promise<Response> {
  let token: string | null;
  try {
    token = sessionStorage.getItem("trade-helper.session");
  } catch (error) {
    if (error instanceof DOMException)
      throw new ApiFailure(
        "STORAGE_UNAVAILABLE",
        "浏览器无法保存本机会话，请允许此页面的会话存储后重新打开。",
      );
    throw error;
  }
  if (!token)
    throw new ApiFailure("SESSION_REQUIRED", "请通过插件重新打开工作台，以建立本机会话。");
  const response = await http(new URL(path, location.origin), {
    ...options,
    headers: { "X-Trade-Session": token },
  });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const parsed = errorSchema.safeParse(body);
    if (parsed.success) throw new ApiFailure(parsed.data.error.code, parsed.data.error.message);
    throw new ApiFailure("HTTP_FAILED", "请求未完成，请稍后重试。");
  }
  return response;
}

export async function api<T>(
  path: string,
  schema: z.ZodType<T>,
  options: Options = {},
): Promise<T> {
  const response = await request(path, options);
  const parsed = schema.safeParse(await response.json());
  if (!parsed.success)
    throw new ApiFailure("RESPONSE_INVALID", "服务返回的数据格式不兼容，请检查插件版本。");
  return parsed.data;
}
export async function download(path: string, filename: string): Promise<void> {
  const response = await request(path, { timeout: 60000 });
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function displayFailure(error: unknown): ApiFailure {
  if (error instanceof ApiFailure) return error;
  return new ApiFailure(
    "CONNECTION_FAILED",
    "无法连接本机服务。请检查服务状态后重试；尚未确认的操作请先重新加载核实。",
  );
}
