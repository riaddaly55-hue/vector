/**
 * The Orb's motion model (docs/design/vector-motion-system.md §3; reference: docs/orb-identity-and-motion-spec.md
 * §5, measured on `orb-motion-reference-416x368.mp4`). Pure functions: given the motion time, the integrated
 * flow phases, the smoothed activity and the active impulses, they return the parameters the renderer's
 * motion shader reads. Nothing here touches the DOM, so every rule is unit-tested.
 *
 * What moves, and what never does:
 * - Light flows through the fixed circuitry: a smooth, hue-preserving brightness field advected along the
 *   reference flow (counter-clockwise shell, slower clockwise core, the measured downward-right drift), plus
 *   breathing, radial energy pulses from the core, filament shimmer, particles and glow. All of it multiplies
 *   or adds the art's own colours, so black stays black and no colour is introduced.
 * - Structure moves only by small bounded rotations of its own bands (shell, middle, core) about the Orb's
 *   centre, never by scaling, warping or translation, so the shape, silhouette and proportions hold.
 * - Every term is multiplied by an envelope that is exactly 0 at motion phase 0: the first frame, the QA
 *   still `?still=0`, reduced motion and the static tier are the official art, pixel for pixel.
 */
import type { CoreState } from "./states";

/** Quality tiers (Settings > Appearance > Core style; "auto" adapts at run time). */
export type QualityTier = "ultra" | "balanced" | "low" | "static";

export interface TierSpec {
  /** frames per second the loop aims for (0 = no loop: one frame at phase 0) */
  fps: number;
  /** spark particles drawn over the Orb */
  particles: number;
  /** octaves of the light-flow field (1 or 2) */
  octaves: 1 | 2;
  /** filament shimmer and light trails */
  detail: boolean;
  /** the wide outer glow (the small inner glow is kept on every animated tier) */
  halo: boolean;
}

export const TIERS: Record<QualityTier, TierSpec> = {
  ultra: { fps: 60, particles: 72, octaves: 2, detail: true, halo: true },
  balanced: { fps: 30, particles: 40, octaves: 2, detail: true, halo: true },
  low: { fps: 30, particles: 12, octaves: 1, detail: false, halo: false },
  static: { fps: 0, particles: 0, octaves: 1, detail: false, halo: false },
};

/** Activity multipliers, smoothed by the controller toward the target of the current state. */
export interface Activity {
  /** light-flow speed (1 = the reference clip's phase A) */
  flow: number;
  /** core swirl and heartbeat */
  core: number;
  /** amplitude of the light field, breathing and shimmer */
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
      return { flow: 1.6, core: 1.8, energy: 1.35, gain: 0.02, glow: 1.25 };
    case "executing":
      return { flow: 1.3, core: 1.2, energy: 1.2, gain: 0.01, glow: 1.15 };
    case "responding":
      return { flow: 1.2, core: 1.3, energy: 1.2 + 0.3 * l, gain: 0.02 + 0.05 * l, glow: 1.3 };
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

/** One-off events the Orb answers. */
export type ImpulseKind = "wake" | "burst" | "pulse" | "dim";

export interface Impulse {
  kind: ImpulseKind;
  /** motion time it started, s */
  at: number;
  /** 0..1 */
  strength: number;
}

/** How long each impulse lasts, s (after this it is dropped). */
export const IMPULSE_LIFE: Record<ImpulseKind, number> = { wake: 1.8, burst: 1.4, pulse: 1.3, dim: 1.6 };

const smooth = (e0: number, e1: number, x: number) => {
  const t = Math.max(0, Math.min(1, (x - e0) / (e1 - e0)));
  return t * t * (3 - 2 * t);
};

/** Startup envelope: 0 at phase 0, eased to 1 over 1.2 s (spec §8 "startup"). */
export const STARTUP_S = 1.2;
export const envelope = (t: number) => smooth(0, STARTUP_S, t);

/** Fast attack, exponential release: the shape of a luminous response. */
const flash = (dt: number, attack: number, release: number) =>
  dt < 0 ? 0 : dt < attack ? Math.sin((dt / attack) * (Math.PI / 2)) : Math.exp(-(dt - attack) / release);

/**
 * Extra light-flow speed from impulses at motion time t (added to the activity's flow). A burst of strength 1
 * runs the shell's light at about 8 times its steady speed for a moment: 0.48 R/s at 0.9 R, measured in the
 * states capture. That is between the reference's phase D median (0.23 R/s) and its one-quadrant peaks
 * (1.0-1.2 R/s); a gain of 17 instead of 7 would reach 1.1 R/s (docs/design/vector-motion-system.md 3.3).
 */
export function impulseFlow(impulses: readonly Impulse[], t: number): number {
  let f = 0;
  for (const i of impulses) {
    const dt = t - i.at;
    if (i.kind === "burst") f += 7 * i.strength * flash(dt, 0.12, 0.3);
    else if (i.kind === "wake") f += 4 * i.strength * flash(dt - 0.1, 0.18, 0.45);
    else if (i.kind === "pulse") f += 1.2 * i.strength * flash(dt, 0.1, 0.4);
  }
  return f;
}

/** Pulse fronts travelling out from the core: radius (R), width (R), strength. */
export interface PulseFront {
  radius: number;
  width: number;
  strength: number;
}

const PULSE_SPEED = 1.35; // R/s: crosses the Orb in about 0.8 s
/** A wake answers at once (stage 1) and sends its pulse through the circuitry this much later (stage 2), s. */
export const WAKE_PULSE_DELAY = 0.12;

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

/** Idle pulses: one every 6-10 s at a seeded, deterministic time (no randomness between runs). */
export function idlePulseTimes(from: number, to: number, seed = 0x5eed): number[] {
  const out: number[] = [];
  let s = seed >>> 0;
  let t = 3.5; // the first one after the startup ramp
  while (t < to) {
    if (t >= from) out.push(t);
    s = (Math.imul(s ^ (s >>> 15), 0x2c1b3c6d) + 0x9e3779b9) >>> 0;
    t += 6 + ((s >>> 8) / 0xffffff) * 4;
  }
  return out;
}

/** Uniform values of the motion shader for one frame. */
export interface OrbUniforms {
  /** 0..1 envelope: 0 = the exact art */
  env: number;
  /** motion time, s */
  time: number;
  /** integrated flow phases, s at reference speed: shell/middle field and core field */
  flowPhase: number;
  corePhase: number;
  /** band rotations, radians: core, middle, shell, and the extra swirl at the very centre */
  rot: [number, number, number, number];
  /** light field amplitude (low octave, high octave) */
  field: [number, number];
  /** energy-stream phases: core angle (rad, [0, 2π)), middle drift (R, [0, 3.84)), shell angle (rad) */
  streams: [number, number, number];
  /** energy-stream amplitude (0 = none) */
  streamAmp: number;
  /** brightness multipliers of core and shell, breathing included (1 = unchanged) */
  gain: [number, number];
  /** glow strength (inner, outer) */
  glow: [number, number];
  /** filament shimmer amplitude and light-trail strength */
  shimmer: number;
  trail: number;
  /** up to 3 pulse fronts: radius, width, strength (strength 0 = none) */
  pulses: [number, number, number][];
  /** particle brightness (0 = none) */
  sparks: number;
  octaves: 1 | 2;
}

export const IDENTITY_UNIFORMS: OrbUniforms = {
  env: 0,
  time: 0,
  flowPhase: 0,
  corePhase: 0,
  rot: [0, 0, 0, 0],
  field: [0, 0],
  streams: [0, 0, 0],
  streamAmp: 0,
  gain: [1, 1],
  glow: [0, 0],
  shimmer: 0,
  trail: 0,
  pulses: [],
  sparks: 0,
  octaves: 1,
};

const DEG = Math.PI / 180;
const TAU = 2 * Math.PI;
const wrap = (a: number) => ((a % TAU) + TAU) % TAU;

/**
 * Speeds of the energy streams per second of flow (spec §5.1): the shell's light runs counter-clockwise at
 * 0.060 R/s at 0.9 R (rad/s), the middle body's drifts right at 0.027 R/s (the clip's yaw, R/s), the core's
 * swirls clockwise at 2 °/s (rad/s).
 */
export const STREAM_SPEED = { core: 2 * (Math.PI / 180), middle: 0.027, shell: -0.06 / 0.9 } as const;
/** The middle drift pattern repeats every 64 cells of 0.06 R. */
const DRIFT_PERIOD = 64 * 0.06;

/** Strength of the light trails at the fastest flow (a wake or a burst). */
export const TRAIL_MAX = 0.15;

/** Largest structural rotation of any band, degrees (asserted by the tests and the per-frame QA). */
export const MAX_ROTATION_DEG = 2.2;

export interface MotionInput {
  /** motion time since the loop started, s */
  t: number;
  flowPhase: number;
  corePhase: number;
  activity: Activity;
  impulses: readonly Impulse[];
  tier: QualityTier;
}

/**
 * The shader parameters for one frame. Amplitudes are those of the reference clip where it was measured
 * (brightness ±6.5 %, spec §5) and the design choices of the motion system elsewhere; the breathing period
 * (5.6 s) is an assumption, labelled as such in the motion document.
 */
export function orbUniforms(m: MotionInput): OrbUniforms {
  const spec = TIERS[m.tier];
  if (spec.fps === 0) return { ...IDENTITY_UNIFORMS, time: m.t };
  const env = envelope(m.t);
  if (env === 0) return { ...IDENTITY_UNIFORMS, time: m.t, octaves: spec.octaves };
  const a = m.activity;
  const t = m.t;
  const e = a.energy;

  // breathing: the core leads, the shell follows 0.9 rad later
  const w = (2 * Math.PI) / 5.6;
  const breathCore = 0.032 * Math.sin(w * t);
  const breathShell = 0.026 * Math.sin(w * t - 0.9);
  // a quiet heartbeat in the core every 2.8 s
  const beatPhase = (t % 2.8) / 2.8;
  const beat = 0.02 * a.core * Math.exp(-Math.pow((beatPhase - 0.08) / 0.05, 2));

  // Impulses light the circuitry (gain on the art's own pixels) far more than they bloom: bloom fills the dark
  // gaps between circuits and would blur the fine detail (spec §6.7 budget: shell +6.6 %, core -4 % at a burst).
  let gainCore = 0;
  let gainShell = 0;
  let glowBoost = 0;
  let rotKick = 0;
  for (const i of m.impulses) {
    const dt = t - i.at;
    if (i.kind === "wake") {
      // stage 1: an immediate luminous response that starts in the core
      const k = i.strength * flash(dt, 0.09, 0.5);
      gainCore += 0.06 * k;
      gainShell += 0.04 * k;
      glowBoost += 0.35 * i.strength * flash(dt, 0.12, 0.6);
      rotKick += 0.8 * i.strength * flash(dt - 0.1, 0.25, 0.5);
    } else if (i.kind === "burst") {
      // the reference's phase D: the shell brightens while the core dims a little. The measured burst is a
      // change of gain, not of bloom, so its bloom stays close to the rest level.
      const k = i.strength * flash(dt, 0.1, 0.35);
      gainCore -= 0.04 * k;
      gainShell += 0.066 * k;
      glowBoost += 0.15 * i.strength * flash(dt, 0.1, 0.45);
      rotKick += 1.0 * i.strength * flash(dt, 0.15, 0.45);
    } else if (i.kind === "pulse") {
      glowBoost += 0.25 * i.strength * flash(dt, 0.1, 0.5);
    } else if (i.kind === "dim") {
      const k = i.strength * flash(dt, 0.15, 0.6);
      gainCore -= 0.08 * k;
      gainShell -= 0.056 * k;
    }
  }

  // bounded structural rotations (degrees): slow incommensurate oscillations, plus the burst's kick
  const act = Math.min(1.35, Math.sqrt(Math.max(0, a.flow)));
  const shell = (0.35 * act * Math.sin((2 * Math.PI * t) / 9.7 + 0.4) + 0.9 * rotKick) * -1; // counter-clockwise first, as the clip
  const middle = 0.5 * act * Math.sin((2 * Math.PI * t) / 7.3 + 1.9) - 0.5 * rotKick;
  const core = 1.0 * Math.min(1.6, a.core) * Math.sin((2 * Math.PI * t) / 6.1 + 3.1) * 0.7;
  const swirl = 0.6 * Math.min(1.6, a.core) * Math.sin((2 * Math.PI * t) / 11.3 + 0.7);
  const clampDeg = (v: number) => Math.max(-MAX_ROTATION_DEG, Math.min(MAX_ROTATION_DEG, v));

  const pulses: [number, number, number][] = pulseFronts(m.impulses, t).map((p) => [p.radius, p.width, p.strength * env]);

  return {
    env,
    time: t,
    flowPhase: m.flowPhase,
    corePhase: m.corePhase,
    rot: [clampDeg(core) * DEG * env, clampDeg(middle) * DEG * env, clampDeg(shell) * DEG * env, clampDeg(swirl) * DEG * env],
    field: [0.13 * e * env, spec.octaves === 2 ? 0.07 * e * env : 0],
    streams: [
      wrap(STREAM_SPEED.core * m.corePhase),
      (STREAM_SPEED.middle * m.flowPhase) % DRIFT_PERIOD,
      wrap(STREAM_SPEED.shell * m.flowPhase),
    ],
    streamAmp: spec.detail ? env * 0.6 * e : 0,
    gain: [1 + env * (a.gain + breathCore * e + beat + gainCore), 1 + env * (a.gain + breathShell * e + gainShell)],
    // bloom rides on the energy: a faint rest level that the impulses raise (the shader adds the pulse fronts).
    // The wide halo follows the state only: an impulse never flares it, so the rim's glow never spills into
    // the dark below the Orb (identity rule I-3: nothing under the Orb above the reference's 19/255).
    glow: [env * (0.03 * a.glow + 0.09 * glowBoost), spec.halo ? env * 0.035 * a.glow : 0],
    shimmer: spec.detail ? env * 0.3 * e : 0,
    // fine light trails only when the flow runs fast: added light, so they stay faint (at full strength they
    // would smear and brighten the circuitry)
    trail: spec.detail ? env * TRAIL_MAX * Math.min(1, Math.max(0, (a.flow + impulseFlow(m.impulses, t) - 1.3) / 2.5)) : 0,
    pulses,
    sparks: spec.particles > 0 ? env * Math.min(1.4, 0.75 * e + glowBoost * 0.3) : 0,
    octaves: spec.octaves,
  };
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
 * Parameters at motion time t without a running loop (the QA still `?still=t`): idle activity, the flow phases
 * equal to t, and the idle pulses that would be travelling at t. `?still=0` is the exact art.
 */
export function stillUniforms(t: number, tier: QualityTier): OrbUniforms {
  const impulses: Impulse[] = idlePulseTimes(Math.max(0, t - IMPULSE_LIFE.pulse), t + 1e-9).map((at) => ({ kind: "pulse", at, strength: 0.9 }));
  return orbUniforms({ t, flowPhase: t, corePhase: t, activity: IDLE_ACTIVITY, impulses, tier });
}
