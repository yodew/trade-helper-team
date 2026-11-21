import { useState } from "react";
import { api, displayFailure } from "./api";
import type { ApiFailure } from "./api";
import { Dialog } from "./dialog";
import { leadConfirmationSchema, leadPreviewSchema } from "./leads-models";
import { Failure } from "./primitives";
import { useResource } from "./use-resource";
import type { Lead } from "./leads-models";

const labels: Readonly<Record<string, string>> = {
  company: "公司",
  country: "国家",
  source: "来源",
  stage: "阶段",
  interested_products: "意向产品",
  email: "邮箱",
  phone: "电话",
  whatsapp: "WhatsApp",
  notes: "备注",
};

type Props = {
  readonly batch: string;
  readonly lead: Lead;
  readonly close: () => void;
  readonly saved: (id: number) => void;
};

function displayField(key: string, value: string | null) {
  if (key === "stage") return "潜在客户";
  if (key === "source" && value === "potential-customer-research") return "潜客研究";
  return value || "未填写";
}

export function LeadPreview({ batch, lead, close, saved }: Props) {
  const [revision, setRevision] = useState(0);
  const [reviewed, setReviewed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiFailure | null>(null);
  const params = new URLSearchParams({ batch_id: batch, candidate_id: lead.candidate_id });
  const result = useResource(`/api/leads/preview?${params}`, leadPreviewSchema, revision);
  const preview = result.kind === "ready" ? result.value : null;
  const canConfirm =
    preview !== null && preview.duplicates.length === 0 && preview.imported_customer_id === null;
  function reload() {
    setError(null);
    setReviewed(false);
    setRevision((current) => current + 1);
  }
  async function confirm() {
    if (!canConfirm || !reviewed || busy || error) return;
    setBusy(true);
    try {
      const created = await api("/api/leads/confirm", leadConfirmationSchema, {
        method: "POST",
        json: { ...preview.selection, revision: preview.revision, reviewed: true },
      });
      saved(created.customer_id);
    } catch (failure) {
      setError(displayFailure(failure));
      setReviewed(false);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog
      title="入库预览"
      cancel={close}
      submit={confirm}
      label="确认新增客户"
      busy={busy}
      destructive
      disabled={!canConfirm || !reviewed || error !== null}
      error={error && <Failure error={error} retry={reload} />}
    >
      {result.kind === "loading" && <p role="status">正在检查客户库中的重复记录…</p>}
      {result.kind === "error" && <Failure error={result.error} retry={reload} />}
      {preview && (
        <>
          {preview.imported_customer_id !== null && (
            <p role="status">此候选已入库，客户编号 {preview.imported_customer_id}。</p>
          )}
          {preview.duplicates.length > 0 && (
            <>
              <p>以下客户与候选资料重复，已阻止新增。</p>
              <ul>
                {preview.duplicates.map((match) => (
                  <li key={match.id}>
                    {match.company || "未填写公司"}（编号 {match.id}，{match.reasons.join("、")}）
                  </li>
                ))}
              </ul>
            </>
          )}
          {preview.warnings.length > 0 && (
            <ul aria-label="需复核的资料">
              {preview.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          )}
          <h3>拟写入资料</h3>
          <dl className="settings-facts path">
            {Object.entries(preview.fields).map(([key, value]) => (
              <div className="lead-field" key={key}>
                <dt>{labels[key] ?? key}</dt>
                <dd>{displayField(key, value)}</dd>
              </div>
            ))}
          </dl>
          {canConfirm && (
            <label className="checkbox-line">
              <input
                type="checkbox"
                checked={reviewed}
                disabled={busy}
                onChange={(event) => setReviewed(event.target.checked)}
              />
              我已核对资料与复核提示，选择将此候选新增为客户
            </label>
          )}
        </>
      )}
    </Dialog>
  );
}
