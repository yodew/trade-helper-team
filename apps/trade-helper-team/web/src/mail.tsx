import { useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select, Space, Table, Tabs, Tag } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText, status as httpStatus } from './api';
import { useLocation, useSearchParams } from 'react-router-dom';
import { MailboxControls } from './mailbox-controls';
import { TaggedRecipients } from './tagged-recipients';
import { Inbox } from './inbox';
import type { Reply } from './inbox';
import { JobConsole, jobSchema, onQueue, useJobProgress } from './job-console';
import { ResourceFileInput, UploadProgress, useResourceUpload } from './resource-upload';
import { AttachmentPreviewButton } from './attachment-preview';
import { ATTACHMENT_LIMIT, ResourceAttachments, SelectedFiles, useSelectedResources } from './resource-attachments';

const mailboxSchema = z.object({ address: z.string(), display_name: z.string(), username: z.string(),
  smtp_host: z.string(), smtp_port: z.union([z.literal(465), z.literal(587)]), imap_host: z.string(), signature: z.string() });
type MailboxFields = z.infer<typeof mailboxSchema> & { readonly password?: string };
const recipientSchema = z.object({ customer_id: z.uuid(), email: z.string() });
const compositionSchema = z.object({ recipients: z.array(recipientSchema), subject: z.string(), body: z.string(),
  attachments: z.array(z.uuid()), scheduled_at: z.string().nullable(), time_zone: z.string(), reply_to: z.uuid().nullable() });
const draftSchema = z.object({ id: z.uuid(), version: z.number(), content: compositionSchema, updated_at: z.string() });
const summarySchema = z.object({ id: z.uuid(), sender: z.string(), scheduled_at: z.string(), time_zone: z.string(),
  count: z.number(), recipients: z.array(z.string()) });
const deliveryNotices: Record<string, string> = {
  contact_stopped: '已按联系人停发设置跳过', send_interval: '等待邮箱发送间隔', daily_limit: '达到邮箱每日上限，次日继续',
};
const status = { preview: '待确认', queued: '已排队', sending: '发送中', sent: '已发送', failed: '失败',
  uncertain: '待核实', cancelled: '已取消', frozen: '已冻结' } as const;
const batchSchema = summarySchema.omit({ count: true, recipients: true }).extend({
  sender_name: z.string(), confirmed_at: z.string().nullable(),
  deliveries: z.array(z.object({ id: z.uuid(), recipient: z.string(), subject: z.string(), body: z.string(),
    attachments: z.array(z.object({ id: z.uuid(), name: z.string(), size_bytes: z.number() })),
    status: z.enum(['preview', 'queued', 'sending', 'sent', 'failed', 'uncertain', 'cancelled', 'frozen']),
    reason: z.string().nullable(), reconciliation: z.object({ actor: z.string(), accepted: z.boolean(), evidence: z.string(), created_at: z.string() }).nullable(),
  })),
});
const customerSchema = z.object({ id: z.uuid(), company: z.string(),
  contacts: z.array(z.object({ name: z.string(), email: z.string() })) });
type Draft = z.infer<typeof draftSchema>;
type Batch = z.infer<typeof batchSchema>;
type Composition = z.infer<typeof compositionSchema>;
type ComposeFields = { readonly selection?: string[]; readonly subject?: string; readonly body?: string;
  readonly attachments?: string[]; readonly scheduled?: string };
const attachmentFailures: Readonly<Record<string, string>> = {
  attachment_unavailable: '有附件已归档、不可访问或文件已变更，请重新选择。',
  attachment_unreadable: '有附件无法读取，请更换损坏或加密的文件。',
  attachment_limit: '附件超出识别上限。请减少附件、缩小图片或拆分 PDF 后重试。',
  assistant_attachment_failed: '助手未能处理附件。请检查 AI 连接和模型的图片输入能力后重试。',
};

function dateTime(value: string, zone: string) {
  return new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short', timeZone: zone }).format(new Date(value));
}

function MailboxSettings() {
  const cache = useQueryClient();
  const [form] = Form.useForm<MailboxFields>();
  const settings = useQuery({ queryKey: ['mailbox'], queryFn: async () =>
    mailboxSchema.nullable().parse(await api.get('/api/v1/mail/mailbox').json()) });
  const save = useMutation({
    mutationFn: async ({ password, ...fields }: MailboxFields) =>
      mailboxSchema.parse(await api.put('/api/v1/mail/mailbox', { json: { ...fields, password: password || null } }).json()),
    onSuccess: (next) => { cache.setQueryData(['mailbox'], next); form.setFieldValue('password', ''); },
  });
  if (settings.isPending) return <p>正在读取邮箱设置…</p>;
  if (settings.isError) return <Alert type="error" message={errorText(settings.error)}
    action={<Button onClick={() => void settings.refetch()}>重试</Button>} />;
  return <section className="mail-panel">
    {save.isError && <Alert type="error" message={errorText(save.error)} />}
    {save.isSuccess && <Alert type="success" message="邮箱设置已保存" />}
    <Form form={form} layout="vertical" initialValues={settings.data ?? { smtp_port: 587 }}
      onFinish={(fields: MailboxFields) => save.mutate(fields)}>
      <Form.Item label="邮箱地址" name="address" rules={[{ required: true, type: 'email' }]}><Input autoComplete="email" /></Form.Item>
      <Form.Item label="发件人名称" name="display_name" rules={[{ required: true, max: 150 }]}><Input /></Form.Item>
      <Form.Item label="邮箱登录名" name="username" rules={[{ required: true, max: 254 }]}><Input /></Form.Item>
      <Form.Item label="邮箱授权码" name="password" rules={[{ required: settings.data === null, max: 512 }]}><Input.Password autoComplete="new-password" placeholder={settings.data ? '留空保留当前授权码' : ''} /></Form.Item>
      <Form.Item label="SMTP 主机" name="smtp_host" rules={[{ required: true }]}><Input placeholder="smtp.example.com" /></Form.Item>
      <Form.Item label="SMTP 端口" name="smtp_port" rules={[{ required: true }]}><Select options={[
        { value: 587, label: '587 · STARTTLS' }, { value: 465, label: '465 · TLS' },
      ]} /></Form.Item>
      <Form.Item label="IMAP 主机" name="imap_host" rules={[{ required: true }]}><Input placeholder="imap.example.com" /></Form.Item>
      <Form.Item label="邮件签名" name="signature" extra="纯文本签名会追加到发件预览和实际发送的邮件末尾。">
        <Input.TextArea rows={3} maxLength={2000} placeholder="姓名、公司和联系方式" />
      </Form.Item>
      <Button htmlType="submit" type="primary" loading={save.isPending}>保存邮箱设置</Button>
    </Form>
    {settings.data && <MailboxControls key={settings.dataUpdatedAt} />}
  </section>;
}

type Delivery = Batch['deliveries'][number];
type DeliveryAction = (mail: Delivery) => React.ReactNode;

function deliveryStatus(mail: Delivery) {
  return mail.reason === 'contact_stopped' ? '停发跳过' : status[mail.status];
}

function DeliveryDetails({mail, actions}: {readonly mail: Delivery; readonly actions?: DeliveryAction | undefined}) {
  return <>
    <p><strong>{mail.subject}</strong></p><p className="mail-body">{mail.body}</p>
    {mail.attachments.length > 0 && <div className="attachment-cards">
      {mail.attachments.map(item => <div className="attachment-file" key={item.id}>
        <AttachmentPreviewButton name={item.name}
          url={'/api/v1/mail/deliveries/'+mail.id+'/attachments/'+item.id+'/preview'} />
        <span>{item.name}</span>
      </div>)}
    </div>}
    {mail.reason && deliveryNotices[mail.reason] && <p>{deliveryNotices[mail.reason]}</p>}
    {mail.status === 'uncertain' && <Alert type="warning" message="投递结果待核实，请先核对邮箱服务商记录。" />}
    {mail.reconciliation && <p>{mail.reconciliation.actor} · {new Date(mail.reconciliation.created_at).toLocaleString('zh-CN')} ·
      {mail.reconciliation.accepted ? ' 已确认发送' : ' 已确认未发送'} · {mail.reconciliation.evidence}</p>}
    {actions?.(mail)}
  </>;
}

function BatchDetails({ batch, actions, timing }: {
  readonly batch: Batch; readonly actions?: DeliveryAction; readonly timing?: 'now' | 'scheduled';
}) {
  const [selected, setSelected] = useState<string>();
  const selectedMail = batch.deliveries.find(item => item.id === selected);
  return <>
    <p>{batch.confirmed_at ? `共 ${batch.deliveries.length} 封邮件` :
      `可发送 ${batch.deliveries.filter(item => item.status === 'preview').length} 封 · 排除 ${batch.deliveries.filter(item => item.status === 'cancelled').length} 封`}</p>
    <p>发件人 {batch.sender_name} &lt;{batch.sender}&gt;</p>
    <p>{timing === 'now' ? '立即发送' : '发送时间'} {dateTime(batch.scheduled_at, batch.time_zone)}（{batch.time_zone}）</p>
    {!batch.confirmed_at && !actions ? <div className="batch-preview">
      <ul className="batch-preview-recipients" aria-label="预览收件人">{batch.deliveries.map(mail => <li key={mail.id}>
        <Button block type={selected === mail.id ? 'primary' : 'text'} aria-pressed={selected === mail.id}
          onClick={() => setSelected(mail.id)}>{mail.recipient}</Button>
        <Tag>{deliveryStatus(mail)}</Tag>
      </li>)}</ul>
      <section className="batch-preview-message" aria-label="邮件预览">
        {selectedMail ? <DeliveryDetails mail={selectedMail} /> : <p>选择收件人查看该封邮件。</p>}
      </section>
    </div> : batch.deliveries.map(mail => <details key={mail.id} className="mail-preview">
      <summary><strong>{mail.recipient}</strong> <Tag>{deliveryStatus(mail)}</Tag></summary>
      <DeliveryDetails mail={mail} actions={actions} />
    </details>)}
  </>;
}

function Composer({ opened, reply, recipient }: { readonly opened: Draft | null; readonly reply: Reply | null; readonly recipient: z.infer<typeof recipientSchema> | null }) {
  const cache = useQueryClient();
  const [form] = Form.useForm<ComposeFields>();
  const [tagPicker, setTagPicker] = useState(false);
  const selected: string[] = Form.useWatch('selection', form) ?? [];
  const [draft, setDraft] = useState(opened);
  const [batch, setBatch] = useState<Batch | null>(null);
  const [search, setSearch] = useState('');
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [assistantJob, setAssistantJob] = useState<string | null>(null);
  const [instructions, setInstructions] = useState('');
  const [purpose, setPurpose] = useState<'sample' | 'outreach' | 'follow_up' | 'reply' | 'rewrite'>('sample');
  const customers = useQuery({
    queryKey: ['mail-recipients', search],
    queryFn: async () => z.array(customerSchema).parse(await api.get('/api/v1/customers', {
      searchParams: { search, limit: 50 },
    }).json()),
  });
  const attachmentIds = Form.useWatch('attachments', form) ?? [];
  const assistantFiles = useSelectedResources(assistantOpen ? attachmentIds : []);
  const upload = useResourceUpload('private');
  const [rejectedCount, setRejectedCount] = useState(0);
  const remaining = ATTACHMENT_LIMIT - attachmentIds.length;
  const incomplete = upload.busy || !!upload.failed.length;
  async function addAttachments(files: File[]) {
    if (!files.length) return;
    const available = ATTACHMENT_LIMIT - (form.getFieldsValue().attachments?.length ?? 0);
    if (files.length > available) {
      upload.reset();
      setRejectedCount(files.length);
      return;
    }
    setRejectedCount(0);
    const result = await upload.run(files);
    if (result?.saved.length) {
      const current = form.getFieldsValue().attachments ?? [];
      form.setFieldValue('attachments', [...current, ...result.saved.map(file => file.id)]);
    }
  }
  const save = useMutation({
    mutationFn: async ({ fields, preview }: { readonly fields: ComposeFields; readonly preview: boolean }) => {
      const content: Composition = {
        recipients: (fields.selection ?? []).map((entry) => recipientSchema.parse(JSON.parse(entry))),
        subject: fields.subject ?? '', body: fields.body ?? '', attachments: fields.attachments ?? [],
        scheduled_at: fields.scheduled ? new Date(fields.scheduled).toISOString() : null,
        time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        reply_to: reply?.id ?? opened?.content.reply_to ?? null,
      };
      const response = draft ? await api.put(`/api/v1/mail/drafts/${draft.id}`, { json: { content, version: draft.version } })
        : await api.post('/api/v1/mail/drafts', { json: { content } });
      const saved = draftSchema.parse(await response.json());
      setDraft(saved);
      await cache.invalidateQueries({ queryKey: ['mail-drafts'] });
      if (preview) return { saved, batch: batchSchema.parse(await api.post('/api/v1/mail/previews', { json: {
        ...saved.content, draft_id: saved.id, draft_version: saved.version,
      }}).json()) };
      return { saved, batch: null };
    },
    onSuccess: (result) => { if (result.batch) setBatch(result.batch); },
  });
  const confirm = useMutation({
    mutationFn: async (id: string) => batchSchema.parse(await api.post(`/api/v1/mail/previews/${id}/confirm`).json()),
    onSuccess: async (confirmed) => { setBatch(confirmed); await cache.invalidateQueries({ queryKey: ['mail-batches'] }); },
  });
  const assistant = useMutation({
    mutationFn: async () => {
      const fields = await form.validateFields();
      const { saved } = await save.mutateAsync({ fields, preview: false });
      return jobSchema.parse(await api.post('/api/v1/assistant/drafts', {
        json: { draft_id: saved.id, purpose, instructions },
      }).json());
    },
    onSuccess: (job) => { upload.reset(); setAssistantJob(job.id); },
  });
  const job = useJobProgress(assistantOpen ? assistantJob : null);
  const generating = !!assistantJob && (!job.data || onQueue(job.data));
  const loadGenerated = useMutation({
    mutationFn: async () => {
      if (!draft) throw new Error('草稿不存在');
      const generated = draftSchema.parse(await api.get(`/api/v1/mail/drafts/${draft.id}`).json());
      form.setFieldsValue({ subject: generated.content.subject, body: generated.content.body });
      setDraft(generated);
      setAssistantJob(null);
      setAssistantOpen(false);
      await cache.invalidateQueries({ queryKey: ['mail-drafts'] });
    },
  });
  const cancelAssistant = useMutation({
    mutationFn: () => api.post(`/api/v1/assistant/jobs/${assistantJob}/cancel`),
    onSuccess: () => job.refetch(),
  });
  function submit(preview: boolean) {
    void form.validateFields().then((fields) => save.mutate({ fields, preview }), () => undefined);
  }
  const localUpload = <div className="file-field">
    <ResourceFileInput id="mail-local-file" label="本地上传附件" multiple select={addAttachments}
      disabled={incomplete || remaining <= 0 || save.isPending || assistant.isPending} />
    <small>可多选 PNG、JPEG 或 PDF，每个最大 20 MiB。每封最多 {ATTACHMENT_LIMIT} 个，还可添加 {remaining} 个，上传后保存到个人资源。</small>
    {!!rejectedCount && <Alert type="warning" closable onClose={() => setRejectedCount(0)}
      message={`本次选择了 ${rejectedCount} 个文件，还可添加 ${remaining} 个。本次未上传，请重新选择。`} />}
    <UploadProgress progress={upload.progress} />
    {!upload.busy && !!upload.failed.length && <Space wrap>
      <Button onClick={() => void addAttachments(upload.failed)}>仅重试失败项</Button>
      <Button onClick={upload.reset}>忽略失败项</Button>
    </Space>}
  </div>;
  const initialContent = opened?.content;
  const time = initialContent?.scheduled_at ? new Date(initialContent.scheduled_at) : null;
  const options = (customers.data ?? []).flatMap((customer) => customer.contacts.filter((item) => item.email).map((item) => ({
    value: JSON.stringify({ customer_id: customer.id, email: item.email }),
    label: `${customer.company} · ${item.name} <${item.email}>`,
  })));
  const initialRecipients = initialContent?.recipients ?? (reply ? [{ customer_id: reply.customerId, email: reply.sender }] : recipient ? [recipient] : []);
  for (const recipient of [...initialRecipients, ...selected.map(entry => recipientSchema.parse(JSON.parse(entry)))]) {
    const value = JSON.stringify(recipient);
    if (!options.some((item) => item.value === value)) options.push({ value, label: recipient.email });
  }
  return <section className="mail-panel">
    {(customers.isError || save.isError) && <Alert type="error"
      message={errorText(save.error ?? customers.error)} />}
    {save.isSuccess && !save.data.batch && <Alert type="success" message="草稿已保存" />}
    {!assistantOpen && job.data?.attachment_note && <Alert showIcon type="warning" message={job.data.attachment_note} />}
    <Form form={form} layout="vertical" initialValues={{
      subject: initialContent?.subject ?? (reply && (reply.subject.startsWith('Re: ') ? reply.subject : `Re: ${reply.subject}`)),
      body: initialContent?.body, attachments: initialContent?.attachments,
      selection: initialRecipients.map((recipient) => JSON.stringify(recipient)),
      scheduled: time ? new Date(time.getTime() - time.getTimezoneOffset() * 60_000).toISOString().slice(0, 16) : '',
    }}>
      <Form.Item label="客户联系人" name="selection"><Select mode="multiple" maxCount={100} showSearch
        filterOption={false} onSearch={setSearch} options={options} loading={customers.isFetching}
        placeholder="搜索公司、联系人或标签，选择收件人" /></Form.Item>
      {!reply && <Button onClick={() => setTagPicker(true)}>按标签选择收件人</Button>}
      {tagPicker && <TaggedRecipients existing={selected.map(entry => recipientSchema.parse(JSON.parse(entry)))}
        close={() => setTagPicker(false)} apply={values => {
          form.setFieldValue('selection', values.map(value => JSON.stringify(value))); setTagPicker(false);
        }} />}
      <Form.Item label="主题" name="subject" rules={[{ max: 255 }]}><Input /></Form.Item>
      <Form.Item label="正文" name="body" rules={[{ max: 50000 }]}
        extra="可用 {{company}} 和 {{contact}} 在逐封预览时填入公司与联系人名称。">
        <Input.TextArea rows={7} />
      </Form.Item>
      <Form.Item label="附件" name="attachments">
        <ResourceAttachments disabled={incomplete || save.isPending} />
      </Form.Item>
      {!assistantOpen && localUpload}
      <Form.Item label="预约发送时间" name="scheduled" extra="按本机时区选择。留空表示确认后立即入队。"><Input type="datetime-local" /></Form.Item>
      <Space wrap><Button type="primary" disabled={incomplete} loading={save.isPending} onClick={() => submit(true)}>逐封预览</Button>
        <Button disabled={incomplete || save.isPending} onClick={() => submit(false)}>保存草稿</Button>
        <Button disabled={incomplete || save.isPending} onClick={() => { setAssistantOpen(true); if (!assistantJob) assistant.reset(); }}>AI 助手</Button></Space>
    </Form>
    <Modal width={660} title="AI 邮件草稿" open={assistantOpen} onCancel={() => setAssistantOpen(false)} footer={
      job.data?.status === 'succeeded'
        ? <Button type="primary" loading={loadGenerated.isPending} onClick={() => loadGenerated.mutate()}>读取生成草稿</Button>
        : generating
          ? <Button disabled={!job.data} loading={cancelAssistant.isPending} onClick={() => cancelAssistant.mutate()}>取消任务</Button>
          : <Button type="primary" disabled={incomplete} loading={assistant.isPending} onClick={() => assistant.mutate()}>运行助手</Button>
    }>
      {(assistant.isError || job.isError || loadGenerated.isError || cancelAssistant.isError) &&
        <Alert type="error" message={errorText(assistant.error ?? job.error ?? loadGenerated.error ?? cancelAssistant.error)} />}
      {job.data && <JobConsole key={job.data.id} job={job.data} mode={job.mode}
        received={job.dataUpdatedAt} offline={job.isError} />}
      {generating && <p className="muted-text">关闭窗口后继续生成，可在本页重新打开助手查看进度。</p>}
      {job.data?.status === 'failed' && !attachmentFailures[job.data.reason ?? ''] &&
        <Alert type="error" message={job.data.reason === 'draft_changed' ? '草稿已有更改，未覆盖新内容。' :
          job.data.reason === 'timeout' ? '邮件生成超时，原草稿已保留。' :
          job.data.reason === 'worker_interrupted' ? '助手进程中断，可重新提交。' : '生成失败，请检查助手状态后重新提交。'}/>}
      {job.data?.reason && attachmentFailures[job.data.reason] &&
        <Alert showIcon type="error" message={attachmentFailures[job.data.reason]} />}
      {job.data?.attachment_note && <Alert showIcon type="warning" message={job.data.attachment_note} />}
      {!generating && job.data?.status !== 'succeeded' && <>
        {assistantOpen && attachmentIds.length > 0 && <>
          <p>助手将参考 {attachmentIds.length} 个已选附件的内容和资源库描述。</p>
          <SelectedFiles ids={attachmentIds} metadata={assistantFiles} disabled={incomplete || assistant.isPending}
            remove={id => form.setFieldValue('attachments', attachmentIds.filter(item => item !== id))} />
        </>}
        {assistantOpen && localUpload}
        <Select aria-label="写作用途" value={purpose} onChange={setPurpose} options={[
          { value: 'sample', label: '样品邮件' }, { value: 'outreach', label: '开发信' }, { value: 'follow_up', label: '跟进' },
          { value: 'reply', label: '回复' }, { value: 'rewrite', label: '改写' },
        ]} />
        <Input.TextArea aria-label="写作要求" value={instructions} onChange={(event) => setInstructions(event.target.value)}
          placeholder="写作要求和样品说明" maxLength={4000} rows={4} />
      </>}
    </Modal>
    <Modal title={batch?.confirmed_at ? '邮件已入队' : '确认投递'} open={batch !== null} width={920}
      onCancel={() => { confirm.reset(); setBatch(null); }} okText={batch?.confirmed_at ? '完成' : '确认发送'}
      onOk={() => { if (batch?.confirmed_at) setBatch(null); else if (batch) confirm.mutate(batch.id); }}
      confirmLoading={confirm.isPending} okButtonProps={{disabled: !!batch && !batch.confirmed_at && !batch.deliveries.some(item => item.status === 'preview')}}>
      {confirm.isError && <Alert type="error" message={httpStatus(confirm.error,409) ? '预览或可发送地址已变化，请重新预览。' : errorText(confirm.error)} />}
      {batch && <BatchDetails key={batch.id} batch={batch} timing={form.getFieldValue('scheduled') ? 'scheduled' : 'now'} />}
    </Modal>
  </section>;
}

function MailPages({page, count, change}: {page: number; count: number; change: (page: number) => void}) {
  return <nav className="pager" aria-label="邮件分页"><Button disabled={!page} onClick={() => change(page - 1)}>上一页</Button>
    <span>第 {page + 1} 页</span><Button disabled={count <= 25} onClick={() => change(page + 1)}>下一页</Button></nav>;
}

function Drafts({ open }: { readonly open: (draft: Draft) => void }) {
  const [page, setPage] = useState(0);
  const drafts = useQuery({ queryKey: ['mail-drafts', page], queryFn: async () =>
    z.array(draftSchema).parse(await api.get('/api/v1/mail/drafts', { searchParams: {offset: page * 25, limit: 26} }).json()) });
  const rows = drafts.data?.slice(0, 25) ?? [];
  const thumbnails = useSelectedResources([...new Set(rows.flatMap(row => row.content.attachments.slice(0, 2)))]);
  return <>
    {drafts.isError && <Alert type="error" message={errorText(drafts.error)} />}
    <Table<Draft> rowKey="id" pagination={false} loading={drafts.isPending} dataSource={rows}
      locale={{ emptyText: '暂无草稿' }} columns={[
        { title: '主题', render: (_, row) => <Button type="link" onClick={() => open(row)}>{row.content.subject || '无主题'}</Button> },
        { title: '附件', width: 132, render: (_, row) => <SelectedFiles ids={row.content.attachments} metadata={thumbnails} compact /> },
        { title: '更新时间', render: (_, row) => new Date(row.updated_at).toLocaleString('zh-CN') },
      ]} />
    <MailPages page={page} count={drafts.data?.length ?? 0} change={setPage} />
  </>;
}

function Outbox({initialBatch}: {initialBatch: string | null}) {
  const [active, setActive] = useState<string | null>(initialBatch);
  const [delivery, setDelivery] = useState<string | null>(null);
  const [schedule, setSchedule] = useState('');
  const [replacement, setReplacement] = useState<Batch | null>(null);
  const cache = useQueryClient();
  const [page, setPage] = useState(0);
  const [recipient, setRecipient] = useState('');
  const [state, setState] = useState('');
  const [day, setDay] = useState('');
  const [review, setReview] = useState<string | null>(null);
  const [evidence, setEvidence] = useState('');
  const [accepted, setAccepted] = useState<boolean>();
  const reconcile = useMutation({
    mutationFn: () => api.post(`/api/v1/mail/deliveries/${review}/reconcile`, {json: {accepted, evidence}}),
    onSuccess: async () => { setReview(null); await Promise.all([
      cache.invalidateQueries({queryKey: ['mail-batches']}), cache.invalidateQueries({queryKey: ['customers']})
    ]); },
  });
  const batches = useQuery({ queryKey: ['mail-batches', 'list', page, recipient, state, day], queryFn: async () => {
    const params = new URLSearchParams({offset: String(page * 25), limit: "26", recipient});
    if (state) params.set('status', state);
    if (day) {
      const start = new Date(day + 'T00:00:00');
      const end = new Date(start); end.setDate(end.getDate() + 1);
      params.set('start', start.toISOString()); params.set('end', end.toISOString());
    }
    return z.array(summarySchema).parse(await api.get('/api/v1/mail/batches', {searchParams: params}).json());
  }});
  const detail = useQuery({ queryKey: ['mail-batches', active], enabled: active !== null, refetchInterval: 2000,
    queryFn: async () => active ? batchSchema.parse(await api.get(`/api/v1/mail/batches/${active}`).json()) : null });
  const cancel = useMutation({
    mutationFn: (id: string) => api.post(`/api/v1/mail/batches/${id}/cancel`),
    onSuccess: () => cache.invalidateQueries({ queryKey: ['mail-batches', active] }),
  });
  const cancelOne = useMutation({
    mutationFn: (id: string) => api.post(`/api/v1/mail/deliveries/${id}/cancel`),
    onSuccess: () => cache.invalidateQueries({ queryKey: ['mail-batches', active] }),
  });
  const prepare = useMutation({
    mutationFn: async (id: string) => batchSchema.parse(await api.post(`/api/v1/mail/deliveries/${id}/reschedule-preview`, {
      json: { scheduled_at: schedule ? new Date(schedule).toISOString() : null, time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone },
    }).json()),
    onSuccess: (next) => setReplacement(next),
  });
  const approve = useMutation({
    mutationFn: (id: string) => api.post(`/api/v1/mail/previews/${id}/confirm`),
    onSuccess: async () => {
      setReplacement(null); setDelivery(null);
      await cache.invalidateQueries({ queryKey: ['mail-batches'] });
    },
  });
  return <>
    <div className="resource-toolbar">
      <Input.Search className="filters" aria-label="筛选收件人" placeholder="搜索收件邮箱" allowClear onSearch={v => {setRecipient(v.trim()); setPage(0);}} />
      <Select aria-label="投递状态" placeholder="全部状态" allowClear onChange={v => {setState(v ?? ''); setPage(0);}}
        options={Object.entries(status).filter(([key]) => key !== 'preview').map(([value,label]) => ({value,label}))} />
      <label>计划日期 <input type="date" value={day} onChange={e => {setDay(e.target.value); setPage(0);}} /></label>
    </div>
    {batches.isError && <Alert type="error" message={errorText(batches.error)} />}
    <Table<z.infer<typeof summarySchema>> rowKey="id" pagination={false} loading={batches.isPending}
      dataSource={batches.data?.slice(0, 25) ?? []} scroll={{ x: 620 }} locale={{ emptyText: '暂无投递批次' }} columns={[
        { title: '计划时间', render: (_, row) => <Button type="link" onClick={() => { cancel.reset(); setActive(row.id); }}>
          {dateTime(row.scheduled_at, row.time_zone)}</Button> },
        { title: '收件人', width: '36%', render: (_, row) => {
          const recipients = [...new Set(row.recipients)];
          return <div className="outbox-recipients">
            {recipients.slice(0, 3).map((email) => <span key={email}>{email}</span>)}
            {recipients.length > 3 && <Button type="link" className="lead-text-button" onClick={() => {
              cancel.reset(); setActive(row.id);
            }}>另 {recipients.length - 3} 位</Button>}
          </div>;
        } },
        { title: '发件人', dataIndex: 'sender' }, { title: '邮件数', dataIndex: 'count', width: 84 },
      ]} />
    <MailPages page={page} count={batches.data?.length ?? 0} change={setPage} />
    <Modal title="核实投递结果" open={review !== null} onCancel={() => setReview(null)} okText="保存核实结果"
      okButtonProps={{disabled: accepted === undefined || !evidence.trim()}} confirmLoading={reconcile.isPending} onOk={() => reconcile.mutate()}>
      {reconcile.isError && <Alert type="error" message={errorText(reconcile.error)} />}
      <Select aria-label="服务商核实结果" placeholder="选择核实结果" value={accepted === undefined ? null : String(accepted)}
        onChange={v => setAccepted(v === 'true')} options={[{value:'true',label:'已确认发送'},{value:'false',label:'已确认未发送'}]} />
      <Input.TextArea aria-label="核实依据" placeholder="填写服务商记录编号或核实依据" value={evidence} maxLength={1000}
        onChange={e => setEvidence(e.target.value)} />
    </Modal>
    <Modal className="workspace-detail" title="投递详情" open={active !== null} onCancel={() => setActive(null)} width={700}
      footer={<Space><Button onClick={() => setActive(null)}>关闭</Button>
        <Button danger loading={cancel.isPending} disabled={!detail.data?.deliveries.some((mail) => mail.status === 'queued' || mail.status === 'frozen')}
          onClick={() => { if (active) cancel.mutate(active); }}>取消本批未发送邮件</Button></Space>}>
      {detail.isPending && <p>正在读取投递状态…</p>}
      {(detail.isError || cancel.isError || cancelOne.isError) &&
        <Alert type="error" message={errorText(detail.error ?? cancel.error ?? cancelOne.error)} />}
      {detail.data && <BatchDetails batch={detail.data} actions={(mail) =>
        mail.status === 'uncertain' ? <Button onClick={() => {
          setAccepted(undefined); setEvidence(''); reconcile.reset(); setReview(mail.id);
        }}>核实结果</Button> : ['queued', 'frozen', 'failed'].includes(mail.status) ? <Space wrap>
          <Button onClick={() => {
            prepare.reset(); approve.reset(); setSchedule(''); setReplacement(null); setDelivery(mail.id);
          }}>{mail.status === 'failed' ? '预览重试' : '改期'}</Button>
          {mail.status !== 'failed' && <Button loading={cancelOne.isPending} onClick={() => cancelOne.mutate(mail.id)}>取消该封</Button>}
        </Space> : null} />}
    </Modal>
    <Modal title={replacement ? '确认新的投递' : '选择投递时间'} open={delivery !== null} width={680}
      onCancel={() => { setDelivery(null); setReplacement(null); }}
      okText={replacement ? '确认新投递' : '预览'} confirmLoading={prepare.isPending || approve.isPending}
      onOk={() => { if (replacement) approve.mutate(replacement.id); else if (delivery) prepare.mutate(delivery); }}>
      {(prepare.isError || approve.isError) && <Alert type="error" message={errorText(prepare.error ?? approve.error)} />}
      {replacement ? <BatchDetails batch={replacement} /> : <>
        <p>按本机时区选择，留空为立即发送。确认新的投递后才会取消原有的未投递任务。</p>
        <Input aria-label="新的发送时间" type="datetime-local" value={schedule} onChange={(event) => setSchedule(event.target.value)} />
      </>}
    </Modal>
  </>;
}

export function Mail() {
  const [params] = useSearchParams();
  const batchId = params.get('batch');
  const inboxId = params.get('inbox');
  const preselected = recipientSchema.safeParse(useLocation().state);
  const [recipient, setRecipient] = useState(preselected.success ? preselected.data : null);
  const [tab, setTab] = useState(batchId ? 'outbox' : inboxId || params.get('tab') === 'inbox' ? 'inbox' :
    params.get('tab') === 'settings' ? 'settings' : 'compose');
  const [draft, setDraft] = useState<Draft | null>(null);
  const [reply, setReply] = useState<Reply | null>(null);
  const [composeKey, setComposeKey] = useState(0);
  return <>
    <div className="page-heading"><h1>邮件</h1>
      <Button onClick={() => { setDraft(null); setReply(null); setRecipient(null); setComposeKey((key) => key + 1); setTab('compose'); }}>新建草稿</Button>
    </div>
    <Tabs activeKey={tab} onChange={setTab} items={[
      { key: 'compose', label: '撰写邮件', children: <Composer opened={draft} reply={reply} recipient={recipient} key={composeKey} /> },
      { key: 'inbox', label: '收件箱', children: <Inbox initialMessage={inboxId} reply={(next) => { setDraft(null); setReply(next); setComposeKey((key) => key + 1); setTab('compose'); }} /> },
      { key: 'drafts', label: '草稿', children: <Drafts open={(next) => { setDraft(next); setReply(null); setComposeKey((key) => key + 1); setTab('compose'); }} /> },
      { key: 'outbox', label: '发件箱', children: <Outbox initialBatch={batchId} /> },
      { key: 'settings', label: '邮箱设置', children: <MailboxSettings /> },
    ]} />
  </>;
}
