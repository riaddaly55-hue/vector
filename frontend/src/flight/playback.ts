/** Playback maths for a simulated flight (Directive #6 M1): pure, so it can be tested. */
export interface FlightLog {
  t: number[]; pos: number[][]; euler: number[][]; target: number[][]; est: number[][];
  thrust: number[][]; omega: number[][]; voltage: number[]; current: number[]; soc: number[]; power: number[];
}

/** The last sample at or before time s (binary search), clamped to the log. */
export function sampleAt(t: number[], s: number): number {
  let lo = 0, hi = t.length - 1;
  if (hi < 0) return 0;
  while (lo < hi) {
    const m = (lo + hi + 1) >> 1;
    if ((t[m] ?? 0) <= s) lo = m; else hi = m - 1;
  }
  return lo;
}

/** Simulation axes (x forward, y left, z up) to three.js axes (x right, y up, z towards the viewer). */
export const toThree = (p: readonly number[]): [number, number, number] => [p[0] ?? 0, p[2] ?? 0, -(p[1] ?? 0)];

/** Parse "t x y z" rows, one per line. Returns null when a row is malformed. */
export function parseWaypoints(text: string): [number, number, number, number][] | null {
  const rows = text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => l.split(/[\s,]+/).map(Number));
  if (rows.length === 0 || rows.some((r) => r.length !== 4 || r.some((v) => !Number.isFinite(v)))) return null;
  return rows as [number, number, number, number][];
}

/** Round tick values covering [lo, hi]. */
export function ticks(lo: number, hi: number, n = 4): number[] {
  if (!(hi > lo)) return [lo];
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), k = raw / mag;
  const step = (k < 1.5 ? 1 : k < 3.5 ? 2 : k < 7.5 ? 5 : 10) * mag;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-6; v += step) out.push(Number(v.toPrecision(10)));
  return out;
}
