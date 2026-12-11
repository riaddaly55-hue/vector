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
import {
  adaptStart, adaptTier, IDENTITY_UNIFORMS, IDLE_ACTIVITY, initialAutoTier, MAX_ROTATION_DEG, orbUniforms,
  pulseFronts, stateActivity, stillUniforms, STREAM_SPEED, TRAIL_MAX, WAKE_PULSE_DELAY,
  type Impulse, type MotionInput, type QualityTier,
} from "../orb/motion";
import type { CoreState } from "../orb/states";

// (a `new URL()` with a variable path would be rewritten by Vite's asset handling, as in brand.test.ts)
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = (rel: string) => join(SRC, rel);
const DEG = Math.PI / 180;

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
  const input = (t: number, impulses: Impulse[] = [], activity = IDLE_ACTIVITY, tier: QualityTier = "balanced"): MotionInput => ({
    t,
    flowPhase: t,
    corePhase: t,
    activity,
    impulses,
    tier,
  });

  it("starts from the exact art: no motion at all at phase 0", () => {
    const u = orbUniforms(input(0, [{ kind: "wake", at: 0, strength: 1 }]));
    expect(u.env).toBe(0);
    expect(u.rot).toEqual([0, 0, 0, 0]);
    expect(u.gain).toEqual([1, 1]);
    expect(u.glow).toEqual([0, 0]);
    expect([u.streamAmp, u.shimmer, u.trail, u.sparks]).toEqual([0, 0, 0, 0]);
    expect(u.pulses.every((p) => p[2] === 0)).toBe(true);
    expect(stillUniforms(0, "ultra").env).toBe(0);
    expect(orbUniforms(input(12, [], IDLE_ACTIVITY, "static"))).toEqual({ ...IDENTITY_UNIFORMS, time: 12 });
    // gate V-4 at the unit level: at phase 0 no state changes anything, whatever its level
    for (const s of STATES) {
      expect(orbUniforms(input(0, [], stateActivity(s, 1)))).toEqual({ ...IDENTITY_UNIFORMS, time: 0, octaves: 2 });
    }
  });

  it("keeps every structural rotation within its bound in every state and impulse", () => {
    const impulses: Impulse[] = [
      { kind: "wake", at: 3, strength: 1 },
      { kind: "burst", at: 3.2, strength: 1 },
      { kind: "burst", at: 7, strength: 1 },
    ];
    for (const s of STATES) {
      const a = stateActivity(s, 1);
      for (let t = 0; t < 12; t += 0.02) {
        for (const r of orbUniforms(input(t, impulses, a, "ultra")).rot) expect(Math.abs(r)).toBeLessThanOrEqual(MAX_ROTATION_DEG * DEG + 1e-12);
      }
    }
  });

  it("lights the circuitry within its budget: no bloom washes over the detail", () => {
    // difference from the same moment without the impulse
    const boost = (kind: Impulse["kind"]) => {
      let core: [number, number] = [0, 0];
      let shell: [number, number] = [0, 0];
      let glow = 0;
      let halo = 0;
      let front = 0;
      let trail = 0;
      for (let t = 5; t < 8; t += 0.01) {
        const a = orbUniforms(input(t, [{ kind, at: 5, strength: 1 }]));
        const b = orbUniforms(input(t));
        const dc = a.gain[0] - b.gain[0];
        const ds = a.gain[1] - b.gain[1];
        core = [Math.min(core[0], dc), Math.max(core[1], dc)];
        shell = [Math.min(shell[0], ds), Math.max(shell[1], ds)];
        glow = Math.max(glow, a.glow[0]);
        halo = Math.max(halo, Math.abs(a.glow[1] - b.glow[1]));
        trail = Math.max(trail, a.trail);
        front = Math.max(front, ...a.pulses.map((p) => p[2]));
      }
      return { core, shell, glow, halo, front, trail };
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
    // the trails are fine: faint added light, even at the wake's fastest flow
    expect(wake.trail).toBeGreaterThan(0);
    expect(wake.trail).toBeLessThanOrEqual(TRAIL_MAX);
    expect(TRAIL_MAX).toBeLessThanOrEqual(0.15);
    // the reference burst (spec §6.7): the shell brightens by about 6.6 % while the core dims by about 4 %
    const burst = boost("burst");
    expect(burst.shell[1]).toBeGreaterThan(0.06);
    expect(burst.shell[1]).toBeLessThanOrEqual(0.067);
    expect(burst.core[0]).toBeLessThan(-0.035);
    expect(burst.core[1]).toBeLessThanOrEqual(1e-9);
    expect(burst.front).toBeLessThanOrEqual(0.22 + 1e-9);
    // ...and it is a change of gain, not of bloom: the bloom stays close to its rest level (0.03)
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

  it("runs the light the way the reference clip does, and wraps it without a seam", () => {
    // shell counter-clockwise, core clockwise (spec §5)
    expect(STREAM_SPEED.shell).toBeLessThan(0);
    expect(STREAM_SPEED.core).toBeGreaterThan(0);
    const u = orbUniforms({ ...input(30), flowPhase: 1e6, corePhase: 1e6 });
    expect(u.streams[0]).toBeGreaterThanOrEqual(0);
    expect(u.streams[0]).toBeLessThan(2 * Math.PI);
    expect(u.streams[1]).toBeGreaterThanOrEqual(0);
    expect(u.streams[1]).toBeLessThan(64 * 0.06);
    expect(u.streams[2]).toBeGreaterThanOrEqual(0);
    expect(u.streams[2]).toBeLessThan(2 * Math.PI);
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
  it("no interface code asks for the camera or microphone", () => {
    const root = src("");
    const files = (readdirSync(root, { recursive: true }) as string[]).filter((f) => /\.(ts|tsx)$/.test(f) && !f.split(/[\\/]/).includes("test"));
    expect(files.length).toBeGreaterThan(50);
    const offenders = files.filter((f) => /getUserMedia|getDisplayMedia|enumerateDevices|SpeechRecognition/.test(readFileSync(join(root, f), "utf8")));
    expect(offenders).toEqual([]);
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
