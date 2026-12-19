import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';
import { api, status } from './api';

export const jobSchema = z.object({
  id: z.uuid(), kind: z.enum(['mail', 'leads', 'connection_check']),
  status: z.enum(['queued', 'running', 'succeeded', 'failed', 'cancelled']),
  reason: z.string().nullable(), created_at: z.string(), can_retry: z.boolean().default(false),
  attachment_note: z.string().nullish(), actual_model: z.string().nullish(), requested_effort: z.string().nullish(),
});
export const jobStatus = { queued: '等待执行', running: '执行中', succeeded: '已完成', failed: '失败', cancelled: '已取消' };
export const onQueue = (job: z.infer<typeof jobSchema>) => job.status === 'queued' || job.status === 'running';
const progressSchema = jobSchema.extend({
  server_at: z.string(), worker_at: z.string().nullable(), ai_at: z.string().nullable(),
  queued_at: z.string().nullable(), started_at: z.string().nullable(), finished_at: z.string().nullable(),
  searches: z.number(), sites: z.number(), output_chars: z.number(), omitted: z.number(),
  events: z.array(z.object({ kind: z.string(), at: z.string(), detail: z.string().nullable() })),
  preview: z.object({subject:z.string(), body:z.string()}).nullable(),
});
type Progress = z.infer<typeof progressSchema>;
type Mode = 'connecting' | 'live' | 'polling';
const denied = (error: unknown) => [401,403,404].some(code => status(error, code));

export function useJobProgress(id: string | null) {
  const cache = useQueryClient();
  const [mode, setMode] = useState<Mode>('connecting');
  const query = useQuery<Progress>({
    queryKey: ['job-progress', id], enabled: !!id, retry: false, gcTime: 0,
    refetchOnWindowFocus: false,
    refetchInterval: ({ state }) => {
      if (denied(state.error) || (state.data && !onQueue(state.data))) return false;
      return mode === 'polling' || state.error ? 2000 : false;
    },
    queryFn: async ({signal}) => progressSchema.parse(
      await api.get(`/api/v1/assistant/jobs/${id}/progress`, { signal, cache:'no-store' }).json()),
  });
  const watching = !!query.data && onQueue(query.data) && !denied(query.error);
  useEffect(() => {
    if (!id || !watching) return;
    let source: EventSource | undefined;
    let timer: number;
    const key = ['job-progress', id];
    let disposed = false;
    function fallback() {
      if (disposed) return;
      source?.close();
      window.clearTimeout(timer);
      setMode('polling');
      void cache.invalidateQueries({queryKey:key});
      timer = window.setTimeout(connect, 15000);
    }
    function connect() {
      if (!window.EventSource) { setMode('polling'); return; }
      source = new EventSource(`/api/v1/assistant/jobs/${id}/events`);
      timer = window.setTimeout(fallback, 20000);
      source.onerror = fallback;
      source.addEventListener('fallback', fallback);
      source.addEventListener('revoked', () => {
        source?.close();
        window.clearTimeout(timer);
        cache.removeQueries({queryKey:key});
        window.dispatchEvent(new Event('session-expired'));
      });
      source.onmessage = event => {
        if (disposed) return;
        let next: Progress;
        try { next = progressSchema.parse(JSON.parse(event.data)); }
        catch { fallback(); return; }
        if (next.id !== id) { fallback(); return; }
        window.clearTimeout(timer);
        // Each delivery replaces the entire snapshot, including after a missed event.
        void cache.cancelQueries({queryKey:key});
        cache.setQueryData(key, next);
        setMode('live');
        if (onQueue(next)) timer = window.setTimeout(fallback, 20000);
        else source?.close();
      };
    }
    setMode('connecting');
    connect();
    return () => { disposed = true; window.clearTimeout(timer); source?.close(); };
  }, [id, watching, cache]);
  return { ...query, data: denied(query.error) ? undefined : query.data, mode };
}

const time = new Intl.DateTimeFormat('zh-CN', { timeStyle:'medium', hour12:false });
function elapsed(ms: number) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return [Math.floor(seconds / 60), seconds % 60].map(part => String(part).padStart(2,'0')).join(':');
}
function ago(ms: number) {
  if (ms < 1000) return '刚刚';
  return ms < 60000 ? Math.floor(ms/1000) + ' 秒前' : elapsed(ms) + ' 前';
}
const modes = { live:'实时推送', polling:'推送中断 · 定时查询中', connecting:'正在连接' };

export function JobConsole({ job, mode, received, offline }: {
  job: Progress; mode: Mode; received: number; offline: boolean;
}) {
  const live = onQueue(job);
  const mail = job.kind === 'mail';
  const labels: Record<string,string> = {
    preparing:'准备邮件资料，检查附件权限', attachments_ready:'已准备附件及资源描述',
    connecting:'正在连接助手', started:mail ? '助手开始撰写邮件' : '助手开始研究',
    processing:'模型正在处理请求', writing:mail ? '正在生成邮件内容' : '正在生成候选名单',
    search_started:'检索公开来源', search_completed:'检索完成',
    page_started:'查阅网站', page_completed:'网站查阅完成',
    validating:mail ? '校验并保存草稿' : '校验并保存候选公司',
  };
  const [, tick] = useState(0);
  useEffect(() => {
    if (!live) return;
    const interval = window.setInterval(() => tick(n => n+1), 1000);
    return () => window.clearInterval(interval);
  }, [live]);
  const log = useRef<HTMLDivElement>(null);
  const preview = useRef<HTMLDivElement>(null);
  const followPreview = useRef(true);
  useEffect(() => {
    if (preview.current && followPreview.current) preview.current.scrollTop = preview.current.scrollHeight;
  }, [job.preview]);
  const [follow, setFollow] = useState(true);
  const [expanded, setExpanded] = useState(true);
  useEffect(() => {
    if (follow && log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [job.events, job.status, follow, expanded]);
  const now = Date.parse(job.server_at) + Math.max(0, Date.now() - received);
  const end = job.finished_at ? Date.parse(job.finished_at) : live ? now : null;
  const start = job.started_at ?? job.queued_at ?? job.created_at;
  const workerAge = job.worker_at ? now - Date.parse(job.worker_at) : null;
  const aiAge = job.ai_at ? now - Date.parse(job.ai_at) : null;
  const stale = workerAge === null || workerAge >= 120000;
  const quiet = job.status === 'running' && (aiAge ?? now - Date.parse(start)) >= 30000;
  return <section className="job-console" aria-label="助手执行监控">
    <div className="job-stats">
      <strong role="status" data-state={job.status}>{jobStatus[job.status]}</strong>
      {end !== null && <span>{job.started_at ? '运行' : '等待'} {elapsed(end-Date.parse(start))}</span>}
      {!mail && <span>检索 {job.searches} 次 · 查阅 {job.sites} 个网站</span>}
      {live && <span className="job-mode">{offline ? '连接中断 · 正在重试' : modes[mode]}</span>}
    </div>
    <div className="job-terminal">
      <div className="job-toolbar">
        <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? '▾' : '▸'} 执行日志
        </button>
        {expanded && <button type="button" aria-pressed={follow} onClick={() => setFollow(!follow)}>
          {follow ? '暂停滚动' : '跟随最新 ↓'}
        </button>}
      </div>
      {expanded && <div className="job-lines" ref={log} role="log" aria-label={mail ? '邮件生成进度' : '研究进度'}
        tabIndex={0} onScroll={({currentTarget: el}) => {
          if (el.scrollHeight - el.scrollTop - el.clientHeight > 12) setFollow(false);
        }}>
        {job.omitted > 0 && <div>已省略较早的 {job.omitted} 条记录</div>}
        <div><time>{time.format(new Date(job.queued_at ?? job.created_at))}</time>
          <span>{job.status === 'queued' ? '等待助手领取任务。' : '任务已提交'}</span></div>
        {job.events.map((event, i) => <div key={event.at + i}>
          <time>{time.format(new Date(event.at))}</time>
          <span>{labels[event.kind] ?? '助手活动'}{event.detail && <bdi>{event.detail}{event.kind === 'attachments_ready' && ' 个'}</bdi>}</span>
        </div>)}
        {!live && <div><time>{job.finished_at && time.format(new Date(job.finished_at))}</time>
          <span data-state={job.status}>{jobStatus[job.status]}</span></div>}
      </div>}
      {live && <div className="job-signals">
        {offline ? <span>连接恢复后将同步任务状态</span> : <>
          <span className={stale ? 'job-warning' : ''}>{workerAge === null ? '暂无进程心跳' :
            (stale ? '进程心跳延迟 · ' : '进程心跳 · ') + ago(workerAge)}</span>
          {job.status === 'running' && <span>{aiAge === null ? '等待助手响应' : 'AI 活动 · ' + ago(aiAge)}</span>}
          {job.output_chars > 0 && <span>已接收 {job.output_chars} 字符</span>}
        </>}
      </div>}
    </div>
    {live && !offline && (stale || quiet) && <p className="job-notice">{stale
      ? '暂时无法确认助手进程状态，请联系管理员检查系统状态。'
      : '助手进程仍有心跳，正在等待新的 AI 输出。'}</p>}
    {mail && job.status === 'running' && job.preview && <div className="job-preview" ref={preview}
      onScroll={({currentTarget: el}) => { followPreview.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 12; }}>
      <small>生成预览 · 尚未写入草稿</small>
      <strong>{job.preview.subject}</strong>
      <div>{job.preview.body}</div>
    </div>}
  </section>;
}
