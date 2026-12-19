import { useState } from 'react';
import { Alert, AutoComplete, Button, Checkbox, Form, Input, Modal, Popconfirm, Segmented, Space, Spin, Table } from 'antd';
import { useMutation } from '@tanstack/react-query';
import { api, errorText } from './api';
import { ResourceFileInput, UploadProgress, useResourceUpload } from './resource-upload';
import type { Resource, Visibility } from './api';
import { categoryChoices, categoryName, fileSize, ResourcePager, useRefreshResources, useResourceCategories, useResourcePage } from './resource-catalog';

type Fields = { readonly name: string; readonly category?: string; readonly description?: string };
type Editor = { readonly mode: 'new' } | { readonly mode: 'edit' | 'replace'; readonly resource: Resource };

export function ResourceLibrary({ visibility, editable }: { readonly visibility: Visibility; readonly editable: boolean }) {
  const [view, setView] = useState<'grid' | 'list'>('grid');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [category, setCategory] = useState<string | null>(null);
  const [selection, setSelection] = useState<readonly string[]>([]);
  const [moving, setMoving] = useState(false);
  const [targetCategory, setTargetCategory] = useState('');
  const [editor, setEditor] = useState<Editor | null>(null);
  const [uploaded, setUploaded] = useState(0);
  const [files, setFiles] = useState<File[]>([]);
  const upload = useResourceUpload(visibility);
  const multiple = files.length > 1;
  const [form] = Form.useForm<Fields>();
  const title = visibility === 'public' ? '公共资源' : '个人资源';
  const resources = useResourcePage(visibility, category, search, page);
  const categories = useResourceCategories(visibility);
  const refresh = useRefreshResources(visibility);
  const options = (categories.data ?? []).filter(({ name }) => name).map(({ name }) => ({ value: name }));
  const rows = resources.data?.items ?? [];
  const empty = search ? '没有符合条件的资源' : category === null ? '暂无资源' : '此分类暂无资源';
  function closeEditor() {
    setEditor(null);
    setFiles([]);
    upload.reset();
  }
  const save = useMutation({
    mutationFn: async (fields: Fields) => {
      if (!editor) return;
      if (editor.mode === 'edit') {
        await api.patch(`/api/v1/resources/${editor.resource.id}`, { json: fields });
        await refresh();
      } else {
        const result = await upload.run(upload.failed.length ? upload.failed : files, {
          ...(!multiple && { name: fields.name }), category: fields.category ?? '', description: fields.description ?? '',
          ...(editor.mode === 'replace' && { replaces: editor.resource.id }),
        });
        if (!result || result.failed.length) return;
        if (editor.mode === 'new') setUploaded(files.length);
      }
      setPage(0);
      setSelection([]);
      closeEditor();
    },
  });
  const archive = useMutation({
    mutationFn: (resource: Resource) => api.delete(`/api/v1/resources/${resource.id}`),
    onSuccess: async (_, resource) => {
      setSelection((ids) => ids.filter((id) => id !== resource.id));
      if (rows.length === 1 && page > 0) setPage(page - 1);
      await refresh();
    },
  });
  const move = useMutation({
    mutationFn: () => api.patch('/api/v1/resources/categories', {
      json: { visibility, ids: selection, category: targetCategory.trim() },
    }),
    onSuccess: async () => { setMoving(false); setSelection([]); setPage(0); await refresh(); },
  });
  function open(next: Editor) {
    save.reset();
    setUploaded(0);
    setFiles([]);
    upload.reset();
    form.resetFields();
    form.setFieldsValue(next.mode === 'new' ? { category: category ?? '' }
      : { name: next.resource.name, category: next.resource.category, description: next.resource.description });
    setEditor(next);
  }
  function showCategory(next: string | null) {
    setCategory(next);
    setPage(0);
    setSelection([]);
  }
  const actions = (row: Resource) => <Space wrap>
          <Button href={`/api/v1/resources/${row.id}/file`} download>下载</Button>
          {editable && <>
            <Button onClick={() => open({ mode: 'edit', resource: row })}>编辑</Button>
            {visibility === 'public' && <Button onClick={() => open({ mode: 'replace', resource: row })}>替换</Button>}
            <Popconfirm title="将资源从列表中移除？" onConfirm={() => archive.mutate(row)}><Button disabled={archive.isPending}>归档</Button></Popconfirm>
          </>}
        </Space>;
  return <>
    <div className="page-heading"><h1>{title}</h1>{editable && <Button type="primary" onClick={() => open({ mode: 'new' })}>上传资源</Button>}</div>
    <div className="resource-browser">
      <nav className="resource-categories" aria-label="资源分类">
        <Button type="text" aria-pressed={category === null} onClick={() => showCategory(null)}>
          <span>全部</span><span>{categories.data?.reduce((total, item) => total + item.count, 0)}</span>
        </Button>
        {categoryChoices(categories.data ?? [], category).map(({ name, count }) => <Button type="text" key={name}
          aria-pressed={category === name} onClick={() => showCategory(name)} title={categoryName(name)}>
          <span>{categoryName(name)}</span><span>{categories.data ? count : ''}</span>
        </Button>)}
        {categories.isError && <Button onClick={() => void categories.refetch()}>重试读取分类</Button>}
      </nav>
      <section className="resource-results" aria-label={category === null ? '全部资源' : categoryName(category)}>
        <div className="resource-toolbar"><Input.Search className="filters" aria-label="搜索资源" placeholder="按文件名或分类搜索" maxLength={200} allowClear
          onSearch={(value) => { setSearch(value.trim()); setPage(0); setSelection([]); }} />
          <Segmented<'grid' | 'list'> aria-label="资源视图" options={[{ label: '网格', value: 'grid' }, { label: '列表', value: 'list' }]} value={view} onChange={setView} />
          {editable && <Button disabled={!selection.length || selection.length > 100} onClick={() => {
            move.reset(); setTargetCategory(''); setMoving(true);
          }}>批量改分类{selection.length ? `（${selection.length}）` : ''}</Button>}
        </div>
        {!!uploaded && <Alert type="success" showIcon closable onClose={() => setUploaded(0)}
          message={`已上传 ${uploaded} 个资源，可按文件名或分类查找。`} />}
        {selection.length > 100 && <Alert type="warning" message="每次最多选择 100 个资源。" />}
        {resources.isError && <Alert type="error" showIcon message={errorText(resources.error)} action={<Button onClick={() => void resources.refetch()}>重试</Button>} />}
        {archive.isError && <Alert type="error" showIcon message={errorText(archive.error)} />}
        {view === 'grid' ? (
          resources.isPending ? <Spin aria-label="正在读取资源" /> :
          rows.length ? <ul className="resource-grid">
            {rows.map((row) => <li key={row.id} className="resource-card">
              <div className="resource-cover">{row.media_type.startsWith('image/') ?
                <img src={`/api/v1/resources/${row.id}/file?preview=true`} alt="" loading="lazy" /> :
                <span>PDF</span>}</div>
              <div className="resource-card-content">
                {editable ? <Checkbox checked={selection.includes(row.id)} onChange={(event) => {
                  setSelection((ids) => event.target.checked ? [...ids, row.id] : ids.filter((id) => id !== row.id));
                }}>{row.name}</Checkbox> : <strong>{row.name}</strong>}
                <span className="resource-category">{categoryName(row.category)}</span>
                {row.description && <span className="resource-description" title={row.description}>{row.description}</span>}
                {actions(row)}
              </div>
            </li>)}
          </ul> : !resources.isError && <div className="empty-panel">{empty}</div>
        ) : <Table<Resource> rowKey="id" dataSource={rows} loading={resources.isPending} pagination={false}
          {...(editable ? { rowSelection: { selectedRowKeys: [...selection], preserveSelectedRowKeys: true,
            onChange: (ids: readonly React.Key[]) => setSelection(ids.map(String)) } } : {})}
          locale={{ emptyText: empty }} scroll={{ x: editable ? 680 : 440 }} columns={[
            { title: '文件名', dataIndex: 'name', className: 'resource-name' },
            { title: '分类', render: (_, row) => categoryName(row.category) },
          { title: '描述', ellipsis: true, render: (_, row) => row.description || '—' },
            { title: '大小', render: (_, row) => fileSize(row.size_bytes) },
            { title: '操作', render: (_, row) => actions(row) },
          ]} />}
        <ResourcePager page={page} hasMore={resources.data?.hasMore ?? false} pending={resources.isPending} change={setPage} />
      </section>
    </div>
    <Modal title={editor?.mode === 'edit' ? '编辑资源' : editor?.mode === 'replace' ? '替换资源' : '上传资源'}
      open={!!editor} onCancel={() => { if (!save.isPending) closeEditor(); }} onOk={() => form.submit()}
      okText={upload.failed.length ? '仅重试失败项' : '保存'} cancelText={upload.failed.length ? '关闭' : '取消'}
      okButtonProps={{ disabled: editor?.mode !== 'edit' && !files.length }} confirmLoading={save.isPending}
      cancelButtonProps={{ disabled: save.isPending }} closable={!save.isPending} forceRender mask={{ closable: false }}>
      {save.isError && <Alert type="error" message={errorText(save.error)} />}
      <Form form={form} layout="vertical" disabled={save.isPending} onFinish={(fields: Fields) => {
        if (!save.isPending) save.mutate(fields);
      }}>
        {editor && editor.mode !== 'edit' && <div className="file-field">
          <ResourceFileInput id="resource-file" label="文件" multiple={editor.mode === 'new'}
            disabled={save.isPending} select={selected => {
              upload.reset();
              setFiles(selected);
              if (editor.mode === 'new') form.setFieldValue('name', selected.length === 1 ? selected[0]?.name : '');
            }} />
          <small>{editor.mode === 'new' && '可多选 · '}PNG、JPEG 或 PDF，每个最大 20 MiB</small>
          {multiple && <small>共 {files.length} 个文件，保留各自文件名，统一使用下方分类和描述。</small>}
          {!upload.progress.total && !!files.length && <ul className="upload-files">
            {files.map((file, index) => <li key={index}>{file.name} · {fileSize(file.size)}</li>)}
          </ul>}
          <UploadProgress progress={upload.progress} />
        </div>}
        {!multiple && <Form.Item label="文件名" name="name" rules={[{ required: true, whitespace: true, max: 200, pattern: /^[^/\\]+$/ }]}><Input /></Form.Item>}
        <Form.Item label="分类" name="category" rules={[{ max: 80 }]}>
          <AutoComplete options={options} allowClear placeholder="选择已有分类或输入新分类"><Input maxLength={80} /></AutoComplete>
        </Form.Item>
        <Form.Item label="描述" name="description" rules={[{ max: 1000 }]}
          extra="可填写已确认的型号、材质和用途。助手生成邮件时会参考描述和附件内容。">
          <Input.TextArea rows={3} maxLength={1000} showCount />
        </Form.Item>
      </Form>
    </Modal>
    <Modal title="批量改分类" open={moving} onCancel={() => { if (!move.isPending) setMoving(false); }}
      onOk={() => move.mutate()} confirmLoading={move.isPending} okText="保存分类"
      okButtonProps={{ disabled: !selection.length || selection.length > 100 }}>
      {move.isError && <Alert type="error" message={errorText(move.error)} />}
      <p>修改所选 {selection.length} 个资源的分类。留空归为未分类。</p>
      <AutoComplete value={targetCategory} onChange={setTargetCategory} options={options} allowClear>
        <Input aria-label="目标分类" maxLength={80} placeholder="选择已有分类或输入新分类" />
      </AutoComplete>
    </Modal>
  </>;
}
