/**
 * Pure conversions from detector output to `perception.observation.v1` (no DOM, no MediaPipe types).
 *
 * The camera image is analysed unmirrored; the workspace *shows* it mirrored (a selfie view). Everything
 * in an observation is in the displayed orientation, so x is flipped here once (`mirror`). MediaPipe's hand
 * labels assume a mirrored input; for an unmirrored input they are swapped, which `handedness` corrects.
 */
import { at, classify, facing, roll, type Classification } from "./gestures";
import type { Box, DetectedObject, FingerName, HandObservation, Landmark, ModelRef, Observation, TextBlock } from "./types";

export interface RawDetection { label: string; score: number; x: number; y: number; w: number; h: number }
export interface RawHand { landmarks: Landmark[]; world: Landmark[] | null; label: string; score: number }

const clamp = (v: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
const r4 = (v: number) => Math.round(v * 1e4) / 1e4;

/** A pixel box → a normalised box inside the frame, optionally mirrored. Null when nothing is left. */
export function normBox(b: { x: number; y: number; w: number; h: number }, width: number, height: number, mirror: boolean): Box | null {
  let x0 = clamp(b.x / width), y0 = clamp(b.y / height);
  let x1 = clamp((b.x + b.w) / width), y1 = clamp((b.y + b.h) / height);
  if (mirror) [x0, x1] = [1 - x1, 1 - x0];
  if (x1 - x0 < 1e-3 || y1 - y0 < 1e-3) return null;
  return { x: r4(x0), y: r4(y0), w: r4(Math.min(x1 - x0, 1 - r4(x0))), h: r4(Math.min(y1 - y0, 1 - r4(y0))) };
}

export function objectsFrom(dets: RawDetection[], width: number, height: number, mirror: boolean, model: string): DetectedObject[] {
  const out: DetectedObject[] = [];
  dets.forEach((d) => {
    const box = normBox(d, width, height, mirror);
    if (box) out.push({ id: `o${out.length + 1}`, label: d.label.slice(0, 60), score: r4(clamp(d.score)), box, model });
  });
  return out;
}

export function mirrorLandmarks(lm: Landmark[], mirror: boolean): Landmark[] {
  return mirror ? lm.map((p) => ({ x: 1 - p.x, y: p.y, z: p.z })) : lm;
}

export function handedness(label: string, inputMirrored: boolean): "left" | "right" | "unknown" {
  const l = label.toLowerCase();
  if (l !== "left" && l !== "right") return "unknown";
  if (inputMirrored) return l;
  return l === "left" ? "right" : "left";
}

export interface HandAnalysis {
  observation: HandObservation;
  /** landmarks in displayed orientation, for drawing and gestures */
  display: Landmark[];
  classification: Classification;
}

export function analyseHand(h: RawHand, index: number, mirror: boolean): HandAnalysis {
  const display = mirrorLandmarks(h.landmarks, mirror);
  const side = handedness(h.label, false);
  const c = classify(h.world && h.world.length === 21 ? h.world : display);
  const xs = display.map((p) => p.x), ys = display.map((p) => p.y);
  const bx0 = clamp(Math.min(...xs)), by0 = clamp(Math.min(...ys));
  const bx1 = clamp(Math.max(...xs)), by1 = clamp(Math.max(...ys));
  const palmIdx = [0, 5, 9, 13, 17];
  const palm = { x: r4(palmIdx.reduce((s, i) => s + at(display, i).x, 0) / 5), y: r4(palmIdx.reduce((s, i) => s + at(display, i).y, 0) / 5) };
  const fingers = Object.fromEntries(Object.entries(c.fingers).map(([k, f]) => [k, f.state])) as Record<FingerName, HandObservation["fingers"][FingerName]>;
  let span: number | null = null;
  if (h.world && h.world.length === 21) {
    const d = Math.hypot(at(h.world, 12).x - at(h.world, 0).x, at(h.world, 12).y - at(h.world, 0).y, at(h.world, 12).z - at(h.world, 0).z);
    span = d > 0 && d <= 0.5 ? r4(d) : null;
  }
  return {
    display,
    classification: c,
    observation: {
      id: side === "unknown" ? `h${index + 1}` : `hand_${side}`,
      handedness: side,
      handedness_score: r4(clamp(h.score)),
      presence_score: r4(clamp(h.score)),
      box: { x: r4(bx0), y: r4(by0), w: r4(Math.max(1e-3, bx1 - bx0)), h: r4(Math.max(1e-3, by1 - by0)) },
      palm_center: palm,
      fingers,
      gesture: c.gesture,
      gesture_score: c.gesture ? c.score : null,
      orientation: { roll_deg: roll(display), facing: facing(display, side), status: "estimated" },
      span_m_estimate: span,
    },
  };
}

export interface BuildInput {
  requestId: string | null;
  width: number;
  height: number;
  mirrored: boolean;
  objects: DetectedObject[];
  hands: HandObservation[];
  text: TextBlock[];
  models: ModelRef[];
  threshold: number;
  timings: Record<string, number>;
  quality: { brightness: number | null; contrast: number | null; frames: number };
  at?: Date;
}

export function buildObservation(i: BuildInput): Observation {
  const hands = i.hands.slice(0, 2);
  // ids must be unique across objects and hands
  const ids = new Set(i.objects.map((o) => o.id));
  hands.forEach((h, k) => {
    if (ids.has(h.id)) h.id = `h${k + 1}`;
    ids.add(h.id);
  });
  return {
    schema: "perception.observation.v1",
    request_id: i.requestId,
    frame: { width: Math.max(16, i.width), height: Math.max(16, i.height), mirrored: i.mirrored, captured_at: (i.at ?? new Date()).toISOString() },
    objects: i.objects.slice(0, 100),
    hands,
    text: i.text.slice(0, 60).map((t) => ({ ...t, text: t.text.slice(0, 2000) })),
    models: i.models.slice(0, 8),
    detector_threshold: i.threshold,
    timings_ms: Object.fromEntries(Object.entries(i.timings).slice(0, 16).map(([k, v]) => [k.slice(0, 40), Math.round(v * 10) / 10])),
    quality: { brightness: i.quality.brightness, contrast: i.quality.contrast, frames_analysed: Math.max(1, Math.min(10000, i.quality.frames)) },
    processing: "local_browser",
  };
}

/** Mean luminance and RMS contrast (both 0..1) of an RGBA buffer (a tiny downscaled copy of the frame). */
export function lumaStats(rgba: Uint8ClampedArray): { brightness: number; contrast: number } {
  const n = rgba.length / 4;
  if (!n) return { brightness: 0, contrast: 0 };
  let s = 0, s2 = 0;
  for (let i = 0; i < rgba.length; i += 4) {
    const y = (0.2126 * (rgba[i] ?? 0) + 0.7152 * (rgba[i + 1] ?? 0) + 0.0722 * (rgba[i + 2] ?? 0)) / 255;
    s += y;
    s2 += y * y;
  }
  const m = s / n;
  return { brightness: r4(m), contrast: r4(Math.sqrt(Math.max(0, s2 / n - m * m)) * 2) };
}
