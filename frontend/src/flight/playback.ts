/** Playback maths for a simulated flight (Directive #6 M1): pure, so it can be tested. */
export interface FlightLog {
  t: number[]; pos: number[][]; vel: number[][]; euler: number[][]; target: number[][]; est: number[][];
  thrust: number[][]; omega: number[][]; power: number[];
  // multirotor only
  euler_cmd?: number[][]; ref?: number[][]; est_euler?: number[][]; wind?: number[][];
  voltage?: number[]; current?: number[]; soc?: number[];
  // lift-plus-cruise only
  airspeed?: number[]; wing_lift_n?: number[]; rotor_lift_n?: number[]; pusher_n?: number[]; phase?: string[];
}

export interface FlightVehicle {
  rotors: number; layout: string; mass_kg: number; arm_m: number; rotor_diameter_m: number;
  /** Sign of each rotor's reaction torque on the body (+1 = counter-clockwise from above). */
  spin: number[]; wing_span_m?: number; wing_area_m2?: number;
}

/** A rotor turns against its reaction torque: -1 = clockwise seen from above. */
export const turning = (spin: number): 1 | -1 => (spin > 0 ? -1 : 1);

/** Centre of rotor i in body axes (x forward, y left): the simulator's own X layout. */
export function rotorCentre(i: number, rotors: number, arm: number): [number, number] {
  const a = Math.PI / rotors + (2 * Math.PI * i) / rotors;
  return [arm * Math.cos(a), arm * Math.sin(a)];
}

/** Rotor angles for display, integrated from the logged speeds and slowed so that the fastest
 * logged speed shows as `rps` turns per second (true speed would alias at display rates). */
export function shownAngles(t: number[], omega: number[][], rps = 1.6): number[][] {
  const top = Math.max(1e-9, ...omega.map((r) => Math.max(...r))), k = (2 * Math.PI * rps) / top;
  const out: number[][] = [];
  omega.forEach((r, i) => {
    const prev = out[i - 1], was = omega[i - 1] ?? r, dt = i ? (t[i] ?? 0) - (t[i - 1] ?? 0) : 0;
    out.push(r.map((w, j) => (prev?.[j] ?? 0) + k * dt * 0.5 * (w + (was[j] ?? w))));
  });
  return out;
}
/** Blade stations from pasted rows "r/R c/R twist" (UIUC geometry files paste as they are); a header
 * line is skipped, undefined means the field is empty, null means a row is wrong. */
export function parseStations(text: string): number[][] | undefined | null {
  const lines = text.split(/\n/).map((l) => l.trim()).filter((l) => l !== "" && !/^r\/R/i.test(l));
  if (lines.length === 0) return undefined;
  const rows = lines.map((l) => l.split(/[\s,;]+/).map(Number));
  return rows.length >= 4 && rows.every((r) => r.length === 3 && r.every(Number.isFinite)) ? rows : null;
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

/** The sample before s and the fraction of the way to the next one. */
export function between(t: number[], s: number): { k: number; next: number; f: number } {
  const k = sampleAt(t, s), next = Math.min(k + 1, Math.max(0, t.length - 1));
  const span = (t[next] ?? 0) - (t[k] ?? 0);
  return { k, next, f: span > 0 ? Math.min(1, Math.max(0, (s - (t[k] ?? 0)) / span)) : 0 };
}

/** Simulation axes (x forward, y left, z up) to three.js axes (x right, y up, z towards the viewer). */
export const toThree = (p: readonly number[]): [number, number, number] => [p[0] ?? 0, p[2] ?? 0, -(p[1] ?? 0)];

/** Parse "t x y z" rows, one per line. Empty text = no waypoints; null when a row is malformed. */
export function parseWaypoints(text: string): [number, number, number, number][] | null {
  const rows = text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => l.split(/[\s,]+/).map(Number));
  if (rows.some((r) => r.length !== 4 || r.some((v) => !Number.isFinite(v)))) return null;
  return rows as [number, number, number, number][];
}

/** Round tick values covering [lo, hi]. */
export function ticks(lo: number, hi: number, n = 4): number[] {
  if (!(hi > lo)) return [lo];
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), k = raw / mag;
  const step = (k < 1.5 ? 1 : k < 3.5 ? 2 : k < 7.5 ? 5 : 10) * mag;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-6; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : Number(v.toPrecision(10)));
  return out;
}
