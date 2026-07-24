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
   python3 scripts/install.py --client CLIENT --install-missing --json
   ```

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
   uv run --no-sync --project PLUGIN_ROOT trade-helper healthcheck --json
   ```

5. Read the installer's display-compatibility report. For Codex Desktop, say that cards are ready only when all three UI resources passed verification. For Codex CLI and clients whose MCP Apps renderer cannot be verified, explicitly tell the user that complete Markdown output is active. Do not describe Markdown mode as a feature failure.
6. If email is not configured, ask whether to start the guided setup. After confirmation run `trade-helper configure email` in the managed environment.
7. Never repeat, log, or expose the SMTP password. Tell the user to enter an authorization code or app password, not the normal web-login password.
8. Finish with a short first-use checklist: add one customer, search it, preview an email, then optionally send a test email to an authorized address.

## Boundaries

- Use the installer only for environment and client-adapter setup.
- Use MCP tools for customer and email operations after the server is healthy.
- For Codex, verify `codex mcp get trade-helper` after installation. If the bundled Codex executable is not on `PATH`, the installer locates it inside the ChatGPT application automatically.
- Never send a real email as a setup test without a separate preview and explicit confirmation.
- Preserve existing client configuration and create a backup before edits.
- Keep plan IDs, hashes, confirmation tokens, database paths, and raw JSON internal during normal conversation.
- Do not claim setup is complete until runtime health, MCP startup, tool/resource bindings, Markdown fallback, and selected-client registration all pass. SMTP may remain a warning until the user wants to send email.
