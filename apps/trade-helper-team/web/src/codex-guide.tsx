import { Alert, Button, Collapse, Space, Typography } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorText } from './api';
import { jobSchema } from './leads';

const checkPath = '/api/v1/assistant/connection-check';
const checkKey = ['codex-connection-check'];
const results = {
  queued: { type: 'info', message: '等待助手进程领取。若一直等待，请检查助手进程是否运行。' },
  running: { type: 'info', message: '正在连接 App Server 并请求一条测试回复…' },
  succeeded: { type: 'success', message: '连接通过。助手已完成 App Server 握手，并收到模型的测试回复。' },
  failed: { type: 'error', message: '连接失败。请确认 App Server 已启动，并核对 WebSocket 地址、连接令牌和 Codex 登录。' },
  cancelled: { type: 'warning', message: '测试已取消。' },
} as const;

const serverCommands = `codex login status
mkdir -p "$HOME/.trade-helper-codex-work"
bash ops/start-codex-app-server.sh ws://127.0.0.1:4500 "$HOME/.trade-helper-codex-work"`;

function Commands({ children }: { readonly children: string }) {
  return <pre className="codex-commands">{children}</pre>;
}

export function CodexGuide() {
  const client = useQueryClient();
  const check = useQuery({
    queryKey: checkKey,
    queryFn: async () => jobSchema.nullable().parse(await api.get(checkPath).json()),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'queued' || status === 'running' ? 2000 : false;
    },
  });
  const start = useMutation({
    mutationFn: async () => jobSchema.parse(await api.post(checkPath).json()),
    onSuccess: (job) => { client.setQueryData(checkKey, job); },
  });
  const cancel = useMutation({
    mutationFn: (id: string) => api.post(`/api/v1/assistant/jobs/${id}/cancel`),
    onSuccess: () => check.refetch(),
  });
  const job = check.data;
  const busy = job?.status === 'queued' || job?.status === 'running';
  const result = job ? results[job.status] : undefined;
  const message = job?.reason === 'connection_queue_timeout' ? '排队超时。请启动助手进程后重试。' :
    job?.reason === 'timeout' ? '请求模型超时。请核对部署账号和网络后重试。' : result?.message;
  const error = start.error ?? cancel.error ?? check.error;

  return <section className="mail-panel codex-guide" aria-labelledby="codex-guide-title">
    <Typography.Title id="codex-guide-title" level={2}>Codex App Server</Typography.Title>
    <Typography.Paragraph>通过 WebSocket 连接由部署者启动的 Codex App Server。</Typography.Paragraph>
    <Space wrap>
      <Button type="primary" loading={start.isPending} disabled={busy || check.isPending}
        onClick={() => start.mutate()}>测试连接</Button>
      {busy && job && <Button loading={cancel.isPending} onClick={() => cancel.mutate(job.id)}>取消测试</Button>}
    </Space>
    <p>会调用一次模型，使用固定测试内容，无需邮件或客户资料。</p>
    <div aria-live="polite">
      {error && <Alert type="error" message={errorText(error)} showIcon />}
      {!error && result && <Alert type={result.type} message={message} showIcon />}
      {!error && !job && !check.isPending && <p>尚未测试。</p>}
    </div>
    <Collapse items={[
      { key: 'start', label: '启动 Codex App Server', children: <>
        <p>在部署主机上使用专用 Codex 账号。登录后，从包含 ops 目录的安装包执行以下命令，并保持进程运行。</p>
        <Commands>{serverCommands}</Commands>
        <p>4500 是示例端口，可替换为可用端口。</p>
      </> },
      { key: 'config', label: '建立连接：地址与认证', children: <>
        <dl>
          <dt><code>TRADE_HELPER_CODEX_URL</code></dt><dd>同机原生部署用 <code>ws://127.0.0.1:4500</code>。跨主机或 Ubuntu Compose 部署用 worker 可访问的 <code>wss://</code> 地址。</dd>
          <dt><code>TRADE_HELPER_CODEX_MODEL</code></dt><dd>可选。指定当前 Codex 账号可用的模型标识。留空使用 App Server 默认模型。</dd>
          <dt><code>TRADE_HELPER_CODEX_TOKEN_FILE</code></dt><dd>可选的连接令牌文件。服务端启用 WebSocket 认证时填写，由 worker 读取文件。</dd>
        </dl>
        <p>macOS 在部署终端设置变量后重新执行 <code>./install.sh</code>。Ubuntu 写入安装生成的 <code>compose.env</code>，再用原 Compose 参数重建 Web 和 worker。配置完成后，点击「测试连接」。</p>
      </> },
    ]} />
  </section>;
}
