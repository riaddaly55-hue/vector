import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { readAsk, STUDIO_EVENT, type StudioAsk } from "../components/chat/studioEvent";
import { I18nProvider } from "../i18n/I18n";
import { machineAr, machineEn } from "../i18n/machineMessages";
import { StudioRun, type Run } from "./StudioRun";

vi.mock("../forge/AssemblyView", () => ({ load: () => Promise.reject(new Error("no file")), download: () => Promise.resolve() }));

const check = (key: string, ok = true) => ({ key, what: key, ok, value: 1, limit: 2, unit: "%", how: "" });
const run = (over: Partial<Run> = {}) => ({
  kind: "studio", job: "fj_0123456789abcdef", ok: true, mass_kg: 10, seconds: 100, added: [], need: { payload_kg: 0.5 }, drive: { ratio: 50, slower: 1.2, seconds: 10 },
  stages: ["design", "motion", "strength", "physics", "picture"].map((key) => ({ key, title: key, status: "done", text: `did ${key}`, calls: [] })),
  checks: ["model", "part_rpi4_1", "collisions", "yield", "hold", "share", "rpm", "peak", "follow"].map((k) => check(k)),
  bom: [{ item: "cap", qty: 1, what: "alu", kg: 0.0001, how: "solid" }], ...over,
}) as unknown as Run;
const show = (r: Run) => render(<I18nProvider><StudioRun run={r} checks /></I18nProvider>);

describe("the studio's whole run", () => {
  afterEach(() => { vi.restoreAllMocks(); });
  it("names every step and check in both languages", () => {
    for (const w of [machineEn, machineAr] as Record<string, string>[]) {
      for (const k of run().checks.map((c) => (c.key.startsWith("part_") ? "part" : c.key))) expect(w[`mc.c.${k}`], k).toBeTruthy();
      for (const s of run().stages) expect(w[`mc.s.${s.key}`], s.key).toBeTruthy();
    }
  });
  it("opens the studio with the motion, and the twin with the chosen gearbox, payload and pace", () => {
    const asked: StudioAsk[] = [];
    const hear = (e: Event) => asked.push((e as CustomEvent<StudioAsk>).detail);
    window.addEventListener(STUDIO_EVENT, hear);
    show(run());
    fireEvent.click(screen.getByTestId("mc-open-studio"));
    fireEvent.click(screen.getByTestId("mc-open-twin"));
    window.removeEventListener(STUDIO_EVENT, hear);
    expect(asked).toEqual([
      { job: "fj_0123456789abcdef", motion: "pick_and_place", slower: 1.2 },
      { job: "fj_0123456789abcdef", motion: "pick_and_place", slower: 1.2, ratio: 50, payload: 0.5 },
    ]);
  });
  it("says when a check has no result, instead of not met", () => {
    show(run({ checks: [{ ...check("collisions", false), value: null }, check("yield", false)] } as Partial<Run>));
    const rows = screen.getByTestId("mc-checks").textContent!;
    expect(rows).toContain("not checked");
    expect(rows).toContain("not met");
  });
  it("hands the shell every field that makes sense", () => {
    const ask = { job: "fj_0123456789abcdef", motion: "pick_and_place", ratio: 50, payload: 0.5, slower: 1.2 };
    expect(readAsk(ask)).toEqual(ask);
    expect(readAsk({ job: 3, ratio: 0, payload: -1, slower: NaN })).toEqual({ job: null });
    expect(readAsk(undefined).job).toBeNull();
  });
  it("shows the steps, and parts too light to weigh as such", () => {
    show(run());
    fireEvent.click(screen.getByTestId("mc-tab-steps"));
    expect(screen.getByTestId("mc-steps").textContent).toContain("did physics");
    fireEvent.click(screen.getByTestId("mc-tab-parts"));
    expect(screen.getByTestId("mc-parts").textContent).toContain("< 0.001");
  });
  it("says the units that are words in Arabic", () => {
    localStorage.setItem("vector.lang", "ar");
    show(run({ checks: [{ ...check("collisions"), unit: "of 25" }, { ...check("part_a_1"), unit: "overlaps" }] }));
    localStorage.removeItem("vector.lang");
    const text = screen.getByTestId("mc-checks").textContent;
    expect(text).toContain("من 25"); expect(text).toContain("تداخل"); expect(text).not.toMatch(/overlaps|of 25/);
  });
});
