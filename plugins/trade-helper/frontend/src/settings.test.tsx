// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Dialog } from "./dialog";
import { useTheme } from "./theme";
import { BackupsPanel } from "./backups-panel";
import { SettingsPage } from "./settings-page";

const fetcher = vi.fn<(request: Request) => Promise<Response>>();
beforeEach(() => {
  sessionStorage.setItem("trade-helper.session", "synthetic-settings-test");
  document.documentElement.dataset["theme"] = "light";
  vi.stubGlobal("fetch", fetcher);
  fetcher.mockReset();
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true;
    },
  });
});
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
});
function Appearance() {
  const theme = useTheme();
  return <SettingsPage theme={theme} changed={() => undefined} />;
}

test("theme is explicit, persists through API and reloads without offering automatic mode", async () => {
  let theme = "light";
  const writes: unknown[] = [];
  fetcher.mockImplementation(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/api/preferences") {
      if (request.method === "PATCH") {
        const body: unknown = await request.json();
        writes.push(body);
        theme = "dark";
      }
      return Response.json({ theme, revision: theme === "light" ? "first" : "second" });
    }
    return Response.json(
      { error: { code: "SYNTHETIC_UNAVAILABLE", message: "测试中不加载其他设置" } },
      { status: 503 },
    );
  });
  const user = userEvent.setup();
  const mounted = render(<Appearance />);
  const dark = await screen.findByRole<HTMLButtonElement>("button", { name: "夜间" });
  await waitFor(() => expect(dark.disabled).toBe(false));
  await user.click(dark);
  await waitFor(() => expect(document.documentElement.dataset["theme"]).toBe("dark"));
  expect(writes).toEqual([{ theme: "dark", expected_revision: "first" }]);
  expect(screen.queryByText("跟随系统")).toBeNull();
  mounted.unmount();
  document.documentElement.dataset["theme"] = "light";
  render(<Appearance />);
  await waitFor(() => expect(document.documentElement.dataset["theme"]).toBe("dark"));
});

test("restore requires preview, checkbox and a separate explicit click; Enter cannot restore", async () => {
  const writes: unknown[] = [];
  fetcher.mockImplementation(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/api/backups/preview")
      return Response.json({
        backup_id: "synthetic.sqlite",
        preview_id: "synthetic-preview",
        current_counts: [{ table: "customers", rows: 5 }],
        backup_counts: [{ table: "customers", rows: 2 }],
      });
    if (path === "/api/backups/restore") {
      writes.push(await request.json());
      return Response.json({
        restored_backup_id: "synthetic.sqlite",
        safety_backup_id: "safety.sqlite",
      });
    }
    return Response.json({
      items: [{ id: "synthetic.sqlite", created_at: "2026-11-18", byte_count: 1024 }],
    });
  });
  const changed = vi.fn();
  const user = userEvent.setup();
  render(<BackupsPanel changed={changed} />);
  await user.click(await screen.findByRole("button", { name: "预览恢复" }));
  const confirm = await screen.findByRole<HTMLButtonElement>("button", { name: "确认恢复" });
  expect(confirm.disabled).toBe(true);
  await user.click(screen.getByRole("checkbox"));
  await user.keyboard("{Enter}");
  expect(writes).toHaveLength(0);
  await user.click(confirm);
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(writes).toEqual([
    { backup_id: "synthetic.sqlite", preview_id: "synthetic-preview", confirmed: true },
  ]);
  expect(await screen.findByRole("status")).toHaveProperty(
    "textContent",
    "已恢复。恢复前备份：safety.sqlite",
  );
});

test("a failed dialog save restores focus inside the modal after controls unlock", async () => {
  const props = {
    title: "测试编辑",
    cancel: () => undefined,
    submit: async () => undefined,
    label: "保存",
    busy: true,
  };
  const view = render(
    <Dialog {...props}>
      <input aria-label="测试字段" disabled />
    </Dialog>,
  );
  view.rerender(
    <Dialog {...props} busy={false} error={<p role="alert">未保存，请检查输入。</p>}>
      <input aria-label="测试字段" />
    </Dialog>,
  );
  await waitFor(() =>
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "取消" })),
  );
});

test("closing a modal returns focus to the control that opened it", () => {
  const opener = document.createElement("button");
  opener.textContent = "打开编辑";
  document.body.append(opener);
  opener.focus();
  const view = render(
    <Dialog
      title="编辑"
      cancel={() => undefined}
      submit={async () => undefined}
      label="保存"
      busy={false}
    >
      <input aria-label="字段" />
    </Dialog>,
  );
  screen.getByLabelText("字段").focus();
  view.unmount();
  expect(document.activeElement).toBe(opener);
  opener.remove();
});
