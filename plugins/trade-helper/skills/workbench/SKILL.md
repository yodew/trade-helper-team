---
name: workbench
description: Open, check, or stop the local Trade Helper workbench when the user says 打开工作台, 查看工作台状态, or 停止工作台, or wants to open/connect its assistant. Customer lookup and email sending remain separate workflows.
---

# Local workbench

Prefer the installed MCP tools:

- Open: `workbench_open`. Starts idempotently if needed and opens the private local entry in a browser. Use `launch_browser:false` when the user needs a clickable local entry or the environment cannot launch a browser.
- Status: `workbench_status`. Read-only; never substitute open/start for a status request.
- Stop: `workbench_stop`. Stops only a verified owned service and preserves customers, settings, backups, and MCP.

Read `structuredContent.status`: `running`, `stopped`, `unverified`, or `failed` with `errors[].code`. `opened:true` means the OS accepted the browser request, not that the page or data has been verified. When `opened:false` and `launch_document` exists, return that file as a Markdown local link with angle brackets around its absolute target. The entry expires in90seconds; generate a fresh open if it expires. A plain service `url` does not establish a session. Never read or copy the hidden handoff nonce, service secret, session cookie, or authentication header into chat, logs or an HTTP URL.

If the browser tool forbids the private file protocol, ask the user to open the provided file directly; do not inject capabilities or weaken authentication. Continue verification only after the user establishes the session. An `unverified` result is not stopped/running success: do not signal a PID or overwrite service state. Do not initialize or migrate data to make opening succeed.

If MCP lifecycle tools are unavailable, use the verified installed runtime: `python -m trade_helper.cli workbench open|status|stop --json` (the actual runtime Python, not an assumed system Python). For manual handoff append `--no-browser` to open. If no verified runtime exists, follow [Trade Helper Setup](../trade-helper-setup/SKILL.md) rather than modifying unrelated client configuration.

After a plugin/runtime update, an already running workbench may still use its previous runtime. Have the user save unfinished drafts before stopping and reopening it; do not silently restart a live page.

The workbench is local, keeps running when its page closes, and does not start at login. It shares existing customer data with the plugin. Light/dark are the only themes. Opening it never sends mail; email sending requires a separate preview and explicit confirmation. Report actual capability and release limitations: development functionality does not imply a new stable release or Windows/client acceptance.


## Assistant (0.6.0 development)

“打开工作台助手” means open the workbench and its Assistant UI; do not automatically connect or send a prompt. An explicit connect request authorizes the Connect action. Authenticated routes are GET `/api/assistant/status|events`, POST `/api/assistant/connect`, `/turn` (`text`), `/cancel`, `/approval` (`id`, `decision:reject|cancel`). These are workbench-session routes, not arbitrary RPC forwarding; use the UI rather than extracting browser credentials. No accept/grant or login-token API exists.

On `needs_login`, the UI exposes only the dedicated `login_directory`. If the user explicitly asks to log in, use that directory as CODEX_HOME, with sibling process-home for HOME/USERPROFILE, and the verified Codex binary's `-c 'cli_auth_credentials_store="file"' login` flow (same file store as the adapter). Hand the credential/consent steps to the user. Do not copy existing auth files, change global Codex configuration, sign out other sessions, or echo raw authorization links/tokens. See [assistant operator details](../../ASSISTANT.zh-CN.md).

The adapter supports verified 0.169.x only. Missing/unlogged/incompatible Codex must not stop basic customer work. Only submitted text is sent; never auto-attach customer data or resend after disconnect. Session mapping is private and owned by the selected workbench database; never resume a user-provided foreign thread ID. Command/file/permission approvals are deny-only in this phase. Model output cannot itself authorize customer writes or email sends.

## 潜客

让用户通过「潜客」查看暂存批次。将已经完成的证据研究交接到工作台时，按 find-potential-customers Skill 的 Workbench staging 契约运行 `trade_helper.cli leads stage`，或让用户选择同样的研究 JSON。确认阶段只在工作台入库预览中进行；重复提示、置信度和过期联系方式以该预览为准。暂存结果不是客户入库成功。

## 样品邮件

让用户在「邮件」选择客户与样品图片目录，核对逐封预览，再由用户点击确认发送。修改任一项后重新预览。操作超时或服务重启后优先查看「投递历史」，待核实项需要先核对发件记录。工作台与插件使用同一投递台账。

## 客户导入预览

通过「导入」选择 CSV 或 XLSX 后核对字段映射、行错误和重复候选。工作台的认证 API `POST /api/customer-import/preview/{csv|xlsx}` 接收原始文件字节，返回临时预览 ID、列名、建议映射和第一页结果。`POST /api/customer-import/{id}/mapping` 接收 `columns`（按原列顺序的客户字段名或 null）和 `offset`。将用户选定的跳过、新增或合并目标保留为逐行决定。此阶段不写客户库，不能用旧 upsert 工具代替导入确认。

### 客户导入导出

工作台「导入导出」支持 CSV/XLSX。上传和映射只生成预览。核对错误与重复后，明确选择新增、合并或跳过，并在批次确认中核对数量。合并只补空字段。重开页面后可在「导入历史」核实是否提交成功或确认撤销。遇到撤销冲突，保留当前资料。下载的客户工作簿可回读客户字段、标签和跟进；含历史的行以新增方式恢复。完整数据库备份与还原使用「设置」。
