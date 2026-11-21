// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./app";
import { customerSchema, fields } from "./models";

const buyer = customerSchema.parse({
  ...Object.fromEntries(fields.map(([key]) => [key, null])),
  id: 1,
  name: "Buyer One",
  company: "Example Test",
  created_at: "legacy timestamp",
  updated_at: "revision-one",
  tags: [],
  events: [],
});
const second = { ...buyer, id: 2, name: "Buyer Two" };
const page = { total: 2, limit: 30, offset: 0, customers: [buyer, second] };
const summary = { overdue: 1, today: 1, next7: 0, later: 0, invalid: 0, unscheduled: 0 };
const fetcher = vi.fn(async (request: Request): Promise<Response> => {
  const url = new URL(request.url);
  if (url.pathname === "/api/followups")
    return Response.json({
      ...page,
      summary,
      reference_date: "2026-11-18",
      timezone_name: "Asia/Shanghai",
    });
  if (url.pathname === "/api/customers") return Response.json(page);
  if (url.pathname.endsWith("/events"))
    return Response.json({ total: 0, limit: 5, offset: 0, events: [] });
  return Response.json(url.pathname.endsWith("/2") ? second : buyer);
});
beforeEach(() => {
  sessionStorage.setItem("trade-helper.session", "synthetic-unit-capability");
  vi.stubGlobal("fetch", fetcher);
  fetcher.mockClear();
});
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

test("switching customers preserves each unsent followup and date", async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: /Buyer One/ }));
  await user.type(await screen.findByLabelText("跟进内容"), "Keep my draft");
  await user.type(screen.getByLabelText("同时安排下次跟进（可选）"), "2030-01-01");
  await user.click(screen.getByRole("button", { name: "设置" }));
  await screen.findByRole("heading", { name: "外观" });
  await user.click(screen.getByRole("button", { name: "今日跟进" }));
  expect(screen.getByLabelText<HTMLTextAreaElement>("跟进内容").value).toBe("Keep my draft");
  await user.click(screen.getByRole("button", { name: /Buyer Two/ }));
  await screen.findByRole("heading", { name: "Buyer Two" });
  await user.click(screen.getByRole("button", { name: /Buyer One/ }));
  const draft = await screen.findByLabelText<HTMLTextAreaElement>("跟进内容");
  expect(draft.value).toBe("Keep my draft");
  expect(screen.getByLabelText<HTMLInputElement>("同时安排下次跟进（可选）").value).toBe(
    "2030-01-01",
  );
});

test("a conflict preserves followup input and blocks an automatic second submission", async () => {
  const original = fetcher.getMockImplementation();
  let receivedBody: unknown;
  fetcher.mockImplementation(async (request) => {
    if (request.method === "POST") {
      receivedBody = await request.json();
      return Response.json(
        { error: { code: "CUSTOMER_CONFLICT", message: "客户资料已被其他入口更新。" } },
        { status: 409 },
      );
    }
    if (!original) throw new TypeError("Missing fixture handler");
    return original(request);
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: /Buyer One/ }));
  await user.type(await screen.findByLabelText("跟进内容"), "Do not overwrite");
  await user.click(screen.getByRole("button", { name: "记录跟进" }));
  await screen.findByText("客户资料已被其他入口更新。");
  expect(screen.getByLabelText<HTMLTextAreaElement>("跟进内容").value).toBe("Do not overwrite");
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "记录跟进" }).disabled).toBe(true);
  const sent = fetcher.mock.calls.filter(([request]) => request.method === "POST");
  expect(sent).toHaveLength(1);
  expect(receivedBody).toEqual({
    expected_updated_at: "revision-one",
    content: "Do not overwrite",
    next_follow_up_at: null,
  });
  if (original) fetcher.mockImplementation(original);
});

test("opening without a plugin session exposes no customer data", async () => {
  sessionStorage.clear();
  render(<App />);
  await screen.findByText("请通过插件重新打开工作台，以建立本机会话。");
  await waitFor(() => expect(fetcher).not.toHaveBeenCalled());
  expect(screen.queryByText("Buyer One")).toBeNull();
});

test("editing a field submits only the explicit change with the loaded revision", async () => {
  const { CustomerEdit } = await import("./customer-edit");
  // jsdom has no dialog top layer; this test exercises form payloads, not native dialog behavior.
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true;
    },
  });
  const original = fetcher.getMockImplementation();
  let receivedBody: unknown;
  fetcher.mockImplementation(async (request) => {
    receivedBody = await request.json();
    return Response.json({ ...buyer, city: "Shanghai", updated_at: "revision-two" });
  });
  const saved = vi.fn();
  const closed = vi.fn();
  const user = userEvent.setup();
  render(<CustomerEdit customer={buyer} mode="edit" close={closed} saved={saved} />);
  await user.type(screen.getByLabelText("城市"), "Shanghai");
  await user.click(screen.getByRole("button", { name: "保存修改" }));
  await waitFor(() => expect(saved).toHaveBeenCalledOnce());
  expect(closed).toHaveBeenCalledOnce();
  expect(receivedBody).toEqual({
    expected_updated_at: "revision-one",
    changes: { city: "Shanghai" },
  });
  if (original) fetcher.mockImplementation(original);
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
});

test("editor locks all draft fields until a pending save completes", async () => {
  const { CustomerEdit } = await import("./customer-edit");
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true;
    },
  });
  const original = fetcher.getMockImplementation();
  let complete: (response: Response) => void = () => {
    throw new TypeError("Deferred response not initialized");
  };
  const pending = new Promise<Response>((resolve) => {
    complete = resolve;
  });
  fetcher.mockImplementation(() => pending);
  const closed = vi.fn();
  const user = userEvent.setup();
  render(<CustomerEdit customer={buyer} mode="edit" close={closed} saved={vi.fn()} />);
  await user.type(screen.getByLabelText("城市"), "Pending city");
  await user.click(screen.getByRole("button", { name: "保存修改" }));
  try {
    expect(screen.getByLabelText<HTMLInputElement>("城市").disabled).toBe(true);
    expect(screen.getByLabelText<HTMLInputElement>("付款方式").disabled).toBe(true);
    expect(screen.getByLabelText<HTMLTextAreaElement>("备注").disabled).toBe(true);
    expect(closed).not.toHaveBeenCalled();
  } finally {
    complete(Response.json({ ...buyer, city: "Pending city", updated_at: "revision-two" }));
    if (original) fetcher.mockImplementation(original);
    Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  }
  await waitFor(() => expect(closed).toHaveBeenCalledOnce());
});

test("customer markup is rendered as literal text in the customer workspace", async () => {
  const display = "<em>显示为普通文本</em>";
  const original = fetcher.getMockImplementation();
  fetcher.mockImplementation(async () =>
    Response.json({
      ...page,
      customers: [{ ...buyer, name: display }],
      total: 1,
      summary,
      reference_date: "2026-11-18",
      timezone_name: "Asia/Shanghai",
    }),
  );
  try {
    render(<App />);
    const customer = await screen.findByText(display);
    expect(customer.querySelector("em")).toBeNull();
  } finally {
    if (original) fetcher.mockImplementation(original);
  }
});
