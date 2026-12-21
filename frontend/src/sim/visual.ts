/**
 * Pure helpers for the live simulation visuals (Directive #3 step 3). Every number drawn comes from a
 * stored solver result (GET /simulation-domains/{id}/result) and its specification; nothing here
 * invents data. The deformed shape between two nodes uses the element's own cubic (Hermite) shape
 * functions on the solver's nodal displacements and rotations, which is exact for nodal loads and an
 * interpolation otherwise (the caption says so).
 */

export type Pt = [number, number];

export interface StructNode { id: string; x: number; y: number }
export interface StructElement { id: string; type: string; start: string; end: string }
export interface NodeDisp { ux: number; uy: number; rz?: number }

/** Hermite shape functions of a beam element at ξ ∈ [0, 1]. */
export function hermite(xi: number): [number, number, number, number] {
  const x2 = xi * xi;
  const x3 = x2 * xi;
  return [1 - 3 * x2 + 2 * x3, xi - 2 * x2 + x3, 3 * x2 - 2 * x3, -x2 + x3];
}

/**
 * Points along one element, displaced by `scale` × the solver's displacements: a beam bends by its
 * Hermite shape functions (transverse) and stretches linearly (axial); a bar stays straight.
 */
export function deformedElement(
  a: StructNode, b: StructNode, da: NodeDisp, db: NodeDisp, type: string, scale: number, samples = 16,
): Pt[] {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const L = Math.hypot(dx, dy) || 1;
  const c = dx / L;
  const s = dy / L;
  // local axial (u) and transverse (v) displacements at both ends
  const ua = c * da.ux + s * da.uy;
  const va = -s * da.ux + c * da.uy;
  const ub = c * db.ux + s * db.uy;
  const vb = -s * db.ux + c * db.uy;
  const beam = type === "beam";
  const n = beam ? samples : 1;
  const out: Pt[] = [];
  for (let i = 0; i <= n; i++) {
    const xi = i / n;
    const u = ua + (ub - ua) * xi;
    let v = va + (vb - va) * xi;
    if (beam) {
      const [n1, n2, n3, n4] = hermite(xi);
      v = n1 * va + n2 * L * (da.rz ?? 0) + n3 * vb + n4 * L * (db.rz ?? 0);
    }
    const x = a.x + dx * xi + scale * (c * u - s * v);
    const y = a.y + dy * xi + scale * (s * u + c * v);
    out.push([x, y]);
  }
  return out;
}

/** A round display magnification (1, 2 or 5 × 10^k) that makes the largest displacement ≈ `target` of the span. */
export function niceScale(maxDisp: number, span: number, target = 0.12): number {
  if (!(maxDisp > 0) || !(span > 0)) return 1;
  const raw = (target * span) / maxDisp;
  if (raw <= 1) return 1;
  const p = 10 ** Math.floor(Math.log10(raw));
  const m = raw / p;
  return (m >= 5 ? 5 : m >= 2 ? 2 : 1) * p;
}

/** Sequential single-hue ramp on the dark stage: dim gold (low) → white-hot gold (high). */
const RAMP: [number, number, number][] = [
  [0x4a, 0x33, 0x12],
  [0x9c, 0x6a, 0x20],
  [0xdc, 0xa4, 0x3c],
  [0xff, 0xd2, 0x7a],
  [0xff, 0xf6, 0xe0],
];

/** The ramp's colour at t ∈ [0, 1] (clamped). */
export function ramp(t: number): string {
  const x = Math.max(0, Math.min(1, Number.isFinite(t) ? t : 0)) * (RAMP.length - 1);
  const i = Math.min(RAMP.length - 2, Math.floor(x));
  const f = x - i;
  const [a, b] = [RAMP[i]!, RAMP[i + 1]!];
  const ch = (k: number) => Math.round(a[k]! + (b[k]! - a[k]!) * f).toString(16).padStart(2, "0");
  return `#${ch(0)}${ch(1)}${ch(2)}`;
}

/** Position of v in [lo, hi] (0 when the range is empty). */
export const norm = (v: number, lo: number, hi: number) => (hi > lo ? (v - lo) / (hi - lo) : 0);

/** Short engineering number: 3 significant digits, exponent when very large or small. */
export function eng(v: number): string {
  if (!Number.isFinite(v)) return "—";
  if (v === 0) return "0";
  const a = Math.abs(v);
  return a >= 1e5 || a < 1e-3 ? v.toExponential(2) : String(Number(v.toPrecision(3)));
}

export interface Bounds { minX: number; maxX: number; minY: number; maxY: number }

export function bounds(points: Pt[]): Bounds {
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const [x, y] of points) {
    minX = Math.min(minX, x);
    maxX = Math.max(maxX, x);
    minY = Math.min(minY, y);
    maxY = Math.max(maxY, y);
  }
  return { minX, maxX, minY, maxY };
}

/** Maps model coordinates (y up) into an SVG box (y down) with one uniform scale and a margin. */
export function fitter(b: Bounds, w: number, h: number, pad = 24): (p: Pt) => Pt {
  const sx = (w - 2 * pad) / Math.max(b.maxX - b.minX, 1e-12);
  const sy = (h - 2 * pad) / Math.max(b.maxY - b.minY, 1e-12);
  const k = Math.min(sx, sy);
  const ox = pad + (w - 2 * pad - k * (b.maxX - b.minX)) / 2;
  const oy = pad + (h - 2 * pad - k * (b.maxY - b.minY)) / 2;
  return ([x, y]) => [ox + k * (x - b.minX), h - (oy + k * (y - b.minY))];
}
