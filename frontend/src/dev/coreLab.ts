/**
 * Fitting lab: renders the orb in its rest pose inside the 460×460 stage window around the
 * orb centre and scores it against a reference luminance map (see fit_core.cjs).
 */
import { Color, Scene, WebGLRenderer } from "three";
import { buildEnvironment } from "../components/core/environment";
import { FOLD_LOOK, REFERENCE_FOLDS } from "../components/core/foldData";
import { buildOrb } from "../components/core/orb";
import { createFoldSilk, type Fold } from "../components/core/folds";
import { fromVector } from "../components/core/silk";
import { createStageCamera, ORB_X, ORB_Y } from "../components/core/stageCamera";

const SIZE = 460;
const N = SIZE / 2;
const canvas = document.getElementById("c") as HTMLCanvasElement;
const renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.setSize(SIZE, SIZE, false);
// ?bg=0: transparent clear, so a render can be composited over the production backdrop.
renderer.setClearColor(0x000000, new URLSearchParams(location.search).get("bg") === "0" ? 0 : 1);
const scene = new Scene();
const camera = createStageCamera({ x: ORB_X - SIZE / 2, y: ORB_Y - SIZE / 2, w: SIZE, h: SIZE });
const shared = {
  uTime: { value: 0 },
  uEnergy: { value: 1 },
  uGlow: { value: 1 },
  uColor: { value: new Color("#9fe9ff") },
  uEdge: { value: new Color("#f2fbff") },
};
const params = new URLSearchParams(location.search);
// Default: the production orb (parametric silk, measured glass). ?silk=folds: the traced fold
// sheets (scripts/visual_qa/core_design). ?glass=unit: the unit glass sphere the parametric silk's
// material was first fitted in (to reproduce the earlier fits).
const orb = buildOrb(shared, {
  low: false,
  pixelRatio: 1,
  folds: params.get("silk") === "folds" ? { silk: createFoldSilk(shared, REFERENCE_FOLDS, { low: false }), look: FOLD_LOOK } : undefined,
  glass: params.get("glass") === "unit" ? "unit" : "measured",
});
scene.add(orb.group);
// Same atmosphere layer (beams, haze) that production draws behind the orb, so the fit does
// not compensate for missing background light. ?env=0 renders the orb alone (Round A/B lab).
const env = params.get("env") !== "0" ? buildEnvironment({ ...shared, uGlow: { value: 1 } }, { x: ORB_X - SIZE / 2, y: ORB_Y - SIZE / 2, w: SIZE, h: SIZE }) : null;
if (env) scene.add(env.atmosphere);

const gl = renderer.getContext();
const raw = new Uint8Array(SIZE * SIZE * 4);
let ref: Float32Array | null = null;
let refBlur: Float32Array | null = null;
let refGrad: Float32Array | null = null;
let refCoarse: Float32Array | null = null;
// Scoring disc (in 230-px units; the orb radius is ~111). The default covers the whole orb
// including its glass rim, matching the "core" disc of compare.py. ?mask=101 restores the
// interior-only disc used by the Round-B geometry search.
const mask = new Uint8Array(N * N);
const MASK_R = Number(params.get("mask") ?? 114);
for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) mask[y * N + x] = Math.hypot(x - N / 2 + 0.5, y - N / 2 + 0.5) < MASK_R ? 1 : 0;

function blur(a: Float32Array, passes = 2): Float32Array {
  let cur = a;
  for (let pass = 0; pass < passes; pass++) {
    const out = new Float32Array(N * N);
    for (let y = 0; y < N; y++)
      for (let x = 0; x < N; x++) {
        let s = 0;
        let c = 0;
        for (let dy = -1; dy <= 1; dy++)
          for (let dx = -1; dx <= 1; dx++) {
            const xx = x + dx;
            const yy = y + dy;
            if (xx >= 0 && yy >= 0 && xx < N && yy < N) { s += cur[yy * N + xx]!; c++; }
          }
        out[y * N + x] = s / c;
      }
    cur = out;
  }
  return cur;
}
function grad(a: Float32Array): Float32Array {
  const g = new Float32Array(N * N);
  for (let y = 1; y < N - 1; y++)
    for (let x = 1; x < N - 1; x++) {
      const gx = a[y * N + x + 1]! - a[y * N + x - 1]!;
      const gy = a[(y + 1) * N + x]! - a[(y - 1) * N + x]!;
      g[y * N + x] = Math.hypot(gx, gy);
    }
  return g;
}
function corr(a: Float32Array, b: Float32Array): number {
  let sa = 0, sb = 0, n = 0;
  for (let i = 0; i < a.length; i++) if (mask[i]) { sa += a[i]!; sb += b[i]!; n++; }
  const ma = sa / n, mb = sb / n;
  let num = 0, da = 0, db = 0;
  for (let i = 0; i < a.length; i++) if (mask[i]) {
    const x = a[i]! - ma, y = b[i]! - mb;
    num += x * y; da += x * x; db += y * y;
  }
  return da > 0 && db > 0 ? num / Math.sqrt(da * db) : 0;
}

function capture(): Float32Array {
  gl.readPixels(0, 0, SIZE, SIZE, gl.RGBA, gl.UNSIGNED_BYTE, raw);
  const out = new Float32Array(N * N);
  for (let y = 0; y < N; y++)
    for (let x = 0; x < N; x++) {
      let s = 0;
      for (let dy = 0; dy < 2; dy++)
        for (let dx = 0; dx < 2; dx++) {
          const sy = SIZE - 1 - (y * 2 + dy); // readPixels is bottom-up
          const i = (sy * SIZE + x * 2 + dx) * 4;
          s += (raw[i]! + raw[i + 1]! + raw[i + 2]!) / 3;
        }
      out[y * N + x] = s / 4;
    }
  return out;
}

declare global {
  interface Window {
    lab: {
      setReference(values: number[]): void;
      evaluate(vectors: number[][], look?: number[]): { luma: number; grad: number; coarse: number; score: number; mean: number }[];
      show(vector: number[], look?: number[]): void;
      /** Animation pose used for the robustness check: orb sway (rad) and shader time (s). */
      setPose(yaw: number, pitch: number, time: number): void;
      /** Replace the fold sheets (design loop) and/or their shade, then render. */
      showFolds(folds: Fold[] | null, shade?: number[]): void;
      /** Show or hide the layers (the silk, then the glass: shell, absorbing body, points; env = atmosphere). */
      layers(v: { silk?: boolean; shell?: boolean; points?: boolean; env?: boolean; body?: boolean }): void;
      /** Glass body opacity. */
      absorb(v: number): void;
      /** Render and return the raw drawing buffer (premultiplied RGBA, top row first) as base64. */
      readRGBA(): string;
    };
  }
}

window.lab = {
  setReference(values) {
    ref = Float32Array.from(values);
    refBlur = blur(ref);
    refGrad = grad(refBlur);
    refCoarse = blur(refBlur, 10);
  },
  evaluate(vectors, look) {
    if (look) orb.setLook(look);
    return vectors.map((v) => {
      orb.silk?.setParams(fromVector(v));
      renderer.render(scene, camera);
      const img = blur(capture());
      const l = corr(img, refBlur!);
      const g = corr(grad(img), refGrad!);
      const c = corr(blur(img, 10), refCoarse!); // broad light distribution
      let m = 0, n = 0;
      for (let i = 0; i < img.length; i++) if (mask[i]) { m += img[i]!; n++; }
      return { luma: l, grad: g, coarse: c, score: 0.35 * l + 0.4 * g + 0.25 * c, mean: m / n };
    });
  },
  setPose(yaw, pitch, time) {
    orb.group.rotation.set(pitch, yaw, 0);
    shared.uTime.value = time;
  },
  layers(v) {
    const [silk, glass] = orb.group.children;
    const [shell, body, points] = glass?.children ?? [];
    if (silk && v.silk !== undefined) silk.visible = v.silk;
    if (shell && v.shell !== undefined) shell.visible = v.shell;
    if (body && v.body !== undefined) body.visible = v.body;
    if (points && v.points !== undefined) points.visible = v.points;
    if (env && v.env !== undefined) env.atmosphere.visible = v.env;
    renderer.render(scene, camera);
  },
  readRGBA() {
    renderer.render(scene, camera);
    gl.readPixels(0, 0, SIZE, SIZE, gl.RGBA, gl.UNSIGNED_BYTE, raw);
    const flipped = new Uint8Array(raw.length);
    const row = SIZE * 4;
    for (let y = 0; y < SIZE; y++) flipped.set(raw.subarray((SIZE - 1 - y) * row, (SIZE - y) * row), y * row);
    let bin = "";
    for (let i = 0; i < flipped.length; i += 0x8000) bin += String.fromCharCode(...flipped.subarray(i, i + 0x8000));
    return btoa(bin);
  },
  absorb(v) {
    orb.setAbsorb(v);
    renderer.render(scene, camera);
  },
  showFolds(folds, shade) {
    if (folds) orb.folds?.setFolds(folds);
    if (shade) orb.folds?.setShade(shade);
    renderer.render(scene, camera);
  },
  show(vector, look) {
    if (look) orb.setLook(look);
    orb.silk?.setParams(fromVector(vector));
    renderer.render(scene, camera);
  },
};
document.title = "lab-ready";
