/** Forms of the calculation labs: fields, what they send, and the values and charts shown. */
import type { Mark, Series } from "../flight/LineChart";
import type { MessageKey } from "../i18n/messages";
import type { Data } from "../sensors/spec";

export interface Field { key: string; init: string; options?: string[]; check?: boolean; list?: boolean; /** a list of any length, not a pair */ many?: boolean; rows?: number; /** any text over several lines, sent as it is */ text?: boolean; /** typed text of so many lines, no file */ short?: number; when?: string[] }
export const f = (key: string, init: string, more: Partial<Field> = {}): Field => ({ key, init, ...more });
export const at = (when: string[], ...fields: Field[]) => fields.map((x) => ({ ...x, when }));
export type Head = [path: string, unit: string, bad?: (v: number) => boolean];
export interface Plot { id: string; title: MessageKey; unit: string; x: string; series: Series[]; marks?: Mark[] }

/** What a form sends, or the field that does not fit. ``numeric``: choices that are numbers. */
export function fill(all: Field[], value: (f: Field) => string, numeric: ReadonlySet<string> = new Set()): { body: Data } | { wrong: Field } {
  const body: Data = {}, first = value(all[0]!);
  for (const x of all.filter((y) => !y.when || y.when.includes(first))) {
    const raw = value(x).trim();
    if (x.check) { body[x.key] = raw === "1"; continue; }
    if (raw === "") continue;
    if (x.text) { body[x.key] = value(x); continue; }
    if (x.rows || x.list) {
      const rows = raw.split("\n").filter((l) => l.trim()).map((l) => l.trim().split(/[\s,;]+/).map(Number));
      if (rows.some((r) => (!x.many && r.length !== (x.rows ?? 2)) || r.some((n) => !Number.isFinite(n)))) return { wrong: x };
      body[x.key] = x.rows ? rows : rows[0];
    } else if (x.options && !numeric.has(x.key)) body[x.key] = raw;
    else { const n = Number(raw); if (!Number.isFinite(n)) return { wrong: x }; body[x.key] = n; }
  }
  return { body };
}
