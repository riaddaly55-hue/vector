import { describe, expect, it } from "vitest";
import { saturated, torqueLimits, withGearbox } from "./designTwin";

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
  it("reads limits and flags saturation", () => {
    const lim = torqueLimits(withGearbox(model, 10, 1));
    expect(lim.J1).toBeCloseTo(5.5, 6);
    expect(lim.J6).toBeNull();
    expect(saturated(-5.49, lim.J1)).toBe(true);
    expect(saturated(4.0, lim.J1)).toBe(false);
    expect(saturated(100, lim.J6)).toBe(false);
  });
});
