import { describe, expect, it } from "vitest";
import type { BrepPick } from "../render3d/StudioRenderer";
import { mateFromPick, newKey } from "./added";
import { spread } from "./DimensionLayer";
import { migrate, type Version } from "./history";
import { trackPeaks } from "../twin/designTwin";

const pick = (over: Partial<BrepPick["local"]>, mode: "face" | "edge" = "face"): BrepPick => ({
  mode, node: "base_plate", host: "base_plate", point: [0, 0, 8], normal: [0, 0, 1], edge: null,
  face: { triangles: 2, area_mm2: 100, centroid: [0, 0, 8], normal: [0, 0, 1], kind: "planar" },
  local: { point: [30, 10, 8], centroid: [0, 0, 8], normal: [0, 0, 1], circle: null, ...over },
});
const hole = { centre: [32, 12, 8] as [number, number, number], radius: 3.3, normal: [0, 0, -1] as [number, number, number], distance: 1 };

describe("the mate for a picked spot", () => {
  it("is flush on the planar face, at the clicked offset from its centroid", () => {
    expect(mateFromPick(pick({}), "servo")).toEqual({ host: "base_plate", kind: "face", normal: [0, 0, 1], centre: [0, 0, 8], offset: [30, 10, 0] });
  });
  it("is concentric for a screw near a hole, with the face's own direction", () => {
    expect(mateFromPick(pick({ circle: hole }), "screw")).toEqual({ host: "base_plate", kind: "axis", normal: [0, 0, 1], centre: hole.centre, radius: 3.3 });
  });
  it("ignores a hole that is far away, or a part that does not go in holes", () => {
    expect(mateFromPick(pick({ circle: { ...hole, distance: 40 } }), "screw")!.kind).toBe("face");
    expect(mateFromPick(pick({ circle: hole }), "board")!.kind).toBe("face");
  });
  it("uses the circle's axis inside a hole (a curved face), and an edge picked on purpose", () => {
    expect(mateFromPick(pick({ circle: hole, normal: null }), "bearing")!.normal).toEqual([0, 0, -1]);
    expect(mateFromPick(pick({ circle: { ...hole, distance: 40 } }, "edge"), "board")!.kind).toBe("axis");
  });
  it("is none on a curved face without a circle", () => {
    expect(mateFromPick(pick({ normal: null }), "servo")).toBeNull();
    expect(mateFromPick(null, "servo")).toBeNull();
  });
});

describe("studio state", () => {
  it("gives every added part its own key within the worker's 24 characters", () => {
    const parts = [{ key: "screw_m5_1", component: "screw_m5" }];
    expect(newKey("screw_m5", parts)).toBe("screw_m5_2");
    expect(newKey("a_very_long_component_name", []).length).toBeLessThanOrEqual(24);
  });
  it("restores an old version to the same shape after forearm_length was redefined", () => {
    const old: Version = { name: "v1", at: "", job: null, state: { params: { forearm_length: 200, arm_width: 60 }, angles: {} } };
    const now = migrate(old);
    expect(now.state.params).toEqual({ forearm_length: 215, arm_width: 60 });
    expect(migrate(now)).toBe(now);
  });
});

it("overlapping dimension labels are moved apart", () => {
  const [a, b, c] = spread([{ x: 100, y: 50 }, { x: 110, y: 55 }, { x: 400, y: 52 }]);
  expect(Math.abs(a!.y - b!.y)).toBeGreaterThanOrEqual(20);
  expect(c).toEqual({ x: 400, y: 52 });
});

it("the twin keeps each joint's highest share of its torque limit", () => {
  const limits = { J1: 10, J2: null };
  const p = trackPeaks(trackPeaks({}, ["J1", "J2"], [-8, 3], limits), ["J1", "J2"], [2, 9], limits);
  expect(p).toEqual({ J1: 0.8 });
});
