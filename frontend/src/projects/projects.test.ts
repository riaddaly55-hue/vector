import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { parseCommand } from "../components/shell/command";
import { projectAr, projectEn } from "../i18n/projectMessages";
import { bars, columns, COLUMNS, dayNo, isoOf, marks, type Forecast, type Task } from "./plan";

const task = (id: string, more: Partial<Task> = {}): Task => ({ id, title: id, note: "", part: "", low: null, days: 1, high: null, needs: [], milestone: "", status: "open", why: "", started: "", finished: "", spent: null, links: [], ...more });
const slot = (x: number, from: string, to: string) => ({ from, to, x, days: 1, slack: 0, chain: false, often: 0 });
const f = { today: "2026-06-01", p95: "2026-06-20", end: "2026-06-10", milestones: [], ready: ["T2"], tasks: { T1: slot(5, "2026-06-08", "2026-06-09"), T2: slot(0, "2026-06-01", "2026-06-02"), T3: slot(2, "2026-06-03", "2026-06-03") } } as unknown as Forecast;

describe("project board", () => {
  it("has every word it uses in both languages", () => {
    const src = readFileSync("src/projects/ProjectsWorkspace.tsx", "utf8"), words = projectEn as Record<string, string>;
    const used = [...src.matchAll(/\bw\("([\w.]+)"\)/g)].map((m) => m[1]!);
    expect(used.length).toBeGreaterThan(40);
    for (const k of [...used, ...COLUMNS.map((c) => `c.${c}`), ...["open", "doing", "done", "blocked", "dropped"].map((s) => `to.${s}`)]) expect(words[`pj.${k}`], k).toBeTruthy();
    for (const [k, v] of Object.entries(projectAr)) expect(v, k).toMatch(/[\u0600-\u06ff]/);
  });
  it("sorts tasks into columns by what can start", () => {
    const c = columns([task("T1"), task("T3"), task("T2"), task("T4", { status: "done", finished: "2026-05-01" }), task("T5", { status: "dropped" })], f);
    expect(c.waiting.map((t) => t.id)).toEqual(["T3", "T1"]);
    expect([c.ready.length, c.done.length, c.doing.length]).toEqual([1, 1, 0]);
    expect(columns([task("T1", { title: "Paint frame" }), task("T3")], f, "frame").waiting).toHaveLength(1);
  });
  it("draws finished work where it was and the rest where it is forecast", () => {
    const g = bars([task("T1", { part: "B" }), task("T9", { part: "A", status: "done", started: "2026-05-04", finished: "2026-05-04" })], f);
    expect(g.rows.map((r) => ("task" in r ? r.task.id : r.part))).toEqual(["A", "T9", "B", "T1"]);
    expect(isoOf(g.from)).toBe("2026-05-04");
    expect(g.to).toBeGreaterThan(dayNo("2026-06-20"));
  });
  it("puts marks on Mondays, or on first days of months when there is less room", () => {
    const from = dayNo("2026-06-03");
    expect(marks(from, from + 30, 700).map(isoOf)[0]).toBe("2026-06-08");
    expect(marks(from, from + 200, 700).map(isoOf).slice(0, 2)).toEqual(["2026-07-01", "2026-08-01"]);
    expect(marks(from, from + 4000, 700).length).toBeLessThan(13);
  });
  it("opens by name", () => {
    expect(parseCommand("open project board")).toEqual({ kind: "projects" });
    expect(parseCommand("افتح المشاريع")).toEqual({ kind: "projects" });
    expect(parseCommand("open planner")).toMatchObject({ kind: "open", screen: "planner" });
  });
});
