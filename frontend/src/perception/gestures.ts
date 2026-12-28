/**
 * Hand gestures from the 21 MediaPipe hand landmarks: a rule-based classifier with explicit confidence,
 * temporal confirmation and an activation mode (ADR-0026). Pure functions and small classes, no DOM.
 *
 * Landmarks: 0 wrist; thumb 1-4 (CMC, MCP, IP, tip); index 5-8 (MCP, PIP, DIP, tip); middle 9-12;
 * ring 13-16; pinky 17-20. Finger states use the model's world landmarks (metres, hand-centred) when
 * available, so they do not depend on the distance to the camera.
 *
 * Safety: a single frame never triggers anything. A gesture must be seen in `confirm` of the last
 * `window` frames above `minScore`, actions run only in the "active" mode, which the user enters by holding
 * an open palm (when gestures are enabled at all), and "active" falls back to "armed" after a few seconds
 * without a hand. Gestures can only reach the actions in `actions.ts`, none of which is sensitive.
 */
import type { FingerName, FingerState, Landmark } from "./types";

export type Gesture = "open_palm" | "fist" | "pinch" | "point" | "two_finger";
export const GESTURES: readonly Gesture[] = ["open_palm", "fist", "pinch", "point", "two_finger"];

const FINGERS: [FingerName, number, number, number, number][] = [
  // name, mcp, pip, dip, tip
  ["index", 5, 6, 7, 8],
  ["middle", 9, 10, 11, 12],
  ["ring", 13, 14, 15, 16],
  ["pinky", 17, 18, 19, 20],
];

const O: Landmark = { x: 0, y: 0, z: 0 };
/** landmark `i` (a zero point when missing; callers check the length first) */
export const at = (lm: readonly Landmark[], i: number): Landmark => lm[i] ?? O;

type V = [number, number, number];
const v = (l: Landmark): V => [l.x, l.y, l.z];
const sub = (a: V, b: V): V => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const len = (a: V) => Math.hypot(a[0], a[1], a[2]);
const dist = (a: Landmark, b: Landmark) => len(sub(v(a), v(b)));

/** Angle (degrees) at `b` between b→a and b→c. 180 means straight. */
export function angle(a: Landmark, b: Landmark, c: Landmark): number {
  const u = sub(v(a), v(b));
  const w = sub(v(c), v(b));
  const d = len(u) * len(w);
  if (d === 0) return 180;
  const cos = Math.max(-1, Math.min(1, (u[0] * w[0] + u[1] * w[1] + u[2] * w[2]) / d));
  return (Math.acos(cos) * 180) / Math.PI;
}

export interface FingerReading {
  state: FingerState;
  /** how clearly the finger is extended (1) or curled (0); 0.5 is ambiguous */
  extension: number;
}

/** Extension of one long finger from the bend at PIP and DIP and the tip-to-wrist ratio. */
function longFinger(lm: Landmark[], mcp: number, pip: number, dip: number, tip: number): FingerReading {
  const bend = (angle(at(lm, mcp), at(lm, pip), at(lm, dip)) + angle(at(lm, pip), at(lm, dip), at(lm, tip))) / 2; // 180 straight
  const reach = dist(at(lm, 0), at(lm, tip)) / Math.max(1e-6, dist(at(lm, 0), at(lm, pip))); // > 1 extended
  const a = Math.max(0, Math.min(1, (bend - 100) / 70)); // 100° → 0, 170° → 1
  const r = Math.max(0, Math.min(1, (reach - 0.9) / 0.45)); // 0.9 → 0, 1.35 → 1
  const extension = 0.5 * a + 0.5 * r;
  return { extension, state: extension >= 0.65 ? "extended" : extension <= 0.35 ? "curled" : "unknown" };
}

function thumb(lm: Landmark[]): FingerReading {
  const palm = Math.max(1e-6, dist(at(lm, 0), at(lm, 9)));
  const away = dist(at(lm, 4), at(lm, 5)) / palm; // thumb tip to index MCP, in palm lengths
  const straight = angle(at(lm, 2), at(lm, 3), at(lm, 4));
  const a = Math.max(0, Math.min(1, (straight - 120) / 45));
  const r = Math.max(0, Math.min(1, (away - 0.35) / 0.45));
  const extension = 0.4 * a + 0.6 * r;
  return { extension, state: extension >= 0.6 ? "extended" : extension <= 0.3 ? "curled" : "unknown" };
}

export function fingers(lm: Landmark[]): Record<FingerName, FingerReading> {
  const out = { thumb: thumb(lm) } as Record<FingerName, FingerReading>;
  for (const [name, a, b, c, d] of FINGERS) out[name] = longFinger(lm, a, b, c, d);
  return out;
}

export interface Classification {
  gesture: Gesture | null;
  score: number;
  fingers: Record<FingerName, FingerReading>;
  /** thumb-tip to index-tip distance in palm lengths */
  pinchGap: number;
}

const ext = (f: FingerReading) => f.extension;
const curl = (f: FingerReading) => 1 - f.extension;
const mean = (xs: number[]) => xs.reduce((s, x) => s + x, 0) / xs.length;
const ramp = (x: number, lo: number, hi: number) => Math.max(0, Math.min(1, (x - lo) / (hi - lo)));
/**
 * Every condition a gesture names must hold on its own: the mean of the terms, gated by the weakest one
 * (0 at 0.35, full at 0.6). A hand with three of four fingers right is not the gesture.
 */
const all = (terms: number[]) => mean(terms) * ramp(Math.min(...terms), 0.35, 0.6);

/**
 * The gesture of one hand. `lm` are world landmarks when available (else image landmarks).
 * Returns the best gesture whose score reaches 0.6, or null.
 *
 * Thresholds were set on half of the HaGRID evaluation subjects and checked on the other half
 * (docs/verification/phase-c-day-5-spatial.md):
 * - open palm: the four long fingers extended; the thumb is free (a "stop" palm holds it at ~0.55);
 * - fist: the four curled **and** the thumb not extended (thumbs-up/down are not fists);
 * - pinch: thumb and index tips within ~0.35 palm lengths while the hand is not a fist;
 * - point and two-finger: the named fingers extended, every other long finger curled.
 */
export function classify(lm: Landmark[]): Classification {
  if (lm.length !== 21) return { gesture: null, score: 0, fingers: fingers(Array(21).fill({ x: 0, y: 0, z: 0 })), pinchGap: 1 };
  const f = fingers(lm);
  const palm = Math.max(1e-6, dist(at(lm, 0), at(lm, 9)));
  const pinchGap = dist(at(lm, 4), at(lm, 8)) / palm;
  const pinchClose = ramp(0.55 - pinchGap, 0, 0.2); // ≤ 0.35 → 1, ≥ 0.55 → 0
  const open = Math.max(ext(f.index), ext(f.middle), ext(f.ring), ext(f.pinky)); // not a fist
  const thumbIn = ramp(0.65 - ext(f.thumb), 0, 0.15); // ≤ 0.5 → 1, ≥ 0.65 → 0
  const scores: Record<Gesture, number> = {
    open_palm: all([ext(f.index), ext(f.middle), ext(f.ring), ext(f.pinky)]) * (1 - pinchClose),
    fist: all([curl(f.index), curl(f.middle), curl(f.ring), curl(f.pinky), thumbIn]),
    pinch: pinchClose * ramp(open, 0.35, 0.55),
    point: all([ext(f.index), curl(f.middle), curl(f.ring), curl(f.pinky)]) * (1 - pinchClose),
    two_finger: all([ext(f.index), ext(f.middle), curl(f.ring), curl(f.pinky)]) * (1 - pinchClose),
  };
  let best: Gesture | null = null;
  let score = 0;
  for (const g of GESTURES) {
    if (scores[g] > score) {
      best = g;
      score = scores[g];
    }
  }
  return { gesture: score >= 0.6 ? best : null, score: Math.round(score * 1000) / 1000, fingers: f, pinchGap };
}

/** Roll of the hand in the image plane: wrist → middle MCP, 0° = fingers up, positive clockwise. */
export function roll(image: Landmark[]): number {
  const dx = at(image, 9).x - at(image, 0).x;
  const dy = at(image, 9).y - at(image, 0).y;
  return Math.round((Math.atan2(dx, -dy) * 180) / Math.PI);
}

/** Palm facing from the winding of wrist, index MCP and pinky MCP (in the displayed image), given handedness. */
export function facing(image: Landmark[], handedness: "left" | "right" | "unknown"): "camera" | "away" | "unknown" {
  if (handedness === "unknown") return "unknown";
  const a = at(image, 0), b = at(image, 5), c = at(image, 17);
  const cross = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
  if (Math.abs(cross) < 1e-4) return "unknown";
  const ccw = cross < 0;
  return (handedness === "right") === ccw ? "camera" : "away";
}

// ---- smoothing ---------------------------------------------------------------------------------------------

/** One Euro filter (Casiez et al., 2012): little lag when moving fast, little jitter when still. */
export class OneEuro {
  private x: number | null = null;
  private dx = 0;
  private t = 0;
  // beta is per unit of speed in frame widths per second: 8 lifts the cutoff to ~6 Hz for a hand crossing 60% of
  // the frame in a second (lag ~0.016 of the frame) while a still hand keeps the 1.2 Hz cutoff.
  constructor(private minCutoff = 1.2, private beta = 8, private dCutoff = 1.0) {}

  private static alpha(cutoff: number, dt: number): number {
    const tau = 1 / (2 * Math.PI * cutoff);
    return 1 / (1 + tau / dt);
  }

  filter(value: number, tMs: number): number {
    if (this.x === null) {
      this.x = value;
      this.t = tMs;
      return value;
    }
    const dt = Math.max(1e-3, (tMs - this.t) / 1000);
    this.t = tMs;
    const d = (value - this.x) / dt;
    this.dx += OneEuro.alpha(this.dCutoff, dt) * (d - this.dx);
    const cutoff = this.minCutoff + this.beta * Math.abs(this.dx);
    this.x += OneEuro.alpha(cutoff, dt) * (value - this.x);
    return this.x;
  }

  reset(): void {
    this.x = null;
    this.dx = 0;
  }
}

export class LandmarkSmoother {
  private filters: OneEuro[] = [];
  private f(i: number): OneEuro {
    let f = this.filters[i];
    if (!f) this.filters[i] = f = new OneEuro(this.minCutoff, this.beta);
    return f;
  }
  constructor(private minCutoff = 1.2, private beta = 8) {}
  smooth(lm: Landmark[], tMs: number): Landmark[] {
    if (this.filters.length !== lm.length * 3) this.filters = Array.from({ length: lm.length * 3 }, () => new OneEuro(this.minCutoff, this.beta));
    return lm.map((p, i) => ({
      x: this.f(i * 3).filter(p.x, tMs),
      y: this.f(i * 3 + 1).filter(p.y, tMs),
      z: this.f(i * 3 + 2).filter(p.z, tMs),
    }));
  }
  reset(): void {
    for (const f of this.filters) f.reset();
  }
}

// ---- temporal confirmation, modes and events --------------------------------------------------------------

export type GestureMode = "off" | "armed" | "active";

export type GestureEvent =
  | { type: "mode"; mode: GestureMode }
  | { type: "confirmed"; gesture: Gesture; hand: string }
  | { type: "released"; gesture: Gesture; hand: string }
  | { type: "hold"; gesture: Gesture; hand: string; ms: number }
  | { type: "drag"; gesture: "pinch" | "two_finger"; hand: string; dx: number; dy: number }
  | { type: "swipe"; direction: "left" | "right"; hand: string };

export interface TrackerOptions {
  window: number;
  confirm: number;
  minScore: number;
  /** open palm held this long arms → active */
  activateMs: number;
  /** active → armed after this long without a hand */
  idleMs: number;
  /** hold events for fist and point after this long */
  holdMs: number;
  /** after a hold or swipe fires, the same event is ignored for this long */
  cooldownMs: number;
  /**
   * after a hold fires, it cannot fire again until no hand has shown that gesture for this long, so a
   * fist that flickers in and out of confirmation (or a hand whose left/right id flips) does not toggle
   * the same action repeatedly
   */
  releaseMs: number;
  /** palm displacement (fraction of the frame width) within `swipeMs` that counts as a swipe */
  swipeDistance: number;
  swipeMs: number;
  /** these gestures count at once when seen in `frames` pictures in a row, each with at least `score` */
  fast?: { gestures: readonly Gesture[]; score: number; frames: number };
  /** a hand that shows no known gesture does not keep the active mode alive */
  idleNeedsGesture?: boolean;
}

export const DEFAULT_TRACKER: TrackerOptions = {
  window: 6, confirm: 4, minScore: 0.7, activateMs: 800, idleMs: 8000, holdMs: 1000, cooldownMs: 1200, releaseMs: 600,
  swipeDistance: 0.22, swipeMs: 450,
};

interface HandTrack {
  recent: (Gesture | null)[];
  confirmed: Gesture | null;
  since: number;
  holdFired: boolean;
  last: { x: number; y: number } | null;
  path: { x: number; y: number; t: number }[];
  /** the gesture seen clearly in the last pictures, and in how many */
  sureOf: Gesture | null;
  sure: number;
}

export interface HandFrame {
  /** stable id: "left" / "right" from handedness, else an index */
  id: string;
  gesture: Gesture | null;
  score: number;
  /** palm centre in normalised image coordinates of the displayed (mirrored) frame */
  palm: { x: number; y: number };
  /** pinch point (between the thumb and index tips) in the same coordinates */
  pinch: { x: number; y: number };
  /** repeated from an earlier picture: it proves nothing new */
  stale?: boolean;
}

export class GestureTracker {
  mode: GestureMode = "off";
  private hands = new Map<string, HandTrack>();
  private lastSeen = 0;
  private cooldown = new Map<string, number>();
  /** gesture → last time any hand showed it confirmed, for holds that have fired and not been released */
  private latched = new Map<Gesture, number>();
  /** frames seen and events emitted, for diagnostics and the false-activation measurements */
  stats = { frames: 0, confirmed: 0, actions: 0 };

  constructor(readonly opts: TrackerOptions = DEFAULT_TRACKER) {}

  setMode(mode: GestureMode): GestureEvent[] {
    if (mode === this.mode) return [];
    this.mode = mode;
    if (mode === "off") {
      this.hands.clear();
      this.latched.clear();
    }
    return [{ type: "mode", mode }];
  }

  private cool(key: string, t: number): boolean {
    const until = this.cooldown.get(key) ?? 0;
    if (t < until) return false;
    this.cooldown.set(key, t + this.opts.cooldownMs);
    return true;
  }

  /** Feed one analysed frame. Returns the events it produced (actions only in the active mode). */
  update(frame: HandFrame[], t: number): GestureEvent[] {
    if (this.mode === "off") return [];
    this.stats.frames++;
    const out: GestureEvent[] = [];
    const o = this.opts;
    if (o.idleNeedsGesture ? frame.some((h) => !h.stale && h.gesture && h.score >= o.minScore) : frame.length) this.lastSeen = t;
    else if (this.mode === "active" && t - this.lastSeen > o.idleMs) out.push(...this.setMode("armed"));
    for (const [g, last] of this.latched) if (t - last >= o.releaseMs) this.latched.delete(g);
    const seen = new Set<string>();
    for (const h of frame) {
      seen.add(h.id);
      let tr = this.hands.get(h.id);
      if (!tr) {
        tr = { recent: [], confirmed: null, since: t, holdFired: false, last: null, path: [], sureOf: null, sure: 0 };
        this.hands.set(h.id, tr);
      }
      if (!h.stale) tr.recent.push(h.score >= o.minScore ? h.gesture : null);
      if (!h.stale) tr.sure = h.gesture && h.score >= (o.fast?.score ?? 1) && tr.sureOf === h.gesture ? tr.sure + 1 : 1;
      if (!h.stale) tr.sureOf = h.gesture && h.score >= (o.fast?.score ?? 1) ? h.gesture : null;
      if (tr.recent.length > o.window) tr.recent.shift();
      const votes = new Map<Gesture, number>();
      for (const g of tr.recent) if (g) votes.set(g, (votes.get(g) ?? 0) + 1);
      let winner: Gesture | null = null;
      for (const [g, n] of votes) if (n >= o.confirm) winner = g;
      if (o.fast && tr.sureOf && o.fast.gestures.includes(tr.sureOf) && tr.sure >= o.fast.frames) winner = tr.sureOf;
      if (winner !== tr.confirmed) {
        if (tr.confirmed) out.push({ type: "released", gesture: tr.confirmed, hand: h.id });
        tr.confirmed = winner;
        tr.since = t;
        tr.holdFired = false;
        tr.last = null;
        tr.path = [];
        if (winner) {
          this.stats.confirmed++;
          out.push({ type: "confirmed", gesture: winner, hand: h.id });
        }
      }
      const g = tr.confirmed;
      if (!g) continue;
      if (this.latched.has(g)) this.latched.set(g, t);
      const held = t - tr.since;
      // arming: an open palm held long enough switches armed → active
      if (this.mode === "armed") {
        if (g === "open_palm" && held >= o.activateMs && !tr.holdFired) {
          tr.holdFired = true;
          out.push(...this.setMode("active"));
        }
        continue;
      }
      // active mode: holds, drags and swipes
      if ((g === "fist" || g === "point") && held >= o.holdMs && !tr.holdFired && !this.latched.has(g) && this.cool(`hold:${g}`, t)) {
        tr.holdFired = true;
        this.latched.set(g, t);
        out.push({ type: "hold", gesture: g, hand: h.id, ms: held });
      }
      if (g === "pinch" || g === "two_finger") {
        const p = g === "pinch" ? h.pinch : h.palm;
        if (tr.last) {
          const dx = p.x - tr.last.x;
          const dy = p.y - tr.last.y;
          if (Math.abs(dx) + Math.abs(dy) > 0.002) out.push({ type: "drag", gesture: g, hand: h.id, dx, dy });
        }
        tr.last = { ...p };
      }
      if (g === "open_palm") {
        tr.path.push({ x: h.palm.x, y: h.palm.y, t });
        while ((tr.path[0]?.t ?? t) < t - o.swipeMs) tr.path.shift();
        const first = tr.path[0] ?? { x: h.palm.x, y: h.palm.y, t };
        const dx = h.palm.x - first.x;
        const dy = h.palm.y - first.y;
        if (Math.abs(dx) >= o.swipeDistance && Math.abs(dx) > 2 * Math.abs(dy)) {
          const direction = dx > 0 ? "right" : "left";
          if (this.cool(`swipe:${direction}`, t)) out.push({ type: "swipe", direction, hand: h.id });
          tr.path = [];
        }
      }
    }
    // tracking lost: a hand that disappeared releases its gesture
    for (const [id, tr] of this.hands) {
      if (seen.has(id)) continue;
      if (tr.confirmed) out.push({ type: "released", gesture: tr.confirmed, hand: id });
      this.hands.delete(id);
    }
    return out;
  }
}
