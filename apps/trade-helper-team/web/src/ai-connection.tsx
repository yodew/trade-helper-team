import { useState } from 'react';
import { Alert, Button, Descriptions, Select, Space, Typography } from 'antd';
import { useMutation, useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText, status } from './api';
import { CodexGuide } from './codex-guide';
import { effortLabel } from './reasoning-effort';

const modelSchema = z.object({
  id: z.string(), label: z.string(), images: z.boolean().nullable(),
  efforts: z.array(z.string()).default([]), default_effort: z.string().nullish(),
});
const settingsSchema = z.object({
  endpoint: z.string().nullable(),
  model: z.string().nullable(),
  override: z.string().nullable(),
  effort: z.string().nullish(),
  deployment_model: z.string().nullable(),
  catalog: z.object({
    default: z.string().nullable(),
    configured_effort: z.string().nullish(),
    models: z.array(modelSchema),
  }).nullable(),
});
type Choice = { model: string; effort: string };

export function AiConnection() {
  const [choice, setChoice] = useState<Choice>();
  const settings = useQuery({
    queryKey: ['ai-connection'],
    queryFn: async ({signal}) => settingsSchema.parse(
      await api.get('/api/v1/assistant/connection', {signal, cache:'no-store'}).json()),
    refetchOnMount: 'always',
    refetchOnWindowFocus: true,
    staleTime: 60_000,
  });
  const save = useMutation({
    mutationFn: ({model, effort}: Choice) => api.put('/api/v1/assistant/connection/model',
      {json:{model: model || null, effort: effort || null}}),
    onSuccess: async () => { await settings.refetch(); setChoice(undefined); },
  });
  const data = settings.data;
  const catalog = data?.catalog;
  const models = catalog?.models ?? [];
  const saved = {model: data?.override ?? '', effort: data?.effort ?? ''};
  const selected = choice ?? saved;
  const changed = selected.model !== saved.model || selected.effort !== saved.effort;
  const source = data?.override ? '团队指定' : data?.deployment_model ? '部署默认模型' : 'App Server 默认模型';
  const fallback = data?.deployment_model ?? catalog?.default;
  const selectedModel = models.find(item => item.id === (selected.model || fallback));
  const currentModel = models.find(item => item.id === data?.model);
  const levels = selectedModel?.efforts ?? [];
  const unknownModel = !!selected.model && !selectedModel;
  const unknownEffort = !!selected.effort && !levels.includes(selected.effort);
  const busy = save.isPending || settings.isFetching;
  const defaultEffort = (item: z.infer<typeof modelSchema> | undefined) => {
    const configured = catalog?.configured_effort;
    return configured ? (item?.efforts.includes(configured) ? configured : null) : item?.default_effort;
  };
  const suggested = defaultEffort(selectedModel);
  const current = saved.effort || defaultEffort(currentModel);
  const effortSource = saved.effort ? '团队指定' : catalog?.configured_effort ? 'App Server 配置' : '模型默认';
  return <>
    <div className="page-heading"><h1>AI 连接</h1>
      <Button loading={settings.isFetching} disabled={save.isPending} onClick={() => {
        save.reset(); void settings.refetch();
      }}>刷新模型</Button>
    </div>
    {settings.isPending && <p>正在读取 AI 连接配置…</p>}
    {settings.isError && <Alert type="error" showIcon message={errorText(settings.error)} />}
    {data && <>
      <section className="mail-panel ai-provider" aria-labelledby="ai-provider-title">
        <Typography.Title id="ai-provider-title" level={2}>连接配置</Typography.Title>
        <Descriptions column={1} items={[
          { key: 'provider', label: '连接方式', children: 'Codex App Server' },
          { key: 'address', label: '连接地址', children: data.endpoint ? <code>{data.endpoint}</code> : '未配置，请联系部署人员。' },
          { key: 'model', label: '当前模型', children: <Space wrap>
            <strong>{data.model ?? '暂时无法确认'}</strong><span className="muted-text">{source}</span>
          </Space> },
          { key: 'effort', label: '推理强度', children: <Space wrap>
            <strong>{current ? effortLabel(current) : '跟随默认'}</strong>
            {current && <span className="muted-text">{effortSource}</span>}
          </Space> },
        ]} />
        {catalog && !settings.isError && <p role="status" className="muted-text">
          {models.length} 个可用模型 · 最近读取于 {new Date(settings.dataUpdatedAt).toLocaleTimeString('zh-CN')}
        </p>}
        {!catalog && <Alert type="warning" showIcon message="无法读取可用模型和推理强度。请确认连接地址、令牌和服务状态后刷新。"/>}
        {catalog && data.model && !currentModel &&
          <Alert type="warning" message="当前模型未出现在可用列表中。请选择其他模型或恢复默认。"/>}
        <div className="model-controls">
          <div>
            <label className="model-label" htmlFor="team-model">团队模型</label>
            <Select id="team-model" value={selected.model} disabled={busy}
              onChange={model => { setChoice({model, effort:''}); save.reset(); }}
              options={[
                { value:'', label: fallback ? '跟随默认设置 · ' + fallback : '跟随默认设置' },
                ...(unknownModel ? [{ value:selected.model, label:selected.model, disabled:true }] : []),
                ...models.map(item => ({value:item.id, label:item.label + (item.images === false ? ' · 仅文本' : '')})),
              ]} />
          </div>
          <div>
            <label className="model-label" htmlFor="team-effort">推理强度</label>
            <Select id="team-effort" value={selected.effort} disabled={busy || (!levels.length && !selected.effort)}
              onChange={effort => { setChoice({...selected, effort}); save.reset(); }}
              options={[
                { value:'', label: suggested ? '跟随默认 · ' + effortLabel(suggested) : '跟随默认' },
                ...(unknownEffort ? [{value:selected.effort, label:effortLabel(selected.effort), disabled:true}] : []),
                ...levels.map(value => ({value, label:effortLabel(value)})),
              ]} />
          </div>
          <Button type="primary" loading={save.isPending}
            disabled={busy || unknownModel || unknownEffort || !changed}
            onClick={() => save.mutate(selected)}>保存设置</Button>
        </div>
        <p className="muted-text">切换模型时，推理强度会回到默认档。保存后仅影响新提交的邮件生成、潜客研究和连接测试。</p>
        {catalog && unknownEffort && <Alert type="warning" message="此模型不再提供所选档位，请重新选择推理强度或跟随默认。"/>}
        {selectedModel && !levels.length && !unknownEffort && <Alert type="info" message="此模型未提供可选档位，将跟随默认设置。"/>}
        {selectedModel?.images === false && <Alert type="warning" message="此模型不支持图片输入，可能无法识别图片和 PDF 附件。"/>}
        {save.isSuccess && !settings.isError && <Alert type="success" message="团队设置已保存。可在下方测试连接。"/>}
        {save.isError && <Alert type="error" message={status(save.error,422) ? '模型或推理强度已不可用，请刷新模型列表。' :
          status(save.error,503) ? '无法核实模型和档位，原设置已保留。' : errorText(save.error)}/>}
      </section>
      <CodexGuide endpoint={data.endpoint} />
    </>}
  </>;
}
