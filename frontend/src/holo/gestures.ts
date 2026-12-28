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

/** A swipe: an open hand that crosses this share of the picture's width in this time. */
const SWIPE = { distance: 0.25, ms: 400 };
/**
 * After a swipe the hand comes back, soon or late: one movement the other way is not a command. It is one
 * again when the hand has come back, was taken down, or has stayed at the new place this long.
 */
const SETTLED_MS = 1800;
const GONE_MS = 600;
/** Pointing: the finger stays within this distance for this long. */
const POINT = { near: 0.035, ms: 600 };
/** Two open hands held up this long give control back; then no open palm counts until the hands were down. */
const LET_GO_MS = 1000;
/** Only a raised hand counts: hands at the face, crossed arms and hands on a desk lie on their side. */
export const MAX_LEAN = 50;
/** Taking control asks for more: upright, and as near as a person at a desk (about 1.2 m at most). */
export const WAKE_LEAN = 35;
export const WAKE_SIZE = 0.09;
/** A fast hand is lost for a picture or two when few are read a second: until then it counts as still there. */
const GAP_MS = 260;
const clamp = (x: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, x));

interface Palm { path: { x: number; y: number; t: number }[]; away: { direction: "left" | "right"; from: number } | null; rest: { x: number; t: number }; seen: number }

export class HoloGestures {
  readonly tracker = new GestureTracker({
    ...DEFAULT_TRACKER, holdMs: Infinity, swipeDistance: Infinity, idleNeedsGesture: true, fast: { gestures: ["pinch", "fist"], score: 0.85, frames: 2 },
  });
  private held = new Map<string, Gesture>();
  private fist: { x: number; y: number; ids: string } | null = null;
  private pair: { d: number; a: number } | null = null;
  /** both hands pinched: when one lets go first, the other must not turn what was just placed */
  private paired = false;
  private last = new Map<string, { hand: HoloHand; t: number }>();
  private palms = new Map<string, Palm>();
  private points = new Map<string, { x: number; y: number; t: number; said: boolean }>();
  private bothSince: number | null = null;
  /** control was given back: when an open palm was last seen since */
  private letGo: number | null = null;

  get mode(): GestureMode {
    return this.tracker.mode;
  }

  /** The confirmed gesture of each hand, for the display. */
  get showing(): ReadonlyMap<string, Gesture> {
    return this.held;
  }

  private forget(): void {
    this.fist = this.pair = this.bothSince = null;
    this.paired = false;
    this.palms.clear();
    this.points.clear();
  }

  setOn(on: boolean): HoloCommand[] {
    this.held.clear();
    this.last.clear();
    this.letGo = null;
    this.forget();
    return this.tracker.setMode(on ? "armed" : "off").map((e) => ({ type: "mode", mode: (e as { mode: GestureMode }).mode }));
  }

  /** `aspect`: width / height of the picture, so that distances are true. */
  update(seen: HoloHand[], t: number, aspect = 4 / 3): HoloCommand[] {
    const awake = this.mode === "active";
    if (this.letGo !== null) {
      if (seen.some((h) => h.gesture === "open_palm")) this.letGo = t;
      else if (t - this.letGo > GONE_MS) this.letGo = null;
    }
    // too far away or lying on its side: not meant for the hologram
    const counts = (h: HoloHand) => h.lean <= (awake ? MAX_LEAN : WAKE_LEAN) && h.size >= WAKE_SIZE * (awake ? 0.8 : 1) && !(this.letGo !== null && h.gesture === "open_palm");
    const now = seen.map((h) => (counts(h) ? h : { ...h, gesture: null, score: 0 }));
    const hands = [...now];
    for (const h of now) this.last.set(h.id, { hand: h, t });
    for (const [id, l] of this.last) {
      if (t - l.t > GAP_MS) this.last.delete(id);
      else if (l.t !== t && awake) hands.push({ ...l.hand, stale: true });
    }
    const out: HoloCommand[] = [];
    const events = this.tracker.update(hands, t);
    for (const e of events) {
      if (e.type === "mode") out.push({ type: "mode", mode: e.mode });
      else if (e.type === "confirmed") this.held.set(e.hand, e.gesture);
      else if (e.type === "released") this.held.delete(e.hand);
    }
    if (this.mode !== "active") {
      this.forget();
      return out;
    }
    /** the hands of this picture that show a gesture now and have shown it long enough */
    const doing = (g: Gesture) => now.filter((h) => h.gesture === g && this.held.get(h.id) === g);
    const open = doing("open_palm");
    if (open.length === 2) {
      this.bothSince ??= t;
      if (t - this.bothSince >= LET_GO_MS) {
        this.forget();
        this.letGo = t;
        this.held.clear();
        this.last.clear();
        this.tracker.setMode("off"); // forgets the hands it holds
        this.tracker.setMode("armed");
        return [...out, { type: "mode", mode: "armed" }];
      }
    } else if (now.length === 2 || open.length === 0) this.bothSince = null;

    const pinching = doing("pinch");
    if (pinching.length === 2) {
      const [p, q] = [...pinching].sort((a, b) => a.pinch.x - b.pinch.x) as [HoloHand, HoloHand];
      const dx = (q.pinch.x - p.pinch.x) * aspect, dy = q.pinch.y - p.pinch.y;
      const is = { d: Math.max(0.02, Math.hypot(dx, dy)), a: Math.atan2(dy, dx) };
      if (this.pair) out.push({ type: "scale", factor: clamp(is.d / this.pair.d, 0.8, 1.25), roll: clamp(is.a - this.pair.a, -0.4, 0.4) });
      this.pair = is;
      this.paired = true;
    } else {
      this.pair = null;
      if (!hands.some((h) => h.gesture === "pinch" && this.held.get(h.id) === "pinch")) this.paired = false;
    }
    // two fists carry together: their middle moves it
    const fists = doing("fist");
    if (fists.length) {
      const is = { x: 0, y: 0, ids: fists.map((h) => h.id).sort().join() };
      for (const h of fists) {
        is.x += h.palm.x / fists.length;
        is.y += h.palm.y / fists.length;
      }
      if (this.fist?.ids === is.ids) out.push({ type: "carry", dx: is.x - this.fist.x, dy: is.y - this.fist.y });
      this.fist = is;
    } else if (!hands.some((h) => h.gesture === "fist" && this.held.get(h.id) === "fist")) this.fist = null;

    for (const e of events) {
      // while a hand changes from one gesture to the next it moves nothing
      if (e.type !== "drag" || now.find((h) => h.id === e.hand)?.gesture !== e.gesture) continue;
      if (e.gesture === "two_finger") out.push({ type: "scrub", dx: e.dx });
      else if (pinching.length === 1 && !this.paired) out.push({ type: "turn", dx: e.dx, dy: e.dy });
    }
    const pointing = doing("point");
    for (const id of [...this.points.keys()]) if (this.held.get(id) !== "point") this.points.delete(id);
    for (const h of pointing) {
      const p = this.points.get(h.id);
      if (!p || Math.hypot((h.tip.x - p.x) * aspect, h.tip.y - p.y) > POINT.near) this.points.set(h.id, { ...h.tip, t, said: false });
      else if (!p.said && t - p.t >= POINT.ms) {
        p.said = true;
        out.push({ type: "select", x: h.tip.x, y: h.tip.y });
      }
    }
    if (open.length === 1) out.push(...this.swipe(open[0]!, t));
    for (const [id, p] of this.palms) if (t - p.seen > GONE_MS) this.palms.delete(id);
    return out;
  }

  private swipe(h: HoloHand, t: number): HoloCommand[] {
    const x = h.palm.x, y = h.palm.y;
    let p = this.palms.get(h.id);
    if (!p) this.palms.set(h.id, (p = { path: [], away: null, rest: { x, t }, seen: t }));
    p.seen = t;
    if (Math.abs(x - p.rest.x) > 0.06) p.rest = { x, t };
    if (p.away && (t - p.rest.t >= SETTLED_MS || Math.abs(x - p.away.from) < 0.1)) p.away = null;
    p.path.push({ x, y, t });
    while (p.path[0]!.t < t - SWIPE.ms) p.path.shift();
    const first = p.path[0]!;
    const dx = x - first.x;
    if (Math.abs(dx) < SWIPE.distance || Math.abs(dx) <= 2 * Math.abs(y - first.y)) return [];
    const direction = dx > 0 ? "right" : "left";
    const back = p.away && p.away.direction !== direction;
    p.away = back ? null : { direction, from: first.x };
    p.path = [];
    return back ? [] : [{ type: direction === "right" ? "explode" : "reset" }];
  }
}
