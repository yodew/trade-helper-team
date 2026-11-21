import { useState } from "react";
import { api, displayFailure } from "./api";
import type { ApiFailure } from "./api";
import { Dialog } from "./dialog";
import { senderSchema, transportSchema } from "./settings-models";
import type { Sender } from "./settings-models";

const fields = [
  ["host", "SMTP 服务器"],
  ["username", "登录账号"],
  ["from_email", "发件邮箱"],
  ["from_name", "发件人姓名"],
  ["reply_to", "回复邮箱（可选）"],
  ["sender_company", "公司（可选）"],
] as const;
type Props = { readonly sender: Sender; readonly close: () => void; readonly saved: () => void };
export function SenderEditor({ sender, close, saved }: Props) {
  const [values, setValues] = useState(sender);
  const [password, setPassword] = useState("");
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFailure | null>(null);
  async function submit() {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await api("/api/settings/sender", senderSchema, {
        method: "PUT",
        json: {
          ...Object.fromEntries(fields.map(([key]) => [key, values[key]])),
          port: values.port,
          transport: values.transport,
          password,
          expected_revision: sender.revision,
        },
      });
      setPassword("");
      saved();
      close();
    } catch (failure) {
      setError(displayFailure(failure));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog
      title="邮箱配置"
      cancel={close}
      submit={submit}
      label="保存邮箱配置"
      busy={busy}
      dirty={dirty}
      disabled={error?.code === "CONFIGURATION_CONFLICT"}
      error={
        error && (
          <p role="alert" className="error">
            {error.message} 请保留输入；配置冲突时取消并重新加载。
          </p>
        )
      }
    >
      <p className="muted">
        使用授权码或应用专用密码。保存仅检查格式，不验证连接，也不会发送邮件。
      </p>
      {sender.environment_available && (
        <p className="muted">检测到环境变量配置；未填写的历史字段可能继续使用环境变量。</p>
      )}
      <div className="form-grid">
        {fields.map(([key, label]) => (
          <label key={key}>
            {label}
            <input
              disabled={busy}
              required={key === "host" || key === "from_email"}
              type={key === "from_email" || key === "reply_to" ? "email" : "text"}
              value={values[key]}
              maxLength={500}
              onChange={(event) => {
                setValues({ ...values, [key]: event.target.value });
                setDirty(true);
              }}
            />
          </label>
        ))}
        <label>
          端口
          <input
            type="number"
            min={1}
            max={65535}
            required
            disabled={busy}
            value={values.port}
            onChange={(event) => {
              setValues({ ...values, port: event.target.valueAsNumber });
              setDirty(true);
            }}
          />
        </label>
        <label>
          连接方式
          <select
            disabled={busy}
            value={values.transport}
            onChange={(event) => {
              const transport = transportSchema.parse(event.target.value);
              setValues({ ...values, transport });
              setDirty(true);
            }}
          >
            <option value="starttls">STARTTLS</option>
            <option value="ssl">SSL / TLS</option>
            <option value="plain">明文（仅兼容历史服务器）</option>
          </select>
        </label>
        <label className="full-width">
          授权码 / 应用专用密码
          <input
            type="password"
            autoComplete="new-password"
            disabled={busy}
            value={password}
            maxLength={1000}
            onChange={(event) => {
              setPassword(event.target.value);
              setDirty(true);
            }}
          />
        </label>
      </div>
      <p className="muted">
        {sender.has_password
          ? "已有密码不会显示，留空保留。更换账号时请同步更新授权码。"
          : "尚未保存密码，请填写邮箱服务商提供的授权码。"}
      </p>
    </Dialog>
  );
}
