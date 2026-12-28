/**
 * Decoding and colouring of a forge FEA result (fea.solve "display" block): surface vertices in mm
 * with per-vertex displacement (mm), von Mises stress (MPa) or normalised mode shapes. Nothing is
 * re-computed here; the viewer only scales the engine's own displacements.
 */
import { b64 } from "./assemblyMath";

export interface FeaDisplay {
  unit: string;
  vertices: number;
  triangles: number;
  /** 4: each element face is drawn as four triangles, corners cut off first, the middle last */
  triangles_per_element_face?: number;
  positions_b64: string;
  indices_b64: string;
  displacement_b64?: string;
  von_mises_b64?: string;
  modes_b64?: string[];
}

export interface DecodedFea {
  positions: Float32Array;
  indices: Uint32Array;
  displacement: Float32Array | null;
  vonMises: Float32Array | null;
  modes: Float32Array[];
  /** the edges of the solved elements, as pairs of vertices */
  lines: Uint32Array;
}

export function decodeFea(d: FeaDisplay): DecodedFea {
  const positions = new Float32Array(b64(d.positions_b64));
  const indices = new Uint32Array(b64(d.indices_b64));
  if (positions.length !== d.vertices * 3 || indices.length !== d.triangles * 3) throw new Error("mesh size mismatch");
  for (let i = 0; i < indices.length; i++) if (indices[i]! >= d.vertices) throw new Error("index out of range");
  const vec = (s: string | undefined, n: number): Float32Array | null => {
    if (!s) return null;
    const a = new Float32Array(b64(s));
    if (a.length !== n) throw new Error("field size mismatch");
    return a;
  };
  return {
    positions,
    indices,
    lines: elementLines(indices, d.triangles_per_element_face === 4),
    displacement: vec(d.displacement_b64, d.vertices * 3),
    vonMises: vec(d.von_mises_b64, d.vertices),
    modes: (d.modes_b64 ?? []).map((m) => vec(m, d.vertices * 3)!),
  };
}

/** Largest vector length in a packed xyz array. */
export function maxNorm(v: Float32Array): number {
  let m = 0;
  for (let i = 0; i < v.length; i += 3) m = Math.max(m, Math.hypot(v[i]!, v[i + 1]!, v[i + 2]!));
  return m;
}

/** Length of the bounding-box diagonal of packed xyz positions. */
export function diagonal(p: Float32Array): number {
  const lo = [Infinity, Infinity, Infinity];
  const hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < p.length; i += 3)
    for (let k = 0; k < 3; k++) {
      lo[k] = Math.min(lo[k]!, p[i + k]!);
      hi[k] = Math.max(hi[k]!, p[i + k]!);
    }
  return Math.hypot(hi[0]! - lo[0]!, hi[1]! - lo[1]!, hi[2]! - lo[2]!) || 1;
}

/** The deformation scale that draws the largest displacement at `fraction` of the model size. */
export function autoScale(positions: Float32Array, field: Float32Array | null, fraction = 0.08): number {
  if (!field) return 0;
  const m = maxNorm(field);
  return m > 0 ? (fraction * diagonal(positions)) / m : 0;
}

/**
 * Sequential ramp, one hue (VECTOR amber) from dark to light: low values recede into the black
 * background, high values glow. t is clamped to [0, 1].
 */
const RAMP: [number, number, number][] = [
  [0x2a, 0x1c, 0x10],
  [0x6b, 0x3a, 0x12],
  [0xb0, 0x5e, 0x14],
  [0xe0, 0x8f, 0x2a],
  [0xf6, 0xc4, 0x6a],
  [0xff, 0xf0, 0xcc],
];

export function ramp(t: number): [number, number, number] {
  const x = Math.min(1, Math.max(0, Number.isFinite(t) ? t : 0)) * (RAMP.length - 1);
  const i = Math.min(RAMP.length - 2, Math.floor(x));
  const f = x - i;
  const a = RAMP[i]!;
  const b = RAMP[i + 1]!;
  return [0, 1, 2].map((k) => (a[k]! + (b[k]! - a[k]!) * f) / 255) as [number, number, number];
}

export const RAMP_CSS = `linear-gradient(to right, ${RAMP.map((c) => `rgb(${c.join(",")})`).join(", ")})`;

/** Per-vertex rgb (0–1) for scalar values over [lo, hi]; values above hi saturate. */
export function colours(values: Float32Array, lo: number, hi: number): Float32Array {
  const out = new Float32Array(values.length * 3);
  const span = hi > lo ? hi - lo : 1;
  for (let i = 0; i < values.length; i++) {
    const [r, g, b] = ramp((values[i]! - lo) / span);
    out[3 * i] = r;
    out[3 * i + 1] = g;
    out[3 * i + 2] = b;
  }
  return out;
}

/** Vector magnitudes of a packed xyz array. */
export function norms(v: Float32Array): Float32Array {
  const out = new Float32Array(v.length / 3);
  for (let i = 0; i < out.length; i++) out[i] = Math.hypot(v[3 * i]!, v[3 * i + 1]!, v[3 * i + 2]!);
  return out;
}

/** Edges of the element faces: of every triangle, or of each group of four without the inner ones. */
export function elementLines(indices: Uint32Array, four: boolean): Uint32Array {
  const pairs = four ? [0, 1, 3, 4, 4, 5, 7, 8, 8, 6, 2, 0] : [0, 1, 1, 2, 2, 0];
  const step = four ? 12 : 3;
  const seen = new Set<string>();
  const out: number[] = [];
  for (let i = 0; i + step <= indices.length; i += step)
    for (let k = 0; k < pairs.length; k += 2) {
      const a = indices[i + pairs[k]!]!;
      const b = indices[i + pairs[k + 1]!]!;
      const key = a < b ? `${a},${b}` : `${b},${a}`;
      if (!seen.has(key)) {
        seen.add(key);
        out.push(a, b);
      }
    }
  return new Uint32Array(out);
}

/** Edges of a closed surface where two triangles meet at more than `deg`, as pairs of vertices. */
export function creases(positions: Float32Array, indices: Uint32Array, deg: number): Uint32Array {
  const n = indices.length / 3;
  const normal = new Float32Array(n * 3);
  for (let t = 0; t < n; t++) {
    const [a, b, c] = [indices[3 * t]! * 3, indices[3 * t + 1]! * 3, indices[3 * t + 2]! * 3];
    const u = [0, 1, 2].map((k) => positions[b + k]! - positions[a + k]!) as [number, number, number];
    const v = [0, 1, 2].map((k) => positions[c + k]! - positions[a + k]!) as [number, number, number];
    const x = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
    const size = Math.hypot(...x) || 1;
    x.forEach((q, k) => (normal[3 * t + k] = q / size));
  }
  const limit = Math.cos((deg * Math.PI) / 180);
  const first = new Map<string, number>();
  const out: number[] = [];
  for (let t = 0; t < n; t++) {
    for (let k = 0; k < 3; k++) {
      const a = indices[3 * t + k]!;
      const b = indices[3 * t + ((k + 1) % 3)]!;
      const key = a < b ? `${a},${b}` : `${b},${a}`;
      const s = first.get(key);
      if (s === undefined) first.set(key, t);
      else if (normal[3 * s]! * normal[3 * t]! + normal[3 * s + 1]! * normal[3 * t + 1]! + normal[3 * s + 2]! * normal[3 * t + 2]! < limit) out.push(a, b);
    }
  }
  return new Uint32Array(out);
}
