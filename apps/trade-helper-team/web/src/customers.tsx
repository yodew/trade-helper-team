import { useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select, Space, Table, Tag } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';
import { accountSchema, api, errorText } from './api';
import { CustomerImport } from './customer-import';

const stages = { new: '新客户', contacted: '已联系', negotiating: '洽谈中', won: '已成交', closed: '已关闭' } as const;
const stageOptions = Object.entries(stages).map(([value, label]) => ({ value, label }));
const manualEventType = z.enum(['phone', 'instant_message', 'meeting', 'manual']);
const eventType = z.enum([...manualEventType.options, 'email_sent', 'email_reply_sent']);
const eventLabels: Readonly<Record<z.infer<typeof eventType>, string>> = {
  phone: '电话', instant_message: '即时通讯', meeting: '会议', manual: '其他跟进',
  email_sent: '发出邮件', email_reply_sent: '邮件回复',
};
const manualEventOptions = manualEventType.options.map((value) => ({ value, label: eventLabels[value] }));
const followUpSummary = z.object({ body: z.string(), created_at: z.string(), event_type: eventType });
const activitySchema = followUpSummary.extend({ id: z.uuid(), customer_id: z.uuid(), company: z.string() });
const schema = z.object({
  id: z.uuid(), owner_id: z.uuid().nullable(), owner_name: z.string().nullable(), company: z.string(), market: z.string(),
  stage: z.enum(['new', 'contacted', 'negotiating', 'won', 'closed']), notes: z.string(),
  version: z.number(), next_follow_up: z.string().nullable(),
  contacts: z.array(z.object({ name: z.string(), email: z.string(), phone: z.string() })),
  tags: z.array(z.string()),
  latest_follow_up: followUpSummary.nullable(),
});
const historySchema = z.array(followUpSummary.extend({ id: z.uuid() }));
const handoffSchema = z.array(z.object({
  id: z.number(), previous_owner: z.string().nullable(), owner: z.string(), actor: z.string(), created_at: z.string(),
}));
type Customer = z.infer<typeof schema>;
type Fields = Pick<Customer, 'company' | 'market' | 'stage' | 'notes' | 'contacts' | 'tags'> & { readonly reminder?: string };
type Editor = { readonly customer: Customer | null };
type OwnershipChange = { readonly ids: readonly string[]; readonly firstAssignment: boolean };
type FollowUpFields = { readonly event_type: z.infer<typeof manualEventType>; readonly body: string; readonly reminder?: string };

function localDate(value: string | null) {
  if (!value) return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

export function Customers({ admin, due = false }: { readonly admin: boolean; readonly due?: boolean }) {
  const [search, setSearch] = useState('');
  const [stage, setStage] = useState('');
  const [market, setMarket] = useState('');
  const [tag, setTag] = useState<string>();
  const [tagSearch, setTagSearch] = useState('');
  const [group, setGroup] = useState('all');
  const [page, setPage] = useState(0);
  const [activityPage, setActivityPage] = useState(0);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [active, setActive] = useState<Customer | null>(null);
  const [historyPage, setHistoryPage] = useState(0);
  const [selection, setSelection] = useState<readonly string[]>([]);
  const [recipient, setRecipient] = useState<string>();
  const [handoffTarget, setHandoffTarget] = useState<OwnershipChange | null>(null);
  const [importing, setImporting] = useState(false);
  const [form] = Form.useForm<Fields>();
  const [followForm] = Form.useForm<FollowUpFields>();
  const cache = useQueryClient();
  const refresh = async () => {
    await Promise.all([
      cache.invalidateQueries({ queryKey: ['customers'] }),
      cache.invalidateQueries({ queryKey: ['mail-recipients'] }),
    ]);
  };
  const labels = useQuery({
    queryKey: ['customers', 'tag-options', tagSearch],
    queryFn: async ({ signal }) => z.array(z.string()).parse(await api.get('/api/v1/customers/tags', {
      signal, searchParams: { search: tagSearch.trim() },
    }).json()),
  });
  const cutoff = new Date();
  cutoff.setHours(0, 0, 0, 0);
  const start = cutoff.toISOString();
  cutoff.setDate(cutoff.getDate() + 1);
  const tomorrow = cutoff.toISOString();
  cutoff.setDate(cutoff.getDate() + 7);
  const dueBefore = cutoff.toISOString();
  const activitySize = 5;
  const activity = useQuery({
    queryKey: ['customers', 'activity', start, tomorrow, activityPage, tag], enabled: due,
    refetchInterval: 30_000,
    queryFn: async ({ signal }) => z.array(activitySchema).parse(await api.get('/api/v1/customers/follow-up-activity', {
      signal, searchParams: { start, end: tomorrow, tag: tag ?? '', limit: activitySize + 1, offset: activityPage * activitySize },
    }).json()),
  });
  const customers = useQuery({
    queryKey: ['customers', search, stage, market, page, due, group, start, tag],
    queryFn: async () => z.array(schema).parse(await api.get('/api/v1/customers', {
      searchParams: {
        search, market, tag: tag ?? '', limit: 25, offset: page * 25, ...(stage ? { stage } : {}),
        ...(due ? {
          due_before: group === 'overdue' ? start : group === 'today' ? tomorrow : dueBefore,
          ...(group === 'today' ? { due_from: start } : group === 'upcoming' ? { due_from: tomorrow } : {}),
        } : {}),
      },
    }).json()),
  });
  const employees = useQuery({
    queryKey: ['handoff-employees'], enabled: admin && handoffTarget !== null,
    queryFn: async () => {
      const accounts = [];
      for (let offset = 0; ; offset += 100) {
        const batch = z.array(accountSchema).parse(await api.get('/api/v1/employees', {
          searchParams: { limit: 100, offset },
        }).json());
        accounts.push(...batch);
        if (batch.length < 100) return accounts;
      }
    },
  });
  const history = useQuery({
    queryKey: ['customers', 'history', active?.id, historyPage], enabled: active !== null,
    queryFn: async () => active ? historySchema.parse(await api.get(`/api/v1/customers/${active.id}/follow-ups`, {
      searchParams: { offset: historyPage * 25 },
    }).json()) : [],
  });
  const ownership = useQuery({
    queryKey: ['customers', 'handoffs', active?.id], enabled: admin && active !== null,
    queryFn: async () => active ? handoffSchema.parse(await api.get(`/api/v1/customers/${active.id}/handoffs`).json()) : [],
  });
  const save = useMutation({
    mutationFn: async ({ fields, original }: { readonly fields: Fields; readonly original: Customer | null }) => {
      const { reminder, ...values } = fields;
      const payload = { ...values, contacts: values.contacts ?? [], notes: values.notes ?? '',
        tags: values.tags ?? [],
        next_follow_up: reminder ? new Date(reminder).toISOString() : null };
      const response = original ? await api.put(`/api/v1/customers/${original.id}`, { json: { ...payload, version: original.version } })
        : await api.post('/api/v1/customers', { json: payload });
      return schema.parse(await response.json());
    },
    onSuccess: async (customer) => { setEditor(null); if (active) setActive(customer); await refresh(); },
  });
  const follow = useMutation({
    mutationFn: async (input: FollowUpFields) => {
      if (!active) return;
      await api.post(`/api/v1/customers/${active.id}/follow-ups`, { json: {
        body: input.body, event_type: input.event_type,
        ...(input.reminder ? { next_follow_up: new Date(input.reminder).toISOString() } : {}),
      } });
      return schema.parse(await api.get(`/api/v1/customers/${active.id}`).json());
    },
    onSuccess: async (customer) => { if (customer) setActive(customer); followForm.resetFields(); setHistoryPage(0); await refresh(); },
  });
  const handoff = useMutation({
    mutationFn: ({ ids, owner }: { readonly ids: readonly string[]; readonly owner: string }) =>
      api.post('/api/v1/customers/handoffs', { json: { customer_ids: ids, owner_id: owner } }),
    onSuccess: async (_, { ids }) => {
      setSelection((previous) => previous.filter((id) => !ids.includes(id)));
      setHandoffTarget(null);
      await refresh();
    },
  });
  function inspect(customer: Customer) {
    setActive(customer);
    setHistoryPage(0);
    follow.reset();
    followForm.resetFields();
  }
  const inspectActivity = useMutation({
    mutationFn: async (id: string) => schema.parse(await api.get(`/api/v1/customers/${id}`).json()),
    onSuccess: inspect,
  });
  function openHandoff(ids: readonly string[], firstAssignment: boolean) {
    handoff.reset();
    setRecipient(undefined);
    setHandoffTarget({ ids, firstAssignment });
  }
  function open(customer: Customer | null) {
    save.reset();
    form.resetFields();
    form.setFieldsValue(customer ? { company: customer.company, market: customer.market, stage: customer.stage,
      notes: customer.notes, contacts: customer.contacts, tags: customer.tags, reminder: localDate(customer.next_follow_up) } :
      { stage: 'new', contacts: [], tags: [] });
    setEditor({ customer });
  }
  const selectedRows = admin ? { rowSelection: { selectedRowKeys: [...selection], preserveSelectedRowKeys: true,
    onChange: (ids: readonly React.Key[]) => setSelection(ids.map(String)) } } : {};
  const tagOptions = (labels.data ?? []).map((label) => ({ value: label, label }));
  function filterByTag(value: string | undefined) {
    setTag(value); setTagSearch(''); setPage(0); setActivityPage(0);
    setSelection([]);
  }
  const tagFilter = <Select<string> className="customer-tag-filter" aria-label="按标签筛选"
    placeholder="全部标签" value={tag ?? null} allowClear virtual={false} options={tagOptions}
    loading={labels.isFetching} showSearch={{ filterOption: false,
      onSearch: (value) => setTagSearch(value.slice(0, 40)) }}
    notFoundContent={labels.isError ? '标签加载失败' : '没有匹配标签'}
    onChange={filterByTag} />;
  return <>
    <div className="page-heading"><h1>{due ? '今日跟进' : admin ? '客户交接' : '客户'}</h1>
      {admin && <Button type="primary" disabled={!selection.length} onClick={() => openHandoff(selection, false)}>分配或交接所选客户</Button>}
      {!admin && !due && <Button type="primary" onClick={() => open(null)}>新增客户</Button>}
    </div>
    {due && <>
      <div className="resource-toolbar">{tagFilter}</div>
      <section className="customer-activity" aria-labelledby="today-activity">
        <h2 id="today-activity">今日跟进记录</h2>
        {(activity.isError || inspectActivity.isError) && <Alert type="error" message={errorText(activity.error ?? inspectActivity.error)} />}
        <Table<z.infer<typeof activitySchema>> size="small" rowKey="id" loading={activity.isPending} pagination={false}
          dataSource={activity.data?.slice(0, activitySize) ?? []} locale={{ emptyText: activity.isError ? '无法读取记录' : '今日暂无跟进记录' }}
          columns={[
            { title: '时间', width: 68, render: (_, row) => <time dateTime={row.created_at}>
              {new Date(row.created_at).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })}</time> },
            { title: '客户', width: '25%', render: (_, row) => <Button type="link" className="lead-text-button"
              onClick={() => inspectActivity.mutate(row.customer_id)}>{row.company}</Button> },
            { title: '事件类型', width: 88, render: (_, row) => eventLabels[row.event_type] },
            { title: '跟进内容', dataIndex: 'body', ellipsis: true },
          ]} />
        {(activityPage > 0 || (activity.data?.length ?? 0) > activitySize) && <div className="pager">
          <Button disabled={activityPage === 0} onClick={() => setActivityPage(activityPage - 1)}>上一页记录</Button>
          <Button disabled={(activity.data?.length ?? 0) <= activitySize} onClick={() => setActivityPage(activityPage + 1)}>下一页记录</Button>
        </div>}
      </section>
      <h2>待跟进客户</h2>
    </>}
    <div className="resource-toolbar">
      <Input.Search className="filters" aria-label="搜索公司、联系人或标签" placeholder="搜客户或标签" maxLength={200}
        onSearch={(value) => { setSearch(value.trim()); setPage(0); }} allowClear />
      <Input.Search className="customer-market" aria-label="市场" placeholder="按市场筛选" maxLength={80}
        onSearch={(value) => { setMarket(value.trim()); setPage(0); }} allowClear />
      <Select aria-label="阶段筛选" placeholder="全部阶段" allowClear options={stageOptions} onChange={(value) => { setStage(value ?? ''); setPage(0); }} />
      {!due && tagFilter}
      {due && <Select aria-label="到期筛选" value={group} options={[
        { value: 'all', label: '全部待跟进' }, { value: 'overdue', label: '逾期' },
        { value: 'today', label: '今天' }, { value: 'upcoming', label: '未来七天' },
      ]} onChange={(value) => { setGroup(value); setPage(0); }} />}
      {!admin && !due && <><Button onClick={() => setImporting(true)}>导入</Button>
        <Button href={`/api/v1/customer-files/export?file_format=xlsx&tag=${encodeURIComponent(tag ?? '')}`} download>导出 XLSX</Button>
        <Button href={`/api/v1/customer-files/export?file_format=csv&tag=${encodeURIComponent(tag ?? '')}`} download>导出 CSV</Button></>}
    </div>
    {customers.isError && <Alert type="error" message={errorText(customers.error)} action={<Button onClick={() => void customers.refetch()}>重试</Button>} />}
    <Table<Customer> rowKey="id" loading={customers.isPending} dataSource={customers.data ?? []}
      pagination={false} scroll={{ x: due ? 870 : admin ? 990 : 1030 }} {...selectedRows} locale={{ emptyText: due ? '暂无待跟进客户' : '未找到客户' }}
      columns={[
        { title: '公司', render: (_, row) => <Button type="link" onClick={() => inspect(row)}>{row.company}</Button> },
        { title: '标签', width: 152, render: (_, row) => row.tags.length ? <Space size={[4, 4]} wrap>
          {row.tags.slice(0, 3).map((label) => <Tag className="customer-tag" key={label} title={label}>{label}</Tag>)}
          {row.tags.length > 3 && <span title={row.tags.join('、')}>+{row.tags.length - 3}</span>}
        </Space> : '—' },
        { title: '联系人', render: (_, row) => row.contacts[0]?.name ?? '—' },
        { title: '联系方式', render: (_, row) => [...new Set(row.contacts.map((contact) => contact.email).filter(Boolean))].join('、') || '—' },
        { title: '市场', dataIndex: 'market' },
        ...(admin ? [
          { title: '负责人', render: (_: unknown, row: Customer) => row.owner_name ?? '无' },
          { title: '操作', render: (_: unknown, row: Customer) => <Button type="link"
            onClick={() => openHandoff([row.id], row.owner_id === null)}>{row.owner_id === null ? '分配' : '交接'}</Button> },
        ] : []),
        { title: '阶段', render: (_, row) => <Tag>{stages[row.stage]}</Tag> },
        ...(!admin && !due ? [{ title: '最近跟进', width: 220, ellipsis: true,
          render: (_: unknown, row: Customer) => row.latest_follow_up
            ? [eventLabels[row.latest_follow_up.event_type], row.latest_follow_up.body].join(' · ') : '—' }] : []),
        { title: '下次跟进', render: (_, row) => row.next_follow_up ? new Date(row.next_follow_up).toLocaleString('zh-CN') : '—' },
      ]} />
    <div className="pager"><Button disabled={!page} onClick={() => setPage(page - 1)}>上一页</Button>
      <Button disabled={(customers.data?.length ?? 0) < 25} onClick={() => setPage(page + 1)}>下一页</Button></div>
    <Modal title={active?.company} open={active !== null && !editor} footer={null} onCancel={() => setActive(null)} width={680}>
      {active && <><Space wrap><span>{active.market}</span><Tag>{stages[active.stage]}</Tag>
        {!admin && <Button onClick={() => open(active)}>编辑客户</Button>}</Space>
        {active.tags.length > 0 && <div className="customer-detail-tags" aria-label="客户标签">
          <Space size={[4, 4]} wrap>{active.tags.map((label) => <Tag key={label}>{label}</Tag>)}</Space>
        </div>}
        {active.notes && <p className="customer-notes">{active.notes}</p>}
        <h2>联系人</h2>
        {active.contacts.length ? <ul>{active.contacts.map((contact, index) =>
          <li key={index}>{[contact.name, contact.email, contact.phone].filter(Boolean).join(' · ')}</li>
        )}</ul> : <p>暂无联系人</p>}
        {admin && <>
          <h2>交接历史</h2>
          {ownership.isError && <Alert type="error" message={errorText(ownership.error)} />}
          {ownership.data?.length === 0 && <p>暂无交接记录</p>}
          {ownership.data?.map((item) => <p key={item.id}>{item.previous_owner ?? '无'} → {item.owner} · {item.actor} · {new Date(item.created_at).toLocaleString('zh-CN')}</p>)}
        </>}
        <h2>跟进记录</h2>
        {history.isError && <Alert type="error" message={errorText(history.error)} />}
        {history.isPending && <p>正在读取跟进记录…</p>}
        {history.data?.length === 0 && <p>暂无跟进记录</p>}
        {history.data?.map((item) => <div className="follow-entry" key={item.id}>
          <Space wrap><Tag>{eventLabels[item.event_type]}</Tag>
            <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString('zh-CN')}</time></Space>
          <p>{item.body}</p>
        </div>)}
        {historyPage > 0 && <Button onClick={() => setHistoryPage(historyPage - 1)}>较新记录</Button>}
        {(history.data?.length ?? 0) >= 25 && <Button onClick={() => setHistoryPage(historyPage + 1)}>较早记录</Button>}
        {!admin && <Form form={followForm} layout="vertical" onFinish={(fields: FollowUpFields) => follow.mutate(fields)}>
          {follow.isError && <Alert type="error" message={errorText(follow.error)} />}
          <Form.Item label="事件类型" name="event_type" rules={[{ required: true }]}>
            <Select placeholder="选择已发生的沟通类型" options={manualEventOptions} virtual={false} />
          </Form.Item>
          <Form.Item label="跟进内容" name="body" rules={[{ required: true, whitespace: true, max: 8000 }]}><Input.TextArea rows={3} /></Form.Item>
          <Form.Item label="新的下次跟进时间" name="reminder"><Input type="datetime-local" /></Form.Item>
          <Button htmlType="submit" type="primary" loading={follow.isPending}>记录跟进</Button>
        </Form>}</>}
    </Modal>
    <Modal title={editor?.customer ? '编辑客户' : '新增客户'} open={!!editor} forceRender width={680}
      onCancel={() => setEditor(null)} onOk={() => form.submit()} okText="保存" confirmLoading={save.isPending}>
      {save.isError && <Alert type="error" message={errorText(save.error)} />}
      <Form form={form} layout="vertical" onFinish={(fields: Fields) => { if (editor) save.mutate({ fields, original: editor.customer }); }}>
        <Form.Item label="公司" name="company" rules={[{ required: true, whitespace: true, max: 200 }]}><Input /></Form.Item>
        <Form.Item label="市场" name="market" rules={[{ required: true, whitespace: true, max: 80 }]}><Input /></Form.Item>
        <Form.Item label="阶段" name="stage" rules={[{ required: true }]}><Select options={stageOptions} /></Form.Item>
        <Form.Item label="标签" name="tags" extra="输入后按 Enter 添加。每位客户最多 20 个标签，每个最多 40 字。"
          rules={[{ validator: (_, values?: string[]) => (values ?? []).every((value) => {
            const label = value.normalize('NFKC').trim();
            return label.length > 0 && [...label].length <= 40 && !/[;\x00-\x1f\x7f]/.test(label);
          }) ? Promise.resolve() : Promise.reject(new Error('标签需为 1–40 字，且不能含分号或控制字符。')) }]}>
          <Select mode="tags" maxCount={20} tokenSeparators={[';', '；']} options={tagOptions} placeholder="例如：重点客户、样品待寄" />
        </Form.Item>
        <Form.Item label="下次跟进" name="reminder"><Input type="datetime-local" /></Form.Item>
        <Form.Item label="备注" name="notes" rules={[{ max: 8000 }]}><Input.TextArea rows={3} /></Form.Item>
        <Form.List name="contacts">{(contacts, { add, remove }) => <>
          {contacts.map(({ key, name }) => <fieldset key={key} className="customer-contact"><legend>联系人 {name + 1}</legend>
            <Form.Item label="姓名" name={[name, 'name']} rules={[{ required: true, whitespace: true, max: 150 }]}><Input /></Form.Item>
            <Form.Item label="邮箱" name={[name, 'email']} rules={[{ type: 'email', max: 254 }]}><Input /></Form.Item>
            <Form.Item label="电话" name={[name, 'phone']} rules={[{ max: 80 }]}><Input /></Form.Item>
            <Button onClick={() => remove(name)}>移除联系人</Button>
          </fieldset>)}
          <Button disabled={contacts.length >= 30} onClick={() => add({ name: '', email: '', phone: '' })}>添加联系人</Button>
        </>}</Form.List>
      </Form>
    </Modal>
    <Modal title={handoffTarget?.firstAssignment ? '分配客户' : '确认客户交接'} open={handoffTarget !== null}
      onCancel={() => { if (!handoff.isPending) setHandoffTarget(null); }}
      okText={handoffTarget?.firstAssignment ? '确认分配' : '确认交接'}
      onOk={() => { if (handoffTarget && recipient) handoff.mutate({ ids: handoffTarget.ids, owner: recipient }); }}
      okButtonProps={{ disabled: !recipient }} confirmLoading={handoff.isPending}>
      {handoff.isError && <Alert type="error" message={errorText(handoff.error)} />}
      {employees.isError && <Alert type="error" message={errorText(employees.error)} />}
      <p>将为 {handoffTarget?.ids.length ?? 0} 条客户记录设置新负责人。</p>
      <Select aria-label="新负责人" style={{ width: '100%' }} placeholder="选择新负责人" loading={employees.isFetching}
        value={recipient} onChange={setRecipient} options={employees.data?.filter((account) => account.is_active)
          .map((account) => ({ label: `${account.display_name} (${account.login_name})`, value: account.id })) ?? []} />
    </Modal>
    {importing && <CustomerImport close={() => setImporting(false)} refresh={refresh} />}
  </>;
}
