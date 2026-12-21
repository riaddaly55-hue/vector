import { act, fireEvent, render, screen } from "@testing-library/react";
import { chatCoreState, OUTCOME_HOLD_MS, recentState } from "../chat/energy";
import type { PlanView } from "../chat/plan";
import { ChatStore, type ChatState, type RecentRequest, type SocketLike } from "../chat/store";
import { MissionTheater, THEATER_HOLD_MS, theaterView } from "../components/shell/MissionTheater";
import { I18nProvider } from "../i18n/I18n";
import { MotionController } from "../motion/controller";
import { IDLE_ACTIVITY, stateActivity } from "../orb/motion";
import type { CoreState } from "../orb/states";
import { toCoreState } from "../orb/states";

const base: ChatState = {
  connection: "open", conversations: [], projects: [], activeId: null, draftProjectId: null,
  messages: {}, tasks: {}, live: [], alert: null, loadError: null,
};
type Live = ChatState["live"][number];
const live = (extra: Partial<Live> = {}): Live => ({
  requestId: "r1", conversationId: null, content: "Size a 2 m steel beam", phase: "executing", phases: ["received", "executing"], text: "", ...extra,
});
const plan = (extra: Partial<PlanView> = {}): PlanView => ({
  status: "running", plannedBy: "gemini/gemini-3.5-flash-lite", checks: [],
  steps: [
    { id: "s1", toolId: "engineering.beam", purpose: "deflection", role: "compute", state: "completed", agent: "scientific" },
    { id: "s2", toolId: "science.units", purpose: "convert", role: "compute", state: "pending" },
  ],
  ...extra,
});
const recent = (extra: Partial<RecentRequest> = {}): RecentRequest => ({
  requestId: "r1", content: "Size a 2 m steel beam", outcome: "completed", verified: true, at: 1000, phases: ["received", "completed"], ...extra,
});

describe("Orb mission states from real chat events", () => {
  it("maps a plan's live progress: drafting -> planning, a running step -> executing, checks -> verifying", () => {
    expect(chatCoreState({ ...base, live: [live({ phase: "reasoning", plan: { status: "drafting", steps: [], checks: [] } })] })).toBe("planning");
    const running = plan({ steps: [{ id: "s1", toolId: "engineering.beam", purpose: "", role: "compute", state: "run" }] });
    expect(chatCoreState({ ...base, live: [live({ plan: running })] })).toBe("executing");
    expect(chatCoreState({ ...base, live: [live({ phase: "verifying", plan: plan() })] })).toBe("verifying");
  });

  it("a step waiting for approval outranks everything running, live and after the request ends", () => {
    const waiting = plan({ status: "awaiting_approval" });
    expect(chatCoreState({ ...base, live: [live({ phase: "generating" }), live({ requestId: "r2", plan: waiting })] })).toBe("awaiting_approval");
    const r = recent({ plan: waiting, verified: null });
    expect(chatCoreState({ ...base, recent: r }, r.at + 60_000)).toBe("awaiting_approval");
  });

  it("shows success only for a checked result, briefly, then returns to idle", () => {
    const r = recent({ plan: plan({ status: "done", verified: true }) });
    expect(chatCoreState({ ...base, recent: r }, r.at + 100)).toBe("success");
    expect(chatCoreState({ ...base, recent: r }, r.at + OUTCOME_HOLD_MS)).toBeNull();
    // a plain model answer is never "verified": its integrity checks are not a check of correctness
    expect(recentState(recent({ verified: null }), 1100)).toBeNull();
  });

  it("a failed mission shows failure; a failed plain chat request stays an alert", () => {
    expect(recentState(recent({ outcome: "failed", verified: null, engine: "simulation" }), 1100)).toBe("failure");
    expect(recentState(recent({ outcome: "completed", verified: false, plan: plan({ status: "done" }) }), 1100)).toBe("failure");
    expect(recentState(recent({ outcome: "failed", verified: null }), 1100)).toBeNull();
    expect(chatCoreState({ ...base, alert: { cause: "timeout" }, recent: recent({ outcome: "failed", verified: null }) }, 1100)).toBe("alert");
  });

  it("every new state has its own subtle motion and the backend may name it", () => {
    const states: CoreState[] = ["planning", "verifying", "awaiting_approval", "success", "failure"];
    for (const s of states) {
      expect(stateActivity(s)).not.toEqual(IDLE_ACTIVITY);
      expect(toCoreState(s)).toBe(s);
      const a = stateActivity(s);
      // subtle: within the range the existing states already use (I-7: intensity and timing only)
      expect(a.flow).toBeGreaterThanOrEqual(0.4);
      expect(a.flow).toBeLessThanOrEqual(1.6);
      expect(Math.abs(a.gain)).toBeLessThanOrEqual(0.1);
    }
  });

  it("the motion controller marks success with a burst and approval with a pulse", () => {
    const m = new MotionController();
    m.emit({ type: "activity", state: "success" });
    expect(m.state).toBe("success");
    m.emit({ type: "activity", state: "awaiting_approval" });
    expect(m.state).toBe("awaiting_approval");
  });
});

// ---- the store records the finished request -------------------------------------------

class Sock implements SocketLike {
  static last: Sock | null = null;
  readyState = 0;
  onopen: ((ev: unknown) => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onclose: ((ev: { code?: number }) => void) | null = null;
  onerror: ((ev: unknown) => void) | null = null;
  constructor() {
    Sock.last = this;
  }
  send() {}
  close() {}
  open() {
    this.readyState = 1;
    this.onopen?.({});
    this.push({ type: "ready" });
  }
  push(ev: Record<string, unknown>) {
    this.onmessage?.({ data: JSON.stringify(ev) });
  }
}

describe("ChatStore.recent", () => {
  let clock = 5000;
  const makeStore = () =>
    new ChatStore({ socketFactory: () => new Sock(), url: "ws://t", schedule: (cb) => cb(), newRequestId: () => "req-theater01", now: () => clock });

  it("keeps a finished plan's steps and verdict after the live copy goes, and notes a resumed plan", () => {
    sessionStorage.setItem("vector.token", "t".repeat(40));
    const store = makeStore();
    store.setEnabled(true);
    act(() => Sock.last!.open());
    expect(store.send("Size a 2 m steel beam")).toEqual({ ok: true, requestId: "req-theater01" });
    const ref = { request_id: "req-theater01", conversation_id: null };
    const sock = Sock.last!;
    sock.push({ type: "plan.drafting", ...ref });
    expect(chatCoreState(store.getState(), clock)).toBe("planning");
    sock.push({ type: "plan.proposed", run_id: "run1", planned_by: { provider: "gemini", model: "gemini-3.5-flash-lite" }, plan: { summary: "beam", steps: [{ id: "s1", tool_id: "engineering.beam", role: "compute" }] }, ...ref });
    sock.push({ type: "plan.step", id: "s1", state: "run", ...ref });
    sock.push({ type: "plan.step", id: "s1", state: "awaiting_approval", ...ref });
    expect(chatCoreState(store.getState(), clock)).toBe("awaiting_approval");
    clock = 6000;
    sock.push({ type: "chat.complete", ...ref });
    const r = store.getState().recent!;
    expect(r.at).toBe(6000);
    expect(r.plan?.status).toBe("awaiting_approval");
    expect(chatCoreState(store.getState(), 7000)).toBe("awaiting_approval");
    store.noteResumed("run1");
    expect(store.getState().recent?.plan?.status).toBe("running");
    store.dispose();
  });
});

// ---- the theater under the Orb ---------------------------------------------------------

describe("Mission theater", () => {
  it("shows nothing for plain chat, the running plan's steps live, and the last mission for a while", () => {
    expect(theaterView({ ...base, live: [live({ phase: "generating" })] }, 0)).toBeNull();
    const v = theaterView({ ...base, live: [live({ plan: plan() })] }, 0)!;
    expect(v.running).toBe(true);
    expect(v.plan?.steps.map((s) => s.toolId)).toEqual(["engineering.beam", "science.units"]);
    const r = recent({ engine: "simulation" });
    expect(theaterView({ ...base, recent: r }, r.at + 100)?.running).toBe(false);
    expect(theaterView({ ...base, recent: r }, r.at + THEATER_HOLD_MS)).toBeNull();
  });

  it("renders the steps, agents, states and checks, and opens the conversation on click", () => {
    let state: ChatState = {
      ...base,
      live: [live({ plan: plan({ status: "done", verified: true, plannedByFallback: true, checks: [{ step: "s1", path: "max_deflection_mm", op: "<", passed: true, detail: "" }] }) })],
    };
    const fake = { subscribe: () => () => {}, getState: () => state } as unknown as ChatStore;
    const onOpen = vi.fn();
    render(<I18nProvider><MissionTheater chat={fake} onOpen={onOpen} /></I18nProvider>);
    const theater = screen.getByTestId("mission-theater");
    expect(theater).toHaveAttribute("data-status", "done");
    expect(screen.getAllByTestId("theater-step").map((li) => li.getAttribute("data-state"))).toEqual(["completed", "pending"]);
    expect(theater).toHaveTextContent("Scientific agent");
    expect(screen.getByTestId("theater-status")).toHaveTextContent("checks passed (verified)");
    expect(screen.getByTestId("theater-checks")).toHaveTextContent("1/1");
    expect(theater).toHaveTextContent("gemini/gemini-3.5-flash-lite · fallback (first-choice model busy or out of quota)");
    fireEvent.click(screen.getByRole("button", { name: /Open the conversation/ }));
    expect(onOpen).toHaveBeenCalled();
    state = base;
  });

  it("an engine fast path shows the Core's real lifecycle and the engine's verdict", () => {
    const state: ChatState = { ...base, recent: recent({ engine: "simulation", phases: ["received", "understanding", "executing", "verifying", "completed"], at: Date.now() }) };
    const fake = { subscribe: () => () => {}, getState: () => state } as unknown as ChatStore;
    render(<I18nProvider><MissionTheater chat={fake} onOpen={() => {}} /></I18nProvider>);
    expect(screen.getAllByTestId("theater-phase")).toHaveLength(5);
    expect(screen.getByTestId("theater-status")).toHaveTextContent("verified by the engine's checks");
    expect(screen.getByTestId("mission-theater")).toHaveTextContent("simulation");
  });
});

describe("Mission theater causes", () => {
  it("names why an engine request stopped, from the backend's cause", () => {
    for (const [cause, text, status] of [
      ["failed", "The engine run failed", "failed"],
      ["awaiting_approval", "Waiting for your approval", "awaiting_approval"],
      ["refused", "Refused by Guardian", "failed"],
    ] as const) {
      const state: ChatState = { ...base, recent: recent({ engine: "home", outcome: "blocked", verified: null, cause, at: Date.now() }) };
      const fake = { subscribe: () => () => {}, getState: () => state } as unknown as ChatStore;
      const { unmount } = render(<I18nProvider><MissionTheater chat={fake} onOpen={() => {}} /></I18nProvider>);
      expect(screen.getByTestId("theater-status")).toHaveTextContent(text);
      expect(screen.getByTestId("mission-theater")).toHaveAttribute("data-status", status);
      unmount();
    }
    // an engine that failed is a failed mission on the Orb; one waiting for approval is waiting, never an alert
    expect(recentState(recent({ engine: "cad", outcome: "blocked", verified: null, cause: "failed" }), 1100)).toBe("failure");
    expect(recentState(recent({ engine: "home", outcome: "blocked", verified: null, cause: "awaiting_approval" }), 1100)).toBe("awaiting_approval");
  });
});
