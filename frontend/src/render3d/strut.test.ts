import { expect, it } from "vitest";
import { clampAngles, linkMatrices, type JointDef, type StrutDef } from "./kinematics";
import rig from "./strutRig.json";

// backend/tests/test_walker.py checks the same file against the collision check of the backend
it("moves barrel, rod and spring of a strut as the collision check does", () => {
  const joints = rig.joints as unknown as JointDef[];
  const strut = rig.strut as unknown as StrutDef;
  const links = [...new Set(joints.flatMap((j) => [j.parent, j.child]))];
  const got = linkMatrices(links, joints, clampAngles(joints, [], rig.angles), [strut]);
  for (const [name, want] of Object.entries(rig.matrices as Record<string, number[]>)) {
    const e = got[name]!.elements; // columns first
    for (let i = 0; i < 3; i++) for (let j = 0; j < 4; j++) expect(e[4 * j + i]!).toBeCloseTo(want[4 * i + j]!, 5);
  }
});
