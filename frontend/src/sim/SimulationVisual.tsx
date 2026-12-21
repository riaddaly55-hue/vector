import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import {
  bounds, deformedElement, eng, fitter, niceScale, norm, ramp,
  type NodeDisp, type Pt, type StructElement, type StructNode,
} from "./visual";

type Raw = Record<string, unknown>;
const obj = (v: unknown): Raw => (v && typeof v === "object" && !Array.isArray(v) ? (v as Raw) : {});
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

const W = 560;
const H = 220;

/** The legend: the sequential ramp with its real end values. */
function Legend({ lo, hi, unit, label }: { lo: number; hi: number; unit: string; label: string }) {
  const stops = [0, 0.25, 0.5, 0.75, 1];
  return (
    <div className="vx-sim-legend" data-testid="sim-legend">
      <span>{label}</span>
      <span className="vx-sim-ramp" style={{ background: `linear-gradient(90deg, ${stops.map((s) => ramp(s)).join(", ")})` }} aria-hidden />
      <span>{eng(lo)} – {eng(hi)} {unit}</span>
    </div>
  );
}

/** One closed-form comparison as the solver reported it, beside the drawing. */
function Analytic({ a }: { a: Raw }) {
  const { t } = useI18n();
  const passed = a.outcome === "passed";
  const computed = num(a.max_abs_deflection_computed);
  const expected = num(a.max_abs_deflection_analytic);
  const rel = num(a.relative_difference);
  return (
    <li data-testid="sim-analytic" data-outcome={String(a.outcome)}>
      <span className="vx-tag">{passed ? t("sim.check_passed") : t("sim.check_failed")}</span> {String(a.case ?? "")}
      {typeof a.formula === "string" && <> · <code>{a.formula}</code></>}
      {computed !== null && expected !== null && <> · {t("sim.solver")} {eng(computed)} · {t("sim.closed_form")} {eng(expected)}</>}
      {num(a.max_abs_difference) !== null && <> · {t("sim.max_diff")} {eng(num(a.max_abs_difference)!)}</>}
      {rel !== null && <> · {t("sim.relative")} {eng(rel)}</>}
      {num(a.tolerance) !== null && <> · {t("sim.tolerance")} {eng(num(a.tolerance)!)}</>}
    </li>
  );
}

function Structural({ spec, result }: { spec: Raw; result: Raw }) {
  const { t } = useI18n();
  const nodes = arr(spec.nodes).map((n) => obj(n) as unknown as StructNode);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const elems = arr(spec.elements).map((e) => obj(e) as unknown as StructElement);
  const disp = obj(result.displacements) as Record<string, NodeDisp>;
  const members = obj(result.members);
  const units = obj(result.units);
  const zero: NodeDisp = { ux: 0, uy: 0, rz: 0 };
  const maxDisp = Math.max(0, ...Object.values(disp).map((d) => Math.hypot(d.ux, d.uy)));
  const span = (() => {
    const b = bounds(nodes.map((n) => [n.x, n.y] as Pt));
    return Math.max(b.maxX - b.minX, b.maxY - b.minY);
  })();
  const scale = niceScale(maxDisp, span);
  const original = elems.map((e) => [byId.get(e.start), byId.get(e.end)] as const);
  const deformed = elems.map((e) => {
    const a = byId.get(e.start);
    const b = byId.get(e.end);
    return a && b ? deformedElement(a, b, disp[e.start] ?? zero, disp[e.end] ?? zero, e.type, scale) : [];
  });
  const all: Pt[] = [...nodes.map((n) => [n.x, n.y] as Pt), ...deformed.flat()];
  const map = fitter(bounds(all), W, H, 28);
  const stresses = elems.map((e) => num(obj(members[e.id]).max_stress));
  const known = stresses.filter((s): s is number => s !== null);
  const lo = known.length ? Math.min(...known) : 0;
  const hi = known.length ? Math.max(...known) : 0;
  const mpa = units.stress === "Pa";
  const show = (v: number) => (mpa ? v / 1e6 : v);
  const supports = new Set(arr(spec.supports).map((s) => String(obj(s).node)));
  const loads = arr(spec.point_loads).map((p) => obj(p)).filter((p) => byId.has(String(p.node)));
  const max = obj(obj(result.max).displacement);
  return (
    <>
      <svg className="vx-sim-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("sim.struct_aria")} data-testid="sim-structural" data-scale={scale}>
        {original.map(([a, b], i) =>
          a && b ? (() => {
            const [x1, y1] = map([a.x, a.y]);
            const [x2, y2] = map([b.x, b.y]);
            return <line key={`o${i}`} x1={x1} y1={y1} x2={x2} y2={y2} className="vx-sim-undeformed" />;
          })() : null,
        )}
        {deformed.map((pts, i) => {
          const e = elems[i]!;
          const st = stresses[i] ?? null;
          const m = obj(members[e.id]);
          return (
            <polyline
              key={e.id}
              data-testid="sim-member"
              data-element={e.id}
              points={pts.map((p) => map(p).join(",")).join(" ")}
              stroke={st === null ? "var(--vx-text-faint)" : ramp(norm(st, lo, hi))}
              className="vx-sim-member"
            >
              <title>
                {`${e.id}: ${st === null ? t("sim.no_stress") : `${t("sim.max_stress")} ${eng(show(st))} ${mpa ? "MPa" : String(units.stress ?? "")}`}`}
                {num(m.safety_factor) !== null ? ` · ${t("sim.safety_factor")} ${eng(num(m.safety_factor)!)}` : ""}
                {num(m.max_abs_moment) !== null ? ` · |M|max ${eng(num(m.max_abs_moment)!)} ${String(units.moment ?? "")}` : ""}
              </title>
            </polyline>
          );
        })}
        {nodes.map((n) => {
          const d = disp[n.id] ?? zero;
          const [x, y] = map([n.x + scale * d.ux, n.y + scale * d.uy]);
          return (
            <circle key={n.id} cx={x} cy={y} r={supports.has(n.id) ? 5 : 3.5} className={supports.has(n.id) ? "vx-sim-support" : "vx-sim-node"}>
              <title>{`${n.id}: ux ${eng(d.ux)} m · uy ${eng(d.uy)} m${d.rz !== undefined ? ` · rz ${eng(d.rz)} rad` : ""}`}</title>
            </circle>
          );
        })}
        {loads.map((p, i) => {
          const n = byId.get(String(p.node))!;
          const d = disp[n.id] ?? zero;
          const [x, y] = map([n.x + scale * d.ux, n.y + scale * d.uy]);
          const fy = num(p.fy) ?? 0;
          const dir = fy < 0 ? -1 : 1;
          return (
            <g key={`p${i}`} className="vx-sim-load">
              <line x1={x} y1={y + dir * 30} x2={x} y2={y + dir * 6} />
              <path d={`M${x - 4},${y + dir * 11} L${x},${y + dir * 5} L${x + 4},${y + dir * 11}`} />
              <text x={x > W - 80 ? x - 6 : x + 6} y={y + dir * 24} textAnchor={x > W - 80 ? "end" : "start"}>{`${eng(Math.abs(fy))} N`}</text>
            </g>
          );
        })}
      </svg>
      <p className="vx-sim-caption" data-testid="sim-caption">
        {t("sim.deformed")} ×{eng(scale)} ({t("sim.scaled")}). {t("sim.shape_note")}
        {num(max.value) !== null && <> {t("sim.max_disp")} {eng(num(max.value)!)} m ({eng(num(max.value)! * 1000)} mm) {t("sim.at")} {String(max.node)}.</>}
      </p>
      {known.length > 0 ? (
        <Legend lo={show(lo)} hi={show(hi)} unit={mpa ? "MPa" : String(units.stress ?? "")} label={t("sim.stress_legend")} />
      ) : (
        <p className="vx-sim-caption">{t("sim.no_stress")}</p>
      )}
    </>
  );
}

function Thermal({ result }: { result: Raw }) {
  const { t } = useI18n();
  const grid = obj(result.grid);
  const xs = arr(grid.x).map(Number);
  const ys = arr(grid.y).map(Number);
  const units = obj(result.units);
  const unit = String(units.temperature ?? "K");
  const summary = obj(result.summary);
  const field = arr(result.temperature);
  const two = result.dimension === 2 && Array.isArray(field[0]);
  const values: number[] = two ? (field as unknown[][]).flat().map(Number) : field.map(Number);
  const lo = num(summary.min) ?? Math.min(...values);
  const hi = num(summary.max) ?? Math.max(...values);
  if (two) {
    const rows = field as number[][];
    const nx = xs.length;
    const ny = ys.length;
    const map = fitter({ minX: xs[0]!, maxX: xs[nx - 1]!, minY: ys[0]!, maxY: ys[ny - 1]! }, W, H, 16);
    const dx = nx > 1 ? (xs[1]! - xs[0]!) : 1;
    const dy = ny > 1 ? (ys[1]! - ys[0]!) : 1;
    const hot = obj(summary.max_at);
    return (
      <>
        <svg className="vx-sim-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("sim.thermal_aria")} data-testid="sim-thermal" data-cells={nx * ny}>
          {rows.map((row, j) =>
            row.map((v, i) => {
              const [x0, y0] = map([xs[i]! - dx / 2, ys[j]! + dy / 2]);
              const [x1, y1] = map([xs[i]! + dx / 2, ys[j]! - dy / 2]);
              return (
                <rect key={`${i}-${j}`} x={x0} y={y0} width={Math.max(0, x1 - x0) + 0.4} height={Math.max(0, y1 - y0) + 0.4} fill={ramp(norm(v, lo, hi))}>
                  <title>{`x ${eng(xs[i]!)} m · y ${eng(ys[j]!)} m · T ${eng(v)} ${unit}`}</title>
                </rect>
              );
            }),
          )}
          {num(hot.x) !== null && num(hot.y) !== null && (() => {
            const [x, y] = map([num(hot.x)!, num(hot.y)!]);
            return <circle cx={x} cy={y} r={5} className="vx-sim-hot"><title>{`${t("sim.max_t")} ${eng(hi)} ${unit}`}</title></circle>;
          })()}
        </svg>
        <p className="vx-sim-caption" data-testid="sim-caption">{t("sim.thermal_note")} ({nx} × {ny})</p>
        <Legend lo={lo} hi={hi} unit={unit} label={t("sim.temp_legend")} />
      </>
    );
  }
  // 1D: the temperature profile T(x)
  const pts: Pt[] = xs.map((x, i) => [x, values[i] ?? NaN]);
  const map = (([x, y]: Pt): Pt => [36 + (norm(x, xs[0]!, xs[xs.length - 1]!) * (W - 60)), H - 28 - norm(y, lo, hi) * (H - 56)]);
  return (
    <>
      <svg className="vx-sim-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("sim.thermal_aria")} data-testid="sim-thermal" data-cells={pts.length}>
        <line x1={36} y1={H - 28} x2={W - 24} y2={H - 28} className="vx-sim-axis" />
        <line x1={36} y1={28} x2={36} y2={H - 28} className="vx-sim-axis" />
        <text x={4} y={32} className="vx-sim-tick">{eng(hi)}</text>
        <text x={4} y={H - 30} className="vx-sim-tick">{eng(lo)}</text>
        <text x={W - 60} y={H - 10} className="vx-sim-tick">x (m)</text>
        <polyline points={pts.map((p) => map(p).join(",")).join(" ")} className="vx-sim-line" />
        {pts.map((p, i) => {
          const [x, y] = map(p);
          return (
            <circle key={i} cx={x} cy={y} r={4} fill={ramp(norm(p[1], lo, hi))} className="vx-sim-dot">
              <title>{`x ${eng(p[0])} m · T ${eng(p[1])} ${unit}`}</title>
            </circle>
          );
        })}
      </svg>
      <p className="vx-sim-caption" data-testid="sim-caption">{t("sim.thermal_note")} ({pts.length})</p>
      <Legend lo={lo} hi={hi} unit={unit} label={t("sim.temp_legend")} />
    </>
  );
}

interface Loaded {
  domain: string;
  spec: Raw;
  result: Raw;
  verification: string | null;
}

async function load(simulationId: string): Promise<Loaded> {
  const id = encodeURIComponent(simulationId);
  const [overview, spec, res] = await Promise.all([
    api.get<Raw>(`/simulation-domains/${id}`),
    api.get<Raw>(`/simulation-domains/${id}/specification`),
    api.get<Raw>(`/simulation-domains/${id}/result`),
  ]);
  return {
    domain: String(overview.domain ?? ""),
    spec: obj(spec.specification),
    result: obj(res.result),
    verification: typeof overview.verification_status === "string" ? overview.verification_status : null,
  };
}

/**
 * A structural or thermal simulation drawn from its stored result: the deformed shape (scaled and
 * labelled) with element stress colours, or the temperature field, and the solver's closed-form
 * comparison beside it. Hover any element, node or cell for its values.
 */
export function SimulationVisual({ simulationId }: { simulationId: string }) {
  const { t } = useI18n();
  const [data, setData] = useState<Loaded | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setData(null);
    setProblem(null);
    load(simulationId).then(
      (d) => live && setData(d),
      (e: Error) => live && setProblem(e.message),
    );
    return () => {
      live = false;
    };
  }, [simulationId]);
  if (problem) return <p className="vx-chat-meta" data-testid="sim-problem">{t("sim.unavailable")} ({problem})</p>;
  if (!data) return <p className="vx-chat-meta">{t("sim.loading")}</p>;
  const analytic = data.result.analytic;
  const checks = (Array.isArray(analytic) ? analytic : analytic ? [analytic] : []).map(obj);
  return (
    <figure className="vx-sim" data-testid="sim-visual" data-domain={data.domain} data-simulation={simulationId}>
      {data.domain === "structural" ? <Structural spec={data.spec} result={data.result} /> : <Thermal result={data.result} />}
      <figcaption>
        <p className="vx-sim-caption">
          {t("sim.verification")}: {data.verification ?? "—"} · {t("sim.source_note")}
        </p>
        {checks.length > 0 ? (
          <ul className="vx-sim-checks">{checks.map((a, i) => <Analytic key={i} a={a} />)}</ul>
        ) : (
          <p className="vx-sim-caption" data-testid="sim-no-analytic">{t("sim.no_closed_form")}</p>
        )}
      </figcaption>
    </figure>
  );
}

export default SimulationVisual;
