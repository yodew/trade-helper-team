import type { ComponentPropsWithRef, ReactNode } from "react";
import { AlertCircle, ChevronLeft, ChevronRight } from "lucide-react";
import type { ApiFailure } from "./api";

export function Button({ children, className = "", ...props }: ComponentPropsWithRef<"button">) {
  return (
    <button type="button" {...props} className={`button ${className}`}>
      {children}
    </button>
  );
}
export function Failure({
  error,
  retry,
}: {
  readonly error: ApiFailure;
  readonly retry: () => void;
}) {
  return (
    <div className="notice error" role="alert">
      <AlertCircle size={20} aria-hidden="true" />
      <p>{error.message}</p>
      <Button onClick={retry}>重新加载</Button>
    </div>
  );
}
export function Empty({ children }: { readonly children: ReactNode }) {
  return (
    <div className="notice" role="status">
      {children}
    </div>
  );
}
export function Pagination({
  total,
  offset,
  limit,
  change,
}: {
  readonly total: number;
  readonly offset: number;
  readonly limit: number;
  readonly change: (offset: number) => void;
}) {
  return (
    <div className="pagination">
      <span>
        {total ? `${offset + 1}–${Math.min(total, offset + limit)}` : "0"} / {total}
      </span>
      <div className="cluster">
        <Button
          aria-label="上一页"
          disabled={offset === 0}
          onClick={() => change(Math.max(0, offset - limit))}
        >
          <ChevronLeft size={18} />
        </Button>
        <Button
          aria-label="下一页"
          disabled={offset + limit >= total}
          onClick={() => change(offset + limit)}
        >
          <ChevronRight size={18} />
        </Button>
      </div>
    </div>
  );
}
