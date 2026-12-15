/**
 * Research workspace: starts runs in the background, shows each pending network action (tool and
 * arguments) before the owner decides, polls a running run, and never runs a tool itself. API mocked.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import { parseCommand } from "../components/shell/command";
import { I18nProvider } from "../i18n/I18n";
import { researchAr, researchEn } from "../i18n/researchMessages";
import type { ResearchView, RunView } from "../research/api";

const api = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  run: vi.fn(),
  create: vi.fn(),
  cont: vi.fn(),
  decide: vi.fn(),
  execution: vi.fn(),
}));
vi.mock("../research/api", async (orig) => ({ ...(await orig<typeof import("../research/api")>()), researchApi: api }));

import ResearchWorkspace from "../research/ResearchWorkspace";

const runRow = (status: string, seq = 1) => ({
  id: `run_${seq}`, research_id: "res_1", seq, status, mode: "rules", summary: { job_id: "job_1" },
  error: null, created_at: "", finished_at: null,
});
const runView = (status: string, markdown = ""): RunView => ({
  run: runRow(status), stages: [{ stage: "understand", status: "completed" }], evidence: [], claims: [],
  contradictions: [], hypotheses: [], report: markdown ? { markdown } : null,
});
const view = (status: string, pending: string[] = []): ResearchView => ({
  research: { id: "res_1", question: "Graphene anodes?", status: "active", privacy: "personal", updated_at: "" },
  runs: [runRow(status)], sources: [],
  pending_approvals: pending.map((e) => ({ execution_id: e, approval_id: `apr_${e}` })),
});

const ui = () =>
  render(
    <I18nProvider initial="en">
      <ResearchWorkspace onClose={() => undefined} pollMs={20} />
    </I18nProvider>,
  );

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.list.mockResolvedValue({ items: [], enabled: true });
});

describe("research workspace", () => {
  it("starts a run in the background and polls it until it finishes", async () => {
    api.create.mockResolvedValue(runView("running"));
    api.get.mockResolvedValue(view("running"));
    let polls = 0;
    api.run.mockImplementation(async () => (++polls < 4 ? runView("running") : runView("completed", "# Report\nfindings")));
    ui();
    fireEvent.change(screen.getByTestId("research-question"), { target: { value: "Graphene anodes?" } });
    fireEvent.click(screen.getByTestId("research-start"));
    await waitFor(() => expect(api.create).toHaveBeenCalledWith("Graphene anodes?"));
    expect(await screen.findByTestId("research-running")).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId("research-report").textContent).toContain("findings"));
    expect(screen.queryByTestId("research-running")).toBeNull();
  });

  it("shows what each pending network action would do and sends only the owner's decision", async () => {
    api.list.mockResolvedValue({
      items: [{ id: "res_1", question: "Graphene anodes?", status: "active", privacy: "personal", updated_at: "" }],
      enabled: true,
    });
    api.get.mockResolvedValue(view("awaiting_approval", ["ex_1", "ex_2"]));
    api.run.mockResolvedValue(runView("awaiting_approval"));
    api.execution.mockImplementation(async (e: string) => ({
      id: e, tool_id: "web.search", status: "awaiting_approval", arguments: { query: `q-${e}` },
    }));
    api.decide.mockResolvedValue({});
    ui();
    fireEvent.click(await screen.findByText("Graphene anodes?", { selector: "button" }));
    const items = await screen.findAllByTestId("research-approval");
    expect(items).toHaveLength(2);
    expect(items[0]!.textContent).toContain("web.search");
    expect(items[0]!.textContent).toContain("q-ex_1");
    expect(api.decide).not.toHaveBeenCalled(); // nothing is approved by showing it
    fireEvent.click(screen.getAllByText("Deny")[1]!);
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("res_1", [], ["ex_2"]));
  });

  it("opens by its own names and has Arabic strings for every key", () => {
    expect(parseCommand("open research lab")).toEqual({ kind: "researchLab" });
    expect(parseCommand("افتح مختبر البحث")).toEqual({ kind: "researchLab" });
    expect(parseCommand("open research")).toMatchObject({ kind: "open", screen: "research" });
    expect(Object.keys(researchAr).sort()).toEqual(Object.keys(researchEn).sort());
  });
});
