import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { App } from "../App";
import { chatCoreState } from "../chat/energy";
import { ChatStore, type ChatState, type SocketLike } from "../chat/store";
import type { ServerEvent, StoredMessage, TaskRecord, VerificationResult } from "../chat/types";
import { caps, status, TOKEN } from "./fixtures";
import { FakeWebSocket } from "./setup";
import { PlanCard } from "../components/chat/PlanCard";
import { Egress } from "../components/chat/ConversationDrawer";
import { I18nProvider } from "../i18n/I18n";
import { planFromStored, reducePlan, type PlanView } from "../chat/plan";

// ---- a scriptable WebSocket and an in-memory REST backend -----------------------------

class Sock implements SocketLike {
  static all: Sock[] = [];
  readyState = 0;
  sent: Record<string, unknown>[] = [];
  closed = false;
  onopen: ((ev: unknown) => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onclose: ((ev: { code?: number }) => void) | null = null;
  onerror: ((ev: unknown) => void) | null = null;
  constructor(
    public url: string,
    public protocols: string[],
  ) {
    Sock.all.push(this);
  }
  send(data: string) {
    this.sent.push(JSON.parse(data) as Record<string, unknown>);
  }
  close() {
    this.closed = true;
  }
  ready() {
    this.readyState = 1;
    this.push({ type: "ready", max_concurrent: 4 });
  }
  push(ev: ServerEvent) {
    this.onmessage?.({ data: JSON.stringify(ev) });
  }
  drop() {
    this.readyState = 3;
    this.onclose?.({ code: 1006 });
  }
  frames(type: string) {
    return this.sent.filter((f) => f.type === type);
  }
}
const last = () => Sock.all[Sock.all.length - 1]!;

interface Db {
  conversations: { id: string; project_id: string | null; title: string; status: string; created_at: string; updated_at: string; message_count: number }[];
  messages: Record<string, StoredMessage[]>;
  tasks: Record<string, TaskRecord[]>;
  status: Record<string, unknown>;
  statusCode?: number;
}

function backend(db: Db) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = new URL(String(input), "http://x");
    const path = url.pathname.replace("/api/v1", "");
    const json = (body: unknown, code = 200) =>
      new Response(JSON.stringify(body), { status: code, headers: { "Content-Type": "application/json" } });
    if (path === "/system/status") return db.statusCode ? json({ detail: "invalid token" }, db.statusCode) : json(db.status);
    if (path === "/capabilities") return json(caps);
    if (path.startsWith("/guardian/approvals")) return json({ items: [] });
    if (path === "/projects") return json({ items: [{ id: "p1", name: "Thesis" }] });
    if (path === "/conversations") return json({ items: db.conversations });
    const m = path.match(/^\/conversations\/([^/]+)\/messages$/);
    if (m) {
      const after = Number(url.searchParams.get("after_seq") ?? 0);
      return json({ items: (db.messages[m[1]!] ?? []).filter((x) => x.seq > after) });
    }
    if (path === "/core/tasks") return json({ items: db.tasks[url.searchParams.get("conversation_id") ?? ""] ?? [] });
    return json({ detail: "not found" }, 404);
  });
}

const now = "2026-12-03T10:00:00Z";
const conv = (id: string, title: string, n = 0) => ({ id, project_id: null, title, status: "active", created_at: now, updated_at: now, message_count: n });
const msg = (conversation_id: string, seq: number, role: StoredMessage["role"], content: string, metadata: Record<string, unknown> = {}): StoredMessage => ({
  id: `${conversation_id}-m${seq}`, conversation_id, seq, role, content, metadata, created_at: now,
});
const task = (conversation_id: string, request_id: string, state: TaskRecord["state"], extra: Partial<TaskRecord> = {}): TaskRecord => ({
  id: `t-${request_id}`, conversation_id, request_id, state, user_message_id: `${conversation_id}-m1`, result_message_id: null,
  routing_decision_id: null, provider: null, model: null, verification: {}, error: {}, ...extra,
});

function emptyDb(): Db {
  return { conversations: [], messages: {}, tasks: {}, status: { ...status, chat_enabled: true } };
}

let frames: (() => void)[] = [];
function makeStore(ids: string[] = ["req-aaaaaaaa01", "req-aaaaaaaa02", "req-aaaaaaaa03"]) {
  frames = [];
  const queue = [...ids];
  return new ChatStore({
    socketFactory: (url, protocols) => new Sock(url, protocols),
    url: "ws://test/api/v1/chat",
    schedule: (cb) => frames.push(cb),
    newRequestId: () => queue.shift() ?? `req-${Math.random().toString(16).slice(2, 12)}`,
  });
}
const runFrames = () => {
  const f = frames;
  frames = [];
  f.forEach((cb) => cb());
};

/** The event sequence the backend sends for a successful streamed answer. */
function stream(sock: Sock, requestId: string, conversationId: string, parts: string[]) {
  const ref = { request_id: requestId, task_id: `t-${requestId}`, conversation_id: conversationId };
  for (const state of ["received", "understanding", "context_loading", "model_selection", "executing"]) {
    sock.push({ type: "task.state", state, ...ref });
  }
  sock.push({ type: "task.route", provider: "ollama", model: "mock-tiny", decision_id: "d1", fallback: false, ...ref });
  parts.forEach((text, index) => sock.push({ type: "chat.delta", index, text, ...ref }));
  return ref;
}

const verification = { status: "passed", checks: [{ name: "response_received", status: "passed", detail: "ok" }], note: "Integrity checks only" };

beforeEach(() => {
  Sock.all = [];
  sessionStorage.setItem("vector.token", TOKEN);
});

// ---- store ------------------------------------------------------------------------------

describe("ChatStore", () => {
  it("turns a Core perception request into a prompt, and only for known kinds", () => {
    backend(emptyDb());
    const store = makeStore();
    store.setEnabled(true);
    const sock = last();
    sock.ready();
    store.send("observe my environment");
    const ref = { request_id: "req-aaaaaaaa01", task_id: "t1", conversation_id: "c1" };
    sock.push({ type: "perception.request", ...ref, kind: "unknown" } as ServerEvent);
    expect(store.getState().perceptionRequest ?? null).toBeNull();
    sock.push({ type: "perception.request", ...ref, perception_request_id: "pr_1", kind: "read_text", language: "ar", timeout_s: 30 } as ServerEvent);
    expect(store.getState().perceptionRequest).toMatchObject({
      id: "pr_1", kind: "read_text", language: "ar", conversationId: "c1", requestId: "req-aaaaaaaa01", timeoutS: 30,
    });
    store.clearPerceptionRequest("other");
    expect(store.getState().perceptionRequest?.id).toBe("pr_1");
    store.clearPerceptionRequest("pr_1");
    expect(store.getState().perceptionRequest).toBeNull();
  });

  it("opens the missions workspace on a mission the Core launched", () => {
    backend(emptyDb());
    const store = makeStore();
    store.setEnabled(true);
    const sock = last();
    sock.ready();
    store.send("mission: create two gears");
    const ref = { request_id: "req-aaaaaaaa01", task_id: "t2", conversation_id: "c1" };
    sock.push({ type: "mission.started", ...ref } as ServerEvent);
    expect(store.getState().mission ?? null).toBeNull();
    sock.push({ type: "mission.started", ...ref, mission_id: "msn_1" } as ServerEvent);
    expect(store.getState().mission).toEqual({ missionId: "msn_1", requestId: "req-aaaaaaaa01" });
    // with a model configured the Core plans first: the workspace follows the planning job
    sock.push({ type: "mission.planning", ...ref, plan_id: "plan_1" } as ServerEvent);
    expect(store.getState().mission).toEqual({ missionId: null, planId: "plan_1", requestId: "req-aaaaaaaa01" });
  });

  it("authenticates with a subprotocol, streams incrementally and replaces the live copy with stored records", async () => {
    const db = emptyDb();
    const spy = backend(db);
    const store = makeStore();
    store.setEnabled(true);
    const sock = last();
    expect(sock.url).toBe("ws://test/api/v1/chat");
    expect(sock.url).not.toContain(TOKEN);
    expect(sock.protocols).toEqual(["vector.chat.v1", `token.${TOKEN}`]);

    // sent before the socket is ready: queued, not lost and not duplicated
    expect(store.send("What is DNS?")).toEqual({ ok: true, requestId: "req-aaaaaaaa01" });
    expect(sock.sent).toEqual([]);
    sock.ready();
    expect(sock.frames("chat.send")).toEqual([{ type: "chat.send", request_id: "req-aaaaaaaa01", content: "What is DNS?" }]);
    expect(store.getState().live[0]!.phase).toBe("waiting");

    let commits = 0;
    store.subscribe(() => commits++);
    const ref = stream(sock, "req-aaaaaaaa01", "c1", ["DNS", " maps", " names", " to", " addresses."]);
    const before = commits;
    // five tokens arrived; nothing is committed until the next frame, then exactly once
    expect(store.getState().live[0]!.text).toBe("");
    runFrames();
    expect(commits - before).toBe(1);
    const live = store.getState().live[0]!;
    expect(live.text).toBe("DNS maps names to addresses.");
    expect(live.phase).toBe("generating");
    expect(live.phases).toEqual(["waiting", "received", "understanding", "context_loading", "model_selection", "executing", "generating"]);
    expect(live.conversationId).toBe("c1");
    expect(store.getState().activeId).toBe("c1"); // the new conversation is adopted
    expect(chatCoreState(store.getState())).toBe("responding");

    db.conversations = [conv("c1", "What is DNS?", 2)];
    db.messages.c1 = [
      msg("c1", 1, "user", "What is DNS?", { request_id: "req-aaaaaaaa01" }),
      msg("c1", 2, "assistant", "DNS maps names to addresses.", { request_id: "req-aaaaaaaa01", status: "completed", provider: "ollama", model: "mock-tiny" }),
    ];
    db.tasks.c1 = [task("c1", "req-aaaaaaaa01", "completed", { result_message_id: "c1-m2", verification: verification as TaskRecord["verification"] })];
    sock.push({ type: "task.state", state: "verifying", ...ref });
    expect(chatCoreState(store.getState())).toBe("verifying");
    sock.push({ type: "task.state", state: "completed", ...ref });
    sock.push({ type: "chat.complete", ...ref, verification: verification as ServerEvent["verification"] });
    await waitFor(() => expect(store.getState().live).toHaveLength(0));
    expect(store.getState().messages.c1!.map((m) => m.role)).toEqual(["user", "assistant"]);
    expect(chatCoreState(store.getState())).toBeNull(); // idle
    expect(localStorage.getItem("vector.chat.active")).toBe("c1");
    expect(spy.mock.calls.some(([u]) => String(u).includes("/core/tasks?conversation_id=c1"))).toBe(true);
    store.dispose();
  });

  it("keeps Arabic text intact and prevents duplicate submissions", () => {
    backend(emptyDb());
    const store = makeStore();
    store.setEnabled(true);
    last().ready();
    expect(store.send("   ")).toEqual({ ok: false, reason: "empty" });
    expect(store.send("ما هو نظام أسماء النطاقات؟").ok).toBe(true);
    expect(store.send("ما هو نظام أسماء النطاقات؟")).toEqual({ ok: false, reason: "busy" });
    expect(last().frames("chat.send")).toHaveLength(1);
    stream(last(), "req-aaaaaaaa01", "c-ar", ["هذه", " إجابة"]);
    runFrames();
    expect(store.getState().live[0]!.text).toBe("هذه إجابة");
    store.dispose();
  });

  it("reconnects after a network drop and asks for the same request again (idempotent replay)", async () => {
    vi.useFakeTimers();
    try {
      backend(emptyDb());
      const store = makeStore();
      store.setEnabled(true);
      const first = last();
      first.ready();
      store.send("Explain TCP");
      stream(first, "req-aaaaaaaa01", "c2", ["TCP"]);
      runFrames();
      first.drop();
      expect(store.getState().connection).toBe("reconnecting");
      expect(store.getState().live[0]!.interrupted).toBe(true);
      expect(chatCoreState(store.getState())).toBe("alert"); // network interruption is shown
      expect(store.send("another")).toEqual({ ok: false, reason: "busy" });
      await vi.advanceTimersByTimeAsync(1000);
      const second = last();
      expect(second).not.toBe(first);
      second.ready();
      expect(second.frames("chat.send")).toEqual([
        { type: "chat.send", request_id: "req-aaaaaaaa01", content: "Explain TCP", conversation_id: "c2" },
      ]);
      // the server had cancelled it when the socket closed: the stored partial is replayed
      second.push({ type: "chat.duplicate", request_id: "req-aaaaaaaa01", task_id: "t1", conversation_id: "c2", state: "cancelled", text: "TCP", error: { code: "cancelled", cause: "cancelled" } });
      expect(store.getState().live[0]!.outcome).toBe("cancelled");
      expect(chatCoreState(store.getState())).toBeNull();
      store.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it("marks incomplete streams honestly and never as completed", () => {
    backend(emptyDb());
    const store = makeStore();
    store.setEnabled(true);
    last().ready();
    store.send("Explain DNS");
    const ref = stream(last(), "req-aaaaaaaa01", "c3", ["This", " is"]);
    last().push({ type: "task.state", state: "failed", ...ref, detail: { code: "stream_incomplete" } });
    last().push({ type: "chat.incomplete", ...ref, state: "failed" });
    const l = store.getState().live[0]!;
    expect(l.outcome).toBe("incomplete");
    expect(l.text).toBe("This is");
    expect(l.phases[l.phases.length - 1]).toBe("failed");
    expect(store.getState().alert?.cause).toBe("stream_incomplete");
    expect(chatCoreState(store.getState())).toBe("alert");
    store.dispose();
  });

  it.each([
    ["no_model_configured", "chat.blocked"],
    ["budget_exhausted", "chat.blocked"],
    ["guardian_refused", "chat.blocked"],
    ["provider_unavailable", "chat.failed"],
    ["timeout", "chat.failed"],
  ])("reports %s as an alert without any model answer", (cause, type) => {
    backend(emptyDb());
    const store = makeStore();
    store.setEnabled(true);
    last().ready();
    store.send("What is DNS?");
    last().push({ type, request_id: "req-aaaaaaaa01", task_id: "t", conversation_id: "c4", text: "No AI model is available…", error: { code: "x", cause } });
    const l = store.getState().live[0]!;
    expect(l.text).toBe("");
    expect(l.notice).toContain("No AI model");
    expect(store.getState().alert?.cause).toBe(cause);
    expect(chatCoreState(store.getState())).toBe("alert");
    store.send("next"); // a new request acknowledges the alert
    expect(store.getState().alert).toBeNull();
    store.dispose();
  });

  it("cancels a running generation through the socket", () => {
    backend(emptyDb());
    const store = makeStore();
    store.setEnabled(true);
    last().ready();
    store.send("Long answer please");
    expect(store.cancel("req-aaaaaaaa01")).toBe(true);
    expect(last().frames("chat.cancel")).toEqual([{ type: "chat.cancel", request_id: "req-aaaaaaaa01" }]);
    last().push({ type: "chat.cancelled", request_id: "req-aaaaaaaa01", task_id: "t", conversation_id: "c5", state: "cancelled" });
    expect(store.getState().live[0]!.outcome).toBe("cancelled");
    expect(store.cancel("req-aaaaaaaa01")).toBe(false);
    store.dispose();
  });

  it("marks a local-only message so it never leaves the device, and records where each reply was processed", () => {
    backend(emptyDb());
    const store = makeStore();
    store.setEnabled(true);
    last().ready();
    store.send("My private note", { localOnly: true });
    last().push({ type: "chat.cancelled", request_id: "req-aaaaaaaa01", task_id: "t1", conversation_id: "c9", state: "cancelled" });
    store.send("hello Victor");
    const [first, second] = last().frames("chat.send");
    expect(first!.privacy).toBe("confidential");
    expect(second!.privacy).toBeUndefined();
    expect(store.getState().live[0]!.localOnly).toBe(true);
    last().push({ type: "task.route", provider: "gemini", model: "gemini-3.5-flash-lite", decision_id: "d", fallback: false,
      leaves_device: true, cost_status: "owner_free_tier", request_id: "req-aaaaaaaa02", task_id: "t2", conversation_id: "c9" });
    const l = store.getState().live.find((x) => x.requestId === "req-aaaaaaaa02")!;
    expect(l.leavesDevice).toBe(true);
    expect(l.costStatus).toBe("owner_free_tier");
    store.dispose();
  });

  it("labels each reply with where it was processed", () => {
    const { rerender } = render(<I18nProvider><Egress provider="gemini" leaves={true} cost="owner_free_tier" /></I18nProvider>);
    expect(screen.getByTestId("egress").textContent).toBe("Gemini free tier · leaves this device");
    rerender(<I18nProvider><Egress provider="ollama" leaves={false} cost={null} /></I18nProvider>);
    expect(screen.getByTestId("egress").textContent).toMatch(/this device/i);
    expect(screen.getByTestId("egress").dataset.egress).toBe("local");
    rerender(<I18nProvider><Egress provider="ollama" /></I18nProvider>);
    expect(screen.queryByTestId("egress")).toBeNull();
  });

  it("distinguishes a bad token from a disabled profile on a failed handshake", async () => {
    const db = emptyDb();
    db.statusCode = 401;
    backend(db);
    const a = makeStore();
    a.setEnabled(true);
    last().drop();
    await waitFor(() => expect(a.getState().connection).toBe("auth_failed"));
    expect(chatCoreState(a.getState())).toBe("alert");
    expect(a.send("hi")).toEqual({ ok: false, reason: "unavailable" });
    a.dispose();

    vi.restoreAllMocks();
    sessionStorage.setItem("vector.token", TOKEN); // the 401 above correctly discarded the token
    backend({ ...emptyDb(), status: { ...status, chat_enabled: false } });
    const b = makeStore();
    b.setEnabled(true);
    last().drop();
    await waitFor(() => expect(b.getState().connection).toBe("disabled"));
    b.dispose();
  });

  it("restores the saved conversation after a reload and follows a request still running on the server", async () => {
    const db = emptyDb();
    db.conversations = [conv("c6", "Earlier", 3)];
    db.messages.c6 = [
      msg("c6", 1, "user", "first", { request_id: "req-old0000001" }),
      msg("c6", 2, "assistant", "answer", { request_id: "req-old0000001", status: "completed" }),
      msg("c6", 3, "user", "second", { request_id: "req-old0000002" }),
    ];
    db.tasks.c6 = [
      task("c6", "req-old0000001", "completed", { result_message_id: "c6-m2" }),
      task("c6", "req-old0000002", "executing", { user_message_id: "c6-m3" }),
    ];
    backend(db);
    localStorage.setItem("vector.chat.active", "c6");
    const store = makeStore();
    store.setEnabled(true);
    await waitFor(() => expect(store.getState().messages.c6).toHaveLength(3));
    const live = store.getState().live;
    expect(live).toHaveLength(1);
    expect(live[0]).toMatchObject({ requestId: "req-old0000002", content: "second", reattached: true, phase: "executing" });
    last().ready();
    expect(last().frames("chat.send")).toEqual([{ type: "chat.send", request_id: "req-old0000002", content: "second", conversation_id: "c6" }]);
    store.dispose();
  });

  it("keeps several conversations independent", () => {
    backend(emptyDb());
    const store = makeStore();
    store.setEnabled(true);
    last().ready();
    store.select("ca");
    expect(store.send("in A").ok).toBe(true);
    store.select("cb");
    expect(store.send("in B").ok).toBe(true); // another conversation is not blocked
    stream(last(), "req-aaaaaaaa01", "ca", ["A"]);
    stream(last(), "req-aaaaaaaa02", "cb", ["B"]);
    runFrames();
    const byConv = Object.fromEntries(store.getState().live.map((l) => [l.conversationId, l.text]));
    expect(byConv).toEqual({ ca: "A", cb: "B" });
    expect(last().frames("chat.send").map((f) => f.conversation_id)).toEqual(["ca", "cb"]);
    store.dispose();
  });
});

describe("Energy Core mapping", () => {
  const base: ChatState = {
    connection: "open", conversations: [], projects: [], activeId: null, draftProjectId: null,
    messages: {}, tasks: {}, live: [], alert: null, loadError: null,
  };
  const live = (phase: ChatState["live"][number]["phase"], extra = {}) => ({ requestId: "r", conversationId: null, content: "x", phase, phases: [phase], text: "", ...extra });
  it.each([
    ["waiting", "thinking"], ["received", "thinking"], ["understanding", "thinking"], ["context_loading", "thinking"],
    ["model_selection", "processing"], ["executing", "processing"], ["reasoning", "processing"], ["planning", "planning"], ["verifying", "verifying"], ["generating", "responding"],
  ] as const)("%s -> %s", (phase, core) => {
    expect(chatCoreState({ ...base, live: [live(phase)] })).toBe(core);
  });
  it("is idle with nothing running and never invents listening or executing", () => {
    expect(chatCoreState(base)).toBeNull();
    expect(chatCoreState({ ...base, live: [live("completed", { outcome: "completed" })] })).toBeNull();
    expect(chatCoreState({ ...base, alert: { cause: "guardian_refused" } })).toBe("alert");
  });
});

// ---- the HUD ----------------------------------------------------------------------------

class GlobalSock extends Sock {
  constructor(url: string, protocols: string | string[]) {
    super(url, Array.isArray(protocols) ? protocols : [protocols]);
  }
}

/** The app opens on the home screen; the conversation is in the workspaces, opened with the Orb or Ctrl+K. */
function renderApp() {
  render(<App />);
  fireEvent.click(screen.getByRole("button", { name: "Open workspaces" }));
}

describe("HUD conversation", () => {
  beforeEach(() => vi.stubGlobal("WebSocket", GlobalSock));
  afterEach(() => vi.stubGlobal("WebSocket", FakeWebSocket));
  const chatSock = () => Sock.all.find((s) => s.url.endsWith("/api/v1/chat"))!;

  it("keeps words typed before the server has said whether it converses, and sends them once", async () => {
    const db = emptyDb();
    const real = backend(db);
    const answer = real.getMockImplementation()!;
    let open = () => {};
    const gate = new Promise<void>((r) => (open = r));
    real.mockImplementation(async (...a) => {
      if (String(a[0]).includes("/system/status")) await gate;
      return answer(...a);
    });
    renderApp();
    const input = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    fireEvent.change(input, { target: { value: "What is DNS?" } });
    fireEvent.submit(input.closest("form")!);
    expect(screen.queryByText(/conversation is not available/)).toBeNull();
    open();
    await waitFor(() => expect(chatSock()).toBeTruthy());
    act(() => chatSock().ready());
    await waitFor(() => expect(chatSock().frames("chat.send")).toHaveLength(1));
    expect(chatSock().frames("chat.send")[0]).toMatchObject({ content: "What is DNS?" });
  });

  it("keeps a streaming answer and its connection across a return to the home screen", async () => {
    const db = emptyDb();
    backend(db);
    renderApp();
    const input = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    await waitFor(() => expect(input).toBeEnabled());
    act(() => chatSock().ready());
    fireEvent.change(input, { target: { value: "What is DNS?" } });
    fireEvent.submit(input.closest("form")!);
    await screen.findByRole("dialog", { name: "Conversation" });
    const sock = chatSock();
    const id = String(sock.frames("chat.send")[0]!.request_id);
    act(() => {
      stream(sock, id, "c10", ["Domain"]);
    });
    // close the conversation, then return home while the answer is still streaming
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Conversation" })).toBeNull());
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("main", { name: "V.E.C.T.O.R. home" })).toBeInTheDocument();
    expect(sock.closed).toBe(false);
    act(() => sock.push({ type: "chat.delta", index: 1, text: " Name System", request_id: id, task_id: `t-${id}`, conversation_id: "c10" }));
    // back in the workspaces: the same connection, and the answer kept streaming meanwhile
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const again = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    fireEvent.submit(again.closest("form")!); // an empty bar opens the conversation
    const dialog = await screen.findByRole("dialog", { name: "Conversation" });
    await waitFor(() => expect(within(dialog).getByTestId("live-answer")).toHaveTextContent("Domain Name System"));
    expect(Sock.all.filter((s) => s.url.endsWith("/api/v1/chat"))).toHaveLength(1);
    expect(sock.closed).toBe(false);
  });

  it("sends from the command bar, renders the real lifecycle and the streamed answer, and syncs the Energy Core", async () => {
    const db = emptyDb();
    backend(db);
    renderApp();
    const input = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    await waitFor(() => expect(input).toBeEnabled());
    await waitFor(() => expect(chatSock()).toBeDefined());
    act(() => chatSock().ready());
    fireEvent.change(input, { target: { value: "ما هو DNS؟" } });
    fireEvent.submit(input.closest("form")!);
    const dialog = await screen.findByRole("dialog", { name: "Conversation" });
    expect(input).toHaveValue("");
    expect(chatSock().frames("chat.send")).toHaveLength(1);
    const id = String(chatSock().frames("chat.send")[0]!.request_id);
    expect(within(dialog).getByText("Waiting for the core")).toBeInTheDocument();
    expect(screen.getByTestId("core-state-label")).toHaveTextContent("Thinking…");

    act(() => {
      stream(chatSock(), id, "c7", ["هذه", " إجابة"]);
    });
    await waitFor(() => expect(within(dialog).getByTestId("live-answer")).toHaveTextContent("هذه إجابة"));
    for (const label of ["Understanding", "Loading context", "Selecting a model", "Executing", "Generating response"]) {
      expect(within(dialog).getByText(label)).toBeInTheDocument();
    }
    expect(screen.getByTestId("core-state-label")).toHaveTextContent("Speaking…");
    expect(within(dialog).getByRole("button", { name: "Cancel generation" })).toBeInTheDocument();

    db.conversations = [conv("c7", "ما هو DNS؟", 2)];
    db.messages.c7 = [
      msg("c7", 1, "user", "ما هو DNS؟", { request_id: id }),
      msg("c7", 2, "assistant", "هذه إجابة", { request_id: id, status: "completed", provider: "ollama", model: "mock-tiny" }),
    ];
    db.tasks.c7 = [task("c7", id, "completed", { result_message_id: "c7-m2", verification: verification as TaskRecord["verification"] })];
    act(() => {
      chatSock().push({ type: "task.state", state: "verifying", request_id: id, conversation_id: "c7" });
      chatSock().push({ type: "chat.complete", request_id: id, conversation_id: "c7", verification: verification as ServerEvent["verification"] });
    });
    await waitFor(() => expect(within(dialog).queryByTestId("live-answer")).toBeNull());
    expect(within(dialog).getByText("هذه إجابة")).toBeInTheDocument();
    expect(within(dialog).getByText(/Model answer · ollama\/mock-tiny/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Integrity checks passed/)).toBeInTheDocument();
    expect(within(dialog).getByText("Integrity only — not a check of correctness.")).toBeInTheDocument();
    expect(screen.getByTestId("core-state-label")).toHaveTextContent("Ready and waiting");
    expect(within(dialog).getByRole("button", { name: /ما هو DNS؟/ })).toHaveAttribute("aria-current", "true");
  });

  it("shows an honest notice when no provider exists and never a model answer", async () => {
    const db = emptyDb();
    backend(db);
    renderApp();
    const input = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    await waitFor(() => expect(input).toBeEnabled());
    act(() => chatSock().ready());
    fireEvent.change(input, { target: { value: "What is DNS?" } });
    fireEvent.submit(input.closest("form")!);
    const dialog = await screen.findByRole("dialog", { name: "Conversation" });
    const id = String(chatSock().frames("chat.send")[0]!.request_id);
    db.conversations = [conv("c8", "What is DNS?", 2)];
    db.messages.c8 = [
      msg("c8", 1, "user", "What is DNS?", { request_id: id }),
      msg("c8", 2, "system", "No AI model is available for this request, so no answer was generated.", { request_id: id, kind: "notice", generated_by: "vector.core rules (not a model)" }),
    ];
    db.tasks.c8 = [task("c8", id, "blocked", { result_message_id: "c8-m2", error: { code: "no_eligible_model", cause: "no_model_configured" } })];
    act(() => {
      chatSock().push({ type: "task.state", state: "model_selection", request_id: id, conversation_id: "c8" });
      chatSock().push({
        type: "chat.blocked", request_id: id, conversation_id: "c8", state: "blocked",
        text: "No AI model is available for this request, so no answer was generated.",
        error: { code: "no_eligible_model", cause: "no_model_configured" },
      });
    });
    // the live notice is replaced by the stored one once the database shows the request
    await waitFor(() => expect(dialog.querySelector("[data-live]")).toBeNull());
    expect(within(dialog).getByText("No AI model is configured, so no answer was generated.")).toBeInTheDocument();
    expect(within(dialog).queryByText(/Model answer/)).toBeNull();
    expect(within(dialog).getByText("V.E.C.T.O.R. notice — not a model answer")).toBeInTheDocument();
    expect(screen.getByTestId("core-state-label")).toHaveTextContent("Attention required");
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.getByTestId("core-state-label")).toHaveTextContent("Ready and waiting"));
  });

  it("follows a reasoning request: real lifecycle, processing core, stored analysis labelled as checked model output", async () => {
    const db = emptyDb();
    backend(db);
    renderApp();
    const input = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    await waitFor(() => expect(input).toBeEnabled());
    act(() => chatSock().ready());
    fireEvent.change(input, { target: { value: "Should we use SQLite or PostgreSQL?" } });
    fireEvent.submit(input.closest("form")!);
    const dialog = await screen.findByRole("dialog", { name: "Conversation" });
    const id = String(chatSock().frames("chat.send")[0]!.request_id);
    const ref = { request_id: id, task_id: `t-${id}`, conversation_id: "c10" };
    act(() => {
      for (const state of ["received", "understanding", "context_loading", "model_selection"]) chatSock().push({ type: "task.state", state, ...ref });
      chatSock().push({ type: "reasoning.stage", reasoning_id: "r1", stage: { index: 1, name: "problem_understanding", status: "completed" }, ...ref });
      chatSock().push({ type: "task.state", state: "reasoning", ...ref });
    });
    expect(within(dialog).getByText("Reasoning")).toBeInTheDocument();
    expect(screen.getByTestId("core-state-label")).toHaveTextContent("Processing…");
    db.conversations = [conv("c10", "Should we use SQLite or PostgreSQL?", 2)];
    db.messages.c10 = [
      msg("c10", 1, "user", "Should we use SQLite or PostgreSQL?", { request_id: id }),
      msg("c10", 2, "assistant", "Structured analysis · Strategy: comparative (implemented) · decision", { request_id: id, kind: "analysis", status: "completed", provider: "ollama", model: "mock-tiny", reasoning_id: "r1" }),
    ];
    const passed = verification as unknown as VerificationResult;
    db.tasks.c10 = [task("c10", id, "completed", { result_message_id: "c10-m2", verification: passed })];
    act(() => {
      chatSock().push({ type: "task.state", state: "verifying", ...ref });
      chatSock().push({ type: "task.state", state: "completed", ...ref });
      chatSock().push({ type: "chat.complete", state: "completed", reasoning_id: "r1", verification: passed, ...ref });
    });
    await waitFor(() => expect(dialog.querySelector("[data-live]")).toBeNull());
    expect(within(dialog).getByText(/Structured analysis · model output checked by rules · ollama\/mock-tiny/)).toBeInTheDocument();
    expect(within(dialog).queryByText(/^Model answer/)).toBeNull();
    await waitFor(() => expect(screen.getByTestId("core-state-label")).toHaveTextContent("Ready and waiting"));
  });

  it("labels a Core-selected engine result as rules, not a model answer, live and stored", async () => {
    const db = emptyDb();
    backend(db);
    renderApp();
    const input = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    await waitFor(() => expect(input).toBeEnabled());
    act(() => chatSock().ready());
    fireEvent.change(input, { target: { value: "solve x^2 - 5x + 6 = 0" } });
    fireEvent.submit(input.closest("form")!);
    const dialog = await screen.findByRole("dialog", { name: "Conversation" });
    const id = String(chatSock().frames("chat.send")[0]!.request_id);
    const ref = { request_id: id, task_id: `t-${id}`, conversation_id: "c11" };
    act(() => {
      chatSock().push({ type: "task.state", state: "received", ...ref });
      chatSock().push({ type: "engine.intent", engine: "Scientific (sympy)", tool_id: "math.solve", ...ref });
      chatSock().push({ type: "task.state", state: "executing", ...ref });
      chatSock().push({ type: "chat.delta", text: "x = 2; x = 3", ...ref });
    });
    await waitFor(() => expect(within(dialog).getByTestId("live-answer")).toHaveTextContent(/Engine result · selected by rules, no model · Scientific \(sympy\)/));
    expect(within(dialog).queryByText(/^Model answer/)).toBeNull();
    db.conversations = [conv("c11", "solve x^2 - 5x + 6 = 0", 2)];
    db.messages.c11 = [
      msg("c11", 1, "user", "solve x^2 - 5x + 6 = 0", { request_id: id }),
      msg("c11", 2, "assistant", "x = 2; x = 3", { request_id: id, kind: "engine.result", status: "completed", generated_by: "rules" }),
    ];
    const passed = verification as unknown as VerificationResult;
    db.tasks.c11 = [task("c11", id, "completed", { result_message_id: "c11-m2", verification: passed })];
    act(() => {
      chatSock().push({ type: "task.state", state: "completed", ...ref });
      chatSock().push({ type: "chat.complete", state: "completed", verification: passed, ...ref });
    });
    await waitFor(() => expect(dialog.querySelector("[data-live]")).toBeNull());
    expect(within(dialog).getByText(/Engine result · selected by rules, no model/)).toBeInTheDocument();
    expect(within(dialog).queryByText(/^Model answer/)).toBeNull();
  });

  it("shows a model-planned engine mission as a live plan card: steps, status, checks, planned by — and keeps it when stored", async () => {
    const db = emptyDb();
    backend(db);
    renderApp();
    const input = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    await waitFor(() => expect(input).toBeEnabled());
    act(() => chatSock().ready());
    fireEvent.change(input, { target: { value: "Mean of 2, 4 and 9, then verify it" } });
    fireEvent.submit(input.closest("form")!);
    const dialog = await screen.findByRole("dialog", { name: "Conversation" });
    const id = String(chatSock().frames("chat.send")[0]!.request_id);
    const ref = { request_id: id, task_id: `t-${id}`, conversation_id: "c12" };
    const plan = {
      summary: "Mean, then an independent check",
      steps: [
        { id: "s1", tool_id: "science.statistics", purpose: "mean of the data", role: "compute", arguments: {} },
        { id: "s2", tool_id: "math.simplify", purpose: "(2+4+9)/3", role: "verify", arguments: {} },
      ],
    };
    const by = { provider: "gemini", model: "gemini-3.5-flash-lite" };
    act(() => {
      chatSock().push({ type: "task.state", state: "received", ...ref });
      chatSock().push({ type: "plan.drafting", planner: "model", ...ref } as ServerEvent);
    });
    await waitFor(() => expect(within(dialog).getByTestId("plan-status")).toHaveTextContent("drafting"));
    act(() => {
      chatSock().push({ type: "plan.proposed", plan, planned_by: by, ...ref } as unknown as ServerEvent);
      chatSock().push({ type: "plan.step", step: "s1", tool_id: "science.statistics", state: "run", ...ref } as unknown as ServerEvent);
    });
    const card = within(dialog).getByTestId("plan-card");
    expect(within(card).getByTestId("plan-by")).toHaveTextContent("Planned by gemini/gemini-3.5-flash-lite");
    const steps = () => within(card).getAllByTestId("plan-step");
    expect(steps().map((s) => s.dataset.state)).toEqual(["run", "pending"]);
    expect(steps()[1]).toHaveTextContent("verification step");
    act(() => {
      chatSock().push({ type: "plan.step", step: "s1", tool_id: "science.statistics", state: "completed", execution_id: "x1", latency_s: 0.04, tool_verification: "passed", ...ref } as unknown as ServerEvent);
      chatSock().push({ type: "plan.step", step: "s2", tool_id: "math.simplify", state: "completed", execution_id: "x2", latency_s: 0.02, tool_verification: "passed", ...ref } as unknown as ServerEvent);
      chatSock().push({ type: "plan.checked", verified: true, plan, checks: [{ step: "s1", path: "result.descriptive.mean", op: "approx", passed: true, detail: "5 ≈ 5" }], ...ref } as unknown as ServerEvent);
    });
    expect(steps().map((s) => s.dataset.state)).toEqual(["completed", "completed"]);
    expect(card.dataset.verified).toBe("true");
    expect(within(card).getByTestId("plan-checks")).toHaveTextContent("s1.result.descriptive.mean approx");
    const stored = {
      status: "completed",
      planned_by: by,
      plan,
      steps: [
        { id: "s1", tool_id: "science.statistics", role: "compute", status: "completed", execution_id: "x1", latency_s: 0.04, tool_verification: "passed" },
        { id: "s2", tool_id: "math.simplify", role: "verify", status: "completed", execution_id: "x2", latency_s: 0.02, tool_verification: "passed" },
      ],
      retried: [],
      checks: [{ step: "s1", path: "result.descriptive.mean", op: "approx", passed: true, detail: "5 ≈ 5" }],
      verified: true,
    };
    db.conversations = [conv("c12", "Mean of 2, 4 and 9", 2)];
    db.messages.c12 = [
      msg("c12", 1, "user", "Mean of 2, 4 and 9, then verify it", { request_id: id }),
      msg("c12", 2, "assistant", "The mean is 5.", { request_id: id, kind: "toolplan.result", status: "completed", toolplan: stored }),
    ];
    const passed = verification as unknown as VerificationResult;
    db.tasks.c12 = [task("c12", id, "completed", { result_message_id: "c12-m2", verification: passed })];
    act(() => {
      chatSock().push({ type: "task.state", state: "completed", ...ref });
      chatSock().push({ type: "chat.complete", state: "completed", verification: passed, ...ref });
    });
    await waitFor(() => expect(dialog.querySelector("[data-live]")).toBeNull());
    const kept = within(dialog).getByTestId("plan-card");
    expect(kept.dataset.verified).toBe("true");
    expect(within(kept).getAllByTestId("plan-step").map((s) => s.dataset.state)).toEqual(["completed", "completed"]);
    expect(kept).toHaveTextContent("Plan finished — checks passed (verified)");
  });

  it("marks a plan step waiting for Guardian approval and says where to approve it", () => {
    backend(emptyDb());
    const store = makeStore();
    store.setEnabled(true);
    last().ready();
    const sent = store.send("Look up papers on perovskite stability then count them");
    const id = sent.ok ? sent.requestId : "";
    const ref = { request_id: id, task_id: `t-${id}`, conversation_id: "c13" };
    store.handle({ type: "plan.proposed", plan: { steps: [{ id: "s1", tool_id: "research.search", purpose: "search", role: "compute" }] }, planned_by: { provider: "gemini", model: "m" }, ...ref } as unknown as ServerEvent);
    store.handle({ type: "plan.step", step: "s1", tool_id: "research.search", state: "awaiting_approval", execution_id: "ex-9", ...ref } as unknown as ServerEvent);
    const p = store.getState().live[0]!.plan!;
    expect(p.status).toBe("awaiting_approval");
    expect(p.steps[0]).toMatchObject({ state: "awaiting_approval", executionId: "ex-9" });
    render(
      <I18nProvider initial="en">
        <PlanCard plan={p} />
      </I18nProvider>,
    );
    expect(screen.getByTestId("plan-approval")).toHaveTextContent("Tasks panel");
    expect(screen.getByTestId("plan-step")).toHaveTextContent("needs your approval");
  });

  it("approves a paused plan step from the card: Guardian decision first, then the Core continues the run", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const path = new URL(String(input), "http://x").pathname.replace("/api/v1", "");
      calls.push(`${init?.method ?? "GET"} ${path} ${init?.body ?? ""}`.trim());
      const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
      if (path === "/tools/executions/ex-7") return json({ id: "ex-7", status: "awaiting_approval", approval_id: "ap-1" });
      if (path === "/guardian/approvals/ap-1") return json({ id: "ap-1", status: "approved" });
      if (path === "/core/plans/plan-1/resume") return json({ resumed: true, run: { id: "plan-1", status: "completed" } });
      return json({});
    });
    const changed = vi.fn();
    const plan: PlanView = {
      status: "awaiting_approval",
      runId: "plan-1",
      plannedBy: "gemini/m",
      steps: [
        { id: "s1", toolId: "math.simplify", purpose: "p", role: "compute", state: "completed" },
        { id: "s2", toolId: "home.command", purpose: "set it", role: "compute", state: "awaiting_approval", executionId: "ex-7", args: { device_id: "sim.living_room.thermostat", action: "set_setpoint", value: 21 } },
      ],
      checks: [],
    };
    render(
      <I18nProvider initial="en">
        <PlanCard plan={plan} onChanged={changed} />
      </I18nProvider>,
    );
    // the owner sees exactly what is being approved
    expect(screen.getByTestId("plan-step-args")).toHaveTextContent('"action":"set_setpoint","value":21');
    fireEvent.click(screen.getByTestId("plan-approve"));
    await waitFor(() => expect(screen.getByTestId("plan-action-note")).toHaveTextContent("Continued: completed"));
    expect(calls).toEqual(["GET /tools/executions/ex-7", 'POST /guardian/approvals/ap-1 {"approve":true}', "POST /core/plans/plan-1/resume {}"]);
    expect(changed).toHaveBeenCalledTimes(1);
  });

  it("shows remembered context as not-evidence, marks inputs taken from memory and forgets on request", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const path = new URL(String(input), "http://x").pathname.replace("/api/v1", "");
      calls.push(`${init?.method ?? "GET"} ${path}`);
      return new Response(JSON.stringify({ id: "m-1", status: "deleted" }), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    const plan = planFromStored({
      toolplan: {
        status: "completed",
        verified: true,
        plan: { summary: "7 × root", steps: [{ id: "s1", tool_id: "math.simplify", purpose: "multiply", role: "compute", arguments: { expression: "3 * 7" } }] },
        steps: [{ id: "s1", tool_id: "math.simplify", status: "completed" }],
        checks: [{ step: "s1", path: "result.exact", op: "equals", passed: true, detail: "21" }],
        context: [{ id: "m-1", kind: "task_outcome", content: "Verified result of an earlier plan. Answer: Roots: -3 and 3." }],
        memory_inputs: [{ step: "s1", path: "expression", value: "3 * 7", memory_id: "m-1" }],
        remembered: ["m-2"],
        run_id: "plan-9",
      },
    })!;
    render(
      <I18nProvider initial="en">
        <PlanCard plan={plan} />
      </I18nProvider>,
    );
    expect(screen.getByTestId("plan-context")).toHaveTextContent("not evidence");
    expect(screen.getByTestId("plan-context-item")).toHaveTextContent("Roots: -3 and 3.");
    expect(screen.getByTestId("plan-memory-input")).toHaveTextContent("input from memory");
    expect(screen.getByTestId("plan-remembered")).toHaveTextContent("Verified result saved to memory");
    const forget = screen.getAllByTestId("plan-forget").find((b) => b.getAttribute("data-memory") === "m-1")!;
    fireEvent.click(forget);
    await waitFor(() => expect(screen.getByTestId("plan-forgotten")).toBeInTheDocument());
    expect(calls).toEqual(["DELETE /memory/m-1"]);
  });

  it("shows a team plan: each step's agent, the team and the Verification agent's verdict", () => {
    let plan = reducePlan(undefined, { type: "plan.drafting" });
    plan = reducePlan(plan, {
      type: "plan.proposed",
      run_id: "plan-t",
      planned_by: { provider: "gemini", model: "m" },
      plan: { summary: "convert then compute", steps: [
        { id: "s1", tool_id: "science.unit_convert", purpose: "convert", role: "compute", agent: "scientific" },
        { id: "s2", tool_id: "math.simplify", purpose: "distance", role: "compute", agent: "mathematics" },
      ] },
    });
    plan = reducePlan(plan, { type: "plan.step", step: "s1", state: "completed", agent: "scientific" });
    plan = reducePlan(plan, { type: "plan.step", step: "s2", state: "completed", agent: "mathematics" });
    plan = reducePlan(plan, {
      type: "plan.checked", verified: false, checks: [{ step: "review", path: "verification_agent", op: "accepted", passed: false, detail: "units disagree" }],
      team: ["scientific", "mathematics"], review: { verdict: "rejected", note: "units disagree", issues: ["m vs km"] },
    });
    render(
      <I18nProvider initial="en">
        <PlanCard plan={plan!} />
      </I18nProvider>,
    );
    expect(screen.getAllByTestId("plan-step-agent").map((e) => e.textContent)).toEqual(["Scientific agent", "Mathematics agent"]);
    expect(screen.getByTestId("plan-team")).toHaveTextContent("Scientific agent (s1) · Mathematics agent (s2)");
    expect(screen.getByTestId("plan-review")).toHaveAttribute("data-verdict", "rejected");
    expect(screen.getByTestId("plan-review")).toHaveTextContent("rejected — not verified");
    expect(screen.getByTestId("plan-card")).toHaveAttribute("data-verified", "false");
  });

  it("tags a step Guardian allowed under the owner's standing grant", () => {
    let plan = reducePlan(undefined, { type: "plan.drafting" });
    plan = reducePlan(plan, {
      type: "plan.proposed", run_id: "plan-g", planned_by: { provider: "gemini", model: "m" },
      plan: { summary: "s", steps: [
        { id: "s1", tool_id: "web.search_scholarly", purpose: "find", role: "lookup", agent: "research" },
        { id: "s2", tool_id: "math.simplify", purpose: "p", role: "compute", agent: "mathematics" },
      ] },
    });
    plan = reducePlan(plan, { type: "plan.step", step: "s1", state: "completed", agent: "research", grant: "standing" });
    plan = reducePlan(plan, { type: "plan.step", step: "s2", state: "completed", agent: "mathematics", grant: null });
    render(
      <I18nProvider initial="en">
        <PlanCard plan={plan!} />
      </I18nProvider>,
    );
    const tags = screen.getAllByTestId("plan-step-grant");
    expect(tags).toHaveLength(1);
    expect(tags[0]).toHaveTextContent("auto-approved: owner's standing grant");
  });

  it("labels a verified plan whose review asks for the owner's review honestly", () => {
    let plan = reducePlan(undefined, { type: "plan.drafting" });
    plan = reducePlan(plan, {
      type: "plan.proposed", run_id: "plan-r", planned_by: { provider: "gemini", model: "m" },
      plan: { summary: "s", steps: [{ id: "s1", tool_id: "math.simplify", purpose: "p", role: "compute", agent: "mathematics" }] },
    });
    plan = reducePlan(plan, { type: "plan.step", step: "s1", state: "completed", agent: "mathematics" });
    plan = reducePlan(plan, {
      type: "plan.checked", verified: true, checks: [{ step: "s1", path: "result", op: "exists", passed: true }],
      team: ["mathematics"], review: { verdict: "needs_review", note: "check the units", issues: [] },
    });
    render(
      <I18nProvider initial="en">
        <PlanCard plan={plan!} />
      </I18nProvider>,
    );
    expect(screen.getByTestId("plan-card")).toHaveTextContent("the Verification agent asks you to review it");
    expect(screen.getByTestId("plan-card")).toHaveAttribute("data-verified", "true");
  });

  it("follows a planning lifecycle and labels a stored model plan as validated and not executed", async () => {
    const db = emptyDb();
    backend(db);
    renderApp();
    const input = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    await waitFor(() => expect(input).toBeEnabled());
    act(() => chatSock().ready());
    fireEvent.change(input, { target: { value: "Plan the CSV export endpoint" } });
    fireEvent.submit(input.closest("form")!);
    const dialog = await screen.findByRole("dialog", { name: "Conversation" });
    const id = String(chatSock().frames("chat.send")[0]!.request_id);
    const ref = { request_id: id, task_id: `t-${id}`, conversation_id: "c11" };
    act(() => {
      for (const state of ["received", "understanding", "context_loading", "model_selection", "reasoning"]) chatSock().push({ type: "task.state", state, ...ref });
      chatSock().push({ type: "task.state", state: "planning", ...ref });
      chatSock().push({ type: "plan.stage", stage: "draft", strategy: "software_development", tasks: 6, valid: true, ...ref });
    });
    expect(within(dialog).getByText("Planning")).toBeInTheDocument();
    expect(screen.getByTestId("core-state-label")).toHaveTextContent("Planning…");
    db.conversations = [conv("c11", "Plan the CSV export endpoint", 2)];
    db.messages.c11 = [
      msg("c11", 1, "user", "Plan the CSV export endpoint", { request_id: id }),
      msg("c11", 2, "assistant", "Proposed plan · version 1", { request_id: id, kind: "plan", status: "completed", provider: "ollama", model: "mock-tiny", plan_id: "p1" }),
    ];
    const passed = verification as unknown as VerificationResult;
    db.tasks.c11 = [task("c11", id, "completed", { result_message_id: "c11-m2", verification: passed })];
    act(() => {
      chatSock().push({ type: "task.state", state: "verifying", ...ref });
      chatSock().push({ type: "plan.created", plan_id: "p1", version: 1, digest: "a".repeat(64), status: "reviewable", ...ref });
      chatSock().push({ type: "task.state", state: "completed", ...ref });
      chatSock().push({ type: "chat.complete", state: "completed", plan_id: "p1", verification: passed, ...ref });
    });
    await waitFor(() => expect(dialog.querySelector("[data-live]")).toBeNull());
    expect(within(dialog).getByText(/Proposed plan · model output validated by rules · not executed · ollama\/mock-tiny/)).toBeInTheDocument();
    expect(within(dialog).queryByText(/^Model answer/)).toBeNull();
  });

  // Changed (Phase C Day 2): was "keeps the command bar disabled where conversation is off (preview)". The bar
  // now takes local navigation commands in every profile; where conversation is off, anything that is not a
  // command is refused in place and still never reaches the conversation or opens its socket.
  it("takes navigation commands but never converses where conversation is off (preview)", async () => {
    backend({ ...emptyDb(), status: { ...status, chat_enabled: false } });
    renderApp();
    await screen.findByTestId("core-load");
    const input = screen.getByRole("textbox");
    expect(input).toBeEnabled();
    fireEvent.change(input, { target: { value: "What is DNS?" } });
    fireEvent.submit(input.closest("form")!);
    const form = input.closest("form")!;
    await waitFor(() => expect(within(form).getByRole("status")).toHaveTextContent(/That is not a command, and conversation is not available/));
    expect(form.querySelector(".vx-command-note")).toHaveTextContent(/Try “open Research”/);
    expect(screen.queryByRole("dialog", { name: "Conversation" })).toBeNull();
    fireEvent.change(input, { target: { value: "Vector, open Research" } });
    fireEvent.submit(input.closest("form")!);
    expect(await screen.findByRole("dialog", { name: "Research & Knowledge Graph" })).toBeInTheDocument();
    expect(input).toHaveValue("");
    expect(Sock.all.some((s) => s.url.endsWith("/api/v1/chat"))).toBe(false);
  });

  it("returns to the minimal home screen on a typed “Vector, go home”", async () => {
    backend({ ...emptyDb(), status: { ...status, chat_enabled: false } });
    renderApp();
    await screen.findByTestId("core-load");
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "Vector, go home" } });
    fireEvent.submit(input.closest("form")!);
    expect(await screen.findByRole("button", { name: "Open workspaces" })).toBeInTheDocument();
    expect(screen.queryByTestId("core-load")).toBeNull();
    expect(Sock.all.some((s) => s.url.endsWith("/api/v1/chat"))).toBe(false);
  });

  it("restores saved messages after a browser reload", async () => {
    const db = emptyDb();
    db.conversations = [conv("c9", "Saved", 2)];
    db.messages.c9 = [msg("c9", 1, "user", "Saved question", { request_id: "req-saved00001" }), msg("c9", 2, "system", "No AI model is available…", { request_id: "req-saved00001", kind: "notice" })];
    db.tasks.c9 = [task("c9", "req-saved00001", "blocked", { result_message_id: "c9-m2", error: { code: "no_eligible_model", cause: "no_model_configured" } })];
    localStorage.setItem("vector.chat.active", "c9");
    backend(db);
    renderApp();
    const input = await screen.findByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
    await waitFor(() => expect(input).toBeEnabled());
    fireEvent.submit(input.closest("form")!); // empty bar opens the conversation
    const dialog = await screen.findByRole("dialog", { name: "Conversation" });
    expect(await within(dialog).findByText("Saved question")).toBeInTheDocument();
    expect(within(dialog).getByText("No AI model is configured, so no answer was generated.")).toBeInTheDocument();
    expect(chatSock().frames("chat.send")).toHaveLength(0); // nothing re-sent for a finished task
  });
});
