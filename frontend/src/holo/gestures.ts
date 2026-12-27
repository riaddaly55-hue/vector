/**
 * What hands do to the hologram (Directive #5 item G). Pure: tracked hands in, commands out.
 *
 * The rule-based classifier, the confirmation over several frames and the modes are those of the
 * perception package (`GestureTracker`): nothing happens until an open palm was held, and nothing after
 * eight seconds without a hand. The commands below are the whole list of what a gesture can do: they move
 * the picture. None of them changes a design, sends anything, approves anything or reaches a tool.
 */
import { DEFAULT_TRACKER, GestureTracker, type Gesture, type GestureMode, type HandFrame } from "../perception/gestures";

export type HoloCommand =
  | { type: "mode"; mode: GestureMode }
  | { type: "turn"; dx: number; dy: number }
  | { type: "scale"; factor: number; roll: number }
  | { type: "carry"; dx: number; dy: number }
  | { type: "scrub"; dx: number }
  | { type: "select"; x: number; y: number }
  | { type: "explode" }
  | { type: "reset" };

export const COMMANDS: readonly HoloCommand["type"][] = ["mode", "turn", "scale", "carry", "scrub", "select", "explode", "reset"];

export interface HoloHand extends HandFrame {
  /** tip of the index finger, normalised coordinates of the displayed picture */
  tip: { x: number; y: number };
  /** how far the hand (wrist to middle knuckle) leans from pointing up, degrees */
  lean: number;
  /** wrist to middle knuckle, share of the picture height */
  size: number;
}

/** After a swipe the hand comes back: the opposite swipe is ignored for this long. */
const RETURN_MS = 1000;
/** Only a raised hand counts: hands at the face, crossed arms and hands on a desk lie on their side. */
export const MAX_LEAN = 50;
/** Taking control asks for more: upright, and as near as a person at a desk (about 1.2 m at most). */
export const WAKE_LEAN = 35;
export const WAKE_SIZE = 0.09;
/** A fast hand is lost for a picture or two when few are read a second: until then it counts as still there. */
const GAP_MS = 260;
const clamp = (x: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, x));

export class HoloGestures {
  readonly tracker = new GestureTracker({ ...DEFAULT_TRACKER, holdMs: 600, swipeMs: 600, swipeDistance: 0.25 });
  private held = new Map<string, Gesture>();
  private fists = new Map<string, { x: number; y: number }>();
  private pair: { d: number; a: number } | null = null;
  /** both hands pinched: when one lets go first, the other must not turn what was just placed */
  private paired = false;
  private last = new Map<string, { hand: HoloHand; t: number }>();
  private swiped = { direction: "", at: -Infinity };

  get mode(): GestureMode {
    return this.tracker.mode;
  }

  /** The confirmed gesture of each hand, for the display. */
  get showing(): ReadonlyMap<string, Gesture> {
    return this.held;
  }

  setOn(on: boolean): HoloCommand[] {
    this.held.clear();
    this.fists.clear();
    this.last.clear();
    this.pair = null;
    return this.tracker.setMode(on ? "armed" : "off").map((e) => ({ type: "mode", mode: (e as { mode: GestureMode }).mode }));
  }

  /** `aspect`: width / height of the picture, so that distances are true. */
  update(seen: HoloHand[], t: number, aspect = 4 / 3): HoloCommand[] {
    const awake = this.mode === "active";
    const hands = seen.map((h) => (h.lean > (awake ? MAX_LEAN : WAKE_LEAN) || (!awake && h.size < WAKE_SIZE) ? { ...h, gesture: null, score: 0 } : h));
    for (const h of hands) this.last.set(h.id, { hand: h, t });
    for (const [id, l] of this.last) {
      if (t - l.t > GAP_MS) this.last.delete(id);
      else if (l.t !== t && awake) hands.push(l.hand);
    }
    const out: HoloCommand[] = [];
    const events = this.tracker.update(hands, t);
    for (const e of events) {
      if (e.type === "mode") out.push({ type: "mode", mode: e.mode });
      else if (e.type === "confirmed") this.held.set(e.hand, e.gesture);
      else if (e.type === "released") this.held.delete(e.hand);
    }
    if (this.mode !== "active") {
      this.fists.clear();
      this.pair = null;
      return out;
    }
    // while a hand changes from one gesture to the next it moves nothing
    const pinching = hands.filter((h) => this.held.get(h.id) === "pinch" && h.gesture === "pinch");
    if (pinching.length === 2 && pinching.every((h) => this.last.get(h.id)?.t === t)) {
      const [p, q] = [...pinching].sort((a, b) => a.pinch.x - b.pinch.x) as [HoloHand, HoloHand];
      const dx = (q.pinch.x - p.pinch.x) * aspect, dy = q.pinch.y - p.pinch.y;
      const now = { d: Math.max(0.02, Math.hypot(dx, dy)), a: Math.atan2(dy, dx) };
      if (this.pair) out.push({ type: "scale", factor: clamp(now.d / this.pair.d, 0.8, 1.25), roll: clamp(now.a - this.pair.a, -0.4, 0.4) });
      this.pair = now;
      this.paired = true;
    } else {
      this.pair = null;
      if (!pinching.length) this.paired = false;
    }
    for (const h of hands) {
      if (this.held.get(h.id) !== "fist" || h.gesture !== "fist") {
        this.fists.delete(h.id);
        continue;
      }
      const last = this.fists.get(h.id);
      if (last) out.push({ type: "carry", dx: h.palm.x - last.x, dy: h.palm.y - last.y });
      this.fists.set(h.id, { ...h.palm });
    }
    for (const e of events) {
      if (e.type === "drag" && e.gesture === "pinch" && pinching.length === 1 && !this.paired) out.push({ type: "turn", dx: e.dx, dy: e.dy });
      else if (e.type === "drag" && e.gesture === "two_finger") out.push({ type: "scrub", dx: e.dx });
      else if (e.type === "hold" && e.gesture === "point") {
        const h = hands.find((x) => x.id === e.hand);
        if (h) out.push({ type: "select", x: h.tip.x, y: h.tip.y });
      } else if (e.type === "swipe") {
        if (e.direction !== this.swiped.direction && t - this.swiped.at < RETURN_MS) continue;
        this.swiped = { direction: e.direction, at: t };
        out.push({ type: e.direction === "right" ? "explode" : "reset" });
      }
    }
    return out;
  }
}
