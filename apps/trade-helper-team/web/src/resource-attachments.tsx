import { useRef, useState } from 'react';
import { Alert, Button, Checkbox, Input, Modal, Segmented, Select, Space, Table } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText, resourceSchema } from './api';
import { ResourceThumb } from './attachment-preview';
import type { Resource, Visibility } from './api';
import { categoryChoices, categoryName, fileSize, ResourcePager, useResourceCategories, useResourcePage } from './resource-catalog';

export const ATTACHMENT_LIMIT = 12;
const emptySelection: readonly string[] = [];

export function useSelectedResources(ids: readonly string[]) {
  return useQuery({
    queryKey: ['resource-metadata', ids], enabled: ids.length > 0,
    queryFn: async ({ signal }) => {
      const params = new URLSearchParams(ids.map((resourceId) => ['ids', resourceId]));
      return z.array(resourceSchema).parse(await api.get('/api/v1/resources/metadata', { signal, searchParams: params }).json());
    },
  });
}

function AttachmentPicker({ initial, close, confirm }: {
  readonly initial: readonly string[]; readonly close: () => void; readonly confirm: (ids: readonly string[]) => void;
}) {
  const [visibility, setVisibility] = useState<Visibility>('public');
  const [category, setCategory] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState(initial);
  const categories = useResourceCategories(visibility);
  const files = useResourcePage(visibility, category, search, page);
  const selectedFiles = useSelectedResources(selected);
  return <Modal title="从资源库选择附件" open width={760} onCancel={close} okText="确认选择"
    onOk={() => confirm(selected)}>
    <div className="resource-toolbar attachment-toolbar">
      <Segmented<Visibility> aria-label="附件资源库" value={visibility} options={[
        { value: 'public', label: '公共资源' }, { value: 'private', label: '个人资源' },
      ]} onChange={(next) => { setVisibility(next); setCategory(null); setPage(0); }} />
      <Select className="attachment-category" aria-label="附件分类" placeholder="全部分类" value={category ?? undefined}
        allowClear virtual={false} options={categoryChoices(categories.data ?? [], category).map(({ name, count }) =>
          ({ value: name, label: categories.data ? `${categoryName(name)}（${count}）` : categoryName(name) }))}
        onChange={(value) => { setCategory(value ?? null); setPage(0); }} />
      <Input.Search type="search" className="filters" aria-label="搜索附件" placeholder="搜索文件名或分类" allowClear maxLength={200}
        onSearch={(value) => { setSearch(value.trim()); setPage(0); }} />
    </div>
    {(files.isError || categories.isError) && <Alert type="error" message={errorText(files.error ?? categories.error)}
      action={<Button onClick={() => { void files.refetch(); void categories.refetch(); }}>重试</Button>} />}
    <p role="status">已选 {selected.length} / {ATTACHMENT_LIMIT} 个附件</p>
    {selectedFiles.data?.length === selected.length && selected.length > 0 &&
      <p>附件总大小 {fileSize(selectedFiles.data.reduce((sum, file) => sum + file.size_bytes, 0))}</p>}
    <Table<Resource> size="small" rowKey="id" pagination={false} tableLayout="fixed" loading={files.isPending}
      dataSource={files.data?.items ?? []} locale={{ emptyText: files.isError ? '无法读取资源' : '没有符合条件的资源' }}
      columns={[
        { title: '文件名', render: (_, row) => <div className="attachment-file">
          <ResourceThumb file={row} /><Checkbox checked={selected.includes(row.id)}
          disabled={selected.length >= ATTACHMENT_LIMIT && !selected.includes(row.id)}
          onChange={(event) => setSelected((ids) => event.target.checked
            ? [...ids, row.id] : ids.filter((id) => id !== row.id))}>{row.name}</Checkbox></div> },
        { title: '分类', width: '25%', ellipsis: true, render: (_, row) => categoryName(row.category) },
        { title: '大小', width: 86, render: (_, row) => fileSize(row.size_bytes) },
      ]} />
    <ResourcePager page={page} hasMore={files.data?.hasMore ?? false} pending={files.isPending} change={setPage} />
  </Modal>;
}

export function ResourceAttachments({ id, value = emptySelection, onChange, disabled }: {
  readonly id?: string; readonly value?: readonly string[]; readonly onChange?: (ids: readonly string[]) => void;
  readonly disabled?: boolean;
}) {
  const [picking, setPicking] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const metadata = useSelectedResources(value);
  const resources = new Map<string, Resource>(metadata.data?.map((file) => [file.id, file]));
  const total = (metadata.data ?? []).reduce((sum, file) => sum + file.size_bytes, 0);
  function closePicker() {
    setPicking(false);
    requestAnimationFrame(() => trigger.current?.focus());
  }
  return <div className="attachment-selection">
    <Space wrap>
      <Button ref={trigger} {...(id ? { id } : {})} aria-label="从资源库选择"
        disabled={disabled ?? false} onClick={() => setPicking(true)}>从资源库选择</Button>
      <span>{value.length} / {ATTACHMENT_LIMIT} 个附件
        {value.length > 0 && metadata.data?.length === value.length ? ` · ${fileSize(total)}` : ''}</span>
    </Space>
    {metadata.isError && <Alert type="error" message="无法读取附件资料"
      action={<Button onClick={() => void metadata.refetch()}>重试</Button>} />}
    {value.length > 0 && <ul>
      {value.map((resourceId, index) => {
        const file = resources.get(resourceId);
        const name = file?.name ?? (metadata.isSuccess ? `附件 ${index + 1} 已不可用` : `附件 ${index + 1}`);
        return <li key={resourceId}>
          <div className="attachment-file">{file && <ResourceThumb file={file} />}
            <span>{name}{file && <small> · {file.visibility === 'public' ? '公共资源' : '个人资源'}</small>}</span>
          </div>
          <Button type="link" disabled={!!disabled} aria-label={`移除 ${name}`}
            onClick={() => onChange?.(value.filter((item) => item !== resourceId))}>移除</Button>
        </li>;
      })}
    </ul>}
    {picking && <AttachmentPicker initial={value} close={closePicker} confirm={(next) => {
      onChange?.(next); closePicker();
    }} />}
  </div>;
}

export function SelectedFiles({ids, metadata, compact = false, remove, disabled = false}: {
  ids: readonly string[]; metadata: ReturnType<typeof useSelectedResources>; compact?: boolean;
  remove?: (id: string) => void; disabled?: boolean;
}) {
  const visible = compact ? ids.slice(0, 2) : ids;
  if (!ids.length) return null;
  return <div className={compact ? 'attachment-strip' : 'attachment-cards'}>
    {visible.map(id => {
      const file = metadata.data?.find(item => item.id === id);
      if (!file) return <small key={id}>{metadata.isPending ? '加载中' : '不可用'}</small>;
      return <div className="attachment-file" key={file.id}>
        <ResourceThumb file={file} />
        {!compact && <span>{file.name}{file.description && <small>{file.description}</small>}</span>}
        {remove && <Button type="link" disabled={disabled} aria-label={`移除 ${file.name}`} onClick={() => remove(id)}>移除</Button>}
      </div>;
    })}
    {compact && ids.length > visible.length && <small>+{ids.length - visible.length}</small>}
  </div>;
}
