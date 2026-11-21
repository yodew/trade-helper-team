import { useRef, useState } from "react";
import { displayTime } from "./display-time";
import { api, ApiFailure, displayFailure, download } from "./api";
import { Dialog } from "./dialog";
import { importHistorySchema, importPreviewSchema, importReceiptSchema } from "./import-models";
import type { ImportPreview, ImportReceipt } from "./import-models";
import { ImportRow } from "./import-row";
import { fields } from "./models";
import { Button, Failure, Pagination } from "./primitives";
import { useResource } from "./use-resource";

const pageLimit = 8 * 1024 * 1024;

type Selection = { readonly action: string; readonly revision: string };
type Confirmation =
  | { readonly kind: "commit" }
  | { readonly kind: "undo"; readonly receipt: ImportReceipt };

export function ImportPage({ changed }: { readonly changed: () => void }) {
  const [filename, setFilename] = useState("");
  const [value, setValue] = useState<ImportPreview | null>(null);
  const [mapping, setMapping] = useState<readonly (string | null)[]>([]);
  const [decisions, setDecisions] = useState<Readonly<Record<number, Selection>>>({});
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [notice, setNotice] = useState("");
  const resultNotice = useRef<HTMLParagraphElement>(null);
  const [historyRevision, setHistoryRevision] = useState(0);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [dialogError, setDialogError] = useState("");
  const history = useResource("/api/customer-import/history", importHistorySchema, historyRevision);
  const selected = Object.entries(decisions).filter(
    ([, choice]) => choice.action && choice.action !== "skip",
  );
  const additions = selected.filter(([, choice]) => choice.action === "new").length;
  const stale = value !== null && mapping.some((field, index) => field !== value.mapping[index]);

  async function stage(file: File) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      const extension = file.name.split(".").at(-1)?.toLowerCase();
      if (extension !== "csv" && extension !== "xlsx")
        throw new ApiFailure("IMPORT_FORMAT", "请选择 CSV 或 XLSX 文件。");
      if (file.size > pageLimit) throw new ApiFailure("IMPORT_LIMIT", "文件不能超过 8 MB。");
      const next = await api(`/api/customer-import/preview/${extension}`, importPreviewSchema, {
        method: "POST",
        body: new Blob([file], { type: "application/octet-stream" }),
      });
      setValue(next);
      setFilename(file.name);
      setMapping(next.mapping);
      setDecisions({});
    } catch (error) {
      setMessage(displayFailure(error).message);
    } finally {
      setBusy(false);
    }
  }

  async function inspect(offset: number) {
    if (!value || busy) return;
    setBusy(true);
    setMessage("");
    try {
      const next = await api(`/api/customer-import/${value.id}/mapping`, importPreviewSchema, {
        method: "POST",
        json: { columns: mapping, offset },
      });
      setDecisions((current) => {
        if (stale) return {};
        const updated = { ...current };
        for (const row of next.rows) {
          if (updated[row.number]?.revision !== row.revision) delete updated[row.number];
        }
        return updated;
      });
      setValue(next);
    } catch (error) {
      setMessage(displayFailure(error).message);
    } finally {
      setBusy(false);
    }
  }

  function refreshHistory() {
    setHistoryRevision((current) => current + 1);
  }

  function confirm(action: Confirmation) {
    setConfirmed(false);
    setDialogError("");
    setConfirmation(action);
  }

  async function apply() {
    if (!confirmation || !confirmed || busy) return;
    if (confirmation.kind === "commit" && (!value || stale || selected.length === 0)) return;
    setBusy(true);
    setDialogError("");
    setNotice("");
    try {
      if (confirmation.kind === "commit" && value) {
        const receipt = await api(`/api/customer-import/${value.id}/commit`, importReceiptSchema, {
          method: "POST",
          timeout: 60000,
          json: {
            confirmed: true,
            columns: value.mapping,
            decisions: selected.map(([number, choice]) => ({
              number: Number(number),
              revision: choice.revision,
              action: choice.action === "new" ? "new" : "merge",
              target_id: choice.action === "new" ? null : Number(choice.action.split(":")[1]),
            })),
          },
        });
        setValue(null);
        setDecisions({});
        setNotice(
          `导入完成 · 新增 ${receipt.inserted} · 合并 ${receipt.merged} · 跳过 ${receipt.skipped}`,
        );
      } else if (confirmation.kind === "undo") {
        await api(`/api/customer-import/${confirmation.receipt.id}/undo`, importReceiptSchema, {
          method: "POST",
          timeout: 60000,
          json: { confirmed: true },
        });
        setNotice("已撤销此批次。");
      }
      setConfirmation(null);
      requestAnimationFrame(() => resultNotice.current?.focus());
      refreshHistory();
      changed();
    } catch (error) {
      setDialogError(displayFailure(error).message);
      refreshHistory();
    } finally {
      setBusy(false);
    }
  }

  async function exportWorkbook() {
    if (busy) return;
    setBusy(true);
    setMessage("");
    setNotice("");
    try {
      await download("/api/customer-import/export", "Trade Helper 客户与跟进记录.xlsx");
      setNotice("已开始下载客户工作簿。");
    } catch (error) {
      setMessage(displayFailure(error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="settings-pane">
      <div className="settings-content import-content">
        <h1>导入导出</h1>
        {notice && (
          <p role="status" ref={resultNotice} tabIndex={-1}>
            {notice}
          </p>
        )}
        <section aria-label="导出客户">
          <h2>导出客户</h2>
          <p className="muted">XLSX 包含客户字段、标签与跟进记录，可在此处回读。</p>
          <Button disabled={busy} onClick={() => void exportWorkbook()}>
            下载客户工作簿
          </Button>
        </section>
        <section aria-label="导入文件">
          <h2>导入客户</h2>
          <label className="import-file-picker">
            <span className="button">选择 CSV 或 XLSX</span>
            <input
              type="file"
              className="sr-only"
              accept=".csv,.xlsx"
              disabled={busy}
              onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                event.currentTarget.value = "";
                if (file) void stage(file);
              }}
            />
          </label>
          {value && <p className="path">当前预览文件 · {filename}</p>}
          <p className="muted">首行为列名。XLSX 预览第一个工作表。</p>
          {busy && !confirmation && <p role="status">正在处理…</p>}
          {message && (
            <p className="error" role="alert">
              {message}
            </p>
          )}
        </section>
        {value && (
          <>
            <section aria-label="字段映射">
              <h2>字段映射</h2>
              <p>
                {value.source} · {value.total} 行
              </p>
              <div className="import-mapping">
                {value.headers.map((header, index) => (
                  <label className="path" key={index}>
                    第 {index + 1} 列 · {header || "空列名"}
                    <select
                      value={mapping[index] ?? ""}
                      disabled={busy}
                      onChange={(event) => {
                        const fieldName = event.target.value || null;
                        setMapping((current) =>
                          current.map((field, position) =>
                            position === index ? fieldName : field,
                          ),
                        );
                      }}
                    >
                      <option value="">忽略该列</option>
                      {fields.map(([field, label]) => (
                        <option
                          key={field}
                          value={field}
                          disabled={mapping.includes(field) && mapping[index] !== field}
                        >
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
              </div>
              <Button disabled={busy || !stale} onClick={() => void inspect(0)}>
                应用映射并预览
              </Button>
            </section>
            {!stale && (
              <section aria-label="导入预览">
                <h2>逐行预览</h2>
                <p className="muted">预览阶段仅核对资料。可选择每一行的处理方式。</p>
                <Button
                  disabled={
                    busy ||
                    !value.rows.some(
                      (row) =>
                        row.errors.length === 0 &&
                        row.duplicates.length === 0 &&
                        row.same_file_rows.length === 0 &&
                        !decisions[row.number]?.action,
                    )
                  }
                  onClick={() =>
                    setDecisions((current) => {
                      const updated = { ...current };
                      for (const row of value.rows) {
                        if (
                          !row.errors.length &&
                          !row.duplicates.length &&
                          !row.same_file_rows.length &&
                          !updated[row.number]?.action
                        ) {
                          updated[row.number] = { action: "new", revision: row.revision };
                        }
                      }
                      return updated;
                    })
                  }
                >
                  本页无重复项选为新增
                </Button>
                {value.rows.length === 0 && <p>表格中没有数据行。</p>}
                <ol className="import-list">
                  {value.rows.map((row) => (
                    <ImportRow
                      row={row}
                      key={row.number}
                      decision={decisions[row.number]?.action ?? ""}
                      disabled={busy}
                      choose={(decision) =>
                        setDecisions((current) => ({
                          ...current,
                          [row.number]: { action: decision, revision: row.revision },
                        }))
                      }
                    />
                  ))}
                </ol>
                <Pagination
                  total={value.total}
                  limit={value.limit}
                  offset={value.offset}
                  change={(offset) => void inspect(offset)}
                />
                <Button
                  className="primary"
                  disabled={busy || selected.length === 0}
                  onClick={() => confirm({ kind: "commit" })}
                >
                  审核并提交 {selected.length} 行
                </Button>
              </section>
            )}
          </>
        )}
        <section aria-label="导入历史">
          <h2>导入历史</h2>
          {history.kind === "loading" && <p>正在读取批次…</p>}
          {history.kind === "error" && <Failure error={history.error} retry={refreshHistory} />}
          {history.kind === "ready" &&
            (history.value.items.length === 0 ? (
              <p>暂无导入批次。</p>
            ) : (
              <ul className="import-list">
                {history.value.items.map((receipt) => (
                  <li className="import-row" key={receipt.id}>
                    <div>
                      <time dateTime={receipt.created_at}>{displayTime(receipt.created_at)}</time>
                      <p>
                        新增 {receipt.inserted} · 合并 {receipt.merged} · 跳过 {receipt.skipped}
                      </p>
                    </div>
                    {receipt.undone_at ? (
                      <p>已撤销</p>
                    ) : (
                      <Button disabled={busy} onClick={() => confirm({ kind: "undo", receipt })}>
                        撤销此批次
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            ))}
        </section>
      </div>
      {confirmation && (
        <Dialog
          title={confirmation.kind === "commit" ? "确认导入批次" : "确认撤销批次"}
          label={confirmation.kind === "commit" ? "确认导入" : "确认撤销"}
          cancel={() => setConfirmation(null)}
          submit={apply}
          busy={busy}
          disabled={!confirmed}
          destructive
          danger={confirmation.kind === "undo"}
          error={
            dialogError ? (
              <p className="error" role="alert">
                {dialogError}
              </p>
            ) : null
          }
        >
          {confirmation.kind === "commit" ? (
            <p>
              新增 {additions} 行，合并 {selected.length - additions} 行，跳过{" "}
              {(value?.total ?? 0) - selected.length} 行。合并只补充空字段。
            </p>
          ) : (
            <p>
              撤销将移除此批新增的客户并恢复本批补充的字段。若发现后续修改或新增的关联记录，整批保留。
            </p>
          )}
          <label className="checkbox-line">
            <input
              type="checkbox"
              checked={confirmed}
              disabled={busy}
              onChange={(event) => setConfirmed(event.target.checked)}
            />
            {confirmation.kind === "commit" ? "我已核对本批处理方式" : "我确认撤销这一批"}
          </label>
        </Dialog>
      )}
    </main>
  );
}
