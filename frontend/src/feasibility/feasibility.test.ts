import { describe, expect, it } from "vitest";
import { parseCommand } from "../components/shell/command";
import { rng, seedOf, WATERMARK } from "./conceptRender";
import { assumptionsOf, type Analysis } from "./FeasibilityWorkspace";

describe("fiction to feasibility", () => {
  it("opens from a command in English and Arabic", () => {
    expect(parseCommand("open feasibility")).toEqual({ kind: "feasibility" });
    expect(parseCommand("افتح الجدوى")).toEqual({ kind: "feasibility" });
  });
  it("renders deterministically and always carries the watermark text", () => {
    const a = rng(seedOf("concept")), b = rng(seedOf("concept"));
    expect([a(), a(), a()]).toEqual([b(), b(), b()]);
    expect(seedOf("x")).not.toBe(seedOf("y"));
    expect(WATERMARK).toMatch(/NOT A VALIDATED ENGINEERING MODEL/);
  });
  it("lists only parameter values as editable assumptions", () => {
    const a = {
      steps: [
        { n: 1, title: "", notes: [], values: [
          { name: "Pilot mass", value: 80, unit: "kg", evidence: "assumed", ref: null, note: "parameter pilot_kg" },
          { name: "Weight", value: 1177, unit: "N", evidence: "computed", ref: null, note: "" },
        ] },
      ],
    } as unknown as Analysis;
    expect(assumptionsOf(a)).toEqual([{ key: "pilot_kg", label: "Pilot mass", value: 80, unit: "kg", evidence: "assumed" }]);
  });
});
