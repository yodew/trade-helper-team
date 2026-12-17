import { useState } from 'react';
import { Alert, Button, Descriptions, Select, Space, Typography } from 'antd';
import { useMutation, useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText, status } from './api';
import { CodexGuide } from './codex-guide';

const settingsSchema = z.object({
  endpoint: z.string().nullable(),
  model: z.string().nullable(),
  override: z.string().nullable(),
  deployment_model: z.string().nullable(),
  catalog: z.object({
    default: z.string().nullable(),
    models: z.array(z.object({id: z.string(), label: z.string(), images: z.boolean().nullable()})),
  }).nullable(),
});

export function AiConnection() {
  const [choice, setChoice] = useState<string>();
  const settings = useQuery({
    queryKey: ['ai-connection'],
    queryFn: async () => settingsSchema.parse(await api.get('/api/v1/assistant/connection').json()),
    refetchOnWindowFocus: false,
  });
  const save = useMutation({
    mutationFn: (model: string) => api.put('/api/v1/assistant/connection/model', {json:{model: model || null}}),
    onSuccess: async () => { await settings.refetch(); setChoice(undefined); },
  });
  const data = settings.data;
  const options = data?.catalog?.models ?? [];
  const selected = choice ?? data?.override ?? '';
  const selectedModel = options.find(item => item.id === selected);
  const source = data?.override ? '团队指定' : data?.deployment_model ? '部署默认模型' : 'App Server 默认模型';
  const fallback = data?.deployment_model ?? data?.catalog?.default;
  const unknown = selected && !selectedModel;
  return <>
    <div className="page-heading"><h1>AI 连接</h1>
      <Button loading={settings.isFetching} disabled={save.isPending} onClick={() => {
        save.reset(); setChoice(undefined); void settings.refetch();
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
        ]} />
        {!data.catalog && <Alert type="warning" showIcon message="无法读取可用模型。请确认连接地址、令牌和服务状态后刷新。"/>}
        {data.catalog && data.override && !options.some(item => item.id === data.override) &&
          <Alert type="warning" message="已指定的模型未出现在当前列表中。请选择其他模型或恢复默认。"/>}
        <label className="model-label" htmlFor="team-model">团队模型</label>
        <div className="model-controls">
          <Select id="team-model" value={selected} disabled={save.isPending || settings.isFetching}
            onChange={value => { setChoice(value); save.reset(); }}
            options={[
              { value:'', label: fallback ? '跟随默认设置 · ' + fallback : '跟随默认设置' },
              ...(unknown ? [{ value:selected, label:selected, disabled:true }] : []),
              ...options.map(item => ({value:item.id, label:item.label + (item.images === false ? ' · 仅文本' : '')})),
            ]} />
          <Button type="primary" loading={save.isPending}
            disabled={settings.isFetching || !!unknown || selected === (data.override ?? '')}
            onClick={() => save.mutate(selected)}>保存模型</Button>
        </div>
        <p className="muted-text">保存后，团队新提交的邮件生成、潜客研究和连接测试使用此设置。已排队和执行中的任务保持原选择。</p>
        {selectedModel?.images === false && <Alert type="warning" message="此模型不支持图片输入，可能无法识别图片和 PDF 附件。"/>}
        {save.isSuccess && <Alert type="success" message="团队模型已保存。可在下方测试连接，核对实际使用的模型。"/>}
        {save.isError && <Alert type="error" message={status(save.error,422) ? '该模型已不可用，请刷新模型列表。' :
          status(save.error,503) ? '无法核实模型，原设置已保留。' : errorText(save.error)}/>}
      </section>
      <CodexGuide endpoint={data.endpoint} />
    </>}
  </>;
}
