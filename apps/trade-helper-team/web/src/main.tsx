import { Profile } from './profile';
import { useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { App as AntApp, Alert, Button, ConfigProvider, Spin } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BrowserRouter, NavLink, Navigate, Route, Routes } from 'react-router-dom';
import { accountSchema, api, errorText, status } from './api';
import { AccountEntry } from './entry';
import { Customers } from './customers';
import { Leads } from './leads';
import { Mail } from './mail';
import { Employees } from './employees';
import { AiConnection } from './ai-connection';
import { SystemStatus } from './system';
import { Help } from './help';
import { ResourceLibrary } from './resources';
import 'antd/dist/reset.css';
import './styles.css';

const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
const theme = { token: { colorPrimary: '#1D4ED8', colorText: '#172033', colorTextSecondary: '#526176',
  colorBorder: '#D8E0EA', colorTextPlaceholder: '#526176', colorSuccess: '#166534', borderRadius: 8, controlHeight: 36, fontSize: 14,
  fontFamily: 'system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif' } };

function Workspace() {
  const cache = useQueryClient();
  const { message } = AntApp.useApp();
  const identity = useQuery({
    queryKey: ['identity'],
    queryFn: async ({ signal }) => {
      try { return accountSchema.parse(await api.get('/api/v1/auth/me', { signal }).json()); }
      catch (error) { if (status(error, 401)) return null; throw error; }
    },
  });
  const logout = useMutation({
    mutationFn: async () => {
      try { await api.post('/api/v1/auth/logout'); }
      catch (error) { if (!status(error, 401)) throw error; }
    },
    onSuccess: async () => {
      await cache.cancelQueries();
      cache.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== 'identity' });
      cache.setQueryData(['identity'], null);
    },
    onError: (error) => { void message.error(errorText(error)); },
  });
  useEffect(() => {
    const expire = () => {
      cache.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== 'identity' });
      cache.setQueryData(['identity'], null);
    };
    window.addEventListener('session-expired', expire);
    return () => window.removeEventListener('session-expired', expire);
  }, [cache]);

  if (identity.isPending) return <main className="entry"><Spin aria-label="正在读取会话" /></main>;
  if (identity.isError) return <main className="entry"><Alert type="error" message={errorText(identity.error)}
    action={<Button onClick={() => void identity.refetch()}>重试</Button>} /></main>;
  const account = identity.data;
  if (!account) {
    return <Routes>
      <Route path="/setup" element={<AccountEntry key="setup" mode="setup" />} />
      <Route path="/reset" element={<AccountEntry key="reset" mode="reset" />} />
      <Route path="/login" element={<AccountEntry key="login" mode="login" />} />
      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>;
  }

  const admin = account.role === 'admin';
  const home = admin ? '/employees' : '/follow-ups';
  return <div className="workspace">
    <a className="skip" href="#main-content">跳至主要内容</a>
    <header className="topbar">
      <span className="wordmark">Trade Helper <span>团队版</span></span>
      <div className="session">{admin ? <span>{account.display_name}</span> :
        <NavLink to="/profile" aria-label="个人设置">{account.display_name}</NavLink>}<Button type="text"
        loading={logout.isPending} onClick={() => logout.mutate()}>退出登录</Button></div>
    </header>
    <nav className="sidebar" aria-label="工作区">
      {admin && <NavLink to="/employees">员工管理</NavLink>}
      {admin ? <><NavLink to="/customers">客户交接</NavLink><NavLink to="/leads">潜客研究</NavLink></> : <>
        <NavLink to="/follow-ups">今日跟进</NavLink>
        <NavLink to="/customers">客户</NavLink>
        <NavLink to="/mail">邮件</NavLink>
      </>}
      <NavLink to="/resources/public">公共资源</NavLink>
      {!admin && <NavLink to="/resources/private">个人资源</NavLink>}
      <NavLink to="/help">使用文档</NavLink>
      {admin && <><NavLink to="/system">系统状态</NavLink><NavLink to="/ai-connection">AI 连接</NavLink></>}
    </nav>
    <main id="main-content" className="content" tabIndex={-1}>
      <Routes>
        {admin && <Route path="/employees" element={<Employees />} />}
        <Route path="/help" element={<Help admin={admin} />} />
        <Route path="/customers" element={<Customers key="customers" admin={admin} />} />
        {admin && <Route path="/leads" element={<Leads />} />}
        {admin && <Route path="/system" element={<SystemStatus />} />}
        {admin && <Route path="/ai-connection" element={<AiConnection />} />}
        {!admin && <Route path="/profile" element={<Profile account={account} />} />}
        {!admin && <Route path="/mail" element={<Mail />} />}
        {!admin && <Route path="/follow-ups" element={<Customers key="due" admin={false} due />} />}
        <Route path="/resources/public" element={<ResourceLibrary key="public" visibility="public" editable={admin} />} />
        {!admin && <Route path="/resources/private" element={<ResourceLibrary key="private" visibility="private" editable />} />}
        <Route path="*" element={<Navigate to={home} replace />} />
      </Routes>
    </main>
  </div>;
}

const root = document.getElementById('root');
if (root) createRoot(root).render(
  <ConfigProvider locale={zhCN} theme={theme} button={{ autoInsertSpace: false }}><AntApp><BrowserRouter><QueryClientProvider client={client}>
    <Workspace />
  </QueryClientProvider></BrowserRouter></AntApp></ConfigProvider>,
);
