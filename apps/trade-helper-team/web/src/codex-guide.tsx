import { Alert, Button, Collapse, Space, Typography } from 'antd';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, errorText } from './api';
import { effortLabel } from './reasoning-effort';
import { jobSchema } from './job-console';

const checkPath = '/api/v1/assistant/connection-check';
const checkKey = ['codex-connection-check'];
const results = {
  queued: { type: 'info', message: '等待助手进程领取。若一直等待，请检查助手进程是否运行。' },
  running: { type: 'info', message: '正在连接 App Server 并请求一条测试回复…' },
  succeeded: { type: 'success', message: '连接通过。助手已完成 App Server 握手，并收到模型的测试回复。' },
  failed: { type: 'error', message: '连接失败。请确认 App Server 已启动，并核对 WebSocket 地址、连接令牌和 Codex 登录。' },
  cancelled: { type: 'warning', message: '测试已取消。' },
} as const;

const commandsFor = (address: string) => `codex login status
mkdir -p "$HOME/.trade-helper-codex-work"
bash ops/start-codex-app-server.sh ${address} "$HOME/.trade-helper-codex-work"`;

function Commands({ children }: { readonly children: string }) {
  return <pre className="codex-commands">{children}</pre>;
}

export function CodexGuide({ endpoint }: { readonly endpoint: string | null }) {
  const local = endpoint?.startsWith('ws://127.0.0.1:') ? new URL(endpoint).origin : null;
  const example = local ?? 'ws://127.0.0.1:4500';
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
    <p>使用固定内容测试模型回复，无需邮件或客户资料。公开搜索需在「潜客研究」中单独验证。</p>
    <div aria-live="polite">
      {error && <Alert type="error" message={errorText(error)} showIcon />}
      {!error && result && <Alert type={result.type} message={message} showIcon
        description={job && !busy ? <span>上次测试提交于 {new Date(job.created_at).toLocaleString('zh-CN')}
          {job.actual_model && <> · 实际模型 <strong>{job.actual_model}</strong></>}
          {' · 请求档位 '}{job.requested_effort ? effortLabel(job.requested_effort) : '跟随默认'}
        </span> : undefined} />}
      {!error && !job && !check.isPending && <p>尚未测试。</p>}
    </div>
    <Collapse items={[
      { key: 'start', label: '启动 Codex App Server', children: <>
        <p>在部署主机上使用专用 Codex 账号。登录后，从包含 ops 目录的安装包执行以下命令，并保持进程运行。</p>
        <Commands>{commandsFor(example)}</Commands>
        <p>{local ? '示例沿用当前本机地址。已运行的服务无需重复启动。' : '4500 是示例端口，请采用部署主机实际监听的端口。'} 使用认证时，需在命令末尾追加原令牌文件路径。</p>
      </> },
      { key: 'config', label: '建立连接：地址与认证', children: <>
        <dl>
          <dt><code>TRADE_HELPER_CODEX_URL</code></dt><dd>同机原生部署用 <code>{example}</code>。跨主机或 Ubuntu Compose 部署用 Web 和 worker 均可访问的 <code>wss://</code> 地址。</dd>
          <dt><code>TRADE_HELPER_CODEX_MODEL</code></dt><dd>可选的部署默认模型。团队未指定模型时使用该值，留空跟随 App Server。</dd>
          <dt><code>TRADE_HELPER_CODEX_TOKEN_FILE</code></dt><dd>可选的连接令牌文件。服务端启用 WebSocket 认证时填写，由 Web 和 worker 在服务端读取。</dd>
        </dl>
        <p>macOS 在部署终端设置变量后重新执行 <code>./install.sh</code>。Ubuntu 写入安装生成的 <code>compose.env</code>，再用原 Compose 参数重建 Web 和 worker。配置完成后，点击「测试连接」。</p>
      </> },
    ]} />
  </section>;
}
