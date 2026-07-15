from __future__ import annotations

from datetime import date
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from .database import CustomerDatabase


CUSTOMER_LIST_URI = "ui://trade-helper/customer-list-v1.html"
CUSTOMER_LIST_MIME_TYPE = "text/html;profile=mcp-app"


CUSTOMER_LIST_HTML = r"""
<main id="customer-list" class="shell" aria-live="polite">
  <div class="loading" role="status"><span></span><span></span><span></span><p>正在加载客户列表…</p></div>
</main>
<style>
  :root {
    color-scheme: light dark;
    font: 15px/1.5 ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --accent: #2563d9; --accent-strong: #1858cc; --accent-soft: #edf4ff;
    --ink: #182033; --muted: #697386; --line: #e4e8ef; --surface: #ffffff;
    --subtle: #f7f9fc; --danger: #d92d20; --danger-soft: #fff0ef;
    --warning: #b66a00; --warning-soft: #fff7e6; --success: #12715b;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --accent: #79a7ff; --accent-strong: #9bbcff; --accent-soft: #172744;
      --ink: #f3f5fa; --muted: #a9b1c1; --line: #343b49; --surface: #20242d;
      --subtle: #282d37; --danger: #ff9b8e; --danger-soft: #422622;
      --warning: #f7c66c; --warning-soft: #3b311d; --success: #76d4ba;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 8px; background: transparent; color: var(--ink); }
  button, input, select { font: inherit; }
  button { cursor: pointer; }
  .shell {
    position: relative; overflow: hidden; min-width: 0; border: 1px solid var(--line);
    border-radius: 14px; background: var(--surface); box-shadow: 0 4px 18px color-mix(in srgb, #101828 8%, transparent);
  }
  .shell::before { content: ""; position: absolute; inset: 0 auto 0 0; width: 5px; background: var(--accent); }
  .content { padding: 25px 28px 20px 33px; }
  .topbar { display: flex; align-items: center; justify-content: space-between; gap: 22px; }
  .heading { display: flex; align-items: baseline; gap: 18px; min-width: 0; }
  h2 { margin: 0; font-size: 27px; line-height: 1.2; letter-spacing: -.02em; }
  .count { color: var(--muted); white-space: nowrap; }
  .controls { display: flex; justify-content: flex-end; gap: 10px; min-width: min(48%, 520px); }
  .search { min-width: 220px; flex: 1; border: 1px solid #aeb7c6; border-radius: 9px; padding: 9px 12px; background: var(--surface); color: var(--ink); }
  .search::placeholder { color: color-mix(in srgb, var(--muted) 78%, transparent); }
  .search:focus, select:focus, .filter-field input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 15%, transparent); outline: none; }
  .filter-button { min-height: 42px; border: 1px solid var(--accent); border-radius: 9px; padding: 8px 16px; background: var(--accent); color: white; font-weight: 650; }
  .filter-button:hover, .filter-button:focus-visible { background: var(--accent-strong); outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent); }
  .filter-panel { margin-top: 16px; padding: 15px; border: 1px solid var(--line); border-radius: 10px; background: var(--subtle); }
  .filter-panel[hidden], .notice[hidden], .detail[hidden], .detail-panel[hidden] { display: none; }
  .filter-grid { display: grid; grid-template-columns: repeat(5, minmax(120px, 1fr)); gap: 10px; }
  .filter-field { display: grid; gap: 5px; color: var(--muted); font-size: 12px; }
  .filter-field input, .filter-field select { width: 100%; min-height: 38px; border: 1px solid var(--line); border-radius: 8px; padding: 7px 9px; background: var(--surface); color: var(--ink); }
  .filter-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }
  .secondary, .apply { min-height: 38px; border-radius: 8px; padding: 7px 13px; }
  .secondary { border: 1px solid var(--line); background: var(--surface); color: var(--ink); }
  .apply { border: 1px solid var(--accent); background: var(--accent); color: white; font-weight: 620; }
  .chips { display: flex; align-items: center; flex-wrap: wrap; gap: 9px; min-height: 53px; padding: 13px 0 12px; border-bottom: 1px solid var(--line); }
  .chip { display: inline-flex; align-items: center; gap: 8px; min-height: 34px; border: 1px solid color-mix(in srgb, var(--accent) 32%, var(--line)); border-radius: 8px; padding: 5px 10px; background: var(--accent-soft); color: var(--accent-strong); }
  .chip button { width: 22px; height: 22px; border: 0; border-radius: 6px; padding: 0; background: transparent; color: inherit; font-size: 17px; line-height: 1; }
  .chip button:hover, .chip button:focus-visible { background: color-mix(in srgb, var(--accent) 12%, transparent); outline: 2px solid color-mix(in srgb, var(--accent) 35%, transparent); }
  .clear { margin-left: auto; border: 0; padding: 6px 4px; background: transparent; color: var(--accent-strong); }
  .clear:hover, .clear:focus-visible { text-decoration: underline; outline: none; }
  .table { width: 100%; }
  .table-head, .customer-row { display: grid; grid-template-columns: 1.2fr 1.35fr .82fr .82fr 66px; column-gap: 18px; align-items: center; }
  .table-head { padding: 13px 2px 12px; border-bottom: 1px solid var(--line); color: var(--muted); font-size: 13px; }
  .customer-row { min-height: 96px; padding: 15px 2px; border-bottom: 1px solid var(--line); }
  .customer-row:last-child { border-bottom: 0; }
  .primary { min-width: 0; }
  .name-line { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
  .customer-name { font-size: 18px; line-height: 1.25; font-weight: 700; overflow-wrap: anywhere; }
  .company-badge { max-width: 100%; border-radius: 6px; padding: 2px 7px; background: var(--accent-soft); color: var(--accent-strong); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .subtext { margin-top: 3px; color: var(--muted); overflow-wrap: anywhere; }
  .contact { min-width: 0; overflow-wrap: anywhere; }
  .status-stack { display: grid; justify-items: start; gap: 7px; }
  .badge { display: inline-flex; align-items: center; min-height: 29px; border: 1px solid color-mix(in srgb, var(--accent) 25%, var(--line)); border-radius: 7px; padding: 3px 9px; background: var(--accent-soft); color: var(--accent-strong); font-weight: 620; }
  .priority-high { border-color: color-mix(in srgb, var(--danger) 35%, var(--line)); background: var(--danger-soft); color: var(--danger); }
  .priority-medium { border-color: color-mix(in srgb, var(--warning) 35%, var(--line)); background: var(--warning-soft); color: var(--warning); }
  .priority-low { color: var(--muted); background: var(--subtle); }
  .followup strong { display: block; color: var(--accent-strong); font-size: 16px; line-height: 1.3; font-variant-numeric: tabular-nums; }
  .followup.overdue strong { color: var(--danger); }
  .view { min-height: 38px; border: 0; border-radius: 7px; padding: 7px 8px; background: transparent; color: var(--accent-strong); font-weight: 650; }
  .view:hover, .view:focus-visible { background: var(--accent-soft); outline: 2px solid color-mix(in srgb, var(--accent) 28%, transparent); }
  .empty, .error-state { padding: 48px 20px; text-align: center; color: var(--muted); }
  .error-state { color: var(--danger); }
  .footer { display: flex; align-items: center; justify-content: center; gap: 15px; min-height: 56px; padding-top: 7px; border-top: 1px solid var(--line); }
  .page-button { min-width: 68px; min-height: 36px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface); color: var(--ink); }
  .page-button:disabled { cursor: default; opacity: .45; }
  .page-button:not(:disabled):hover, .page-button:not(:disabled):focus-visible { border-color: var(--accent); color: var(--accent-strong); outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 12%, transparent); }
  .range { font-variant-numeric: tabular-nums; }
  .notice { margin: 12px 0 0; padding: 9px 11px; border-radius: 8px; background: color-mix(in srgb, var(--success) 10%, var(--surface)); color: var(--success); }
  .detail { position: absolute; inset: 0; z-index: 3; display: block; padding: 25px 28px 24px 33px; overflow: auto; background: var(--surface); }
  .detail-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 18px; padding-bottom: 16px; border-bottom: 1px solid var(--line); }
  .detail-heading { min-width: 0; }.detail-heading-line { display: flex; align-items: baseline; flex-wrap: wrap; gap: 8px 13px; }
  .detail h3 { margin: 0; font-size: 24px; line-height: 1.2; }
  .detail-company { color: var(--muted); font-size: 17px; }.detail-stage { color: var(--accent-strong); font-weight: 650; }
  .detail-close { min-height: 38px; border: 1px solid var(--line); border-radius: 8px; padding: 7px 12px; background: var(--surface); color: var(--ink); }
  .detail-close:hover, .detail-close:focus-visible { border-color: var(--accent); color: var(--accent-strong); outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 12%, transparent); }
  .detail-spotlight { display: flex; align-items: baseline; gap: 15px; margin: 17px 0 10px; padding: 14px 16px; border: 1px solid color-mix(in srgb, var(--accent) 18%, var(--line)); border-radius: 9px; background: var(--accent-soft); }
  .detail-spotlight span { color: var(--muted); }.detail-spotlight strong { color: var(--accent-strong); font-size: 19px; }
  .detail-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 24px; }
  .detail-item { padding: 11px 2px; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
  .detail-label { display: block; color: var(--muted); font-size: 12px; }
  .detail-activity { padding: 15px 2px 2px; }.detail-activity strong { display: block; margin-bottom: 3px; }.detail-activity p { margin: 0; color: var(--muted); }
  .detail-actions { display: flex; flex-wrap: wrap; gap: 9px; margin-top: 17px; padding-top: 16px; border-top: 1px solid var(--line); }
  .detail-action { min-height: 40px; border: 1px solid var(--accent); border-radius: 8px; padding: 8px 14px; background: transparent; color: var(--accent-strong); font-weight: 620; }
  .detail-action.primary { background: var(--accent); color: white; }.detail-action:hover, .detail-action:focus-visible { outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 14%, transparent); }
  .detail-panel { margin-top: 15px; padding: 15px; border: 1px solid var(--line); border-radius: 10px; background: var(--subtle); }
  .detail-panel h4 { margin: 0 0 12px; font-size: 16px; }.detail-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 11px; }
  .detail-field { display: grid; gap: 5px; color: var(--muted); font-size: 12px; }.detail-field.wide { grid-column: 1 / -1; }
  .detail-field input, .detail-field select, .detail-field textarea { width: 100%; border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; background: var(--surface); color: var(--ink); font: inherit; }
  .detail-field textarea { min-height: 72px; resize: vertical; }.detail-field input:focus, .detail-field select:focus, .detail-field textarea:focus { border-color: var(--accent); outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 14%, transparent); }
  .detail-panel-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }.detail-save { border-color: var(--accent); background: var(--accent); color: white; }
  .detail-notice { margin: 12px 0 0; padding: 9px 11px; border-radius: 8px; background: color-mix(in srgb, var(--success) 10%, var(--surface)); color: var(--success); }
  .loading { display: grid; grid-template-columns: repeat(3, 7px); justify-content: center; gap: 5px; padding: 44px 20px; color: var(--muted); text-align: center; }
  .loading span { width: 7px; height: 7px; border-radius: 50%; background: var(--accent); animation: pulse 1s infinite alternate; }
  .loading span:nth-child(2) { animation-delay: .2s; }.loading span:nth-child(3) { animation-delay: .4s; }.loading p { grid-column: 1 / -1; margin: 5px 0 0; }
  @keyframes pulse { to { opacity: .25; transform: translateY(-2px); } }
  @media (prefers-reduced-motion: reduce) { .loading span { animation: none; } }
  @media (max-width: 760px) {
    .content { padding: 20px 18px 16px 23px; }.topbar { align-items: stretch; flex-direction: column; gap: 14px; }
    .controls { min-width: 0; width: 100%; }.filter-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .table-head { display: none; }.customer-row { grid-template-columns: 1fr auto; gap: 12px 16px; min-height: 0; padding: 17px 2px; align-items: start; }
    .primary { grid-column: 1; }.contact { grid-column: 1; }.status-stack { grid-column: 1; display: flex; flex-wrap: wrap; }.followup { grid-column: 1; }.view { grid-column: 2; grid-row: 1 / span 2; }
    .detail { padding: 20px 18px 18px 23px; }.detail-grid, .detail-form { grid-template-columns: 1fr; }.detail-field.wide { grid-column: 1; }
  }
  @media (max-width: 470px) {
    .heading { align-items: flex-start; flex-direction: column; gap: 1px; }.controls { flex-direction: column; }.search { width: 100%; min-width: 0; }
    .filter-grid { grid-template-columns: 1fr; }.chip { max-width: 100%; }.footer { gap: 8px; }.page-button { min-width: 60px; }
  }
</style>
<script type="module">
  const root = document.getElementById("customer-list");
  let state = null;
  let bootstrapInFlight = false;
  let searchTimer = 0;
  let refreshSequence = 0;
  let restoredWidgetState = false;
  let detailCustomer = null;
  let listDirty = false;
  let returnScrollTop = 0;
  let pendingListEffect = null;

  function esc(value, fallback = "未记录") {
    return String(value ?? fallback).replace(/[&<>'"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[c]));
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
  function structuredData(value) {
    const normalized = normalizeResult(value);
    return normalized?.structuredContent || normalized;
  }
  function savedListState() { return window.openai?.widgetState?.tradeHelperCustomerList || null; }
  function persistState(view = detailCustomer ? "detail" : "list") {
    if (!window.openai?.setWidgetState || !state) return;
    try {
      window.openai.setWidgetState({
        ...(window.openai.widgetState || {}),
        tradeHelperCustomerList: {
          filters: state.filters || {}, limit: state.limit || 5, offset: state.offset || 0,
          scrollTop: view === "detail" ? returnScrollTop : (document.scrollingElement?.scrollTop || 0),
          view, customerId: view === "detail" ? detailCustomer?.id || 0 : 0, listDirty,
        },
      });
    } catch (_) {}
  }
  function stageLabel(value) { return ({"potential customer":"潜在客户","new customer":"新客户","follow-up needed":"待跟进","quoted":"已报价","sample sent":"样品阶段","customer":"已成交","inactive":"沉默客户"})[value] || value || "未分级"; }
  function priorityLabel(value) { return ({high:"高",medium:"中",low:"低"})[value] || value || "未设置"; }
  function filterLabel(key, value) {
    if (key === "stage") return stageLabel(value);
    if (key === "priority") return `${priorityLabel(value)}优先级`;
    return value;
  }
  function activeFilterEntries(filters) {
    return ["country", "stage", "priority", "tag", "product"].filter(key => filters?.[key]).map(key => [key, filters[key]]);
  }
  function dateState(value) {
    if (!value) return { primary: "未安排", secondary: "—", overdue: false };
    const target = new Date(`${String(value).slice(0, 10)}T00:00:00`);
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const days = Math.round((target - today) / 86400000);
    if (days < 0) return { primary: `已逾期 ${Math.abs(days)} 天`, secondary: String(value).slice(0, 10), overdue: true };
    if (days === 0) return { primary: "今天", secondary: String(value).slice(0, 10), overdue: false };
    if (days === 1) return { primary: String(value).slice(0, 10), secondary: "明天", overdue: false };
    return { primary: String(value).slice(0, 10), secondary: `${days} 天后`, overdue: false };
  }
  function rowHtml(customer) {
    const followup = dateState(customer.next_follow_up_at);
    const contact = customer.email || customer.whatsapp || customer.phone || "未记录联系方式";
    return `<article class="customer-row">
      <div class="primary"><div class="name-line"><span class="customer-name">${esc(customer.display_name)}</span>${customer.company && customer.company !== customer.display_name ? `<span class="company-badge">${esc(customer.company)}</span>` : ""}</div><div class="subtext">${esc(customer.country, "国家未记录")}</div></div>
      <div class="contact">${esc(contact)}</div>
      <div class="status-stack"><span class="badge">${esc(stageLabel(customer.stage))}</span><span class="badge priority-${esc(customer.priority || "low")}">${esc(priorityLabel(customer.priority))}</span></div>
      <div class="followup${followup.overdue ? " overdue" : ""}"><strong>${esc(followup.primary)}</strong><span class="subtext">${esc(followup.secondary)}</span></div>
      <button class="view" type="button" data-view="${Number(customer.id)}" aria-label="查看 ${esc(customer.display_name)} 的客户详情">查看</button>
    </article>`;
  }
  function render(result) {
    result = normalizeResult(result);
    const summary = result?.structuredContent;
    const payload = result?._meta?.customer_list;
    if (!summary || !payload) return false;
    const focusedId = document.activeElement?.id;
    const selectionStart = document.activeElement?.selectionStart;
    state = { ...payload, filters: payload.filters || {}, customers: payload.customers || [] };
    const chips = activeFilterEntries(state.filters).map(([key, value]) => `<span class="chip">${esc(filterLabel(key, value))}<button type="button" data-remove-filter="${esc(key)}" aria-label="移除筛选 ${esc(filterLabel(key, value))}">×</button></span>`).join("");
    const rows = state.customers.map(rowHtml).join("");
    const first = state.total ? state.offset + 1 : 0;
    const last = Math.min(state.total, state.offset + state.customers.length);
    root.innerHTML = `<div class="content">
      <header class="topbar"><div class="heading"><h2>客户列表</h2><span class="count">共 ${Number(state.total)} 位客户</span></div>
        <div class="controls"><label class="sr-only" for="customer-search" hidden>搜索客户</label><input id="customer-search" class="search" type="search" value="${esc(state.filters.query || "", "")}" placeholder="搜索客户、公司或邮箱"><button id="toggle-filters" class="filter-button" type="button" aria-expanded="false">筛选</button></div></header>
      <section id="filter-panel" class="filter-panel" hidden aria-label="客户筛选条件"><div class="filter-grid">
        <label class="filter-field">国家<input id="filter-country" value="${esc(state.filters.country || "", "")}" placeholder="例如：美国"></label>
        <label class="filter-field">阶段<select id="filter-stage"><option value="">全部阶段</option><option value="potential customer">潜在客户</option><option value="new customer">新客户</option><option value="follow-up needed">待跟进</option><option value="quoted">已报价</option><option value="sample sent">样品阶段</option><option value="customer">已成交</option><option value="inactive">沉默客户</option></select></label>
        <label class="filter-field">优先级<select id="filter-priority"><option value="">全部优先级</option><option value="high">高</option><option value="medium">中</option><option value="low">低</option></select></label>
        <label class="filter-field">标签<input id="filter-tag" value="${esc(state.filters.tag || "", "")}" placeholder="例如：重点客户"></label>
        <label class="filter-field">产品兴趣<input id="filter-product" value="${esc(state.filters.product || "", "")}" placeholder="例如：化纤毛毯"></label>
      </div><div class="filter-actions"><button id="cancel-filters" class="secondary" type="button">取消</button><button id="apply-filters" class="apply" type="button">应用筛选</button></div></section>
      <div class="chips">${chips || '<span class="subtext">当前显示全部客户</span>'}${chips ? '<button id="clear-filters" class="clear" type="button">清除</button>' : ""}</div>
      <section class="table" aria-label="客户列表"><div class="table-head" aria-hidden="true"><span>客户 / 公司</span><span>联系人 / 邮箱</span><span>阶段 / 优先级</span><span>下次跟进</span><span>操作</span></div>${rows || '<div class="empty">没有找到符合条件的客户。可以清除筛选或尝试其他关键词。</div>'}</section>
      <footer class="footer"><button id="previous-page" class="page-button" type="button" ${state.offset <= 0 ? "disabled" : ""}>上一页</button><span class="range">${first}–${last} / ${Number(state.total)}</span><button id="next-page" class="page-button" type="button" ${last >= state.total ? "disabled" : ""}>下一页</button></footer>
      <p id="notice" class="notice" hidden></p></div><section id="detail" class="detail" hidden aria-label="客户详情"></section>`;
    bindInteractions();
    if (focusedId === "customer-search") {
      const search = document.getElementById("customer-search");
      search.focus();
      const cursor = Math.min(Number.isInteger(selectionStart) ? selectionStart : search.value.length, search.value.length);
      search.setSelectionRange(cursor, cursor);
    }
    if (pendingListEffect) {
      const effect = pendingListEffect; pendingListEffect = null;
      if (effect.notice) showNotice(effect.notice);
      requestAnimationFrame(() => {
        if (document.scrollingElement) document.scrollingElement.scrollTop = effect.scrollTop || 0;
        document.querySelector(`[data-view="${effect.customerId || 0}"]`)?.focus();
      });
    }
    persistState("list");
    return true;
  }
  function bindInteractions() {
    const stage = document.getElementById("filter-stage"); const priority = document.getElementById("filter-priority");
    stage.value = state.filters.stage || ""; priority.value = state.filters.priority || "";
    document.getElementById("toggle-filters").addEventListener("click", toggleFilters);
    document.getElementById("cancel-filters").addEventListener("click", () => setFilterPanel(false));
    document.getElementById("apply-filters").addEventListener("click", applyFilters);
    document.getElementById("clear-filters")?.addEventListener("click", () => refresh({ query: state.filters.query || "" }, 0));
    document.querySelectorAll("[data-remove-filter]").forEach(button => button.addEventListener("click", () => { const filters = { ...state.filters }; delete filters[button.dataset.removeFilter]; refresh(filters, 0); }));
    document.querySelectorAll("[data-view]").forEach(button => button.addEventListener("click", () => showCustomer(Number(button.dataset.view))));
    document.getElementById("previous-page").addEventListener("click", () => refresh(state.filters, Math.max(0, state.offset - state.limit)));
    document.getElementById("next-page").addEventListener("click", () => refresh(state.filters, state.offset + state.limit));
    const search = document.getElementById("customer-search");
    search.addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { const filters = { ...state.filters, query: search.value.trim() }; if (!filters.query) delete filters.query; refresh(filters, 0); }, 450); });
    search.addEventListener("keydown", event => { if (event.key === "Enter") { event.preventDefault(); clearTimeout(searchTimer); const filters = { ...state.filters, query: search.value.trim() }; if (!filters.query) delete filters.query; refresh(filters, 0); } });
  }
  function toggleFilters() { setFilterPanel(document.getElementById("filter-panel").hidden); }
  function setFilterPanel(open) { const panel = document.getElementById("filter-panel"); const button = document.getElementById("toggle-filters"); panel.hidden = !open; button.setAttribute("aria-expanded", String(open)); if (open) panel.querySelector("input,select")?.focus(); persistState("list"); }
  function applyFilters() {
    const filters = { ...state.filters, country: val("filter-country"), stage: val("filter-stage"), priority: val("filter-priority"), tag: val("filter-tag"), product: val("filter-product") };
    Object.keys(filters).forEach(key => { if (!filters[key]) delete filters[key]; }); setFilterPanel(false); refresh(filters, 0);
  }
  function val(id) { return document.getElementById(id).value.trim(); }
  function showNotice(message, error = false) { const notice = document.getElementById("notice"); notice.hidden = false; notice.textContent = message; notice.style.color = error ? "var(--danger)" : "var(--success)"; }
  async function callTool(name, args) {
    if (window.openai?.callTool) return window.openai.callTool(name, args);
    return rpc("tools/call", { name, arguments: args });
  }
  async function refresh(filters = state?.filters || {}, offset = state?.offset || 0, effect = null) {
    const sequence = ++refreshSequence;
    if (effect) pendingListEffect = effect;
    const filterButton = document.getElementById("apply-filters");
    if (filterButton) { filterButton.disabled = true; filterButton.textContent = "筛选中…"; }
    try {
      const result = await callTool("refresh_customer_list", { filters, limit: state?.limit || 5, offset });
      if (sequence !== refreshSequence) return;
      if (!render(result)) throw new Error("未收到完整客户列表数据");
      return true;
    } catch (error) {
      if (sequence === refreshSequence) {
        pendingListEffect = null;
        showNotice(`刷新失败：${error?.message || error}`, true);
        const button = document.getElementById("apply-filters");
        if (button) { button.disabled = false; button.textContent = "应用筛选"; }
      }
      return false;
    }
  }
  async function showCustomer(customerId, preserveScroll = false) {
    try {
      if (!preserveScroll) returnScrollTop = document.scrollingElement?.scrollTop || 0;
      const result = normalizeResult(await callTool("show_customer_card", { customer_id: customerId }));
      const customer = result?._meta?.customer;
      if (!customer) throw new Error("未收到客户详情");
      renderCustomerDetail(customer);
    } catch (error) { showNotice(`客户详情加载失败：${error?.message || error}`, true); }
  }
  function option(value, label, current) { return `<option value="${esc(value, "")}" ${current === value ? "selected" : ""}>${esc(label)}</option>`; }
  function renderCustomerDetail(customer, message = "", isError = false) {
    detailCustomer = customer;
    const detail = document.getElementById("detail");
    const events = customer.events || []; const recent = events[0] || {};
    const eventItems = events.map(event => `<li><time>${esc(event.event_at)}</time> ${esc(event.event_type)} · ${esc(event.content)}</li>`).join("") || "<li>暂无跟进记录</li>";
    detail.innerHTML = `<header class="detail-header"><div class="detail-heading"><div class="detail-heading-line"><h3>${esc(customer.name || customer.company || customer.email)}</h3><span class="detail-company">${esc(customer.company, "公司未记录")}</span><span class="detail-stage">${esc(stageLabel(customer.stage))}</span></div></div><button id="close-detail" class="detail-close" type="button">返回列表</button></header>
      <section class="detail-spotlight"><span>下次跟进</span><strong>${esc(customer.next_follow_up_at, "尚未安排")}</strong></section>
      <div class="detail-grid">
        <div class="detail-item"><span class="detail-label">邮箱</span>${esc(customer.email)}</div><div class="detail-item"><span class="detail-label">电话</span>${esc(customer.phone)}</div>
        <div class="detail-item"><span class="detail-label">WhatsApp</span>${esc(customer.whatsapp)}</div><div class="detail-item"><span class="detail-label">国家 / 城市</span>${esc([customer.country, customer.city].filter(Boolean).join(" · "))}</div>
        <div class="detail-item"><span class="detail-label">阶段 / 优先级</span>${esc(stageLabel(customer.stage))} · ${esc(priorityLabel(customer.priority))}</div><div class="detail-item"><span class="detail-label">来源 / 标签</span>${esc(customer.source)} · ${esc((customer.tags || []).join("、"))}</div>
        <div class="detail-item" style="grid-column:1/-1"><span class="detail-label">产品兴趣</span>${esc(customer.interested_products)}</div><div class="detail-item" style="grid-column:1/-1"><span class="detail-label">备注</span>${esc(customer.notes)}</div>
      </div>
      <section class="detail-activity"><strong>最近动态</strong><p>${esc(recent.event_at, "暂无")} ${esc(recent.content, "暂无跟进记录")}</p><ul>${eventItems}</ul></section>
      <div class="detail-actions"><button id="edit-customer" class="detail-action primary" type="button">编辑客户信息</button><button id="add-followup" class="detail-action" type="button">添加跟进</button><button id="sample-email" class="detail-action" type="button">发送样品邮件</button></div>
      <section id="edit-panel" class="detail-panel" hidden><h4>编辑客户信息</h4><div class="detail-form">
        <label class="detail-field">姓名<input id="detail-name" value="${esc(customer.name || "", "")}"></label><label class="detail-field">公司<input id="detail-company" value="${esc(customer.company || "", "")}"></label>
        <label class="detail-field">邮箱<input id="detail-email" type="email" value="${esc(customer.email || "", "")}"></label><label class="detail-field">电话<input id="detail-phone" value="${esc(customer.phone || "", "")}"></label>
        <label class="detail-field">WhatsApp<input id="detail-whatsapp" value="${esc(customer.whatsapp || "", "")}"></label><label class="detail-field">国家<input id="detail-country" value="${esc(customer.country || "", "")}"></label>
        <label class="detail-field">城市<input id="detail-city" value="${esc(customer.city || "", "")}"></label><label class="detail-field">下次跟进<input id="detail-next-followup" type="date" value="${esc((customer.next_follow_up_at || "").slice(0, 10), "")}"></label>
        <label class="detail-field">阶段<select id="detail-stage">${option("", "未分级", customer.stage || "")}${option("potential customer", "潜在客户", customer.stage)}${option("new customer", "新客户", customer.stage)}${option("follow-up needed", "待跟进", customer.stage)}${option("quoted", "已报价", customer.stage)}${option("sample sent", "样品阶段", customer.stage)}${option("customer", "已成交", customer.stage)}${option("inactive", "沉默客户", customer.stage)}</select></label>
        <label class="detail-field">优先级<select id="detail-priority">${option("", "未设置", customer.priority || "")}${option("high", "高", customer.priority)}${option("medium", "中", customer.priority)}${option("low", "低", customer.priority)}</select></label>
        <label class="detail-field wide">产品兴趣<textarea id="detail-products">${esc(customer.interested_products || "", "")}</textarea></label><label class="detail-field wide">备注<textarea id="detail-notes">${esc(customer.notes || "", "")}</textarea></label>
      </div><div class="detail-panel-actions"><button class="secondary" data-close-detail-panel type="button">取消</button><button id="save-customer" class="secondary detail-save" type="button">保存修改</button></div></section>
      <section id="followup-panel" class="detail-panel" hidden><h4>添加跟进</h4><div class="detail-form"><label class="detail-field wide">跟进内容<textarea id="followup-content" placeholder="记录客户反馈、报价进展或下一步安排"></textarea></label><label class="detail-field">下次跟进日期<input id="followup-date" type="date" value="${esc((customer.next_follow_up_at || "").slice(0, 10), "")}"></label></div><div class="detail-panel-actions"><button class="secondary" data-close-detail-panel type="button">取消</button><button id="save-followup" class="secondary detail-save" type="button">保存跟进</button></div></section>
      <p id="detail-notice" class="detail-notice" ${message ? "" : "hidden"}></p>`;
    detail.hidden = false;
    bindDetailInteractions();
    if (message) showDetailNotice(message, isError);
    persistState("detail");
  }
  function bindDetailInteractions() {
    document.getElementById("close-detail").addEventListener("click", closeCustomerDetail);
    document.getElementById("edit-customer").addEventListener("click", () => openDetailPanel("edit-panel"));
    document.getElementById("add-followup").addEventListener("click", () => openDetailPanel("followup-panel"));
    document.getElementById("sample-email").addEventListener("click", startSampleEmail);
    document.getElementById("save-customer").addEventListener("click", saveCustomerChanges);
    document.getElementById("save-followup").addEventListener("click", saveCustomerFollowup);
    document.querySelectorAll("[data-close-detail-panel]").forEach(button => button.addEventListener("click", () => document.querySelectorAll(".detail-panel").forEach(panel => panel.hidden = true)));
    document.getElementById("close-detail").focus();
  }
  function openDetailPanel(id) { document.querySelectorAll(".detail-panel").forEach(panel => panel.hidden = panel.id !== id); const panel = document.getElementById(id); panel.hidden = false; panel.querySelector("input,textarea,select")?.focus(); persistState("detail"); }
  function showDetailNotice(message, error = false) { const notice = document.getElementById("detail-notice"); if (!notice) return; notice.hidden = false; notice.textContent = message; notice.style.color = error ? "var(--danger)" : "var(--success)"; }
  async function saveCustomerChanges() {
    const changes = {
      name: val("detail-name"), company: val("detail-company"), email: val("detail-email"), phone: val("detail-phone"), whatsapp: val("detail-whatsapp"),
      country: val("detail-country"), city: val("detail-city"), stage: val("detail-stage"), priority: val("detail-priority"),
      next_follow_up_at: val("detail-next-followup"), interested_products: val("detail-products"), notes: val("detail-notes"),
    };
    const save = document.getElementById("save-customer"); save.disabled = true; save.textContent = "保存中…";
    try {
      const updated = structuredData(await callTool("customer_update", { customer_id: detailCustomer.id, changes, expected_updated_at: detailCustomer.updated_at || "" }));
      if (!updated?.id) throw new Error("未收到更新后的客户资料");
      listDirty = true; renderCustomerDetail(updated, "客户资料已更新，返回列表后将自动刷新。");
    } catch (error) { save.disabled = false; save.textContent = "保存修改"; showDetailNotice(`保存失败：${error?.message || error}`, true); }
  }
  async function saveCustomerFollowup() {
    const content = val("followup-content"); if (!content) { showDetailNotice("请填写跟进内容", true); return; }
    const save = document.getElementById("save-followup"); save.disabled = true; save.textContent = "保存中…";
    try {
      const updated = structuredData(await callTool("customer_add_event", { customer_id: detailCustomer.id, event_type: "follow_up", content, next_follow_up_at: val("followup-date") }));
      if (!updated?.id) throw new Error("未收到更新后的客户资料");
      listDirty = true; renderCustomerDetail(updated, "跟进已保存，返回列表后将自动刷新。");
    } catch (error) { save.disabled = false; save.textContent = "保存跟进"; showDetailNotice(`保存失败：${error?.message || error}`, true); }
  }
  async function closeCustomerDetail() {
    const customerId = detailCustomer?.id || 0;
    if (listDirty) {
      const ok = await refresh(state.filters, state.offset, { notice: "客户信息已更新，列表已刷新。", scrollTop: returnScrollTop, customerId });
      if (!ok) { showDetailNotice("列表刷新失败，请重试返回。", true); return; }
      listDirty = false; detailCustomer = null; persistState("list"); return;
    }
    document.getElementById("detail").hidden = true; detailCustomer = null; persistState("list");
    requestAnimationFrame(() => { if (document.scrollingElement) document.scrollingElement.scrollTop = returnScrollTop; document.querySelector(`[data-view="${customerId}"]`)?.focus(); });
  }
  async function startSampleEmail() {
    const customer = detailCustomer; const prompt = `为客户 ${customer.name || customer.company || customer.email}（${customer.email}）准备样品邮件，先预览，不要发送。`;
    if (window.openai?.sendFollowUpMessage) await window.openai.sendFollowUpMessage({ prompt, scrollToBottom: true });
    else await rpc("ui/message", { role: "user", content: [{ type: "text", text: prompt }] });
  }
  function resultFromOpenAiGlobals(globals = window.openai) {
    const bridge = globals || window.openai; if (!bridge) return null; const metadata = bridge.toolResponseMetadata || {}; const envelope = normalizeResult(metadata) || {};
    return normalizeResult({ structuredContent: envelope.structuredContent || bridge.toolOutput, _meta: envelope._meta || metadata._meta || metadata.mcpToolResult?._meta });
  }
  async function restoreWidgetState() {
    if (restoredWidgetState || !state) return;
    restoredWidgetState = true;
    const saved = savedListState(); if (!saved) return;
    returnScrollTop = Number(saved.scrollTop) || 0;
    listDirty = Boolean(saved.listDirty);
    const filters = saved.filters || {};
    const needsRefresh = JSON.stringify(filters) !== JSON.stringify(state.filters || {}) || Number(saved.offset || 0) !== Number(state.offset || 0) || Number(saved.limit || 5) !== Number(state.limit || 5);
    if (needsRefresh) await refresh(filters, Number(saved.offset) || 0, { scrollTop: returnScrollTop });
    if (saved.view === "detail" && Number(saved.customerId)) await showCustomer(Number(saved.customerId), true);
    else requestAnimationFrame(() => { if (document.scrollingElement) document.scrollingElement.scrollTop = returnScrollTop; });
  }
  async function bootstrap(globals = window.openai) {
    if (state) return;
    if (render(resultFromOpenAiGlobals(globals))) { await restoreWidgetState(); return; }
    if (bootstrapInFlight || !globals?.callTool) return;
    const input = globals.toolInput || {}; bootstrapInFlight = true;
    try { const result = await globals.callTool("refresh_customer_list", { filters: input.filters || {}, limit: input.limit || 5, offset: input.offset || 0 }); if (state) return; if (!render(result)) throw new Error("未收到完整客户列表数据"); await restoreWidgetState(); }
    catch (error) { root.innerHTML = `<div class="error-state">客户列表加载失败：${esc(error?.message || error)}</div>`; }
    finally { bootstrapInFlight = false; }
  }
  async function rpc(method, params) {
    const id = crypto.randomUUID(); return new Promise((resolve, reject) => { const listener = event => { if (event.source !== window.parent || event.data?.id !== id) return; window.removeEventListener("message", listener); event.data.error ? reject(event.data.error) : resolve(event.data.result); }; window.addEventListener("message", listener); window.parent.postMessage({ jsonrpc: "2.0", id, method, params }, "*"); });
  }
  window.addEventListener("message", event => { if (!state && event.source === window.parent && event.data?.jsonrpc === "2.0" && event.data.method === "ui/notifications/tool-result" && render(event.data.params)) restoreWidgetState(); }, { passive: true });
  window.addEventListener("openai:set_globals", event => { bootstrap(event.detail?.globals || window.openai); }, { passive: true });
  bootstrap(window.openai); setTimeout(() => bootstrap(window.openai), 250); setTimeout(() => bootstrap(window.openai), 1000);
</script>
""".strip()


def _summary_customer(customer: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": customer["id"],
        "display_name": customer.get("name") or customer.get("company") or customer.get("email") or f"客户 #{customer['id']}",
        "name": customer.get("name") or "",
        "company": customer.get("company") or "",
        "email": customer.get("email") or "",
        "phone": customer.get("phone") or "",
        "whatsapp": customer.get("whatsapp") or "",
        "country": customer.get("country") or "",
        "stage": customer.get("stage") or "",
        "priority": customer.get("priority") or "",
        "interested_products": customer.get("interested_products") or "",
        "next_follow_up_at": customer.get("next_follow_up_at") or "",
        "tags": customer.get("tags") or [],
    }


def _list_text(payload: dict[str, Any]) -> str:
    total = int(payload["total"])
    filters = payload.get("filters") or {}
    if not total:
        used = "；".join(f"{key}={value}" for key, value in filters.items() if value) or "无"
        return "\n".join([
            "## 客户列表：未找到匹配记录",
            "",
            f"- 使用的筛选：{used}",
            "- 建议：清除部分筛选，或改用公司、邮箱、产品、国家等关键词。",
        ])
    first = int(payload["offset"]) + 1
    last = int(payload["offset"]) + len(payload["customers"])
    lines = [f"## 客户列表：共 {total} 位", "", f"当前显示 {first}–{last}：", ""]
    for index, customer in enumerate(payload["customers"], start=first):
        contact = customer.get("email") or customer.get("whatsapp") or customer.get("phone") or "未记录联系方式"
        lines.extend([
            f"{index}. **{customer['display_name']}** | {customer.get('company') or '公司未记录'} | {customer.get('country') or '国家未记录'}",
            f"   联系方式：{contact}",
            f"   阶段：{customer.get('stage') or '未分级'}；优先级：{customer.get('priority') or '未设置'}；下次跟进：{customer.get('next_follow_up_at') or '未安排'}",
            f"   产品兴趣：{customer.get('interested_products') or '未记录'}",
            "",
        ])
    if last < total:
        lines.append(f"还有 {total - last} 位客户未显示。")
    return "\n".join(lines).rstrip()


def _list_result(database: CustomerDatabase, filters: dict[str, Any] | None = None, limit: int = 5, offset: int = 0) -> CallToolResult:
    safe_limit = max(1, min(int(limit), 25))
    safe_offset = max(0, int(offset))
    clean_filters = {str(key): value for key, value in (filters or {}).items() if value not in (None, "", [])}
    found = database.search(clean_filters, limit=safe_limit, offset=safe_offset)
    if found["total"] and safe_offset >= found["total"]:
        safe_offset = ((int(found["total"]) - 1) // safe_limit) * safe_limit
        found = database.search(clean_filters, limit=safe_limit, offset=safe_offset)
    customers = [_summary_customer(customer) for customer in found["customers"]]
    payload = {
        "total": int(found["total"]),
        "limit": safe_limit,
        "offset": safe_offset,
        "filters": clean_filters,
        "customers": customers,
        "as_of_date": date.today().isoformat(),
    }
    summary = {
        "status": "ok",
        "total": payload["total"],
        "returned": len(customers),
        "limit": safe_limit,
        "offset": safe_offset,
        "filters": clean_filters,
    }
    return CallToolResult(
        structuredContent=summary,
        content=[TextContent(type="text", text=_list_text(payload))],
        _meta={"customer_list": payload},
    )


def register_customer_list(server: FastMCP, database: CustomerDatabase) -> None:
    @server.resource(
        CUSTOMER_LIST_URI,
        name="trade-helper-customer-list",
        title="Trade Helper Customer List",
        description="Searchable, filterable, paginated customer list.",
        mime_type=CUSTOMER_LIST_MIME_TYPE,
        meta={
            "ui": {"prefersBorder": True},
            "openai/widgetDescription": "Displays a compact customer list with search, filters, pagination, and customer detail access.",
        },
    )
    def customer_list_resource() -> str:
        return CUSTOMER_LIST_HTML

    @server.tool(
        title="Show customer list",
        description="Search or list CRM customers. UI-capable hosts render an interactive list; all other hosts receive readable Markdown.",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False, destructiveHint=False, idempotentHint=True),
        meta={"ui": {"resourceUri": CUSTOMER_LIST_URI, "visibility": ["model", "app"]}, "openai/widgetAccessible": True},
        structured_output=True,
    )
    def show_customer_list(filters: dict[str, Any] | None = None, limit: int = 5, offset: int = 0) -> CallToolResult:
        return _list_result(database, filters=filters, limit=limit, offset=offset)

    @server.tool(
        title="Refresh customer list",
        description="Refresh, filter, or paginate the customer list without involving the conversation model.",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False, destructiveHint=False, idempotentHint=True),
        meta={"ui": {"resourceUri": CUSTOMER_LIST_URI, "visibility": ["app"]}, "openai/widgetAccessible": True},
        structured_output=True,
    )
    def refresh_customer_list(filters: dict[str, Any] | None = None, limit: int = 5, offset: int = 0) -> CallToolResult:
        return _list_result(database, filters=filters, limit=limit, offset=offset)
