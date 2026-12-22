/**
 * Keyframed motion studies for the studio (Directive #5 item E): joint angles and explode factor
 * at times, interpolated with a smooth (cosine) ease between keys. Pure functions; the workspace
 * plays them through the same kinematics as the joint sliders, so every frame respects the joint
 * limits (``clampAngles``) of the design.
 */

export interface Keyframe {
  t: number; // seconds
  angles: Record<string, number>; // degrees
  explode: number; // 0..1.5
}

export function sortKeys(keys: Keyframe[]): Keyframe[] {
  return [...keys].sort((a, b) => a.t - b.t);
}

export function duration(keys: Keyframe[]): number {
  return keys.length ? Math.max(...keys.map((k) => k.t)) : 0;
}

const ease = (u: number) => 0.5 - 0.5 * Math.cos(Math.PI * Math.min(1, Math.max(0, u)));

/** The pose at time ``t``: held before the first key and after the last. */
export function sample(keys: Keyframe[], t: number): { angles: Record<string, number>; explode: number } {
  const ks = sortKeys(keys);
  if (!ks.length) return { angles: {}, explode: 0 };
  if (t <= ks[0]!.t) return { angles: { ...ks[0]!.angles }, explode: ks[0]!.explode };
  const last = ks[ks.length - 1]!;
  if (t >= last.t) return { angles: { ...last.angles }, explode: last.explode };
  let i = 0;
  while (ks[i + 1]!.t < t) i++;
  const a = ks[i]!, b = ks[i + 1]!;
  const u = ease(b.t > a.t ? (t - a.t) / (b.t - a.t) : 1);
  const names = new Set([...Object.keys(a.angles), ...Object.keys(b.angles)]);
  const angles: Record<string, number> = {};
  for (const n of names) {
    const x = a.angles[n] ?? 0, y = b.angles[n] ?? 0;
    angles[n] = x + (y - x) * u;
  }
  return { angles, explode: a.explode + (b.explode - a.explode) * u };
}

/** A ready-made study: explode out and back, joints held. */
export function explodeStudy(angles: Record<string, number>, seconds = 4): Keyframe[] {
  return [
    { t: 0, angles: { ...angles }, explode: 0 },
    { t: seconds / 2, angles: { ...angles }, explode: 1 },
    { t: seconds, angles: { ...angles }, explode: 0 },
  ];
}

/** A ready-made study: each joint swings to a fraction of its range and back, one after another. */
export function jointSweepStudy(
  joints: { name: string; lower_deg: number; upper_deg: number }[],
  fraction = 0.5,
  perJoint = 1.5,
): Keyframe[] {
  const zero = Object.fromEntries(joints.map((j) => [j.name, 0]));
  const keys: Keyframe[] = [{ t: 0, angles: { ...zero }, explode: 0 }];
  let t = 0;
  for (const j of joints) {
    const target = (j.upper_deg > 0 ? j.upper_deg : j.lower_deg) * fraction;
    t += perJoint;
    keys.push({ t, angles: { ...zero, [j.name]: target }, explode: 0 });
    t += perJoint;
    keys.push({ t, angles: { ...zero }, explode: 0 });
  }
  return keys;
}
