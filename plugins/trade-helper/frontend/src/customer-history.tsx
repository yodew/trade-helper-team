import { useState } from "react";
import { displayTime } from "./display-time";
import { historySchema, unreachable } from "./models";
import type { CustomerId } from "./models";
import { useResource } from "./use-resource";
import { Failure, Pagination } from "./primitives";

const eventLabels: Readonly<Record<string, string>> = {
  inquiry: "询盘",
  quotation: "报价",
  sample: "样品",
  "follow-up": "跟进",
  shipment: "发货",
  complaint: "投诉",
  sample_email_sent: "已发送样品邮件",
};

export function CustomerHistory({
  id,
  revision,
  retry,
}: {
  readonly id: CustomerId;
  readonly revision: number;
  readonly retry: () => void;
}) {
  const [offset, setOffset] = useState(0);
  const history = useResource(
    `/api/customers/${id}/events?limit=5&offset=${offset}`,
    historySchema,
    revision,
  );
  switch (history.kind) {
    case "loading":
      return (
        <p role="status" className="muted">
          正在加载记录…
        </p>
      );
    case "error":
      return <Failure error={history.error} retry={retry} />;
    case "ready":
      return (
        <>
          {history.value.events.length ? (
            <ol className="history">
              {history.value.events.map((event) => (
                <li key={event.id}>
                  <time>{event.event_at ? displayTime(event.event_at) : "无日期"}</time>
                  <p>{event.content}</p>
                  <span className="muted">{eventLabels[event.event_type] ?? event.event_type}</span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="muted">尚无跟进记录。</p>
          )}
          <Pagination total={history.value.total} offset={offset} limit={5} change={setOffset} />
        </>
      );
    default:
      return unreachable(history);
  }
}
