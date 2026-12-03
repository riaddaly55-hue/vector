import type { CoreState } from "../components/core/EnergyCore";
import type { ChatState, LiveRequest } from "./store";
import type { Phase } from "./types";

/**
 * Energy Core state from real Core lifecycle events (docs/core.md):
 *
 * | Core lifecycle                                          | Energy Core |
 * |---------------------------------------------------------|-------------|
 * | sent (waiting), received, understanding, context_loading | thinking    |
 * | model_selection, executing (no token yet), reasoning,    | processing  |
 * | planning, verifying                                      |             |
 * | executing with tokens arriving (generating)              | responding  |
 * | blocked / failed / incomplete, lost connection, bad token | alert       |
 * | nothing running (completed, cancelled, clarification)     | idle        |
 *
 * `listening` (voice) and `executing` (authorised tool runs) have no backend source yet, so
 * they are never produced here.
 */
const LEVEL: Record<Phase, { state: CoreState; rank: number }> = {
  waiting: { state: "thinking", rank: 1 },
  received: { state: "thinking", rank: 1 },
  understanding: { state: "thinking", rank: 1 },
  context_loading: { state: "thinking", rank: 1 },
  model_selection: { state: "processing", rank: 2 },
  executing: { state: "processing", rank: 2 },
  reasoning: { state: "processing", rank: 2 },
  planning: { state: "processing", rank: 2 },
  verifying: { state: "processing", rank: 2 },
  generating: { state: "responding", rank: 3 },
  completed: { state: "idle", rank: 0 },
  waiting_for_clarification: { state: "idle", rank: 0 },
  blocked: { state: "alert", rank: 0 },
  failed: { state: "alert", rank: 0 },
  cancelled: { state: "idle", rank: 0 },
};

const running = (l: LiveRequest) => !l.outcome;

/** `null` = the chat has nothing to say; the caller falls back to its other sources. */
export function chatCoreState(s: ChatState): CoreState | null {
  const active = s.live.filter(running);
  if (active.some((l) => l.interrupted)) return "alert";
  if (active.length) {
    const top = active.reduce((a, b) => (LEVEL[b.phase].rank > LEVEL[a.phase].rank ? b : a));
    return LEVEL[top.phase].state;
  }
  if (s.alert || s.connection === "auth_failed") return "alert";
  return null;
}
