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
    // the bell opens Proactive Intelligence, whose audit card reports the chain state
    fireEvent.click(screen.getByRole("button", { name: /^Notifications/ }));
    const proactive = await screen.findByRole("dialog", { name: "Proactive Intelligence" });
    expect(within(proactive).getByText(/TAMPERED/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Core state: alert" })).toBeInTheDocument();
    // Review hands over to the Guardian drawer
    fireEvent.click(within(proactive).getByRole("button", { name: "Review" }));
    const drawer = await screen.findByRole("dialog", { name: "Guardian" });
    expect(within(drawer).getByText(/TAMPERED/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Proactive Intelligence" })).toBeNull();
  });

  it("switches to Arabic with RTL layout from Settings > General", async () => {
    boot();
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const settings = await screen.findByRole("dialog", { name: "Settings & Customization" });
    fireEvent.click(within(settings).getByRole("button", { name: "General" }));
    await act(async () => fireEvent.click(within(settings).getByRole("radio", { name: "العربية" })));
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ar");
    expect(screen.getByText("المهام")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "الإعدادات والتخصيص" })).toBeInTheDocument();
  });
});

describe("Design-sheet screens", () => {
  afterEach(() => {
    localStorage.clear();
    document.documentElement.removeAttribute("style");
  });

  const entry: [RegExp | string, string][] = [
    [/^Research$/, "Research & Knowledge Graph"],
    [/^Agents$/, "Agent Ecosystem"],
    [/^Tools$/, "Computer & Device Control"],
    [/^Projects$/, "Task Planner"],
    [/^Memory$/, "Memory Architecture"],
    [/^Intelligence$/, "Multi-Model Intelligence"],
    ["3D explanations", "3D Interactive Explanation"],
    [/^Notifications/, "Proactive Intelligence"],
    ["Settings", "Settings & Customization"],
    ["Agent Ecosystem", "Agent Ecosystem"],
    ["System & Performance", "System & Performance"],
    ["Multi-Model Intelligence", "Multi-Model Intelligence"],
    ["Core States", "Core States"],
  ];

  it.each(entry)("opens the right screen from %s and closes with Esc", async (name, title) => {
    boot();
    await screen.findByTestId("core-load");
    const buttons = screen.getAllByRole("button", { name });
    fireEvent.click(buttons[0]!);
    expect(await screen.findByRole("dialog", { name: title })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: title })).toBeNull());
  });

  it("reaches perception and platforms through other screens", async () => {
    boot();
    await screen.findByTestId("core-load");
    fireEvent.click(screen.getAllByRole("button", { name: "Agent Ecosystem" })[0]!);
    const agents = await screen.findByRole("dialog", { name: "Agent Ecosystem" });
    fireEvent.click(within(agents).getByRole("button", { name: /Vision/ }));
    expect(await screen.findByRole("dialog", { name: "Multimodal Perception" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const settings = await screen.findByRole("dialog", { name: "Settings & Customization" });
    fireEvent.click(within(settings).getByRole("button", { name: "Integrations" }));
    expect(await screen.findByRole("dialog", { name: "Cross-Platform Ecosystem" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("shows real registry maturity, never illustrative model names", async () => {
    const router = ["router.registry", "router.routing", "router.providers"].map((id) => ({ id, name: id, phase: 4, maturity: "M1", notes: "" }));
    boot({ "/api/v1/capabilities": { ...caps, items: [...caps.items, ...router] } });
    await screen.findByTestId("core-load");
    fireEvent.click(screen.getAllByRole("button", { name: /^Intelligence$/ })[0]!);
    const models = await screen.findByRole("dialog", { name: "Multi-Model Intelligence" });
    await waitFor(() => expect(within(models).getAllByText("Planned")).toHaveLength(3));
    // runtime.hybrid is absent from this registry: unknown, not "planned"
    expect(within(models).getByText("—")).toBeInTheDocument();
    expect(within(models).queryByText(/GPT|Claude|Gemini|Llama/)).toBeNull();
    // Auto routing is not implemented: shown off and disabled
    expect(within(models).getByRole("switch")).toBeDisabled();
    expect(within(models).getByRole("switch")).toHaveAttribute("aria-checked", "false");
    // planned sections are marked, real links are enabled
    expect(within(models).getByRole("button", { name: "Routing" })).toBeDisabled();
    expect(within(models).getByRole("button", { name: "Settings" })).toBeEnabled();
  });

  it("lists Guardian items in the planner and the live state in Core States", async () => {
    boot();
    await screen.findByText("fetch arxiv");
    fireEvent.click(screen.getAllByRole("button", { name: /^Projects$/ })[0]!);
    const planner = await screen.findByRole("dialog", { name: "Task Planner" });
    expect(within(planner).getByText("fetch arxiv")).toBeInTheDocument();
    expect(within(planner).getByRole("img", { name: "Waiting for your decision" })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Core States" }));
    const core = await screen.findByRole("dialog", { name: "Core States" });
    const current = core.querySelector("[aria-current]");
    expect(current).toHaveAttribute("data-state", "idle");
    // jsdom has no WebGL: CSS orbs stand in for the rendered frames
    await waitFor(() => expect(core.querySelectorAll(".vx-state-fallback")).toHaveLength(6));
  });

  it("applies and stores the accent and core style from Settings > Appearance", async () => {
    boot();
    await screen.findByTestId("core-load");
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const settings = await screen.findByRole("dialog", { name: "Settings & Customization" });
    fireEvent.click(within(settings).getByRole("radio", { name: "Violet" }));
    expect(document.documentElement.style.getPropertyValue("--vx-accent")).toBe("#a27bff");
    expect(localStorage.getItem("vector.accent")).toBe("#a27bff");
    expect(within(settings).getByRole("radio", { name: "Violet" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(within(settings).getByRole("radio", { name: "Cyan" }));
    expect(document.documentElement.style.getPropertyValue("--vx-accent")).toBe("");
    fireEvent.click(within(settings).getByRole("radio", { name: "Low quality" }));
    expect(localStorage.getItem("vector.coreTier")).toBe("low");
    expect(within(settings).getByRole("radio", { name: "Low quality" })).toHaveAttribute("aria-checked", "true");
  });

  it("verifies the audit chain from Proactive through the API", async () => {
    const spy = boot({ "/api/v1/guardian/audit/verify": { ok: true, records: 9 } });
    await screen.findByTestId("core-load");
    fireEvent.click(screen.getByRole("button", { name: /^Notifications/ }));
    const proactive = await screen.findByRole("dialog", { name: "Proactive Intelligence" });
    fireEvent.click(within(proactive).getByRole("button", { name: "Verify" }));
    await waitFor(() => expect(within(proactive).getByText(/^9 records in the audit chain: Intact$/)).toBeInTheDocument());
    expect(spy.mock.calls.some(([url]) => String(url).endsWith("/guardian/audit/verify"))).toBe(true);
    expect(within(proactive).getByRole("button", { name: "Verified" })).toBeInTheDocument();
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
