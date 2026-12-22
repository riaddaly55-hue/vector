/**
 * Library parts placed in the studio (Directive #5 item C). A part mated to a planar face is
 * stored in the frame of the node it was mated to (that node's home pose), as the face's normal
 * and centroid plus the clicked offset from the centroid. The renderer makes the part a child of
 * that node, so joints, explode and motion studies carry it; after a rebuild the face is found
 * again in the rebuilt node (same normal, nearest centroid) and the part follows it.
 */
import * as THREE from "three";
import { matchFace, type FaceInfo, type Vec3 } from "../render3d/brep";

export interface Mate {
  host: string;
  normal: Vec3;
  centroid: Vec3;
  offset: Vec3;
}

export interface AddedPart {
  key: string;
  component: string;
  name: string;
  mass_g: number | null;
  box: { min: Vec3; max: Vec3 };
  /** mated to a planar face of ``host``, or null: free, standing on the ground at ``ground`` */
  mate: Mate | null;
  ground: Vec3 | null;
  /** what the panel shows: "flush on face of …", "on the ground plane", a lost-face notice */
  label: string;
}

/** Placement that puts a part's bottom centre (local -Z side of its box) at ``point`` with its +Z along ``normal``. */
export function mateMatrix(min: number[], max: number[], point: number[], normal: number[] | null): THREE.Matrix4 {
  const n = new THREE.Vector3(...(normal ?? [0, 0, 1])).normalize();
  const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
  const foot = new THREE.Vector3((min[0]! + max[0]!) / 2, (min[1]! + max[1]!) / 2, min[2]!).applyQuaternion(q);
  const t = new THREE.Vector3(...point).sub(foot);
  return new THREE.Matrix4().compose(t, q, new THREE.Vector3(1, 1, 1));
}

/** The part's matrix: in its host node's frame when mated, else in the model frame. */
export function partPlacement(p: AddedPart): THREE.Matrix4 {
  if (p.mate) {
    const c = p.mate.centroid, o = p.mate.offset;
    return mateMatrix(p.box.min, p.box.max, [c[0] + o[0], c[1] + o[1], c[2] + o[2]], p.mate.normal);
  }
  return mateMatrix(p.box.min, p.box.max, p.ground ?? [0, 0, 0], [0, 0, 1]);
}

/** The mate on the rebuilt node's faces (same normal, nearest centroid), or null when the face is gone. */
export function refindMate(m: Mate, faces: FaceInfo[]): Mate | null {
  const i = matchFace(faces, m.normal, m.centroid);
  if (i < 0) return null;
  const f = faces[i]!;
  return { ...m, centroid: f.centroid, normal: f.normal ?? m.normal };
}

/** BOM rows for the added parts (grouped by component) and their total mass in grams. */
export function addedBom(parts: AddedPart[]): { rows: { item: string; qty: number; mass: number | null }[]; mass_g: number } {
  const m = new Map<string, { item: string; qty: number; mass: number | null }>();
  for (const p of parts) {
    const row = m.get(p.component) ?? { item: p.name, qty: 0, mass: p.mass_g };
    row.qty += 1;
    m.set(p.component, row);
  }
  return { rows: [...m.values()], mass_g: parts.reduce((s, p) => s + (p.mass_g ?? 0), 0) };
}
