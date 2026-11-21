import { useState } from "react";
import { displayTime } from "./display-time";
import { api, displayFailure } from "./api";
import { Button, Failure } from "./primitives";
import { pageSchema } from "./models";
import type { CustomerId } from "./models";
import { useResource } from "./use-resource";
import {
  mailHistorySchema,
  mailPreviewSchema,
  mailResultSchema,
  outcomeLabels,
  deliveryLabels,
} from "./mail-models";
import type { MailPreview } from "./mail-models";
import { MailPreviewDialog } from "./mail-preview";

export function MailPage({
  changed,
  hidden,
}: {
  readonly changed: () => void;
  readonly hidden: boolean;
}) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<ReadonlyMap<CustomerId, string>>(new Map());
  const [directory, setDirectory] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [preview, setPreview] = useState<MailPreview | null>(null);
  const [visible, setVisible] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [failure, setFailure] = useState("");
  const [revision, setRevision] = useState(0);
  const customers = useResource(
    `/api/customers?limit=20&query=${encodeURIComponent(query)}`,
    pageSchema,
    revision,
  );
  const history = useResource("/api/mail/history", mailHistorySchema, revision);

  function refresh() {
    setRevision((current) => current + 1);
  }
  function select(id: CustomerId, label: string, checked: boolean) {
    const next = new Map(selected);
    if (checked) next.set(id, label);
    else next.delete(id);
    setSelected(next);
    setDirty(true);
  }
  async function generate() {
    if (busy) return;
    setBusy(true);
    setFailure("");
    setNotice("");
    try {
      const next = await api("/api/mail/preview", mailPreviewSchema, {
        method: "POST",
        json: {
          customer_ids: [...selected.keys()],
          sample_directory: directory,
          subject,
          body,
          replaces: preview?.plan_id,
        },
      });
      setPreview(next);
      setDirty(false);
      setVisible(true);
      refresh();
    } catch (error) {
      setFailure(displayFailure(error).message);
    } finally {
      setBusy(false);
    }
  }
  async function send() {
    if (!preview || !visible || busy || dirty) return;
    setBusy(true);
    setFailure("");
    const confirmed = preview.plan_id;
    // A lost response does not authorize resending the same preview.
    try {
      const result = await api("/api/mail/confirm", mailResultSchema, {
        method: "POST",
        json: { plan_id: confirmed, confirmed: true },
        timeout: false,
      });
      setNotice(outcomeLabels[result.status] ?? "查看投递历史");
    } catch (error) {
      setFailure(displayFailure(error).message);
    } finally {
      setVisible(false);
      setPreview(null);
      setBusy(false);
      refresh();
      changed();
    }
  }
  return (
    <main className="settings-pane" hidden={hidden}>
      <div className="settings-content">
        <h1>样品邮件</h1>
        <section aria-labelledby="mail-compose">
          <h2 id="mail-compose">准备邮件</h2>
          <fieldset disabled={busy} className="mail-fields">
            <legend>收件人与内容</legend>
            <label>
              搜索收件客户
              <input value={query} onChange={(event) => setQuery(event.target.value)} />
            </label>
            {customers.kind === "loading" && <p role="status">正在读取客户…</p>}
            {customers.kind === "error" && <Failure error={customers.error} retry={refresh} />}
            {customers.kind === "ready" &&
              customers.value.customers.map((item) => {
                const label = item.name || item.company || `客户 ${item.id}`;
                return (
                  <label className="checkbox-line path" key={item.id}>
                    <input
                      type="checkbox"
                      checked={selected.has(item.id)}
                      onChange={(event) => select(item.id, label, event.target.checked)}
                    />
                    {label}
                  </label>
                );
              })}
            {customers.kind === "ready" && customers.value.total > 20 && (
              <p className="muted">显示前 20 条。缩小搜索范围可找到更多客户。</p>
            )}
            {customers.kind === "ready" && customers.value.total === 0 && <p>未找到匹配客户。</p>}
            <p className="path">
              已选 {selected.size} 位
              {selected.size > 0 && ` · ${[...selected.values()].join("、")}`}
            </p>
            {selected.size > 0 && (
              <Button
                onClick={() => {
                  setSelected(new Map());
                  setDirty(true);
                }}
              >
                清空选择
              </Button>
            )}
            <label>
              样品图片文件夹的完整路径
              <input
                value={directory}
                maxLength={4096}
                onChange={(event) => {
                  setDirectory(event.target.value);
                  setDirty(true);
                }}
              />
            </label>
            <label>
              主题
              <input
                value={subject}
                maxLength={500}
                onChange={(event) => {
                  setSubject(event.target.value);
                  setDirty(true);
                }}
              />
            </label>
            <label>
              正文
              <textarea
                value={body}
                maxLength={24000}
                onChange={(event) => {
                  setBody(event.target.value);
                  setDirty(true);
                }}
              />
            </label>
            <p className="muted">
              可用 {"{company}"} 或 {"{first_name}"} 按客户填充内容。
            </p>
          </fieldset>
          <Button
            className="primary"
            disabled={
              busy || !selected.size || !directory.trim() || !subject.trim() || !body.trim()
            }
            onClick={() => {
              if (preview && !dirty) setVisible(true);
              else void generate();
            }}
          >
            {preview && !dirty ? "查看当前预览" : "生成逐封预览"}
          </Button>
          {busy && <p role="status">正在处理邮件操作…</p>}
          {failure && (
            <p role="alert" className="error">
              {failure}
            </p>
          )}
          {notice && <p role="status">{notice}</p>}
        </section>
        <section aria-labelledby="mail-history">
          <h2 id="mail-history">投递历史</h2>
          <Button onClick={refresh}>刷新结果</Button>
          {history.kind === "loading" && <p role="status">正在读取投递结果…</p>}
          {history.kind === "error" && <Failure error={history.error} retry={refresh} />}
          {history.kind === "ready" &&
            (history.value.items.length ? (
              <ul className="mail-history">
                {history.value.items.map((item) => (
                  <li key={item.plan_id}>
                    <strong>{outcomeLabels[item.status] ?? item.status}</strong> ·{" "}
                    {displayTime(item.created_at)}
                    <p>
                      已发送 {item.sent} · 失败 {item.failed} · 待核实 {item.uncertain} · 未尝试{" "}
                      {item.unattempted}
                    </p>
                    {item.deliveries.length > 0 && (
                      <details>
                        <summary>逐封结果</summary>
                        <ul>
                          {item.deliveries.map((delivery, index) => (
                            <li key={`${delivery.customer_id}-${index}`}>
                              客户 {delivery.customer_id} ·{" "}
                              {deliveryLabels[delivery.status] ?? delivery.status}
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                    {item.status === "needs_review" && (
                      <p>请核对发件记录或向邮箱服务商核实，再决定是否重新准备邮件。</p>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p>还没有邮件记录。</p>
            ))}
        </section>
      </div>
      {visible && preview && (
        <MailPreviewDialog
          preview={preview}
          busy={busy}
          close={() => setVisible(false)}
          send={send}
        />
      )}
    </main>
  );
}
