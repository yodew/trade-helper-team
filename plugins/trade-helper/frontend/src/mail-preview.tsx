import { Dialog } from "./dialog";
import { displayTime } from "./display-time";
import type { MailPreview } from "./mail-models";

type Props = {
  readonly preview: MailPreview;
  readonly busy: boolean;
  readonly close: () => void;
  readonly send: () => Promise<void>;
};
export function MailPreviewDialog({ preview, busy, close, send }: Props) {
  return (
    <Dialog
      title="邮件发送预览"
      cancel={close}
      submit={send}
      label="确认发送这些邮件"
      busy={busy}
      destructive
      danger
    >
      <p>
        共 {preview.messages.length} 封，预览有效期至 {displayTime(preview.expires_at)}。
      </p>
      {preview.skipped.length > 0 && (
        <p>缺少邮箱的客户编号 {preview.skipped.join("、")}，本批跳过。</p>
      )}
      <details open>
        <summary>
          {preview.files.length} 个独立附件，共 {Math.ceil(preview.total_bytes / 1024)} KB
        </summary>
        <ul>
          {preview.files.map((name) => (
            <li className="path" key={name}>
              {name}
            </li>
          ))}
        </ul>
      </details>
      {preview.messages.map((item) => (
        <article key={item.customer_id} className="mail-message path">
          <h3>{item.subject || "无主题"}</h3>
          <p>
            {item.name || item.company || "客户"} · {item.email}
          </p>
          <p className="mail-message-body">{item.body}</p>
        </article>
      ))}
    </Dialog>
  );
}
