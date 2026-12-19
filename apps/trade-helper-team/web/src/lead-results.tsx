import { useState } from 'react';
import { Alert, Button, Modal, Popconfirm, Table, Tag } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { z } from 'zod';
import { api, errorText } from './api';

const candidateSchema = z.object({
  id: z.uuid(), similar_companies: z.array(z.string()), status: z.enum(['unreviewed', 'recorded', 'exists', 'failed']),
  details: z.object({
    company: z.string(), market: z.string(), relevance: z.string(), contact: z.string(), email: z.string(),
    verified: z.boolean(), evidence: z.array(z.object({
      url: z.url({ protocol: /^https?$/ }), explanation: z.string(), checked_at: z.string(),
    })),
  }),
});
const candidatePage = z.object({ items: z.array(candidateSchema), has_more: z.boolean() });
const candidateStatus = {
  unreviewed: { label: '未审核', color: 'default' },
  recorded: { label: '已录入', color: 'success' },
  exists: { label: '已存在', color: 'warning' },
  failed: { label: '录入失败', color: 'error' },
} as const;
type Candidate = z.infer<typeof candidateSchema>;

export function LeadPager({ page, hasMore, change }: {
  readonly page: number; readonly hasMore: boolean; readonly change: (page: number) => void;
}) {
  if (!page && !hasMore) return null;
  return <nav className="pager lead-pager" aria-label="分页">
    <Button disabled={page === 0} onClick={() => change(page - 1)}>上一页</Button>
    <span aria-current="page">第 {page + 1} 页</span>
    <Button disabled={!hasMore} onClick={() => change(page + 1)}>下一页</Button>
  </nav>;
}

export function LeadResults({ id }: { readonly id: string }) {
  const cache = useQueryClient();
  const [page, setPage] = useState(0);
  const [opened, setOpened] = useState<Candidate | null>(null);
  const [reviewErrorId, setReviewErrorId] = useState<string>();
  const pageSize = 5;
  const key = ['lead-candidates', id, page];
  const candidates = useQuery({
    queryKey: key,
    queryFn: async ({ signal }) => candidatePage.parse(await api.get(`/api/v1/assistant/leads/${id}/candidates`, {
      signal, searchParams: { limit: pageSize, offset: page * pageSize },
    }).json()),
  });
  const review = useMutation({
    mutationFn: async (candidateId: string) => candidateSchema.parse(
      await api.post(`/api/v1/assistant/leads/candidates/${candidateId}/review`).json(),
    ),
    onMutate: () => setReviewErrorId(undefined),
    onError: (_, candidateId) => setReviewErrorId(candidateId),
    onSuccess: async (reviewed) => {
      // A pre-review page request may still be in flight after paging back.
      const pages = { queryKey: ['lead-candidates', id] };
      await cache.cancelQueries(pages);
      cache.setQueriesData<z.infer<typeof candidatePage>>(pages, current => current && ({
        ...current, items: current.items.map(item => item.id === reviewed.id ? reviewed : item),
      }));
      await Promise.all([
        cache.invalidateQueries(pages),
        cache.invalidateQueries({ queryKey: ['customers'] }),
      ]);
    },
  });

  return <>
    {candidates.isError && <Alert type="error" message={errorText(candidates.error)}
      action={<Button onClick={() => void candidates.refetch()}>重试</Button>} />}
    <Table<Candidate> rowKey="id" loading={candidates.isPending} dataSource={candidates.data?.items ?? []}
      pagination={false} scroll={{ x: 752 }} locale={{ emptyText: candidates.isError ? '候选公司无法加载' : '暂无候选公司' }}
      columns={[
        { title: '公司', width: 160, render: (_, row) => <>
          <Button className="lead-text-button" type="link" onClick={() => setOpened(row)}>{row.details.company}</Button>
          {row.similar_companies.length > 0 && <Tag color="warning">疑似重复</Tag>}
        </> },
        { title: '联系方式', width: 190, render: (_, row) => row.details.email || '—' },
        { title: '市场', width: 90, render: (_, row) => row.details.market },
        { title: '核验', width: 90, render: (_, row) => row.details.verified ? '已核验' : '待核验' },
        { title: '状态', width: 92, render: (_, row) => <Tag color={candidateStatus[row.status].color}>
          {candidateStatus[row.status].label}</Tag> },
        { title: '操作', width: 130, render: (_, row) =>
          row.status === 'unreviewed' || row.status === 'failed' ? <>
            <Popconfirm title="已核对疑似重复客户，继续录入？" disabled={row.similar_companies.length === 0}
              onConfirm={() => review.mutate(row.id)}>
              <Button loading={review.isPending && review.variables === row.id} disabled={review.isPending}
                onClick={() => { if (!row.similar_companies.length) review.mutate(row.id); }}>
                {row.status === 'failed' ? '重试录入' : '审核并录入'}</Button>
            </Popconfirm>
            {reviewErrorId === row.id && <p role="alert">{errorText(review.error)}</p>}
          </> : null },
      ]} />
    <LeadPager page={page} hasMore={candidates.data?.has_more ?? false} change={setPage} />
    <Modal title={opened?.details.company} open={opened !== null} onCancel={() => setOpened(null)} footer={null}>
      {opened && <>
        <p className="lead-long-text">{opened.details.relevance}</p>
        <p className="lead-long-text">{[opened.details.contact, opened.details.email].filter(Boolean).join(' · ')}</p>
        {opened.similar_companies.length > 0 && <>
          <h2>疑似重复客户</h2>
          <ul>{opened.similar_companies.map((company,index) => <li key={index}>
            <Link to={`/customers?search=${encodeURIComponent(company)}`}>{company}</Link>
          </li>)}</ul>
        </>}
        <h2>来源证据</h2>
        <ul className="lead-long-text">{opened.details.evidence.map((item, index) => <li key={index}>
          <a href={item.url} target="_blank" rel="noreferrer">{item.explanation}</a> · {item.checked_at}
        </li>)}</ul>
      </>}
    </Modal>
  </>;
}
