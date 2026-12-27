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

/** World matrix of every link for the given joint angles (degrees). */
export function linkMatrices(links: string[], joints: JointDef[], angles: Record<string, number>): Record<string, THREE.Matrix4> {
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
