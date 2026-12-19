import { useEffect, useRef, useState } from 'react';
import { Alert } from 'antd';
import { api, errorText, resourceSchema } from './api';
import type { Resource, Visibility } from './api';
import { useRefreshResources } from './resource-catalog';

export function ResourceFileInput({ id, label, multiple, disabled, select }: {
  id: string; label: string; multiple: boolean; disabled: boolean; select: (files: File[]) => void;
}) {
  return <label className="upload-trigger" htmlFor={id}>
    {label === '文件' ? '选择文件' : label}
    <input id={id} aria-label={label} type="file" multiple={multiple} disabled={disabled}
      accept="image/png,image/jpeg,application/pdf" onChange={event => {
        const files = Array.from(event.currentTarget.files ?? []);
        event.currentTarget.value = '';
        if (files.length) select(files);
      }} />
  </label>;
}

type Options = { name?: string; category?: string; description?: string; replaces?: string };
type Failure = { file: File; message: string };
type Progress = { total: number; current: string; saved: number; failed: Failure[] };
const idle: Progress = { total: 0, current: '', saved: 0, failed: [] };

export function useResourceUpload(visibility: Visibility) {
  const refresh = useRefreshResources(visibility);
  const active = useRef<AbortController | null>(null);
  const [progress, setProgress] = useState(idle);
  useEffect(() => () => active.current?.abort(), []);

  async function run(files: readonly File[], options: Options = {}) {
    if (!files.length || active.current || (files.length > 1 && options.replaces)) return;
    const controller = new AbortController();
    active.current = controller;
    const saved: Resource[] = [];
    const failed: Failure[] = [];
    try {
      const encoded = btoa(String.fromCharCode(...new TextEncoder().encode(options.description ?? '')));
      // Keep each request independent so a rejected file never rolls back its siblings.
      for (const file of files) {
        if (controller.signal.aborted) return;
        setProgress({ total: files.length, current: file.name, saved: saved.length, failed: [...failed] });
        if (!file.size || file.size > 20 * 1024 * 1024) {
          failed.push({ file, message: file.size ? '文件超过 20 MiB' : '文件为空' });
          continue;
        }
        const params = new URLSearchParams({ visibility, name: options.name ?? file.name, category: options.category ?? '' });
        if (options.replaces) params.set('replaces', options.replaces);
        try {
          const result = await api.post('/api/v1/resources', {
            searchParams: params, body: file, signal: controller.signal, headers: { 'X-Resource-Description': encoded },
          }).json();
          saved.push(resourceSchema.parse(result));
        } catch (error) {
          if (controller.signal.aborted) return;
          failed.push({ file, message: errorText(error) });
        }
      }
      if (saved.length) await refresh();
      if (controller.signal.aborted) return;
      setProgress({ total: files.length, current: '', saved: saved.length, failed });
      return { saved, failed };
    } finally {
      active.current = null;
    }
  }

  return { run, progress, busy: !!progress.current, failed: progress.failed.map(item => item.file),
    reset: () => setProgress(idle) };
}

export function UploadProgress({ progress }: { progress: Progress }) {
  const { total, current, saved, failed } = progress;
  if (!total) return null;
  return <div className="upload-progress" aria-live="polite">
    {current ? <span>正在上传 {saved + failed.length + 1} / {total} · {current}</span>
      : <span>本次已上传 {saved} / {total} 个文件</span>}
    {!!failed.length && <Alert type="warning" showIcon message={`${failed.length} 个文件未确认上传成功`}
      description={<>
        <ul>{failed.map(({ file, message }, index) => <li key={index}>{file.name} · {message}</li>)}</ul>
        连接中断时，请先到资源库核对文件，避免重复上传。
      </>} />}
  </div>;
}
