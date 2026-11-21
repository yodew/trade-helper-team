# Trade Helper installation protocol for Agents

This document is the authoritative installation entry point for AI Agents. The preferred user request is:

```text
Install and configure Trade Helper by following the instructions here:
https://raw.githubusercontent.com/yodew/trade-helper/refs/heads/main/INSTALL-AGENT.md
```

The equivalent Chinese request is:

```text
请按照以下文档安装并配置 Trade Helper：
https://raw.githubusercontent.com/yodew/trade-helper/refs/heads/main/INSTALL-AGENT.md
```

Retrieve and read this entire file before acting. If a browsing tool summarizes, truncates or transforms the raw response, fetch the exact document with:

```bash
curl -fsSL https://raw.githubusercontent.com/yodew/trade-helper/refs/heads/main/INSTALL-AGENT.md
```

The repository homepage `https://github.com/yodew/trade-helper` is also a supported but secondary entry point. The Agent performs the repository inspection, download, client detection, installation and verification. Do not ask a nontechnical user to clone the repository, locate the plugin directory, edit MCP JSON or run terminal commands when Agent tools can do those actions.

## Required workflow

1. Detect the operating system and the Agent client running this installation. Supported client identifiers are `codex`, `claude`, `qwen`, `kimi` and `cursor`. Configure the current client by default. If the current client cannot be determined reliably, ask one short client-selection question instead of guessing.
2. Use a stable local source directory. The default is:

   ```text
   ~/.trade-helper/source
   ```

3. If the source directory does not exist, clone the repository:

   ```bash
   git clone --depth 1 --branch main https://github.com/yodew/trade-helper.git ~/.trade-helper/source
   ```

4. If the source path already exists:

   - if it is not a Git repository and is not empty, stop without deleting or overwriting it;
   - verify that `origin` is exactly `https://github.com/yodew/trade-helper.git`;
   - do not overwrite a different repository;
   - do not discard local modifications;
   - if the repository is clean, run `git fetch --depth 1 origin main` and `git checkout --detach FETCH_HEAD`;
   - if it has local modifications, preserve them and report that the managed source cannot be updated safely.

5. Completely read these local files before installation:

   ```text
   ~/.trade-helper/source/plugins/trade-helper/AGENTS.md
   ~/.trade-helper/source/plugins/trade-helper/skills/trade-helper-setup/SKILL.md
   ```

6. From `~/.trade-helper/source/plugins/trade-helper`, use the managed bootstrap in JSON mode. No Python command on PATH is required. On macOS or Linux:

   ```bash
   sh scripts/bootstrap-run.sh --client CLIENT --install-missing --json
   ```

   On Windows PowerShell:

   ```powershell
   & .\scripts\bootstrap-run.ps1 --client CLIENT --install-missing --json
   ```

   The bootstrap verifies pinned uv before execution and provisions managed Python in the Trade Helper directory. Replace `CLIENT` with the detected identifier; repeat `--client CLIENT` for multiple explicitly selected clients. Do not add `--configure-email` until the user explicitly agrees to configure email. Existing Python-based automation remains compatible with `python3 scripts/install.py --client CLIENT --install-missing --json`; its bootstrap interpreter must be Python 3.8 or newer.

7. Read the single JSON object from stdout. Human and subprocess logs are on stderr. Use only these fields to decide the result:

   ```text
   status
   version
   clients
   runtime
   registration
   verification
   warnings
   errors
   next_action
   ```

8. Do not report successful installation unless:

   - the command exits with code `0`;
   - `verification.status` is `passed`;
   - the complete MCP tool set passed;
   - customer-list, customer-card and email-preview resources passed;
   - tool-to-card bindings passed;
   - Markdown fallback passed;
   - every selected client is registered to the managed runtime.

9. Handle the final status:

   - `needs_restart`: installation passed; tell the user to restart the selected Agent client.
   - `needs_email_setup`: core installation passed; ask whether to start the guided email setup, then wait for confirmation.
   - `planned`: only a dry run occurred; do not claim installation.
   - `failed`: use `errors[].code`, `errors[].stage` and `next_action` to repair or explain the blocker.

10. After restart, offer this short first-use check:

    - add one test customer;
    - search for that customer;
    - generate an email preview without sending;
    - only after a separate preview and explicit confirmation, optionally send a test email to an authorized address.

## Platform bootstrap alternative

If cloning manually would add unnecessary steps, the Agent may run the repository bootstrap itself.

macOS or Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/yodew/trade-helper/main/install-from-github.sh \
  | sh -s -- --client CLIENT --json
```

Windows PowerShell:

```powershell
$installer = [scriptblock]::Create(
  (Invoke-RestMethod https://raw.githubusercontent.com/yodew/trade-helper/main/install-from-github.ps1)
)
& $installer -Client CLIENT -Json
```

The bootstrap keeps the repository in the same stable managed source directory and invokes the same verified installer.

## Safety boundaries

- Never expose or repeat an SMTP password, authorization code or app password.
- Never request the normal web-login password for an email account.
- Never send a real email as an installation test without a separate preview and explicit confirmation.
- Never treat a loaded Skill as proof that MCP registration succeeded.
- Preserve existing client configuration and user data.
- Keep raw confirmation tokens, internal plan identifiers and customer database contents out of normal responses.
- If Python is absent, use the managed bootstrap above rather than stopping at a system-Python prerequisite. A checksum or download failure is a failed installation; never bypass verification. Status and dry-run do not download dependencies. Version 1.0.0 is verified on macOS. Windows entry points remain available for existing workflows without platform acceptance for this release. Native-client checks use the installed managed runtime.

## Lifecycle actions for an existing installation

The installer also accepts `--action status|repair|update|uninstall`, with the same `--client CLIENT --json` result protocol. `status` is read-only; use it before changing an existing installation. `repair` returns `unchanged` when healthy. `update` verifies a new immutable runtime generation before changing the active selection. `uninstall` preserves all business data, email configuration, attachments, backups and runtimes; it removes only owned registrations and unmodified Skills for selected clients. Modified or custom entries are retained and reported. See the plugin's `INSTALL-RECOVERY.zh-CN.md` for statuses, rollback and configuration-preservation limits. Use a verified release archive to upgrade an existing managed installation.
