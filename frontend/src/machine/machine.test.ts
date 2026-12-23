import { describe, expect, it } from "vitest";
import { parseCommand } from "../components/shell/command";
import { machineAr, machineEn } from "../i18n/machineMessages";
import { jobOf, TABS, type Arm } from "./ArmView";
import { bodyOf, HEADS, MODES, plots, SPEC } from "./spec";

const words = machineEn as Record<string, string>;
describe("machine lab", () => {
  it("has words for every field, choice, value and tab in both languages", () => {
    for (const m of MODES) {
      expect(words[`mc.mode.${m}`]).toBeTruthy();
      for (const f of SPEC[m]) { expect(words[`mc.f.${f.key}`], f.key).toBeTruthy(); for (const o of f.options ?? []) expect(words[`mc.o.${o}`], o).toBeTruthy(); }
      for (const [path] of HEADS[m]) expect(words[`mc.h.${path}`], path).toBeTruthy();
    }
    for (const k of TABS) expect(words[`mc.tab.${k}`]).toBeTruthy();
    for (const [k, v] of Object.entries(machineAr)) expect(v, k).toMatch(/[\u0600-\u06ff]/);
  });
  it("sends numbers as numbers and tables as typed", () => {
    expect(bodyOf("arm", (f) => f.init)).toEqual({ body: { reach_mm: 450, payload_kg: 1, move_s: 1, hours: 2, safety: 2, person_m: 1.75, literature: false } });
    expect(bodyOf("heat", (f) => (f.key === "parts" ? "a, 1, 2, 3" : f.init))).toMatchObject({ body: { parts: "a, 1, 2, 3", air_c: 25 } });
    expect(bodyOf("control", (f) => (f.key === "plant" ? "custom" : f.init))).toMatchObject({ body: { plant: "custom", num: "1", den: "1, 1, 0" } });
  });
  it("draws one line per part and finds the last result of a tool", () => {
    const d = { parts: [{ name: "a" }, { name: "b" }], course: { t: [0, 1], temps: [[1, 2], [3, 4]] } };
    expect(plots("heat", d, (k) => k)[0]!.series.map((s) => [s.name, s.y])).toEqual([["a", [1, 3]], ["b", [2, 4]]]);
    const arm = { stages: [{ key: "sizing", calls: [{ tool: "forge.fea", job: "1" }, { tool: "forge.fea", job: "2" }, { tool: "forge.fea" }] }] } as unknown as Arm;
    expect(jobOf(arm, "sizing", "forge.fea")).toBe("2");
  });
  it("opens by name", () => {
    expect(parseCommand("open machine lab")).toEqual({ kind: "machine" });
    expect(parseCommand("افتح مختبر الآلات")).toEqual({ kind: "machine" });
  });
});
