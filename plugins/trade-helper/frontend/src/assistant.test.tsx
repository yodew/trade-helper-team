// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AssistantPanel } from "./assistant-panel";
import { assistantSchema } from "./assistant-models";

const ready = assistantSchema.parse({
  state: "ready",
  installed: true,
  cli_version: "0.169.0",
  message: "已连接",
  revision: 1,
  messages: [],
  approvals: [],
});
const fetcher = vi.fn<(request: Request) => Promise<Response>>();
beforeEach(() => {
  sessionStorage.setItem("trade-helper.session", "synthetic-assistant-session");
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

test("opening the assistant does not connect automatically and a failed send keeps the question", async () => {
  const posts: unknown[] = [];
  fetcher.mockImplementation(async (request) => {
    if (request.method === "POST") {
      posts.push(await request.json());
      return Response.json(
        { error: { code: "CODEX_DISCONNECTED", message: "连接中断，未自动重发。" } },
        { status: 409 },
      );
    }
    return Response.json(ready);
  });
  const user = userEvent.setup();
  render(<AssistantPanel close={() => undefined} />);
  await screen.findByText("可以提问");
  expect(posts).toHaveLength(0);
  await user.type(screen.getByLabelText("你的问题"), "请保留这个问题");
  await user.click(screen.getByRole("button", { name: "发送问题" }));
  await screen.findByRole("alert");
  expect(screen.getByLabelText<HTMLTextAreaElement>("你的问题").value).toBe("请保留这个问题");
  expect(posts).toEqual([{ text: "请保留这个问题" }]);
});

test("approval controls submit rejection without exposing an accept action", async () => {
  let current = {
    ...ready,
    state: "approval",
    revision: 2,
    approvals: [{ id: "synthetic-approval", kind: "command" }],
  };
  let received: unknown;
  fetcher.mockImplementation(async (request) => {
    if (request.method === "POST") {
      received = await request.json();
      current = { ...current, state: "ready", revision: 3, approvals: [] };
    }
    return Response.json(current);
  });
  const user = userEvent.setup();
  render(<AssistantPanel close={() => undefined} />);
  await user.click(await screen.findByRole("button", { name: "拒绝并继续" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "拒绝并继续" })).toBeNull());
  expect(received).toEqual({ id: "synthetic-approval", decision: "reject" });
  expect(screen.queryByRole("button", { name: "批准" })).toBeNull();
});

test("an older polling response cannot replace the accepted turn state", async () => {
  let getCount = 0;
  let release: (response: Response) => void = () => {
    throw new TypeError("Deferred response not initialized");
  };
  const pending = new Promise<Response>((resolve) => {
    release = resolve;
  });
  const running = {
    ...ready,
    state: "running",
    revision: 10,
    messages: [{ id: "local-1", role: "user", text: "新问题" }],
  };
  fetcher.mockImplementation((request) => {
    if (request.method === "POST") return Promise.resolve(Response.json(running));
    getCount += 1;
    if (getCount === 2) return pending;
    return Promise.resolve(Response.json(getCount > 2 ? running : ready));
  });
  const user = userEvent.setup();
  render(<AssistantPanel close={() => undefined} />);
  await screen.findByText("可以提问");
  await waitFor(() => expect(getCount).toBe(2), { timeout: 2000 });
  await user.type(screen.getByLabelText("你的问题"), "新问题");
  await user.click(screen.getByRole("button", { name: "发送问题" }));
  await screen.findByText("正在回复");
  await act(async () => {
    release(Response.json(ready));
  });
  expect(screen.getByText("正在回复")).toBeTruthy();
  expect(screen.getByText("新问题")).toBeTruthy();
});
