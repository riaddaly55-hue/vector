import type { CoreState } from "../orb/states";
import type { ChatState, LiveRequest, RecentRequest } from "./store";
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
 * Mission states (Directive #3 step 1), from the request's plan and outcome, all real events:
 *
 * | Source                                                    | Energy Core        |
 * |-----------------------------------------------------------|--------------------|
 * | lifecycle `planning`, or the plan is being drafted        | planning           |
 * | a plan step is running (`plan.step` state run)            | executing          |
 * | lifecycle `verifying` (checks running)                    | verifying          |
 * | a plan step waits for Guardian approval (live or just     | awaiting_approval  |
 * | finished, until the owner continues it)                   |                    |
 * | finished and its checks passed, for OUTCOME_HOLD_MS        | success            |
 * | finished failed/incomplete or its checks failed, same hold | failure            |
 *
 * A plain answer that nothing checked does not show success. `listening` comes from the voice
 * client in the shell, not from here.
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

/** How long a finished request's outcome (success / failure) shows on the Orb, ms. */
export const OUTCOME_HOLD_MS = 3500;
/** How long a plan paused for approval keeps the Orb waiting if the owner does nothing, ms. */
export const APPROVAL_HOLD_MS = 10 * 60 * 1000;

/** The mission state of one running request, or its lifecycle level when it has none. */
function activeState(l: LiveRequest): CoreState {
  const plan = l.plan;
  if (plan?.status === "awaiting_approval") return "awaiting_approval";
  if (l.phase === "verifying") return "verifying";
  if (plan?.steps.some((st) => st.state === "run")) return "executing";
  if (l.phase === "planning" || plan?.status === "drafting") return "planning";
  return LEVEL[l.phase].state;
}

/** The Orb state a just-finished request still holds at `now`, if any. */
export function recentState(r: RecentRequest | null | undefined, now: number): CoreState | null {
  if (!r) return null;
  const age = now - r.at;
  if (r.plan?.status === "awaiting_approval" && age < APPROVAL_HOLD_MS) return "awaiting_approval";
  if (age >= OUTCOME_HOLD_MS || age < 0) return null;
  // an engine command waiting for Guardian approval (the shell then follows the pending approvals list)
  if (r.cause === "awaiting_approval") return "awaiting_approval";
  // a mission (plan or engine) that failed, or any result whose checks failed; a plain chat request that
  // failed (timeout, provider down) stays an alert, which asks for attention
  const mission = Boolean(r.plan || r.engine);
  const failed = r.outcome === "failed" || r.outcome === "incomplete" || (r.outcome === "blocked" && r.cause === "failed");
  if ((mission && failed) || r.verified === false) return "failure";
  if (r.outcome === "completed" && r.verified === true) return "success";
  return null;
}

/** When the state from `recent` next changes (ms from now), so the shell can re-render then. */
export function recentExpiry(r: RecentRequest | null | undefined, now: number): number | null {
  if (!r) return null;
  const hold = r.plan?.status === "awaiting_approval" ? APPROVAL_HOLD_MS : OUTCOME_HOLD_MS;
  const left = r.at + hold - now;
  return left > 0 ? left : null;
}

/** `null` = the chat has nothing to say; the caller falls back to its other sources. */
export function chatCoreState(s: ChatState, now: number = Date.now()): CoreState | null {
  const active = s.live.filter(running);
  if (active.some((l) => l.interrupted)) return "alert";
  if (active.length) {
    const states = active.map(activeState);
    // a step waiting on the owner outranks everything else that is running
    if (states.includes("awaiting_approval")) return "awaiting_approval";
    const mission = states.find((st) => st === "verifying" || st === "executing" || st === "planning");
    if (mission) return mission;
    const top = active.reduce((a, b) => (LEVEL[b.phase].rank > LEVEL[a.phase].rank ? b : a));
    return LEVEL[top.phase].state;
  }
  if (s.connection === "auth_failed") return "alert";
  const held = recentState(s.recent, now);
  if (held) return held;
  if (s.alert) return "alert";
  return null;
}
