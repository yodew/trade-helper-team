import { useState } from 'react';
import { Alert, Button, Form, InputNumber, Space } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText } from './api';

const limits = z.object({send_interval_seconds: z.number(), daily_send_limit: z.number().nullable()});
const probe = z.object({ok: z.boolean(), stage: z.enum(['credentials','connection','tls','authentication','inbox','ready'])});
const steps = {credentials:'读取邮箱授权信息',connection:'连接邮箱服务器',tls:'建立 TLS 连接',
  authentication:'邮箱鉴权',inbox:'打开收件箱',ready:'连接正常'} as const;
type Limits = z.infer<typeof limits>;
type Protocol = 'smtp' | 'imap';

export function MailboxControls() {
  const cache = useQueryClient();
  const [checks, setChecks] = useState<Partial<Record<Protocol,z.infer<typeof probe>>>>({});
  const config = useQuery({queryKey:['delivery-limits'],queryFn:async () =>
    limits.parse(await api.get('/api/v1/mail/mailbox/limits').json())});
  const check = useMutation({
    mutationFn: async (protocol: Protocol) => probe.parse(await api.post(`/api/v1/mail/mailbox/check/${protocol}`, {timeout:30_000}).json()),
    onSuccess: (result, protocol) => setChecks(previous => ({...previous,[protocol]:result})),
  });
  const save = useMutation({
    mutationFn: async (fields: Limits) => limits.parse(await api.put('/api/v1/mail/mailbox/limits',{
      json:{send_interval_seconds:fields.send_interval_seconds ?? 0,daily_send_limit:fields.daily_send_limit ?? null},
    }).json()),
    onSuccess: result => cache.setQueryData(['delivery-limits'],result),
  });
  return <>
    <h2>连接测试</h2>
    <p>测试已保存的邮箱配置。发件测试只验证鉴权，收件测试以只读方式打开收件箱。</p>
    {check.isError && <Alert type="error" message={errorText(check.error)} />}
    <Space wrap align="start">{(['smtp','imap'] as const).map(protocol => {
      const result = checks[protocol];
      const title = protocol === 'smtp' ? '发件' : '收件';
      return <div key={protocol}><Button disabled={check.isPending} loading={check.isPending && check.variables===protocol}
        onClick={() => {setChecks(previous => ({...previous,[protocol]:undefined}));check.mutate(protocol);}}>测试{title}</Button>
        {result && <p role="status">{result.ok ? `${title}连接正常` : `${title}失败 · ${steps[result.stage]}`}</p>}</div>;
    })}</Space>
    <h2>发信频率</h2>
    {config.isError && <Alert type="error" message={errorText(config.error)} />}
    {save.isError && <Alert type="error" message={errorText(save.error)} />}
    {save.isSuccess && <Alert type="success" message="发信频率已保存" />}
    {config.data && <Form<Limits> layout="vertical" initialValues={config.data} onFinish={fields => save.mutate(fields)}>
      <Form.Item label="每封间隔（秒）" name="send_interval_seconds" extra="设为 0 使用原有发送频率。">
        <InputNumber min={0} max={3600} precision={0} />
      </Form.Item>
      <Form.Item label="每日最多投递尝试" name="daily_send_limit" extra="留空表示不限。每天北京时间零点重新计数。">
        <InputNumber min={1} max={10000} precision={0} />
      </Form.Item>
      <Button htmlType="submit" loading={save.isPending}>保存发信频率</Button>
    </Form>}
  </>;
}
