import { describe, expect, it } from "vitest";
import { headsetAr, headsetEn } from "../i18n/headsetMessages";
import { parseCommand } from "../components/shell/command";
import { bell } from "./panels";
import { polar } from "./SoundStage";
import { between, bodyOf, headKey, HEADS, MODES, plain, SPEC, visible, type Field, type Grid } from "./spec";

const init = (f: Field) => f.init, words = headsetEn as Record<string, string>;

describe("headset forms", () => {
  it("send what is shown, as numbers and names", () => {
    const o = bodyOf("optics", init);
    expect("body" in o && o.body).toMatchObject({ kind: "aspheric", focal_mm: 50, glass: "pmma" });
    expect("body" in o && "tilt_deg" in o.body).toBe(false);
    const w = bodyOf("radio", (f) => (f.key === "link" ? "wifi" : f.init));
    expect("body" in w && w.body).toMatchObject({ band_ghz: "2.4", bandwidth_mhz: 20 });
    expect("body" in w && "tx_dbm" in w.body).toBe(false);
    const p = bodyOf("overlay", (f) => (f.key === "points" ? "1 0 0 960 540\n2 0.1 0 900 540" : f.init));
    expect("body" in p && p.body.points).toEqual([[1, 0, 0, 960, 540], [2, 0.1, 0, 900, 540]]);
    expect(bodyOf("overlay", (f) => (f.key === "points" ? "1 2 3" : f.init))).toHaveProperty("wrong");
    expect(bodyOf("fit", (f) => (f.key === "ipd_mm" ? "58" : f.init))).toHaveProperty("wrong");
  });
  it("have words for every field, choice and value in both languages", () => {
    for (const m of MODES) {
      const seen = new Set(SPEC[m][0]!.options?.flatMap((o) => visible(m, o)) ?? SPEC[m]);
      expect(seen.size).toBe(SPEC[m].length);
      for (const f of SPEC[m]) { expect(words[`hs.f.${f.key}`], f.key).toBeTruthy(); if (f.options && !plain(f)) for (const o of f.options) expect(words[`hs.o.${o}`], o).toBeTruthy(); }
      for (const [path] of HEADS[m]) expect(words[headKey(path)], path).toBeTruthy();
    }
    for (const [k, v] of Object.entries(headsetAr)) if (!/OLED|LCD|LED|LCoS|LoRa/.test(v)) expect(v, k).toMatch(/[\u0600-\u06ff]/);
  });
});

describe("headset pictures", () => {
  it("looks up places between traced directions", () => {
    const g: Grid = [0, 1, 2].map((r) => [0, 1, 2].map((c) => [c * 2, r * 3] as [number, number]));
    expect(between(g, 0.5, 1.5)).toEqual([1, 4.5]);
    expect(between(g, 2, 2)).toEqual([4, 6]);
  });
  it("draws the talker's side up", () => {
    const [x, y] = polar(0, 0), [l] = polar(90, 0);
    expect(x).toBe(150); expect(y).toBeLessThan(40); expect(l).toBeLessThan(40);
    expect(polar(0, -60)).toEqual([150, 150]);
  });
  it("has bell curves of equal area", () => { const sum = (s: number) => Array.from({ length: 400 }, (_, i) => bell(i / 2, 100, s)).reduce((a, b) => a + b); expect(sum(4)).toBeCloseTo(sum(9), 3); });
});

it("opens by name", () => { for (const c of ["open headset", "show me the headset lab"]) expect(parseCommand(c)).toEqual({ kind: "headset" }); });
