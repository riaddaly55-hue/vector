import { describe, expect, it } from "vitest";
import { axisRotation, clampValue, decodeMesh, maxDiff, placements, type InstanceInfo, type JointInfo, type Mat4 } from "../forge/assemblyMath";
import { viewFromResult } from "../forge/AssemblyView";
import mechanism from "../forge/mechanism.fixture.json";
import fixture from "../forge/robotArm.fixture.json";

// The fixture comes from the real engine (vector.forge cad.assembly on the generic robot arm template):
// its instance transforms at the default pose, and a second pose from the engine's placements().
const instances = fixture.instances as unknown as (InstanceInfo & { transform: Mat4 })[];
const joints = fixture.joints as unknown as JointInfo[];

describe("forge assembly maths", () => {
  it("reproduces the engine's placements at the default pose", () => {
    const world = placements(instances, joints);
    for (const inst of instances) expect(maxDiff(world[inst.name]!, inst.transform)).toBeLessThan(1e-9);
  });

  it("reproduces the engine's placements at a moved pose", () => {
    const world = placements(instances, joints, fixture.pose2.values);
    for (const [name, m] of Object.entries(fixture.pose2.transforms)) expect(maxDiff(world[name]!, m as Mat4)).toBeLessThan(1e-9);
  });

  it("matches the engine with an aligned child axis, a child offset and a prismatic joint in cm", () => {
    const inst = mechanism.instances as unknown as (InstanceInfo & { transform: Mat4 })[];
    const js = mechanism.joints as unknown as JointInfo[];
    expect(js.map((j) => j.type)).toEqual(["prismatic", "revolute"]);
    const atDefault = placements(inst, js);
    for (const i of inst) expect(maxDiff(atDefault[i.name]!, i.transform)).toBeLessThan(1e-9);
    const moved = placements(inst, js, mechanism.pose2.values);
    for (const [name, m] of Object.entries(mechanism.pose2.transforms)) expect(maxDiff(moved[name]!, m as Mat4)).toBeLessThan(1e-9);
  });

  it("keeps joints within their limits and fixed joints at zero", () => {
    const arm = joints.find((j) => j.child === "upper_arm")!;
    expect(clampValue(arm, 500)).toBe(arm.upper);
    expect(clampValue(arm, -500)).toBe(arm.lower);
    const flange = joints.find((j) => j.child === "flange")!;
    expect(clampValue(flange, 42)).toBe(0);
  });

  it("rotates about an axis by the right-hand rule", () => {
    const r = axisRotation([0, 0, 1], 90);
    expect(r[0]![1]).toBeCloseTo(-1, 12);
    expect(r[1]![0]).toBeCloseTo(1, 12);
  });

  it("decodes an inline mesh and rejects a bad index", () => {
    const enc = (a: ArrayBufferView) => btoa(String.fromCharCode(...new Uint8Array(a.buffer)));
    const pos = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]);
    const ok = decodeMesh({ positions_b64: enc(pos), indices_b64: enc(new Uint32Array([0, 1, 2])), vertices: 3, triangles: 1 });
    expect(Array.from(ok.positions)).toEqual(Array.from(pos));
    expect(() => decodeMesh({ positions_b64: enc(pos), indices_b64: enc(new Uint32Array([0, 1, 7])), vertices: 3, triangles: 1 })).toThrow();
  });

  it("builds the viewer model from an assembly result", () => {
    const res = {
      name: "robot_arm",
      verified: true,
      mass_properties: { mass_kg: 2.5 },
      parts: { base: { material: "steel-1018", mass_properties: { mass_kg: 2 }, mesh: null, color: "#3a3a3a" } },
      instances: [{ name: "base", parent: null }],
      joints: [],
      checks: [{ name: "a", status: "passed" }, { name: "b", status: "failed" }],
      joint_ranges: [{ joint: "x", samples: [{ clear: true }, { clear: false }] }],
      engines: { cadquery: "2.8.0" },
    };
    const v = viewFromResult("fj_0123456789abcdef", res, ["robot_arm.step", "result.json"]);
    expect(v.verified).toBe(true);
    expect(v.failedChecks).toEqual(["b"]);
    expect(v.sweeps).toEqual([{ joint: "x", samples: 2, clear: 1 }]);
    expect(v.parts[0]!.massKg).toBe(2);
    expect(v.engines).toContain("cadquery 2.8.0");
  });
});
