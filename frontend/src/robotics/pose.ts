/** Robot poses in the browser, from the description the backend returns: the same product of
 * joint transforms as ``vector.robotics.arm``. Matrices are three.js Matrix4 in metres. */
import { Matrix4, Vector3 } from "three";

export type V3 = [number, number, number];
export interface JointModel { name: string; kind: "revolute" | "prismatic"; pre: number[][]; post: number[][]; axis: V3; lower: number; upper: number; body: V3[]; radius: number; telescopic?: boolean }
export interface RobotModel { name: string; base: number[][]; tool: number[][]; home: number[]; joints: JointModel[] }
export interface Step { kind: string; part: string | null; from: number; to: number }
export interface PartSpec { name: string; size: V3; shape: "box" | "cylinder"; start: V3; goal: V3; start_yaw_deg: number; goal_yaw_deg: number; after: string[]; robot: string | null }
export interface BoxSpec { name: string; centre: V3; size: V3; yaw_deg: number }
export interface RobotSpec { name: string; model: string; xyz: V3; yaw_deg: number; home: number[] | null }
export interface CellSpec { robots: RobotSpec[]; tables: BoxSpec[]; parts: PartSpec[]; grip_s: number; robot_gap_mm: number }
export interface CellMove { part: string; robot: string; taken_s: number; placed_s: number }

export const matrix = (rows: number[][]) => new Matrix4().set(...(rows.flat() as Parameters<Matrix4["set"]>));

/** World matrix after each joint's motion, and the tool point. */
export function frames(r: RobotModel, q: number[]): { joints: Matrix4[]; tool: Matrix4 } {
  const t = matrix(r.base), joints: Matrix4[] = [];
  r.joints.forEach((j, i) => {
    const v = q[i] ?? 0, a = new Vector3(...j.axis);
    t.multiply(matrix(j.pre)).multiply(j.kind === "revolute" ? new Matrix4().makeRotationAxis(a, v) : new Matrix4().makeTranslation(a.multiplyScalar(v)));
    joints.push(t.clone());
    t.multiply(matrix(j.post));
  });
  return { joints, tool: t.multiply(matrix(r.tool)) };
}

/** Joint values between two recorded rows; the last one is held. ``ts`` is a step or a time list. */
export function sample(rows: number[][], ts: number | number[], time: number): number[] {
  const last = rows.length - 1;
  if (last < 1) return rows[0] ?? [];
  let k = 0, f = 0;
  if (typeof ts === "number") {
    const x = Math.min(last, Math.max(0, time / ts));
    k = Math.min(last - 1, Math.floor(x));
    f = x - k;
  } else {
    while (k < last - 1 && (ts[k + 1] ?? Infinity) <= time) k++;
    const a = ts[k] ?? 0, b = ts[k + 1] ?? a;
    f = b > a ? Math.min(1, Math.max(0, (time - a) / (b - a))) : 1;
  }
  const p = rows[k] ?? [], n = rows[k + 1] ?? p;
  return p.map((v, i) => v + ((n[i] ?? v) - v) * f);
}

const seat = (p: V3, yaw: number, h: number) => new Matrix4().makeRotationZ((yaw * Math.PI) / 180).setPosition(p[0], p[1], p[2] + h / 2);

/** Where a part is: on its start, carried by the tool, or at its goal. */
export function partPose(p: PartSpec, m: CellMove, time: number, tool: Matrix4, taken: Matrix4): Matrix4 {
  if (time <= m.taken_s) return seat(p.start, p.start_yaw_deg, p.size[2]);
  if (time >= m.placed_s) return seat(p.goal, p.goal_yaw_deg, p.size[2]);
  return tool.clone().multiply(taken.clone().invert()).multiply(seat(p.start, p.start_yaw_deg, p.size[2]));
}

/** Numbers of a text area, one row per line; null when a row is not ``width`` numbers. */
export function numbers(text: string, width?: number): number[][] | null {
  const rows = text.trim().split(/\n+/).filter((l) => l.trim()).map((l) => l.trim().split(/[\s,;]+/).map(Number));
  return rows.every((r) => r.every(Number.isFinite) && (width === undefined || r.length === width)) ? rows : null;
}
