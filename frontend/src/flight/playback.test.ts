import { describe, expect, it } from "vitest";
import { outcome } from "./Playback";
import { between, parseWaypoints, rotorCentre, parseStations, sampleAt, shownAngles, ticks, toThree, turning } from "./playback";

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
    expect(parseWaypoints("  ")).toEqual([]); // the simulator flies its own tour
  });
  it("picks round ticks inside the range", () => {
    expect(ticks(0, 20)).toEqual([0, 5, 10, 15, 20]);
    expect(ticks(14.7, 16.8).every((v) => v >= 14.7 && v <= 16.8)).toBe(true);
  });
  it("interpolates between samples and stops at the end", () => {
    const b = between([0, 1, 2], 1.25);
    expect([b.k, b.next]).toEqual([1, 2]);
    expect(b.f).toBeCloseTo(0.25);
    expect(between([0, 1, 2], 9)).toEqual({ k: 2, next: 2, f: 0 });
  });
  it("turns each rotor against its reaction torque and places it as the simulator does", () => {
    expect([1, 1, -1, -1, 1, -1].map(turning)).toEqual([-1, -1, 1, 1, -1, 1]);
    const [x, y] = rotorCentre(0, 4, 1); // front left first
    expect(x).toBeCloseTo(Math.SQRT1_2);
    expect(y).toBeCloseTo(Math.SQRT1_2);
  });
  it("integrates rotor angles, so a speed change never makes the blades jump or run backwards", () => {
    const a = shownAngles([0, 1, 2, 3], [[100], [100], [10], [0]], 1).map((r) => r[0] ?? NaN);
    expect(a[1]).toBeCloseTo(2 * Math.PI);
    a.slice(1).forEach((q, i) => expect(q).toBeGreaterThan(a[i] ?? NaN));
  });
  it("reports control only on the simulator's positive evidence", () => {
    const base = { crashed_at_s: null, assumptions: [] };
    expect(outcome({ ...base, in_control: true, on_target: false })).toEqual({ key: "fl.off_target", at: null, bad: true });
    expect(outcome({ ...base, in_control: true })).toEqual({ key: "fl.controlled", at: null, bad: false });
    expect(outcome({ ...base, in_control: false, lost_control_at_s: 5 })).toEqual({ key: "fl.lost", at: 5, bad: true });
    expect(outcome({ ...base })).toEqual({ key: "fl.unproven", at: null, bad: true });
    expect(outcome({ ...base, crashed_at_s: 9, battery_empty_at_s: 4 }).key).toBe("fl.empty_battery");
    expect(outcome({ ...base, crashed_at_s: 12, in_control: true }).key).toBe("fl.crashed");
    expect(outcome({ ...base, completed: false }).key).toBe("fl.unfinished");
  });
});

describe("blade stations", () => {
  it("reads a pasted UIUC geometry table and rejects a broken one", () => {
    const table = "r/R    c/R     beta\n0.15 0.138 37.9\n0.20 0.154 45.8\n0.25,0.175,44.2\n0.30 0.190 38.4\n";
    expect(parseStations(table)).toEqual([[0.15, 0.138, 37.9], [0.2, 0.154, 45.8], [0.25, 0.175, 44.2], [0.3, 0.19, 38.4]]);
    expect(parseStations("  \n")).toBeUndefined();
    expect(parseStations("0.15 0.138\n0.2 1 1\n0.3 1 1\n0.4 1 1")).toBeNull();
    expect(parseStations("0.15 0.138 37")).toBeNull();
  });
});
