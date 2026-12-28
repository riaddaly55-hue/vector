import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { App } from "../App";
import { formatClockDate, formatClockTime } from "../components/home/clock";
import { layoutCapabilityGraph } from "../components/panels/graphLayout";
import { CoreSlot } from "../components/shell/CoreSlot";
import { I18nProvider } from "../i18n/I18n";
import { ORB_ART } from "../orb/art";
import { motion } from "../motion/controller";
import { toCoreState } from "../orb/states";
import { caps, mockFetch, status, TOKEN } from "./fixtures";

const routes = {
  "/api/v1/system/status": status,
  "/api/v1/capabilities": caps,
  "/api/v1/guardian/approvals": {
    items: [{ id: "ap1", actor: "agent:research", tool: "web_read", summary: "fetch arxiv", risk: "R0", reason: "", status: "pending", expires_at: 0 }],
  },
  "/api/v1/guardian/approvals/ap1": { status: "approved" },
};

/** Signs in and stays on the home screen, which is what the app shows first. */
function bootHome(overrides: Record<string, unknown> = {}) {
  sessionStorage.setItem("vector.token", TOKEN);
  const spy = mockFetch({ ...routes, ...overrides });
  render(<App />);
  return spy;
}

/** Signs in and opens the workspaces (the dashboard) from the home screen, as the owner does. */
function boot(overrides: Record<string, unknown> = {}) {
  const spy = bootHome(overrides);
  fireEvent.click(screen.getByRole("button", { name: "Open workspaces" }));
  return spy;
}

const home = () => screen.queryByRole("main", { name: "V.E.C.T.O.R. home" });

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
    // Changed (Phase C Day 2): the command bar takes local navigation commands ("open Research") in every
    // profile, so it is no longer disabled in the preview; it says that conversation is not available here.
    expect(screen.getByRole("textbox")).toBeEnabled();
    expect(screen.getByRole("textbox")).toHaveAccessibleDescription(/conversation is not available in this profile/);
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

  it("runs the held tool call after the owner approves it", async () => {
    const spy = boot({
      "/api/v1/tools/executions": { items: [{ id: "ex9", approval_id: "ap1" }, { id: "ex8", approval_id: "other" }] },
      "/api/v1/tools/executions/ex9/execute": { id: "ex9", status: "completed" },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect((await screen.findAllByText(/Approved and run/)).length).toBeGreaterThan(0);
    // the outcome stays visible after the used request leaves the list
    expect(await screen.findByTestId("tasks-last-run")).toHaveTextContent("fetch arxiv: Approved and run");
    const posts = spy.mock.calls.filter(([, init]) => init?.method === "POST").map(([url]) => String(url));
    expect(posts.some((u) => u.endsWith("/tools/executions/ex9/execute"))).toBe(true);
    expect(posts.some((u) => u.includes("ex8"))).toBe(false); // only the execution this approval belongs to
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

  it("edits the owner's personality and behaviour settings from Settings > General", async () => {
    const owner = {
      settings: { tone: "warm", detail: "balanced", language: "auto", explanation_depth: "standard", explain_before_acting: "one_line", initiative: "high", interaction_style: "partner", humour: "dry", talk: "short" },
      options: {
        tone: ["warm", "neutral", "formal", "energetic"], detail: ["brief", "balanced", "detailed"], language: ["auto", "en", "ar"],
        explanation_depth: ["minimal", "standard", "deep"], explain_before_acting: ["none", "one_line", "short_plan"],
        initiative: ["low", "medium", "high"], interaction_style: ["partner", "executor", "teacher"], humour: ["off", "dry", "more"], talk: ["minimal", "short", "full"],
      },
      updated_at: null,
    };
    const spy = boot({ "/api/v1/owner/settings": owner });
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const settings = await screen.findByRole("dialog", { name: "Settings & Customization" });
    fireEvent.click(within(settings).getByRole("button", { name: "General" }));
    const form = await within(settings).findByTestId("owner-settings");
    expect(within(form).getByText("Personality & behaviour")).toBeInTheDocument();
    expect(form.querySelectorAll("select")).toHaveLength(9);
    const tone = within(form).getByRole("combobox", { name: "Tone" });
    expect(tone).toHaveValue("warm");
    await act(async () => fireEvent.change(tone, { target: { value: "formal" } }));
    await waitFor(() => {
      const put = spy.mock.calls.find(([url, init]) => String(url).endsWith("/owner/settings") && init?.method === "PUT");
      expect(put).toBeTruthy();
      expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({ tone: "formal", initiative: "high" });
    });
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
    // a Guardian item waits for the owner's decision: the Orb is waiting for approval (the sheet's alert cell)
    expect(current).toHaveAttribute("data-state", "alert");
    // every state shows the same official art: states never change the Orb's picture or colour
    const arts = core.querySelectorAll(".vx-state-orb img");
    expect(arts).toHaveLength(6);
    for (const img of arts) expect(img).toHaveAttribute("src", ORB_ART.url);
  });

  it("applies and stores a warm accent and the core style from Settings > Appearance", async () => {
    boot();
    await screen.findByTestId("core-load");
    const orb = document.querySelector(".vx-orb-layer")?.outerHTML;
    expect(orb).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const settings = await screen.findByRole("dialog", { name: "Settings & Customization" });
    // the themes are the official gold and three warm variations of it; the retired cyan and violet are gone
    expect(within(settings).getAllByRole("radio", { name: /^(Gold|Amber|Ember|Platinum)$/ })).toHaveLength(4);
    expect(within(settings).queryByRole("radio", { name: /Cyan|Violet/ })).toBeNull();
    expect(within(settings).getByRole("radio", { name: "Gold" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(within(settings).getByRole("radio", { name: "Ember" }));
    expect(document.documentElement.style.getPropertyValue("--vx-accent")).toBe("#ef792f");
    expect(localStorage.getItem("vector.accent")).toBe("#ef792f");
    expect(within(settings).getByRole("radio", { name: "Ember" })).toHaveAttribute("aria-checked", "true");
    // the accent restyles the interface only: the Orb and its Settings preview stay the official art
    expect(document.querySelector(".vx-orb-layer")?.outerHTML).toBe(orb);
    expect(settings.querySelector(".vx-big-orb img")).toHaveAttribute("src", ORB_ART.url);
    fireEvent.click(within(settings).getByRole("radio", { name: "Gold" }));
    expect(document.documentElement.style.getPropertyValue("--vx-accent")).toBe("");
    expect(localStorage.getItem("vector.accent")).toBe("#dca43c");
    fireEvent.click(within(settings).getByRole("radio", { name: "Low quality" }));
    expect(localStorage.getItem("vector.coreTier")).toBe("low");
    expect(within(settings).getByRole("radio", { name: "Low quality" })).toHaveAttribute("aria-checked", "true");
  });

  it("drops a stored retired accent (the old cyan default) and starts in the official gold", async () => {
    localStorage.setItem("vector.accent", "#63e8f3");
    boot();
    await screen.findByTestId("core-load");
    expect(localStorage.getItem("vector.accent")).toBeNull();
    expect(document.documentElement.style.getPropertyValue("--vx-accent")).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    const settings = await screen.findByRole("dialog", { name: "Settings & Customization" });
    expect(within(settings).getByRole("radio", { name: "Gold" })).toHaveAttribute("aria-checked", "true");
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

describe("Home screen", () => {
  afterEach(() => vi.useRealTimers());

  it("opens on the Orb, the clock and the date alone, with nothing of the dashboard", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 10, 21, 47, 36));
    const spy = bootHome();
    const main = home();
    expect(main).toHaveAttribute("data-view", "home");
    const clock = within(main!).getByTestId("home-clock");
    expect(clock.querySelector(".vx-home-time")).toHaveTextContent("21:47:36");
    expect(clock.querySelector(".vx-home-date")).toHaveTextContent("Thu, Dec 10, 2026");
    // jsdom has no WebGL: the official art is shown as an image, never another orb
    const orb = document.querySelector(".vx-orb-layer");
    expect(orb).toHaveAttribute("data-orb-renderer", "img");
    expect(orb!.querySelectorAll("img, canvas")).toHaveLength(1);
    expect(orb!.querySelector("img")).toHaveAttribute("src", ORB_ART.url);
    // no dashboard: no panels, command bar, notifications, status or Energy Core slot
    expect(screen.queryByTestId("core-load")).toBeNull();
    expect(screen.queryByTestId("status")).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("img", { name: /^Core state/ })).toBeNull();
    expect(document.querySelector(".vx-backdrop, .vx-top, .vx-rail, .vx-dock")).toBeNull();
    // the Orb is the only control, and the idle screen asks one thing: whether VECTOR can listen here
    expect(screen.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual(["Open workspaces"]);
    expect(spy.mock.calls.map(([url]) => String(url))).toEqual(["/api/v1/voice/status"]);
  });

  it("opens the workspaces with Ctrl+K or the Orb, and Esc returns home", async () => {
    bootHome();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(await screen.findByTestId("core-load")).toHaveTextContent("84%");
    expect(home()).toBeNull();
    expect(document.querySelectorAll(".vx-top, .vx-rail, .vx-dock")).toHaveLength(3);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(home()).toBeInTheDocument();
    expect(screen.queryByTestId("core-load")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open workspaces" }));
    expect(await screen.findByTestId("core-load")).toBeInTheDocument();
  });

  it("reports the wake and the return home to the motion controller, with their source", async () => {
    motion.reset();
    bootHome();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    await screen.findByTestId("core-load");
    expect(motion.snapshot().view).toBe("workspaces");
    expect(motion.log.filter((l) => l.e.type === "wake").map((l) => l.e)).toEqual([{ type: "wake", source: "keyboard" }]);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(motion.snapshot()).toMatchObject({ view: "home", stage: 0 });
    expect(motion.log.some((l) => l.e.type === "home")).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Open workspaces" }));
    await screen.findByTestId("core-load");
    expect(motion.log.filter((l) => l.e.type === "wake").map((l) => l.e)).toEqual([
      { type: "wake", source: "keyboard" },
      { type: "wake", source: "pointer" },
    ]);
    // no wake ever came from a microphone, and none was asked for
    expect(motion.snapshot().micIndicator).toBe(false);
  });

  it("closes an open screen on Esc before returning home", async () => {
    boot();
    await screen.findByTestId("core-load");
    fireEvent.click(screen.getByRole("button", { name: "Core States" }));
    await screen.findByRole("dialog", { name: "Core States" });
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Core States" })).toBeNull());
    expect(screen.getByTestId("core-load")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(home()).toBeInTheDocument();
  });

  it("formats the clock with Latin digits in English and Arabic", () => {
    const d = new Date(2026, 11, 10, 21, 47, 36);
    expect(formatClockTime(d)).toBe("21:47:36");
    expect(formatClockTime(new Date(2026, 0, 2, 0, 5, 9))).toBe("00:05:09");
    expect(formatClockDate(d, "en")).toBe("Thu, Dec 10, 2026");
    const ar = formatClockDate(d, "ar");
    expect(ar).toMatch(/\b10\b/);
    expect(ar).toMatch(/2026/);
    expect(ar).toMatch(/[\u0600-\u06FF]/); // Arabic words
    expect(ar).not.toMatch(/[\u0660-\u0669\u06F0-\u06F9]/); // but no Arabic-Indic digits
  });
});

describe("Core slot", () => {
  it("maps unknown states to idle, exposes the state accessibly and opens Core States", () => {
    expect(toCoreState("thinking")).toBe("thinking");
    expect(toCoreState("hacked")).toBe("idle");
    const open = vi.fn();
    render(<I18nProvider initial="en"><CoreSlot state="alert" onOpen={open} /></I18nProvider>);
    const core = screen.getByRole("img", { name: "Core state: alert" });
    expect(core).toHaveAttribute("data-state", "alert");
    // the slot draws nothing itself: the one Orb is the app-level layer
    expect(core.querySelector("canvas, img, svg")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Core States" }));
    expect(open).toHaveBeenCalledOnce();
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
