/**
 * The only things a gesture can do (ADR-0026). A closed allowlist of view actions: opening the modelling
 * workspace and moving, zooming, resetting or playing the model on screen. None of them changes data,
 * approves anything, calls a tool, sends anything, or reaches the operating system or a device. Anything
 * sensitive keeps going through Guardian with an explicit click; a gesture can never be that click.
 *
 * A binding maps a gesture event to an action id. `createRegistry` rejects unknown actions and any action
 * marked sensitive, so a future edit cannot add one by accident without changing this file and its tests.
 */
import type { GestureEvent } from "./gestures";

export type ActionId =
  | "workspace.open_modeling"
  | "model.rotate"
  | "model.zoom"
  | "model.reset"
  | "model.play_pause"
  | "model.select_next";

export interface ActionSpec {
  id: ActionId;
  /** continuous actions receive the drag deltas; discrete ones fire once per event */
  continuous: boolean;
  /** always false: the registry refuses sensitive actions */
  sensitive: false;
  description: string;
}

export const ACTIONS: Readonly<Record<ActionId, ActionSpec>> = Object.freeze({
  "workspace.open_modeling": { id: "workspace.open_modeling", continuous: false, sensitive: false, description: "Open the modelling workspace on the shown model (closes the camera)" },
  "model.rotate": { id: "model.rotate", continuous: true, sensitive: false, description: "Rotate the view of the model" },
  "model.zoom": { id: "model.zoom", continuous: true, sensitive: false, description: "Zoom the view of the model" },
  "model.reset": { id: "model.reset", continuous: false, sensitive: false, description: "Reset the view and the simulation time" },
  "model.play_pause": { id: "model.play_pause", continuous: false, sensitive: false, description: "Pause or resume the motion simulation" },
  "model.select_next": { id: "model.select_next", continuous: false, sensitive: false, description: "Select the next component" },
});

/** Which gesture event triggers an action. `match` is checked against each event. */
export interface Binding {
  on: "drag:pinch" | "drag:two_finger" | "hold:fist" | "hold:point" | "swipe:left" | "swipe:right";
  action: ActionId;
}

export const DEFAULT_BINDINGS: readonly Binding[] = [
  { on: "drag:pinch", action: "model.rotate" },
  { on: "drag:two_finger", action: "model.zoom" },
  { on: "hold:fist", action: "model.play_pause" },
  { on: "swipe:right", action: "model.select_next" },
  { on: "swipe:left", action: "model.reset" },
  { on: "hold:point", action: "workspace.open_modeling" },
];

export class RegistryError extends Error {}

export interface Registry {
  bindings: readonly Binding[];
  actionFor(ev: GestureEvent): ActionId | null;
}

function key(ev: GestureEvent): Binding["on"] | null {
  if (ev.type === "drag") return `drag:${ev.gesture}`;
  if (ev.type === "hold" && (ev.gesture === "fist" || ev.gesture === "point")) return `hold:${ev.gesture}`;
  if (ev.type === "swipe") return `swipe:${ev.direction}`;
  return null;
}

export function createRegistry(bindings: readonly Binding[] = DEFAULT_BINDINGS): Registry {
  const seen = new Set<string>();
  for (const b of bindings) {
    const spec = (ACTIONS as Record<string, ActionSpec | undefined>)[b.action];
    if (!spec) throw new RegistryError(`unknown action: ${b.action}`);
    if (spec.sensitive !== false) throw new RegistryError(`sensitive action refused: ${b.action}`);
    if (seen.has(b.on)) throw new RegistryError(`gesture bound twice: ${b.on}`);
    seen.add(b.on);
  }
  const frozen = Object.freeze(bindings.map((b) => Object.freeze({ ...b })));
  return {
    bindings: frozen,
    actionFor(ev) {
      const k = key(ev);
      return k ? (frozen.find((b) => b.on === k)?.action ?? null) : null;
    },
  };
}

export type Handlers = Partial<{
  "workspace.open_modeling": () => void;
  "model.rotate": (dx: number, dy: number) => void;
  "model.zoom": (dy: number) => void;
  "model.reset": () => void;
  "model.play_pause": () => void;
  "model.select_next": () => void;
}>;

export interface Dispatched { action: ActionId; at: number }

/** Run the action bound to an event, if any. Only in the active mode; the tracker emits nothing else there. */
export function dispatch(reg: Registry, ev: GestureEvent, h: Handlers, now: number): Dispatched | null {
  const action = reg.actionFor(ev);
  if (!action) return null;
  switch (action) {
    case "model.rotate":
      if (ev.type !== "drag" || !h["model.rotate"]) return null;
      h["model.rotate"](ev.dx, ev.dy);
      break;
    case "model.zoom":
      if (ev.type !== "drag" || !h["model.zoom"]) return null;
      h["model.zoom"](ev.dy);
      break;
    default: {
      const fn = h[action] as (() => void) | undefined;
      if (!fn) return null;
      fn();
    }
  }
  return { action, at: now };
}
