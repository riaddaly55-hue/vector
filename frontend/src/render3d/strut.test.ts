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
    // the foot stays where it is and the body takes the difference
    const foot = new Vector3(...at).applyMatrix4(got.FL_lower!);
    foot.toArray().forEach((v, i) => expect(v).toBeCloseTo(at[i]!, 6));
    const drop = new Vector3(...at).applyMatrix4(free.FL_lower!).z + 230;
    expect(got.base!.elements[14]!).toBeCloseTo(-drop, 6);
  }
});

it("a lifted foot has no say in where the machine stands", () => {
  const swing: JointDef = { name: "s", parent: "base", child: "leg", origin: [0, 0, 0], axis: [0, 1, 0], lower_deg: -90, upper_deg: 90 };
  const feet = [{ link: "base", at: [50, 0, -100] as [number, number, number], radius: 5 }, { link: "leg", at: [0, 0, -100] as [number, number, number], radius: 5 }];
  const got = linkMatrices(["base", "leg"], [swing], { s: 40 }, [], feet); // lifts the second foot by 23 mm
  expect(got.base!.elements[12]!).toBeCloseTo(0, 9);
  expect(got.base!.elements[14]!).toBeCloseTo(0, 9);
});
