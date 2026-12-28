/**
 * Results open by themselves: a design in the studio, a mission, a scene, the camera question, and (for
 * spoken requests) any result with a viewer. No React here; `followResults` returns its own undo.
 */
import type { ChatStore } from "../chat/store";
import { jobOf, STUDIO_TOOLS } from "../viewer/results";
import type { Workspaces } from "./store";

export function followResults(chat: ChatStore, ws: Workspaces, studioJob: (executionId: string) => Promise<string> = jobOf): () => void {
  let was = chat.getState();
  let chatBefore = false; // the conversation comes back once the camera question is answered
  return chat.subscribe(() => {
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
      if (!STUDIO_TOOLS.has(r.toolId)) ws.open("result", { toolId: r.toolId, executionId: r.executionId }, "voice", { fresh: true });
      else if (now.engineResult?.requestId !== r.requestId) {
        const asked = now.recent?.requestId === r.requestId ? now.recent.content : undefined;
        void studioJob(r.executionId).then((job) => ws.open("studio", { job, asked }, "voice", { fresh: true }), () => undefined);
      }
    }
  });
}
