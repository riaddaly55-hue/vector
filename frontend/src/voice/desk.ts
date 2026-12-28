/**
 * What the voice connection means for the interface: spoken requests join the conversation, spoken commands
 * move windows and models, and a question of Guardian is shown with its one-time word. No React here
 * (docs/interface-contract.md); a new interface mounts it with its own stores.
 */
import type { ChatStore } from "../chat/store";
import type { ServerEvent } from "../chat/types";
import { power, type PowerSetting } from "../render3d/power";
import { viewers as allViewers, type Viewers } from "../viewer/control";
import { isView, type Workspaces } from "../workspaces/store";
import type { VoiceClient } from "./client";

export interface ApprovalAsk {
  approvalId: string;
  tool: string;
  risk: string;
  summary: string;
  /** may be answered aloud: "yes" with `word`, or "no" */
  byVoice: boolean;
  word: string | null;
}

type Event = Record<string, unknown> & { type: string };

export class VoiceDesk {
  /** the question waiting for the owner */
  ask: ApprovalAsk | null = null;
  private listeners = new Set<() => void>();

  constructor(
    private readonly chat: ChatStore,
    private readonly ws: Workspaces,
    private readonly client: () => Pick<VoiceClient, "sendContext" | "unable" | "stopAfterSpeech" | "decided">,
    private readonly viewers: Viewers = allViewers,
    private readonly setPower: (mode: PowerSetting) => void = (m) => power.set(m),
  ) {}

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  private show(ask: ApprovalAsk | null): void {
    this.ask = ask;
    for (const fn of [...this.listeners]) fn();
  }

  /** The words about to be spoken are about what is on the screen now. */
  tellContext(): void {
    const studio = this.chat.studio?.() ?? undefined, active = this.chat.getState().activeId ?? undefined, shown = this.ws.top;
    this.client().sendContext({ model_open: this.viewers.open, ...(studio ? { studio } : {}), ...(active ? { conversation_id: active } : {}), ...(shown?.view === "result" ? { showing: String(shown.args.executionId) } : {}) });
  }

  onEvent(ev: Event): void {
    switch (ev.type) {
      case "ready":
      case "vad.start":
        return this.tellContext();
      case "turn.started":
        if (this.chat.getState().connection === "off") this.chat.setEnabled(true); // its answer is stored there
        return this.chat.follow(String(ev.request_id), String(ev.text ?? ""), this.chat.getState().activeId);
      case "ui.command":
        return this.command(String(ev.command), (ev.args ?? {}) as Record<string, unknown>);
      case "approval.ask":
        return this.show({
          approvalId: String(ev.approval_id), tool: String(ev.tool ?? ""), risk: String(ev.risk ?? ""), summary: String(ev.summary ?? ""),
          byVoice: ev.by_voice === true, word: typeof ev.word === "string" ? ev.word : null,
        });
      case "approval.closed":
        return this.show(null);
      default:
        if (ev.source === "voice" && typeof ev.request_id === "string") this.chat.handle(ev as unknown as ServerEvent);
    }
  }

  onClosed(): void {
    this.chat.unfollow();
    this.show(null);
  }

  /** The owner pressed a button of the card and Guardian took it. */
  decided(approve: boolean): void {
    if (!this.ask) return;
    this.client().decided(this.ask.approvalId, approve);
    this.show(null);
  }

  /** One spoken command (backend voice/commands.py lists them all). */
  command(name: string, args: Record<string, unknown>): void {
    const { ws } = this;
    switch (name) {
      case "open":
        if (isView(args.view)) return ws.open(args.view, {}, "voice");
        if (args.view === "dashboard") return ws.wake("voice");
        if (typeof args.screen === "string") return ws.setScreen(args.screen, "voice");
        return this.client().unable();
      case "home": return ws.home();
      case "close":
      case "back": return ws.back();
      case "text.show": return ws.setChat(true, "voice");
      case "text.hide": return ws.setChat(false);
      case "session.sleep": return this.client().stopAfterSpeech();
      case "power.set":
        if (args.mode === "light" || args.mode === "full" || args.mode === "auto") this.setPower(args.mode);
        return;
      default:
        if (/^(view|motion|edit)\./.test(name) && !this.viewers.run(name, args)) this.client().unable();
    }
  }
}
