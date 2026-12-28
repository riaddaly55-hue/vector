/**
 * Joint poses for a design sidecar (forge design.build JSON): products of exponentials.
 * Joints are revolute axes given at the zero pose in the model frame (mm, Z up). The transform
 * of a link is the product, from the base outwards, of rotations about its chain's joints.
 */
import * as THREE from "three";

export interface JointDef {
  name: string;
  parent: string;
  child: string;
  origin: [number, number, number];
  axis: [number, number, number];
  lower_deg: number;
  upper_deg: number;
  driver?: string | null;
  /** a joint of a linkage: it turns by `ratio` times another one and has no slider */
  follows?: { joint: string; ratio: number } | null;
}

export interface CoupledLimit {
  joints: string[];
  min_sum_deg: number;
  why?: string;
}

/** Rotation by `deg` about the line through `origin` with direction `axis`. */
export function jointMatrix(j: JointDef, deg: number): THREE.Matrix4 {
  const o = new THREE.Vector3(...j.origin);
  const ax = new THREE.Vector3(...j.axis).normalize();
  const r = new THREE.Matrix4().makeRotationAxis(ax, THREE.MathUtils.degToRad(deg));
  const t1 = new THREE.Matrix4().makeTranslation(o.x, o.y, o.z);
  const t0 = new THREE.Matrix4().makeTranslation(-o.x, -o.y, -o.z);
  return t1.multiply(r).multiply(t0);
}

/** A telescope with a coil spring between two links (see `Strut` in the design engine): the barrel
 * turns on a pin of `link_a`, the rod on a pin of `link_b`, each points at the other pin, and the
 * spring stretches between its seats. */
export interface StrutDef {
  name: string;
  link_a: string;
  link_b: string;
  a: [number, number, number];
  b: [number, number, number];
  barrel: string;
  rod: string;
  spring: string;
  seat_a: number;
  seat_b: number;
}

/** The pose `m` of a link, turned about its point `at` the short way from `was` towards `now` (world). */
function towards(m: THREE.Matrix4, at: THREE.Vector3, was: THREE.Vector3, now: THREE.Vector3): THREE.Matrix4 {
  const v = now.clone().applyMatrix4(m.clone().invert()).sub(at).normalize();
  const q = new THREE.Quaternion().setFromUnitVectors(was.clone().sub(at).normalize(), v);
  const about = new THREE.Matrix4().makeTranslation(at.x, at.y, at.z)
    .multiply(new THREE.Matrix4().makeRotationFromQuaternion(q))
    .multiply(new THREE.Matrix4().makeTranslation(-at.x, -at.y, -at.z));
  return m.clone().multiply(about);
}

function strutMatrices(s: StrutDef, ma: THREE.Matrix4, mb: THREE.Matrix4): Record<string, THREE.Matrix4> {
  const a = new THREE.Vector3(...s.a);
  const b = new THREE.Vector3(...s.b);
  const pa = a.clone().applyMatrix4(ma);
  const pb = b.clone().applyMatrix4(mb);
  const barrel = towards(ma, a, b, pb);
  const seats = s.seat_a + s.seat_b;
  const k = (pa.distanceTo(pb) - seats) / (a.distanceTo(b) - seats) - 1;
  const d = b.clone().sub(a).normalize();
  const along = a.dot(d) + s.seat_a;
  const e = (i: number, j: number) => (i === j ? 1 : 0) + k * d.getComponent(i) * d.getComponent(j);
  const o = (i: number) => -k * along * d.getComponent(i);
  const stretch = new THREE.Matrix4().set(
    e(0, 0), e(0, 1), e(0, 2), o(0), e(1, 0), e(1, 1), e(1, 2), o(1), e(2, 0), e(2, 1), e(2, 2), o(2), 0, 0, 0, 1);
  return { [s.barrel]: barrel, [s.rod]: towards(mb, b, a, pa), [s.spring]: barrel.clone().multiply(stretch) };
}

/** A ball the machine stands on: its middle at the zero pose (model frame) and its radius, mm. */
export interface FootDef { link: string; at: [number, number, number]; radius: number }

/** World matrix of every link for the given joint angles (degrees). With `feet`, the whole machine
 * moves so that its lowest foot stays at the height it has in the zero pose, and the feet on the ground
 * keep their place. */
export function linkMatrices(links: string[], joints: JointDef[], angles: Record<string, number>, struts: StrutDef[] = [], feet: FootDef[] = []): Record<string, THREE.Matrix4> {
  const byChild = new Map(joints.map((j) => [j.child, j]));
  const out: Record<string, THREE.Matrix4> = {};
  const solve = (link: string): THREE.Matrix4 => {
    if (out[link]) return out[link]!;
    const j = byChild.get(link);
    const m = j ? solve(j.parent).clone().multiply(jointMatrix(j, angles[j.name] ?? 0)) : new THREE.Matrix4();
    out[link] = m;
    return m;
  };
  for (const l of links) solve(l);
  for (const s of struts) Object.assign(out, strutMatrices(s, solve(s.link_a), solve(s.link_b)));
  if (feet.length) {
    const now = feet.map((f) => new THREE.Vector3(...f.at).applyMatrix4(solve(f.link)));
    const low = Math.min(...now.map((p, i) => p.z - feet[i]!.radius));
    // feet on the ground hold the machine in place sideways too; one that lifts lets go over 2 mm
    const grip = now.map((p, i) => Math.max(0, 1 - (p.z - feet[i]!.radius - low) / 2));
    const all = grip.reduce((s, g) => s + g, 0);
    const slide = (k: "x" | "y", n: 0 | 1) => now.reduce((s, p, i) => s + grip[i]! * (feet[i]!.at[n] - p[k]), 0) / all;
    const lift = new THREE.Matrix4().makeTranslation(slide("x", 0), slide("y", 1), Math.min(...feet.map((f) => f.at[2] - f.radius)) - low);
    for (const m of Object.values(out)) m.premultiply(lift);
  }
  return out;
}

/** The joints a person can set; those of a linkage follow. */
export const settable = <T extends { follows?: unknown }>(joints: T[]): T[] => joints.filter((j) => !j.follows);

/** Clamp to each joint's range, then satisfy coupled limits by raising the last joint named, then turn
 * the joints of the linkages with the joint they follow. */
export function clampAngles(joints: JointDef[], coupled: CoupledLimit[], angles: Record<string, number>): Record<string, number> {
  const out: Record<string, number> = { ...angles };
  for (const j of joints) out[j.name] = Math.min(j.upper_deg, Math.max(j.lower_deg, out[j.name] ?? 0));
  for (const c of coupled) {
    const sum = c.joints.reduce((s, n) => s + (out[n] ?? 0), 0);
    if (sum < c.min_sum_deg) {
      const last = c.joints[c.joints.length - 1]!;
      const j = joints.find((x) => x.name === last);
      out[last] = Math.min(j ? j.upper_deg : Infinity, (out[last] ?? 0) + (c.min_sum_deg - sum));
    }
  }
  for (const j of joints) if (j.follows) out[j.name] = (out[j.follows.joint] ?? 0) * j.follows.ratio;
  return out;
}

/** Keyframed motion: piecewise smoothstep between poses. */
export interface Keyframe {
  t: number; // seconds
  angles: Record<string, number>;
}

export function sampleMotion(keys: Keyframe[], t: number): Record<string, number> {
  if (!keys.length) return {};
  const ks = [...keys].sort((a, b) => a.t - b.t);
  if (t <= ks[0]!.t) return { ...ks[0]!.angles };
  for (let i = 1; i < ks.length; i++) {
    const a = ks[i - 1]!;
    const b = ks[i]!;
    if (t <= b.t) {
      const u = (t - a.t) / Math.max(1e-6, b.t - a.t);
      const s = u * u * (3 - 2 * u);
      const out: Record<string, number> = {};
      for (const k of new Set([...Object.keys(a.angles), ...Object.keys(b.angles)])) {
        const x = a.angles[k] ?? 0;
        out[k] = x + ((b.angles[k] ?? 0) - x) * s;
      }
      return out;
    }
  }
  return { ...ks[ks.length - 1]!.angles };
}
