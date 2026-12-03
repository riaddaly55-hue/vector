import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { App } from "../App";
import { EnergyCore, toCoreState } from "../components/core/EnergyCore";
import { layoutCapabilityGraph } from "../components/panels/graphLayout";
import { I18nProvider } from "../i18n/I18n";
import { caps, mockFetch, status, TOKEN } from "./fixtures";

const routes = {
  "/api/v1/system/status": status,
  "/api/v1/capabilities": caps,
  "/api/v1/guardian/approvals": {
    items: [{ id: "ap1", actor: "agent:research", tool: "web_read", summary: "fetch arxiv", risk: "R0", reason: "", status: "pending", expires_at: 0 }],
  },
  "/api/v1/guardian/approvals/ap1": { status: "approved" },
};

function boot(overrides: Record<string, unknown> = {}) {
  sessionStorage.setItem("vector.token", TOKEN);
  const spy = mockFetch({ ...routes, ...overrides });
  render(<App />);
  return spy;
}

describe("App", () => {
  it("shows the connect screen without a token", () => {
    render(<App />);
    expect(screen.getByText("Connect to V.E.C.T.O.R.")).toBeInTheDocument();
  });

  it("renders live backend metrics in the dashboard", async () => {
    boot();
    expect(await screen.findByTestId("core-load")).toHaveTextContent("84%");
    expect(screen.getByTestId("metric-system.cpu")).toHaveTextContent("34%");
    expect(screen.getByTestId("metric-system.mem")).toHaveTextContent("57%");
    // GPU has no source: shown as unavailable, never invented.
    expect(screen.getByTestId("metric-system.gpu")).toHaveTextContent("—");
    expect(screen.getByTestId("status")).toHaveTextContent("Operational");
    expect(screen.getByText("EDGE-LITE")).toBeInTheDocument();
    const bars = screen.getByTestId("activity-panel").querySelectorAll(".vx-activity-bar[data-empty=false]");
    expect(bars).toHaveLength(3);
  });

  it("shows real module maturity and marks unbuilt controls", async () => {
    boot();
    const modules = await screen.findByTestId("modules-panel");
    await waitFor(() => expect(within(modules).getByRole("button", { name: /Memory/ })).toHaveTextContent("Built"));
    expect(within(modules).getByRole("button", { name: /Reasoning/ })).toHaveTextContent("Planned");
    expect(screen.getByRole("textbox")).toBeDisabled();
    expect(screen.getByRole("button", { name: /Voice input/ })).toBeDisabled();
    for (const b of screen.getAllByRole("button", { name: "Research" })) expect(b).toBeDisabled();
  });

  it("opens the system details and capability list from panel menus", async () => {
    boot();
    await screen.findByTestId("core-load");
    fireEvent.click(screen.getByRole("button", { name: "System details" }));
    const dialog = await screen.findByRole("dialog", { name: "System details" });
    expect(within(dialog).getByText(/edge-lite · v0.1.0.dev1/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Intel Celeron N4020/)).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(screen.getByRole("button", { name: "All capabilities" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "All capabilities" }));
    const list = await screen.findByRole("dialog", { name: "All capabilities" });
    expect(within(list).getAllByText(/M3 · Built/).length).toBeGreaterThan(0);
    expect(within(list).getAllByText(/M1 · Planned/).length).toBeGreaterThan(0);
    expect(within(list).getByText(/M2 · In progress/)).toBeInTheDocument();
  });

  it("lists Guardian approvals as tasks and approves through the API", async () => {
    const spy = boot();
    expect(await screen.findByText("fetch arxiv")).toBeInTheDocument();
    expect(spy.mock.calls.some(([url]) => String(url).endsWith("/guardian/approvals?include=approved"))).toBe(true);
    // the bell carries the pending count in its label (the reference shows no visual badge)
    expect(screen.getByRole("button", { name: "Notifications (1)" })).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(spy.mock.calls.some(([url, init]) => String(url).endsWith("/guardian/approvals/ap1") && init?.method === "POST")).toBe(true),
    );
  });

  it("shows an empty Tasks state with the real Guardian audit status", async () => {
    boot({ "/api/v1/guardian/approvals": { items: [] } });
    const empty = await screen.findByTestId("tasks-empty");
    expect(empty).toHaveTextContent("All clear");
    expect(empty).toHaveTextContent("No pending approvals");
    await waitFor(() => expect(empty).toHaveTextContent(`Audit chain: Intact`));
    expect(empty).toHaveTextContent(`${status.guardian.audit_records} records`);
    // No invented task rows.
    expect(screen.getByTestId("tasks-panel").querySelectorAll(".vx-task")).toHaveLength(0);
  });

  it("hides approval actions in read-only preview mode", async () => {
    boot({ "/api/v1/system/status": { ...status, admin_actions_enabled: false } });
    expect(await screen.findByText(/Read-only preview/)).toBeInTheDocument();
    expect(screen.getByText("fetch arxiv")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });

  it("shows approved-but-unused requests as completed tasks without decision buttons", async () => {
    boot({
      "/api/v1/guardian/approvals": {
        items: [{ id: "ap2", actor: "agent:research", tool: "web_read", summary: "Analyze data", risk: "R1", reason: "", status: "approved", expires_at: 0 }],
      },
    });
    const row = (await screen.findByText("Analyze data")).closest(".vx-task");
    expect(row).toHaveAttribute("data-done", "true");
    expect(row?.querySelector(".vx-check")).toHaveAttribute("data-on", "true");
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.getByRole("button", { name: "Notifications (0)" })).toBeInTheDocument();
  });

  it("flags a tampered audit chain", async () => {
    boot({ "/api/v1/system/status": { ...status, guardian: { ...status.guardian, audit_ok: false } } });
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent("Degraded"));
    fireEvent.click(screen.getByRole("button", { name: /^Notifications/ }));
    expect(await screen.findByText(/TAMPERED/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Core state: alert" })).toBeInTheDocument();
  });

  it("switches to Arabic with RTL layout from settings", async () => {
    boot();
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    await act(async () => fireEvent.click(screen.getByRole("menuitem", { name: "العربية" })));
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ar");
    expect(screen.getByText("المهام")).toBeInTheDocument();
  });
});

describe("EnergyCore", () => {
  it("maps unknown states to idle and exposes state accessibly", () => {
    expect(toCoreState("thinking")).toBe("thinking");
    expect(toCoreState("hacked")).toBe("idle");
    render(<I18nProvider initial="en"><EnergyCore state="alert" /></I18nProvider>);
    const core = screen.getByRole("img", { name: "Core state: alert" });
    expect(core).toHaveAttribute("data-state", "alert");
    // jsdom has no WebGL: the CSS fallback must render instead of crashing.
    expect(core).toHaveAttribute("data-renderer", "fallback");
  });
});

describe("capability graph layout", () => {
  it("is deterministic and normalised", () => {
    const a = layoutCapabilityGraph(caps.items);
    const b = layoutCapabilityGraph(caps.items);
    expect(a.nodes.map((n) => n.id)).toEqual(["core.reasoning", "memory.short_long", "knowledge_graph.explorer"]);
    expect(a.edges).toHaveLength(2);
    expect(a.nodes).toEqual(b.nodes);
    for (const n of a.nodes) {
      expect(n.x).toBeGreaterThanOrEqual(0);
      expect(n.x).toBeLessThanOrEqual(1);
    }
  });
});
