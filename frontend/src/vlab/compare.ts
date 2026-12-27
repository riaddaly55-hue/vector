/** Test data beside a calculation (Directive #4, capability 17): published measurements as examples, and what is sent. */
import { results, target, type Any, type Setup } from "./setup";

export interface Trial { model: string; tool: string; args: string; csv: string; /** heading to name; "" is found by its heading, "-" is left out */ names: Record<string, string>; fit: string[]; sd: string; limit: string; source: string }
const base: Trial = { model: "", tool: "", args: "", csv: "", names: {}, fit: [], sd: "", limit: "", source: "" };
const table = (head: string, x: number[], y: number[]) => [head, ...x.map((v, i) => `${v},${y[i]}`)].join("\n");

export const TRIALS: Record<string, Trial> = {
  boiling: { ...base, model: "L = 40660 [J/mol]\nR = 8.314462618 [J/(mol*K)]\np = 29.92 [inHg]\nboils = 1/(1/373.124 - R*log(p/29.921)/L) - 273.15 [°C]", source: "J. D. Forbes, 1857",
    csv: table("p (inHg),boils (°F)", [20.79, 20.79, 22.4, 22.67, 23.15, 23.35, 23.89, 23.99, 24.02, 24.01, 25.14, 26.57, 28.49, 27.76, 29.04, 29.88, 30.06], [194.5, 194.3, 197.9, 198.4, 199.4, 199.9, 200.9, 201.1, 201.4, 201.3, 203.6, 204.6, 209.5, 208.6, 210.7, 211.9, 212.2]) },
  enzyme: { ...base, model: "V = 100 [1/min²]\nK = 0.5 [ppm]\nc = 1 [ppm]\nrate = V*c/(K + c) [1/min²]", fit: ["V", "K"], source: "M. A. Treloar, 1974",
    csv: table("c (ppm),rate (1/min²)", [0.02, 0.02, 0.06, 0.06, 0.11, 0.11, 0.22, 0.22, 0.56, 0.56, 1.1, 1.1], [76, 47, 97, 107, 123, 139, 159, 152, 191, 201, 207, 200]) },
  fading: { ...base, model: "P = 1 [mg/l]\nQ = 0.1 [mg/l]\na = 1 [1/h]\nb = 0.1 [1/h]\ndp/dt = -a*p\ndq/dt = -b*q\np(0) = P\nq(0) = Q\nlevel = p + q [mg/l]", fit: ["P", "Q", "a", "b"], names: { "time (h)": "t" }, source: "K. C. Kwan, 1976",
    csv: table("time (h),level (mg/l)", [0.25, 0.5, 0.75, 1, 1.25, 2, 3, 4, 5, 6, 8], [1.5, 0.94, 0.78, 0.48, 0.37, 0.19, 0.12, 0.11, 0.08, 0.07, 0.05]) },
};

/** Headings of a table as text. */
export function headings(csv: string): string[] {
  const line = csv.split(/\r?\n/).find((x) => x.trim() && !x.trim().startsWith("#")) ?? "", sign = ["\t", ";", ","].find((c) => line.includes(c));
  return sign ? line.split(sign).map((x) => x.replace(/^\s*"|"\s*$/g, "").trim()).filter(Boolean) : [];
}
/** What a column can be: values of the calculation, the time and its results. */
export function choices(t: Trial, values: string[], last: string[]): string[] {
  return [...values, ...(/\bd\w+\s*\/\s*dt\s*=/.test(t.model) && !t.tool ? ["t"] : []), ...(t.tool ? last : results(t.model).filter((k) => !/\.(most|least)$/.test(k)))];
}
export function trial(t: Trial): Any {
  const { end: _end, ...of } = target({ model: t.model, tool: t.tool, args: t.args, end: "1" } as Setup), n = (v: string) => { const x = Number(v); if (!(x > 0)) throw new Error(v); return x; };
  const heads = headings(t.csv), columns = heads.filter((h) => t.names[h]).map((h) => ({ column: h, name: t.names[h] }));
  return { ...of, csv: t.csv, ...(columns.length ? { columns } : {}), ...(t.fit.length ? { fit: t.fit.map((name) => ({ name })) } : {}), ...(t.sd.trim() ? { sd: n(t.sd) } : {}), ...(t.limit.trim() ? { limit_pct: n(t.limit) } : {}) };
}
