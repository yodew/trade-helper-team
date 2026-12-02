import { useState } from 'react';
import { Alert, Button, Form, Input, Modal, Popconfirm, Space, Table, Tag } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';
import { accountSchema, api, errorText, grantSchema } from './api';
import type { Account, AccountFields } from './api';

export function Employees() {
  const cache = useQueryClient();
  const [page, setPage] = useState(0);
  const [isCreating, setCreating] = useState(false);
  const [form] = Form.useForm<AccountFields>();
  const key = ['employees', page] as const;
  const employees = useQuery({
    queryKey: key, queryFn: async () => z.array(accountSchema).parse(await api.get('/api/v1/employees', {
      searchParams: { limit: 25, offset: page * 25 },
    }).json()),
  });
  const refresh = () => cache.invalidateQueries({ queryKey: ['employees'] });
  const create = useMutation({
    mutationFn: (fields: AccountFields) => api.post('/api/v1/employees', { json: fields }),
    onSuccess: async () => { setCreating(false); form.resetFields(); setPage(0); await refresh(); },
  });
  const change = useMutation({
    mutationFn: (account: Account) => api.patch(`/api/v1/employees/${account.id}/status`, {
      json: { is_active: !account.is_active },
    }),
    onSuccess: refresh,
  });
  const reset = useMutation({
    mutationFn: async (account: Account) => grantSchema.parse(
      await api.post(`/api/v1/employees/${account.id}/password-reset`).json(),
    ),
  });
  const error = change.error ?? reset.error;
  return <>
    <div className="page-heading"><h1>员工管理</h1><Button type="primary" onClick={() => { create.reset(); setCreating(true); }}>开通员工</Button></div>
    {employees.isError && <Alert type="error" showIcon message={errorText(employees.error)} action={<Button onClick={() => void employees.refetch()}>重试</Button>} />}
    {error && <Alert type="error" showIcon message={errorText(error)} />}
    <Table<Account> rowKey="id" dataSource={employees.data ?? []} loading={employees.isPending} pagination={false} scroll={{ x: 680 }}
      locale={{ emptyText: '暂无员工' }} columns={[
        { title: '姓名', dataIndex: 'display_name' }, { title: '登录名', dataIndex: 'login_name' },
        { title: '状态', render: (_, row) => <Tag color={row.is_active ? 'success' : 'default'}>{row.is_active ? '启用' : '已停用'}</Tag> },
        { title: '操作', render: (_, row) => <Space wrap>
          <Popconfirm title={row.is_active ? '停用该员工并撤销会话？' : '恢复该员工的登录权限？'} onConfirm={() => change.mutate(row)}>
            <Button disabled={change.isPending}>{row.is_active ? '停用' : '恢复'}</Button>
          </Popconfirm>
          <Button disabled={!row.is_active || reset.isPending} onClick={() => reset.mutate(row)}>签发重置令牌</Button>
        </Space> },
      ]} />
    <div className="pager"><Button disabled={page === 0 || employees.isPending} onClick={() => setPage(page - 1)}>上一页</Button>
      <Button disabled={(employees.data?.length ?? 0) < 25 || employees.isPending} onClick={() => setPage(page + 1)}>下一页</Button></div>
    <Modal title="开通员工" open={isCreating} onCancel={() => { setCreating(false); form.resetFields(); }}
      okText="开通" confirmLoading={create.isPending} onOk={() => form.submit()} mask={{ closable: false }}>
      {create.isError && <Alert type="error" message={errorText(create.error)} />}
      <Form form={form} layout="vertical" onFinish={(fields: AccountFields) => create.mutate(fields)}>
        <Form.Item label="姓名" name="display_name" rules={[{ required: true, whitespace: true, max: 150 }]}><Input /></Form.Item>
        <Form.Item label="登录名" name="login_name" rules={[{ required: true, pattern: /^[a-z0-9][a-z0-9_.-]{2,99}$/, message: '请输入 3–100 位小写字母、数字或 . _ -，首位须为字母或数字' }]}><Input autoComplete="off" /></Form.Item>
        <Form.Item label="初始密码" name="password" rules={[{ required: true, min: 8, max: 256 }]}><Input.Password autoComplete="new-password" /></Form.Item>
      </Form>
    </Modal>
    <Modal title="密码重置令牌" open={!!reset.data} onCancel={() => reset.reset()} footer={<Button type="primary" onClick={() => reset.reset()}>完成</Button>}>
      {reset.data && <><p>请通过私密渠道交给员工。有效期至 {new Date(reset.data.expires_at).toLocaleTimeString('zh-CN')}。</p>
        <Input readOnly value={reset.data.token} aria-label="密码重置令牌" /></>}
    </Modal>
  </>;
}
