import { describe, expect, it } from "vitest";
import { actuatorAr, actuatorEn } from "../i18n/actuatorMessages";
import { flatten, HEADS, MODES, parseRows, pick, SPEC } from "./spec";

describe("actuator workspace", () => {
  it("has a label in both languages for every field, choice and headline", () => {
    for (const m of MODES) {
      const keys = [`ac.mode.${m}`, ...SPEC[m].map((f) => f.label), ...HEADS[m].map((h) => h[1]), ...SPEC[m].flatMap((f) => f.options ?? []).map((o) => o[1]).filter((o) => o.startsWith("ac."))];
      for (const k of keys) { expect(actuatorEn, k).toHaveProperty([k]); expect(actuatorAr, k).toHaveProperty([k]); }
    }
  });
  it("reads rows of numbers and refuses anything else", () => {
    expect(parseRows("40 20\n60, 28", 2)).toEqual([[40, 20], [60, 28]]);
    expect(parseRows("40 20 3", 2)).toBeNull();
    expect(parseRows("40 x", 2)).toBeNull();
    expect(parseRows("", 2)).toBeNull();
  });
  it("lists scalars and skips curves", () => {
    const d = { a_b: 1, curve: [1, 2, 3, 4, 5], gears: [{ SF: 2 }], none: null };
    expect(flatten(d)).toEqual([["a b", 1], ["gears · 1 · SF", 2]]);
    expect(pick(d, "gears.0.SF")).toBe(2);
  });
});
