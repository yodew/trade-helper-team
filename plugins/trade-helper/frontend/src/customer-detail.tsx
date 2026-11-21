import { useState } from "react";
import { displayTime } from "./display-time";
import { ArrowLeft, Pencil, CalendarDays } from "lucide-react";
import { api, displayFailure } from "./api";
import type { ApiFailure } from "./api";
import { customerSchema, fields, unreachable } from "./models";
import type { Customer, CustomerId } from "./models";
import { Button, Empty, Failure } from "./primitives";
import { useResource } from "./use-resource";
import { CustomerEdit } from "./customer-edit";
import { CustomerHistory } from "./customer-history";
import type { Draft } from "./app";

type Props = {
  readonly id: CustomerId;
  readonly revision: number;
  readonly saved: () => void;
  readonly back: () => void;
  readonly draft: Draft;
  readonly setDraft: (value: Draft) => void;
};
export function CustomerDetail(props: Props) {
  const resource = useResource(`/api/customers/${props.id}`, customerSchema, props.revision);
  switch (resource.kind) {
    case "loading":
      return <Empty>正在加载客户资料…</Empty>;
    case "error":
      return (
        <>
          <Button className="mobile-back" onClick={props.back}>
            <ArrowLeft size={18} />
            返回列表
          </Button>
          <Failure error={resource.error} retry={props.saved} />
        </>
      );
    case "ready":
      return <DetailContent key={resource.value.id} customer={resource.value} {...props} />;
    default:
      return unreachable(resource);
  }
}
function DetailContent({ customer, ...props }: Props & { readonly customer: Customer }) {
  const [editor, setEditor] = useState<"edit" | "schedule" | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ApiFailure | null>(null);
  const [showFields, setShowFields] = useState(false);
  const [success, setSuccess] = useState("");
  async function followUp() {
    if (pending || !props.draft.content.trim() || error?.code === "CUSTOMER_CONFLICT") return;
    setPending(true);
    setError(null);
    setSuccess("");
    try {
      await api(`/api/customers/${customer.id}/events`, customerSchema, {
        method: "POST",
        json: {
          expected_updated_at: customer.updated_at,
          content: props.draft.content,
          next_follow_up_at: props.draft.nextDate || null,
        },
      });
      props.setDraft({ content: "", nextDate: "" });
      setSuccess("已记录跟进。");
      props.saved();
    } catch (failure) {
      setError(displayFailure(failure));
    } finally {
      setPending(false);
    }
  }
  return (
    <div className="detail-scroll">
      <Button className="mobile-back" onClick={props.back}>
        <ArrowLeft size={18} />
        返回列表
      </Button>
      <header className="customer-heading">
        <div>
          <h2>{customer.name || customer.company || `客户 ${customer.id}`}</h2>
          <p>{customer.company || "未填写公司"}</p>
          <p className="muted">
            {[customer.country, customer.stage].filter(Boolean).join(" · ") || "未填写国家与阶段"}
          </p>
        </div>
        <Button aria-label="编辑客户资料" title="编辑客户资料" onClick={() => setEditor("edit")}>
          <Pencil size={18} />
        </Button>
      </header>
      <dl className="key-values">
        <dt>邮箱</dt>
        <dd>{customer.email || "未填写"}</dd>
        <dt>产品</dt>
        <dd>{customer.interested_products || "未填写"}</dd>
        <dt>下次跟进</dt>
        <dd>{customer.next_follow_up_at ? displayTime(customer.next_follow_up_at) : "未安排"}</dd>
      </dl>
      {customer.tags.length > 0 && (
        <div className="tags" aria-label="客户标签">
          {customer.tags.map((tag) => (
            <span key={tag}>{tag}</span>
          ))}
        </div>
      )}
      <section className="detail-section">
        <Button
          className="quiet"
          aria-expanded={showFields}
          onClick={() => setShowFields(!showFields)}
        >
          {showFields ? "收起完整资料" : "查看完整资料"}
        </Button>
        {showFields && (
          <dl className="key-values">
            {fields
              .filter(
                ([key]) =>
                  ![
                    "name",
                    "company",
                    "email",
                    "interested_products",
                    "next_follow_up_at",
                  ].includes(key),
              )
              .map(([key, label]) => (
                <div className="data-pair" key={key}>
                  <dt>{label}</dt>
                  <dd>{customer[key] || "未填写"}</dd>
                </div>
              ))}
          </dl>
        )}
      </section>
      <section className="detail-section">
        <h3>跟进记录</h3>
        <CustomerHistory id={customer.id} revision={props.revision} retry={props.saved} />
      </section>
      <section className="detail-section">
        <h3>本次跟进</h3>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void followUp();
          }}
        >
          <label className="sr-only" htmlFor="followup-content">
            跟进内容
          </label>
          <textarea
            id="followup-content"
            rows={4}
            placeholder="记录沟通内容与下一步…"
            maxLength={20000}
            value={props.draft.content}
            disabled={pending}
            onChange={(event) => props.setDraft({ ...props.draft, content: event.target.value })}
          />
          <label className="next-date">
            同时安排下次跟进（可选）
            <input
              type="date"
              value={props.draft.nextDate}
              disabled={pending}
              onChange={(event) => props.setDraft({ ...props.draft, nextDate: event.target.value })}
            />
          </label>
          {error && (
            <div className="error" role="alert">
              <p>{error.message}</p>
              {error.code === "CUSTOMER_CONFLICT" && (
                <Button onClick={props.saved}>保留草稿并重新加载</Button>
              )}
            </div>
          )}
          {success && <p role="status">{success}</p>}
          <div className="detail-actions">
            <Button
              type="submit"
              className="primary"
              disabled={
                pending || !props.draft.content.trim() || error?.code === "CUSTOMER_CONFLICT"
              }
            >
              {pending ? "正在记录…" : "记录跟进"}
            </Button>
            <Button disabled={pending} onClick={() => setEditor("schedule")}>
              <CalendarDays size={18} />
              改期
            </Button>
          </div>
        </form>
      </section>
      {editor && (
        <CustomerEdit
          customer={customer}
          mode={editor}
          close={() => setEditor(null)}
          saved={props.saved}
        />
      )}
    </div>
  );
}
