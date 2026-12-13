/**
 * Deterministic pose evaluation for a Reality Engine scene: the browser twin of
 * `vector.reality.kinematics`. No three.js here, so it is testable and the parity test can compare it
 * with poses the backend computed (src/test/fixtures/reality-gear-pair.json).
 *
 *   q_j(t) = q0_j + rate_j · t                     (closed-form motion laws, solved by the backend)
 *   world(child) = world(parent) ∘ joint(q) ∘ local(child)
 *   revolute joint(q) = (R(axis, q), o − R(axis, q)·o)   prismatic joint(q) = (I, axis · q)
 *
 * Time is simulation time, advanced by the caller; nothing here reads a clock.
 */
import type { Joint, MotionLaw, Quat, SceneDocument, Transform, Vec3 } from "./types";

export const IDENTITY: Transform = { translation: [0, 0, 0], rotation: [0, 0, 0, 1] };

export function qmul(a: Quat, b: Quat): Quat {
  const [ax, ay, az, aw] = a;
  const [bx, by, bz, bw] = b;
  return [
    aw * bx + ax * bw + ay * bz - az * by,
    aw * by - ax * bz + ay * bw + az * bx,
    aw * bz + ax * by - ay * bx + az * bw,
    aw * bw - ax * bx - ay * by - az * bz,
  ];
}

export function qrotate(q: Quat, v: Vec3): Vec3 {
  const [x, y, z, w] = q;
  // v' = v + 2w(u × v) + 2u × (u × v), u = (x, y, z)
  const cx = y * v[2] - z * v[1];
  const cy = z * v[0] - x * v[2];
  const cz = x * v[1] - y * v[0];
  return [
    v[0] + 2 * (w * cx + y * cz - z * cy),
    v[1] + 2 * (w * cy + z * cx - x * cz),
    v[2] + 2 * (w * cz + x * cy - y * cx),
  ];
}

export function axisAngle(axis: Vec3, angle: number): Quat {
  const n = Math.hypot(axis[0], axis[1], axis[2]) || 1;
  const s = Math.sin(angle / 2) / n;
  return [axis[0] * s, axis[1] * s, axis[2] * s, Math.cos(angle / 2)];
}

export function compose(a: Transform, b: Transform): Transform {
  const r = qrotate(a.rotation, b.translation);
  return {
    translation: [r[0] + a.translation[0], r[1] + a.translation[1], r[2] + a.translation[2]],
    rotation: qmul(a.rotation, b.rotation),
  };
}

export function jointMotion(j: Joint, q: number): Transform {
  if (j.type === "revolute") {
    const R = axisAngle(j.axis, q);
    const ro = qrotate(R, j.origin);
    return { translation: [j.origin[0] - ro[0], j.origin[1] - ro[1], j.origin[2] - ro[2]], rotation: R };
  }
  if (j.type === "prismatic") {
    return { translation: [j.axis[0] * q, j.axis[1] * q, j.axis[2] * q], rotation: [0, 0, 0, 1] };
  }
  return IDENTITY;
}

/** Joint coordinates at simulation time t (seconds). */
export function coordinates(laws: Record<string, MotionLaw>, t: number): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [id, law] of Object.entries(laws)) out[id] = law.q0 + law.rate * t;
  return out;
}

/** World pose of every component for the given joint coordinates (missing joints stay at `initial`). */
export function worldPoses(doc: SceneDocument, coords: Record<string, number>): Map<string, Transform> {
  const byId = new Map(doc.components.map((c) => [c.id, c]));
  const jointOf = new Map(doc.joints.map((j) => [j.child, j]));
  const done = new Map<string, Transform>();
  const visit = (id: string): Transform => {
    const hit = done.get(id);
    if (hit) return hit;
    const c = byId.get(id);
    if (!c) throw new Error(`unknown component ${id}`);
    const parent = c.parent ? visit(c.parent) : IDENTITY;
    const j = jointOf.get(id);
    const moved = j ? compose(parent, jointMotion(j, coords[j.id] ?? j.initial)) : parent;
    const pose = compose(moved, c.transform);
    done.set(id, pose);
    return pose;
  };
  for (const c of doc.components) visit(c.id);
  return done;
}

/** Same rotation (q and −q are the same rotation). */
export function sameRotation(a: Quat, b: Quat, tol = 1e-9): boolean {
  const dot = Math.abs(a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]);
  return Math.abs(1 - dot) < tol;
}

/** Explode offset of a component (its own direction × distance × amount 0..1), in scene coordinates. */
export function explodeOffset(direction: Vec3 | undefined, distance: number, amount: number): Vec3 {
  if (!direction || amount <= 0) return [0, 0, 0];
  const k = distance * Math.min(1, amount);
  return [direction[0] * k, direction[1] * k, direction[2] * k];
}

/** rpm from a revolute rate (rad/s). */
export const rpm = (rate: number) => (rate * 60) / (2 * Math.PI);
