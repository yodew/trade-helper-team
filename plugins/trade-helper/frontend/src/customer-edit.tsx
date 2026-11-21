import { useState } from "react";
import { api, displayFailure } from "./api";
import type { ApiFailure } from "./api";
import { customerSchema, fields } from "./models";
import type { Customer, CustomerField } from "./models";
import { Dialog } from "./dialog";

type Props = {
  readonly customer: Customer;
  readonly mode: "edit" | "schedule";
  readonly close: () => void;
  readonly saved: () => void;
};
export function CustomerEdit({ customer, mode, close, saved }: Props) {
  const [changes, setChanges] = useState<Partial<Record<CustomerField, string | null>>>({});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ApiFailure | null>(null);
  async function submit() {
    if (pending || error?.code === "CUSTOMER_CONFLICT") return;
    if (!Object.keys(changes).length) {
      close();
      return;
    }
    setPending(true);
    setError(null);
    try {
      await api(`/api/customers/${customer.id}`, customerSchema, {
        method: "PATCH",
        json: { expected_updated_at: customer.updated_at, changes },
      });
      saved();
      close();
    } catch (failure) {
      setError(displayFailure(failure));
    } finally {
      setPending(false);
    }
  }
  const visible =
    mode === "schedule" ? fields.filter(([key]) => key === "next_follow_up_at") : fields;
  return (
    <Dialog
      title={mode === "schedule" ? "调整跟进日期" : "编辑客户资料"}
      cancel={close}
      submit={submit}
      label="保存修改"
      busy={pending}
      dirty={Object.keys(changes).length > 0}
      disabled={error?.code === "CUSTOMER_CONFLICT"}
      error={
        error && (
          <div role="alert" className="error">
            <p>{error.message}</p>
            {error.code === "CUSTOMER_CONFLICT" && (
              <p>请先复制需保留的输入，取消后重新加载客户。不会自动覆盖较新的资料。</p>
            )}
          </div>
        )
      }
    >
      <p className="muted">{customer.name || customer.company || `客户 ${customer.id}`}</p>
      <div className="form-grid">
        {visible.map(([key, label]) => (
          <label key={key} className={key === "notes" ? "full-width" : ""}>
            {label}
            {key === "notes" ? (
              <textarea
                disabled={pending}
                rows={4}
                maxLength={20000}
                value={changes[key] === undefined ? (customer[key] ?? "") : (changes[key] ?? "")}
                onChange={(event) => setChanges({ ...changes, [key]: event.target.value || null })}
              />
            ) : (
              <input
                disabled={pending}
                type={key === "email" ? "email" : "text"}
                maxLength={20000}
                value={changes[key] === undefined ? (customer[key] ?? "") : (changes[key] ?? "")}
                onChange={(event) => setChanges({ ...changes, [key]: event.target.value || null })}
              />
            )}
          </label>
        ))}
      </div>
      {mode === "schedule" && (
        <p className="muted">建议填写 YYYY-MM-DD；留空将清除跟进安排。历史原值在修改前保持原样。</p>
      )}
    </Dialog>
  );
}
