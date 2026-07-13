# Customer Card UI Spike

This branch keeps the production stdio MCP server unchanged and adds a separate Apps SDK-compatible endpoint for validating customer cards.

The same read-only card resource and tools are also registered on the existing local stdio MCP in this validation branch. This is intentional: it tests whether the Codex desktop host renders MCP Apps resources from a fully local plugin without an App ID or HTTPS endpoint.

## Local protocol check

```bash
uv run trade-helper-card-app
```

The Streamable HTTP endpoint is available at `http://127.0.0.1:8765/mcp`.

## Host validation

1. Expose the local endpoint through a trusted HTTPS development tunnel.
2. Enable ChatGPT Developer Mode and register the HTTPS MCP URL.
3. Copy the resulting `plugin_asdk_app...` ID into `.app.json` based on `.app.example.json`.
4. Add `"apps": "./.app.json"` to `.codex-plugin/plugin.json` only on this validation branch.
5. Reinstall the local plugin and open a new Codex task.
6. Ask: `显示 rudyoo@126.com 的客户卡片`.

Do not wire the app into the stable plugin until the inline iframe, widget-only `_meta`, and UI-initiated refresh call are all verified.

## Local stdio host experiment

Reinstall this validation branch, start a new Codex task, and ask:

```text
显示 rudyoo@126.com 的客户卡片
```

Pass: an inline interactive card appears and its refresh button works.

Fail: Codex displays only text/JSON, ignores the `ui://` resource, or does not expose the card tool. A failure means this Codex host does not currently support fully local MCP Apps rendering.
