/**
 * The HUD model of a forge structural optimization (opt.solve result.json): truss sizing, 2D topology
 * or FEA sizing. Nothing is re-computed here; the view draws the engine's own densities, areas and
 * stresses.
 */
import { b64 } from "./assemblyMath";

type Raw = Record<string, unknown>;
const obj = (v: unknown): Raw => (v && typeof v === "object" && !Array.isArray(v) ? (v as Raw) : {});
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const nums = (v: unknown): number[] => arr(v).map(Number).filter(Number.isFinite);

export interface OptReference {
  quantity: string;
  source: string;
  expected: number | null;
  computed: number | null;
  differencePct: number | null;
  tolerancePct: number | null;
}

export interface TrussView {
  nodes: [number, number][];
  members: [number, number][];
  areas: number[];
  /** signed member stress per load case (tension positive) */
  stresses: number[][];
  /** |σ| / allowable per load case, 1 = fully stressed */
  stressRatio: number[][];
  supports: number[];
  loads: { node: number; fx: number; fy: number }[][];
}

export interface DensityView {
  nelx: number;
  nely: number;
  /** row-major, row 0 = top edge, values 0..1 */
  rho: Float32Array;
}

export interface OptResultView {
  job: string;
  kind: "truss" | "topology" | "fea_sizing";
  title: string;
  verified: boolean;
  objective: { name: string; value: number | null };
  iterations: number | null;
  history: number[];
  volumeFraction: number | null;
  truss: TrussView | null;
  density: DensityView | null;
  runs: { value: number; quantity: number; verified: boolean }[];
  sizing: { variable: string; quantity: string; limit: number | null } | null;
  reference: OptReference | null;
  checks: { name: string; passed: boolean; detail: string }[];
  method: string;
  engines: string;
}

export function decodeDensity(d: Raw): DensityView | null {
  const nelx = num(d.nelx);
  const nely = num(d.nely);
  if (nelx === null || nely === null || typeof d.b64 !== "string" || d.dtype !== "float32") return null;
  const rho = new Float32Array(b64(d.b64));
  if (rho.length !== nelx * nely) throw new Error("density size mismatch");
  return { nelx, nely, rho };
}

export function optFromResult(job: string, res: Raw): OptResultView {
  const kind = res.kind === "topology" ? "topology" : res.kind === "fea_sizing" ? "fea_sizing" : "truss";
  const ref = obj(res.reference);
  const o = obj(res.objective);
  let truss: TrussView | null = null;
  if (kind === "truss") {
    truss = {
      nodes: arr(res.nodes).map((p) => nums(p).slice(0, 2) as [number, number]),
      members: arr(res.members).map((p) => nums(p).slice(0, 2) as [number, number]),
      areas: nums(res.areas),
      stresses: arr(res.stresses).map(nums),
      stressRatio: arr(res.stress_ratio).map(nums),
      supports: arr(res.supports).map((s) => Number(obj(s).node)).filter(Number.isFinite),
      loads: arr(res.load_cases).map((c) => arr(c).map((l) => ({ node: Number(obj(l).node), fx: Number(obj(l).fx) || 0, fy: Number(obj(l).fy) || 0 }))),
    };
  }
  const title =
    kind === "truss" ? String(res.benchmark ?? "custom truss") : kind === "topology" ? String(res.problem ?? "") : `${String(res.template ?? "")} ${String(res.variable ?? "")}`;
  return {
    job,
    kind,
    title,
    verified: res.verified === true,
    objective: { name: String(o.name ?? ""), value: num(o.value) },
    iterations: num(res.iterations),
    history: nums(res.history),
    volumeFraction: num(res.volume_fraction),
    truss,
    density: kind === "topology" ? decodeDensity(obj(res.density)) : null,
    runs:
      kind === "fea_sizing"
        ? arr(res.runs).map((r) => {
            const x = obj(r);
            return { value: Number(x[String(res.variable)]), quantity: Number(x[String(res.quantity)]), verified: x.verified === true };
          })
        : [],
    sizing: kind === "fea_sizing" ? { variable: String(res.variable ?? ""), quantity: String(res.quantity ?? ""), limit: num(res.limit) } : null,
    reference: res.reference
      ? {
          quantity: String(ref.quantity ?? ""),
          source: String(ref.source ?? ref.formula ?? ""),
          expected: num(ref.expected),
          computed: num(ref.computed),
          differencePct: num(ref.difference_pct),
          tolerancePct: num(ref.tolerance_pct),
        }
      : null,
    checks: arr(res.checks)
      .map(obj)
      .map((c) => ({ name: String(c.name), passed: c.status === "passed", detail: String(c.detail ?? "") })),
    method: String(res.method ?? ""),
    engines: Object.entries(obj(res.engines)).map(([k, v]) => `${k} ${String(v)}`).join(", "),
  };
}

/** Drawing geometry of a truss in a w×h box (y up in the model, down on screen), with a margin. */
export function trussLayout(t: TrussView, w: number, h: number, margin = 24) {
  const xs = t.nodes.map((p) => p[0]);
  const ys = t.nodes.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const s = Math.min((w - 2 * margin) / Math.max(x1 - x0, 1e-9), (h - 2 * margin) / Math.max(y1 - y0, 1e-9));
  const ox = (w - s * (x1 - x0)) / 2;
  const oy = (h - s * (y1 - y0)) / 2;
  const pt = (p: [number, number]): [number, number] => [ox + s * (p[0] - x0), h - (oy + s * (p[1] - y0))];
  const amax = Math.max(...t.areas, 1e-12);
  const members = t.members.map(([i, j], k) => {
    const ratio = Math.max(0, ...t.stressRatio.map((c) => c[k] ?? 0));
    const governing = t.stressRatio.reduce((best, c, ci) => ((c[k] ?? 0) > (t.stressRatio[best]?.[k] ?? -1) ? ci : best), 0);
    const sigma = t.stresses[governing]?.[k] ?? 0;
    return {
      a: pt(t.nodes[i]!),
      b: pt(t.nodes[j]!),
      // line width ∝ √area (a bar's visual thickness tracks its diameter)
      width: 1 + 9 * Math.sqrt((t.areas[k] ?? 0) / amax),
      ratio,
      compression: sigma < 0,
    };
  });
  return { members, nodes: t.nodes.map(pt) };
}

/** Points of a polyline for a history plot in a w×h box (log scale when the values span a decade). */
export function historyPath(values: number[], w: number, h: number): string {
  const v = values.filter((x) => Number.isFinite(x) && x > 0);
  if (v.length < 2) return "";
  const log = Math.max(...v) / Math.min(...v) > 10;
  const f = (x: number) => (log ? Math.log10(x) : x);
  const lo = Math.min(...v.map(f)), hi = Math.max(...v.map(f));
  const span = hi > lo ? hi - lo : 1;
  return v.map((x, i) => `${((i / (v.length - 1)) * w).toFixed(1)},${(h - ((f(x) - lo) / span) * h).toFixed(1)}`).join(" ");
}
