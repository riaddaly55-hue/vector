import { Matrix4, Vector3 } from "three";
import { describe, expect, it } from "vitest";
import { robotAr, robotEn } from "../i18n/robotMessages";
import { frames, numbers, partPose, sample, type PartSpec, type RobotModel } from "./pose";

const EYE = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];
const along = (x: number) => [[1, 0, 0, x], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];
const joint = { kind: "revolute" as const, pre: EYE, post: along(1), axis: [0, 0, 1] as [number, number, number], lower: -3, upper: 3, body: [], radius: 0.05 };
const planar: RobotModel = { name: "2R", base: along(0.5), tool: EYE, home: [0, 0], joints: [{ ...joint, name: "a" }, { ...joint, name: "b" }] };

describe("robot poses", () => {
  it("places a planar arm by its closed form", () => {
    const p = new Vector3().setFromMatrixPosition(frames(planar, [0.4, 0.9]).tool);
    expect(p.x).toBeCloseTo(0.5 + Math.cos(0.4) + Math.cos(1.3), 12);
    expect(p.y).toBeCloseTo(Math.sin(0.4) + Math.sin(1.3), 12);
  });
  it("reads recorded motion between rows and holds its end", () => {
    const rows = [[0], [1], [3]];
    expect(sample(rows, 0.5, 0.25)).toEqual([0.5]);
    expect(sample(rows, 0.5, 9)).toEqual([3]);
    expect(sample(rows, [0, 1, 5], 3)).toEqual([2]);
    expect(sample(rows, [0, 1, 5], 7)).toEqual([3]);
  });
  it("carries a part with the tool without a jump at either end", () => {
    const part: PartSpec = { name: "p", size: [0.1, 0.1, 0.2], shape: "box", start: [1, 0, 0], goal: [0, 1, 0], start_yaw_deg: 0, goal_yaw_deg: 90, after: [], robot: null };
    const move = { part: "p", robot: "r", taken_s: 1, placed_s: 2 };
    const down = new Matrix4().makeRotationX(Math.PI), at = (x: number, y: number, yaw: number) => new Matrix4().makeRotationZ(yaw).multiply(down).setPosition(x, y, 0.2);
    const taken = at(1, 0, 0);
    const a = partPose(part, move, 1, taken, taken), b = partPose(part, move, 1.0001, taken, taken);
    const c = partPose(part, move, 1.9999, at(0, 1, Math.PI / 2), taken), d = partPose(part, move, 2, taken, taken);
    a.elements.forEach((v, i) => expect(b.elements[i]).toBeCloseTo(v, 9));
    c.elements.forEach((v, i) => expect(d.elements[i]).toBeCloseTo(v, 9));
  });
  it("reads number tables and refuses anything else", () => {
    expect(numbers("1 2, 3\n-4 5 6", 3)).toEqual([[1, 2, 3], [-4, 5, 6]]);
    expect(numbers("1 2", 3)).toBeNull();
    expect(numbers("1 x")).toBeNull();
  });
  it("has the same labels in both languages", () => {
    expect(Object.keys(robotAr).sort()).toEqual(Object.keys(robotEn).sort());
  });
});
