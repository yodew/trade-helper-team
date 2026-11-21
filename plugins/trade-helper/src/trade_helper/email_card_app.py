from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from .database import CustomerDatabase
from .email_service import create_send_plan, get_send_plan, revise_send_plan, send_plan


EMAIL_PREVIEW_URI = "ui://trade-helper/email-preview-v1.html"
EMAIL_PREVIEW_MIME_TYPE = "text/html;profile=mcp-app"


def _size(value: int) -> str:
    if value >= 1024 * 1024:
        return f"{value / 1024 / 1024:.1f} MB"
    return f"{value / 1024:.1f} KB"


def _preview_text(plan: dict[str, Any]) -> str:
    messages = plan.get("messages") or []
    attachment = plan.get("attachment") or {}
    status = plan.get("status", "previewed")
    heading = "邮件预览（尚未发送）" if status == "previewed" else f"邮件发送结果（{status}）"
    lines = [
        f"## {heading}",
        "",
        f"- 计划 ID：{plan.get('plan_id', '')}",
        f"- 确认令牌：{plan.get('confirmation_token', '')}",
        f"- 收件人：{len(messages)} 位；附件：{attachment.get('file_count', 0)} 张图片（逐张添加，合计 {_size(int(attachment.get('total_bytes') or 0))}）",
    ]
    for index, message in enumerate(messages, 1):
        lines.extend([
            "",
            f"### {index}. {message.get('name') or message.get('company') or '未命名客户'} <{message.get('email') or ''}>",
            "",
            f"- 主题：{message.get('subject') or ''}",
            "",
            "正文：",
            "",
            str(message.get("body") or ""),
        ])
    files = attachment.get("items") or []
    if files:
        lines.extend(["", "### 附件清单", ""])
        lines.extend(f"- {item.get('name') or item.get('relative_path')}（{_size(int(item.get('size') or item.get('bytes') or 0))}）" for item in files)
    if status == "previewed":
        lines.extend(["", f"- 有效期至：{plan.get('expires_at') or '未记录'}", "", "发送前必须再次明确确认。修改主题或正文后，旧确认令牌会自动失效。"])
    else:
        counts = plan.get("counts") or {}
        uncertain = int(counts.get("unknown", 0)) + int(counts.get("sending", 0))
        lines.extend(["", f"- 发送状态：{status}；成功：{counts.get('sent', 0)}；失败：{counts.get('failed', 0)}；待核实：{uncertain}；未发送：{counts.get('pending', 0)}"])
        if uncertain or status in {"needs_review", "sending"}:
            lines.extend(["", "部分邮件可能已被邮箱服务器接收。请先核实发件记录或联系邮箱服务商；不能直接重发。"])
    return "\n".join(lines)


def _preview_result(plan: dict[str, Any]) -> CallToolResult:
    attachment = plan.get("attachment") or {}
    compact_attachment = {
        "file_count": int(attachment.get("file_count") or 0),
        "total_bytes": int(attachment.get("total_bytes") or 0),
        "items": [{"name": item.get("name") or item.get("relative_path") or "", "bytes": int(item.get("bytes") or item.get("size") or 0)} for item in attachment.get("items") or []],
    }
    compact_preview = {
        "plan_id": plan["plan_id"], "status": plan.get("status", "previewed"),
        "expires_at": plan.get("expires_at") or "", "completed_at": plan.get("completed_at") or "",
        "confirmation_token": plan.get("confirmation_token") or "", "templates": plan.get("templates") or {},
        "messages": plan.get("messages") or [], "attachment": compact_attachment, "counts": plan.get("counts") or {},
    }
    summary = {
        "plan_id": plan["plan_id"],
        "status": plan.get("status", "previewed"),
        "recipient_count": len(plan.get("messages") or []),
        "attachment_count": int(attachment.get("file_count") or 0),
        "expires_at": plan.get("expires_at") or "",
        "confirmation_token": plan.get("confirmation_token") or "",
        "preview": compact_preview,
    }
    return CallToolResult(
        structuredContent=summary,
        content=[TextContent(type="text", text=_preview_text(plan))],
        _meta={"email_plan": plan},
    )


EMAIL_PREVIEW_HTML = r"""
<main id="app" class="card"><p class="loading">正在加载邮件预览…</p></main>
<style>
  :root { color-scheme: light dark; font: 14px/1.55 ui-sans-serif,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; --accent:#2563d9;--soft:#edf4ff;--ink:#182033;--muted:#667085;--line:#e6e9ef;--surface:#fff;--subtle:#f7f9fc;--danger:#b42318;--success:#12715b; }
  @media(prefers-color-scheme:dark){:root{--accent:#79a7ff;--soft:#172744;--ink:#f3f5fa;--muted:#a9b1c1;--line:#343b49;--surface:#20242d;--subtle:#282d37;--danger:#ff9b8e;--success:#76d4ba}}
  *{box-sizing:border-box} body{margin:0;padding:8px;background:transparent;color:var(--ink)} button,input,textarea{font:inherit}.card{border:1px solid var(--line);border-radius:14px;background:var(--surface);overflow:hidden;box-shadow:0 4px 18px color-mix(in srgb,#101828 8%,transparent)}
  .head{padding:22px 24px 17px;display:flex;justify-content:space-between;gap:16px}.head h2{margin:0;font-size:22px}.status{color:var(--success);font-weight:650}.summary{display:flex;gap:18px;margin-top:5px;color:var(--muted)}
  .content{padding:0 24px 22px}.recipient{border-top:1px solid var(--line);padding:17px 0}.to{font-weight:650}.email{color:var(--muted);margin-left:8px}.label{display:block;color:var(--muted);font-size:12px;margin:12px 0 4px}.subject{font-weight:650}.body{white-space:pre-wrap;background:var(--subtle);border-radius:9px;padding:12px;margin:0}.attachments{border-top:1px solid var(--line);padding:15px 0}.files{display:grid;gap:7px;margin-top:8px}.file{display:flex;justify-content:space-between;gap:10px;padding:9px 11px;border:1px solid var(--line);border-radius:8px}.file span:last-child{color:var(--muted)}
  .actions{display:flex;flex-wrap:wrap;gap:9px;border-top:1px solid var(--line);padding-top:16px}.btn{border:1px solid var(--accent);border-radius:8px;padding:8px 13px;background:transparent;color:var(--accent);cursor:pointer}.primary{background:var(--accent);color:#fff}.danger{border-color:var(--danger);color:var(--danger)}
  .panel{margin-top:14px;padding:14px;background:var(--subtle);border-radius:9px}.panel[hidden],.notice[hidden]{display:none}label{display:grid;gap:5px;color:var(--muted);font-size:12px}input,textarea{width:100%;border:1px solid var(--line);border-radius:8px;padding:8px 10px;background:var(--surface);color:var(--ink)}textarea{min-height:150px;resize:vertical}.row{display:flex;justify-content:flex-end;gap:8px;margin-top:10px}.notice{margin-top:12px;color:var(--success)}.error{color:var(--danger)}.loading{padding:30px;text-align:center;color:var(--muted)}.result{padding:34px 24px;text-align:center}.result h2{margin:0 0 8px}.result p{margin:4px 0;color:var(--muted)}.result .review{margin:16px auto;color:var(--ink);max-width:42em}.result .status{display:inline-block;margin-top:12px;padding:6px 10px;border-radius:999px;background:color-mix(in srgb,var(--success) 12%,var(--surface))}
  @media(max-width:560px){.head,.content{padding-left:17px;padding-right:17px}.summary{display:grid;gap:2px}.email{display:block;margin-left:0}.btn{flex:1 1 auto}}
</style>
<script type="module">
  const root=document.getElementById('app'); let plan=null,bootstrapInFlight=false;
  const esc=v=>String(v??'').replace(/[&<>'"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[c]));
  const size=n=>n>=1048576?`${(n/1048576).toFixed(1)} MB`:`${(n/1024).toFixed(1)} KB`;
  function normalize(v){if(!v)return null;if(v.structuredContent||v._meta)return v;for(const k of ['result','mcp_tool_result','mcpToolResult','call_tool_result','callToolResult']){const n=normalize(v[k]);if(n)return n}return v}
  function render(value){const result=normalize(value);const next=result?._meta?.email_plan||result?.structuredContent?.preview;if(!next)return;plan=next;if(plan.status!=='previewed'){const counts=plan.counts||{},uncertain=Number(counts.unknown||0)+Number(counts.sending||0),review=uncertain>0||['needs_review','sending'].includes(plan.status),titles={completed:'邮件发送成功',partial:'部分邮件发送失败',failed:'邮件发送失败',sending:'发送中或待核实',needs_review:'发送结果待核实'},title=titles[plan.status]||'邮件发送结果';root.innerHTML=`<section class="result" role="status"><h2>${esc(title)}</h2><p>成功 ${Number(counts.sent||0)} 封，失败 ${Number(counts.failed||0)} 封，待核实 ${uncertain} 封，未发送 ${Number(counts.pending||0)} 封</p>${review?'<p class="review">部分邮件可能已被邮箱服务器接收。<br>请先核实发件记录或联系邮箱服务商，不能直接重发。</p>':''}<p>${esc(plan.completed_at||'发送结果已保存')}</p></section>`;return}const messages=plan.messages||[],attachment=plan.attachment||{},files=attachment.items||[];root.innerHTML=`<header class="head"><div><h2>邮件发送预览</h2><div class="summary"><span>${messages.length} 位收件人</span><span>${attachment.file_count||0} 张图片附件</span><span>有效期 ${esc(plan.expires_at||'')}</span></div></div><span class="status">尚未发送</span></header><div class="content">${messages.map((m,i)=>`<section class="recipient"><div><span class="to">${i+1}. ${esc(m.name||m.company||'未命名客户')}</span><span class="email">${esc(m.email)}</span></div><span class="label">主题</span><div class="subject">${esc(m.subject)}</div><span class="label">正文</span><pre class="body">${esc(m.body)}</pre></section>`).join('')}<section class="attachments"><strong>图片附件（逐张添加）</strong><div class="files">${files.map(f=>`<div class="file"><span>${esc(f.name||f.relative_path)}</span><span>${size(Number(f.size||f.bytes||0))}</span></div>`).join('')||'<span>无附件</span>'}</div></section><div class="actions"><button class="btn" id="edit">重新编辑正文</button><button class="btn primary" id="confirm">确认发送</button></div><section class="panel" id="edit-panel" hidden><label>主题模板<input id="subject" value="${esc(plan.templates?.subject||'')}"></label><label style="margin-top:10px">正文模板<textarea id="body">${esc(plan.templates?.body||'')}</textarea></label><div class="row"><button class="btn" data-close>取消</button><button class="btn primary" id="save">保存并重新预览</button></div></section><section class="panel" id="confirm-panel" hidden><strong>确认发送这批邮件？</strong><p>将向 ${messages.length} 位客户发送，每张图片作为独立附件。此操作不可撤销。</p><div class="row"><button class="btn" data-close>返回检查</button><button class="btn danger" id="send">再次确认并发送</button></div></section><p class="notice" id="notice" hidden></p></div>`;bind()}
  function bind(){document.getElementById('edit').onclick=()=>open('edit-panel');document.getElementById('confirm').onclick=()=>open('confirm-panel');document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>b.closest('.panel').hidden=true);document.getElementById('save').onclick=revise;document.getElementById('send').onclick=send}
  function open(id){document.querySelectorAll('.panel').forEach(p=>p.hidden=p.id!==id);document.getElementById(id).hidden=false}
  function notice(text,error=false){const n=document.getElementById('notice');n.hidden=false;n.textContent=text;n.classList.toggle('error',error)}
  async function revise(){try{const r=await window.openai.callTool('sample_email_revise',{plan_id:plan.plan_id,subject_template:document.getElementById('subject').value,body_template:document.getElementById('body').value});render(r);notice('预览已更新，原确认凭证已失效')}catch(e){notice(`修改失败：${e?.message||e}`,true)}}
  async function send(){try{const button=document.getElementById('send');button.disabled=true;button.textContent='正在发送…';const result=await window.openai.callTool('sample_email_send',{plan_id:plan.plan_id,confirmation_token:plan.confirmation_token});render(result)}catch(e){notice(`发送失败：${e?.message||e}`,true);const button=document.getElementById('send');if(button){button.disabled=false;button.textContent='再次确认并发送'}}}
  function fromGlobals(globals=window.openai){const b=globals||window.openai;if(!b)return null;const m=b.toolResponseMetadata||{},e=normalize(m)||{};return{structuredContent:e.structuredContent||b.toolOutput,_meta:e._meta||m._meta||m.mcpToolResult?._meta}}
  async function bootstrap(globals=window.openai){const initial=fromGlobals(globals);render(initial);const hasAuthoritativePlan=Boolean(initial?._meta?.email_plan);if(hasAuthoritativePlan||bootstrapInFlight||!window.openai?.callTool)return;const summary=initial?.structuredContent||window.openai.toolOutput||{};if(!summary.plan_id||!summary.confirmation_token)return;bootstrapInFlight=true;try{const result=await window.openai.callTool('sample_email_get_preview',{plan_id:summary.plan_id,confirmation_token:summary.confirmation_token});render(result)}catch(e){if(!plan)root.innerHTML=`<div class="loading error">邮件预览加载失败：${esc(e?.message||e)}</div>`}finally{bootstrapInFlight=false}}
  window.addEventListener('openai:set_globals',e=>bootstrap(e.detail?.globals||window.openai),{passive:true});window.addEventListener('message',e=>{if(e.source===window.parent&&e.data?.method==='ui/notifications/tool-result')render(e.data.params)},{passive:true});bootstrap(window.openai);setTimeout(()=>bootstrap(window.openai),250);setTimeout(()=>bootstrap(window.openai),1000);setTimeout(()=>{if(!plan&&!bootstrapInFlight)root.innerHTML='<div class="loading error">未能取得邮件预览数据，请重新生成预览。</div>'},4000);
</script>
""".strip()


def register_email_preview_card(server: FastMCP, database: CustomerDatabase) -> None:
    @server.resource(EMAIL_PREVIEW_URI, name="trade-helper-email-preview", title="Trade Helper Email Preview", description="Editable sample-email preview and confirmation card.", mime_type=EMAIL_PREVIEW_MIME_TYPE, meta={"ui": {"prefersBorder": True}, "openai/widgetDescription": "Shows recipients, editable email content, individual image attachments, and a two-step send confirmation."})
    def email_preview_resource() -> str:
        return EMAIL_PREVIEW_HTML

    ui_meta = {"ui": {"resourceUri": EMAIL_PREVIEW_URI, "visibility": ["model", "app"]}}

    @server.tool(title="Preview sample email", description="Create a sample-email plan and show an editable preview. No email is sent.", annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=False, destructiveHint=False, idempotentHint=False), meta=ui_meta, structured_output=True)
    def sample_email_preview(sample_dir: str, subject_template: str, body_template: str, customer_ids: list[int] | None = None, filters: dict[str, Any] | None = None) -> CallToolResult:
        return _preview_result(create_send_plan(sample_dir=Path(sample_dir), subject_template=subject_template, body_template=body_template, customer_ids=customer_ids, filters=filters, customer_db=database.path))

    @server.tool(title="Revise sample email preview", description="Revise an unsent preview and invalidate its prior confirmation token.", annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=False, destructiveHint=False, idempotentHint=False), meta=ui_meta, structured_output=True)
    def sample_email_revise(plan_id: str, body_template: str, subject_template: str = "") -> CallToolResult:
        return _preview_result(revise_send_plan(plan_id, body_template=body_template, subject_template=subject_template or None, customer_db=database.path))

    @server.tool(title="Reload sample email preview", description="Reload a current unsent preview for the interactive app.", annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False, destructiveHint=False, idempotentHint=True), meta={"ui": {"resourceUri": EMAIL_PREVIEW_URI, "visibility": ["app"]}}, structured_output=True)
    def sample_email_get_preview(plan_id: str, confirmation_token: str) -> CallToolResult:
        return _preview_result(get_send_plan(plan_id, confirmation_token, customer_db=database.path))

    @server.tool(title="Send previewed sample email", description="Send a previewed plan only after explicit confirmation using its current confirmation token.", annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=True, destructiveHint=True, idempotentHint=False), meta={"ui": {"resourceUri": EMAIL_PREVIEW_URI, "visibility": ["model", "app"]}}, structured_output=True)
    def sample_email_send(plan_id: str, confirmation_token: str, smtp_config_path: str = "") -> CallToolResult:
        send_plan(plan_id, confirmation_token, Path(smtp_config_path) if smtp_config_path else None, customer_db=database.path)
        return _preview_result(get_send_plan(plan_id, confirmation_token, customer_db=database.path))
