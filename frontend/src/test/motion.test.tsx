// The motion system (docs/design/vector-motion-system.md): tokens, the central controller, the Orb's
// light budget and identity, the choreography's timing, presence, navigation commands and the privacy rules.
// The browser itself (real animations, real WebGL) is covered by the frame-by-frame capture
// (scripts/visual_qa/motion_capture.cjs + motion_report.py); jsdom can only check the logic.
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { IntelligencePanel } from "../components/panels/IntelligencePanel";
import { ModulesPanel } from "../components/panels/ModulesPanel";
import { LiveValue } from "../components/panels/SystemPanel";
import { parseCommand } from "../components/shell/command";
import { I18nProvider } from "../i18n/I18n";
import { runningLoops } from "../motion/frameStats";
import { conceal, reveal } from "../motion/choreo";
import { MotionController, motion, type MotionEvent } from "../motion/controller";
import { Presence } from "../motion/Presence";
import { DURATION, EASE, SPRING, STAGGER } from "../motion/tokens";
import { BURST_GROWTH, CLIP_FPS, INNER_FIELD, SHELL_NODES, SHELL_SLOPES } from "../orb/fields";
import {
  adaptStart, adaptTier, BURST, BURST_LIFE, burstHold, burstLightAt, burstPattern, CYCLE, cycleEnvelope, cycleMotion, growthAt,
  holdAt, IDENTITY_UNIFORMS, IDLE_ACTIVITY, IMPULSE_LIFE, initialAutoTier, lightAt, newtonSteps, orbUniforms, pulseFronts,
  spinAt, stateActivity, stillUniforms, STROKE_MAX, TIERS, WAKE_BURST, WAKE_PULSE_DELAY,
  type Impulse, type MotionInput, type QualityTier,
} from "../orb/motion";
import type { CoreState } from "../orb/states";

// (a `new URL()` with a variable path would be rewritten by Vite's asset handling, as in brand.test.ts)
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = (rel: string) => join(SRC, rel);

describe("motion tokens", () => {
  it("are the same in TypeScript and in CSS", () => {
    const css = readFileSync(src("theme/motion.css"), "utf8");
    for (const [k, v] of Object.entries(DURATION)) expect(css).toContain(`--vx-dur-${k}: ${v}ms;`);
    for (const k of ["standard", "enter", "exit", "move"] as const) expect(css).toContain(`--vx-ease-${k}: ${EASE[k]};`);
    // the spring, with its cubic fallback where linear() is unsupported
    expect(css).toContain(`--vx-ease-spring: ${EASE.springFallback};`);
    expect(css).toContain(`--vx-ease-spring: ${SPRING};`);
  });

  it("put the workspace frame inside the cinematic budget", () => {
    // feedback is fastest; the wake settles inside the cinematic tier
    expect(DURATION.instant).toBeLessThan(DURATION.fast);
    expect(DURATION.fast).toBeLessThan(DURATION.base);
    expect(DURATION.base).toBeLessThan(DURATION.slow);
    expect(DURATION.slow).toBeLessThan(DURATION.deliberate);
    expect(DURATION.deliberate).toBeLessThan(DURATION.cinematic);
  });
});

describe("motion controller", () => {
  let c: MotionController;
  beforeEach(() => {
    c = new MotionController();
  });

  it("shows error and alert first, then live speech, voice and work", () => {
    c.setMicIndicator(true);
    expect(c.state).toBe("idle");
    c.emit({ type: "research", active: true });
    expect(c.state).toBe("processing");
    c.emit({ type: "task", active: true });
    expect(c.state).toBe("executing");
    c.emit({ type: "voice.input", active: true, level: 0.4 });
    expect(c.state).toBe("listening");
    c.emit({ type: "speech.output", active: true });
    expect(c.state).toBe("responding");
    c.emit({ type: "activity", state: "alert" });
    expect(c.state).toBe("alert");
    c.emit({ type: "activity", state: "error" });
    expect(c.state).toBe("error");
  });

  it("refuses a voice wake and voice input while no microphone indicator is shown", () => {
    expect(c.emit({ type: "wake", source: "voice" })).toBe(false);
    expect(c.emit({ type: "voice.input", active: true })).toBe(false);
    expect(c.snapshot()).toMatchObject({ stage: 0, state: "idle", micIndicator: false });
    expect(c.log).toHaveLength(0);
    expect(c.activeImpulses).toHaveLength(0);
    // the keyboard, the Orb and typed commands always work
    expect(c.emit({ type: "wake", source: "keyboard" })).toBe(true);
    // with the indicator on, the voice path is accepted, and it stops when the indicator goes off
    c.setMicIndicator(true);
    expect(c.emit({ type: "voice.input", active: true })).toBe(true);
    expect(c.state).toBe("listening");
    c.setMicIndicator(false);
    expect(c.state).toBe("idle");
  });

  it("refuses camera activity while no camera indicator is shown", () => {
    expect(c.emit({ type: "camera", active: true })).toBe(false);
    expect(c.activeImpulses).toHaveLength(0);
    c.setCameraIndicator(true);
    expect(c.emit({ type: "camera", active: true })).toBe(true);
    expect(c.snapshot().cameraIndicator).toBe(true);
  });

  it("answers every other event with its documented impulse and leaves the Orb's state alone", () => {
    // docs/design/vector-motion-system.md §2.1: most of these are not wired to a module yet, so the table is
    // checked here rather than in the captures
    const cases: [MotionEvent, string, number][] = [
      [{ type: "workspace.open", id: "research" }, "pulse", 0.7],
      [{ type: "workspace.close", id: "research" }, "pulse", 0.4],
      [{ type: "home" }, "pulse", 0.5],
      [{ type: "camera", active: true }, "pulse", 0.3],
      [{ type: "gesture", name: "swipe" }, "pulse", 0.4],
      [{ type: "notification" }, "pulse", 0.6],
      [{ type: "notification", level: "warn" }, "pulse", 0.8],
      [{ type: "verification", ok: true }, "pulse", 0.6],
      [{ type: "verification", ok: false }, "burst", 0.5],
      [{ type: "error" }, "dim", 1],
    ];
    for (const [e, kind, strength] of cases) {
      const d = new MotionController();
      d.setCameraIndicator(true);
      expect(d.emit(e)).toBe(true);
      expect(d.activeImpulses).toEqual([expect.objectContaining({ kind, strength })]);
      expect(d.state).toBe("idle");
    }
  });

  it("runs the five wake stages from one timeline", () => {
    c.emit({ type: "wake", source: "keyboard" }, 1000);
    expect(c.stageAt(1000)).toBe(1); // recognition: at once
    expect(c.stageAt(1000 + WAKE_PULSE_DELAY * 1000 + 1)).toBe(2); // the awakening pulse
    // the interface reports when its panels, their contents and the end arrive
    c.sequence(300, 450, 1200, 1000);
    expect(c.stageAt(1200)).toBe(2);
    expect(c.stageAt(1350)).toBe(3);
    expect(c.stageAt(1500)).toBe(4);
    expect(c.stageAt(2300)).toBe(5);
    c.emit({ type: "ready" }, 2400);
    expect(c.stageAt(2500)).toBe(0);
    expect(c.activeImpulses.map((i) => i.kind)).toEqual(["wake"]);
  });

  it("answers a wake while open without restarting the sequence", () => {
    expect(c.emit({ type: "acknowledge" })).toBe(true);
    expect(c.snapshot().stage).toBe(0);
    expect(c.activeImpulses).toEqual([expect.objectContaining({ kind: "pulse", strength: 0.6 })]);
    c.emit({ type: "wake", source: "command" }, 0);
    c.emit({ type: "home" }, 50);
    expect(c.stageAt(60)).toBe(0);
  });

  it("draws the still art under reduced motion and the static choice", () => {
    c.setReduced(true);
    expect(c.tier).toBe("static");
    c.start(0);
    expect(c.sample(4000)).toEqual({ ...IDENTITY_UNIFORMS, time: 4 });
    expect(c.frame(200, 4000)).toBe("static"); // no adaptation under reduced motion
    c.setReduced(false);
    c.setTierSetting("static");
    expect(c.frameInterval).toBe(0);
    c.setTierSetting("low");
    expect(c.tier).toBe("low");
    expect(c.frameInterval).toBeCloseTo(1000 / 30);
  });

  it("stops the Orb's clock while the page is hidden", () => {
    c.start(0);
    expect(c.motionTime(1000)).toBe(1);
    c.pause(1000);
    c.resume(5000);
    expect(c.motionTime(6000)).toBe(2);
  });
});

describe("Orb motion parameters", () => {
  const STATES: CoreState[] = ["idle", "listening", "thinking", "processing", "executing", "responding", "alert", "error"];
  // (Day 2.1) the cycle's clock replaces Day 2's flow and core phases; at idle activity it runs with time
  const input = (t: number, impulses: Impulse[] = [], activity = IDLE_ACTIVITY, tier: QualityTier = "balanced", cycle = t / CYCLE.period): MotionInput => ({
    t,
    cycle,
    activity,
    impulses,
    tier,
  });
  const atRestAt = (u: ReturnType<typeof orbUniforms>) =>
    u.env === 0 && u.shell === 0 && u.inner === 0 && u.spin === 0 && u.growth === 0 && u.gain[0] === 1 && u.gain[1] === 1 &&
    u.glow[0] === 0 && u.glow[1] === 0 && u.twinkle === 0 && u.pulses.length === 0;

  it("starts from the exact art: no motion at all at phase 0", () => {
    // (Day 2.1) the parameters are the new model's (structure, burst, twinkle), not Day 2's rotations and streams
    const u = orbUniforms(input(0, [{ kind: "wake", at: 0, strength: 1 }]));
    expect(atRestAt(u)).toBe(true);
    expect(stillUniforms(0, "ultra").env).toBe(0);
    expect(orbUniforms(input(12, [], IDLE_ACTIVITY, "static"))).toEqual({ ...IDENTITY_UNIFORMS, time: 12 });
    // gate V-4 at the unit level: at phase 0 no state changes anything, whatever its level
    for (const s of STATES) expect(orbUniforms(input(0, [], stateActivity(s, 1)))).toEqual(IDENTITY_UNIFORMS);
  });

  it("returns to the exact art at the start of every idle cycle and never accumulates", () => {
    // (Day 2.1, new) the directive: "after each animation sequence, the Orb must return to its exact official
    // artwork baseline". Every cycle opens with the dwell, where every parameter is exactly at rest.
    for (const n of [1, 2, 7, 63, 64, 65, 1000, 123456]) {
      for (const x of [0, 0.4, 0.8]) {
        const tau = (x / 0.8) * (CYCLE.dwell - 1e-9);
        const u = orbUniforms(input(0, [], IDLE_ACTIVITY, "ultra", n + tau / CYCLE.period));
        expect(atRestAt(u)).toBe(true);
      }
    }
    // the structure at a given point of the cycle is the same in every cycle: nothing carries over
    for (const x of [0.1, 0.3, 0.55, 0.7, 0.9, 0.99]) {
      const first = orbUniforms(input(0, [], IDLE_ACTIVITY, "ultra", x));
      for (const n of [1, 5, 4321]) {
        const later = orbUniforms(input(0, [], IDLE_ACTIVITY, "ultra", n + x));
        expect(later.shell).toBeCloseTo(first.shell, 9);
        expect(later.inner).toBeCloseTo(first.inner, 9);
        expect(later.gain[0]).toBeCloseTo(first.gain[0], 9);
        expect(later.gain[1]).toBeCloseTo(first.gain[1], 9);
      }
    }
    // the stroke ends exactly where it started, and the light with it
    expect(cycleMotion(0)).toEqual({ shell: 0, inner: 0 });
    expect(cycleMotion(CYCLE.period)).toEqual({ shell: 0, inner: 0 });
    expect(lightAt(CYCLE.period)).toEqual([1, 1]);
    expect(cycleEnvelope(CYCLE.period)).toBe(0);
    expect(cycleEnvelope(CYCLE.dwell / 2)).toBe(0);
  });

  it("moves the art's structure along the clip's measured stroke, within its range", () => {
    // (Day 2.1, replaces "keeps every structural rotation within its bound"): the shell and the inner body move
    // by the measured fields; the cycle reproduces the clip's phases A-C as one stroke, then returns
    const end = CYCLE.dwell + CYCLE.stroke;
    expect(cycleMotion(end - 1e-9).shell).toBeCloseTo(STROKE_MAX.shell, 6);
    // phase A runs at the measured speed (1 s of phase-A motion per second, the profile's mean over frames 3-14)
    const a = (cycleMotion(CYCLE.dwell + 0.65).shell - cycleMotion(CYCLE.dwell + 0.15).shell) / 0.5;
    expect(a).toBeGreaterThan(0.95);
    expect(a).toBeLessThan(1.15);
    // phase B slows down (the clip's B runs at 0.82 of A; SHELL_DIP reproduces 0.6 of that dip)
    const bSpeed = (cycleMotion(CYCLE.dwell + 1.0).shell - cycleMotion(CYCLE.dwell + 0.8).shell) / 0.2;
    expect(bSpeed).toBeLessThan(a);
    // the stroke takes the clip's A-C time and the return is shorter than the stroke
    expect(CYCLE.stroke).toBeCloseTo((29 - 2) / CLIP_FPS, 6);
    expect(CYCLE.period - CYCLE.dwell - CYCLE.stroke).toBeLessThan(CYCLE.stroke);
    // the fitted fields: the shell turns counter-clockwise on the left limb (west, nodes 5-7), faster towards
    // the rim; the inner body drifts right and swirls clockwise at its centre
    for (const k of [5, 6, 7]) {
      expect(SHELL_NODES[k]!).toBeLessThan(-0.08);
      expect(SHELL_SLOPES[k]!).toBeLessThan(-0.4);
    }
    expect(INNER_FIELD.u0).toBeGreaterThan(0);
    expect(INNER_FIELD.w0).toBeGreaterThan(0);
    // bounded in every state and impulse: the states change the clock, never the distance anything moves
    const impulses: Impulse[] = [
      { kind: "wake", at: 3, strength: 1 },
      { kind: "burst", at: 3.2, strength: 1 },
      { kind: "burst", at: 7, strength: 1 },
    ];
    for (const s of STATES) {
      const act = stateActivity(s, 1);
      for (let t = 0; t < 12; t += 0.02) {
        const u = orbUniforms(input(t, impulses, act, "ultra", (t * act.flow) / CYCLE.period));
        expect(u.shell).toBeGreaterThanOrEqual(0);
        expect(u.shell).toBeLessThanOrEqual(STROKE_MAX.shell + 1e-9);
        expect(u.inner).toBeGreaterThanOrEqual(0);
        expect(u.inner).toBeLessThanOrEqual(STROKE_MAX.inner + 1e-9);
        // (Day 2.1, burst re-fit) overlapping bursts add up only to the cap where the rib band would fold
        expect(Math.abs(u.spin)).toBeLessThanOrEqual(BURST.max + 1e-9);
        expect(u.growth).toBeLessThanOrEqual(BURST_GROWTH.peak * (2 + WAKE_BURST) + 1e-9);
      }
    }
  });

  it("times the burst like the clip's phase D and brings it back to exactly zero", () => {
    // (Day 2.1, new) M-2 at the unit level: the spin stays above half its peak for 0.45-0.65 s, the Orb grows by
    // 8.8 % with the clip's acceleration, everything comes back, and the turn closes exactly
    let above = 0;
    for (let a = 0; a < BURST_LIFE; a += 0.001) if (Math.abs(spinAt(a).speed) >= 0.5) above += 0.001;
    expect(above).toBeGreaterThan(0.45);
    expect(above).toBeLessThan(0.65);
    // the reverse turn stays under half the peak, so it never reads as a second burst
    for (let a = BURST.delay + BURST.rise + BURST.hold + BURST.fall + 0.01; a < BURST_LIFE; a += 0.01) {
      expect(Math.abs(spinAt(a).speed)).toBeLessThan(0.5);
    }
    // counter-clockwise first (positive angle), on the lower left only, as the clip's sectors measure (burst
    // re-fit): 120-180 degrees turn most, 90 and 210 about half as far, 0-30 and 270-330 stay still; and only
    // the outer rib layer, beyond the gold ring
    expect(spinAt(0.3).angle).toBeGreaterThan(0);
    const pat = (deg: number) => burstPattern(deg * (Math.PI / 180));
    expect(pat(150)).toBeCloseTo(1, 9);
    expect(pat(120)).toBeGreaterThan(0.85);
    expect(pat(180)).toBeGreaterThan(0.85);
    expect(pat(90)).toBeGreaterThan(0.5);
    expect(pat(210)).toBeGreaterThan(0.5);
    expect(pat(0)).toBeLessThan(0.01);
    expect(pat(30)).toBeLessThan(0.07);
    expect(pat(270)).toBeLessThan(0.07);
    expect(BURST.band[0]).toBeGreaterThanOrEqual(0.84);
    // a single burst turns the band by at most the cap, and the cap keeps the turn invertible (no fold): the
    // band's angular map 1 - spin pat'(θ) keeps a slope above 0.11, where the shader's inverse is exact
    const fwd = BURST.spin * (0.5 * BURST.rise + BURST.hold + 0.5 * BURST.fall);
    expect(fwd).toBeLessThanOrEqual(BURST.max + 1e-9);
    let steepest = 0;
    for (let d = 0; d < 360; d += 0.1) steepest = Math.max(steepest, Math.abs(pat(d + 0.05) - pat(d - 0.05)) / (0.1 * (Math.PI / 180)));
    expect(1 - BURST.max * steepest).toBeGreaterThan(0.11);
    // (Day 2.1, Newton steps by the spin) the renderer's inverse of the band's turn, taken as the shader takes it
    // (two fixed-point steps, then newtonSteps(spin) Newton steps), lands within 1e-5 rad of the exact inverse
    // for every band weight at every spin up to the cap (in fact within 1e-9 rad, far below float32's resolution,
    // so the image is the one six steps draw); fewer steps only where the spin is small
    const inverse = (th: number, sw: number, n: number) => {
      let tp = th + sw * burstPattern(th);
      tp = th + sw * burstPattern(tp);
      for (let i = 0; i < n; i++) {
        const e = tp - BURST.peak;
        const c = 0.5 + 0.5 * Math.cos(e);
        tp -= (tp - th - sw * c * c) / (1 + sw * c * Math.sin(e));
      }
      return tp;
    };
    const spins = [...Array.from({ length: 27 }, (_, i) => 0.05 * (i + 1)), BURST.max];
    let worst = 0;
    for (const spin of spins) {
      for (const w of [0.25, 0.5, 0.75, 1]) {
        for (let d = 0; d < 360; d += 0.5) {
          const th = d * (Math.PI / 180);
          const exact = inverse(th, spin * w, 40);
          expect(Math.abs(exact - spin * w * burstPattern(exact) - th)).toBeLessThan(1e-12);
          worst = Math.max(worst, Math.abs(inverse(th, spin * w, newtonSteps(spin)) - exact));
        }
      }
    }
    expect(worst).toBeLessThan(1e-9);
    expect(newtonSteps(0.2)).toBe(2);
    expect(newtonSteps(0.5)).toBe(3);
    expect(newtonSteps(BURST.max)).toBe(6);
    expect(newtonSteps(-BURST.max)).toBe(6);
    const twice = orbUniforms(input(10.7, [
      { kind: "burst", at: 10, strength: 1 },
      { kind: "burst", at: 10.05, strength: 1 },
    ], IDLE_ACTIVITY, "ultra", 3));
    expect(twice.spin).toBeCloseTo(BURST.max, 9);
    expect(spinAt(BURST_LIFE - 1e-9).angle).toBeCloseTo(0, 6);
    expect(spinAt(BURST_LIFE)).toEqual({ angle: 0, speed: 0 });
    expect(growthAt(BURST_GROWTH.rise)).toBeCloseTo(0.088, 9);
    expect(growthAt(BURST_GROWTH.rise / 2)).toBeLessThan(0.088 / 2); // accelerating, as in the clip
    expect(growthAt(BURST_GROWTH.rise + BURST_GROWTH.ret)).toBe(0);
    expect(burstLightAt(BURST_GROWTH.rise + BURST_GROWTH.ret)).toBe(0);
    expect(IMPULSE_LIFE.burst).toBe(BURST_LIFE);
    // after the burst every parameter is at rest again, and the next dwell draws the exact art
    const u = orbUniforms(input(10 + BURST_LIFE, [{ kind: "burst", at: 10, strength: 1 }], IDLE_ACTIVITY, "ultra", 3));
    expect(atRestAt(u)).toBe(true);
  });

  it("holds the idle cycle while a burst plays, so every burst has the same shape", () => {
    // (Day 2.1, new)
    expect(holdAt(-0.01)).toBe(0);
    expect(holdAt(0)).toBe(0);
    expect(holdAt(0.5)).toBe(1);
    expect(holdAt(BURST_LIFE)).toBe(0);
    expect(burstHold([{ kind: "wake", at: 0, strength: 1 }], 0.5 + WAKE_PULSE_DELAY)).toBe(1);
    expect(burstHold([{ kind: "pulse", at: 0, strength: 1 }], 0.5)).toBe(0);
    const c = new MotionController();
    c.start(0);
    c.sample(0);
    for (let t = 16; t <= 1000; t += 16) c.sample(t);
    c.emit({ type: "activity", state: "alert" }, 1000);
    const before = (c as unknown as { cycle: number }).cycle;
    for (let t = 1016; t <= 1900; t += 16) c.sample(t);
    const during = (c as unknown as { cycle: number }).cycle;
    // the clock barely moves during the hold (it eases in over 80 ms)
    expect((during - before) * CYCLE.period).toBeLessThan(0.08);
    // (burst re-fit) once the burst is over, the clock runs again: a whole cycle more within 2.5 s
    for (let t = 1916; t <= 1000 + BURST_LIFE * 1000 + 2500; t += 16) c.sample(t);
    expect((c as unknown as { cycle: number }).cycle).toBeGreaterThan(during + 1);
  });

  it("lights the circuitry within its budget: no bloom washes over the detail", () => {
    // (Day 2.1) the trail checks are gone with the trails; the budgets are unchanged
    // difference from the same moment without the impulse
    const boost = (kind: Impulse["kind"]) => {
      let core: [number, number] = [0, 0];
      let shell: [number, number] = [0, 0];
      let glow = 0;
      let halo = 0;
      let front = 0;
      for (let t = 5; t < 8; t += 0.01) {
        const a = orbUniforms(input(t, [{ kind, at: 5, strength: 1 }]));
        const b = orbUniforms(input(t));
        const dc = a.gain[0] - b.gain[0];
        const ds = a.gain[1] - b.gain[1];
        core = [Math.min(core[0], dc), Math.max(core[1], dc)];
        shell = [Math.min(shell[0], ds), Math.max(shell[1], ds)];
        glow = Math.max(glow, a.glow[0]);
        halo = Math.max(halo, Math.abs(a.glow[1] - b.glow[1]));
        front = Math.max(front, ...a.pulses.map((p) => p[2]));
      }
      return { core, shell, glow, halo, front };
    };
    const wake = boost("wake");
    // a wake starts in the core and stays a modest lift; its pulse front is light in the circuits, not a flash
    expect(wake.core[1]).toBeGreaterThan(wake.shell[1]);
    expect(wake.core[1]).toBeLessThanOrEqual(0.061);
    expect(wake.shell[1]).toBeLessThanOrEqual(0.041);
    expect(wake.front).toBeLessThanOrEqual(0.28 + 1e-9);
    expect(wake.glow).toBeLessThanOrEqual(0.062);
    // the wide halo never flares with an impulse (it would spill light below the Orb, rule I-3)
    expect(wake.halo).toBe(0);
    // the reference burst (spec §6.7): the shell brightens by about 6.6 % while the core dims by about 4 %
    const burst = boost("burst");
    expect(burst.shell[1]).toBeGreaterThan(0.06);
    expect(burst.shell[1]).toBeLessThanOrEqual(0.067);
    expect(burst.core[0]).toBeLessThan(-0.035);
    expect(burst.core[1]).toBeLessThanOrEqual(1e-9);
    expect(burst.front).toBeLessThanOrEqual(0.22 + 1e-9);
    // ...and it is a change of gain and of structure, not of bloom: the bloom stays at its rest level (0.03)
    expect(burst.glow).toBeLessThanOrEqual(0.044);
    expect(burst.halo).toBe(0);
  });

  it("sends the wake's pulse through the circuitry just after the recognition", () => {
    const w: Impulse[] = [{ kind: "wake", at: 2, strength: 1 }];
    expect(pulseFronts(w, 2 + WAKE_PULSE_DELAY / 2)).toHaveLength(0);
    const [p] = pulseFronts(w, 2.4);
    expect(p?.radius).toBeCloseTo((0.4 - WAKE_PULSE_DELAY) * 1.35);
    expect(pulseFronts(w, 4)).toHaveLength(0); // gone once it has crossed the Orb
  });

  it("twinkles only the art's own particles, on the animated tiers that can afford it", () => {
    // (Day 2.1, replaces "runs the light the way the reference clip does": the light field and streams are gone)
    const mid = CYCLE.dwell + CYCLE.stroke / 2;
    expect(orbUniforms(input(mid, [], IDLE_ACTIVITY, "ultra")).twinkle).toBeGreaterThan(0);
    expect(orbUniforms(input(mid, [], IDLE_ACTIVITY, "low")).twinkle).toBe(0);
    expect(TIERS.low.twinkle).toBe(false);
    // its clock wraps only at a cycle boundary, inside the dwell, where it is off
    const u = orbUniforms(input(0, [], IDLE_ACTIVITY, "ultra", 64 + 0.5));
    expect(u.twinkleTime).toBeCloseTo(0.5 * CYCLE.period, 9);
    expect(TIERS.ultra.iterations).toBeGreaterThanOrEqual(TIERS.balanced.iterations);
  });

  it("adapts quality down on late frames, never below low, and back up after a clean run", () => {
    let s = adaptStart("ultra", 0);
    let t = 0;
    const feed = (ms: number, interval: number) => {
      const end = t + ms;
      while (t < end) {
        t += interval;
        s = adaptTier(s, interval, t);
      }
    };
    feed(2100, 40); // one bad window is not enough
    expect(s.tier).toBe("ultra");
    feed(2100, 40);
    expect(s.tier).toBe("balanced");
    feed(4500, 80);
    expect(s.tier).toBe("low");
    feed(10000, 200);
    expect(s.tier).toBe("low"); // the Orb keeps its life on the slowest machine
    feed(22000, 33);
    expect(s.tier).toBe("balanced");
    expect(initialAutoTier(4, 8)).toBe("balanced"); // the reference Chromebook starts lighter
    expect(initialAutoTier(8, 4)).toBe("balanced");
    expect(initialAutoTier(8, 8)).toBe("ultra");
  });
});

describe("choreography", () => {
  type Call = { id: string; frames: Keyframe[]; o: KeyframeAnimationOptions };
  let calls: Call[];
  beforeEach(() => {
    calls = [];
    (Element.prototype as unknown as { animate: unknown }).animate = function (this: Element, frames: Keyframe[], o: KeyframeAnimationOptions) {
      calls.push({ id: this.id, frames, o });
      return { finished: Promise.resolve(), cancel() {}, pause() {}, addEventListener() {} } as unknown as Animation;
    };
  });
  afterEach(() => {
    delete (Element.prototype as unknown as { animate?: unknown }).animate;
    motion.reset();
  });

  const dashboard = () => {
    const root = document.createElement("div");
    root.innerHTML = `
      <section id="L2" data-motion="panel" data-motion-from="start" data-motion-order="2"><div id="L2a" data-motion="item"></div><div id="L2b" data-motion="item"></div></section>
      <section id="R2" data-motion="panel" data-motion-from="end" data-motion-order="2"><div id="R2a" data-motion="item"></div></section>
      <section id="L3" data-motion="panel" data-motion-order="3"></section>
      <section id="T0" data-motion="panel" data-motion-from="top" data-motion-order="0"></section>`;
    document.body.append(root);
    return root;
  };
  const of = (id: string) => calls.filter((c) => c.id === id);
  const delay = (id: string) => of(id)[0]!.o.delay;

  it("staggers groups by order, opens mirrored pairs together and follows with their contents", () => {
    const c = reveal(dashboard(), { delay: 100 });
    expect(delay("T0")).toBe(100);
    expect(delay("L2")).toBe(100 + STAGGER.loose);
    expect(delay("R2")).toBe(delay("L2")); // the two columns open as a pair
    expect(delay("L3")).toBe(100 + 2 * STAGGER.loose);
    expect(delay("L2a")).toBe(delay("L2")! + 140);
    expect(delay("L2b")).toBe(delay("L2a")! + STAGGER.tight);
    expect(c.groupsAt).toBe(100);
    expect(c.membersAt).toBe(delay("L2a"));
    expect(c.duration).toBe(delay("L3")! + DURATION.slow + 80);
    // each panel: travel from its own side, and light that rises over the whole reveal (no pop)
    const [travel, light] = of("L2") as [Call, Call];
    expect(travel.frames[0]).toMatchObject({ translate: "-16px 0", scale: "0.985" });
    expect(of("R2")[0]!.frames[0]).toMatchObject({ translate: "16px 0" });
    expect(light.frames).toEqual([
      { opacity: 0, clipPath: "inset(0 0 100% 0)" },
      { opacity: 1, clipPath: "inset(0 0 0 0)" },
    ]);
    expect(light.o).toMatchObject({ duration: DURATION.slow, easing: EASE.standard });
  });

  it("mirrors the travel in Arabic", () => {
    reveal(dashboard(), { rtl: true });
    expect(of("L2")[0]!.frames[0]).toMatchObject({ translate: "16px 0" });
  });

  it("closes in reverse order and holds the last frame until the view unmounts", () => {
    conceal(dashboard());
    const exit = (id: string) => of(id).at(-1)!.o;
    expect(exit("L3").delay).toBeLessThan(exit("L2").delay!);
    expect(exit("L2").delay).toBe(exit("R2").delay);
    expect(exit("L2").delay).toBeLessThan(exit("T0").delay!);
    expect(exit("T0").fill).toBe("both");
    expect(exit("L2a").fill).toBe("both");
  });

  it("keeps every change under reduced motion, as short fades without travel", () => {
    motion.setReduced(true);
    const c = reveal(dashboard(), { delay: 300 });
    expect(of("L2")).toHaveLength(1); // the travel is dropped, the light remains
    // the timeline reported to the controller is the one that plays: everything is in within a moment
    expect(c.duration).toBeLessThanOrEqual(DURATION.instant + DURATION.fast);
    expect(c.membersAt).toBeLessThanOrEqual(DURATION.instant);
    for (const c of calls) {
      for (const f of c.frames) expect(Object.keys(f).filter((k) => k !== "offset" && k !== "easing")).toEqual(["opacity"]);
      expect(c.o.duration).toBeLessThanOrEqual(DURATION.fast);
      expect(c.o.delay).toBeLessThanOrEqual(DURATION.instant);
    }
  });
});

describe("Presence", () => {
  afterEach(() => {
    delete (Element.prototype as unknown as { animate?: unknown }).animate;
  });

  it("mounts and unmounts at once where the browser cannot animate", () => {
    const { rerender } = render(<Presence show>{<p>inside</p>}</Presence>);
    expect(screen.getByText("inside")).toBeInTheDocument();
    rerender(<Presence show={false}>{<p>inside</p>}</Presence>);
    expect(screen.queryByText("inside")).toBeNull();
  });

  it("keeps a leaving view inert and hidden from assistive technology until its exit ends", async () => {
    let finish!: () => void;
    const done = new Promise<void>((r) => (finish = r));
    (Element.prototype as unknown as { animate: unknown }).animate = () =>
      ({ finished: done, cancel() {}, pause() {}, addEventListener() {} }) as unknown as Animation;
    const { rerender } = render(
      <Presence show>
        <button data-motion="item">inside</button>
      </Presence>,
    );
    rerender(
      <Presence show={false}>
        <button data-motion="item">inside</button>
      </Presence>,
    );
    const wrap = screen.getByText("inside").closest(".vx-presence")!;
    expect(wrap).toHaveAttribute("aria-hidden", "true");
    expect(wrap).toHaveAttribute("inert");
    expect(wrap).toHaveAttribute("data-motion-state", "leaving");
    finish();
    await waitFor(() => expect(screen.queryByText("inside")).toBeNull());
  });
});

describe("navigation commands", () => {
  it("open workspaces in English and Arabic, with or without the wake word", () => {
    expect(parseCommand("Vector, open Research")).toEqual({ kind: "open", screen: "research", label: "dock.research" });
    expect(parseCommand("hey vector show me the agents workspace")).toMatchObject({ kind: "open", screen: "agents" });
    expect(parseCommand("V.E.C.T.O.R. go to memory.")).toMatchObject({ kind: "open", screen: "memory" });
    expect(parseCommand("open settings please")).toMatchObject({ kind: "open", screen: "settings" });
    expect(parseCommand("فيكتور، افتح البحث")).toMatchObject({ kind: "open", screen: "research" });
    expect(parseCommand("اعرض الإعدادات")).toMatchObject({ kind: "open", screen: "settings" });
  });

  it("close, return to the dashboard or go home", () => {
    expect(parseCommand("Vector, close")).toEqual({ kind: "close" });
    expect(parseCommand("open the dashboard")).toEqual({ kind: "dashboard" });
    expect(parseCommand("Vector, go home")).toEqual({ kind: "home" });
    expect(parseCommand("فيكتور، ارجع إلى الرئيسية")).toEqual({ kind: "home" });
  });

  it("leave everything else to the conversation", () => {
    expect(parseCommand("What is DNS?")).toBeNull();
    expect(parseCommand("open the pod bay doors")).toBeNull();
    expect(parseCommand("")).toBeNull();
  });

  it("can never switch on a camera or microphone", () => {
    for (const t of ["open camera", "Vector, open the camera", "show me the camera", "افتح الكاميرا", "open microphone", "turn on the mic", "start listening"]) {
      expect(parseCommand(t)).toBeNull();
    }
  });
});

describe("privacy", () => {
  it("only the voice module asks for the microphone, only the camera module for the camera, and nothing for the screen", () => {
    const root = src("");
    const files = (readdirSync(root, { recursive: true }) as string[]).filter((f) => /\.(ts|tsx|js)$/.test(f) && !f.split(/[\\/]/).includes("test"));
    expect(files.length).toBeGreaterThan(50);
    const read = (f: string) => readFileSync(join(root, f), "utf8");
    const mic = files.filter((f) => /getUserMedia/.test(read(f))).map((f) => f.replace(/\\/g, "/"));
    // Day 3: the microphone, started only from the mic button (voice.test.ts); Day 5: the camera, started only
    // from the workspace's "Allow and start" button after consent (perception.test.ts)
    expect(mic.sort()).toEqual(["perception/camera.ts", "voice/capture.ts"]);
    expect(read("voice/capture.ts")).toMatch(/video: false/);
    expect(read("perception/camera.ts")).toMatch(/getUserMedia\(\{ video, audio: false \}\)/);
    const devices = files.filter((f) => /enumerateDevices/.test(read(f))).map((f) => f.replace(/\\/g, "/"));
    expect(devices).toEqual(["perception/camera.ts"]); // camera selection; labels never leave the page
    const others = files.filter((f) => /getDisplayMedia|FaceDetector/.test(read(f)));
    expect(others).toEqual([]); // no screen capture, no face detection
    // Directive #3 step 4 allows the browser's speech APIs, labelled: one module, push-to-talk, and never
    // before the owner agreed to the notice that says where the audio goes (browserSpeech.test.ts)
    const browser = files.filter((f) => /SpeechRecognition|speechSynthesis|SpeechSynthesisUtterance/.test(read(f))).map((f) => f.replace(/\\/g, "/"));
    expect(browser).toEqual(["voice/browserSpeech.ts"]);
    expect(read("voice/browserSpeech.ts")).toMatch(/if \(!this\.consented && !this\.pageConsent\) return false;/);
  });
});

describe("text and data feedback", () => {
  it("lights a live value when it changes, not when it first appears", () => {
    const view = render(<LiveValue text="42%" />);
    const first = view.container.querySelector("span")!;
    expect(first.className).toBe("");
    view.rerender(<LiveValue text="42%" />);
    expect(view.container.querySelector("span")).toBe(first); // same value: nothing happens
    view.rerender(<LiveValue text="57%" />);
    const lit = view.container.querySelector("span")!;
    expect(lit).not.toBe(first); // a new element, so the flash plays again on every change
    expect(lit.className).toBe("vx-value-flash");
    expect(lit.textContent).toBe("57%");
  });

  it("lets loading text breathe until the data arrives", () => {
    const panel = (data: Parameters<typeof ModulesPanel>[0]["data"]) => (
      <I18nProvider initial="en"><ModulesPanel data={data} onMore={() => {}} /></I18nProvider>
    );
    const view = render(panel(null));
    const states = () => [...view.container.querySelectorAll(".vx-module-state")];
    expect(states().length).toBeGreaterThan(0);
    expect(states().every((e) => e.classList.contains("vx-loading"))).toBe(true);
    const reasoning = { id: "core.reasoning", name: "Reasoning", phase: 1, maturity: "M3", notes: "" };
    view.rerender(panel({ labels: {}, items: [reasoning] } as unknown as Parameters<typeof ModulesPanel>[0]["data"]));
    // the listed module settles; the ones the data does not list keep waiting
    expect(states().map((e) => e.classList.contains("vx-loading"))).toEqual([false, true, true, true]);
    expect(states()[0]!.textContent).not.toMatch(/loading/i);
  });
});

describe("render loops", () => {
  // jsdom has no canvas: a 2D context that accepts the waveform's drawing calls and does nothing
  const fake2d = {
    scale() {}, clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, closePath() {}, fill() {}, stroke() {},
    createLinearGradient: () => ({ addColorStop() {} }),
  } as unknown as CanvasRenderingContext2D;
  const realGetContext = HTMLCanvasElement.prototype.getContext;
  const setVisibility = (state: "visible" | "hidden") => {
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
    document.dispatchEvent(new Event("visibilitychange"));
  };
  beforeEach(() => {
    HTMLCanvasElement.prototype.getContext = (() => fake2d) as unknown as typeof realGetContext;
  });
  afterEach(() => {
    HTMLCanvasElement.prototype.getContext = realGetContext;
    delete (document as { visibilityState?: unknown }).visibilityState;
  });

  it("counts the waveform's loop only while its panel is mounted and the page is visible", () => {
    const base = runningLoops();
    const view = render(<I18nProvider initial="en"><IntelligencePanel state="idle" /></I18nProvider>);
    expect(runningLoops()).toBe(base + 1);
    setVisibility("hidden");
    expect(runningLoops()).toBe(base);
    setVisibility("hidden"); // a repeated event never counts twice
    expect(runningLoops()).toBe(base);
    setVisibility("visible");
    expect(runningLoops()).toBe(base + 1);
    view.unmount();
    expect(runningLoops()).toBe(base);
  });

  it("runs no waveform loop under reduced motion or the static tier, and still draws its frame", () => {
    const base = runningLoops();
    let strokes = 0;
    const counting = { ...fake2d, stroke: () => { strokes += 1; } } as unknown as CanvasRenderingContext2D;
    HTMLCanvasElement.prototype.getContext = (() => counting) as unknown as typeof realGetContext;
    const panel = (state: CoreState) => <I18nProvider initial="en"><IntelligencePanel state={state} /></I18nProvider>;
    act(() => motion.setReduced(true));
    try {
      const view = render(panel("idle"));
      expect(runningLoops()).toBe(base);
      expect(strokes).toBeGreaterThan(0); // the still frame
      const drawn = strokes;
      view.rerender(panel("thinking"));
      expect(strokes).toBeGreaterThan(drawn); // a new state repaints it, still without a loop
      expect(runningLoops()).toBe(base);
      act(() => motion.setReduced(false));
      expect(runningLoops()).toBe(base + 1); // motion again: the loop runs at the tier's rate
      act(() => motion.setTierSetting("static"));
      expect(runningLoops()).toBe(base);
      view.unmount();
      expect(runningLoops()).toBe(base);
    } finally {
      act(() => {
        motion.setReduced(false);
        motion.setTierSetting("auto");
      });
    }
  });
});
