// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LeadPreview } from "./lead-preview";
import { leadSchema } from "./leads-models";

const fetcher = vi.fn<(request: Request) => Promise<Response>>();
beforeEach(() => {
  sessionStorage.setItem("trade-helper.session", "synthetic-lead-test");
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

const lead = leadSchema.parse({
  candidate_id: "lead-1234567890",
  company: "测试潜客",
  country: "",
  website: "",
  score: 20,
  confidence: "insufficient",
  email_status: "not_attempted",
  contact_research: { searched_at: "" },
  most_recent_demand_date: "",
  contacts: [],
  evidence: [],
  gaps: [],
  risk_flags: [],
});
const selection = { batch_id: "b".repeat(32), candidate_id: lead.candidate_id };

test("lead preview blocks repeats and requires a separate click after review", async () => {
  let duplicates = [{ id: 7, company: "已有客户", reasons: ["公司名称"] }];
  const writes: unknown[] = [];
  fetcher.mockImplementation(async (request) => {
    if (request.method === "POST") {
      writes.push(await request.json());
      return Response.json({ customer_id: 12 }, { status: 201 });
    }
    return Response.json({
      selection,
      revision: "a".repeat(64),
      fields: { company: lead.company },
      duplicates,
      warnings: ["候选置信度较低"],
      imported_customer_id: null,
    });
  });
  const user = userEvent.setup();
  const saved = vi.fn();
  const first = render(
    <LeadPreview batch={selection.batch_id} lead={lead} close={() => undefined} saved={saved} />,
  );
  const confirm = await screen.findByRole<HTMLButtonElement>("button", { name: "确认新增客户" });
  await screen.findByText(/已有客户/);
  expect(confirm.disabled).toBe(true);
  expect(screen.queryByRole("checkbox")).toBeNull();
  first.unmount();

  duplicates = [];
  render(
    <LeadPreview batch={selection.batch_id} lead={lead} close={() => undefined} saved={saved} />,
  );
  await user.click(await screen.findByRole("checkbox"));
  // Enter elsewhere in the dialog is not the confirmation action.
  await user.keyboard("{Enter}");
  expect(writes).toHaveLength(0);
  await user.click(screen.getByRole("button", { name: "确认新增客户" }));
  await waitFor(() => expect(saved).toHaveBeenCalledWith(12));
  expect(writes).toEqual([{ ...selection, revision: "a".repeat(64), reviewed: true }]);
});
