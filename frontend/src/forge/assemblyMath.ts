/**
 * Assembly placement for the HUD viewer (Directive #4, capability 1): the same formula the forge
 * engine uses, so a joint slider moves each part exactly where OpenCascade would put it.
 *
 *   T(child) = T(parent) · Tr(origin) · M(q) · R_align · Tr(child_offset)
 *
 * M(q) is a rotation of q degrees about the joint axis (revolute) or a translation of
 * q · mm_per_unit along it (prismatic). Matrices are 4×4 row-major number[][] in millimetres.
 */

export type Mat4 = number[][];

export interface JointInfo {
  child: string;
  parent: string;
  type: "fixed" | "revolute" | "prismatic";
  origin_mm: number[];
  align: number[][];
  child_offset_mm: number[];
  axis: number[];
  lower: number;
  upper: number;
  value: number;
  mm_per_unit?: number;
}

export interface InstanceInfo {
  name: string;
  parent: string | null;
}

export const identity = (): Mat4 => [
  [1, 0, 0, 0],
  [0, 1, 0, 0],
  [0, 0, 1, 0],
  [0, 0, 0, 1],
];

export function mul(a: Mat4, b: Mat4): Mat4 {
  const out = identity();
  for (let i = 0; i < 4; i++) {
    for (let j = 0; j < 4; j++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += a[i]![k]! * b[k]![j]!;
      out[i]![j] = s;
    }
  }
  return out;
}

function translation(v: number[]): Mat4 {
  const m = identity();
  m[0]![3] = v[0] ?? 0;
  m[1]![3] = v[1] ?? 0;
  m[2]![3] = v[2] ?? 0;
  return m;
}

/** Rodrigues rotation of `deg` degrees about `axis` (normalised here). */
export function axisRotation(axis: number[], deg: number): Mat4 {
  const n = Math.hypot(axis[0] ?? 0, axis[1] ?? 0, axis[2] ?? 0) || 1;
  const [x, y, z] = [(axis[0] ?? 0) / n, (axis[1] ?? 0) / n, (axis[2] ?? 0) / n];
  const t = (deg * Math.PI) / 180;
  const c = Math.cos(t);
  const s = Math.sin(t);
  const v = 1 - c;
  return [
    [c + x * x * v, x * y * v - z * s, x * z * v + y * s, 0],
    [y * x * v + z * s, c + y * y * v, y * z * v - x * s, 0],
    [z * x * v - y * s, z * y * v + x * s, c + z * z * v, 0],
    [0, 0, 0, 1],
  ];
}

export function clampValue(j: JointInfo, q: number): number {
  if (j.type === "fixed") return 0;
  return Math.min(Math.max(q, j.lower), j.upper);
}

function motion(j: JointInfo, q: number): Mat4 {
  if (j.type === "revolute") return axisRotation(j.axis, q);
  if (j.type === "prismatic") {
    const k = q * (j.mm_per_unit ?? 1);
    return translation([j.axis[0]! * k, j.axis[1]! * k, j.axis[2]! * k]);
  }
  return identity();
}

/** World transform of every instance (parents listed before children, as the engine requires). */
export function placements(instances: InstanceInfo[], joints: JointInfo[], values: Record<string, number> = {}): Record<string, Mat4> {
  const byChild = new Map(joints.map((j) => [j.child, j]));
  const world: Record<string, Mat4> = {};
  for (const inst of instances) {
    const j = byChild.get(inst.name);
    if (!inst.parent || !j) {
      world[inst.name] = identity();
      continue;
    }
    const parent = world[inst.parent] ?? identity();
    const align = identity();
    for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++) align[r]![c] = j.align[r]![c]!;
    const q = clampValue(j, values[inst.name] ?? j.value);
    world[inst.name] = mul(mul(mul(mul(parent, translation(j.origin_mm)), motion(j, q)), align), translation(j.child_offset_mm));
  }
  return world;
}

/** Largest absolute element difference between two transforms (for checks against the engine). */
export function maxDiff(a: Mat4, b: Mat4): number {
  let d = 0;
  for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) d = Math.max(d, Math.abs(a[i]![j]! - b[i]![j]!));
  return d;
}

/** The engine's inline mesh: base64 float32 positions (mm) and uint32 indices, little-endian. */
export interface InlineMesh {
  positions_b64: string;
  indices_b64: string;
  vertices: number;
  triangles: number;
}

export function b64(s: string): ArrayBuffer {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out.buffer;
}

export function decodeMesh(m: InlineMesh): { positions: Float32Array; indices: Uint32Array } {
  const positions = new Float32Array(b64(m.positions_b64));
  const indices = new Uint32Array(b64(m.indices_b64));
  if (positions.length !== m.vertices * 3 || indices.length !== m.triangles * 3) throw new Error("mesh size mismatch");
  for (let i = 0; i < indices.length; i++) if (indices[i]! >= m.vertices) throw new Error("index out of range");
  return { positions, indices };
}
