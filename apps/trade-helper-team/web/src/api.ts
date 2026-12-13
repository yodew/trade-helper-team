import ky, { HTTPError } from 'ky';
import { z } from 'zod';

export const accountSchema = z.object({
  id: z.uuid().brand<'AccountId'>(), login_name: z.string(), display_name: z.string(),
  role: z.enum(['admin', 'employee']), is_active: z.boolean(),
}).readonly();
export const resourceSchema = z.object({
  id: z.uuid().brand<'ResourceId'>(), visibility: z.enum(['public', 'private']),
  name: z.string(), category: z.string(), description: z.string().default(''), media_type: z.string(), size_bytes: z.number(),
  sha256: z.string(),
}).readonly();
export const grantSchema = z.object({ token: z.string(), expires_at: z.string() }).readonly();
export type Account = z.infer<typeof accountSchema>;
export type Resource = z.infer<typeof resourceSchema>;
export type Visibility = Resource['visibility'];
export type AccountFields = { readonly login_name: string; readonly display_name: string; readonly password: string };

export const api = ky.create({
  timeout: 30_000, retry: 0,
  hooks: {
    beforeRequest: [({ request }) => {
      if (request.method === 'GET') return;
      const csrf = document.cookie.split('; ').find((value) => value.startsWith('__Host-team-csrf='));
      if (csrf) request.headers.set('X-CSRF-Token', csrf.slice('__Host-team-csrf='.length));
    }],
    afterResponse: [({ request, response }) => {
      if (response.status === 401 && !new URL(request.url).pathname.startsWith('/api/v1/auth/')) {
        window.dispatchEvent(new Event('session-expired'));
      }
    }],
  },
});
export function status(error: unknown, code: number): boolean {
  return error instanceof HTTPError && error.response.status === code;
}
export function errorText(error: unknown): string {
  if (status(error, 401)) return '登录信息无效或会话已过期';
  if (status(error, 403)) return '操作未获授权，或令牌已失效';
  if (status(error, 404)) return '该记录已不可用';
  if (status(error, 409)) return '登录名已存在';
  if (status(error, 413)) return '文件超过 20 MiB';
  if (status(error, 415)) return '请选择 PNG、JPEG 或 PDF 文件';
  if (status(error, 507)) return '数据卷空间不足，请联系超管。';
  if (status(error, 422)) return '请检查输入格式';
  return '请求失败，请检查连接后重试';
}
