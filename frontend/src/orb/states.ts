/**
 * The Orb's states, shared with the backend `core.state` event. A state may change only the intensity and
 * timing of the Orb's motion, never its colour, shape or image (docs/orb-identity-and-motion-spec.md, I-7).
 */
export type CoreState =
  | "startup"
  | "idle"
  | "listening"
  | "thinking"
  | "processing"
  | "executing"
  | "responding"
  | "alert"
  | "error";

const STATES: ReadonlySet<string> = new Set([
  "startup", "idle", "listening", "thinking", "processing", "executing", "responding", "alert", "error",
]);

export function toCoreState(value: unknown): CoreState {
  return typeof value === "string" && STATES.has(value) ? (value as CoreState) : "idle";
}
