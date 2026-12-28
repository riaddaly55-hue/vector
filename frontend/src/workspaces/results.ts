/**
 * Results open by themselves: a design in the studio, a mission, a scene, the camera question, and (for
 * spoken requests) any result with a viewer. No React here; `followResults` returns its own undo.
 */
import type { ChatStore } from "../chat/store";
import { jobOf, STUDIO_TOOLS } from "../viewer/results";
import { viewers as allViewers, type Viewers } from "../viewer/control";
import type { Workspaces } from "./store";

/** "Undo" and "redo" on a result: the runs of the same tool before and after it. Nothing is calculated again. */
class ResultHistory {
  private past: string[] = [];
  private future: string[] = [];
  private tool = "";
  private off: (() => void) | null = null;
  constructor(private ws: Workspaces, private viewers: Viewers) {}

  private get now(): string | undefined { return this.ws.top?.view === "result" ? String(this.ws.top.args.executionId) : undefined; }
  private put(executionId: string): void {
    this.ws.open("result", { toolId: this.tool, executionId }, "voice", { fresh: true });
    this.release();
    const step = (from: string[], to: string[]) => () => {
      const next = from.pop(), now = this.now;
      if (next === undefined || now === undefined) return;
      to.push(now);
      this.put(next);
    };
    this.off = this.viewers.register({
      alive: () => this.now !== undefined,
      ...(this.past.length ? { undo: step(this.past, this.future) } : {}),
      ...(this.future.length ? { redo: step(this.future, this.past) } : {}),
    });
  }
  show(tool: string, executionId: string): void {
    const now = this.now;
    if (tool !== this.tool || now === undefined) this.past = [];
    else if (now !== executionId) this.past.push(now);
    this.future = [];
    this.tool = tool;
    this.put(executionId);
  }
  release(): void { this.off?.(); this.off = null; }
}

export function followResults(chat: ChatStore, ws: Workspaces, studioJob: (executionId: string) => Promise<string> = jobOf, viewers: Viewers = allViewers): () => void {
  const history = new ResultHistory(ws, viewers);
  let was = chat.getState();
  let chatBefore = false; // the conversation comes back once the camera question is answered
  const stop = chat.subscribe(() => {
    const now = chat.getState(), before = was;
    was = now;
    const by = (id: string) => (now.live.find((l) => l.requestId === id)?.spoken ? "voice" as const : "command" as const);
    if (now.engineResult && now.engineResult !== before.engineResult && STUDIO_TOOLS.has(now.engineResult.toolId))
      ws.open("studio", { job: now.engineResult.job, asked: now.engineResult.asked }, by(now.engineResult.requestId), { fresh: true });
    if (now.scene && now.scene !== before.scene) ws.open("modeling", { sceneId: now.scene.sceneId }, by(now.scene.requestId));
    if (now.mission && now.mission !== before.mission)
      ws.open("missions", { missionId: now.mission.missionId, planId: now.mission.planId ?? null }, by(now.mission.requestId));
    if (now.perceptionRequest && now.perceptionRequest !== before.perceptionRequest) {
      chatBefore = ws.state.chat;
      ws.open("spatial", {}, by(now.perceptionRequest.requestId));
    }
    if (!now.perceptionRequest && before.perceptionRequest && chatBefore) {
      chatBefore = false;
      ws.setChat(true);
    }
    const r = now.result;
    if (r && r !== before.result) {
      if (!STUDIO_TOOLS.has(r.toolId)) history.show(r.toolId, r.executionId);
      else if (now.engineResult?.requestId !== r.requestId) {
        const asked = now.recent?.requestId === r.requestId ? now.recent.content : undefined;
        void studioJob(r.executionId).then((job) => ws.open("studio", { job, asked }, "voice", { fresh: true }), () => undefined);
      }
    }
  });
  return () => { stop(); history.release(); };
}
