import { Vector3 } from "three";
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

it("a machine with feet stands on the lowest one in every pose", () => {
  const joints = rig.joints as unknown as JointDef[];
  const links = [...new Set(joints.flatMap((j) => [j.parent, j.child]))];
  const at = [180, 90, -230] as [number, number, number];
  const feet = [{ link: "FL_lower", at, radius: 13 }];
  for (const angles of [{}, { FL2: 15, FL3: 30 }, { FL2: -10, FL3: -20 }] as Record<string, number>[]) {
    const pose = clampAngles(joints, [], angles);
    const free = linkMatrices(links, joints, pose);
    const got = linkMatrices(links, joints, pose, [], feet);
    expect(new Vector3(...at).applyMatrix4(got.FL_lower!).z).toBeCloseTo(-230, 6);
    // the body takes the difference, sideways nothing moves
    const drop = new Vector3(...at).applyMatrix4(free.FL_lower!).z + 230;
    expect(got.base!.elements[14]!).toBeCloseTo(-drop, 6);
    expect(got.base!.elements[12]!).toBe(0);
  }
});
