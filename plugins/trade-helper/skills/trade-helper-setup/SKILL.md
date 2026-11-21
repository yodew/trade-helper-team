---
name: trade-helper-setup
description: Check, initialize, install, configure, or repair the Trade Helper runtime for Codex, Claude Code, Qwen Code, Kimi Code CLI, or Cursor. Use when the user says 初始化外贸助手, 配置外贸助手, 检查外贸助手, 配置发件邮箱, the plugin is first installed, dependencies are missing, or the MCP server does not start.
---

# Trade Helper Setup

Default to Chinese unless the user asks for another language. Hide implementation details from nontechnical users and explain only actions they need to take.

## Workflow

1. Identify the current client automatically when possible.
   If the user supplied the raw `INSTALL-AGENT.md` URL or `https://github.com/yodew/trade-helper`, follow the repository-root `INSTALL-AGENT.md`. Clone or update the repository in `~/.trade-helper/source` yourself; do not ask the user to perform repository or terminal steps when Agent tools are available.
2. From the plugin root, run the installer. It uses mainland-China mirrors by default:

   ```bash
   sh scripts/bootstrap-run.sh --client CLIENT --install-missing --json
   ```

   On Windows PowerShell use `& .\scripts\bootstrap-run.ps1` with the same arguments. Do not require the user to install system Python or uv. The bootstrap verifies pinned uv and stores managed Python/cache in the plugin workspace; verification failures must stop without executing the downloaded content. For an existing Python-based Agent workflow, `python3 scripts/install.py` remains supported.

   Prefer JSON mode for every non-interactive Agent run. Read only the final JSON object on stdout; process logs are on stderr. Decide the next step from `status`, `errors[].code`, and `next_action`, not by parsing translated human-readable logs. The stable top-level fields are `status`, `version`, `clients`, `runtime`, `registration`, `verification`, `warnings`, `errors`, and `next_action`.

   The installer automatically distinguishes a complete source/release tree from an already-installed Codex plugin cache. In the cache case it must reuse the installed plugin, initialize the managed runtime, and register MCP without requiring a marketplace file beside the cached plugin.

   For Codex, this step must complete both native plugin installation and explicit `trade-helper` MCP registration. A loaded Skill is not proof that MCP tools are registered.

3. Let the installer finish its mandatory post-install verification. It must start the MCP server over stdio and verify all of the following before reporting success:

   - the complete MCP tool set is present;
   - the customer-list, customer-card, and email-preview resources load with `text/html;profile=mcp-app`;
   - card-enabled tools point to the expected UI resources;
   - customer lists, customer details, and email previews have complete readable Markdown fallback content;
   - every selected client has a valid `trade-helper` MCP registration that uses the managed runtime.

4. Run the health check in the managed project environment if diagnosing an existing installation. Do not ask the user to execute shell commands when tools are available:

   ```bash
   sh scripts/bootstrap-run.sh --action status --client CLIENT --json
   ```

   Health checks are read-only. `WORKSPACE_NOT_INITIALIZED` with `next_action=setup` means initialization is still required, rather than a successful check. `DATABASE_FUTURE_SCHEMA`, `DATABASE_SCHEMA_UNSUPPORTED`, and `DATABASE_STRUCTURE_UNSUPPORTED` must preserve the existing database; never delete it, reset its version, or recreate it to make verification pass. Missing or unwritable directories require repair; do not report success from a mixture of passed and failed checks.

5. Read the installer's display-compatibility report. For Codex Desktop, say that cards are ready only when all three UI resources passed verification. For Codex CLI and clients whose MCP Apps renderer cannot be verified, explicitly tell the user that complete Markdown output is active. Do not describe Markdown mode as a feature failure.
6. If email is not configured, ask whether to start the guided setup. After confirmation run `trade-helper configure email` in the managed environment.
7. Never repeat, log, or expose the SMTP password. Tell the user to enter an authorization code or app password, not the normal web-login password.
8. Finish with a short first-use checklist: add one customer, search it, preview an email, then optionally send a test email to an authorized address.

## Boundaries

- Use the installer only for environment and client-adapter setup.
- Use MCP tools for customer and email operations after the server is healthy.
- For Codex, verify the actual MCP command/arguments using the structured lifecycle status after installation. If the bundled Codex executable is not on `PATH`, the installer locates it inside the ChatGPT application automatically.
- Never send a real email as a setup test without a separate preview and explicit confirmation.
- Preserve existing client configuration and create a backup before edits.
- Keep plan IDs, hashes, confirmation tokens, database paths, and raw JSON internal during normal conversation.
- Do not claim setup is complete until runtime health, MCP startup, tool/resource bindings, Markdown fallback, and selected-client registration all pass. SMTP may remain a warning until the user wants to send email.

## Installation recovery

- `CLIENT_EXECUTABLE_MISSING` means historical configuration exists but the client executable was not found. Locate the actual client, or use the user's explicitly chosen `--client` target; do not claim the client is installed because its directory exists.
- `CLIENT_CONFIG_INVALID` means existing configuration must be repaired without discarding its contents. Do not replace it with an empty object to make installation pass.
- `CLIENT_CONFIG_NOT_WRITABLE` and `CLIENT_CONFIG_WRITE_FAILED` mean registration failed. Check permissions or the reported file lock before retrying; never request a system-wide permission change as a routine workaround.
- `CLIENT_CONFIG_ROLLBACK_FAILED` means automatic restoration was incomplete. Preserve the private recovery snapshot and use its `recovery.txt` mapping to restore the original files before retrying. Keep the snapshot contents and configuration secrets out of chat and logs.
- Repeat installation should reuse unchanged configuration and Skills. A failed multi-client registration must not be presented as partial success.

## Release payloads

When preparing a distributable source tree, run `python3 scripts/build_release.py --output-dir DESTINATION` from the plugin directory. Read its final JSON, verify the ZIP against the adjacent SHA-256 file, and inspect `release-manifest.json` after extracting. Reject a missing or mismatched checksum. A `built` result only verifies the payload; it does not certify database compatibility or real client/platform acceptance. Never distribute the developer workspace wholesale or include customer databases, outbox contents, SMTP configuration, or logs.


## Lifecycle actions

Use the same `scripts/install.py --client CLIENT --json` entry with `--action status|repair|update|uninstall` (default `install`). All modification actions support `--dry-run`. Status is read-only and must not trigger setup or repairs. `ready` means the inspected runtime and selected registrations passed; `not_installed` is not a successful installation. `needs_repair` requires inspecting stable error codes. `repair` returns `unchanged` for healthy installations; it fills missing Skill files while preserving user edits and client environment/extensions. Updates stage an immutable runtime generation, verify before activation, and retain the previous generation. Do not change runtime-state.json manually or point the launcher at unverified source.

Uninstall only the user's selected clients. It preserves business data, images, SMTP configuration, backups and runtimes. `uninstalled_with_retained_settings` / `retained_custom` means a custom same-name MCP remains; explain that rather than claiming everything was removed. Modified Skills are retained with warnings. Do not delete them or clear business data as a workaround.

`DELIVERY_OR_MAINTENANCE_ACTIVE` requires waiting for the active operation to finish, never killing the sender or forcing a switch. `CODEX_CONFIG_UNVERIFIED` or `CODEX_CUSTOM_CONFIG_REQUIRES_REVIEW` preserves the original installation because native re-registration cannot prove all user settings will survive. Inspect the exact restriction locally without exposing values; do not clear tool allowlists, approval settings, env, or custom data paths to make an update pass. Never retry uncertain mail as part of repair/update/uninstall.


## Managed bootstrap and release gates

Use bootstrap-run even when `python3` is absent. It checks a bundled SHA-256 for uv 0.13.1 before execution, uses managed Python 3.12 with `--no-bin --no-registry`, and stores tools/cache under the installation HOME. `--install-missing` is required before preparing missing dependencies; status/dry-run never download them. `TRADE_HELPER_BOOTSTRAP_ARCHIVE` may select an offline uv archive, but its checksum must match the bundled metadata. Never bypass checksum verification or install with global pip as a workaround.

macOS isolated-HOME testing with system Python commands blocked passed actual download, managed-Python provisioning and full SDK verification; this is not a clean OS VM without Python installed. Windows and real native-client no-Python loading remain unverified release gates. Native published manifests retain their legacy python3 launcher for compatibility; explicit managed MCP registration is verified separately. Do not claim native-client rendering or a new stable release from those SDK checks.

## Local workbench lifecycle (0.5.0 development)

The lifecycle backend and light customer/follow-up UI exist in the development tree; authenticated daylight workflows have passed isolated browser/MCP checks, theme/settings and backup/restore have also passed isolated real-browser acceptance, while platform release gates remain incomplete. Do not present it as a released workbench. For user lifecycle requests prefer [Workbench](../workbench/SKILL.md) and its `workbench_open/status/stop` MCP tools. In the verified runtime the fallback is `python -m trade_helper.cli workbench start|status|open|stop --json`. `status` is read-only. Parse the public status (`running`, `stopped`, `unverified`) or nonzero error `errors[].code`; never infer ownership from PID alone. Do not manually edit private service state or kill an unverified PID.

`open` starts idempotently and hands a one-use capability to the local browser through a private HTML document, not a token in an HTTP URL. With `--no-browser`, return the local `launch_document` as a local file link when the user needs to open it; never read its hidden form value into chat. An expired entry requires a fresh `open`. A direct `url` does not establish a browser session. Startup must not initialize or migrate an existing customer database. `--db` explicitly selects a database without changing stored paths. Close the service only with `stop`; closing the page leaves it running. User-assisted file handoff was verified on this macOS session; Windows remains unverified.


### Workbench settings contracts (development)

Authenticated same-origin endpoints: GET `/api/settings` (selected paths/status), GET/PATCH `/api/preferences` (`theme`: light|dark; PATCH requires `expected_revision`), GET/PUT `/api/settings/sender` (PUT requires `expected_revision`; blank password preserves existing; never echo secrets), GET/POST `/api/backups` (latest100 / create), POST `/api/backups/preview` (`backup_id`), POST `/api/backups/restore` (`backup_id`, returned `preview_id`, `confirmed:true`). Revision conflicts require reload, never automatic overwrite. Theme defaults light and persists independently of customer data and port. Preference files from future/unknown versions are preserved and refuse writes.

SMTP configuration edits require the user's request to configure email; ordinary status inspection does not authorize credential edits. No save operation connects to SMTP or sends mail. Backups contain the database only; credential configuration has separate private pre-write history. Restore requires an explicit review of the returned table counts and user confirmation for the selected backup; never infer confirmation from an earlier preview, reuse an expired proposal, or automatically retry after an uncertain result. Shared restore creates a safety backup and rejects stale/unsupported databases. Keep raw revisions, proposal IDs and all capabilities out of chat/logs.

## 诊断包

用户需要可分享的诊断包时，使用已安装的 `trade-helper diagnostics --output FILE --json`，选择一个未使用的本地 ZIP 文件名。说明包内只包含版本、状态和错误码。不要附加数据库、配置文件、原始日志或运行凭证。
