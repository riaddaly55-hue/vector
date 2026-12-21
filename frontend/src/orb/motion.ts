/**
 * The Orb's motion model (docs/design/vector-motion-system.md §3; reference: docs/orb-identity-and-motion-spec.md
 * §5-6, measured on `orb-motion-reference-416x368.mp4`). Pure functions: given the motion time, the cycle's
 * integrated phase, the smoothed activity and the active impulses, they return the parameters that the
 * renderer's motion shader reads. Nothing here touches the DOM, so every rule is unit-tested.
 *
 * What moves, and how (the fields themselves are in ./fields.ts):
 * - The art's own structures move, by the displacement fields measured on the clip. The inner body (core,
 *   filaments, internal circles) drifts right and swirls clockwise; the shell (middle rings, outer ribs)
 *   sweeps counter-clockwise on the left limb, faster towards the rim. An image-derived layer map
 *   (ORB_LAYER_MAP) blends the two fields into one continuous warp, so layers never tear apart and nothing
 *   new is drawn.
 * - Idle is a cycle of the clip's length, 2.34 s: the exact art for one clip frame (the dwell), then the
 *   clip's phases A to C as one forward stroke (1.62 s, with its measured slowdown and re-acceleration), then
 *   a return to the exact art (0.66 s). Nothing accumulates from one cycle to the next. The states change how
 *   fast the cycle's clock runs, never how far anything moves.
 * - The burst is the clip's phase D: the shell whips counter-clockwise with motion blur while the whole Orb
 *   grows by 8.8 % and comes back; then everything returns to exactly 0. While it plays, the idle cycle's
 *   clock holds, so a burst has the same shape whatever the cycle was doing.
 * - Light: the clip's own luminous breathing through the stroke, a faint glow, pulse fronts of light along
 *   the circuitry, and a twinkle of the art's own particles. All of it scales the art's own colours, so
 *   black stays black and no colour is introduced. Every light term is 0 in the dwell.
 * - Whenever every term is exactly 0 (the dwell of each cycle without an impulse, the first frame, the QA
 *   still `?still=0`, reduced motion and the static tier) the parameters are IDENTITY_UNIFORMS and the
 *   renderer draws the official art, pixel for pixel.
 */
import {
  BURST_GROWTH, BURST_LIGHT, CLIP_CORE_VALUE, CLIP_FPS, CLIP_SHELL_PROFILE, CLIP_SHELL_VALUE, INNER_PROFILE, SHELL_DIP,
} from "./fields";
import type { CoreState } from "./states";

/** Quality tiers (Settings > Appearance > Core style; "auto" adapts at run time). */
export type QualityTier = "ultra" | "balanced" | "low" | "static";

export interface TierSpec {
  /** frames per second the loop aims for (0 = no loop: the exact art) */
  fps: number;
  /** Catmull-Rom resampling of the art, which keeps the fine circuitry crisp (false: one bilinear tap) */
  sharp: boolean;
  /** taps of the burst's motion blur (1 = none) */
  blur: number;
  /**
   * reads of the motion field that invert the warp: 4 put every pixel within 0.15 px of its exact source at
   * the end of the stroke (the farthest point), 3 within 0.42 px
   */
  iterations: number;
  /** the art's own particles twinkle */
  twinkle: boolean;
  /** the wide outer glow (the small inner glow is kept on every animated tier) */
  halo: boolean;
}

export const TIERS: Record<QualityTier, TierSpec> = {
  ultra: { fps: 60, sharp: true, blur: 5, iterations: 4, twinkle: true, halo: true },
  balanced: { fps: 30, sharp: true, blur: 3, iterations: 3, twinkle: true, halo: true },
  low: { fps: 30, sharp: false, blur: 1, iterations: 3, twinkle: false, halo: false },
  static: { fps: 0, sharp: false, blur: 1, iterations: 0, twinkle: false, halo: false },
};

/** Activity multipliers, smoothed by the controller toward the target of the current state. */
export interface Activity {
  /** speed of the cycle's clock (1 = the reference clip); the distance anything moves never changes */
  flow: number;
  /** core emphasis: the core brightens by 2 % per unit above 1 */
  core: number;
  /** depth of the luminous breathing and of the particles' twinkle */
  energy: number;
  /** brightness offset added to 1 (-0.1 = 10 % dimmer) */
  gain: number;
  /** glow strength */
  glow: number;
}

export const IDLE_ACTIVITY: Activity = { flow: 1, core: 1, energy: 1, gain: 0, glow: 1 };

/**
 * State table (spec §8, extended by the motion system). The Orb never changes colour: an alert is a burst and
 * an error is slower and dimmer, never red. `level` (0..1) is a real microphone or speech level when one exists.
 */
export function stateActivity(state: CoreState, level = 0): Activity {
  const l = Math.max(0, Math.min(1, level));
  switch (state) {
    case "listening":
      return { flow: 1.15, core: 1.1, energy: 1.15 + 0.25 * l, gain: 0.02 + 0.04 * l, glow: 1.2 };
    case "thinking":
    case "processing":
    case "planning":
      return { flow: 1.6, core: 1.8, energy: 1.35, gain: 0.02, glow: 1.25 };
    case "executing":
      return { flow: 1.3, core: 1.2, energy: 1.2, gain: 0.01, glow: 1.15 };
    case "responding":
      return { flow: 1.2, core: 1.3, energy: 1.2 + 0.3 * l, gain: 0.02 + 0.05 * l, glow: 1.3 };
    case "verifying":
      // a steadier, brighter-cored pace than planning: the checks are running
      return { flow: 1.25, core: 1.5, energy: 1.15, gain: 0.03, glow: 1.35 };
    case "awaiting_approval":
      // slowed and held, waiting on the owner; brightness unchanged (never a colour)
      return { flow: 0.75, core: 1.15, energy: 0.9, gain: 0.01, glow: 1.1 };
    case "success":
      return { flow: 1.0, core: 1.5, energy: 1.25, gain: 0.05, glow: 1.45 };
    case "failure":
      return { flow: 0.6, core: 0.7, energy: 0.8, gain: -0.06, glow: 0.85 };
    case "alert":
      return { flow: 1.1, core: 1.1, energy: 1.1, gain: 0, glow: 1.1 };
    case "error":
      return { flow: 0.4, core: 0.4, energy: 0.6, gain: -0.1, glow: 0.7 };
    default:
      return { ...IDLE_ACTIVITY };
  }
}

/** Moves `a` toward `b` with time constant `tau` seconds (frame-rate independent). */
export function approach(a: Activity, b: Activity, dt: number, tau = 0.6): Activity {
  const k = dt <= 0 ? 0 : 1 - Math.exp(-dt / tau);
  return {
    flow: a.flow + (b.flow - a.flow) * k,
    core: a.core + (b.core - a.core) * k,
    energy: a.energy + (b.energy - a.energy) * k,
    gain: a.gain + (b.gain - a.gain) * k,
    glow: a.glow + (b.glow - a.glow) * k,
  };
}

const DEG = Math.PI / 180;
const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
const smooth = (e0: number, e1: number, x: number) => {
  const t = clamp01((x - e0) / (e1 - e0));
  return t * t * (3 - 2 * t);
};
/** Piecewise-linear interpolation through (xs, ys), constant beyond the ends. */
function interp(xs: readonly number[], ys: readonly number[], x: number): number {
  if (x <= xs[0]!) return ys[0]!;
  for (let i = 1; i < xs.length; i++) {
    if (x <= xs[i]!) {
      const x0 = xs[i - 1]!;
      return ys[i - 1]! + ((ys[i]! - ys[i - 1]!) * (x - x0)) / (xs[i]! - x0);
    }
  }
  return ys[ys.length - 1]!;
}
/** 1-2-1 smoothing that keeps the end values. */
function smooth3(a: readonly number[]): number[] {
  return a.map((v, i) => (i === 0 || i === a.length - 1 ? v : (a[i - 1]! + 2 * v + a[i + 1]!) / 4));
}

// ---- the idle cycle -------------------------------------------------------------------------------------

/** The idle cycle, s: the clip's length, split into the dwell (exact art), the forward stroke and the return. */
export const CYCLE = { period: 2.34, dwell: 0.06, stroke: 1.62, ease: 0.1, light: 0.3 } as const;
/** Time of the return to the exact art, s. */
export const RETURN_S = CYCLE.period - CYCLE.dwell - CYCLE.stroke;

/** Ease of the stroke's speed at both ends, so the motion starts and stops without a jolt. */
const strokeEase = (x: number) => smooth(0, 1, Math.min(x, CYCLE.stroke - x) / CYCLE.ease);

/**
 * Knots of the shell's speed through the stroke: the clip's profile (frames 3-29), smoothed, normalised to
 * the phase-A mean and with SHELL_DIP of the phase-B slowdown. The flow between clip frames k-1 and k sits at
 * stroke time (k - 2.5) / fps, the stroke starting at clip frame 2.
 */
function shellKnots(): { t: number[]; v: number[] } {
  const s = smooth3(CLIP_SHELL_PROFILE);
  const meanA = s.slice(0, 12).reduce((a, b) => a + b, 0) / 12;
  const v = s.map((x) => 1 - (1 - x / meanA) * SHELL_DIP);
  const t = v.map((_, i) => (i + 3 - 2.5) / CLIP_FPS);
  return { t: [0, ...t, CYCLE.stroke], v: [v[0]!, ...v, v[v.length - 1]!] };
}

const STEP = 0.001;
/** Displacement of a stroke (s at phase-A speed) every STEP s: the integral of its eased speed profile. */
function strokeTable(t: readonly number[], v: readonly number[]): Float64Array {
  const n = Math.round(CYCLE.stroke / STEP);
  const out = new Float64Array(n + 1);
  let prev = interp(t, v, 0) * strokeEase(0);
  for (let i = 1; i <= n; i++) {
    const x = i * STEP;
    const cur = interp(t, v, x) * strokeEase(x);
    out[i] = out[i - 1]! + ((prev + cur) / 2) * STEP;
    prev = cur;
  }
  return out;
}

const SHELL_KNOTS = shellKnots();
const SHELL_STROKE = strokeTable(SHELL_KNOTS.t, SHELL_KNOTS.v);
const INNER_STROKE = strokeTable(INNER_PROFILE.t, INNER_PROFILE.v);
/** Largest displacement of each stroke, s at phase-A speed (reached at the end of the forward stroke). */
export const STROKE_MAX = { shell: SHELL_STROKE[SHELL_STROKE.length - 1]!, inner: INNER_STROKE[INNER_STROKE.length - 1]! };

function lookup(table: Float64Array, x: number): number {
  const f = clamp01(x / CYCLE.stroke) * (table.length - 1);
  const i = Math.min(table.length - 2, Math.floor(f));
  return table[i]! + (table[i + 1]! - table[i]!) * (f - i);
}

/**
 * Where the strokes are at cycle time tau (s, in [0, period)): the displacement of the shell and inner fields,
 * in seconds of phase-A motion. 0 in the dwell and at the cycle's end, so every cycle starts from the art.
 */
export function cycleMotion(tau: number): { shell: number; inner: number } {
  if (tau < CYCLE.dwell) return { shell: 0, inner: 0 };
  const ts = tau - CYCLE.dwell;
  if (ts <= CYCLE.stroke) return { shell: lookup(SHELL_STROKE, ts), inner: lookup(INNER_STROKE, ts) };
  const k = (1 + Math.cos(Math.PI * clamp01((ts - CYCLE.stroke) / RETURN_S))) / 2;
  return { shell: STROKE_MAX.shell * k, inner: STROKE_MAX.inner * k };
}

/**
 * The clip's luminous breathing at cycle time tau: core and shell brightness through the stroke (frame k
 * shown at stroke time (k - 2) / fps), eased back to 1 in the return; exactly 1 in the dwell.
 */
export function lightAt(tau: number): [number, number] {
  if (tau < CYCLE.dwell) return [1, 1];
  const ts = tau - CYCLE.dwell;
  const t = CLIP_CORE_VALUE.map((_, i) => (i + 3 - 2) / CLIP_FPS);
  const c = smooth3(CLIP_CORE_VALUE);
  const s = smooth3(CLIP_SHELL_VALUE);
  const tt = [0, ...t, CYCLE.stroke];
  const cc = [1, ...c, c[c.length - 1]!];
  const ss = [1, ...s, s[s.length - 1]!];
  if (ts <= CYCLE.stroke) return [interp(tt, cc, ts), interp(tt, ss, ts)];
  const k = (1 + Math.cos(Math.PI * clamp01((ts - CYCLE.stroke) / RETURN_S))) / 2;
  return [1 + (cc[cc.length - 1]! - 1) * k, 1 + (ss[ss.length - 1]! - 1) * k];
}

/** Envelope of the cycle's light (state gain, glow, twinkle): 0 in the dwell, eased in and out over 0.3 s. */
export function cycleEnvelope(tau: number): number {
  if (tau < CYCLE.dwell) return 0;
  return smooth(CYCLE.dwell, CYCLE.dwell + CYCLE.light, tau) * (1 - smooth(CYCLE.period - CYCLE.light, CYCLE.period, tau));
}

/** Cycle time (s) and cycle number of an integrated phase (cycles). */
export function cycleTime(phase: number): { tau: number; n: number } {
  const n = Math.floor(phase);
  return { tau: Math.min(CYCLE.period, Math.max(0, (phase - n) * CYCLE.period)), n };
}

// ---- impulses -----------------------------------------------------------------------------------------

/** One-off events the Orb answers. */
export type ImpulseKind = "wake" | "burst" | "pulse" | "dim";

export interface Impulse {
  kind: ImpulseKind;
  /** motion time it started, s */
  at: number;
  /** 0..1 */
  strength: number;
}

/**
 * The burst, measured on the clip's phase D (frames 30-39) by following the shell from frame to frame in 30-degree
 * sectors (docs/verification/phase-c-day-2-1-motion-fidelity.md, "The burst"):
 * - only the outermost rib layer moves (0.95-1.10 R); the gold ring inside it (0.72-0.85 R), the rings, the
 *   filaments and the core stay where they are: `band` starts the turn at 0.84 R and makes it full by 0.95 R;
 * - only its lower left turns, counter-clockwise: by frame 38 the arc from 120 to 180 degrees (screen angles,
 *   y down) has turned by 65-67 degrees, 90 and 210 degrees by 34-35, 60 degrees by 22, while 0-30 and 240-330
 *   degrees stay still. The pattern ((1 + cos(θ - peak)) / 2)^2 (`burstPattern`) is 1 at 150 degrees, 0.87 at
 *   120 and 180, 0.56 at 90 and 210, 0.25 at 60 and 240 and under 0.07 from 270 to 30 degrees;
 * - its speed rises in 0.15 s to `spin` (rad/s at the pattern's peak: 9.6 degrees per frame of the clip, whose
 *   own frame steps are 10-13.6 degrees), holds 0.3 s and eases off over 0.2 s: 1.33 rad in all (the clip has
 *   turned 1.13 rad by frame 38 and is still turning at its last frame);
 * - the clip ends while the turn is still fast (it loops to its first frame), so it shows no way back. Here the
 *   turn comes back gently over `ret` s at a quarter of the peak speed, so that it ends exactly where it started.
 *   The turn is capped at `max` (rad at the pattern's peak): the steepest slope of the pattern is 0.65 per rad,
 *   so the band's angular map keeps a slope of at least 1 - 0.65 max = 0.12 and never folds, even when bursts
 *   overlap;
 * - the motion blur integrates the turn over `shutter` s;
 * - the idle cycle's clock holds while a burst plays, easing in over `holdIn` and out over `holdOut`.
 * The growth is uniform, 8.8 % (./fields.ts BURST_GROWTH), as specified.
 */
export const BURST = {
  delay: 0.03,
  rise: 0.15,
  hold: 0.3,
  fall: 0.2,
  ret: 2.4,
  ramp: 0.4,
  spin: 2.8,
  max: 1.36,
  peak: 150 * DEG,
  band: [0.84, 0.95] as readonly [number, number],
  shutter: 1 / 30,
  holdIn: 0.08,
  holdOut: 0.3,
} as const;

/** How much of the burst's turn the outer band takes at screen angle θ (rad, y down): 1 at BURST.peak, 0 opposite. */
export function burstPattern(theta: number): number {
  const c = 0.5 + 0.5 * Math.cos(theta - BURST.peak);
  return c * c;
}

/**
 * Newton steps the renderer's inverse of the burst takes at this spin (after its two fixed-point steps): one
 * more than reaching 1e-5 rad needs (spin 0.3: 1, 0.7: 2, 1.0: 3, 1.2: 4, BURST.max: 5). The result stays
 * within 1e-9 rad of the exact inverse (far below float32's resolution, so the image is the one six steps
 * draw), and a small burst (a wake's) takes about half the work.
 */
export function newtonSteps(spin: number): number {
  const s = Math.abs(spin);
  return s <= 0.3 ? 2 : s <= 0.7 ? 3 : s <= 1 ? 4 : s <= 1.2 ? 5 : 6;
}

export const BURST_LIFE = BURST.delay + BURST.rise + BURST.hold + BURST.fall + BURST.ret;
const SPIN_FWD = 0.5 * BURST.rise + BURST.hold + 0.5 * BURST.fall;
const SPIN_REV = SPIN_FWD / (BURST.ret - BURST.ramp);

/** A wake answers at once (stage 1) and sends its pulse through the circuitry this much later (stage 2), s. */
export const WAKE_PULSE_DELAY = 0.12;
/** Stage 2 of a wake also stirs the structure: a burst of this strength. */
export const WAKE_BURST = 0.35;

/** How long each impulse lasts, s (after this it is dropped). */
export const IMPULSE_LIFE: Record<ImpulseKind, number> = {
  wake: WAKE_PULSE_DELAY + BURST_LIFE,
  burst: BURST_LIFE,
  pulse: 1.3,
  dim: 1.6,
};

/** Integral over [0, x] of the raised cosine rising from 0 to 1 on [0, 1] (falling from 1 to 0 if !up). */
const rcInt = (x: number, up: boolean) => 0.5 * x + ((up ? -1 : 1) * Math.sin(Math.PI * x)) / (2 * Math.PI);

/**
 * The burst's spin at age a (s): its integral S (seconds at peak speed; the angle is BURST.spin S) and its
 * speed s (1 = peak). S is 0 before the spin and exactly 0 again from BURST_LIFE on.
 */
export function spinAt(a: number): { angle: number; speed: number } {
  // (the end is exact even when the age is computed as a difference of times a rounding error short of it)
  if (!(a > BURST.delay) || a >= BURST_LIFE - 1e-9) return { angle: 0, speed: 0 };
  let t = a - BURST.delay;
  if (t < BURST.rise) {
    const x = t / BURST.rise;
    return { angle: BURST.rise * rcInt(x, true), speed: 0.5 - 0.5 * Math.cos(Math.PI * x) };
  }
  t -= BURST.rise;
  if (t < BURST.hold) return { angle: 0.5 * BURST.rise + t, speed: 1 };
  t -= BURST.hold;
  if (t < BURST.fall) {
    const x = t / BURST.fall;
    return { angle: 0.5 * BURST.rise + BURST.hold + BURST.fall * rcInt(x, false), speed: 0.5 + 0.5 * Math.cos(Math.PI * x) };
  }
  const y = t - BURST.fall;
  let q: number;
  let qs: number;
  if (y < BURST.ramp) {
    const x = y / BURST.ramp;
    q = BURST.ramp * rcInt(x, true);
    qs = 0.5 - 0.5 * Math.cos(Math.PI * x);
  } else if (y < BURST.ret - BURST.ramp) {
    q = 0.5 * BURST.ramp + (y - BURST.ramp);
    qs = 1;
  } else {
    const x = (y - (BURST.ret - BURST.ramp)) / BURST.ramp;
    q = 0.5 * BURST.ramp + (BURST.ret - 2 * BURST.ramp) + BURST.ramp * rcInt(x, false);
    qs = 0.5 + 0.5 * Math.cos(Math.PI * x);
  }
  return { angle: SPIN_FWD - SPIN_REV * q, speed: -SPIN_REV * qs };
}

/** Uniform growth of the Orb at burst age a: the clip's accelerating 8.8 % in 0.48 s, then back in 1 s. */
export function growthAt(a: number): number {
  if (!(a > 0)) return 0;
  const g = BURST_GROWTH;
  if (a <= g.rise) return g.peak * Math.pow(a / g.rise, g.exponent);
  const x = clamp01((a - g.rise) / g.ret);
  return g.peak * Math.pow(1 - x, 3);
}

/** Envelope of the burst's light (shell +6.6 %, core -4 % at its peak), on the growth's timing. */
export function burstLightAt(a: number): number {
  if (!(a > 0)) return 0;
  const g = BURST_GROWTH;
  if (a <= g.rise) return Math.pow(a / g.rise, 1.5);
  return Math.pow(1 - clamp01((a - g.rise) / g.ret), 3);
}

/** How much a burst of age a holds the idle cycle's clock (0..1). */
export function holdAt(a: number): number {
  if (a < 0 || a >= BURST_LIFE) return 0;
  return Math.min(smooth(0, BURST.holdIn, a), 1 - smooth(BURST_LIFE - BURST.holdOut, BURST_LIFE, a));
}

/** The idle cycle's hold at time t from every burst in play (a wake's burst included). */
export function burstHold(impulses: readonly Impulse[], t: number): number {
  let h = 0;
  for (const i of impulses) {
    if (i.kind === "burst") h = Math.max(h, holdAt(t - i.at));
    else if (i.kind === "wake") h = Math.max(h, holdAt(t - i.at - WAKE_PULSE_DELAY));
  }
  return h;
}

/** Fast attack, exponential release: the shape of a luminous response. */
const flash = (dt: number, attack: number, release: number) =>
  dt < 0 ? 0 : dt < attack ? Math.sin((dt / attack) * (Math.PI / 2)) : Math.exp(-(dt - attack) / release);

/** Pulse fronts travelling out from the core: radius (R), width (R), strength. */
export interface PulseFront {
  radius: number;
  width: number;
  strength: number;
}

const PULSE_SPEED = 1.35; // R/s: crosses the Orb in about 0.8 s

/** Radial pulse fronts of the impulses at time t (at most `max`, strongest first). */
export function pulseFronts(impulses: readonly Impulse[], t: number, max = 3): PulseFront[] {
  const out: PulseFront[] = [];
  for (const i of impulses) {
    if (i.kind === "dim") continue;
    // a wake answers at once (stage 1) and sends its pulse a moment later (stage 2)
    const start = i.at + (i.kind === "wake" ? WAKE_PULSE_DELAY : 0);
    const dt = t - start;
    if (dt < 0) continue;
    const radius = dt * PULSE_SPEED;
    if (radius > 1.35) continue;
    const fade = 1 - smooth(0.9, 1.35, radius);
    const s = i.kind === "wake" ? 0.28 : i.kind === "burst" ? 0.22 : 0.14;
    out.push({ radius, width: 0.07 + 0.05 * radius, strength: s * i.strength * fade });
  }
  return out.sort((a, b) => b.strength - a.strength).slice(0, max);
}

/** Cycle time at which an idle pulse leaves the core, s; it has crossed the Orb 1 s later, well inside the cycle. */
export const IDLE_PULSE_AT = CYCLE.dwell + 0.25;

/** Whether cycle n carries an idle pulse: about one cycle in three, at deterministic cycles (never the first). */
export function idlePulseCycle(n: number): boolean {
  if (n < 1) return false;
  const h = (Math.imul(n ^ 0x5eed, 0x9e3779b1) >>> 0) ^ ((Math.imul(n, 0x85ebca6b) >>> 13) & 0xffff);
  return h % 3 === 0;
}

// ---- the shader's parameters ----------------------------------------------------------------------------

/** Uniform values of the motion shader for one frame. */
export interface OrbUniforms {
  /** 0 = the exact art (nothing moves, nothing is lit); 1 = the motion shader runs */
  env: 0 | 1;
  /** motion time, s */
  time: number;
  /** the idle cycle's integrated phase (cycles) */
  cycle: number;
  /** displacement of the shell and inner fields, s of phase-A motion */
  shell: number;
  inner: number;
  /** the burst's spin: angle at the pattern's peak (rad, counter-clockwise) and its angular speed (rad/s) */
  spin: number;
  spinRate: number;
  /** uniform growth (0.088 = 8.8 % larger) */
  growth: number;
  /** brightness multipliers of core and shell (1 = unchanged) */
  gain: [number, number];
  /** glow strength (inner, outer) */
  glow: [number, number];
  /** twinkle of the art's particles: amplitude, and its clock (s; wraps only in a dwell, where it is 0) */
  twinkle: number;
  twinkleTime: number;
  /** up to 3 pulse fronts: radius, width, strength (strength 0 = none) */
  pulses: [number, number, number][];
}

export const IDENTITY_UNIFORMS: OrbUniforms = {
  env: 0,
  time: 0,
  cycle: 0,
  shell: 0,
  inner: 0,
  spin: 0,
  spinRate: 0,
  growth: 0,
  gain: [1, 1],
  glow: [0, 0],
  twinkle: 0,
  twinkleTime: 0,
  pulses: [],
};

export interface MotionInput {
  /** motion time since the loop started, s */
  t: number;
  /** the idle cycle's integrated phase (cycles) */
  cycle: number;
  activity: Activity;
  impulses: readonly Impulse[];
  tier: QualityTier;
}

/** The shader parameters for one frame. */
export function orbUniforms(m: MotionInput): OrbUniforms {
  const spec = TIERS[m.tier];
  if (spec.fps === 0) return { ...IDENTITY_UNIFORMS, time: m.t };
  const a = m.activity;
  const t = m.t;
  const { tau, n } = cycleTime(m.cycle);
  const stroke = cycleMotion(tau);
  const [lc, ls] = lightAt(tau);
  const e = cycleEnvelope(tau);

  let spin = 0;
  let spinRate = 0;
  let growth = 0;
  let gainCore = 0;
  let gainShell = 0;
  let glowBoost = 0;
  const burst = (age: number, s: number) => {
    if (!(age > 0) || age >= BURST_LIFE) return;
    const sp = spinAt(age);
    spin += s * BURST.spin * sp.angle;
    spinRate += s * BURST.spin * sp.speed;
    growth += s * growthAt(age);
    const k = s * burstLightAt(age);
    gainCore += BURST_LIGHT.core * k;
    gainShell += BURST_LIGHT.shell * k;
  };
  for (const i of m.impulses) {
    const dt = t - i.at;
    if (i.kind === "wake") {
      // stage 1: an immediate luminous response that starts in the core; stage 2 stirs the structure
      const k = i.strength * flash(dt, 0.09, 0.5);
      gainCore += 0.06 * k;
      gainShell += 0.04 * k;
      glowBoost += 0.35 * i.strength * flash(dt, 0.12, 0.6);
      burst(dt - WAKE_PULSE_DELAY, WAKE_BURST * i.strength);
    } else if (i.kind === "burst") {
      burst(dt, i.strength);
    } else if (i.kind === "pulse") {
      glowBoost += 0.25 * i.strength * flash(dt, 0.1, 0.5);
    } else if (i.kind === "dim") {
      const k = i.strength * flash(dt, 0.15, 0.6);
      gainCore -= 0.08 * k;
      gainShell -= 0.056 * k;
    }
  }

  // overlapping bursts add their turns: cap the sum where the band would start to fold (each burst still closes
  // exactly, so the sum comes back to 0 and the cap lets go before it does)
  if (Math.abs(spin) > BURST.max) {
    spin = Math.sign(spin) * BURST.max;
    spinRate = 0;
  }

  const fronts = [...m.impulses];
  if (idlePulseCycle(n) && tau >= IDLE_PULSE_AT) fronts.push({ kind: "pulse", at: t - (tau - IDLE_PULSE_AT), strength: 0.9 });
  const pulses: [number, number, number][] = pulseFronts(fronts, t).map((p) => [p.radius, p.width, p.strength]);

  const u: OrbUniforms = {
    env: 1,
    time: t,
    cycle: m.cycle,
    shell: stroke.shell,
    inner: stroke.inner,
    spin,
    spinRate,
    growth,
    gain: [
      1 + (lc - 1) * a.energy + e * (a.gain + 0.02 * (a.core - 1)) + gainCore,
      1 + (ls - 1) * a.energy + e * a.gain + gainShell,
    ],
    // bloom stays faint: a rest level that breathes with the cycle, raised by impulses. The wide halo follows
    // the state only (never an impulse), so the rim's glow never spills into the dark below the Orb (I-3).
    glow: [e * 0.03 * a.glow + 0.09 * glowBoost, spec.halo ? e * 0.035 * a.glow : 0],
    twinkle: spec.twinkle ? e * 0.3 * Math.min(1.6, a.energy) : 0,
    twinkleTime: (((n % 64) + 64) % 64) * CYCLE.period + tau,
    pulses,
  };
  return atRest(u) ? { ...IDENTITY_UNIFORMS, time: t, cycle: m.cycle } : u;
}

/** True when the parameters change nothing: the renderer can draw the exact art. */
export function atRest(u: OrbUniforms): boolean {
  return (
    u.shell === 0 && u.inner === 0 && u.spin === 0 && u.growth === 0 && u.gain[0] === 1 && u.gain[1] === 1 &&
    u.glow[0] === 0 && u.glow[1] === 0 && u.twinkle === 0 && u.pulses.every((p) => p[2] === 0)
  );
}

/**
 * Adaptive quality for the "auto" setting: frames that arrive late (over 1.5 frame intervals) step the tier
 * down; a long clean run steps it back up once. Never steps below "low" (the Orb keeps its life) and never to
 * "static", which only reduced motion or the owner's choice selects.
 */
export interface AdaptState {
  tier: Exclude<QualityTier, "static">;
  windowStart: number;
  frames: number;
  late: number;
  badWindows: number;
  cleanSince: number;
  upgrades: number;
}

export const adaptStart = (tier: Exclude<QualityTier, "static">, now: number): AdaptState => ({
  tier,
  windowStart: now,
  frames: 0,
  late: 0,
  badWindows: 0,
  cleanSince: now,
  upgrades: 0,
});

const DOWN: Record<Exclude<QualityTier, "static">, Exclude<QualityTier, "static">> = { ultra: "balanced", balanced: "low", low: "low" };
const UP: Record<Exclude<QualityTier, "static">, Exclude<QualityTier, "static">> = { ultra: "ultra", balanced: "ultra", low: "balanced" };

/** Feeds one frame interval (ms) at time `now` (ms); returns the next state. */
export function adaptTier(s: AdaptState, intervalMs: number, now: number): AdaptState {
  const target = 1000 / TIERS[s.tier].fps;
  const n = { ...s, frames: s.frames + 1, late: s.late + (intervalMs > target * 1.5 ? 1 : 0) };
  if (now - n.windowStart < 2000 || n.frames < 20) return n;
  const bad = n.late / n.frames > 0.25;
  const next = { ...n, windowStart: now, frames: 0, late: 0 };
  if (bad) {
    next.badWindows = s.badWindows + 1;
    next.cleanSince = now;
    if (next.badWindows >= 2 && s.tier !== "low") return { ...next, tier: DOWN[s.tier], badWindows: 0 };
    return next;
  }
  next.badWindows = 0;
  const clean = n.late / n.frames < 0.05;
  if (!clean) next.cleanSince = now;
  if (clean && now - next.cleanSince >= 20000 && s.tier !== "ultra" && s.upgrades < 2) {
    return { ...next, tier: UP[s.tier], cleanSince: now, upgrades: s.upgrades + 1 };
  }
  return next;
}

/** The starting tier for "auto": lighter on small machines (the reference Chromebook has 2-4 cores, 4 GB). */
export function initialAutoTier(cores: number | undefined, memoryGb: number | undefined): Exclude<QualityTier, "static"> {
  if ((cores !== undefined && cores <= 4) || (memoryGb !== undefined && memoryGb <= 4)) return "balanced";
  return "ultra";
}

/**
 * Parameters at motion time t without a running loop (the QA still `?still=t`): idle activity, no impulse,
 * the cycle's clock equal to t. `?still=0`, and any multiple of the period, is the exact art.
 */
export function stillUniforms(t: number, tier: QualityTier): OrbUniforms {
  return orbUniforms({ t, cycle: t / CYCLE.period, activity: IDLE_ACTIVITY, impulses: [], tier });
}
