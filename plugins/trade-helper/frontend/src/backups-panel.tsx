import { useState } from "react";
import { displayTime } from "./display-time";
import { api, displayFailure } from "./api";
import type { ApiFailure } from "./api";
import { useResource } from "./use-resource";
import { Button, Failure } from "./primitives";
import { BusyLabel, Dialog } from "./dialog";
import { backupSchema, backupsSchema, restoredSchema, restoreSchema } from "./settings-models";
import type { Restore } from "./settings-models";

const tableLabels: Readonly<Record<string, string>> = {
  customers: "客户",
  customer_tags: "客户标签",
  customer_events: "跟进记录",
  send_plans: "邮件计划",
  email_deliveries: "投递记录",
  trade_helper_migrations: "迁移记录",
  trade_helper_customer_imports: "导入批次",
};

type Props = { readonly changed: () => void };
export function BackupsPanel({ changed }: Props) {
  const [revision, setRevision] = useState(0);
  const list = useResource("/api/backups", backupsSchema, revision);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFailure | null>(null);
  const [proposal, setProposal] = useState<Restore | null>(null);
  const [message, setMessage] = useState("");
  async function run(backupId?: string) {
    if (busy) return;
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      if (backupId)
        setProposal(
          await api("/api/backups/preview", restoreSchema, {
            method: "POST",
            json: { backup_id: backupId },
            timeout: 120000,
          }),
        );
      else {
        await api("/api/backups", backupSchema, { method: "POST", timeout: 120000 });
        setRevision((value) => value + 1);
        setMessage("备份已创建。");
      }
    } catch (failure) {
      setError(displayFailure(failure));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="cluster">
        <Button disabled={busy} onClick={() => void run()}>
          <BusyLabel busy={busy} label="创建备份" />
        </Button>
        <Button disabled={busy} onClick={() => setRevision((value) => value + 1)}>
          刷新备份
        </Button>
      </div>
      <p className="muted">
        备份包含客户数据库，不包含邮箱密码。显示最近 100
        份；恢复会替换当前数据库，并先保存恢复前备份。
      </p>
      {message && (
        <p role="status" className="path">
          {message}
        </p>
      )}
      {error && (
        <p role="alert" className="error">
          {error.message}
        </p>
      )}
      {list.kind === "loading" && <p role="status">正在读取备份…</p>}
      {list.kind === "error" && (
        <Failure error={list.error} retry={() => setRevision((value) => value + 1)} />
      )}
      {list.kind === "ready" &&
        (list.value.items.length === 0 ? (
          <p className="muted">还没有备份。</p>
        ) : (
          <ul className="backup-list">
            {list.value.items.map((item) => (
              <li key={item.id}>
                <div>
                  <span>{displayTime(item.created_at)}</span>
                  <p className="muted path">
                    {item.id} · {(item.byte_count / 1024).toFixed(1)} KB
                  </p>
                </div>
                <Button disabled={busy} onClick={() => void run(item.id)}>
                  预览恢复
                </Button>
              </li>
            ))}
          </ul>
        ))}
      {proposal && (
        <RestoreDialog
          proposal={proposal}
          close={() => setProposal(null)}
          saved={(safety) => {
            setMessage(`已恢复。恢复前备份：${safety}`);
            setProposal(null);
            setRevision((value) => value + 1);
            changed();
          }}
        />
      )}
    </>
  );
}
function RestoreDialog({
  proposal,
  close,
  saved,
}: {
  readonly proposal: Restore;
  readonly close: () => void;
  readonly saved: (safety: string) => void;
}) {
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFailure | null>(null);
  async function submit() {
    if (!confirmed || busy || error) return;
    setBusy(true);
    try {
      const result = await api("/api/backups/restore", restoredSchema, {
        method: "POST",
        json: { backup_id: proposal.backup_id, preview_id: proposal.preview_id, confirmed: true },
        timeout: 120000,
      });
      saved(result.safety_backup_id);
    } catch (failure) {
      setError(displayFailure(failure));
    } finally {
      setBusy(false);
    }
  }
  const tables = [
    ...new Set([...proposal.current_counts, ...proposal.backup_counts].map((item) => item.table)),
  ];
  return (
    <Dialog
      title="确认恢复数据库"
      cancel={close}
      submit={submit}
      label="确认恢复"
      busy={busy}
      disabled={!confirmed || error !== null}
      destructive
      danger
      error={
        error && (
          <p role="alert" className="error">
            {error.message} 请取消并重新预览；操作结果不确定时先刷新核实。
          </p>
        )
      }
    >
      <p className="path">{proposal.backup_id}</p>
      <p>
        恢复将替换当前资料。此后新增的资料只保留在恢复前自动备份中。预览五分钟有效；资料发生变化后需重新预览。
      </p>
      <div className="counts-scroll">
        <table className="restore-counts">
          <thead>
            <tr>
              <th scope="col">资料类别</th>
              <th scope="col">当前条数</th>
              <th scope="col">备份条数</th>
            </tr>
          </thead>
          <tbody>
            {tables.map((table) => (
              <tr key={table}>
                <th scope="row">{tableLabels[table] ?? `扩展数据 · ${table}`}</th>
                <td>{proposal.current_counts.find((item) => item.table === table)?.rows ?? 0}</td>
                <td>{proposal.backup_counts.find((item) => item.table === table)?.rows ?? 0}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <label className="checkbox-line">
        <input
          type="checkbox"
          checked={confirmed}
          disabled={busy}
          onChange={(event) => setConfirmed(event.target.checked)}
        />
        我已核对预览，确认用这份备份替换当前数据库。
      </label>
    </Dialog>
  );
}
