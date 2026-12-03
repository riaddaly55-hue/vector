/**
 * Full-stage WebGL scene behind the HUD panels: overhead beams and haze, reflective floor,
 * layered pedestal and the Energy Core orb with its state motifs. Loaded lazily (separate
 * chunk) so the HUD shell stays light on the 4 GB reference Chromebook.
 */
import { Color, Group, Scene, WebGLRenderer } from "three";
import type { CoreState } from "./EnergyCore";
import { buildEnvironment } from "./environment";
import { buildMotifs, type Motif } from "./motifs";
import { buildOrb } from "./orb";
import { createStageCamera, STAGE_H, STAGE_W } from "./stageCamera";

export type QualityTier = "static" | "low" | "balanced" | "ultra";

interface StyleTarget {
  color: Color;
  edge: Color;
  energy: number;
  speed: number;
  sway: number; // amplitude of the orb's slow sway (rad)
  pulse: number;
  glow: number;
  motif: Partial<Record<Motif, number>>;
}

const CYAN = new Color("#9fe9ff");
const WHITE = new Color("#f2fbff");
const RED = new Color("#ff3b4a");
const RED_EDGE = new Color("#ffb0b0");

const STYLES: Record<CoreState, StyleTarget> = {
  startup: { color: CYAN, edge: WHITE, energy: 0.6, speed: 0.6, sway: 0.08, pulse: 0.3, glow: 0.6, motif: {} },
  idle: { color: CYAN, edge: WHITE, energy: 1.0, speed: 1.0, sway: 0.06, pulse: 0.04, glow: 1.0, motif: {} },
  listening: { color: CYAN, edge: WHITE, energy: 0.8, speed: 1.6, sway: 0.12, pulse: 0.1, glow: 0.8, motif: { wave: 1 } },
  thinking: { color: CYAN, edge: WHITE, energy: 0.9, speed: 2.4, sway: 0.25, pulse: 0.1, glow: 0.65, motif: { geo: 1 } },
  processing: { color: CYAN, edge: WHITE, energy: 0.9, speed: 2.4, sway: 0.25, pulse: 0.1, glow: 0.65, motif: { geo: 1 } },
  executing: { color: CYAN, edge: WHITE, energy: 0.6, speed: 1.8, sway: 0.4, pulse: 0.05, glow: 0.35, motif: { ring: 1 } },
  responding: { color: CYAN, edge: WHITE, energy: 0.9, speed: 1.8, sway: 0.12, pulse: 0.2, glow: 0.75, motif: { smooth: 1 } },
  alert: { color: RED, edge: RED_EDGE, energy: 0.7, speed: 2.0, sway: 0.15, pulse: 0.5, glow: 0.7, motif: { tri: 1 } },
  error: { color: RED, edge: RED_EDGE, energy: 0.5, speed: 0.4, sway: 0.03, pulse: 0.1, glow: 0.6, motif: {} },
};

export interface CoreRenderer {
  setState(state: CoreState): void;
  /** Tint for the non-alert states (Settings accent); null restores the default cyan. */
  setAccent(hex: string | null): void;
  /** CSS size of the canvas in stage pixels and the device pixels per stage pixel. */
  resize(width: number, height: number, devicePxPerStagePx: number): void;
  dispose(): void;
}

export function createCoreRenderer(
  canvas: HTMLCanvasElement,
  opts: {
    tier: QualityTier;
    reducedMotion: boolean;
    still?: number;
    /** Render only this sub-rectangle of the stage (stage px); used by the dev gallery. */
    window?: { x: number; y: number; w: number; h: number };
    /** Called after each drawn frame with its CPU-side render time (ms); used by the perf probe. */
    onFrame?: (ms: number) => void;
  },
): CoreRenderer {
  const { tier } = opts;
  const animate = tier !== "static" && opts.still === undefined;
  const low = tier === "low" || tier === "static";
  const renderer = new WebGLRenderer({
    canvas,
    alpha: true,
    antialias: !low,
    premultipliedAlpha: true,
    powerPreference: tier === "ultra" ? "high-performance" : "low-power",
  });
  renderer.setClearColor(0x000000, 0);
  const maxRatio = tier === "ultra" ? 2 : tier === "balanced" ? 1.25 : 0.85;
  const frameInterval = tier === "ultra" ? 0 : 1000 / 30; // cap at 30 fps outside the ultra tier

  const scene = new Scene();
  const camera = createStageCamera(opts.window);
  const style = STYLES.idle;
  const color = style.color.clone();
  const edge = style.edge.clone();
  const shared = {
    uTime: { value: 0 },
    uEnergy: { value: style.energy },
    uGlow: { value: style.glow },
    uColor: { value: color },
    uEdge: { value: edge },
  };
  const envGlow = { value: 1 };
  const envShared = { ...shared, uGlow: envGlow };

  const env = buildEnvironment(envShared, opts.window);
  scene.add(env.atmosphere, env.floor, env.pedestal);
  const orbRoot = new Group();
  const orb = buildOrb(shared, { low, pixelRatio: 1 });
  orbRoot.add(orb.group);
  scene.add(orbRoot);
  const motifs = buildMotifs(shared, 1, CYAN);
  scene.add(motifs.group);

  // Accent tint used wherever a style asks for the default cyan.
  const accent = CYAN.clone();
  const accentEdge = WHITE.clone();
  const tint = (c: Color) => (c === CYAN ? accent : c === WHITE ? accentEdge : c);
  let target: StyleTarget = style;
  let current = { ...style };
  let raf = 0;
  let last = performance.now();
  let lastDraw = 0;
  let t = opts.still ?? 0;
  let disposed = false;
  const speedScale = opts.reducedMotion ? 0.15 : 1;

  const probePixel = new Uint8Array(4);
  const step = (dt: number) => {
    const k = dt <= 0 ? 1 : 1 - Math.exp(-dt * 4);
    current = {
      ...current,
      energy: current.energy + (target.energy - current.energy) * k,
      speed: current.speed + (target.speed - current.speed) * k,
      sway: current.sway + (target.sway - current.sway) * k,
      pulse: current.pulse + (target.pulse - current.pulse) * k,
      glow: current.glow + (target.glow - current.glow) * k,
    };
    color.lerp(tint(target.color), k);
    edge.lerp(tint(target.edge), k);
    t += dt * current.speed * speedScale;
    shared.uTime.value = t;
    shared.uEnergy.value = current.energy;
    shared.uGlow.value = current.glow * (1 + current.pulse * Math.sin(t * 5.0) * 0.5);
    envGlow.value = 0.85 + 0.15 * current.glow;
    // The orb sways around its fitted rest pose instead of spinning away from it.
    orbRoot.rotation.set(Math.sin(t * 0.17) * current.sway * 0.4, Math.sin(t * 0.23) * current.sway, 0);
    motifs.update(dt, t, target.motif, k);
    const t0 = opts.onFrame ? performance.now() : 0;
    renderer.render(scene, camera);
    if (opts.onFrame) {
      // A 1-pixel readback forces the frame to complete (gl.finish() may return early), so
      // the measured time includes GPU/rasteriser work and tiers are comparable.
      const gl = renderer.getContext();
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, probePixel);
      opts.onFrame(performance.now() - t0);
    }
  };

  const frame = (now: number) => {
    if (disposed) return;
    raf = requestAnimationFrame(frame);
    if (now - lastDraw < frameInterval) return;
    lastDraw = now;
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    step(dt);
  };

  const start = () => {
    cancelAnimationFrame(raf);
    if (animate) {
      last = performance.now();
      raf = requestAnimationFrame(frame);
    } else {
      step(0);
    }
  };

  const onVisibility = () => {
    if (!animate || disposed) return;
    cancelAnimationFrame(raf);
    if (document.visibilityState === "visible") start();
  };
  document.addEventListener("visibilitychange", onVisibility);

  return {
    setState(state) {
      target = STYLES[state];
      if (!animate) step(0);
    },
    setAccent(hex) {
      if (hex) {
        // the orb is a pale tint of the accent; edges stay near white
        accent.set(hex).lerp(new Color("#ffffff"), 0.45);
        accentEdge.set(hex).lerp(new Color("#ffffff"), 0.85);
      } else {
        accent.copy(CYAN);
        accentEdge.copy(WHITE);
      }
      if (!animate) step(0);
    },
    resize(width, height, scale) {
      renderer.setPixelRatio(Math.min(scale, maxRatio));
      renderer.setSize(width || STAGE_W, height || STAGE_H, false);
      start();
    },
    dispose() {
      disposed = true;
      cancelAnimationFrame(raf);
      document.removeEventListener("visibilitychange", onVisibility);
      orb.dispose();
      env.dispose();
      motifs.dispose();
      renderer.dispose();
    },
  };
}
