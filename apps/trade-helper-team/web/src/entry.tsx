import { useState } from 'react';
import { Alert, Button, Form, Input } from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { accountSchema, api, errorText } from './api';

type Fields = { readonly login_name?: string; readonly display_name?: string; readonly password: string; readonly token?: string };
type Mode = 'login' | 'setup' | 'reset';
const titles = { login: '登录工作区', setup: '初始化管理员', reset: '重置密码' } as const;
const authUrls = { login: '/api/v1/auth/login', setup: '/api/v1/setup/admin', reset: '/api/v1/auth/password-reset' } as const;

export function AccountEntry({ mode }: { readonly mode: Mode }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const cache = useQueryClient();
  const navigate = useNavigate();
  const [form] = Form.useForm<Fields>();
  async function submit(fields: Fields) {
    setBusy(true);
    setError('');
    try {
      const response = await api.post(authUrls[mode], { json: fields });
      form.resetFields();
      if (mode === 'login') {
        const identity = accountSchema.parse(await response.json());
        cache.setQueryData(['identity'], identity);
        navigate(identity.role === 'admin' ? '/employees' : '/follow-ups', { replace: true });
      } else {
        navigate('/login', { replace: true });
      }
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  }
  return <main className="entry">
    <section className="entry-panel" aria-labelledby="entry-title">
      <div className="wordmark">Trade Helper <span>团队版</span></div>
      <h1 id="entry-title">{titles[mode]}</h1>
      {error && <Alert showIcon type="error" message={error} />}
      <Form form={form} layout="vertical" requiredMark={false} onFinish={(fields: Fields) => void submit(fields)}>
        {mode !== 'login' && <Form.Item label="一次性令牌" name="token" rules={[{ required: true }]}><Input.Password autoComplete="off" /></Form.Item>}
        {mode !== 'reset' && <Form.Item label="登录名" name="login_name" rules={[{ required: true, pattern: /^[a-z0-9][a-z0-9_.-]{2,99}$/ }]}>
          <Input autoComplete="username" autoCapitalize="none" />
        </Form.Item>}
        {mode === 'setup' && <Form.Item label="显示名称" name="display_name" rules={[{ required: true }, { max: 150 }]}><Input /></Form.Item>}
        <Form.Item label={mode === 'login' ? '密码' : '新密码'} name="password" rules={[{ required: true, min: 8, max: 256 }]}>
          <Input.Password autoComplete={mode === 'login' ? 'current-password' : 'new-password'} />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={busy} block>{mode === 'login' ? '登录' : '确认'}</Button>
      </Form>
      <div className="entry-links">{mode === 'login' ? <Link to="/reset">有重置令牌？</Link> : <Link to="/login">返回登录</Link>}</div>
    </section>
  </main>;
}
