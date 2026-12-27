/** What the project board reads, and how it is laid out. */
import { api } from "../api/client";

export type Status = "open" | "doing" | "blocked" | "done" | "dropped";
export const COLUMNS = ["waiting", "ready", "doing", "blocked", "done"] as const;
export type Column = (typeof COLUMNS)[number];
export interface Link { kind: string; ref: string; title: string }
export interface Task { id: string; title: string; note: string; part: string; low: number | null; days: number; high: number | null; needs: string[]; milestone: string; status: Status; why: string; started: string; finished: string; spent: number | null; links: Link[] }
export interface Decision { id: string; at: string; by: string; what: string; why: string; instead: string; replaces: string; replaced: string; tasks: string[] }
export interface Slot { from: string; to: string; x: number; days: number; slack: number; chain: boolean; often: number }
export interface Stone { id: string; title: string; due: string; tasks: number; done: number; plan: string | null; likely: string | null; chance: number | null }
export interface Forecast { today: string; days: number; days_free: number; end_chance?: number | null; bound: number; end: string | null; p50: string | null; p80: string | null; p95: string | null; progress: number; pace: number | null; pace_of: number; ranges_given: number; runs: number; tasks: Record<string, Slot>; chain: string[]; milestones: Stone[]; ready: string[]; counts: Record<Status, number> }
export interface Plan { goal: string; start: string; people: number; week: number[]; free: string[]; tasks: Task[]; milestones: { id: string; title: string; due: string }[]; decisions: Decision[]; log: { at: string; by: string; text: string }[] }
export interface Brief { id: string; name: string; updated_at: string; tasks: number; done: number }
export interface Board { projects: Brief[]; id?: string; name?: string; project?: Plan; forecast?: Forecast; report?: string }
interface Answer { execution: { status: string; error: { message?: string } | null }; output: { data: Record<string, unknown>; text: string } | null }

async function call(tool: string, body: object): Promise<{ data: Record<string, unknown>; text: string }> {
  const a = await api.post<Answer>(`/project-board/${tool}`, body);
  if (!a.output) throw new Error(a.execution.error?.message ?? a.execution.status);
  return a.output;
}
export const board = (project: string, report = false) => call("board", { project, report }).then((r) => r.data as unknown as Board);
export const edit = (body: object) => call("edit", body).then((r) => ({ ...(r.data as { id: string; changed: string[] }), text: r.text }));
export const remove = (id: string) => api.delete(`/project-board/${id}`);

export const columnOf = (t: Task, ready: ReadonlySet<string>): Column | null => (t.status === "dropped" ? null : t.status === "open" ? (ready.has(t.id) ? "ready" : "waiting") : t.status);

/** Tasks for each column: what can start first is on top, what ended last too. */
export function columns(tasks: Task[], f: Forecast, find = ""): Record<Column, Task[]> {
  const ready = new Set(f.ready), words = find.toLowerCase().split(/\s+/).filter(Boolean), out: Record<Column, Task[]> = { waiting: [], ready: [], doing: [], blocked: [], done: [] };
  for (const t of tasks) {
    const c = columnOf(t, ready), held = `${t.id} ${t.title} ${t.part} ${t.note}`.toLowerCase();
    if (c && words.every((w) => held.includes(w))) out[c].push(t);
  }
  const x = (t: Task) => f.tasks[t.id]?.x ?? 0;
  for (const c of COLUMNS) if (c !== "done") out[c].sort((a, b) => x(a) - x(b));
  out.done.sort((a, b) => b.finished.localeCompare(a.finished));
  return out;
}

const DAY = 86_400_000;
export const dayNo = (iso: string) => Math.round(Date.parse(`${iso}T00:00:00Z`) / DAY);
export const isoOf = (n: number) => new Date(n * DAY).toISOString().slice(0, 10);
export interface Bar { task: Task; from: number; to: number; chain: boolean; often: number; real: boolean }
/** Bars in calendar days: finished work as it was, the rest as forecast; parts stay together. */
export function bars(tasks: Task[], f: Forecast): { rows: ({ part: string } | Bar)[]; from: number; to: number } {
  const parts = new Map<string, Bar[]>();
  for (const t of tasks) {
    const s = f.tasks[t.id];
    const a = t.status === "done" ? t.started : t.status === "doing" ? t.started : s?.from, b = t.status === "done" ? t.finished : s?.to;
    if (!a || !b) continue;
    const list = parts.get(t.part) ?? [];
    list.push({ task: t, from: dayNo(a), to: dayNo(b) + 1, chain: s?.chain ?? false, often: s?.often ?? 0, real: t.status === "done" });
    parts.set(t.part, list);
  }
  const all = [...parts.values()].flat(), groups = [...parts].map(([part, l]) => ({ part, l: l.sort((p, q) => p.from - q.from || p.to - q.to) })).sort((p, q) => p.l[0]!.from - q.l[0]!.from);
  const ends = f.milestones.flatMap((m) => (m.due ? [dayNo(m.due) + 1] : []));
  return { rows: groups.flatMap((g) => [{ part: g.part }, ...g.l]), from: Math.min(dayNo(f.today), ...all.map((x) => x.from)), to: Math.max(dayNo(f.today) + 7, ...all.map((x) => x.to), ...(f.p95 ? [dayNo(f.p95) + 1] : []), ...ends) + 1 };
}
/** Days of the marks on the axis: weeks, months or quarters, whatever leaves room to read. */
export function marks(from: number, to: number, width: number): number[] {
  const room = (to - from) / Math.max(1, width / 74), out: number[] = [];
  if (room <= 7) { for (let d = from + ((4 - (from % 7) + 7) % 7); d < to; d += 7) out.push(d); return out; } // day 4 was a Monday
  const step = room <= 28 ? 1 : room <= 88 ? 3 : room <= 180 ? 6 : 12, at = new Date(from * DAY);
  for (let m = at.getUTCMonth() + 1, y = at.getUTCFullYear(); ; m++) {
    const d = Date.UTC(y, m, 1) / DAY;
    if (d >= to) return out;
    if (new Date(d * DAY).getUTCMonth() % step === 0) out.push(d);
  }
}
