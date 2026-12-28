/**
 * What is open: the Orb screen or the workspaces, which workspaces (the last one is on top), which dashboard
 * page, and whether the conversation is shown. One store for clicks, typed and spoken commands, results that
 * open by themselves, and "back". No React here: a new interface subscribes to it, draws `state`, and calls
 * the same methods (docs/interface-contract.md).
 */
export const VIEWS = [
  "modeling", "spatial", "missions", "researchLab", "preview", "earth", "studio", "feasibility", "flight",
  "actuators", "robotics", "sensors", "headset", "lighting", "protection", "machine", "electronics",
  "telemetry", "projects", "testlab", "vlab",
  /** one result of a tool run in its own viewer: args.toolId, args.executionId */
  "result",
] as const;
export type ViewName = (typeof VIEWS)[number];
export const isView = (v: unknown): v is ViewName => (VIEWS as readonly unknown[]).includes(v);

export interface OpenView { view: ViewName; args: Readonly<Record<string, unknown>> }
export type OpenedBy = "keyboard" | "pointer" | "voice" | "command";

export interface WorkspacesState {
  /** false: only the Orb and the clock */
  shown: boolean;
  /** open workspaces, the visible one last */
  stack: readonly OpenView[];
  /** a page of the dashboard (`ScreenId`) */
  screen: string | null;
  /** the conversation is shown */
  chat: boolean;
  /** how the workspaces were woken last */
  by: OpenedBy;
}

const HOME: WorkspacesState = { shown: false, stack: [], screen: null, chat: false, by: "keyboard" };

export class Workspaces {
  private now: WorkspacesState = HOME;
  private listeners = new Set<() => void>();
  /** a voice request opened the workspaces: closing the last one returns to the Orb, not to the dashboard */
  private fromOrb = false;

  get state(): WorkspacesState { return this.now; }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  private set(patch: Partial<WorkspacesState>): void {
    this.now = { ...this.now, ...patch };
    for (const fn of [...this.listeners]) fn();
  }

  get top(): OpenView | null { return this.now.stack[this.now.stack.length - 1] ?? null; }
  isOpen(view: ViewName): boolean { return this.now.stack.some((v) => v.view === view); }

  /** The dashboard, or whatever is open, instead of the Orb screen. */
  wake(by: OpenedBy = "keyboard"): void {
    this.fromOrb = false;
    if (!this.now.shown) this.set({ shown: true, by });
  }

  /** Everything closes; the Orb and the clock remain. */
  home(): void {
    this.fromOrb = false;
    this.set({ ...HOME, by: this.now.by });
  }

  /** Open a workspace, or bring it to the front with `args` over the ones it has. */
  open(view: ViewName, args: Record<string, unknown> = {}, by: OpenedBy = "command", opts: { fresh?: boolean } = {}): void {
    if (!this.now.shown) this.fromOrb = by === "voice";
    const was = this.now.stack.find((v) => v.view === view);
    const next: OpenView = { view, args: opts.fresh ? args : { ...was?.args, ...args } };
    // the conversation would cover what has just been opened
    this.set({ shown: true, by, chat: false, stack: [...this.now.stack.filter((v) => v.view !== view), next] });
  }

  /** Close one workspace, or the one on top. */
  close(view?: ViewName): void {
    const gone = view ?? this.top?.view;
    if (!gone) return;
    this.set({ stack: this.now.stack.filter((v) => v.view !== gone) });
    this.settle();
  }

  setScreen(screen: string | null, by: OpenedBy = "pointer"): void {
    if (!this.now.shown) this.fromOrb = by === "voice";
    this.set({ screen, ...(screen ? { shown: true, by } : {}) });
    if (!screen) this.settle();
  }

  setChat(chat: boolean, by: OpenedBy = "pointer"): void {
    if (chat && !this.now.shown) this.fromOrb = by === "voice";
    this.set({ chat, ...(chat ? { shown: true, by } : {}) });
    if (!chat) this.settle();
  }

  /** One step back: the conversation, then the workspace on top, then the page, then the Orb. */
  back(): void {
    if (this.now.chat) this.setChat(false);
    else if (this.now.stack.length) this.close();
    else if (this.now.screen) this.setScreen(null);
    else this.home();
  }

  private settle(): void {
    if (this.fromOrb && !this.now.chat && !this.now.screen && !this.now.stack.length) this.home();
  }
}
