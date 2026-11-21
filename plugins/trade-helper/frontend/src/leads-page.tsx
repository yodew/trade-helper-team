import { useState } from "react";
import { displayTime } from "./display-time";
import { api, ApiFailure, displayFailure } from "./api";
import { LeadPreview } from "./lead-preview";
import { confidence, emailStatus, leadBatchSchema, leadBatchesSchema } from "./leads-models";
import type { Lead } from "./leads-models";
import { Button, Failure } from "./primitives";
import { useResource } from "./use-resource";

export function LeadsPage({ changed }: { readonly changed: () => void }) {
  const [batchId, setBatchId] = useState("");
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState<Lead | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState<ApiFailure | null>(null);
  const batches = useResource("/api/leads", leadBatchesSchema, revision);
  const current = batchId || (batches.kind === "ready" ? batches.value.batches[0]?.id : undefined);
  const batch = useResource(current ? `/api/leads/${current}` : null, leadBatchSchema, revision);

  function refresh() {
    setRevision((value) => value + 1);
  }
  async function stage(file: File) {
    setBusy(true);
    setError(null);
    setNotice("");
    try {
      if (file.size > 1024 * 1024)
        throw new ApiFailure("LEAD_INPUT_TOO_LARGE", "候选文件不能超过 1 MB。");
      const result = await api("/api/leads", leadBatchSchema, {
        method: "POST",
        body: new Blob([file], { type: "application/json" }),
      });
      setBatchId(result.id);
      setNotice(`已暂存 ${result.candidates.length} 个候选。`);
      refresh();
    } catch (failure) {
      setError(displayFailure(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="settings-pane">
      <div className="settings-content leads-content">
        <h1>潜客</h1>
        <section aria-label="候选批次">
          <label>
            暂存研究文件（JSON）
            <input
              type="file"
              accept=".json,application/json"
              disabled={busy}
              onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                event.currentTarget.value = "";
                if (file) void stage(file);
              }}
            />
          </label>
          <p className="muted">上传已有来源的研究结果。暂存会重新排序，确认入库后才新增客户。</p>
          {busy && <p role="status">正在暂存候选…</p>}
          {error && (
            <p role="alert" className="error">
              {error.message}
            </p>
          )}
          {notice && <p role="status">{notice}</p>}
          {batches.kind === "error" && <Failure error={batches.error} retry={refresh} />}
          {batches.kind === "loading" && <p role="status">正在读取候选批次…</p>}
          {batches.kind === "ready" && batches.value.batches.length === 0 && (
            <p>还没有暂存的候选。</p>
          )}
          {batches.kind === "ready" && batches.value.batches.length > 0 && (
            <label>
              研究批次
              <select
                value={current ?? ""}
                onChange={(event) => {
                  setBatchId(event.target.value);
                  setNotice("");
                }}
              >
                {batches.value.batches.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.product} · {displayTime(item.staged_at)} · {item.count} 个
                  </option>
                ))}
              </select>
            </label>
          )}
        </section>
        {batch.kind === "error" && <Failure error={batch.error} retry={refresh} />}
        {current && batch.kind === "loading" && <p role="status">正在读取候选…</p>}
        {batch.kind === "ready" && batch.value.id === current && (
          <section aria-label="候选排名">
            <p className="muted">
              研究基准 {batch.value.request.as_of_date} · 近 {batch.value.request.timeframe_months}{" "}
              个月 · 合并 {batch.value.deduplicated} 条重复候选
            </p>
            <ol className="leads-list">
              {batch.value.candidates.map((lead) => (
                <li key={lead.candidate_id}>
                  <div className="lead-row">
                    <div>
                      <h2>{lead.company}</h2>
                      <p>
                        {lead.country || "市场待核实"} · {lead.score} 分 ·{" "}
                        {confidence[lead.confidence]}
                      </p>
                    </div>
                    <Button onClick={() => setSelected(lead)}>预览入库</Button>
                  </div>
                  <details>
                    <summary>证据与联系方式</summary>
                    <p>
                      {emailStatus[lead.email_status]} · 查找日期{" "}
                      {lead.contact_research.searched_at || "未提供"}
                    </p>
                    <p>
                      最近需求证据{" "}
                      {lead.most_recent_demand_date
                        ? displayTime(lead.most_recent_demand_date)
                        : "未提供"}
                    </p>
                    {lead.website && (
                      <a href={lead.website} target="_blank" rel="noreferrer">
                        候选官网
                      </a>
                    )}
                    <ul>
                      {lead.evidence.map((source, index) => (
                        <li key={`${source.url}-${index}`}>
                          <a href={source.url} target="_blank" rel="noreferrer">
                            {source.title || source.url}
                          </a>
                          {source.event_date && ` · ${displayTime(source.event_date)}`}
                          {source.summary && <p>{source.summary}</p>}
                        </li>
                      ))}
                      {lead.contacts.map((contact, index) => (
                        <li key={`${contact.value}-${index}`}>
                          {contact.value} · 验证日期 {contact.last_verified_date || "未提供"} ·{" "}
                          <a href={contact.source_url} target="_blank" rel="noreferrer">
                            出处
                          </a>
                        </li>
                      ))}
                    </ul>
                    {lead.gaps.length > 0 && <p className="muted">{lead.gaps.join("；")}</p>}
                  </details>
                </li>
              ))}
            </ol>
            {selected && (
              <LeadPreview
                batch={batch.value.id}
                lead={selected}
                close={() => setSelected(null)}
                saved={(id) => {
                  setSelected(null);
                  setNotice(`已新增客户，编号 ${id}。可在客户页查看。`);
                  changed();
                }}
              />
            )}
          </section>
        )}
      </div>
    </main>
  );
}
