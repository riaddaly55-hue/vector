/**
 * B-rep face and edge selection on forge meshes (Directive #5 item A).
 *
 * The forge worker tessellates each B-rep face separately: vertices are shared inside a face
 * and split between faces (`face_mesh` in `forge/library/build.py`). So the triangles reachable
 * from a clicked triangle through shared vertex indices are exactly that CAD face, and the face's
 * boundary (triangle edges used once) is made of its CAD edges. Everything here is pure geometry
 * on flat arrays, in the mesh's own frame (mm).
 */

export type Vec3 = [number, number, number];

const sub = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a: Vec3, b: Vec3): Vec3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a: Vec3, b: Vec3): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const len = (a: Vec3): number => Math.hypot(a[0], a[1], a[2]);

function vert(pos: ArrayLike<number>, i: number): Vec3 {
  return [pos[3 * i]!, pos[3 * i + 1]!, pos[3 * i + 2]!];
}

/** Triangles of the B-rep face that contains triangle ``tri`` (flood fill over shared vertices). */
export function faceRegion(index: ArrayLike<number>, tri: number): number[] {
  const nTri = Math.floor(index.length / 3);
  if (tri < 0 || tri >= nTri) return [];
  const byVertex = new Map<number, number[]>();
  for (let t = 0; t < nTri; t++) {
    for (let k = 0; k < 3; k++) {
      const v = index[3 * t + k]!;
      const list = byVertex.get(v);
      if (list) list.push(t);
      else byVertex.set(v, [t]);
    }
  }
  const seen = new Uint8Array(nTri);
  const out: number[] = [];
  const stack = [tri];
  seen[tri] = 1;
  while (stack.length) {
    const t = stack.pop()!;
    out.push(t);
    for (let k = 0; k < 3; k++) {
      for (const n of byVertex.get(index[3 * t + k]!) ?? []) {
        if (!seen[n]) {
          seen[n] = 1;
          stack.push(n);
        }
      }
    }
  }
  return out.sort((a, b) => a - b);
}

/** Every B-rep face of a mesh in one pass: triangle lists, one per face (ordered by first triangle). */
export function faceRegions(index: ArrayLike<number>): number[][] {
  const nTri = Math.floor(index.length / 3);
  // union-find over triangles that share a vertex index
  const parent = new Int32Array(nTri);
  for (let t = 0; t < nTri; t++) parent[t] = t;
  const find = (x: number): number => {
    while (parent[x] !== x) {
      parent[x] = parent[parent[x]!]!;
      x = parent[x]!;
    }
    return x;
  };
  const owner = new Map<number, number>();
  for (let t = 0; t < nTri; t++) {
    for (let k = 0; k < 3; k++) {
      const v = index[3 * t + k]!;
      const o = owner.get(v);
      if (o === undefined) owner.set(v, t);
      else {
        const a = find(o), b = find(t);
        if (a !== b) parent[Math.max(a, b)] = Math.min(a, b);
      }
    }
  }
  const groups = new Map<number, number[]>();
  for (let t = 0; t < nTri; t++) {
    const r = find(t);
    const g = groups.get(r);
    if (g) g.push(t);
    else groups.set(r, [t]);
  }
  return [...groups.values()];
}

/**
 * Find a planar face again after a rebuild: the face whose normal is within ``maxDeg`` of
 * ``normal`` and whose centroid is nearest ``centroid``. Returns its index in ``faces`` or -1.
 */
export function matchFace(faces: FaceInfo[], normal: Vec3, centroid: Vec3, maxDeg = 2): number {
  const cosMax = Math.cos((maxDeg * Math.PI) / 180);
  let best = -1, bestD = Infinity;
  faces.forEach((f, i) => {
    if (!f.normal || dot(f.normal, normal) < cosMax) return;
    const d = len(sub(f.centroid, centroid));
    if (d < bestD) {
      bestD = d;
      best = i;
    }
  });
  return best;
}

export interface FaceInfo {
  triangles: number;
  area_mm2: number;
  centroid: Vec3;
  /** unit normal when the face is planar (every triangle within 0.5° of it), else null */
  normal: Vec3 | null;
  kind: "planar" | "curved";
}

export function faceInfo(pos: ArrayLike<number>, index: ArrayLike<number>, tris: number[]): FaceInfo {
  let area = 0;
  const c: Vec3 = [0, 0, 0];
  const nSum: Vec3 = [0, 0, 0];
  const normals: Vec3[] = [];
  for (const t of tris) {
    const a = vert(pos, index[3 * t]!), b = vert(pos, index[3 * t + 1]!), d = vert(pos, index[3 * t + 2]!);
    const n = cross(sub(b, a), sub(d, a));
    const ar = len(n) / 2;
    if (ar <= 0) continue;
    area += ar;
    for (let k = 0; k < 3; k++) c[k] = c[k]! + (ar * (a[k]! + b[k]! + d[k]!)) / 3;
    for (let k = 0; k < 3; k++) nSum[k] = nSum[k]! + n[k]!;
    normals.push([n[0] / (2 * ar), n[1] / (2 * ar), n[2] / (2 * ar)]);
  }
  const centroid: Vec3 = area > 0 ? [c[0] / area, c[1] / area, c[2] / area] : [0, 0, 0];
  const nl = len(nSum);
  const mean: Vec3 = nl > 0 ? [nSum[0] / nl, nSum[1] / nl, nSum[2] / nl] : [0, 0, 1];
  const planar = nl > 0 && normals.every((n) => dot(n, mean) > Math.cos((0.5 * Math.PI) / 180));
  return { triangles: tris.length, area_mm2: area, centroid, normal: planar ? mean : null, kind: planar ? "planar" : "curved" };
}

/** Boundary loops of a triangle set: chains of vertex indices along edges used by one triangle. */
export function boundaryLoops(index: ArrayLike<number>, tris: number[]): number[][] {
  const count = new Map<string, [number, number]>();
  for (const t of tris) {
    for (let k = 0; k < 3; k++) {
      const a = index[3 * t + k]!, b = index[3 * t + ((k + 1) % 3)]!;
      const key = a < b ? `${a},${b}` : `${b},${a}`;
      if (count.has(key)) count.delete(key);
      else count.set(key, [a, b]);
    }
  }
  const next = new Map<number, number[]>();
  for (const [a, b] of count.values()) {
    next.set(a, [...(next.get(a) ?? []), b]);
    next.set(b, [...(next.get(b) ?? []), a]);
  }
  const used = new Set<string>();
  const loops: number[][] = [];
  for (const [a, b] of count.values()) {
    const k0 = a < b ? `${a},${b}` : `${b},${a}`;
    if (used.has(k0)) continue;
    used.add(k0);
    const loop = [a, b];
    let prev = a, cur = b;
    for (;;) {
      const cand = (next.get(cur) ?? []).find((n) => n !== prev && !used.has(n < cur ? `${n},${cur}` : `${cur},${n}`));
      if (cand === undefined) break;
      used.add(cand < cur ? `${cand},${cur}` : `${cur},${cand}`);
      if (cand === loop[0]) {
        loop.push(cand);
        break;
      }
      loop.push(cand);
      prev = cur;
      cur = cand;
    }
    loops.push(loop);
  }
  return loops;
}

export interface EdgeInfo {
  loop: number[];
  points: Vec3[];
  length_mm: number;
  closed: boolean;
  /** a closed loop of ≥8 points whose points and segment midpoints sit at one distance from
   *  their centre (±2 %): a circle */
  circle: { centre: Vec3; diameter_mm: number } | null;
}

function distToSegment(p: Vec3, a: Vec3, b: Vec3): number {
  const ab = sub(b, a);
  const l2 = dot(ab, ab);
  const t = l2 > 0 ? Math.max(0, Math.min(1, dot(sub(p, a), ab) / l2)) : 0;
  return len(sub(p, [a[0] + t * ab[0], a[1] + t * ab[1], a[2] + t * ab[2]]));
}

/** The boundary loop of the face nearest to ``point`` (mesh frame), with length and circle fit. */
export function nearestEdge(pos: ArrayLike<number>, index: ArrayLike<number>, tris: number[], point: Vec3): EdgeInfo | null {
  let best: { loop: number[]; d: number } | null = null;
  for (const loop of boundaryLoops(index, tris)) {
    for (let i = 0; i + 1 < loop.length; i++) {
      const d = distToSegment(point, vert(pos, loop[i]!), vert(pos, loop[i + 1]!));
      if (!best || d < best.d) best = { loop, d };
    }
  }
  if (!best) return null;
  const points = best.loop.map((v) => vert(pos, v));
  let length = 0;
  for (let i = 0; i + 1 < points.length; i++) length += len(sub(points[i + 1]!, points[i]!));
  const closed = best.loop.length > 3 && best.loop[0] === best.loop[best.loop.length - 1];
  let circle: EdgeInfo["circle"] = null;
  if (closed) {
    const ring = points.slice(0, -1);
    const centre: Vec3 = [0, 0, 0];
    for (const p of ring) for (let k = 0; k < 3; k++) centre[k] = centre[k]! + p[k]! / ring.length;
    const radii = ring.map((p) => len(sub(p, centre)));
    const r = radii.reduce((s, x) => s + x, 0) / radii.length;
    // segment midpoints too: a polygon's corners alone can sit on one circle (a rectangle)
    const mids = ring.map((p, i) => {
      const q = ring[(i + 1) % ring.length]!;
      return len(sub([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2], centre));
    });
    const onCircle = (x: number) => Math.abs(x - r) <= 0.02 * r;
    if (r > 0 && ring.length >= 8 && radii.every(onCircle) && mids.every(onCircle)) {
      circle = { centre, diameter_mm: 2 * r };
    }
  }
  return { loop: best.loop, points, length_mm: length, closed, circle };
}
