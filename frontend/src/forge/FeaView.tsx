import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import { JOB, download, jobOfExecution } from "./AssemblyView";
import { RAMP_CSS, autoScale, decodeFea, norms, type DecodedFea, type FeaDisplay } from "./feaMath";

type Raw = Record<string, unknown>;
const obj = (v: unknown): Raw => (v && typeof v === "object" && !Array.isArray(v) ? (v as Raw) : {});
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const fmt = (n: number | null, p = 4) => (n === null ? "—" : String(Number(n.toPrecision(p))));

export interface FeaReference {
  quantity: string;
  formula: string;
  expected: number | null;
  computed: number | null;
  differencePct: number | null;
  tolerancePct: number | null;
  /** set when the reference is a published benchmark value rather than a closed form */
  benchmark: boolean;
}

export interface FeaResultView {
  job: string;
  name: string;
  analysis: "static" | "modal";
  verified: boolean;
  material: string;
  nodes: number | null;
  maxDisplacementMm: number | null;
  peakAwayMpa: number | null;
  peakMpa: number | null;
  peakAtSupport: boolean;
  /** where the peak away from supports is (mm, model frame) */
  peakAwayAt: [number, number, number] | null;
  loadCase: string | null;
  /** each quantity on every mesh of the convergence study */
  convergenceValues: { quantity: string; values: number[] }[];
  convergenceNodes: number[];
  safetyFactor: number | null;
  frequencies: number[];
  reference: FeaReference | null;
  checks: { name: string; passed: boolean; detail: string }[];
  convergence: { quantity: string; changePct: number; tolerancePct: number }[];
  display: FeaDisplay | null;
  engines: string;
  evidence: string;
}

/** The viewer's model from a fea.solve result (result.json in the artifact store). */
export function feaFromResult(job: string, res: Raw): FeaResultView {
  const ref = obj(res.reference);
  const checks = (Array.isArray(res.checks) ? res.checks : []).map(obj);
  const rows = (Array.isArray(obj(res.convergence).rows) ? (obj(res.convergence).rows as unknown[]) : []).map(obj);
  return {
    job,
    name: String(res.name ?? ""),
    analysis: res.analysis === "modal" ? "modal" : "static",
    verified: res.verified === true,
    material: String(obj(res.material).name ?? "—"),
    nodes: num(obj(res.mesh).nodes),
    maxDisplacementMm: num(res.max_displacement_mm),
    peakAwayMpa: num(res.max_von_mises_away_from_supports_mpa),
    peakMpa: num(res.max_von_mises_mpa),
    peakAtSupport: res.max_von_mises_at_support === true,
    peakAwayAt: Array.isArray(res.max_von_mises_away_at_mm) && res.max_von_mises_away_at_mm.length === 3 ? (res.max_von_mises_away_at_mm as number[]).map(Number) as [number, number, number] : null,
    loadCase: typeof res.load_case === "string" ? res.load_case : null,
    convergenceValues: rows.map((r) => ({ quantity: String(r.quantity), values: Array.isArray(r.values) ? (r.values as unknown[]).map(Number) : [] })),
    convergenceNodes: Array.isArray(obj(res.convergence).nodes) ? (obj(res.convergence).nodes as unknown[]).map(Number) : [],
    safetyFactor: num(res.safety_factor_yield),
    frequencies: (Array.isArray(res.frequencies_hz) ? res.frequencies_hz : []).map(Number).filter(Number.isFinite),
    reference: res.reference
      ? {
          quantity: String(ref.quantity ?? ""),
          formula: String(ref.formula ?? ""),
          expected: num(ref.expected),
          computed: num(ref.computed),
          differencePct: num(ref.difference_pct),
          tolerancePct: num(ref.tolerance_pct),
          benchmark: typeof ref.basis === "string" && /nafems/i.test(ref.basis),
        }
      : null,
    checks: checks.map((c) => ({ name: String(c.name), passed: c.status === "passed", detail: String(c.detail ?? "") })),
    convergence: rows.map((r) => ({ quantity: String(r.quantity), changePct: num(r.change_pct) ?? NaN, tolerancePct: num(r.tolerance_pct) ?? NaN })),
    display: res.display && typeof res.display === "object" ? (res.display as FeaDisplay) : null,
    engines: Object.entries(obj(res.engines)).map(([k, v]) => `${k} ${String(v)}`).join(", "),
    evidence: String(res.evidence ?? ""),
  };
}

type Viewer = {
  setColours(v: Float32Array, lo: number, hi: number): void;
  setDeformation(f: Float32Array | null, s: number, osc?: boolean): void;
  colourByMagnitude(f: Float32Array): void;
  setMeshLines(on: boolean): void;
  setMarker(at: [number, number, number] | null): void;
  dispose(): void;
};

/** A stress-coloured, deformable 3D view of a forge FEA result, with its checks and reference. */
export function FeaView({ job, executionId, lying }: { job?: string; executionId?: string; lying?: boolean }) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const viewer = useRef<Viewer | null>(null);
  const [view, setView] = useState<FeaResultView | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [field, setField] = useState<"stress" | "displacement">("stress");
  const [factor, setFactor] = useState(1); // multiple of the automatic scale
  const [mode, setMode] = useState(0);
  const [meshLines, setMeshLines] = useState(false);
  const [marker, setMarker] = useState(true);

  useEffect(() => {
    let live = true;
    (async () => {
      const ref = job ? { job } : executionId ? await jobOfExecution(executionId) : null;
      if (!ref || !JOB.test(ref.job)) throw new Error("no_job");
      return feaFromResult(ref.job, await api.get<Raw>(`/forge/artifacts/${ref.job}/result.json`));
    })().then(
      (v) => live && setView(v),
      (e: Error) => live && setProblem(e.message),
    );
    return () => {
      live = false;
    };
  }, [job, executionId]);

  const decoded = useMemo<DecodedFea | null>(() => {
    if (!view?.display) return null;
    try {
      return decodeFea(view.display);
    } catch {
      return null;
    }
  }, [view]);
  const auto = useMemo(() => {
    if (!decoded) return 0;
    return view?.analysis === "modal" ? autoScale(decoded.positions, decoded.modes[mode] ?? null, 0.1) : autoScale(decoded.positions, decoded.displacement);
  }, [decoded, view, mode]);

  const state = useRef({ field, factor, mode, auto, meshLines, marker });
  state.current = { field, factor, mode, auto, meshLines, marker };

  const paint = () => {
    const v = viewer.current;
    if (!v || !decoded || !view) return;
    const s = state.current;
    if (view.analysis === "modal") {
      const m = decoded.modes[s.mode];
      if (!m) return;
      v.colourByMagnitude(m);
      v.setDeformation(m, s.auto * s.factor, true);
      v.setMeshLines(s.meshLines);
      return;
    }
    if (s.field === "stress" && decoded.vonMises) v.setColours(decoded.vonMises, 0, view.peakAwayMpa ?? view.peakMpa ?? 1);
    else if (decoded.displacement) v.setColours(norms(decoded.displacement), 0, view.maxDisplacementMm ?? 1);
    v.setDeformation(decoded.displacement, s.auto * s.factor);
    v.setMeshLines(s.meshLines);
    v.setMarker(s.marker && view.analysis === "static" ? view.peakAwayAt : null);
  };

  useEffect(() => {
    if (!decoded || !host.current) return;
    let live = true;
    import("./feaViewer")
      .then(({ FeaViewer }) => {
        if (live && host.current) {
          viewer.current = new FeaViewer(host.current, decoded, lying);
          paint();
        }
      })
      .catch(() => live && setProblem("webgl"));
    return () => {
      live = false;
      viewer.current?.dispose();
      viewer.current = null;
    };
  }, [decoded, lying]);

  useEffect(paint, [field, factor, mode, auto, meshLines, marker]);

  if (problem) return <p className="vx-chat-meta" data-testid="fea-view-problem">{t("forge.unavailable")} ({problem})</p>;
  if (!view) return <p className="vx-chat-meta">{t("forge.loading")}</p>;
  const scale = auto * factor;
  const hi = view.analysis === "modal" ? null : field === "stress" ? (view.peakAwayMpa ?? view.peakMpa) : view.maxDisplacementMm;
  const failed = view.checks.filter((c) => !c.passed);
  return (
    <figure className="vx-part vx-forge vx-fea" data-testid="fea-view" data-job={view.job} data-verified={view.verified ? "true" : "false"} data-analysis={view.analysis}>
      {decoded ? (
        <div className="vx-part-canvas" ref={host} aria-label={t("fea.canvas")} role="img" />
      ) : (
        <p className="vx-chat-meta" data-testid="fea-no-mesh">{t("fea.no_mesh")}</p>
      )}
      {decoded && (
        <div className="vx-fea-controls">
          {view.analysis === "static" ? (
            <div role="radiogroup" aria-label={t("fea.colour_by")} className="vx-fea-fields">
              {(["stress", "displacement"] as const).map((f) => (
                <button key={f} type="button" role="radio" aria-checked={field === f} className="vx-btn" data-testid={`fea-field-${f}`} onClick={() => setField(f)}>
                  {t(f === "stress" ? "fea.von_mises" : "fea.displacement")}
                </button>
              ))}
            </div>
          ) : (
            <div role="radiogroup" aria-label={t("fea.mode")} className="vx-fea-fields">
              {view.frequencies.slice(0, decoded.modes.length).map((f, i) => (
                <button key={i} type="button" role="radio" aria-checked={mode === i} className="vx-btn" data-testid={`fea-mode-${i + 1}`} onClick={() => setMode(i)}>
                  {t("fea.mode")} {i + 1}: {fmt(f, 4)} Hz
                </button>
              ))}
            </div>
          )}
          <label className="vx-forge-joint">
            <span data-testid="fea-scale">
              {t("fea.scale")} ×{fmt(scale, 3)}
              {view.analysis === "modal" && ` (${t("fea.mode_amplitude")})`}
              {` · ${t("fea.ghost")}`}
            </span>
            <input type="range" data-testid="fea-scale-slider" min={0} max={3} step={0.05} value={factor} onChange={(e) => setFactor(Number(e.target.value))} />
          </label>
          <label className="vx-chat-meta">
            <input type="checkbox" data-testid="fea-mesh-lines" checked={meshLines} onChange={(e) => setMeshLines(e.target.checked)} /> {t("fea.mesh_lines")}
          </label>
          {view.analysis === "static" && view.peakAwayAt && (
            <label className="vx-chat-meta">
              <input type="checkbox" data-testid="fea-marker" checked={marker} onChange={(e) => setMarker(e.target.checked)} /> {t("fea.peak_marker")} ({view.peakAwayAt.map((x) => x.toFixed(1)).join(", ")} mm)
            </label>
          )}
          <div className="vx-fea-legend" aria-hidden={hi === null}>
            <span>0</span>
            <span className="vx-fea-ramp" style={{ background: RAMP_CSS }} />
            <span data-testid="fea-legend-max">
              {view.analysis === "modal" ? t("fea.relative") : `${fmt(hi)} ${field === "stress" ? "MPa" : "mm"}`}
            </span>
            {hi !== null && <span className="vx-fea-ticks" data-testid="fea-ticks">{[0.25, 0.5, 0.75].map((x) => <span key={x}>{fmt(hi * x, 3)}</span>)}</span>}
          </div>
          {view.analysis === "static" && view.convergenceNodes.length > 2 && (
            <p className="vx-chat-meta" data-testid="fea-which-mesh">{t("fea.which_mesh")}</p>
          )}
          {view.analysis === "static" && field === "stress" && view.peakAtSupport && (
            <p className="vx-chat-meta" data-testid="fea-singular">{t("fea.singular")} ({fmt(view.peakAwayMpa ?? view.peakMpa)} MPa; {t("fea.at_support")} {fmt(view.peakMpa)} MPa)</p>
          )}
        </div>
      )}
      <figcaption className="vx-chat-meta">
        <strong data-testid="fea-verdict">{view.verified ? t("forge.verified") : t("forge.not_verified")}</strong>
        {` · ${view.name} · ${t(view.analysis === "modal" ? "fea.modal" : "fea.static")} · ${view.material} · ${fmt(view.nodes, 6)} ${t("fea.nodes")}`}
        {view.analysis === "static" &&
          ` · ${t("fea.max_disp")} ${fmt(view.maxDisplacementMm)} mm · ${t("fea.peak")} ${fmt(view.peakAwayMpa)} MPa` +
            (view.safetyFactor !== null ? ` · ${t("fea.sf")} ${fmt(view.safetyFactor, 3)}` : "")}
        {view.analysis === "modal" && ` · f = ${view.frequencies.slice(0, 6).map((f) => fmt(f, 4)).join(", ")} Hz`}
        {failed.length > 0 && ` · ${t("forge.failed")}: ${failed.map((c) => c.name).join(", ")}`}
        {view.engines && ` · ${view.engines}`}
      </figcaption>
      {view.loadCase && <p className="vx-chat-meta" data-testid="fea-load-case">{t("fea.load_case")}: {view.loadCase}</p>}
      {view.convergenceNodes.length > 2 && (
        <table className="vx-forge-parts" data-testid="fea-convergence">
          <thead>
            <tr>
              <th>{t("fea.convergence")}</th>
              {view.convergenceNodes.map((n) => <th key={n}>{fmt(n, 6)} {t("fea.nodes")}</th>)}
            </tr>
          </thead>
          <tbody>
            {view.convergenceValues.map((r) => (
              <tr key={r.quantity}><td>{r.quantity}</td>{r.values.map((v, i) => <td key={i}>{fmt(v, 4)}</td>)}</tr>
            ))}
          </tbody>
        </table>
      )}
      <table className="vx-forge-parts" data-testid="fea-checks">
        <thead>
          <tr>
            <th>{t("fea.check")}</th>
            <th>{t("fea.result")}</th>
          </tr>
        </thead>
        <tbody>
          {view.checks.map((c) => (
            <tr key={c.name}>
              <td>
                {c.passed ? "✓" : "✗"} {c.name}
              </td>
              <td>{c.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {view.reference && (
        <p className="vx-chat-meta" data-testid="fea-reference">
          {t(view.reference.benchmark ? "fea.reference_benchmark" : "fea.reference")}: {view.reference.quantity} — {fmt(view.reference.computed, 6)} vs {fmt(view.reference.expected, 6)} (
          {view.reference.differencePct !== null ? `${view.reference.differencePct >= 0 ? "+" : ""}${view.reference.differencePct.toFixed(2)} %` : "—"}, {t("fea.tolerance")}{" "}
          {fmt(view.reference.tolerancePct, 2)} %) · {view.reference.formula}
        </p>
      )}
      {!view.reference && <p className="vx-chat-meta">{view.evidence}</p>}
      <button type="button" className="vx-btn" data-testid="fea-download-deck" onClick={() => void download(view.job, "fea.inp").catch((e: Error) => setProblem(e.message))}>
        {t("forge.download")} fea.inp
      </button>
    </figure>
  );
}

export default FeaView;
