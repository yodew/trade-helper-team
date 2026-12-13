import { useState } from 'react';
import { Alert, Button, Form, Modal, Select, Space, Table } from 'antd';
import { useMutation } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText, status } from './api';

const previewSchema = z.object({ id: z.uuid(), rows: z.array(z.object({
  row: z.number(), status: z.enum(['ready', 'invalid', 'duplicate']), possible_duplicate: z.boolean(),
  data: z.object({ company: z.string(), market: z.string(), tags: z.array(z.string()) }).nullable(),
})) });
const resultSchema = z.array(z.object({ row: z.number(), status: z.enum(['created', 'skipped', 'duplicate']) }));
const labels = { ready: '可导入', invalid: '资料无效', duplicate: '重复', created: '已新增', skipped: '已跳过' } as const;
const fields = { company: '公司', market: '市场', contact: '联系人', email: '邮箱', phone: '电话', notes: '备注', tags: '标签' } as const;
const aliases: Readonly<Record<keyof typeof fields, readonly string[]>> = {
  company: ['公司', '公司名称', '客户名称', 'company'], market: ['市场', '国家', '国家/地区', 'market', 'country'],
  contact: ['联系人', '姓名', 'contact', 'name'], email: ['邮箱', '电子邮箱', '电子邮件', 'email', 'e-mail'],
  phone: ['电话', '联系电话', '手机', 'phone', 'tel'], notes: ['备注', '说明', 'notes'],
  tags: ['标签', 'tags', 'tag'],
};

function autoMapping(headers: readonly string[]): Record<string, number> {
  const names = headers.map((header) => header.normalize('NFKC').trim().toLowerCase());
  const matched: Record<string, number> = {};
  for (const [key, options] of Object.entries(aliases)) {
    const index = names.findIndex((name) => options.includes(name));
    if (index >= 0) matched[key] = index;
  }
  return matched;
}

export function CustomerImport({ close, refresh }: { readonly close: () => void; readonly refresh: () => Promise<void> }) {
  const [file, setFile] = useState<File | null>(null);
  const [form] = Form.useForm<Record<string, number>>();
  const columns = useMutation({
    mutationFn: async (source: File) => z.array(z.string()).parse(await api.post('/api/v1/customer-files/columns', {
      searchParams: { filename: source.name }, body: source,
    }).json()),
    onSuccess: (headers) => form.setFieldsValue(autoMapping(headers)),
  });
  const preview = useMutation({
    mutationFn: async ({ source, values }: { readonly source: File; readonly values: Record<string, number> }) =>
      previewSchema.parse(await api.post('/api/v1/customer-files/preview', {
        searchParams: { filename: source.name, mapping: JSON.stringify(values) }, body: source,
      }).json()),
  });
  const confirm = useMutation({
    mutationFn: async (id: string) => resultSchema.parse(await api.post(`/api/v1/customer-files/${id}/confirm`).json()),
    onSuccess: refresh,
  });
  const error = columns.error ?? preview.error ?? confirm.error;
  const importError = status(error, 413) ? '表格超过 2 MiB。'
    : status(error, 415) ? '请选择 UTF-8 CSV 或 XLSX 表格。'
      : status(error, 422) ? columns.error ? '无法读取表格，请检查首行表头或下载模板。'
        : '无法生成预览，请检查列映射，并确认表头下方有客户资料。'
        : errorText(error);
  const results = new Map(confirm.data?.map((row) => [row.row, row.status]));
  const busy = columns.isPending || preview.isPending || confirm.isPending;
  return <Modal title="导入客户" open width={680} onCancel={close} footer={
    confirm.data ? <Button type="primary" onClick={close}>完成</Button> :
    preview.data ? <Space wrap>
      <Button disabled={confirm.isPending} onClick={() => { preview.reset(); confirm.reset(); }}>返回列映射</Button>
      <Button type="primary" loading={confirm.isPending} disabled={!preview.data.rows.some((row) => row.status === 'ready')}
        onClick={() => { if (preview.data) confirm.mutate(preview.data.id); }}>确认导入可用行</Button>
    </Space> :
    <Button type="primary" disabled={!columns.data} loading={preview.isPending} onClick={() => form.submit()}>预览导入</Button>
  }>
    {error && <Alert type="error" message={importError} />}
    {!confirm.data && <div className="file-field">
      <Space wrap>
        <Button href="/api/v1/customer-files/template?file_format=xlsx" download>下载 XLSX 模板</Button>
        <Button href="/api/v1/customer-files/template?file_format=csv" download>下载 CSV 模板</Button>
      </Space>
      <label htmlFor="customer-import-file">客户表格</label>
      <input id="customer-import-file" type="file" accept=".csv,.xlsx" disabled={busy} onChange={(event) => {
        const source = event.currentTarget.files?.item(0) ?? null;
        setFile(source); form.resetFields(); columns.reset(); preview.reset(); confirm.reset();
        if (source) columns.mutate(source);
      }} />
      <small>公司和市场必填。多个标签用分号分隔。CSV 使用 UTF-8，首行为表头，最多 500 行、2 MiB。</small>
    </div>}
    {columns.isPending && <p>正在读取表头…</p>}
    <Form form={form} layout="vertical" hidden={!columns.data || Boolean(preview.data)} onFinish={(values: Record<string, number>) => {
      if (file) preview.mutate({ source: file, values });
    }}>
      {Object.entries(fields).map(([key, label]) => <Form.Item key={key} name={key} label={label}
        rules={[{ required: key === 'company' || key === 'market' }]}>
        <Select allowClear options={columns.data?.map((title, index) => ({ value: index, label: `${index + 1}. ${title || '空标题'}` })) ?? []} />
      </Form.Item>)}
    </Form>
    {preview.data && <Table rowKey="row" dataSource={preview.data.rows} pagination={{ pageSize: 10, hideOnSinglePage: true }}
      columns={[
        { title: '表格行', dataIndex: 'row' },
        { title: '公司', render: (_, row) => row.data?.company ?? '—' },
        { title: '市场', render: (_, row) => row.data?.market ?? '—' },
        { title: '标签', render: (_, row) => row.data?.tags.join('、') || '—' },
        { title: confirm.data ? '导入结果' : '预览状态', render: (_, row) => labels[results.get(row.row) ?? row.status] + (row.possible_duplicate && !results.has(row.row) ? ' · 疑似重复，请核对' : '') },
      ]} />}
  </Modal>;
}
