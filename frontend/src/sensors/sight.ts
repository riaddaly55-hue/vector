/** What a sensor's field of view reaches, as rays cut off by the floor, the walls and boxes: the
 * same geometry as the calculation (``vector.sensors.placement``), for drawing. Metres, z up. */
export type V3 = [number, number, number];
export interface Mount { name: string; at: V3; yaw_deg: number; pitch_deg: number; h_fov_deg: number; v_fov_deg: number; far_m: number; near_m: number; shape: "pyramid" | "cone" | "scan" }
export interface Block { centre: V3; size: V3; yaw_deg: number }
const RAD = Math.PI / 180;

/** Ahead, left and up of a sensor. */
export function axes(yaw: number, pitch: number): [V3, V3, V3] {
  const a = yaw * RAD, b = pitch * RAD, ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b);
  return [[ca * cb, sa * cb, sb], [-sa, ca, 0], [-ca * sb, -sa * sb, cb]];
}

/** Unit directions on an (n+1) × (m+1) net over the field of view. */
export function net(e: Mount, n: number, m: number): V3[][] {
  const [f, l, u] = axes(e.yaw_deg, e.pitch_deg), h = (e.h_fov_deg * RAD) / 2, v = (e.v_fov_deg * RAD) / 2;
  const mix = (x: number, y: number, z: number): V3 => { const d = [0, 1, 2].map((i) => f[i]! * x + l[i]! * y + u[i]! * z) as V3, k = Math.hypot(...d); return [d[0] / k, d[1] / k, d[2] / k]; };
  return Array.from({ length: n + 1 }, (_, i) => Array.from({ length: m + 1 }, (_, j) => {
    const p = i / n, q = j / m;
    if (e.shape === "cone") { const r = p * h, s = q * 2 * Math.PI; return mix(Math.cos(r), Math.sin(r) * Math.cos(s), Math.sin(r) * Math.sin(s)); }
    const a = (2 * p - 1) * h, b = (2 * q - 1) * v;
    if (e.shape === "scan") return mix(Math.cos(a) * Math.cos(b), Math.sin(a) * Math.cos(b), Math.sin(b));
    return mix(1, (2 * p - 1) * Math.tan(h), (2 * q - 1) * Math.tan(v));
  }));
}

/** How far a ray goes before it meets the floor, a wall, a box or the sensor's limit. */
export function reach(from: V3, d: V3, far: number, room: V3 | null, blocks: Block[]): number {
  let best = far;
  if (d[2] < 0) best = Math.min(best, from[2] / -d[2]);
  if (room) for (const i of [0, 1] as const) { if (d[i] > 1e-9) best = Math.min(best, (room[i] - from[i]) / d[i]); else if (d[i] < -1e-9) best = Math.min(best, from[i] / -d[i]); }
  for (const b of blocks) {
    const a = b.yaw_deg * RAD, c = Math.cos(a), s = Math.sin(a), ox = from[0] - b.centre[0], oy = from[1] - b.centre[1];
    const o = [ox * c + oy * s, -ox * s + oy * c, from[2] - b.centre[2]], q = [d[0] * c + d[1] * s, -d[0] * s + d[1] * c, d[2]];
    let t0 = -Infinity, t1 = Infinity;
    for (let i = 0; i < 3; i++) {
      const half = b.size[i]! / 2;
      if (Math.abs(q[i]!) < 1e-12) { if (Math.abs(o[i]!) > half) t1 = -Infinity; continue; }
      const u = (-half - o[i]!) / q[i]!, w = (half - o[i]!) / q[i]!;
      t0 = Math.max(t0, Math.min(u, w)); t1 = Math.min(t1, Math.max(u, w));
    }
    if (t1 >= t0 && t1 > 0) best = Math.min(best, Math.max(0, t0));
  }
  return Math.max(0, best);
}

/** A repeatable stream of normally distributed numbers for simulated pictures. */
export function gauss(seed: number): () => number {
  let s = seed >>> 0;
  const u = () => { s = (s + 0x6d2b79f5) >>> 0; let x = Math.imul(s ^ (s >>> 15), 1 | s); x = (x + Math.imul(x ^ (x >>> 7), 61 | x)) ^ x; return ((x ^ (x >>> 14)) >>> 0) / 4294967296; };
  return () => Math.sqrt(-2 * Math.log(1 - u())) * Math.cos(2 * Math.PI * u());
}
