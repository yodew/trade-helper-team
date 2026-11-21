from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from .database import CustomerDatabase


CARD_URI = "ui://trade-helper/customer-card-v4.html"
CARD_MIME_TYPE = "text/html;profile=mcp-app"


CUSTOMER_CARD_HTML = r"""
<main id="card" class="shell" aria-live="polite">
  <div class="loading"><span></span><span></span><span></span><p>正在加载客户资料…</p></div>
</main>
<style>
  :root {
    color-scheme: light dark;
    font: 15px/1.5 ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --accent: #2563d9; --accent-soft: #edf4ff; --ink: #182033; --muted: #667085;
    --line: #e6e9ef; --surface: #ffffff; --subtle: #f7f9fc; --danger: #b42318; --success: #12715b;
  }
  @media (prefers-color-scheme: dark) {
    :root { --accent: #79a7ff; --accent-soft: #172744; --ink: #f3f5fa; --muted: #a9b1c1; --line: #343b49; --surface: #20242d; --subtle: #282d37; --danger: #ff9b8e; --success: #76d4ba; }
  }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 8px; background: transparent; color: var(--ink); }
  button, input, select, textarea { font: inherit; }
  button { cursor: pointer; }
  .shell { position: relative; overflow: hidden; border: 1px solid var(--line); border-radius: 14px; background: var(--surface); color: var(--ink); box-shadow: 0 4px 18px color-mix(in srgb, #101828 8%, transparent); }
  .shell::before { content: ""; position: absolute; inset: 0 auto 0 0; width: 5px; background: var(--accent); }
  .content { padding: 26px 28px 24px 32px; }
  .header { display: flex; align-items: flex-start; justify-content: space-between; gap: 18px; }
  .identity { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px 16px; min-width: 0; }
  h2 { margin: 0; font-size: 27px; line-height: 1.15; letter-spacing: -.02em; }
  .company { font-size: 20px; color: var(--muted); }
  .stage { color: var(--accent); font-weight: 650; }
  .utilities { display: flex; gap: 6px; flex: none; }
  .utility { border: 0; background: transparent; color: var(--muted); padding: 5px 7px; border-radius: 7px; }
  .utility:hover, .utility:focus-visible { color: var(--accent); background: var(--accent-soft); outline: none; }
  .followup-spotlight { display: flex; align-items: baseline; gap: 16px; margin: 22px 0 18px; padding: 17px 18px; border: 1px solid color-mix(in srgb, var(--accent) 18%, var(--line)); border-radius: 10px; background: var(--accent-soft); }
  .followup-spotlight .label { color: var(--muted); }
  .followup-date { color: var(--accent); font-size: 23px; font-weight: 700; letter-spacing: .01em; }
  .facts { display: grid; gap: 0; border-bottom: 1px solid var(--line); }
  .fact { display: grid; grid-template-columns: minmax(118px, .55fr) minmax(0, 1.45fr); gap: 16px; padding: 13px 6px; border-top: 1px solid var(--line); }
  .fact-label { color: var(--muted); }
  .fact-value { overflow-wrap: anywhere; }
  .activity { padding: 17px 6px 7px; }
  .activity-heading { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 6px; }
  .activity-title { font-weight: 650; }
  .activity-date { color: var(--muted); font-variant-numeric: tabular-nums; }
  .activity-copy { margin: 0; color: color-mix(in srgb, var(--ink) 82%, var(--muted)); }
  .actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 19px; padding-top: 18px; border-top: 1px solid var(--line); }
  .action { min-height: 42px; border: 1px solid var(--accent); border-radius: 9px; padding: 9px 16px; background: transparent; color: var(--accent); font-weight: 620; }
  .action.primary { background: var(--accent); color: white; }
  .action:hover, .action:focus-visible { filter: brightness(.97); box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent); outline: none; }
  .disclosure { display: flex; justify-content: space-between; align-items: center; width: 100%; margin-top: 17px; padding: 15px 6px 2px; border: 0; border-top: 1px solid var(--line); background: transparent; color: var(--ink); text-align: left; }
  .details { margin-top: 12px; padding: 14px; border-radius: 10px; background: var(--subtle); }
  .details[hidden], .panel[hidden], .notice[hidden] { display: none; }
  .detail-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 11px 18px; }
  .detail-item span { display: block; color: var(--muted); font-size: 12px; }
  .events { margin: 14px 0 0; padding: 12px 0 0; border-top: 1px solid var(--line); list-style: none; }
  .events li + li { margin-top: 8px; }
  .events time { color: var(--muted); margin-right: 8px; }
  .panel { margin-top: 14px; padding: 16px; border: 1px solid var(--line); border-radius: 10px; background: var(--subtle); }
  .panel h3 { margin: 0 0 12px; font-size: 16px; }
  .form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  label { display: grid; gap: 5px; color: var(--muted); font-size: 12px; }
  input, select, textarea { width: 100%; border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; background: var(--surface); color: var(--ink); }
  textarea { min-height: 74px; resize: vertical; }
  input:focus, select:focus, textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 14%, transparent); outline: none; }
  .panel-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }
  .small { border: 1px solid var(--line); border-radius: 8px; padding: 7px 11px; background: var(--surface); color: var(--ink); }
  .small.save { border-color: var(--accent); background: var(--accent); color: white; }
  .notice { margin-top: 12px; padding: 9px 11px; border-radius: 8px; background: color-mix(in srgb, var(--success) 10%, var(--surface)); color: var(--success); }
  .error { color: var(--danger); }
  .loading { display: grid; grid-template-columns: repeat(3, 7px); justify-content: center; gap: 5px; padding: 40px 20px; color: var(--muted); text-align: center; }
  .loading span { width: 7px; height: 7px; border-radius: 50%; background: var(--accent); animation: pulse 1s infinite alternate; }
  .loading span:nth-child(2) { animation-delay: .2s; }.loading span:nth-child(3) { animation-delay: .4s; }.loading p { grid-column: 1 / -1; margin: 5px 0 0; }
  @keyframes pulse { to { opacity: .25; transform: translateY(-2px); } }
  @media (max-width: 560px) {
    .content { padding: 19px 17px 17px 21px; }.header { align-items: flex-start; }.identity { display: grid; gap: 2px; } h2 { font-size: 23px; }.company { font-size: 16px; }
    .followup-spotlight { display: grid; gap: 2px; }.followup-date { font-size: 20px; }.fact { grid-template-columns: 90px minmax(0, 1fr); }.form-grid, .detail-grid { grid-template-columns: 1fr; }.action { flex: 1 1 auto; }
  }
</style>
<script type="module">
  const root = document.getElementById("card");
  let latest = null;
  let bootstrapInFlight = false;

  function esc(value) {
    return String(value ?? "未记录").replace(/[&<>'"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[c]));
  }

  function render(result) {
    result = normalizeResult(result);
    const summary = result?.structuredContent;
    const customer = result?._meta?.customer;
    if (!summary || !customer) return;
    latest = summary;
    const events = customer.events || [];
    const latestEvent = events[0];
    const eventItems = events.map(event => `<li><time>${esc(event.event_at)}</time>${esc(event.event_type)} · ${esc(event.content)}</li>`).join("") || "<li>暂无跟进记录</li>";
    const nextFollowup = customer.next_follow_up_at || "尚未安排";
    root.innerHTML = `
      <div class="content">
        <header class="header"><div class="identity"><h2>${esc(summary.display_name)}</h2><span class="company">${esc(summary.company)}</span><span class="stage">${esc(stageLabel(summary.stage))}</span></div>
          <div class="utilities"><button class="utility" id="edit" type="button">编辑资料</button><button class="utility" id="refresh" type="button">刷新</button></div></header>
        <section class="followup-spotlight"><span class="label">下次跟进</span><strong class="followup-date">${esc(nextFollowup)}</strong></section>
        <section class="facts"><div class="fact"><span class="fact-label">邮箱</span><span class="fact-value">${esc(customer.email)}</span></div><div class="fact"><span class="fact-label">产品兴趣</span><span class="fact-value">${esc(customer.interested_products)}</span></div></section>
        <section class="activity"><div class="activity-heading"><span class="activity-title">最近动态</span><span class="activity-date">${esc(latestEvent?.event_at || "暂无")}</span></div><p class="activity-copy">${esc(latestEvent?.content || "暂时没有客户动态")}</p></section>
        <div class="actions"><button class="action primary" id="followup" type="button">添加跟进</button><button class="action" id="sample-email" type="button">发送样品邮件</button></div>
        <button class="disclosure" id="toggle-details" type="button" aria-expanded="false"><span>查看完整资料与历史</span><span aria-hidden="true">展开</span></button>
        <section class="details" id="details" hidden><div class="detail-grid">
          <div class="detail-item"><span>国家 / 城市</span>${esc([customer.country, customer.city].filter(Boolean).join(" · "))}</div><div class="detail-item"><span>WhatsApp</span>${esc(customer.whatsapp)}</div>
          <div class="detail-item"><span>优先级</span>${esc(priorityLabel(customer.priority))}</div><div class="detail-item"><span>标签</span>${esc((customer.tags || []).join("、"))}</div>
          <div class="detail-item"><span>电话</span>${esc(customer.phone)}</div><div class="detail-item"><span>来源</span>${esc(customer.source)}</div>
          <div class="detail-item"><span>备注</span>${esc(customer.notes)}</div></div><ul class="events">${eventItems}</ul></section>
        <section class="panel" id="edit-panel" hidden><h3>编辑客户资料</h3><div class="form-grid">
          <label>姓名<input id="f-name" value="${esc(customer.name || "")}"></label><label>公司<input id="f-company" value="${esc(customer.company || "")}"></label>
          <label>邮箱<input id="f-email" type="email" value="${esc(customer.email || "")}"></label><label>国家<input id="f-country" value="${esc(customer.country || "")}"></label>
          <label>阶段<select id="f-stage"><option value="">未分级</option><option value="potential customer">意向客户</option><option value="follow-up needed">待跟进</option><option value="quoted">已报价</option><option value="sample sent">已寄样</option><option value="customer">已成交</option></select></label>
          <label>优先级<select id="f-priority"><option value="">未设置</option><option value="high">高</option><option value="medium">中</option><option value="low">低</option></select></label>
          <label style="grid-column:1/-1">产品兴趣<textarea id="f-products">${esc(customer.interested_products || "")}</textarea></label></div>
          <div class="panel-actions"><button class="small" data-close="edit-panel">取消</button><button class="small save" id="save-edit">保存修改</button></div></section>
        <section class="panel" id="followup-panel" hidden><h3>添加跟进</h3><label>跟进内容<textarea id="followup-content" placeholder="记录客户反馈、报价进展或下一步安排"></textarea></label><label style="margin-top:10px">下次跟进日期<input id="followup-date" type="date" value="${esc(customer.next_follow_up_at || "")}"></label>
          <div class="panel-actions"><button class="small" data-close="followup-panel">取消</button><button class="small save" id="save-followup">保存跟进</button></div></section>
        <p class="notice" id="notice" hidden></p>
      </div>`;
    bindInteractions(customer);
  }

  function bindInteractions(customer) {
    document.getElementById("refresh").addEventListener("click", refresh);
    document.getElementById("edit").addEventListener("click", () => openPanel("edit-panel"));
    document.getElementById("followup").addEventListener("click", () => openPanel("followup-panel"));
    document.getElementById("sample-email").addEventListener("click", () => startSampleEmail(customer));
    document.getElementById("toggle-details").addEventListener("click", event => { const details = document.getElementById("details"); details.hidden = !details.hidden; event.currentTarget.setAttribute("aria-expanded", String(!details.hidden)); event.currentTarget.lastElementChild.textContent = details.hidden ? "展开" : "收起"; });
    document.querySelectorAll("[data-close]").forEach(button => button.addEventListener("click", () => document.getElementById(button.dataset.close).hidden = true));
    document.getElementById("save-edit").addEventListener("click", () => saveEdit(customer));
    document.getElementById("save-followup").addEventListener("click", () => saveFollowup(customer));
    document.getElementById("f-stage").value = customer.stage || ""; document.getElementById("f-priority").value = customer.priority || "";
  }

  function openPanel(id) { document.querySelectorAll(".panel").forEach(panel => panel.hidden = panel.id !== id); document.getElementById(id).hidden = false; document.getElementById(id).querySelector("input,textarea,select")?.focus(); }
  function showNotice(message, error = false) { const notice = document.getElementById("notice"); notice.hidden = false; notice.textContent = message; notice.classList.toggle("error", error); }

  async function saveEdit(customer) {
    const changes = { name: val("f-name"), company: val("f-company"), email: val("f-email"), country: val("f-country"), stage: val("f-stage"), priority: val("f-priority"), interested_products: val("f-products") };
    try { await window.openai.callTool("customer_update", { customer_id: latest.customer_id, changes, expected_updated_at: customer.updated_at || "" }); await refresh(); showNotice("客户资料已更新"); }
    catch (error) { showNotice(`保存失败：${error?.message || error}`, true); }
  }
  async function saveFollowup(customer) {
    const content = val("followup-content"); if (!content) { showNotice("请填写跟进内容", true); return; }
    try { await window.openai.callTool("customer_add_event", { customer_id: latest.customer_id, event_type: "follow_up", content, next_follow_up_at: val("followup-date"), expected_updated_at: customer.updated_at || "" }); await refresh(); showNotice("跟进已保存"); }
    catch (error) { showNotice(`保存失败：${error?.message || error}`, true); }
  }
  function val(id) { return document.getElementById(id).value.trim(); }
  function stageLabel(value) { return ({"potential customer":"意向客户","follow-up needed":"待跟进","quoted":"已报价","sample sent":"已寄样","customer":"已成交","inactive":"沉默客户"})[value] || value || "未分级"; }
  function priorityLabel(value) { return ({high:"高",medium:"中",low:"低"})[value] || value || "未设置"; }
  async function startSampleEmail(customer) {
    const prompt = `为客户 ${customer.name || customer.company || customer.email}（${customer.email}）准备样品邮件，先预览，不要发送。`;
    if (window.openai?.sendFollowUpMessage) await window.openai.sendFollowUpMessage({ prompt, scrollToBottom: true });
    else await rpc("ui/message", { role: "user", content: [{ type: "text", text: prompt }] });
  }

  function normalizeResult(value) {
    if (!value) return null;
    if (value.structuredContent || value._meta) return value;
    for (const key of ["result", "mcp_tool_result", "mcpToolResult", "call_tool_result", "callToolResult"]) {
      const nested = normalizeResult(value[key]);
      if (nested?.structuredContent || nested?._meta) return nested;
    }
    return value;
  }

  function resultFromOpenAiGlobals() {
    const bridge = window.openai;
    if (!bridge) return null;
    const metadata = bridge.toolResponseMetadata || {};
    const envelope = normalizeResult(metadata) || {};
    return normalizeResult({
      structuredContent: envelope.structuredContent || bridge.toolOutput,
      _meta: envelope._meta || metadata._meta || metadata.mcpToolResult?._meta
    });
  }

  async function bootstrap(globals = window.openai) {
    render(resultFromOpenAiGlobals());
    if (latest || bootstrapInFlight || !globals?.callTool) return;
    const summary = globals.toolOutput || {};
    const input = globals.toolInput || {};
    const customerId = summary.customer_id || input.customer_id;
    const email = input.email;
    if (!customerId && !email) return;
    bootstrapInFlight = true;
    try {
      const next = customerId
        ? await globals.callTool("refresh_customer_card", { customer_id: customerId })
        : await globals.callTool("show_customer_card", { email });
      render(next);
    } catch (error) {
      root.innerHTML = `<p class="error">客户卡片加载失败：${esc(error?.message || error)}</p>`;
    } finally {
      bootstrapInFlight = false;
    }
  }

  async function rpc(method, params) {
    const id = crypto.randomUUID();
    return new Promise((resolve, reject) => {
      const listener = event => {
        if (event.source !== window.parent || event.data?.id !== id) return;
        window.removeEventListener("message", listener);
        event.data.error ? reject(event.data.error) : resolve(event.data.result);
      };
      window.addEventListener("message", listener);
      window.parent.postMessage({ jsonrpc: "2.0", id, method, params }, "*");
    });
  }

  async function refresh() {
    try {
      const result = window.openai?.callTool
        ? await window.openai.callTool("refresh_customer_card", { customer_id: latest.customer_id })
        : await rpc("tools/call", { name: "refresh_customer_card", arguments: { customer_id: latest.customer_id } });
      render(result);
    } catch (error) {
      root.insertAdjacentHTML("beforeend", `<p class="error">刷新失败：${esc(error?.message || error)}</p>`);
    }
  }

  window.addEventListener("message", event => {
    if (event.source !== window.parent) return;
    const message = event.data;
    if (message?.jsonrpc === "2.0" && message.method === "ui/notifications/tool-result") render(message.params);
  }, { passive: true });

  window.addEventListener("openai:set_globals", event => {
    const globals = event.detail?.globals;
    if (globals) {
      const metadata = globals.toolResponseMetadata || {};
      const envelope = normalizeResult(metadata) || {};
      render({
        structuredContent: envelope.structuredContent || globals.toolOutput,
        _meta: envelope._meta || metadata._meta || metadata.mcpToolResult?._meta
      });
    }
    bootstrap(window.openai);
  }, { passive: true });

  bootstrap(window.openai);
  setTimeout(() => bootstrap(window.openai), 250);
  setTimeout(() => bootstrap(window.openai), 1000);
</script>
""".strip()


def _card_result(customer: dict[str, Any]) -> CallToolResult:
    display_name = customer.get("name") or customer.get("company") or customer.get("email") or f"客户 #{customer['id']}"
    summary = {
        "customer_id": customer["id"],
        "display_name": display_name,
        "company": customer.get("company") or "未记录公司",
        "stage": customer.get("stage") or "",
    }
    location = " · ".join(filter(None, [customer.get("country"), customer.get("city")])) or "未记录"
    tags = "、".join(customer.get("tags") or []) or "未记录"
    events = customer.get("events") or []
    recent = events[0] if events else {}
    text = "\n".join([
        f"## 客户：{display_name}",
        "",
        f"- 公司：{customer.get('company') or '未记录'}",
        f"- 邮箱：{customer.get('email') or '未记录'}",
        f"- 国家 / 城市：{location}",
        f"- 阶段：{customer.get('stage') or '未分级'}；优先级：{customer.get('priority') or '未设置'}",
        f"- 产品兴趣：{customer.get('interested_products') or '未记录'}",
        f"- 下次跟进：{customer.get('next_follow_up_at') or '未安排'}",
        f"- 标签：{tags}",
        "",
        "### 最近动态",
        "",
        f"{recent.get('event_at') or '暂无'} {recent.get('content') or '暂无跟进记录'}",
    ])
    return CallToolResult(
        structuredContent=summary,
        content=[TextContent(type="text", text=text)],
        _meta={"customer": customer},
    )


def register_customer_card(server: FastMCP, database: CustomerDatabase) -> None:
    @server.resource(
        CARD_URI,
        name="trade-helper-customer-card",
        title="Trade Helper Customer Card",
        description="Interactive customer record card.",
        mime_type=CARD_MIME_TYPE,
        meta={
            "ui": {"prefersBorder": True},
            "openai/widgetDescription": "Displays an interactive foreign-trade customer card with contact, sourcing, and follow-up details.",
        },
    )
    def customer_card_resource() -> str:
        return CUSTOMER_CARD_HTML

    @server.tool(
        title="Show customer",
        description="Show one customer profile. UI-capable hosts render a card; all other hosts receive complete readable text.",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False, destructiveHint=False, idempotentHint=True),
        meta={"ui": {"resourceUri": CARD_URI, "visibility": ["model", "app"]}, "openai/widgetAccessible": True},
        structured_output=True,
    )
    def customer_show(customer_id: int) -> CallToolResult:
        return _card_result(database.get(customer_id))

    @server.tool(
        title="Update customer",
        annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=False, destructiveHint=False, idempotentHint=False),
        meta={"ui": {"visibility": ["model", "app"]}, "openai/widgetAccessible": True},
    )
    def customer_update(customer_id: int, changes: dict[str, Any], expected_updated_at: str = "") -> dict[str, Any]:
        """Update selected customer fields with optional optimistic concurrency protection."""
        return database.update_fields(customer_id, changes, expected_updated_at)

    @server.tool(
        title="Add customer event",
        annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=False, destructiveHint=False, idempotentHint=False),
        meta={"ui": {"visibility": ["model", "app"]}, "openai/widgetAccessible": True},
    )
    def customer_add_event(customer_id: int, event_type: str, content: str, event_at: str = "", next_follow_up_at: str = "", expected_updated_at: str = "") -> dict[str, Any]:
        """Record an inquiry, quotation, sample, follow-up, shipment, complaint, or other customer event."""
        return database.add_event(customer_id, event_type, content, event_at or None, next_follow_up_at or None, expected_updated_at=expected_updated_at)

    @server.tool(
        title="Show customer card",
        description="Find exactly one CRM customer and display an interactive customer card.",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False, destructiveHint=False, idempotentHint=True),
        meta={"ui": {"resourceUri": CARD_URI, "visibility": ["model", "app"]}, "openai/widgetAccessible": True},
        structured_output=True,
    )
    def show_customer_card(customer_id: int = 0, email: str = "") -> CallToolResult:
        if customer_id:
            return _card_result(database.get(customer_id))
        if not email.strip():
            raise ValueError("Provide customer_id or email.")
        result = database.search({"email": email.strip()}, limit=2)
        if result["total"] != 1:
            raise ValueError(f"Expected one customer for {email}, found {result['total']}.")
        return _card_result(result["customers"][0])

    @server.tool(
        title="Refresh customer card",
        description="Refresh a customer card from the authoritative CRM database.",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False, destructiveHint=False, idempotentHint=True),
        meta={"ui": {"resourceUri": CARD_URI, "visibility": ["app"]}, "openai/widgetAccessible": True},
        structured_output=True,
    )
    def refresh_customer_card(customer_id: int) -> CallToolResult:
        return _card_result(database.get(customer_id))

def create_card_server(customer_db: Path | None = None) -> FastMCP:
    from .customer_list_app import register_customer_list

    database = CustomerDatabase(customer_db)
    server = FastMCP(
        "trade-helper-customer-card",
        instructions="Render foreign-trade customer records as an interactive card.",
        host=os.getenv("TRADE_HELPER_CARD_HOST", "127.0.0.1"),
        port=int(os.getenv("TRADE_HELPER_CARD_PORT", "8765")),
        stateless_http=True,
        json_response=True,
    )
    register_customer_card(server, database)
    register_customer_list(server, database)

    return server


def main() -> None:
    create_card_server().run(transport="streamable-http")


if __name__ == "__main__":
    main()
