import { describe, expect, it } from "vitest";
import { parseCommand } from "../components/shell/command";
import { protectAr, protectEn } from "../i18n/protectMessages";
import type { Field } from "../lab/form";
import { along, bodyOf, HEADS, LAYERS, MODES, plain, plots, SPEC, START } from "./spec";

const init = (f: Field) => f.init, words = protectEn as Record<string, string>;

describe("protection lab forms", () => {
  it("send what is shown", () => {
    expect(bodyOf("cushion", init)).toEqual({ body: { foam: "epp60", mass_kg: 5, drop_m: 1, thick_mm: 30, area_cm2: 100, limit_g: 100 } });
    expect(bodyOf("laminate", init)).toMatchObject({ body: { angles: [0, 45, -45, 90, 90, -45, 45, 0], rule: "tsai_wu" } });
    // the digits of the IP code are text, the overvoltage category is a number
    expect(bodyOf("enclosure", init)).toMatchObject({ body: { solid: "6", water: "7", depth_m: 1 } });
    expect(bodyOf("spacing", init)).toMatchObject({ body: { category: 2, degree: 2, reinforced: false } });
  });
  it("read the layers of a wall and name what does not fit", () => {
    expect(bodyOf("wall", init)).toMatchObject({ body: { layers: [["gypsum", 12.5], ["mineral_wool", 100], ["brick", 100]], hot_c: 20, cold_c: -10 } });
    for (const bad of ["wool 100", "gypsum", "gypsum -5", ""]) expect(bodyOf("wall", (f) => (f.key === "layers" ? bad : f.init))).toMatchObject({ wrong: { key: "layers" } });
  });
  it("have words for every field, choice and value in both languages", () => {
    for (const m of MODES) {
      expect(words[`pr.mode.${m}`]).toBeTruthy();
      for (const f of SPEC[m]) { expect(words[`pr.f.${f.key}`], f.key).toBeTruthy(); if (f.options && !plain(f)) for (const o of f.options) expect(words[`pr.o.${o}`], o).toBeTruthy(); }
      for (const [path] of HEADS[m]) expect(words[`pr.h.${path}`], path).toBeTruthy();
    }
    for (const l of LAYERS) expect(words[`pr.o.${l}`], l).toBeTruthy();
    for (const [m, sets] of Object.entries(START)) for (const set of Object.values(sets)) for (const k of Object.keys(set)) expect(SPEC[m as "seal"].some((f) => f.key === k), k).toBe(true);
    for (const [k, v] of Object.entries(protectAr)) expect(v, k).toMatch(/[\u0600-\u06ff]/);
  });
  it("leave out of the charts what has no value", () => {
    const d = { pulse: { ms: [0, 1], g: [0, 5] }, sweep: { mm: [10, 20, 30], g: [null, 90, 60] }, stress: { strain: [0, 1], mpa: [0, 1] } };
    expect(plots("cushion", d, (k) => k)[1]!.series[0]).toMatchObject({ x: [20, 30], y: [90, 60] });
    expect(along([0, 1, 2], [0, 10, 0], 1.5)).toBe(5);
    expect(along([0, 1, 2], [0, 10, 4], 9)).toBe(4);
  });
  it("open by name", () => {
    expect(parseCommand("open protection lab")).toEqual({ kind: "protection" });
    expect(parseCommand("افتح مختبر الحماية")).toEqual({ kind: "protection" });
  });
});
