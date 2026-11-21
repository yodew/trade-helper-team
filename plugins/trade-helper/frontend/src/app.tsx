import { useLayoutEffect, useRef, useState } from "react";
import { CalendarDays, Users, Settings, MessageSquare, Search, Mail, Import } from "lucide-react";
import { useTheme } from "./theme";
import { AssistantPanel } from "./assistant-panel";
import { ImportPage } from "./import-page";
import { MailPage } from "./mail-page";
import { LeadsPage } from "./leads-page";
import { SettingsPage } from "./settings-page";
import { followupSchema, pageSchema, unreachable } from "./models";
import type { Bucket, CustomerId, FollowupPage, Page, View } from "./models";
import { useResource } from "./use-resource";
import type { Resource } from "./use-resource";
import { Button, Empty, Failure, Pagination } from "./primitives";
import { CustomerList } from "./customer-list";
import { CustomerDetail } from "./customer-detail";
import { ListHeader } from "./list-header";

export type Draft = { readonly content: string; readonly nextDate: string };
const blankDraft: Draft = { content: "", nextDate: "" };
export function App() {
  const [page, setPage] = useState<"workspace" | "settings" | "leads" | "mail" | "import">(
    "workspace",
  );
  const settings = page === "settings";
  const [visitedMail, setVisitedMail] = useState(false);
  const [assistant, setAssistant] = useState(false);
  const theme = useTheme();
  const [view, setView] = useState<View>("followups");
  const [bucket, setBucket] = useState<Bucket>("all");
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState({ country: "", stage: "", priority: "", tag: "" });
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<CustomerId | null>(null);
  const detail = useRef<HTMLElement>(null);
  const list = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (selected !== null && window.matchMedia?.("(max-width: 1100px)").matches) {
      detail.current?.focus();
    }
  }, [selected]);
  const [revision, setRevision] = useState(0);
  const [drafts, setDrafts] = useState<Readonly<Record<number, Draft>>>({});
  const limit = 30;
  const params = new URLSearchParams({ query, limit: String(limit), offset: String(offset) });
  if (view === "followups") params.set("view", bucket);
  else
    Object.entries(filters).forEach(([key, value]) => {
      if (value) params.set(key, value);
    });
  const url = `/api/${view}?${params.toString()}`;
  const followups = useResource(view === "followups" ? url : null, followupSchema, revision);
  const customers = useResource(view === "customers" ? url : null, pageSchema, revision);
  const resource: Resource<Page | FollowupPage> = view === "followups" ? followups : customers;
  function refresh() {
    setRevision((current) => current + 1);
  }
  function switchView(next: View) {
    setPage("workspace");
    if (next === view) return;
    setView(next);
    setOffset(0);
    setSelected(null);
    setQuery("");
  }
  function changePage(next: number) {
    setOffset(next);
    setSelected(null);
  }
  const counts =
    followups.kind === "ready" && view === "followups" ? followups.value.summary : null;
  let content;
  switch (resource.kind) {
    case "loading":
      content = <Empty>正在加载客户列表…</Empty>;
      break;
    case "error":
      content = <Failure error={resource.error} retry={refresh} />;
      break;
    case "ready":
      content = <CustomerList page={resource.value} selected={selected} choose={setSelected} />;
      break;
    default:
      return unreachable(resource);
  }
  return (
    <div className={`app-shell ${selected !== null ? "has-selection" : ""}`}>
      <aside className="navigation">
        <div className="brand">
          <strong>Trade Helper</strong>
          <span>外贸助手</span>
        </div>
        <nav aria-label="工作台导航">
          <Button
            className={`nav-item ${page === "workspace" && view === "followups" ? "active" : ""}`}
            aria-current={page === "workspace" && view === "followups" ? "page" : undefined}
            onClick={() => switchView("followups")}
          >
            <CalendarDays size={22} />
            今日跟进
          </Button>
          <Button
            className={`nav-item ${page === "workspace" && view === "customers" ? "active" : ""}`}
            aria-current={page === "workspace" && view === "customers" ? "page" : undefined}
            onClick={() => switchView("customers")}
          >
            <Users size={22} />
            客户
          </Button>
          <Button
            className={`nav-item ${page === "import" ? "active" : ""}`}
            aria-current={page === "import" ? "page" : undefined}
            onClick={() => setPage("import")}
          >
            <Import size={22} />
            导入导出
          </Button>
          <Button
            className={`nav-item ${page === "leads" ? "active" : ""}`}
            aria-current={page === "leads" ? "page" : undefined}
            onClick={() => setPage("leads")}
          >
            <Search size={22} />
            潜客
          </Button>
          <Button
            className={`nav-item ${page === "mail" ? "active" : ""}`}
            aria-current={page === "mail" ? "page" : undefined}
            onClick={() => {
              setVisitedMail(true);
              setPage("mail");
            }}
          >
            <Mail size={22} />
            邮件
          </Button>
          <Button
            className={`nav-item ${settings ? "active" : ""}`}
            aria-current={settings ? "page" : undefined}
            onClick={() => setPage("settings")}
          >
            <Settings size={22} />
            设置
          </Button>
          <Button className="nav-item" aria-haspopup="dialog" onClick={() => setAssistant(true)}>
            <MessageSquare size={22} />
            助手
          </Button>
        </nav>
        <p className="local-label">本地工作台</p>
      </aside>
      {assistant && <AssistantPanel close={() => setAssistant(false)} />}
      {settings && <SettingsPage theme={theme} changed={refresh} />}
      {page === "import" && <ImportPage changed={refresh} />}
      {page === "leads" && <LeadsPage changed={refresh} />}
      {visitedMail && <MailPage hidden={page !== "mail"} changed={refresh} />}
      <div className="workspace" hidden={page !== "workspace"}>
        <main className="list-pane" ref={list}>
          <ListHeader
            key={view}
            view={view}
            bucket={bucket}
            counts={counts}
            filters={filters}
            referenceDate={
              followups.kind === "ready" && view === "followups"
                ? followups.value.reference_date
                : null
            }
            setFilters={(value) => {
              setFilters(value);
              setOffset(0);
              setSelected(null);
            }}
            setQuery={(value) => {
              setQuery(value);
              setOffset(0);
              setSelected(null);
            }}
            setBucket={(value) => {
              setBucket(value);
              setOffset(0);
              setSelected(null);
            }}
            refresh={refresh}
          />

          <div className="list-scroll" aria-busy={resource.kind === "loading"}>
            {content}
          </div>
          {resource.kind === "ready" && (
            <Pagination
              total={resource.value.total}
              offset={offset}
              limit={limit}
              change={changePage}
            />
          )}
        </main>
        <aside className="detail-pane" aria-label="客户详情" tabIndex={-1} ref={detail}>
          {selected === null ? (
            <Empty>
              <h2>选择一位客户</h2>
              <p>查看资料、沟通记录并安排下次跟进。</p>
            </Empty>
          ) : (
            <CustomerDetail
              key={selected}
              id={selected}
              revision={revision}
              saved={refresh}
              back={() => {
                setSelected(null);
                requestAnimationFrame(() => {
                  const row = document.getElementById(`customer-select-${selected}`);
                  (row ?? list.current?.querySelector("input"))?.focus();
                });
              }}
              draft={drafts[selected] ?? blankDraft}
              setDraft={(draft) => setDrafts({ ...drafts, [selected]: draft })}
            />
          )}
        </aside>
      </div>
    </div>
  );
}
