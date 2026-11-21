import { useEffect, useState } from "react";
import { displayTime } from "./display-time";
import { RotateCw, Search, SlidersHorizontal } from "lucide-react";
import { bucketLabels } from "./models";
import type { Bucket, FollowupPage, View } from "./models";
import { Button } from "./primitives";

export type Filters = {
  readonly country: string;
  readonly stage: string;
  readonly priority: string;
  readonly tag: string;
};
type Props = {
  readonly view: View;
  readonly bucket: Bucket;
  readonly counts: FollowupPage["summary"] | null;
  readonly filters: Filters;
  readonly setFilters: (filters: Filters) => void;
  readonly setQuery: (query: string) => void;
  readonly setBucket: (bucket: Bucket) => void;
  readonly refresh: () => void;
  readonly referenceDate: string | null;
};
const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "long",
  timeZone: "Asia/Shanghai",
});
export function ListHeader(props: Props) {
  const [input, setInput] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const title = props.view === "followups" ? "今日跟进" : "客户";
  useEffect(() => {
    document.title = `外贸助手 · ${title}`;
  }, [title]);
  return (
    <header className="list-heading">
      <div className="title-line">
        <h1>{title}</h1>
        <span className="muted">
          {props.referenceDate ? displayTime(props.referenceDate) : dateFormat.format(new Date())}
        </span>
      </div>
      {props.view === "followups" && (
        <p className="followup-counts">
          逾期 <strong>{props.counts?.overdue ?? "…"}</strong>
          <span>/</span>今日 <strong>{props.counts?.today ?? "…"}</strong>
          <span>/</span>未来七天 <strong>{props.counts?.next7 ?? "…"}</strong>
        </p>
      )}
      <form
        className="search-bar"
        onSubmit={(event) => {
          event.preventDefault();
          props.setQuery(input.trim());
        }}
      >
        <label className="search-input">
          <Search size={20} aria-hidden="true" />
          <span className="sr-only">搜索客户</span>
          <input
            placeholder="搜索客户或跟进内容"
            maxLength={500}
            value={input}
            onChange={(event) => setInput(event.target.value)}
          />
        </label>
        <Button type="submit">搜索</Button>
        {props.view === "customers" && (
          <Button
            aria-label="客户筛选"
            aria-expanded={showFilters}
            onClick={() => setShowFilters(!showFilters)}
          >
            <SlidersHorizontal size={18} />
          </Button>
        )}
        <Button aria-label="刷新列表与详情" title="刷新" onClick={props.refresh}>
          <RotateCw size={18} />
        </Button>
      </form>
      {showFilters && (
        <div className="filters">
          {(
            [
              ["country", "国家"],
              ["stage", "阶段"],
              ["priority", "优先级"],
              ["tag", "标签"],
            ] as const
          ).map(([key, label]) => (
            <label key={key}>
              {label}
              <input
                placeholder={key === "priority" ? "high / medium / low" : "不限"}
                maxLength={100}
                value={props.filters[key]}
                onChange={(event) =>
                  props.setFilters({ ...props.filters, [key]: event.target.value })
                }
              />
            </label>
          ))}
        </div>
      )}
      {props.view === "followups" && (
        <div className="bucket-tabs" aria-label="跟进分类">
          {bucketLabels.map(([value, label]) => (
            <Button
              key={value}
              className={props.bucket === value ? "active" : "quiet"}
              aria-pressed={props.bucket === value}
              onClick={() => props.setBucket(value)}
            >
              {label}
            </Button>
          ))}
        </div>
      )}
    </header>
  );
}
