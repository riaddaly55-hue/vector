/**
 * Multibody results (Directive #4 capability 6) as drawable data: geoms posed by the engine's own
 * frames (x y z qw qx qy qz per geom, metres), projected on a plane, and series as chart paths.
 * Nothing here simulates: every position comes from MuJoCo through result.json or the twin telemetry.
 */

export type Plane = "xz" | "yz" | "xy";
export type V3 = [number, number, number];
export type Quat = [number, number, number, number];
export type P2 = [number, number];

export interface GeomInfo {
  body: string;
  type: string;
  size: number[];
}

export interface Shape2D {
  kind: "seg" | "circle" | "poly";
  pts: P2[];
  r: number;
  geom: number;
  body: string;
}

export interface MbCheck {
  name: string;
  passed: boolean;
  detail: string;
}

export interface MbReference {
  quantity: string;
  expected: number | null;
  computed: number | null;
  differencePct: number | null;
  tolerancePct: number | null;
  toleranceAbs: number | null;
  source: string;
}

export interface MbView {
  job: string;
  kind: string;
  benchmark: string | null;
  title: string;
  verified: boolean;
  checks: MbCheck[];
  reference: MbReference | null;
  geoms: GeomInfo[];
  frames: number[][];
  frameDt: number;
  series: Record<string, number[]>;
  method: string;
  evidence: string;
  regime: string | null;
  lyapunov: number | null;
  runs: { amplitude: number; period: number; exact: number; small: number }[];
  torques: { joint: string; pose: string; mujoco: number; hand: number }[];
  engines: Record<string, string>;
}

type Raw = Record<string, unknown>;
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string => (typeof v === "string" ? v : "");
const obj = (v: unknown): Raw => (v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Raw) : {});
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

export function mbFromResult(job: string, raw: Raw): MbView {
  const display = obj(raw.display);
  const ref = raw.reference ? obj(raw.reference) : null;
  const series: Record<string, number[]> = {};
  for (const [k, v] of Object.entries(obj(display.series))) {
    if (Array.isArray(v)) series[k] = v.map((x) => (typeof x === "number" ? x : NaN));
  }
  const sens = obj(raw.sensitivity);
  return {
    job,
    kind: str(raw.kind),
    benchmark: typeof raw.benchmark === "string" ? raw.benchmark : null,
    title: str(raw.title),
    verified: raw.verified === true,
    checks: arr(raw.checks).map((c) => {
      const o = obj(c);
      return { name: str(o.name), passed: o.status === "passed", detail: str(o.detail) };
    }),
    reference: ref
      ? {
          quantity: str(ref.quantity),
          expected: num(ref.expected),
          computed: num(ref.computed),
          differencePct: num(ref.difference_pct),
          tolerancePct: num(ref.tolerance_pct),
          toleranceAbs: num(ref.tolerance_abs),
          source: str(ref.source),
        }
      : null,
    geoms: arr(display.geoms).map((g) => {
      const o = obj(g);
      return { body: str(o.body), type: str(o.type), size: arr(o.size).map((x) => Number(x)) };
    }),
    frames: arr(display.frames).map((f) => arr(f).map((x) => Number(x))),
    frameDt: num(display.frame_dt) ?? 1 / 60,
    series,
    method: str(raw.method),
    evidence: str(raw.evidence),
    regime: typeof sens.regime === "string" ? sens.regime : null,
    lyapunov: num(sens.lyapunov_estimate_per_s),
    runs: arr(raw.runs).map((r) => {
      const o = obj(r);
      return { amplitude: Number(o.amplitude_deg), period: Number(o.period_s), exact: Number(o.exact_period_s), small: Number(o.small_angle_period_s) };
    }),
    torques: arr(raw.torques).map((r) => {
      const o = obj(r);
      const pose = Object.entries(obj(o.pose))
        .map(([k, v]) => `${k} ${Number(v)}°`)
        .join(", ");
      return { joint: str(o.joint), pose, mujoco: Number(o.mujoco_nm), hand: Number(o.hand_nm) };
    }),
    engines: Object.fromEntries(Object.entries(obj(raw.engines)).map(([k, v]) => [k, String(v)])),
  };
}

/** Rotate v by the unit quaternion q = (w, x, y, z). */
export function quatRotate(q: Quat, v: V3): V3 {
  const [w, x, y, z] = q;
  const [vx, vy, vz] = v;
  // t = 2 (q_vec × v); v' = v + w t + q_vec × t
  const tx = 2 * (y * vz - z * vy);
  const ty = 2 * (z * vx - x * vz);
  const tz = 2 * (x * vy - y * vx);
  return [vx + w * tx + (y * tz - z * ty), vy + w * ty + (z * tx - x * tz), vz + w * tz + (x * ty - y * tx)];
}

export function project(p: V3, plane: Plane): P2 {
  if (plane === "xz") return [p[0], p[2]];
  if (plane === "yz") return [p[1], p[2]];
  return [p[0], p[1]];
}

/** Convex hull of 2D points (monotone chain), counter-clockwise. */
export function hull(points: P2[]): P2[] {
  const p = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (p.length < 3) return p;
  const cross = (o: P2, a: P2, b: P2) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower: P2[] = [];
  for (const pt of p) {
    while (lower.length >= 2 && cross(lower[lower.length - 2]!, lower[lower.length - 1]!, pt) <= 0) lower.pop();
    lower.push(pt);
  }
  const upper: P2[] = [];
  for (const pt of [...p].reverse()) {
    while (upper.length >= 2 && cross(upper[upper.length - 2]!, upper[upper.length - 1]!, pt) <= 0) upper.pop();
    upper.push(pt);
  }
  return [...lower.slice(0, -1), ...upper.slice(0, -1)];
}

/** The geoms of one frame as 2D shapes on ``plane`` (metres). */
export function shapes(geoms: GeomInfo[], frame: number[], plane: Plane): Shape2D[] {
  const out: Shape2D[] = [];
  geoms.forEach((g, k) => {
    const o = k * 7;
    if (frame.length < o + 7) return;
    const c: V3 = [frame[o]!, frame[o + 1]!, frame[o + 2]!];
    const q: Quat = [frame[o + 3]!, frame[o + 4]!, frame[o + 5]!, frame[o + 6]!];
    const s = g.size;
    if (g.type === "capsule" || g.type === "cylinder") {
      const a = quatRotate(q, [0, 0, s[1] ?? 0]);
      out.push({ kind: "seg", pts: [project([c[0] - a[0], c[1] - a[1], c[2] - a[2]], plane), project([c[0] + a[0], c[1] + a[1], c[2] + a[2]], plane)], r: s[0] ?? 0.01, geom: k, body: g.body });
    } else if (g.type === "sphere") {
      out.push({ kind: "circle", pts: [project(c, plane)], r: s[0] ?? 0.01, geom: k, body: g.body });
    } else if (g.type === "box") {
      const corners: P2[] = [];
      for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) {
        const d = quatRotate(q, [sx * (s[0] ?? 0), sy * (s[1] ?? 0), sz * (s[2] ?? 0)]);
        corners.push(project([c[0] + d[0], c[1] + d[1], c[2] + d[2]], plane));
      }
      out.push({ kind: "poly", pts: hull(corners), r: 0, geom: k, body: g.body });
    }
  });
  return out;
}

/** The plane that shows the motion best: the two axes along which the geom centres spread most. */
export function bestPlane(geoms: GeomInfo[], frames: number[][]): Plane {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const f of frames) {
    for (let k = 0; k < geoms.length; k++) {
      for (let a = 0; a < 3; a++) {
        const v = f[k * 7 + a];
        if (v === undefined || !Number.isFinite(v)) continue;
        lo[a] = Math.min(lo[a]!, v);
        hi[a] = Math.max(hi[a]!, v);
      }
    }
  }
  const span = [0, 1, 2].map((a) => (Number.isFinite(hi[a]!) ? hi[a]! - lo[a]! : 0));
  const least = span.indexOf(Math.min(...span));
  return least === 0 ? "yz" : least === 1 ? "xz" : "xy";
}

export interface Box2 {
  x0: number;
  x1: number;
  y0: number;
  y1: number;
}

/** Bounds of every shape over every frame (a fixed scale, so the animation does not jump). */
export function boundsOf(geoms: GeomInfo[], frames: number[][], plane: Plane): Box2 {
  const b = { x0: Infinity, x1: -Infinity, y0: Infinity, y1: -Infinity };
  for (const f of frames) {
    for (const s of shapes(geoms, f, plane)) {
      for (const [x, y] of s.pts) {
        b.x0 = Math.min(b.x0, x - s.r);
        b.x1 = Math.max(b.x1, x + s.r);
        b.y0 = Math.min(b.y0, y - s.r);
        b.y1 = Math.max(b.y1, y + s.r);
      }
    }
  }
  if (!Number.isFinite(b.x0)) return { x0: -1, x1: 1, y0: -1, y1: 1 };
  return b;
}

/** World (metres, y up) → screen (px, y down), one scale on both axes, centred. */
export function fitter(b: Box2, w: number, h: number, pad = 12): { sx: (x: number) => number; sy: (y: number) => number; scale: number } {
  const bw = Math.max(b.x1 - b.x0, 1e-6), bh = Math.max(b.y1 - b.y0, 1e-6);
  const scale = Math.min((w - 2 * pad) / bw, (h - 2 * pad) / bh);
  const ox = pad + (w - 2 * pad - bw * scale) / 2, oy = pad + (h - 2 * pad - bh * scale) / 2;
  return { sx: (x) => ox + (x - b.x0) * scale, sy: (y) => oy + (b.y1 - y) * scale, scale };
}

/** Polyline points of y(t) in a w × h box (with its min and max), or "" without data. */
export function seriesPath(t: number[], y: number[], w: number, h: number): { points: string; min: number; max: number } {
  const n = Math.min(t.length, y.length);
  const ok: number[] = [];
  for (let i = 0; i < n; i++) if (Number.isFinite(t[i]!) && Number.isFinite(y[i]!)) ok.push(i);
  if (ok.length < 2) return { points: "", min: 0, max: 0 };
  let t0 = Infinity, t1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const i of ok) {
    t0 = Math.min(t0, t[i]!);
    t1 = Math.max(t1, t[i]!);
    y0 = Math.min(y0, y[i]!);
    y1 = Math.max(y1, y[i]!);
  }
  const dt = t1 - t0 || 1, dy = y1 - y0 || 1;
  const step = Math.max(1, Math.floor(ok.length / 600));
  const pts: string[] = [];
  for (let j = 0; j < ok.length; j += step) {
    const i = ok[j]!;
    pts.push(`${(((t[i]! - t0) / dt) * w).toFixed(1)},${(h - ((y[i]! - y0) / dy) * h).toFixed(1)}`);
  }
  return { points: pts.join(" "), min: y0, max: y1 };
}

/** Percentile (0..100) of a list, or null when empty. */
export function percentile(xs: number[], p: number): number | null {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const i = Math.min(s.length - 1, Math.max(0, Math.round((p / 100) * (s.length - 1))));
  return s[i]!;
}
