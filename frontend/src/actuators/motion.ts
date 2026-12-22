/** Kinematics of the drawn mechanisms (Directive #6 M3): pure functions, angles in radians. */
const TAU = 2 * Math.PI;

/** Wheel angle that puts a tooth space of gear `zb` opposite a tooth of gear `za` (tooth centred
 * on +x at angle 0), with the wheel's axis in direction `phi` from the first gear. */
export const meshAngle = (za: number, zb: number, a: number, phi = 0) => phi + Math.PI + ((phi - a) * za) / zb - Math.PI / zb;

export type Member = "sun" | "ring" | "carrier";
export interface PlanetPose { sun: number; ring: number; carrier: number; planets: { at: number; spin: number }[] }

/** Pose of a planetary set after the input has turned by `turn`; speeds are the calculated ones. */
export function planetaryPose(teeth: { sun: number; planet: number; ring: number }, count: number, rpm: Record<Member, number>, input: Member, turn: number): PlanetPose {
  const k = turn / (rpm[input] || 1), sun = rpm.sun * k, carrier = rpm.carrier * k;
  const planets = Array.from({ length: count }, (_, i) => {
    const at = carrier + (i * TAU) / count;
    return { at, spin: meshAngle(teeth.sun, teeth.planet, sun, at) };
  });
  // the ring's tooth space sits where the first planet's tooth points outwards
  const p = planets[0] ?? { at: 0, spin: 0 };
  return { sun, carrier, planets, ring: p.at + ((p.spin - p.at) * teeth.planet) / teeth.ring };
}

/** Disc `i` of `n` in a cycloidal drive: centre and orientation at input angle `turn`. */
export function cycloidPose(lobes: number, ecc: number, turn: number, i = 0, n = 1) {
  const a = turn + (i * TAU) / n;
  return { x: ecc * Math.cos(a), y: ecc * Math.sin(a), angle: -a / lobes, phase: (i * TAU) / n / lobes };
}

/** A point of the flexspline at its own angle `psi`, with the wave generator at `turn`: radius and
 * polar angle for a neutral fibre that does not stretch. */
export function flexPoint(psi: number, r: number, w: number, turn: number, teeth: number) {
  const own = psi - (2 * turn) / teeth, d = 2 * (own - turn);
  return { r: r + w * Math.cos(d), angle: own - (w / 2 / r) * Math.sin(d) };
}

/** Output angle of a universal joint: tan(out) = tan(in) / cos(bend), without jumps. */
export function cardan(input: number, bend: number) {
  return Math.atan2(Math.sin(input), Math.cos(input) * Math.cos(bend)) + TAU * Math.round((input - Math.atan2(Math.sin(input), Math.cos(input))) / TAU);
}

/** Closed belt over two pulleys (radii r1, r2, centres (0,0) and (c,0)): point and inward normal
 * at distance `s` along it. */
export function beltPath(r1: number, r2: number, c: number) {
  const g = Math.asin((r2 - r1) / c), run = Math.sqrt(c * c - (r2 - r1) ** 2);
  const a1 = r1 * (Math.PI - 2 * g), a2 = r2 * (Math.PI + 2 * g), length = 2 * run + a1 + a2;
  const at = (s0: number) => {
    let s = ((s0 % length) + length) % length;
    const top = Math.PI / 2 + g, arc = (x: number, r: number, t: number) => ({ x: x + r * Math.cos(t), y: r * Math.sin(t), nx: -Math.cos(t), ny: -Math.sin(t) });
    if (s < a1) return arc(0, r1, top + s / r1); // around the first pulley, counter-clockwise
    s -= a1;
    if (s < run) { const t = -top, p = arc(0, r1, t), q = arc(c, r2, t), f = s / run; return { ...p, x: p.x + (q.x - p.x) * f, y: p.y + (q.y - p.y) * f }; }
    s -= run;
    if (s < a2) return arc(c, r2, -top + s / r2);
    s -= a2;
    const p = arc(c, r2, top), q = arc(0, r1, top), f = s / run;
    return { ...p, x: p.x + (q.x - p.x) * f, y: p.y + (q.y - p.y) * f };
  };
  return { length, at };
}

/** Straight-line lookup in a log. */
export function lookup(xs: number[], ys: number[], x: number) {
  let hi = xs.findIndex((v) => v >= x);
  if (hi < 0) hi = xs.length - 1;
  const lo = Math.max(0, hi - 1), x0 = xs[lo] ?? 0, x1 = xs[hi] ?? 0, f = x1 > x0 ? Math.min(1, Math.max(0, (x - x0) / (x1 - x0))) : 0;
  return (ys[lo] ?? 0) + ((ys[hi] ?? 0) - (ys[lo] ?? 0)) * f;
}
