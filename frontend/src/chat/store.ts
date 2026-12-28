/**
 * Conversation client for the HUD: one authenticated `vector.chat.v1` WebSocket plus the REST
 * conversation/task records. Everything shown comes from the backend:
 *
 * - live requests advance only on lifecycle events received from the Core (no timers);
 * - response tokens are buffered and committed at most once per animation frame, so a fast
 *   stream does not re-render the HUD on every token;
 * - after a request ends, the conversation is re-read from the database and the live copy is
 *   dropped, so what stays on screen is exactly what was persisted;
 * - a request_id is generated once per submission and reused on reconnect, so retries are
 *   replayed by the server instead of being run twice.
 */

import { api, ApiError, getToken } from "../api/client";
import { reducePlan, type PlanView } from "./plan";
import {
  TERMINAL_STATES,
  type Conversation,
  type Phase,
  type Project,
  type ServerEvent,
  type StoredMessage,
  type TaskError,
  type TaskRecord,
  type Understanding,
  type VerificationResult,
} from "./types";

import { best } from "../viewer/results";

export const CHAT_PROTOCOL = "vector.chat.v1";
const ACTIVE_KEY = "vector.chat.active";
const MAX_BACKOFF_MS = 30_000;

export type Connection = "off" | "connecting" | "open" | "reconnecting" | "auth_failed" | "disabled";
export type Outcome = "completed" | "incomplete" | "blocked" | "clarification" | "failed" | "cancelled";
/** Outcomes that put the Energy Core in its alert state (errors and refusals, not user actions). */
const ALERT_OUTCOMES: ReadonlySet<Outcome> = new Set(["incomplete", "blocked", "failed"]);

export interface LiveRequest {
  requestId: string;
  conversationId: string | null;
  content: string;
  phase: Phase;
  /** Lifecycle as received from the backend, in order (consecutive repeats collapsed). */
  phases: Phase[];
  text: string;
  taskId?: string;
  provider?: string | null;
  model?: string | null;
  fallback?: boolean;
  /** where the answering model runs, from `task.route`: true when the prompt leaves this device */
  leavesDevice?: boolean;
  /** the router's cost eligibility for that model (e.g. `owner_free_tier`) */
  costStatus?: string | null;
  /** sent marked "private / local only" (privacy confidential): never sent to a hosted model */
  localOnly?: boolean;
  /** Set by `engine.intent`: the answer is an engine's result selected by rules, not a model's text. */
  engine?: string;
  /** the tool behind it, once the core has chosen one */
  tool?: string;
  understanding?: Understanding;
  /** what was open in the studio when the request was sent (a re-send carries the same) */
  studio?: StudioModel;
  verification?: VerificationResult;
  error?: TaskError | null;
  notice?: string;
  outcome?: Outcome;
  /** A model-planned engine mission's plan card (`plan.*` events; see chat/plan.ts). */
  plan?: PlanView;
  /** a spoken request: the voice connection runs it and carries its events (`follow`) */
  spoken?: boolean;
  /** The socket dropped while this request was in flight; it is re-sent on reconnect. */
  interrupted?: boolean;
  /** Found running on the server when a conversation was loaded (other tab or reload). */
  reattached?: boolean;
}

export interface PerceptionAsk {
  id: string;
  kind: "observe" | "read_text";
  language: "en" | "ar";
  conversationId: string | null;
  requestId: string;
  timeoutS: number;
  at: number;
}

export interface ChatState {
  connection: Connection;
  conversations: Conversation[];
  projects: Project[];
  activeId: string | null;
  /** Project for the next new conversation. */
  draftProjectId: string | null;
  messages: Record<string, StoredMessage[]>;
  tasks: Record<string, TaskRecord[]>;
  live: LiveRequest[];
  alert: { cause: string; requestId?: string } | null;
  loadError: string | null;
  /** The last scene a modelling request created (opens the modelling workspace). */
  scene?: { sceneId: string; requestId: string } | null;
  /** The last mission the Core launched from the conversation (opens the missions workspace). */
  /** a mission the Core launched (missionId) or is planning with the model (planId) */
  mission?: { missionId: string | null; planId?: string | null; requestId: string } | null;
  /** the Core asked to look through the camera (Phase C Day 5); the workspace answers or the user declines */
  perceptionRequest?: PerceptionAsk | null;
  /**
   * The last request that finished, kept after the live copy is replaced by the stored messages, so the
   * Orb can show its outcome for a moment and the mission theater can keep showing its steps. Copied from
   * real events only (outcome, verification, plan); `verified` is null when nothing was checked.
   */
  recent?: RecentRequest | null;
  /** the solver job the last finished engine request left (the studio opens it) */
  engineResult?: { toolId: string; job: string; requestId: string; asked: string } | null;
  /** what a finished spoken request has to show: it opens by itself (viewer/results.ts) */
  result?: { toolId: string; executionId: string; requestId: string } | null;
}

export interface RecentRequest {
  requestId: string;
  content: string;
  outcome: Outcome;
  verified: boolean | null;
  /** clock time it finished (ChatOptions.now) */
  at: number;
  phases: Phase[];
  engine?: string;
  plan?: PlanView;
  /** the backend's cause when it did not complete (an engine's own status: failed, awaiting_approval, refused…) */
  cause?: string;
  /** the reply's text as streamed (or the notice when there was no answer), for a spoken reply */
  reply?: string;
}

export interface SocketLike {
  readonly readyState: number;
  send(data: string): void;
  close(code?: number): void;
  onopen: ((ev: unknown) => void) | null;
  onmessage: ((ev: { data: unknown }) => void) | null;
  onclose: ((ev: { code?: number }) => void) | null;
  onerror: ((ev: unknown) => void) | null;
}

export interface ChatOptions {
  socketFactory?: (url: string, protocols: string[]) => SocketLike;
  url?: string;
  /** Commit scheduler for buffered tokens (default: requestAnimationFrame). */
  schedule?: (cb: () => void) => void;
  newRequestId?: () => string;
  /** Clock for `recent.at` (default: Date.now). */
  now?: () => number;
}

export type SendResult = { ok: true; requestId: string } | { ok: false; reason: "empty" | "busy" | "unavailable" };

/** The model open in the engineering studio, sent with a request so that words can change it. */
export interface StudioModel { design: string; params: Record<string, number>; added: unknown[] }
type Outbound = { studio?: StudioModel; type: "chat.send"; request_id: string; content: string; conversation_id?: string; project_id?: string; privacy?: "confidential" };

const defaultUrl = () => {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/api/v1/chat`;
};

const randomId = () => {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return `hud-${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
};

/** Append a phase unless it repeats the last one. */
const step = (phases: Phase[], next: Phase): Phase[] => (phases[phases.length - 1] === next ? phases : [...phases, next]);

const OUTCOME_BY_STATE: Record<string, Outcome> = {
  completed: "completed",
  waiting_for_clarification: "clarification",
  blocked: "blocked",
  failed: "failed",
  cancelled: "cancelled",
};

export class ChatStore {
  private state: ChatState;
  private listeners = new Set<() => void>();
  private socket: SocketLike | null = null;
  private ready = false;
  private wanted = false;
  private backoff = 1000;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private outbox: Outbound[] = [];
  private pendingText = new Map<string, string>();
  private flushScheduled = false;
  private readonly factory: (url: string, protocols: string[]) => SocketLike;
  private readonly url: () => string;
  private readonly schedule: (cb: () => void) => void;
  private readonly newRequestId: () => string;

  constructor(opts: ChatOptions = {}) {
    this.factory = opts.socketFactory ?? ((url, protocols) => new WebSocket(url, protocols) as unknown as SocketLike);
    this.url = opts.url ? () => opts.url as string : defaultUrl;
    this.schedule =
      opts.schedule ??
      ((cb) => (typeof requestAnimationFrame === "function" ? requestAnimationFrame(() => cb()) : setTimeout(cb, 16)));
    this.newRequestId = opts.newRequestId ?? randomId;
    this.now = opts.now ?? Date.now;
    let activeId: string | null = null;
    try {
      activeId = localStorage.getItem(ACTIVE_KEY);
    } catch {
      /* storage unavailable */
    }
    this.state = {
      connection: "off",
      conversations: [],
      projects: [],
      activeId,
      draftProjectId: null,
      messages: {},
      tasks: {},
      live: [],
      alert: null,
      loadError: null,
    };
  }

  // ---- external store protocol (useSyncExternalStore) --------------------------------

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  getState = (): ChatState => this.state;

  private set(patch: Partial<ChatState>): void {
    this.state = { ...this.state, ...patch };
    for (const fn of this.listeners) fn();
  }

  private readonly now: () => number;

  /** The owner approved a paused plan and it continues: it is no longer waiting (chat/planActions). */
  noteResumed(runId: string | undefined): void {
    const r = this.state.recent;
    if (r?.plan && r.plan.runId === runId && r.plan.status === "awaiting_approval") {
      this.set({ recent: { ...r, plan: { ...r.plan, status: "running" }, at: this.now() } });
    }
  }

  private patchLive(requestId: string, patch: Partial<LiveRequest>): void {
    this.set({ live: this.state.live.map((l) => (l.requestId === requestId ? { ...l, ...patch } : l)) });
  }

  private liveById(requestId: string | undefined): LiveRequest | undefined {
    return requestId ? this.state.live.find((l) => l.requestId === requestId) : undefined;
  }

  // ---- connection ---------------------------------------------------------------------

  /** Called with the server's `chat_enabled`; `undefined` = not known yet. */
  setEnabled(enabled: boolean | undefined): void {
    if (enabled === undefined) return;
    if (!enabled) {
      this.wanted = false;
      this.teardown();
      this.set({ connection: "disabled" });
      return;
    }
    if (this.wanted) return;
    this.wanted = true;
    this.connect();
    void this.init();
  }

  private connect(): void {
    if (!this.wanted || this.socket) return;
    const token = getToken();
    if (!token) {
      this.set({ connection: "auth_failed" });
      return;
    }
    this.ready = false;
    this.set({ connection: this.state.connection === "off" ? "connecting" : "reconnecting" });
    // The token travels as a subprotocol: never in the URL, never in server logs.
    const socket = this.factory(this.url(), [CHAT_PROTOCOL, `token.${token}`]);
    this.socket = socket;
    socket.onmessage = (msg) => {
      try {
        this.handle(JSON.parse(String(msg.data)) as ServerEvent);
      } catch {
        /* malformed frame: ignored */
      }
    };
    socket.onclose = () => {
      if (this.socket !== socket) return;
      this.socket = null;
      const wasReady = this.ready;
      this.ready = false;
      if (!this.wanted) return;
      // Requests in flight lose their stream; the server records them as cancelled and they
      // are re-sent (same request_id) on reconnect to obtain their stored outcome.
      this.set({
        connection: "reconnecting",
        live: this.state.live.map((l) => (l.outcome || l.spoken ? l : { ...l, interrupted: true })),
      });
      if (wasReady) this.retry();
      else void this.diagnose();
    };
    socket.onerror = () => undefined;
  }

  /** A handshake that never reached `ready`: find out whether it was auth, a disabled profile or the network. */
  private async diagnose(): Promise<void> {
    try {
      const status = await api.get<{ chat_enabled?: boolean }>("/system/status");
      if (status.chat_enabled === false) {
        this.wanted = false;
        this.set({ connection: "disabled" });
        return;
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        this.wanted = false;
        this.set({ connection: "auth_failed" });
        this.failInterrupted("auth_failed");
        return;
      }
    }
    this.retry();
  }

  private retry(): void {
    if (this.retryTimer || !this.wanted) return;
    const delay = this.backoff;
    this.backoff = Math.min(this.backoff * 2, MAX_BACKOFF_MS);
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      this.connect();
    }, delay);
  }

  private onReady(): void {
    this.ready = true;
    this.backoff = 1000;
    this.set({ connection: "open" });
    const queued = this.outbox;
    this.outbox = [];
    const sent = new Set<string>();
    for (const msg of queued) {
      this.rawSend(msg);
      sent.add(msg.request_id);
    }
    // Reconnect: ask again for every request that lost its stream (idempotent replay).
    for (const l of this.state.live) {
      if (l.outcome || sent.has(l.requestId) || !l.interrupted) continue;
      this.rawSend(this.outbound(l));
    }
  }

  private teardown(): void {
    if (this.retryTimer) clearTimeout(this.retryTimer);
    this.retryTimer = null;
    const socket = this.socket;
    this.socket = null;
    this.ready = false;
    socket?.close(1000);
  }

  dispose(): void {
    this.wanted = false;
    this.teardown();
    this.listeners.clear();
  }

  private rawSend(msg: object): void {
    this.socket?.send(JSON.stringify(msg));
  }

  private transmit(msg: Outbound): void {
    if (this.socket && this.ready) this.rawSend(msg);
    else if (!this.outbox.some((m) => m.request_id === msg.request_id)) this.outbox.push(msg);
  }

  private outbound(l: LiveRequest): Outbound {
    const msg: Outbound = { type: "chat.send", request_id: l.requestId, content: l.content };
    if (l.conversationId) msg.conversation_id = l.conversationId;
    // marked private / local only: the Core never sends it (or its answer) to a hosted model
    if (l.localOnly) msg.privacy = "confidential";
    if (l.studio) msg.studio = l.studio;
    return msg;
  }

  private failInterrupted(cause: string): void {
    const live = this.state.live.map((l) =>
      l.outcome ? l : { ...l, outcome: "failed" as const, phase: "failed" as const, error: { cause } },
    );
    this.set({ live, alert: live.some((l) => l.error?.cause === cause) ? { cause } : this.state.alert });
  }

  // ---- user actions -------------------------------------------------------------------

  /** True when the given conversation (null = new) has a request still running. */
  busy(conversationId: string | null = this.state.activeId): boolean {
    return this.state.live.some((l) => !l.outcome && l.conversationId === conversationId);
  }

  /** runs of the requests in progress that have something to look at */
  private shown: { requestId: string; toolId: string; executionId: string }[] = [];

  /** Set by the shell while the engineering studio is open. */
  studio: (() => StudioModel | null) | null = null;

  send(content: string, opts: { localOnly?: boolean } = {}): SendResult {
    const text = content.trim();
    if (!text) return { ok: false, reason: "empty" };
    const { connection, activeId } = this.state;
    if (connection === "disabled" || connection === "auth_failed" || connection === "off") {
      return { ok: false, reason: "unavailable" };
    }
    // One request at a time per conversation: a second Enter or click cannot submit twice.
    if (this.busy(activeId)) return { ok: false, reason: "busy" };
    const requestId = this.newRequestId();
    const studio = this.studio?.() ?? undefined;
    const live: LiveRequest = { ...(studio ? { studio } : {}), requestId, conversationId: activeId, content: text, phase: "waiting", phases: ["waiting"], text: "", ...(opts.localOnly ? { localOnly: true } : {}) };
    this.set({ live: [...this.state.live, live], alert: null });
    const msg = this.outbound(live);
    if (!activeId && this.state.draftProjectId) msg.project_id = this.state.draftProjectId;
    this.transmit(msg);
    return { ok: true, requestId };
  }

  /** A spoken request the voice connection has started: shown and followed like a typed one. */
  follow(requestId: string, content: string, conversationId: string | null = null): void {
    if (this.liveById(requestId)) return;
    const live: LiveRequest = { requestId, conversationId, content, phase: "waiting", phases: ["waiting"], text: "", spoken: true };
    this.set({ live: [...this.state.live, live], alert: null });
  }

  /** The voice connection closed: what it was running cannot be followed any more. */
  unfollow(): void {
    for (const l of this.state.live) if (l.spoken && !l.outcome) this.finish(l.requestId, "cancelled", {});
  }

  cancel(requestId: string): boolean {
    const l = this.liveById(requestId);
    if (!l || l.outcome || !this.socket || !this.ready) return false;
    this.rawSend({ type: "chat.cancel", request_id: requestId });
    return true;
  }

  newConversation(projectId: string | null = null): void {
    this.setActive(null);
    this.set({ draftProjectId: projectId });
  }

  select(conversationId: string): void {
    this.setActive(conversationId);
    void this.loadConversation(conversationId);
  }

  setDraftProject(projectId: string | null): void {
    this.set({ draftProjectId: projectId });
  }

  /** The camera request was answered (or declined); the workspace stops showing it. */
  clearPerceptionRequest(id: string): void {
    if (this.state.perceptionRequest?.id === id) this.set({ perceptionRequest: null });
  }

  dismissAlert(): void {
    if (this.state.alert) this.set({ alert: null });
  }

  private setActive(id: string | null): void {
    try {
      if (id) localStorage.setItem(ACTIVE_KEY, id);
      else localStorage.removeItem(ACTIVE_KEY);
    } catch {
      /* storage unavailable */
    }
    this.set({ activeId: id });
  }

  // ---- REST loads ---------------------------------------------------------------------

  async init(): Promise<void> {
    const id = this.state.activeId; // restored from the previous session
    await Promise.all([this.loadConversations(), this.loadProjects()]);
    if (!id || this.state.activeId !== id) return;
    if (this.state.conversations.some((c) => c.id === id)) await this.loadConversation(id);
    else if (!this.state.loadError) this.setActive(null); // deleted meanwhile
  }

  /** Mark a project local only (or not): its conversations then never reach a hosted model. */
  async setProjectLocalOnly(projectId: string, on: boolean): Promise<void> {
    const p = this.state.projects.find((x) => x.id === projectId);
    if (!p || p.version === undefined) return;
    const metadata: Record<string, unknown> = { ...(p.metadata ?? {}) };
    // removing the mark is explicit: the server keeps a privacy that a write leaves out
    metadata.privacy = on ? "confidential" : "personal";
    const updated = await api.patch<Project>(`/projects/${projectId}`, { expected_version: p.version, metadata });
    this.set({ projects: this.state.projects.map((x) => (x.id === projectId ? updated : x)) });
  }

  async loadConversations(): Promise<void> {
    try {
      const res = await api.get<{ items: Conversation[] }>("/conversations?limit=100");
      this.set({ conversations: res.items, loadError: null });
    } catch (err) {
      this.set({ loadError: (err as Error).message });
    }
  }

  private async loadProjects(): Promise<void> {
    try {
      const res = await api.get<{ items: Project[] }>("/projects?limit=200");
      this.set({ projects: res.items });
    } catch {
      /* projects are optional for chatting */
    }
  }

  async loadConversation(id: string): Promise<boolean> {
    try {
      const messages: StoredMessage[] = [];
      for (let after = 0; ; ) {
        const page = await api.get<{ items: StoredMessage[] }>(
          `/conversations/${encodeURIComponent(id)}/messages?after_seq=${after}&limit=200`,
        );
        messages.push(...page.items);
        if (page.items.length < 200) break;
        after = page.items[page.items.length - 1]!.seq;
      }
      const tasks = await api.get<{ items: TaskRecord[] }>(`/core/tasks?conversation_id=${encodeURIComponent(id)}&limit=200`);
      this.set({
        messages: { ...this.state.messages, [id]: messages },
        tasks: { ...this.state.tasks, [id]: tasks.items },
        loadError: null,
      });
      this.reattach(id, tasks.items, messages);
      return true;
    } catch (err) {
      this.set({ loadError: (err as Error).message });
      return false;
    }
  }

  /** Tasks still running on the server (another tab, or a reload mid-request): follow them. */
  private reattach(conversationId: string, tasks: TaskRecord[], messages: StoredMessage[]): void {
    const running = tasks.filter((t) => !TERMINAL_STATES.has(t.state) && !this.liveById(t.request_id));
    if (!running.length) return;
    const added: LiveRequest[] = running.map((t) => ({
      requestId: t.request_id,
      conversationId,
      content: messages.find((m) => m.id === t.user_message_id)?.content ?? "…",
      phase: t.state,
      phases: [t.state],
      text: "",
      taskId: t.id,
      provider: t.provider,
      model: t.model,
      reattached: true,
    }));
    this.set({ live: [...this.state.live, ...added] });
    for (const l of added) this.transmit(this.outbound(l));
  }

  // ---- server events ------------------------------------------------------------------

  handle(ev: ServerEvent): void {
    if (ev.type === "ready") return this.onReady();
    if (ev.type === "pong") return;
    const live = this.liveById(ev.request_id);
    if (!live) return;
    if (ev.conversation_id && live.conversationId !== ev.conversation_id) this.adopt(live, ev.conversation_id);
    const id = live.requestId;
    if (ev.type.startsWith("plan.")) {
      const plan = reducePlan(live.plan, ev as unknown as Record<string, unknown>);
      if (plan) this.patchLive(id, { plan });
      return;
    }
    switch (ev.type) {
      case "task.state": {
        const state = ev.state as Phase;
        const phase = state === "executing" && (live.text || this.pendingText.get(id)) ? "generating" : state;
        this.patchLive(id, { phase, phases: step(live.phases, phase), taskId: ev.task_id ?? live.taskId, interrupted: false });
        return;
      }
      case "task.understanding":
        this.patchLive(id, { understanding: ev.understanding });
        return;
      case "engine.intent":
        this.patchLive(id, { engine: typeof ev.engine === "string" ? ev.engine : "engine", tool: typeof ev.tool_id === "string" ? ev.tool_id : undefined });
        return;
      case "engine.result":
        if (typeof ev.tool_id === "string" && typeof ev.execution_id === "string") this.shown.push({ requestId: id, toolId: ev.tool_id, executionId: ev.execution_id });
        if (typeof ev.tool_id === "string" && typeof ev.job === "string") this.set({ engineResult: { toolId: ev.tool_id, job: ev.job, requestId: id, asked: this.liveById(id)?.content ?? "" } });
        return;
      case "task.route":
        this.patchLive(id, {
          provider: ev.provider,
          model: ev.model,
          fallback: ev.fallback,
          leavesDevice: typeof ev.leaves_device === "boolean" ? ev.leaves_device : undefined,
          costStatus: typeof ev.cost_status === "string" ? ev.cost_status : null,
        });
        return;
      case "chat.delta":
        this.pendingText.set(id, (this.pendingText.get(id) ?? "") + (ev.text ?? ""));
        this.scheduleFlush();
        return;
      case "chat.complete":
        return this.finish(id, "completed", { verification: ev.verification, provider: ev.provider, model: ev.model });
      case "chat.incomplete":
        return this.finish(id, "incomplete", { error: ev.error ?? { cause: "stream_incomplete" } });
      case "chat.blocked":
        return this.finish(id, "blocked", { notice: ev.text, error: ev.error });
      case "perception.request":
        if (ev.perception_request_id && (ev.kind === "observe" || ev.kind === "read_text")) {
          this.set({
            perceptionRequest: {
              id: ev.perception_request_id,
              kind: ev.kind,
              language: ev.language === "ar" ? "ar" : "en",
              conversationId: ev.conversation_id ?? live.conversationId,
              requestId: id,
              timeoutS: ev.timeout_s ?? 60,
              at: Date.now(),
            },
          });
        }
        return;
      case "mission.started":
        if (ev.mission_id) this.set({ mission: { missionId: ev.mission_id, requestId: id } });
        return;
      case "mission.planning":
        if (ev.plan_id) this.set({ mission: { missionId: null, planId: ev.plan_id, requestId: id } });
        return;
      case "reality.scene":
        if (ev.scene_id) this.set({ scene: { sceneId: ev.scene_id, requestId: id } });
        return;
      case "chat.clarification":
        return this.finish(id, "clarification", { notice: ev.text });
      case "chat.failed":
        return this.finish(id, "failed", { notice: ev.text, error: ev.error });
      case "chat.cancelled":
        return this.finish(id, "cancelled", {});
      case "chat.duplicate": {
        const outcome = ev.state ? OUTCOME_BY_STATE[ev.state] : undefined;
        if (!outcome) return; // still running on this connection: its events keep coming
        const patch: Partial<LiveRequest> = { error: ev.error ?? null, taskId: ev.task_id ?? live.taskId };
        if (outcome === "completed") patch.text = ev.text ?? "";
        else patch.notice = ev.text || undefined;
        return this.finish(id, outcome, patch);
      }
      case "error":
        if (ev.code === "not_running") return;
        return this.finish(id, "failed", { error: { code: ev.code, cause: ev.code } });
      default:
        return;
    }
  }

  /** The server created (or confirmed) the conversation for a request. */
  private adopt(live: LiveRequest, conversationId: string): void {
    const wasNew = live.conversationId === null;
    this.patchLive(live.requestId, { conversationId });
    if (wasNew && this.state.activeId === null) {
      this.setActive(conversationId);
      this.set({ draftProjectId: null });
      void this.loadConversations();
    }
  }

  private scheduleFlush(): void {
    if (this.flushScheduled) return;
    this.flushScheduled = true;
    this.schedule(() => this.flush());
  }

  /** Commit buffered tokens: one state update per frame, however many tokens arrived. */
  flush(): void {
    this.flushScheduled = false;
    if (!this.pendingText.size) return;
    const pending = this.pendingText;
    this.pendingText = new Map();
    this.set({
      live: this.state.live.map((l) => {
        const add = pending.get(l.requestId);
        if (!add) return l;
        if (l.outcome) return { ...l, text: l.text + add };
        return { ...l, text: l.text + add, phase: "generating", phases: step(l.phases, "generating") };
      }),
    });
  }

  private finish(requestId: string, outcome: Outcome, patch: Partial<LiveRequest>): void {
    this.flush();
    const live = this.liveById(requestId);
    if (!live || live.outcome) return;
    const phase: Phase =
      outcome === "clarification" ? "waiting_for_clarification" : outcome === "incomplete" ? "failed" : outcome;
    const error = patch.error ?? live.error;
    this.patchLive(requestId, { ...patch, outcome, phase, phases: step(live.phases, phase), interrupted: false });
    const done = this.liveById(requestId);
    if (done) this.set({ recent: recentOf(done, outcome, this.now()) });
    if (done?.spoken) {
      const runs = this.shown.filter((x) => x.requestId === requestId);
      for (const s of done.plan?.steps ?? []) if (s.state === "completed" && s.executionId) runs.push({ requestId, toolId: s.toolId, executionId: s.executionId });
      const show = best(runs);
      if (show) this.set({ result: { ...show, requestId } });
    }
    this.shown = this.shown.filter((x) => x.requestId !== requestId);
    // waiting for the owner's approval is not an error: the Orb shows it as waiting, not as an alert
    if (ALERT_OUTCOMES.has(outcome) && error?.cause !== "awaiting_approval") {
      this.set({ alert: { cause: String(error?.cause ?? error?.code ?? outcome), requestId } });
    }
    const conversationId = this.liveById(requestId)?.conversationId;
    if (conversationId) void this.settle(requestId, conversationId);
  }

  /** Replace the live copy with what the database stored. */
  private async settle(requestId: string, conversationId: string): Promise<void> {
    const ok = await this.loadConversation(conversationId);
    void this.loadConversations();
    // Drop the live copy only once the database shows this request; otherwise keep it visible.
    const stored = this.state.messages[conversationId]?.some((m) => m.metadata.request_id === requestId);
    if (ok && stored) this.set({ live: this.state.live.filter((l) => l.requestId !== requestId) });
  }
}

/**
 * Whether a finished request's result was checked: true (passed), false (failed), null (not checked).
 * Only a plan's checks and an engine result's verification count: a model answer's integrity checks are
 * not a check of correctness, so they never make the Orb show success.
 */
function verifiedOf(l: LiveRequest): boolean | null {
  if (l.plan && (l.plan.status === "done" || l.plan.checks.length)) return l.plan.verified === true;
  if (!l.engine) return null;
  const v = l.verification?.status;
  if (v === "passed" || v === "passed_with_warnings") return true;
  if (v === "failed") return false;
  return null;
}

function recentOf(l: LiveRequest, outcome: Outcome, at: number): RecentRequest {
  return {
    requestId: l.requestId, content: l.content, outcome, verified: verifiedOf(l), at,
    phases: l.phases, engine: l.engine, plan: l.plan,
    cause: l.error?.cause ? String(l.error.cause) : undefined,
    reply: (l.text || l.notice || "").slice(0, 4000) || undefined,
  };
}
