import { Alert, Descriptions, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText } from './api';
import { CodexGuide } from './codex-guide';

const settingsSchema = z.object({
  endpoint: z.string().nullable(),
  model: z.string().nullable(),
});

export function AiConnection() {
  const settings = useQuery({
    queryKey: ['ai-connection'],
    queryFn: async () => settingsSchema.parse(await api.get('/api/v1/assistant/connection').json()),
  });
  const data = settings.data;
  return <>
    <div className="page-heading"><h1>AI 连接</h1></div>
    {settings.isPending && <p>正在读取 AI 连接配置…</p>}
    {settings.isError && <Alert type="error" showIcon message={errorText(settings.error)} />}
    {data && <>
      <section className="mail-panel ai-provider" aria-labelledby="ai-provider-title">
        <Typography.Title id="ai-provider-title" level={2}>连接配置</Typography.Title>
        <Descriptions column={1} items={[
          { key: 'provider', label: '连接方式', children: 'Codex App Server' },
          { key: 'model', label: '模型', children: data.model ?? 'App Server 默认模型' },
          {
          key: 'address', label: '连接地址',
          children: data.endpoint ? <code>{data.endpoint}</code> : '未配置，在部署环境设置 TRADE_HELPER_CODEX_URL。',
        }]} />
      </section>
      <CodexGuide />
    </>}
  </>;
}
