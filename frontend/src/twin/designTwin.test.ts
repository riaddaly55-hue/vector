import { describe, expect, it } from "vitest";
import { farthest, saturated, torqueLimits, withGearbox } from "./designTwin";

const model = {
  name: "arm",
  actuators: [
    { name: "servo_J1", joint: "J1", forcerange: [-0.55, 0.55] as [number, number] },
    { name: "servo_J6", joint: "J6" },
  ],
};

describe("design twin", () => {
  it("scales datasheet torque limits by an assumed gearbox, leaving the original intact", () => {
    const g = withGearbox(model, 20, 0.85);
    expect(g.actuators[0]!.forcerange![1]).toBeCloseTo(9.35, 6);
    expect(g.actuators[1]!.forcerange).toBeUndefined();
    expect(model.actuators[0]!.forcerange![1]).toBe(0.55);
    expect(withGearbox(model, 1, 1).actuators[0]!.forcerange).toEqual([-0.55, 0.55]);
  });
  it("reflects the rotor inertia, damps for it, and leaves a geared servo alone", () => {
    const row = { link: "l", mass_kg: 1, driver: null, torque_limit_nm: 1 };
    const m = { bodies: [{ joint: { name: "J1" } }, {}, { joint: { name: "J6" } }] as { joint?: { name: string; armature?: number } }[], actuators: [{ joint: "J1", kp: 200, kv: 5, forcerange: [-1, 1] as [number, number] }, { joint: "J6", kp: 200, kv: 5, forcerange: [-2, 2] as [number, number] }] };
    const g = withGearbox(m, 50, 0.8, [
      { ...row, joint: "J1", drive_inertia_kg_m2: 8e-6, drive_has_gears: false, axis_inertia_kg_m2: 0.03 },
      { ...row, joint: "J6", drive_inertia_kg_m2: 0.01, drive_has_gears: true, axis_inertia_kg_m2: 0.0001 },
    ]);
    expect(g.bodies![0]!.joint!.armature).toBeCloseTo(0.02, 9);
    expect(g.actuators[0]!.kv).toBeCloseTo(2 * Math.sqrt(200 * 0.05), 9);
    expect(g.actuators[0]!.forcerange![1]).toBeCloseTo(40, 9);
    expect(g.bodies![2]!.joint!.armature).toBeCloseTo(0.01, 9);
    expect(g.actuators[1]!.forcerange![1]).toBe(2);
  });
  it("keeps the joint farthest from its target, in the degrees the telemetry uses", () => {
    const a = farthest(null, ["J1", "J2"], [10, 57.3], { J1: 11, J2: 62 });
    expect(a?.joint).toBe("J2");
    expect(a?.deg).toBeCloseTo(4.7, 9);
    expect(farthest(a, ["J1", "J2"], [10, 62], { J1: 11, J2: 62 })).toBe(a);
  });
  it("reads limits and flags saturation", () => {
    const lim = torqueLimits(withGearbox(model, 10, 1));
    expect(lim.J1).toBeCloseTo(5.5, 6);
    expect(lim.J6).toBeNull();
    expect(saturated(-5.49, lim.J1)).toBe(true);
    expect(saturated(4.0, lim.J1)).toBe(false);
    expect(saturated(100, lim.J6)).toBe(false);
  });
});
