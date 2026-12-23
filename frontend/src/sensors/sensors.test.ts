import { describe, expect, it } from "vitest";
import { sensorAr, sensorEn } from "../i18n/sensorMessages";
import { axes, gauss, net, reach, type Mount } from "./sight";
import { bodyOf, headKinds, headsOf, MODES, SPEC, visible, type Field } from "./spec";

const eye = (more: Partial<Mount>): Mount => ({ name: "a", at: [0, 0, 2], yaw_deg: 0, pitch_deg: 0, h_fov_deg: 90, v_fov_deg: 60, far_m: 10, near_m: 0, shape: "pyramid", ...more });
const init = (f: Field) => f.init;

describe("fields of view", () => {
  it("looks where yaw and pitch say", () => {
    const [f, l, u] = axes(90, -45);
    [0, Math.SQRT1_2, -Math.SQRT1_2].forEach((v, i) => expect(f[i]).toBeCloseTo(v, 12));
    [-1, 0, 0].forEach((v, i) => expect(l[i]).toBeCloseTo(v, 12));
    [0, Math.SQRT1_2, Math.SQRT1_2].forEach((v, i) => expect(u[i]).toBeCloseTo(v, 12));
  });
  it("spans the stated angles", () => {
    const rows = net(eye({}), 8, 8), mid = (r: number, c: number) => rows[r]![c]!;
    expect(Math.atan2(mid(8, 4)[1], mid(8, 4)[0]) * (180 / Math.PI)).toBeCloseTo(45, 9);
    expect(Math.atan2(mid(4, 8)[2], mid(4, 8)[0]) * (180 / Math.PI)).toBeCloseTo(30, 9);
    for (const d of net(eye({ shape: "cone", h_fov_deg: 40 }), 4, 12)[4]!) expect(Math.acos(d[0]) * (180 / Math.PI)).toBeCloseTo(20, 9);
  });
  it("stops at the floor, a wall and a box", () => {
    const s = Math.SQRT1_2;
    expect(reach([0, 0, 2], [s, 0, -s], 10, null, [])).toBeCloseTo(2 / s, 9);
    expect(reach([1, 1, 2], [1, 0, 0], 10, [4, 4, 3], [])).toBeCloseTo(3, 9);
    expect(reach([1, 1, 2], [-1, 0, 0], 10, [4, 4, 3], [])).toBeCloseTo(1, 9);
    expect(reach([0, 0, 1], [1, 0, 0], 10, null, [{ centre: [3, 0, 1], size: [1, 1, 2], yaw_deg: 45 }])).toBeCloseTo(3 - s, 9);
    expect(reach([0, 0, 1], [0, 0, 1], 7, null, [{ centre: [3, 0, 1], size: [1, 1, 2], yaw_deg: 0 }])).toBe(7);
  });
  it("makes repeatable noise of unit size", () => {
    const a = gauss(3), v = Array.from({ length: 20000 }, a), mean = v.reduce((s, x) => s + x, 0) / v.length;
    expect(mean).toBeCloseTo(0, 1);
    expect(Math.sqrt(v.reduce((s, x) => s + (x - mean) ** 2, 0) / v.length)).toBeCloseTo(1, 1);
    expect(gauss(3)()).toBe(v[0]);
  });
});

describe("the sensor forms", () => {
  it("reads boxes, lists and named sensors", () => {
    const made = bodyOf("coverage", init);
    if ("wrong" in made) throw new Error("refused");
    expect(made.body.area_m).toEqual([8, 6]);
    expect((made.body.boxes as unknown[])[0]).toEqual({ centre: [3, 2, 0.9], size: [2, 0.6, 1.8], yaw_deg: 0 });
    expect(made.body).not.toHaveProperty("far_m");
    const fused = bodyOf("fuse", (f) => (f.key === "sensors" ? "my sonar 0.03 15 0.05 4 0.05" : f.init));
    expect("body" in fused && fused.body.sensors).toEqual([{ name: "my sonar", sd_m: 0.03, rate_hz: 15, near_m: 0.05, far_m: 4, false_share: 0.05 }]);
    expect(bodyOf("fuse", (f) => (f.key === "sensors" ? "x 1 2" : f.init))).toHaveProperty("wrong");
    expect(bodyOf("camera", (f) => (f.key === "lux" ? "many" : f.init))).toHaveProperty("wrong");
  });
  it("sends only the fields of the chosen method", () => {
    const made = bodyOf("range", (f) => (f.key === "method" ? "radar" : f.init));
    expect("body" in made && Object.keys(made.body)).toContain("rcs_m2");
    expect("body" in made && Object.keys(made.body)).not.toContain("freq_khz");
  });
  it("has headlines and labels for every view in both languages", () => {
    expect(Object.keys(sensorAr).sort()).toEqual(Object.keys(sensorEn).sort());
    const has = (k: string) => k in sensorEn;
    for (const m of MODES) {
      expect(has(`sn.mode.${m}`)).toBe(true);
      if (m === "library") continue;
      for (const f of SPEC[m]) { expect(has(f.label), f.label).toBe(true); if (f.options && !f.numeric && f.key !== "grade") for (const o of f.options) expect(has(`sn.o.${o}`), o).toBe(true); }
      const firsts = SPEC[m][0]!.options ?? [""];
      for (const o of firsts) { expect(headsOf(m, o).length, `${m} ${o}`).toBeGreaterThan(0); expect(visible(m, o).length).toBeGreaterThan(1); for (const h of headsOf(m, o)) expect(has(h[1]), h[1]).toBe(true); }
    }
    expect(headKinds.length).toBeGreaterThan(15);
  });
});
