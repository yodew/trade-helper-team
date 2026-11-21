import type { ImportRow as PreviewRow } from "./import-models";
import { fields } from "./models";

const labels = new Map<string, string>(fields);

export function ImportRow({
  row,
  decision,
  choose,
  disabled,
}: {
  readonly row: PreviewRow;
  readonly decision: string;
  readonly disabled: boolean;
  readonly choose: (decision: string) => void;
}) {
  return (
    <li className="import-row">
      <h3>第 {row.number} 行</h3>
      <dl className="settings-facts path">
        {Object.entries(row.values).map(([field, value]) => (
          <div className="lead-field" key={field}>
            <dt>{labels.get(field) ?? field}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {row.errors.length > 0 && (
        <ul className="error">
          {row.errors.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      )}
      {row.same_file_rows.length > 0 && <p>表内可能重复 · 第 {row.same_file_rows.join("、")} 行</p>}
      {row.duplicates.length > 0 && (
        <ul aria-label="可能重复的客户">
          {row.duplicates.map((candidate) => (
            <li className="path" key={candidate.customer_id}>
              客户 {candidate.customer_id} · {candidate.company || candidate.name || "未命名"} ·{" "}
              {candidate.reasons.join("、")}
            </li>
          ))}
        </ul>
      )}
      {(row.archived_tags > 0 || row.archived_events > 0) && (
        <p>
          历史资料 · {row.archived_tags} 个标签 · {row.archived_events} 条跟进 · 可随新增客户恢复
        </p>
      )}
      {row.errors.length === 0 && (
        <label>
          第 {row.number} 行处理方式
          <select
            disabled={disabled}
            value={decision}
            onChange={(event) => choose(event.target.value)}
          >
            <option value="">尚未选择</option>
            <option value="skip">跳过</option>
            <option value="new">新增客户</option>
            {row.archived_tags === 0 &&
              row.archived_events === 0 &&
              row.duplicates.map((candidate) => (
                <option key={candidate.customer_id} value={`merge:${candidate.customer_id}`}>
                  合并到客户 {candidate.customer_id} · {candidate.company || candidate.name}
                </option>
              ))}
          </select>
        </label>
      )}
    </li>
  );
}
