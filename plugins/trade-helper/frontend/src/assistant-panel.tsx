import { useState } from "react";
import { stateLabels } from "./assistant-models";
import { BusyLabel, Dialog } from "./dialog";
import { Button } from "./primitives";
import { useAssistant } from "./use-assistant";

const roles = { user: "你", assistant: "助手", notice: "任务提示" } as const;
const kinds = { command: "执行命令", file: "修改文件", permissions: "扩展权限" } as const;
export function AssistantPanel({ close }: { readonly close: () => void }) {
  const { value, error, busy, act } = useAssistant();
  const [draft, setDraft] = useState("");
  const active = value !== null && ["running", "approval", "cancelling"].includes(value.state);
  async function submit() {
    if (busy || value?.state !== "ready" || !draft.trim()) return;
    if (await act("turn", { text: draft })) setDraft("");
  }
  return (
    <Dialog
      title="助手"
      cancel={close}
      submit={submit}
      label="发送问题"
      busy={busy}
      disabled={busy || value?.state !== "ready" || !draft.trim()}
      dirty={Boolean(draft)}
      error={
        error && (
          <p role="alert" className="error">
            {error.message}
          </p>
        )
      }
    >
      <div className="cluster">
        <strong>{value ? stateLabels[value.state] : "正在检查状态…"}</strong>
        {value?.cli_version && <span className="muted">Codex {value.cli_version}</span>}
      </div>
      {value && (
        <p role="status" className="muted">
          {value.message}
        </p>
      )}
      <div className="cluster">
        <Button disabled={busy || active || !value?.installed} onClick={() => void act("connect")}>
          <BusyLabel busy={busy} label="连接 Codex" />
        </Button>
        {active && (
          <Button
            disabled={busy || value.state === "cancelling"}
            onClick={() => void act("cancel")}
          >
            取消任务
          </Button>
        )}
      </div>
      {value?.state === "needs_login" && (
        <p>
          工作台使用独立的 Codex 登录目录，不读取或修改你其他对话。可在聊天中说“帮我为工作台登录
          Codex”，使用下方专用目录完成登录后重新连接；不要在此输入密码或授权码。
        </p>
      )}
      {value?.state === "needs_login" && (
        <p className="muted path">专用目录：{value.login_directory}</p>
      )}
      {!value?.messages.length && <p className="muted">输入问题后发送，客户资料不会自动附加。</p>}
      <section className="assistant-messages" aria-label="助手消息">
        {value?.messages.map((message) => (
          <article key={message.id}>
            <h3>{roles[message.role]}</h3>
            <p>{message.text}</p>
            {message.text.length === 16000 && (
              <p className="muted">
                本页最多显示每条回复的前16000字，完整内容保存在专用 Codex 会话。
              </p>
            )}
          </article>
        ))}
      </section>
      {value?.approvals.map((approval) => (
        <section key={approval.id} className="assistant-approval" aria-label="审批请求">
          <h3>请求{kinds[approval.kind]}</h3>
          <p>当前只读助手不批准额外操作。</p>
          <div className="cluster">
            <Button
              disabled={busy}
              onClick={() => void act("approval", { id: approval.id, decision: "reject" })}
            >
              拒绝并继续
            </Button>
            <Button
              disabled={busy}
              onClick={() => void act("approval", { id: approval.id, decision: "cancel" })}
            >
              拒绝并取消任务
            </Button>
          </div>
        </section>
      ))}
      <label>
        你的问题
        <textarea
          rows={4}
          maxLength={8000}
          disabled={busy}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
      </label>
    </Dialog>
  );
}
