/**
 * Library parts added to a design (Directive #5 item C). A part is data: which component, and a mate
 * that names a face or a circular edge of another part in the design's home pose. The CAD worker
 * finds that face or edge again in the solids of every build (`forge/added.py`), so added parts are
 * real geometry in the assembly tree, STEP, BOM, mass and digital twin.
 */
import type { BrepPick } from "../render3d/StudioRenderer";
import type { Vec3 } from "../render3d/brep";

export interface MateSpec {
  host: string;
  kind: "face" | "axis";
  normal: Vec3;
  centre: Vec3;
  offset?: Vec3;
  radius?: number | null;
  frame?: string | null;
  flip?: boolean;
  spin?: number;
  depth?: number;
}

export interface AddedSpec {
  key: string;
  component: string;
  length?: number | null;
  mate?: MateSpec | null;
}

/** What the worker reports for each added part. */
export interface AddedRow extends AddedSpec {
  name: string;
  status: "mated" | "lost" | "ground";
  link: string;
  instance: string;
  overlaps: { with: string; volume_mm3: number | null }[];
}

/** Parts that sit in or around a hole: near a circular edge they mate concentric with it. */
const ROUND = new Set(["screw", "nut", "washer", "bearing", "stepper", "bldc"]);

/**
 * The mate for a pick: concentric when a circular edge was chosen, or when a round part is dropped
 * within ``near`` mm of one; else flush on the planar face at the clicked spot; else none (the part
 * stands on the ground beside the design).
 */
export function mateFromPick(pick: BrepPick | null, family: string, near = 12): MateSpec | null {
  if (!pick) return null;
  const { circle, normal, centroid, point } = pick.local;
  if (circle && (pick.mode === "edge" || (ROUND.has(family) && circle.distance <= near))) {
    return { host: pick.host, kind: "axis", normal: normal ?? circle.normal, centre: circle.centre, radius: circle.radius };
  }
  if (!normal) return null;
  return { host: pick.host, kind: "face", normal, centre: centroid, offset: [point[0] - centroid[0], point[1] - centroid[1], point[2] - centroid[2]] };
}

/** A key no other added part uses (the worker names the part's instance after it). */
export function newKey(component: string, parts: AddedSpec[]): string {
  const stem = component.slice(0, 18);
  for (let i = 1; ; i++) {
    const key = `${stem}_${i}`;
    if (!parts.some((p) => p.key === key)) return key;
  }
}

/** The request part of a worker row: what the next build is asked for. */
export function specOf(r: AddedSpec): AddedSpec {
  return { key: r.key, component: r.component, length: r.length ?? null, mate: r.mate ?? null };
}
