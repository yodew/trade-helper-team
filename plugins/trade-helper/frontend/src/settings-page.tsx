import { useState } from "react";
import { useResource } from "./use-resource";
import { Button, Failure } from "./primitives";
import { senderSchema, statusSchema } from "./settings-models";
import type { ThemeControls } from "./theme";
import { SenderEditor } from "./sender-editor";
import { BackupsPanel } from "./backups-panel";

type Props = { readonly theme: ThemeControls; readonly changed: () => void };
export function SettingsPage({ theme, changed }: Props) {
  const [revision, setRevision] = useState(0);
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const status = useResource("/api/settings", statusSchema, revision);
  const sender = useResource("/api/settings/sender", senderSchema, revision);
  function refresh() {
    setRevision((value) => value + 1);
  }
  return (
    <main className="settings-pane">
      <div className="settings-content">
        <h1>设置</h1>
        <section aria-labelledby="appearance-title">
          <h2 id="appearance-title">外观</h2>
          <div className="cluster" role="group" aria-label="主题">
            <Button
              disabled={theme.busy || !theme.ready}
              aria-pressed={theme.theme === "light"}
              className={theme.theme === "light" ? "primary" : ""}
              onClick={() => void theme.choose("light")}
            >
              日间
            </Button>
            <Button
              disabled={theme.busy || !theme.ready}
              aria-pressed={theme.theme === "dark"}
              className={theme.theme === "dark" ? "primary" : ""}
              onClick={() => void theme.choose("dark")}
            >
              夜间
            </Button>
          </div>
          <p className="muted">偏好保存在本机，重新打开仍然生效。</p>
          {theme.busy && <p role="status">正在保存主题…</p>}
          {theme.error && <Failure error={theme.error} retry={theme.reload} />}
        </section>
        <section aria-labelledby="status-title">
          <h2 id="status-title">本机状态与数据</h2>
          {status.kind === "loading" && <p role="status">正在读取状态…</p>}
          {status.kind === "error" && <Failure error={status.error} retry={refresh} />}
          {status.kind === "ready" && (
            <dl className="settings-facts">
              <dt>版本</dt>
              <dd>{status.value.version}</dd>
              <dt>服务</dt>
              <dd className="path">{status.value.service_url}</dd>
              <dt>数据库状态</dt>
              <dd className={status.value.database_status === "needs_attention" ? "error" : ""}>
                {status.value.database_message}
              </dd>
              <dt>客户数据库</dt>
              <dd className="path">{status.value.customer_db}</dd>
              <dt>备份目录</dt>
              <dd className="path">{status.value.backups_dir}</dd>
              <dt>业务时区</dt>
              <dd>{status.value.business_timezone}</dd>
            </dl>
          )}
        </section>
        <section aria-labelledby="sender-title">
          <h2 id="sender-title">邮箱</h2>
          {sender.kind === "loading" && <p role="status">正在读取邮箱配置…</p>}
          {sender.kind === "error" && <Failure error={sender.error} retry={refresh} />}
          {sender.kind === "ready" && (
            <>
              <p>
                {sender.value.configured
                  ? `已配置：${sender.value.from_email}`
                  : "邮箱尚未完成配置"}
              </p>
              <p className="muted">此处只管理配置；发送邮件仍需预览与明确确认。</p>
              <Button onClick={() => setEditing(true)}>配置邮箱</Button>
              {editing && (
                <SenderEditor
                  sender={sender.value}
                  close={() => setEditing(false)}
                  saved={() => {
                    setSaved(true);
                    refresh();
                  }}
                />
              )}
            </>
          )}
          {saved && <p role="status">配置已保存，尚未验证服务器连接。</p>}
        </section>
        <section aria-labelledby="backups-title">
          <h2 id="backups-title">备份与恢复</h2>
          <BackupsPanel
            changed={() => {
              refresh();
              changed();
            }}
          />
        </section>
      </div>
    </main>
  );
}
