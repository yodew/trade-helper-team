import { useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select, Space, Table } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText } from './api';

const summary = z.object({
  id: z.uuid(), sender: z.string(), sender_name: z.string(), subject: z.string(), received_at: z.string(),
});
const detail = summary.extend({
  body: z.string(), customers: z.array(z.uuid()),
  attachments: z.array(z.object({ id: z.uuid(), name: z.string(), size_bytes: z.number() })),
});
const syncState = z.object({ last_success: z.string().nullable(), reason: z.string().nullable() }).nullable();
const receivedTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' });
type MessageRow = z.infer<typeof summary>;
export type Reply = { readonly id: string; readonly subject: string; readonly sender: string; readonly customerId: string };

export function Inbox({ reply, initialMessage }: { readonly reply: (reply: Reply) => void; readonly initialMessage: string | null }) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [opened, setOpened] = useState<string | null>(initialMessage);
  const [adding, setAdding] = useState(false);
  const [linking, setLinking] = useState(false);
  const [customerSearch, setCustomerSearch] = useState('');
  const [selectedCustomer, setSelectedCustomer] = useState<string>();
  const cache = useQueryClient();
  const latest = useQuery({ queryKey: ['inbox', 'status'], refetchInterval: 30_000, queryFn: async () =>
    syncState.parse(await api.get('/api/v1/mail/inbox/status').json()) });
  const messages = useQuery({ queryKey: ['inbox', page, search], refetchInterval: 30_000, queryFn: async () =>
    z.array(summary).parse(await api.get('/api/v1/mail/inbox', { searchParams: { search, offset: page * 25 } }).json()) });
  const current = useQuery({ queryKey: ['inbox', opened], enabled: opened !== null, queryFn: async () => opened ?
    detail.parse(await api.get(`/api/v1/mail/inbox/${opened}`).json()) : null });
  const message = current.data;
  const customerOptions = useQuery({
    queryKey: ['customers','inbox-link',customerSearch], enabled: linking && !!opened,
    queryFn: async () => z.array(z.object({id:z.uuid(),company:z.string(),market:z.string()})).parse(
      await api.get('/api/v1/customers',{searchParams:{search:customerSearch,limit:25}}).json()),
  });
  const linkCustomer = useMutation({
    mutationFn: (customer_id: string) => api.put(`/api/v1/mail/inbox/${opened}/customer`,{json:{customer_id}}),
    onSuccess: async () => {
      setLinking(false);
      await cache.invalidateQueries({queryKey:['customers']});
      await current.refetch();
    },
  });
  const createCustomer = useMutation({
    mutationFn: (fields: { readonly company: string; readonly market: string }) =>
      api.post(`/api/v1/mail/inbox/${opened}/customer`, { json: fields }),
    onSuccess: async () => {
      setAdding(false);
      await cache.invalidateQueries({ queryKey: ['customers'] });
      await current.refetch();
    },
  });
  return <>
    <div className="resource-toolbar">
      <Input.Search className="filters" aria-label="搜索收件箱" placeholder="按发件人或主题搜索"
        maxLength={200} allowClear onSearch={(value) => { setSearch(value.trim()); setPage(0); }} />
      <Button onClick={() => { void messages.refetch(); void latest.refetch(); }}>刷新列表</Button>
    </div>
    {latest.data?.reason && <Alert type="warning" message={latest.data.reason === 'message_exceeds_limit' ?
      '同步时跳过了一封超出大小限制的邮件。' : '暂时无法同步，请检查邮箱配置。'} />}
    {latest.data?.last_success && <p>上次同步 {new Date(latest.data.last_success).toLocaleString('zh-CN')}</p>}
    {(messages.isError || latest.isError) && <Alert type="error" message={errorText(messages.error ?? latest.error)} />}
    <Table<MessageRow> className="inbox-table" rowKey="id" tableLayout="fixed" size="small"
      pagination={false} loading={messages.isPending} dataSource={messages.data ?? []}
      locale={{ emptyText: '暂无来信' }} columns={[
        { title: '主题', render: (_, row) => {
          const subject = row.subject || '无主题';
          const sender = row.sender_name || row.sender;
          return <>
            <Button type="link" className="inbox-subject" title={subject}
              onClick={() => { setOpened(row.id); setAdding(false); setLinking(false); createCustomer.reset(); }}>
              <span className="inbox-ellipsis">{subject}</span>
            </Button>
            <div className="inbox-row-meta">
              <span className="inbox-ellipsis" title={sender}>{sender}</span>
              <time dateTime={row.received_at}>{receivedTime.format(new Date(row.received_at))}</time>
            </div>
          </>;
        } },
        { title: '发件人', responsive: ['md'], width: '24%', render: (_, row) => {
          const sender = row.sender_name || row.sender;
          return <span className="inbox-ellipsis" title={sender}>{sender}</span>;
        } },
        { title: '时间', responsive: ['md'], width: 168, render: (_, row) =>
          <time className="inbox-time" dateTime={row.received_at}>{receivedTime.format(new Date(row.received_at))}</time> },
      ]} />
    <div className="pager"><Button disabled={!page} onClick={() => setPage(page - 1)}>上一页</Button>
      <Button disabled={(messages.data?.length ?? 0) < 25} onClick={() => setPage(page + 1)}>下一页</Button></div>
    <Modal className="inbox-detail workspace-detail" title={message?.subject || '来信'} open={opened !== null}
      onCancel={() => setOpened(null)} footer={null} width={700}>
      {current.isPending && <p>正在读取邮件…</p>}
      {current.isError && <Alert type="error" message={errorText(current.error)} />}
      {message && <>
        <p>{message.sender_name} &lt;{message.sender}&gt;</p><p className="mail-body">{message.body}</p>
        {message.attachments.length > 0 && <ul>{message.attachments.map((item) => <li key={item.id}>
          <a href={`/api/v1/mail/inbox/${message.id}/attachments/${item.id}`} download>{item.name}</a>
        </li>)}</ul>}
        {message.customers.length === 1 ? <Button type="primary" onClick={() => {
          const customerId = message.customers[0];
          if (customerId) reply({ id: message.id, subject: message.subject, sender: message.sender, customerId });
        }}>回复</Button> : message.customers.length ? <p>有多位客户匹配，请先核对发件地址。</p> : <>
          <p>发件地址还未匹配到本人客户。</p>
          {!adding && !linking && <Space wrap>
            <Button onClick={() => {
              linkCustomer.reset(); setSelectedCustomer(undefined); setCustomerSearch(''); setLinking(true);
            }}>关联已有客户</Button>
            <Button onClick={() => setAdding(true)}>从此邮件新建客户</Button>
          </Space>}
          {linking && <>
            {linkCustomer.isError && <Alert type="error" message={errorText(linkCustomer.error)} />}
            <Space wrap><Select<string> aria-label="搜索已有客户" placeholder="搜索本人客户" virtual={false}
              showSearch={{filterOption:false,onSearch:value => setCustomerSearch(value.slice(0,200))}}
              options={(customerOptions.data ?? []).map(row => ({value:row.id,label:`${row.company} · ${row.market}`}))}
              loading={customerOptions.isFetching} onChange={setSelectedCustomer} />
              <Button type="primary" loading={linkCustomer.isPending} disabled={!selectedCustomer}
                onClick={() => {if (selectedCustomer) linkCustomer.mutate(selectedCustomer);}}>添加为联系人</Button>
              <Button onClick={() => setLinking(false)}>取消</Button></Space>
          </>}
          {adding && <Form layout="vertical" onFinish={(fields: { company: string; market: string }) => createCustomer.mutate(fields)}>
            {createCustomer.isError && <Alert type="error" message={errorText(createCustomer.error)} />}
            <Form.Item name="company" label="公司" rules={[{ required: true, whitespace: true, max: 200 }]}><Input /></Form.Item>
            <Form.Item name="market" label="市场" rules={[{ required: true, whitespace: true, max: 80 }]}><Input /></Form.Item>
            <Space><Button type="primary" htmlType="submit" loading={createCustomer.isPending}>创建客户</Button>
              <Button onClick={() => setAdding(false)}>取消</Button></Space>
          </Form>}
        </>}
      </>}
    </Modal>
  </>;
}
