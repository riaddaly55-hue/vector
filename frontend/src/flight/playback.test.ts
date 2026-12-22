import { describe, expect, it } from "vitest";
import { parseWaypoints, sampleAt, ticks, toThree } from "./playback";

describe("flight playback", () => {
  it("finds the last sample at or before a time, clamped to the log", () => {
    const t = [0, 0.04, 0.08, 0.12];
    expect([sampleAt(t, -1), sampleAt(t, 0.05), sampleAt(t, 0.08), sampleAt(t, 9)]).toEqual([0, 1, 2, 3]);
    expect(sampleAt([], 1)).toBe(0);
  });
  it("maps z-up simulation axes to y-up scene axes without mirroring", () => {
    const [f, l, u] = [toThree([1, 0, 0]), toThree([0, 1, 0]), toThree([0, 0, 1])];
    const cross = [f[1] * l[2] - f[2] * l[1], f[2] * l[0] - f[0] * l[2], f[0] * l[1] - f[1] * l[0]];
    cross.forEach((c, i) => expect(c).toBeCloseTo(u[i] ?? NaN)); // right-handed
  });
  it("parses waypoints and rejects malformed rows", () => {
    expect(parseWaypoints("0 0 0 2\n4, 2, 0, 2\n")).toEqual([[0, 0, 0, 2], [4, 2, 0, 2]]);
    expect(parseWaypoints("0 0 2")).toBeNull();
    expect(parseWaypoints("0 0 x 2")).toBeNull();
    expect(parseWaypoints("  ")).toBeNull();
  });
  it("picks round ticks inside the range", () => {
    expect(ticks(0, 20)).toEqual([0, 5, 10, 15, 20]);
    expect(ticks(14.7, 16.8).every((v) => v >= 14.7 && v <= 16.8)).toBe(true);
  });
});
