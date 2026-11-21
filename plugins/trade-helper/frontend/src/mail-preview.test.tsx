// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MailPreviewDialog } from "./mail-preview";
import { mailPreviewSchema } from "./mail-models";

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true;
    },
  });
});
afterEach(() => {
  cleanup();
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
});

test("preview exposes each rendered message and only the explicit send action submits", async () => {
  const send = vi.fn<() => Promise<void>>().mockResolvedValue();
  const user = userEvent.setup();
  const preview = mailPreviewSchema.parse({
    plan_id: "synthetic",
    expires_at: "2026-12-01 12:00",
    messages: [
      {
        customer_id: 1,
        name: "甲",
        company: null,
        email: "a@example.test",
        subject: "给甲的主题",
        body: "给甲的正文",
      },
      {
        customer_id: 2,
        name: "乙",
        company: null,
        email: "b@example.test",
        subject: "给乙的主题",
        body: "给乙的正文",
      },
    ],
    files: ["样品.jpg"],
    total_bytes: 1024,
    skipped: [],
  });
  const dialog = render(
    <MailPreviewDialog preview={preview} busy={false} close={() => undefined} send={send} />,
  );
  expect(screen.getByText("给甲的正文")).toBeTruthy();
  expect(screen.getByText("给乙的正文")).toBeTruthy();
  expect(screen.getByText("样品.jpg")).toBeTruthy();
  await user.keyboard("{Enter}");
  expect(send).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "确认发送这些邮件" }));
  expect(send).toHaveBeenCalledOnce();
  dialog.rerender(<MailPreviewDialog preview={preview} busy close={() => undefined} send={send} />);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "正在处理…" }).disabled).toBe(true);
});
