import { describe, expect, it } from "vitest";
import { parseCommand } from "../components/shell/command";
import { testlabAr, testlabEn } from "../i18n/testlabMessages";
import type { Field } from "../lab/form";
import { decades, n3 } from "./Graph";
import { bodyOf, HEADS, MODES, SPEC, START } from "./spec";

const init = (f: Field) => f.init, words = testlabEn as Record<string, string>;
const put = (key: string, v: string) => (f: Field) => (f.key === key ? v : f.init);

describe("test lab forms", () => {
  it("send the table as it is typed", () => {
    const csv = "strain (%),stress (MPa)\n0,0\n1,20\n";
    expect(bodyOf("tensile", put("csv", csv))).toMatchObject({ body: { csv, method: "auto", offset: 0.002 } });
    expect(bodyOf("compare", init)).toEqual({ body: { labs: false, weibull: false } });
    expect(bodyOf("effects", put("response", "yield"))).toEqual({ body: { response: "yield" } });
  });
  it("read the factors of a plan and name what does not fit", () => {
    expect(bodyOf("plan", init)).toMatchObject({ body: { design: "full", response: "strength", factors: [{ name: "temperature", low: 190, high: 230, unit: "°C" }, { name: "speed", low: 20 }, { name: "layer", high: 0.3 }] } });
    expect(bodyOf("plan", put("factors", "cure time, 1, 5"))).toMatchObject({ body: { factors: [{ name: "cure time", low: 1, high: 5, unit: "" }] } });
    for (const bad of ["", "speed", "speed 5 5", "speed 9 2 m"]) expect(bodyOf("plan", put("factors", bad))).toMatchObject({ wrong: { key: "factors" } });
  });
  it("have words for every field, choice and value in both languages", () => {
    for (const m of MODES) {
      expect(words[`tl.mode.${m}`]).toBeTruthy();
      for (const f of SPEC[m]) { expect(words[`tl.f.${f.key}`], f.key).toBeTruthy(); for (const o of f.options ?? []) expect(words[`tl.o.${o}`], o).toBeTruthy(); }
      for (const [path] of HEADS[m]) expect(words[`tl.h.${path}`], path).toBeTruthy();
    }
    for (const set of Object.values(START.plan)) expect(bodyOf("plan", (f) => (set as Record<string, string>)[f.key] ?? f.init)).toHaveProperty("body");
    for (const [k, v] of Object.entries(testlabAr)) if (!/^tl\.o\.(pp|abs)$/.test(k)) expect(v, k).toMatch(/[\u0600-\u06ff]/);
  });
  it("mark whole powers of ten", () => {
    expect(decades(-1.2, 3.4)).toEqual([-1, 0, 1, 2, 3]);
    expect(decades(0, 20).length).toBeLessThanOrEqual(8);
    expect(decades(2.1, 2.9).map((v) => Math.round(10 ** v))).toEqual([200, 500]);
    expect([n3(0), n3(1234), n3(2.5e-5), n3(3e7)]).toEqual(["0", "1230", "2.5e-5", "3.0e7"]);
  });
  it("open by name", () => {
    expect(parseCommand("open materials test lab")).toEqual({ kind: "testlab" });
    expect(parseCommand("افتح مختبر المواد")).toEqual({ kind: "testlab" });
  });
});
