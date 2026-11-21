import { useEffect, useId, useRef } from "react";
import type { ReactNode } from "react";
import { Button } from "./primitives";

type Props = {
  readonly title: string;
  readonly children: ReactNode;
  readonly cancel: () => void;
  readonly submit: () => Promise<void>;
  readonly label: string;
  readonly busy: boolean;
  readonly disabled?: boolean;
  readonly dirty?: boolean;
  readonly error?: ReactNode;
  readonly destructive?: boolean;
  readonly danger?: boolean;
};
export function Dialog({
  title,
  children,
  cancel,
  submit,
  label,
  busy,
  disabled = false,
  dirty = false,
  error,
  destructive = false,
  danger = false,
}: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const wasBusy = useRef(busy);
  useEffect(() => {
    if (wasBusy.current && !busy) cancelRef.current?.focus();
    wasBusy.current = busy;
  }, [busy]);
  useEffect(() => {
    const opener = document.activeElement;
    ref.current?.showModal();
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  function requestClose() {
    if (busy) return;
    if (dirty && !window.confirm("放弃本次尚未保存的修改？")) return;
    cancel();
  }
  return (
    <dialog
      ref={ref}
      className="edit-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        requestClose();
      }}
    >
      <form
        aria-busy={busy}
        onSubmit={(event) => {
          event.preventDefault();
          if (!destructive && !busy && !disabled) void submit();
        }}
      >
        <header className="dialog-heading">
          <h2 id={titleId}>{title}</h2>
          <Button ref={cancelRef} disabled={busy} onClick={requestClose}>
            取消
          </Button>
        </header>
        <div className="dialog-scroll">{children}</div>
        <footer className="dialog-footer">
          {error}
          <Button
            type={destructive ? "button" : "submit"}
            className={danger ? "danger-action" : "primary"}
            disabled={busy || disabled}
            onClick={
              destructive
                ? () => {
                    if (!busy && !disabled) void submit();
                  }
                : undefined
            }
          >
            <BusyLabel busy={busy} label={label} />
          </Button>
        </footer>
      </form>
    </dialog>
  );
}

export function BusyLabel({ busy, label }: { readonly busy: boolean; readonly label: string }) {
  return (
    <span className="busy-label">
      <span aria-hidden={busy}>{label}</span>
      <span aria-hidden={!busy}>正在处理…</span>
    </span>
  );
}
