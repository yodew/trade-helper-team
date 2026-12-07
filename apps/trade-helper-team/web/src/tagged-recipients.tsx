import { useState } from 'react';
import { Alert, Button, Checkbox, Modal, Select } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText } from './api';

const recipient = z.object({ customer_id: z.uuid(), email: z.string() });
const result = z.object({ customers: z.number(), missing: z.number(), available: z.number(), duplicates: z.number(),
  items: z.array(recipient.extend({ company: z.string(), name: z.string() })) });
type Recipient = z.infer<typeof recipient>;
const address = (r: Recipient) => r.email.toLowerCase();

export function TaggedRecipients({ existing, apply, close }: {
  existing: Recipient[]; apply: (values: Recipient[]) => void; close: () => void;
}) {
  const [tag, setTag] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState(() => new Map(existing.map(r => [address(r), r])));
  const labels = useQuery({queryKey: ['customers', 'tag-options', search], queryFn: async () =>
    z.array(z.string()).parse(await api.get('/api/v1/customers/tags', {searchParams: {search}}).json())});
  const matches = useQuery({queryKey: ['mail-recipients','tag',tag,page], enabled: !!tag,
    queryFn: async () => result.parse(await api.get('/api/v1/mail/tagged-recipients', {searchParams: {tag, offset: page * 25}}).json())});
  const rows = matches.data?.items ?? [];
  function toggle(items: Recipient[], checked: boolean) {
    setSelected(previous => {
      const next = new Map(previous);
      for (const r of items) {
        if (!checked) next.delete(address(r));
        else if (!next.has(address(r))) next.set(address(r), {customer_id:r.customer_id,email:r.email});
      }
      return next.size > 100 ? previous : next;
    });
  }
  const newCount = rows.filter(row => !selected.has(address(row))).length;
  return <Modal open title="按标签选择收件人" onCancel={close} okText="应用到草稿" onOk={() => apply([...selected.values()])}>
    <Select aria-label="选择客户标签" placeholder="搜索客户标签" virtual={false} showSearch={{filterOption:false,onSearch:value => setSearch([...value].slice(0,40).join(''))}}
      options={labels.data?.map(label => ({value:label,label})) ?? []} onChange={value => {setTag(value); setPage(0);}} />
    {(labels.isError || matches.isError) && <Alert type="error" message={errorText(labels.error ?? matches.error)} />}
    {matches.isFetching && <p role="status">正在查询联系人…</p>}
    {matches.data && <><p>匹配 {matches.data.customers} 家客户，可用邮箱 {matches.data.available} 个，重复邮箱 {matches.data.duplicates} 条，无邮箱客户 {matches.data.missing} 家。</p>
      <Checkbox checked={!!rows.length && !newCount} disabled={!rows.length || selected.size + newCount > 100}
        onChange={e => toggle(rows,e.target.checked)}>选择本页</Checkbox>
      <ul className="mail-tagged-recipients">{rows.map(r => <li key={address(r)}><Checkbox checked={selected.has(address(r))}
        disabled={!selected.has(address(r)) && selected.size >= 100} onChange={e => toggle([r],e.target.checked)}>
        {r.company} · {r.name} &lt;{r.email}&gt;</Checkbox></li>)}</ul>
      <nav className="pager"><Button disabled={!page} onClick={() => setPage(page-1)}>上一页</Button>第 {page+1} 页
        <Button disabled={(page+1)*25 >= matches.data.available} onClick={() => setPage(page+1)}>下一页</Button></nav></>}
    <p role="status">已选 {selected.size} / 100 个收件邮箱</p>
  </Modal>;
}
