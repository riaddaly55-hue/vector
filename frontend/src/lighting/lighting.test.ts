import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { parseCommand } from "../components/shell/command";
import { lightAr, lightEn } from "../i18n/lightMessages";
import type { Field } from "../lab/form";
import { buildLamps, candela, cctHex, glowNits, luxOf, newLamp, nits, order, panelSide, placeOf, seen } from "../render3d/lamps";
import { NO_LAMPS, referenceLux } from "../studio/LightPanel";
import { bodyOf, HEADS, LEDS, MODES, plain, sample, SPEC } from "./spec";
import { heat, studioLamp } from "./stages";

const init = (f: Field) => f.init, words = lightEn as Record<string, string>;

describe("light lab forms", () => {
  it("send what is shown", () => {
    expect(bodyOf("lamp", init)).toMatchObject({ body: { led: "xpg3", count: 6, battery_wh: 50 } });
    const r = bodyOf("driver", (f) => (f.key === "kind" ? "resistor" : f.init)), b = bodyOf("driver", init);
    expect("body" in r && "khz" in r.body).toBe(false);
    expect("body" in b && b.body).toMatchObject({ kind: "buck", khz: 300 });
    expect("body" in b && "dim_hz" in b.body).toBe(false);
    expect(LEDS).toHaveLength(22);
  });
  it("have words for every field, choice and value in both languages", () => {
    for (const m of MODES) {
      for (const f of SPEC[m]) { expect(words[`li.f.${f.key}`], f.key).toBeTruthy(); if (f.options && !plain(f)) for (const o of f.options) expect(words[`li.o.${o}`], o).toBeTruthy(); }
      for (const [path] of HEADS[m]) expect(words[`li.h.${path}`], path).toBeTruthy();
    }
    for (const [k, v] of Object.entries(lightAr)) expect(v, k).toMatch(/[\u0600-\u06ff]/);
  });
  it("read maps between their points and colour heat from dark to light", () => {
    expect(sample([[0, 1], [2, 3]], 0.5, 0.5)).toBe(1.5);
    expect(sample([[0, 1], [2, 3]], 1, 1)).toBe(3);
    const sum = (v: number) => heat(v).reduce((a, b) => a + b);
    expect(sum(0)).toBe(0); expect(sum(0.5)).toBeGreaterThan(sum(0.2)); expect(sum(1)).toBeGreaterThan(sum(0.8));
  });
});

describe("studio lamps in real units", () => {
  const spot = newLamp(100, { lumen: 1000, beam: 60, far: 2000 });
  it("keep all lumens inside the beam and half the candela at the beam angle", () => {
    const soft = (c: number) => c ** order(60);
    expect(soft(Math.cos(Math.PI / 6))).toBeCloseTo(0.5, 6);
    let flux = 0;
    for (let i = 0; i < 20000; i++) flux += (2 * Math.PI * candela(spot) * soft((i + 0.5) / 20000)) / 20000;
    expect(flux).toBeCloseTo(1000, 3);
    // the light lab says 1524 cd for 1646 lm at 60 degrees
    expect(candela({ ...spot, lumen: 1646 })).toBeCloseTo((1646 * (order(60) + 1)) / (2 * Math.PI), 9);
    expect(Math.round(candela({ ...spot, lumen: 1646 }) / 10)).toBe(152);
    // the changed shader is in place and gets the half beam angle as its inner edge
    expect(THREE.ShaderChunk.lights_pars_begin).toContain("log( penumbraCosine )");
    const s = buildLamps([spot], new THREE.Vector3(), 100, false).children.find((o) => (o as THREE.SpotLight).isSpotLight) as THREE.SpotLight;
    expect(Math.cos(s.angle)).toBeLessThan(1e-4); expect(s.angle * (1 - s.penumbra)).toBeCloseTo(Math.PI / 6, 9);
    expect(luxOf(spot)).toBeCloseTo(candela(spot) / 4, 6);
    expect(luxOf(newLamp(1, { kind: "bulb", lumen: 1000, far: 1000 }))).toBeCloseTo(1000 / (4 * Math.PI), 6);
  });
  it("give the renderer intensities that make a white surface at the reference look white", () => {
    const g = buildLamps([spot], new THREE.Vector3(), luxOf(spot), true), l = g.children.find((o) => (o as THREE.SpotLight).isSpotLight) as THREE.SpotLight;
    // three.js: radiance of a white matt surface = intensity / distance² / π
    expect(l.intensity / 2000 ** 2 / Math.PI).toBeCloseTo(1, 6);
    expect(0.2126 * l.color.r + 0.7152 * l.color.g + 0.0722 * l.color.b).toBeCloseTo(1, 6);
    expect(l.castShadow).toBe(true);
    const p = newLamp(100, { kind: "panel", lumen: 1000, far: 2000 });
    expect(nits(p) * Math.PI * (panelSide(p) / 1000) ** 2).toBeCloseTo(1000, 6);
  });
  it("look white at the camera's white balance and spread a glowing part's lumens over its area", () => {
    for (const v of seen(3000, 3000).toArray()) expect(v).toBeCloseTo(1, 9);
    expect(seen(3000, 5000).r).toBeGreaterThan(seen(3000, 5000).b);
    expect(glowNits({ lumen: 100, cct: 3000 }, 1e6)).toBeCloseTo(100 / Math.PI, 9);
    expect(referenceLux({ ...NO_LAMPS, exposure: 0, glows: { a: { lumen: 4 * Math.PI, cct: 3000 } } }, 100)).toBeCloseTo(100, 6);
  });
  it("have the same colours as the calculation", () => { expect([2700, 4000, 6500].map(cctHex)).toEqual(["#ffae59", "#ffd4a6", "#fff9fe"]); });
  it("stand where the sliders say and set the camera", () => {
    expect(placeOf({ ...spot, around: 0, up: 0 }, new THREE.Vector3(1, 2, 3)).toArray()).toEqual([1, 2, 2003]);
    expect(placeOf({ ...spot, up: 90 }, new THREE.Vector3()).y).toBeCloseTo(2000);
    const s = { ...NO_LAMPS, exposure: 0, lamps: [spot, spot] };
    expect(referenceLux(s)).toBeCloseTo(2 * luxOf(spot)); expect(referenceLux({ ...s, exposure: 1 })).toBeCloseTo(luxOf(spot));
  });
  it("take over a calculated lamp", () => { expect(studioLamp({ lumen: 1646.2, cct: 4000, beam_deg: 60 })).toEqual({ kind: "spot", lumen: 1646, cct: 4000, beam: 60 });
    expect(studioLamp({ lumen: 50, cct: 0, colour: "#ff2a00", beam_deg: 130 })).toEqual({ kind: "spot", lumen: 50, cct: 4000, beam: 130, hex: "#ff2a00" });
    const red = seen(4000, 5000, "#ff2a00"); expect(red.r).toBeGreaterThan(20 * red.b); });
});

it("opens by name", () => { for (const c of ["open light lab", "open the lighting lab"]) expect(parseCommand(c)).toEqual({ kind: "lighting" }); });
