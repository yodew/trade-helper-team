import { useState } from 'react';
import { Alert, Button, Descriptions, Modal, Progress, Segmented, Table, Tag, Typography } from 'antd';
import { useMutation, useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { api, errorText, status as httpStatus } from './api';

const worker = z.object({ name: z.string(), last_seen: z.string() });
const history = z.object({
  temporary_bytes: z.number().nullable(), log_bytes: z.number().nullable(), snapshot_bytes: z.number().nullable(),
  day: z.string(), data_bytes: z.number(), data_free: z.number(),
  backup_bytes: z.number().nullable(), backup_free: z.number().nullable(), sampled_at: z.string(),
});
const employee = z.object({
  id: z.uuid(), display_name: z.string(), is_active: z.boolean(), resource_count: z.number(), bytes_used: z.number(), weekly_growth_bytes: z.number().nullable(),
});
const lanSchema = z.object({
  bound_ip:z.string().nullable(), current_ip:z.string().nullable(), interface:z.string().nullable(),
  proposed_url:z.string().nullable(), notice:z.string().nullable(),
});
type Lan = z.infer<typeof lanSchema>;
const schema = z.object({
  version:z.string(),
  lan:lanSchema.nullish(),
  external_login_url: z.string().nullable(),
  sustained_memory_pressure: z.boolean(),
  volume_online: z.boolean(), disk_warning_percent: z.number(), disk_critical_percent: z.number(),
  swap_used_bytes: z.number(), host_booted_at: z.string(), last_inbox_success_at: z.string().nullable(),
  last_ai_check_at: z.string().nullable(), last_ai_check_status: z.string().nullable(),
  volume_total: z.number(), volume_free: z.number(), memory_percent: z.number(), cpu_percent: z.number(),
  delivery_paused: z.boolean(), queued_deliveries: z.number(), uncertain_deliveries: z.number(),
  assistant_queued: z.number(), assistant_runtime_configured: z.boolean(), workers: z.array(worker),
  backup_volume: z.object({ online: z.boolean(), total_bytes: z.number(), free_bytes: z.number() }),
  history: z.array(history), employee_usage: z.array(employee),
  storage: z.object({ database_bytes: z.number(), public_bytes: z.number(), private_bytes: z.number(), incoming_attachment_bytes: z.number(), outgoing_attachment_bytes: z.number() }),
  latest_backup: z.object({ snapshot: z.string(), action: z.string(), completed_at: z.string() }).nullable(),
  latest_verified_backup_at: z.string().nullable(),
  latest_daily_backup_at: z.string().nullable(), latest_daily_action: z.string().nullable(),
  mailbox_failures: z.number(), repeated_mailbox_failures: z.number(), oldest_queued_at: z.string().nullable(),
});
const volumeLabel = (bytes: number | null | undefined) => bytes == null ? '未采集' : gib(bytes);
const gib = (bytes: number) => `${(bytes / 1024 ** 3).toFixed(1)} GiB`;

function AccessPanel({url, lan, refresh}: {
  url:string | null; lan:Lan | null | undefined; refresh:() => Promise<unknown>;
}) {
  const [pending, setPending] = useState<Lan | null>(null);
  const update = useMutation({
    mutationFn: async (target: Lan) => lanSchema.parse(await api.post('/api/v1/system/refresh-access', {
      json:{bound_ip:target.bound_ip, current_ip:target.current_ip},
    }).json()),
    onSettled: async () => { setPending(null); await refresh(); },
  });
  const changed = !!lan && lan.bound_ip !== lan.current_ip;
  const ready = !!url && !changed && !lan?.notice && !update.isPending;
  return <section className="mail-panel access-panel" aria-labelledby="access-title">
    <div className="access-heading">
      <h2 id="access-title">外部访问地址</h2>
      {lan && <Button type={changed ? 'primary' : 'default'} loading={update.isPending}
        disabled={!lan.current_ip || !!lan.notice}
        onClick={() => { update.reset(); setPending(lan); }}>刷新访问地址</Button>}
    </div>
    {url ? ready
      ? <Typography.Text copyable={{text:url, tooltips:['复制登录地址', '已复制']}}>
          <a href={url}>{url}</a>
        </Typography.Text>
      : <span className="muted-text">原登录地址　{url}</span>
      : <strong>未配置外部访问地址</strong>}
    {lan && <div className="access-addresses">
      <span>代理绑定 <code>{lan.bound_ip ?? '未绑定'}</code></span>
      <span>当前网卡{lan.interface && ' · ' + lan.interface} <code>{lan.current_ip ?? '待确认'}</code></span>
    </div>}
    {update.isPending && <p role="status">正在核对网卡、HTTPS 证书和登录页…</p>}
    {update.isError && <Alert showIcon type="error" message={httpStatus(update.error,409)
      ? '网络状态已变化或正在刷新，请核对最新地址后再试。'
      : '无法验证新入口，请在部署机检查网卡、代理和证书后重试。'} />}
    {lan?.notice ? <Alert showIcon type="warning" message={lan.notice} />
      : changed && !update.isPending && <Alert type="warning" showIcon
        message="检测到局域网地址变化" description="旧地址可能已失效。确认已连接可信办公网后，请刷新访问地址。" />}
    {update.isSuccess && ready && update.data.proposed_url === url &&
      <Alert type="success" showIcon message="已通过本机 HTTPS 和登录页验证，请在员工设备上确认访问。" />}
    {ready && <p>员工连接办公局域网后使用此地址登录。首次使用前，请在员工设备上核对并信任团队根证书。</p>}
    {!url && !lan && <p>请部署人员核对办公网卡、HTTPS 监听和证书，再从员工设备验证登录。</p>}
    {(!url || changed || lan?.notice) && ['localhost','127.0.0.1','[::1]'].includes(window.location.hostname) &&
      <p>仅本机登录 <a href="/login">{window.location.origin}/login</a></p>}
    <Modal title="确认刷新访问地址" open={!!pending} okText="确认刷新" cancelText="取消"
      confirmLoading={update.isPending} onCancel={() => { if (!update.isPending) setPending(null); }}
      onOk={() => { if (pending && !update.isPending) update.mutate(pending); }}>
      <p>请确认当前网络是可信办公网。刷新后，同一局域网的设备可通过以下地址访问团队版。</p>
      <strong>{pending?.proposed_url}</strong>
      <p>监听网卡 {pending?.interface} · {pending?.current_ip}</p>
      <p>切换后旧链接可能失效。数据库、邮件任务和 AI 任务会继续运行。</p>
    </Modal>
  </section>;
}

export function SystemStatus() {
  const [days, setDays] = useState<7 | 30>(7);
  const status = useQuery({ queryKey: ['system-status'], refetchInterval: 15000, queryFn: async () =>
    schema.parse(await api.get('/api/v1/system', {cache:'no-store'}).json()) });
  const data = status.data;
  const free = data && data.volume_total ? (100 * data.volume_free / data.volume_total) : 0;
  return <>
    <div className="page-heading"><h1>系统状态</h1>{data && <span className="muted-text">团队版 v{data.version}</span>}<Button onClick={() => void status.refetch()} loading={status.isFetching}>刷新</Button></div>
    {status.isPending && <p>正在读取系统状态…</p>}
    {status.isError && <Alert type="error" message={errorText(status.error)} />}
    {data && <>
      <AccessPanel url={data.external_login_url} lan={data.lan} refresh={status.refetch} />
      {!data.volume_online && <Alert type="error" message="数据卷离线" />}
      {data.volume_online && free < data.disk_warning_percent &&
        <Alert type={free < data.disk_critical_percent ? 'error' : 'warning'} message="数据卷可用空间不足" />}
      {!data.backup_volume.online && <Alert type="warning" message="备份卷未配置或离线" />}
      {data.sustained_memory_pressure && <Alert type="warning" message="运行环境内存使用率持续超过 90%。" />}
      {data.delivery_paused && <Alert type="warning" message="投递已暂停，核实恢复前的作业后在部署主机恢复队列。" />}
      {data.repeated_mailbox_failures > 0 &&
        <Alert type="warning" message={`${data.repeated_mailbox_failures} 个邮箱连续 3 次或以上同步失败`} />}
      {data.oldest_queued_at && Date.now()-Date.parse(data.oldest_queued_at)>30*60_000 &&
        <Alert type="warning" message="存在到期超过 30 分钟的邮件，请检查发件箱、邮箱限额和后台进程。" />}
      {data.latest_daily_action === 'daily_failed' &&
        <Alert type="error" message="自动备份失败，旧备份已保留。服务将在 15 分钟后重试，请检查备份目录、可用空间和日志。" />}
      {data.latest_daily_action === 'cleanup_failed' &&
        <Alert type="warning" message="新备份已校验，清理旧备份时遇到异常。请检查自动备份日志。" />}
      {data.latest_daily_action !== 'daily_failed' && (!data.latest_daily_backup_at ||
        Date.now()-Date.parse(data.latest_daily_backup_at)>26*3_600_000) &&
        <Alert type="warning" message="最近 26 小时没有已验证的自动备份，请检查备份服务。首次安装请等待首份备份完成。" />}
      <section className="mail-panel">
        <Descriptions column={{ xs: 1, sm: 2 }} items={[
          { key: 'disk', label: '数据卷', children: <div><div>可用 {gib(data.volume_free)} / 总共 {gib(data.volume_total)}</div>
            <Progress percent={Math.round(100 - free)} size="small" /></div> },
          { key: 'cpu', label: '运行环境 CPU', children: `${data.cpu_percent}%` },
          { key: 'memory', label: '运行环境内存', children: `${data.memory_percent}%` },
          { key: 'swap', label: '交换空间已用', children: gib(data.swap_used_bytes) },
          { key: 'boot', label: '主机启动时间', children: new Date(data.host_booted_at).toLocaleString('zh-CN') },
          { key: 'ready', label: 'Web 与数据库', children: '在线' },
          { key: 'inbox-last', label: '最近收件成功', children: data.last_inbox_success_at ?
            new Date(data.last_inbox_success_at).toLocaleString('zh-CN') : '暂无记录' },
          { key: 'ai', label: 'AI 最近连接测试', children: data.last_ai_check_at ?
            <span>{({succeeded:'成功',failed:'失败',queued:'排队',running:'执行中',cancelled:'已取消'} as Record<string,string>)[data.last_ai_check_status ?? ''] ?? '暂无结果'}
              {' · '}{new Date(data.last_ai_check_at).toLocaleString('zh-CN')}</span> : data.assistant_runtime_configured ? '待测试' : '未配置' },
          { key: 'queued', label: '待投递', children: data.queued_deliveries },
          { key: 'uncertain', label: '邮件待核实', children: data.uncertain_deliveries },
          { key: 'assistant', label: '助手待处理', children: data.assistant_queued },
          { key: 'backup', label: '备份卷', children: data.backup_volume.online ? `可用 ${gib(data.backup_volume.free_bytes)} / 总共 ${gib(data.backup_volume.total_bytes)}` : '未配置或离线' },
          { key: 'daily-plan', label: '自动备份', children: '北京时间每天 03:00 · 保留最近 14 个成功备份日' },
          { key: 'daily-latest', label: '最近自动备份', children: data.latest_daily_backup_at ?
            `${new Date(data.latest_daily_backup_at).toLocaleString('zh-CN')} · 已校验` : '暂无成功记录' },
          { key: 'backup-check', label: '最近备份或恢复', children: data.latest_backup ?
            `${new Date(data.latest_backup.completed_at).toLocaleString('zh-CN')} · ${data.latest_backup.action === 'restored' ? '已验证并恢复' : '已验证备份'}` : '暂无成功记录' },
          { key: 'mailbox-issues', label: '收件同步异常', children: data.mailbox_failures },
          { key: 'queue-age', label: '最早到期待投递', children: data.oldest_queued_at ? new Date(data.oldest_queued_at).toLocaleString('zh-CN') : '—' },
        ]} />
      </section>
      <h2>应用存储</h2>
      <Descriptions column={{ xs: 1, sm: 2 }} items={[
        { key: 'database', label: '数据库', children: gib(data.storage.database_bytes) },
        { key: 'public', label: '公共资源', children: gib(data.storage.public_bytes) },
        { key: 'private', label: '个人资源', children: gib(data.storage.private_bytes) },
        { key: 'incoming', label: '接收的邮件附件', children: gib(data.storage.incoming_attachment_bytes) },
        { key: 'temporary', label: '上传临时文件', children: volumeLabel(data.history[0]?.temporary_bytes) },
        { key: 'log', label: '应用日志', children: volumeLabel(data.history[0]?.log_bytes) },
        { key: 'snapshots', label: '本地备份文件', children: volumeLabel(data.history[0]?.snapshot_bytes) },
        { key: 'outgoing', label: '发件附件引用（去重）', children: gib(data.storage.outgoing_attachment_bytes) },
      ]} />
      <h2>员工资源用量</h2>
      <Table<z.infer<typeof employee>> rowKey="id" dataSource={data.employee_usage} pagination={{ pageSize: 10 }} columns={[
        { title: '员工', render: (_, row) => row.display_name + (row.is_active ? '' : ' · 已停用') },
        { title: '文件数', dataIndex: 'resource_count' },
        { title: '用量', render: (_, row) => gib(row.bytes_used), sorter: (a, b) => a.bytes_used - b.bytes_used },
        { title: '近 7 天增量', render: (_, row) => volumeLabel(row.weekly_growth_bytes) },
      ]} />
      <div className="page-heading"><h2>容量记录</h2><Segmented<7 | 30> value={days} onChange={setDays}
        options={[{ value: 7, label: '7 天' }, { value: 30, label: '30 天' }]} /></div>
      <Table<z.infer<typeof history>> rowKey="day" dataSource={data.history.slice(0, days)} pagination={{ pageSize: 7 }} scroll={{ x: 510 }} columns={[
        { title: '日期', dataIndex: 'day' },
        { title: '数据卷可用', render: (_, row) => gib(row.data_free) },
        { title: '备份卷可用', render: (_, row) => row.backup_free === null ? '未采集' : gib(row.backup_free) },
        { title: '采集时间', render: (_, row) => new Date(row.sampled_at).toLocaleString('zh-CN') },
      ]} />
      <h2>后台服务</h2>
      <Table<z.infer<typeof worker>> rowKey="name" pagination={false} dataSource={data.workers}
        locale={{ emptyText: '后台进程尚未报告状态' }} columns={[
          { title: '服务', dataIndex: 'name' },
          { title: '状态', render: (_, item) => <Tag color={Date.now() - Date.parse(item.last_seen) < 360000 ? 'success' : 'warning'}>
            {Date.now() - Date.parse(item.last_seen) < 360000 ? '运行中' : '心跳超时'}
          </Tag> },
          { title: '最近心跳', render: (_, item) => new Date(item.last_seen).toLocaleString('zh-CN') },
        ]} />
    </>}
  </>;
}
