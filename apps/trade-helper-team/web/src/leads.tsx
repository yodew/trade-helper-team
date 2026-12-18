import { useState } from 'react';
import { Alert, Button, Form, Input, InputNumber, Modal, Space, Table, Tag } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText, status } from './api';
import { LeadPager, LeadResults } from './lead-results';

export const jobSchema = z.object({
  id: z.uuid(), kind: z.enum(['mail', 'leads', 'connection_check']),
  status: z.enum(['queued', 'running', 'succeeded', 'failed', 'cancelled']),
  reason: z.string().nullable(), created_at: z.string(), can_retry: z.boolean().default(false),
  attachment_note: z.string().nullish(), actual_model: z.string().nullish(), requested_effort: z.string().nullish(),
});
const criteriaSchema = z.object({
  product: z.string(), market: z.string(), customer_type: z.string(),
  freshness_months: z.number(), limit: z.number(),
});
const researchSchema = jobSchema.extend({ criteria: criteriaSchema.nullable() });
const researchPage = z.object({ items: z.array(researchSchema), has_more: z.boolean() });
const progressSchema = jobSchema.extend({
  events: z.array(z.object({
    kind: z.enum(['connecting', 'started', 'search_started', 'search_completed', 'validating']),
    at: z.string(), detail: z.string().nullable(),
  })),
});
type Job = z.infer<typeof jobSchema>;
type Research = z.infer<typeof researchSchema>;
type Criteria = z.infer<typeof criteriaSchema>;

export const jobStatus = { queued: '等待执行', running: '执行中', succeeded: '已完成', failed: '失败', cancelled: '已取消' } as const;
const progressLabels = {
  connecting: '正在连接助手', started: '助手开始研究', search_started: '正在检索公开来源',
  search_completed: '公开来源检索完成', validating: '正在校验并保存候选公司',
} as const;
const failureLabels: Readonly<Record<string, string>> = {
  search_unavailable: '助手已回复，但没有完成公开检索。请检查 Codex 的搜索权限和运行组件，再重新提交。',
  timeout: '研究超时，未保存候选。可减少候选数量或缩小市场范围后重试。',
  worker_interrupted: '助手进程中断。',
  assistant_unavailable_or_invalid: '助手连接失败或返回格式有误。',
};
const timeFormat = new Intl.DateTimeFormat('zh-CN', { timeStyle: 'medium', hour12: false });
const onQueue = (job: Job) => job.status === 'queued' || job.status === 'running';
const defaultCriteria = { freshness_months: 12, limit: 10 };

export function Leads() {
  const cache = useQueryClient();
  const [form] = Form.useForm<Criteria>();
  const [page, setPage] = useState(0);
  const [creating, setCreating] = useState(false);
  const [demand, setDemand] = useState<Criteria | null>(null);
  const [opened, setOpened] = useState<Job | null>(null);
  const pageSize = 10;
  const jobs = useQuery<z.infer<typeof researchPage>>({
    queryKey: ['lead-jobs', page],
    refetchInterval: ({ state }) => state.data?.items.some(onQueue) ? 2000 : false,
    queryFn: async ({ signal }) => researchPage.parse(await api.get('/api/v1/assistant/leads', {
      signal, searchParams: { limit: pageSize, offset: page * pageSize },
    }).json()),
  });
  const progress = useQuery<z.infer<typeof progressSchema>>({
    queryKey: ['lead-progress', opened?.id], enabled: opened !== null,
    refetchInterval: ({ state }) => {
      if (status(state.error, 403) || status(state.error, 404)) return false;
      return state.data && onQueue(state.data) ? 2000 : false;
    },
    queryFn: async ({ signal }) => progressSchema.parse(
      await api.get(`/api/v1/assistant/leads/${opened?.id}/progress`, { signal }).json(),
    ),
  });
  const active = progress.data ?? jobs.data?.items.find((job) => job.id === opened?.id) ?? opened;
  const jobRows = (jobs.data?.items ?? []).map((job) =>
    progress.data?.id === job.id ? { ...job, ...progress.data } : job,
  );

  const refreshJobs = () => cache.invalidateQueries({ queryKey: ['lead-jobs'] });
  const openQueued = async (job: Job) => {
    cache.setQueryData(['lead-progress', job.id], { ...job, events: [] });
    setOpened(job);
    await refreshJobs();
  };
  const create = useMutation({
    mutationFn: async (criteria: Criteria) => jobSchema.parse(await api.post('/api/v1/assistant/leads', { json: criteria }).json()),
    onSuccess: async (job) => { setCreating(false); setPage(0); await openQueued(job); },
  });
  const retry = useMutation({
    mutationFn: async (id: string) => jobSchema.parse(await api.post(`/api/v1/assistant/leads/${id}/retry`).json()),
    onSuccess: openQueued,
    onError: refreshJobs,
  });
  const cancel = useMutation({
    mutationFn: (id: string) => api.post(`/api/v1/assistant/jobs/${id}/cancel`),
    onSuccess: (_, id) => Promise.all([
      refreshJobs(),
      cache.invalidateQueries({ queryKey: ['lead-progress', id] }),
    ]),
  });
  function openCreate() {
    create.reset();
    form.resetFields();
    setCreating(true);
  }

  return <>
    <div className="page-heading">
      <h1>潜客研究</h1>
      <Button type="primary" onClick={openCreate}>新建研究任务</Button>
    </div>
    {jobs.isError && <Alert type="error" message="无法读取研究任务"
      action={<Button onClick={() => void jobs.refetch()}>重试</Button>} />}
    {(retry.error || cancel.error) && <Alert type="error" message={errorText(retry.error ?? cancel.error)} />}
    <Table<Research> rowKey="id" loading={jobs.isPending} dataSource={jobRows}
      pagination={false} scroll={{ x: 600 }} locale={{ emptyText: jobs.isError ? '研究任务无法加载' : '暂无研究任务' }}
      columns={[
        { title: '时间', width: 132, render: (_, job) => <time dateTime={job.created_at}>
          {new Date(job.created_at).toLocaleString('zh-CN')}</time> },
        { title: '需求', render: (_, job) => job.criteria ? <Button type="link" className="lead-text-button"
          onClick={() => setDemand(job.criteria)}>{[job.criteria.product, job.criteria.market, job.criteria.customer_type].join(' · ')}</Button>
          : <span className="muted-text">历史需求未保存</span> },
        { title: '状态', width: 90, render: (_, job) => <Tag>{jobStatus[job.status]}</Tag> },
        { title: '操作', width: 180, render: (_, job) => <Space wrap>
          <Button type="link" onClick={() => setOpened(job)}>详情</Button>
          {onQueue(job) && <Button loading={cancel.isPending && cancel.variables === job.id}
            disabled={cancel.isPending} onClick={() => cancel.mutate(job.id)}>取消任务</Button>}
          {job.status === 'failed' && (job.can_retry ? <Button loading={retry.isPending && retry.variables === job.id}
            disabled={retry.isPending} onClick={() => retry.mutate(job.id)}>重新提交</Button>
            : <Button onClick={openCreate}>填写条件重试</Button>)}
        </Space> },
      ]} />
    <LeadPager page={page} hasMore={jobs.data?.has_more ?? false} change={setPage} />

    <Modal title="研究需求" open={demand !== null} onCancel={() => setDemand(null)} footer={null}>
      {demand && <dl className="lead-criteria">
        <dt>产品</dt><dd>{demand.product}</dd>
        <dt>市场</dt><dd>{demand.market}</dd>
        <dt>客户类型</dt><dd>{demand.customer_type}</dd>
        <dt>证据时效</dt><dd>最近 {demand.freshness_months} 个月</dd>
        <dt>候选数量</dt><dd>{demand.limit}</dd>
      </dl>}
    </Modal>
    <Modal title="新建研究任务" open={creating} forceRender confirmLoading={create.isPending}
      onCancel={() => { if (!create.isPending) setCreating(false); }} onOk={() => form.submit()} okText="让助手搜索">
      {create.isError && <Alert type="error" message={errorText(create.error)} />}
      <Form form={form} layout="vertical" initialValues={defaultCriteria} onFinish={(criteria: Criteria) => create.mutate(criteria)}>
        <Form.Item label="产品" name="product" rules={[{ required: true, whitespace: true, max: 220 }]}><Input /></Form.Item>
        <Form.Item label="市场" name="market" rules={[{ required: true, whitespace: true, max: 220 }]}><Input /></Form.Item>
        <Form.Item label="客户类型" name="customer_type" rules={[{ required: true, whitespace: true, max: 220 }]}><Input /></Form.Item>
        <Space wrap>
          <Form.Item label="近几个月的证据" name="freshness_months" rules={[{ required: true }]}><InputNumber min={1} max={36} precision={0} /></Form.Item>
          <Form.Item label="候选数量" name="limit" rules={[{ required: true }]}><InputNumber min={1} max={20} precision={0} /></Form.Item>
        </Space>
        <button type="submit" hidden />
      </Form>
    </Modal>
    <Modal title={active?.status === 'succeeded' ? '候选公司' : '任务执行详情'} open={opened !== null}
      onCancel={() => setOpened(null)} footer={null} width={active?.status === 'succeeded' ? 900 : 600}>
      {active?.status === 'succeeded' ? <LeadResults id={active.id} key={active.id} /> : <section className="lead-progress">
        {active && <div role="status"><Tag>{jobStatus[active.status]}</Tag></div>}
        {progress.isError && <Alert type="error" message="无法更新执行详情"
          action={<Button onClick={() => void progress.refetch()}>重试</Button>} />}
        {active?.status === 'failed' && <Alert type="error"
          message={(active.reason && failureLabels[active.reason]) || '研究任务未完成。'} />}
        <div className="lead-progress-log" role="log" aria-label="研究进度"
          tabIndex={(progress.data?.events.length ?? 0) > 5 ? 0 : undefined}>
          {progress.data?.events.length ? <ol className="lead-timeline">
            {[...progress.data.events].reverse().map((event) => <li key={`${event.at}:${event.kind}`}>
              <time dateTime={event.at}>{timeFormat.format(new Date(event.at))}</time>
              <div><strong>{progressLabels[event.kind]}</strong>{event.detail && <div>{event.detail}</div>}</div>
            </li>)}
          </ol> : !progress.isError && <p>
            {active?.status === 'queued' ? '等待助手领取任务。' : active?.status === 'running'
              ? '等待助手上报执行步骤。' : progress.isPending ? '正在读取执行详情。' : '该任务没有记录执行步骤。'}
          </p>}
        </div>
      </section>}
    </Modal>
  </>;
}
