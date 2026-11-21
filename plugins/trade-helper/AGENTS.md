# Trade Helper installation for Agents

When the user explicitly asks to install, initialize, configure, check, or repair Trade Helper:

1. Detect the current Agent client when possible.
2. From this directory run `sh scripts/bootstrap-run.sh --client CLIENT --install-missing --json` on macOS/Linux, or `& .\scripts\bootstrap-run.ps1 --client CLIENT --install-missing --json` in Windows PowerShell. This provisions checksum-verified managed uv/Python without requiring system Python. Existing Python automation may still use `python3 scripts/install.py --client CLIENT --install-missing --json`. The installer supports both a complete source/release tree and an already-installed Codex plugin cache. Read the final JSON object from stdout and use `status`, `errors[].code`, and `next_action`; do not parse human logs.
3. Do not report success unless the installer completes its mandatory MCP, tool, card-resource, Markdown-fallback, and client-registration verification.
4. For an existing installation use the same managed bootstrap with `--action status --client CLIENT --json`; it is read-only and does not download dependencies. Use `--action repair` only when repair is needed. Do not stop at a missing system-Python command; the managed entry supports that case.
5. Keep implementation identifiers and raw configuration internal. Give nontechnical users only the actions they need to take.
6. Email setup is optional. Ask before starting it, never expose the SMTP secret, and tell the user to enter an authorization code or app password rather than their normal login password.
7. Never send a real email without a separate preview and explicit confirmation.

After installation, use `skills/trade-helper-setup/SKILL.md` as the authoritative setup and repair workflow.

## Version iteration

For version development, `ROADMAP.zh-CN.md` is the source of truth. Read it completely before changing code. Start with the task named by “下一执行任务”, complete tasks in order, run the task-specific acceptance checks, and update both the checkbox and next-task pointer in the same change. Do not pull work from a later version unless all earlier release gates pass or the user explicitly changes the roadmap.

When installer or client-registration behavior changes, run `uv run pytest tests/test_install_e2e.py` in addition to the full suite. This isolated harness uses a temporary HOME plus fake Codex and uv executables; never replace it with tests that depend on the developer's installed clients, customer database, or email configuration.
