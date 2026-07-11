---
name: trade-helper-setup
description: Check, initialize, install, or repair the Trade Helper runtime for Codex, Claude Code, Qwen Code, Kimi Code CLI, or Cursor. Use when the plugin is first installed, uv or Python dependencies are missing, the MCP server does not start, a supported Agent client needs configuration, or the user asks to set up or diagnose Trade Helper.
---

# Trade Helper Setup

Initialize the shared Python runtime and client adapter without exposing customer data or SMTP credentials.

## Workflow

1. Identify the current client as `codex`, `claude`, `qwen`, `kimi`, or `cursor`.
2. From the plugin root, run a dry check first:

   ```bash
   python3 scripts/install.py --client CLIENT --dry-run
   ```

3. Explain missing dependencies and filesystem changes. If uv is missing, obtain explicit user confirmation before installing it.
4. After confirmation, run:

   ```bash
   python3 scripts/install.py --client CLIENT --install-missing
   ```

5. Run the health check:

   ```bash
   uv run trade-helper healthcheck
   ```

6. Report the workspace, database path, client activation/reload step, and any warnings. Never print SMTP passwords.

## Client Notes

- Codex: use the bundled `.codex-plugin` manifest and repository marketplace entry.
- Claude Code: load the bundled `.claude-plugin` manifest; use `claude --plugin-dir PLUGIN_ROOT` for local testing.
- Qwen Code: install the root `qwen-extension.json` extension.
- Kimi Code CLI: install the root `kimi.plugin.json` plugin and reload the session.
- Cursor: the installer links or copies Skills to `~/.cursor/skills` and backs up `~/.cursor/mcp.json` before changing it.

Do not claim setup is complete until the health check succeeds. SMTP configuration may remain a warning until the user wants to send email.
