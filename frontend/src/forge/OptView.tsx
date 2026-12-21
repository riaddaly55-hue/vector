import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import { JOB, jobOfExecution } from "./AssemblyView";
import { RAMP_CSS, ramp } from "./feaMath";
import { historyPath, optFromResult, trussLayout, type DensityView, type OptResultView, type TrussView } from "./optMath";

type Raw = Record<string, unknown>;
const fmt = (n: number | null, p = 4) => (n === null || !Number.isFinite(n) ? "—" : String(Number(n.toPrecision(p))));
const css = (t: number) => `rgb(${ramp(t).map((c) => Math.round(c * 255)).join(",")})`;

/** Material density of a 2D topology result: one pixel per element, dark = void, gold = solid. */
function DensityCanvas({ d, label }: { d: DensityView; label: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current;
    const ctx = c?.getContext?.("2d");
    if (!c || !ctx) return;
    const img = ctx.createImageData(d.nelx, d.nely);
    for (let i = 0; i < d.rho.length; i++) {
      const [r, g, b] = ramp(d.rho[i]!);
      img.data.set([r * 255, g * 255, b * 255, 255], i * 4);
    }
    ctx.putImageData(img, 0, 0);
  }, [d]);
  return <canvas ref={ref} width={d.nelx} height={d.nely} className="vx-opt-density" data-testid="opt-density" role="img" aria-label={label} />;
}

/** An optimal truss: bar width ∝ √area, colour = governing stress ratio, compression dashed. */
function TrussDrawing({ t, label }: { t: TrussView; label: string }) {
  const w = 480, h = 260;
  const g = useMemo(() => trussLayout(t, w, h), [t]);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="vx-opt-truss" data-testid="opt-truss" role="img" aria-label={label}>
      {g.members.map((m, k) => (
        <line
          key={k}
          x1={m.a[0]}
          y1={m.a[1]}
          x2={m.b[0]}
          y2={m.b[1]}
          stroke={css(0.25 + 0.75 * Math.min(1, m.ratio))}
          strokeWidth={m.width}
          strokeLinecap="round"
          strokeDasharray={m.compression ? "8 5" : undefined}
          data-testid="opt-member"
        >
          <title>{`#${k + 1}: A = ${fmt(t.areas[k] ?? null)}, |σ|/σ_allow = ${fmt(m.ratio, 3)}${m.compression ? " (compression)" : " (tension)"}`}</title>
        </line>
      ))}
      {g.nodes.map((p, i) => (
        <g key={i}>
          <circle cx={p[0]} cy={p[1]} r={4} className="vx-opt-node" />
          {t.supports.includes(i) && <path d={`M${p[0]},${p[1] + 4} l-7,10 h14 z`} className="vx-opt-support" />}
        </g>
      ))}
    </svg>
  );
}

/** A forge structural optimization: the optimal design, its history, checks and reference. */
export function OptView({ job, executionId }: { job?: string; executionId?: string }) {
  const { t } = useI18n();
  const [view, setView] = useState<OptResultView | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    (async () => {
      const ref = job ? { job } : executionId ? await jobOfExecution(executionId) : null;
      if (!ref || !JOB.test(ref.job)) throw new Error("no_job");
      return optFromResult(ref.job, await api.get<Raw>(`/forge/artifacts/${ref.job}/result.json`));
    })().then(
      (v) => live && setView(v),
      (e: Error) => live && setProblem(e.message),
    );
    return () => {
      live = false;
    };
  }, [job, executionId]);

  if (problem) return <p className="vx-chat-meta" data-testid="opt-view-problem">{t("forge.unavailable")} ({problem})</p>;
  if (!view) return <p className="vx-chat-meta">{t("forge.loading")}</p>;
  const failed = view.checks.filter((c) => !c.passed);
  const path = historyPath(view.history, 300, 60);
  return (
    <figure className="vx-part vx-forge vx-opt" data-testid="opt-view" data-job={view.job} data-kind={view.kind} data-verified={view.verified ? "true" : "false"}>
      {view.density && <DensityCanvas d={view.density} label={t("opt.density")} />}
      {view.truss && <TrussDrawing t={view.truss} label={t("opt.truss")} />}
      {(view.density || view.truss) && (
        <div className="vx-fea-legend">
          <span>{view.density ? t("opt.void") : "0"}</span>
          <span className="vx-fea-ramp" style={{ background: RAMP_CSS }} />
          <span>{view.density ? t("opt.solid") : t("opt.fully_stressed")}</span>
        </div>
      )}
      {view.truss && <p className="vx-chat-meta">{t("opt.truss_key")}</p>}
      {view.kind === "fea_sizing" && (
        <table className="vx-forge-parts" data-testid="opt-runs">
          <thead>
            <tr>
              <th>#</th>
              <th>{view.sizing?.variable} (mm)</th>
              <th>{view.sizing?.quantity}</th>
              <th>{t("opt.fea_checks")}</th>
            </tr>
          </thead>
          <tbody>
            {view.runs.map((r, i) => (
              <tr key={i}>
                <td>{i + 1}</td>
                <td>{fmt(r.value, 5)}</td>
                <td>
                  {fmt(r.quantity, 5)} {view.sizing?.limit !== null && r.quantity <= (view.sizing?.limit ?? 0) * 1.005 ? "≤" : ">"} {fmt(view.sizing?.limit ?? null)}
                </td>
                <td>{r.verified ? "✓" : "✗"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {path && (
        <div className="vx-opt-history">
          <span className="vx-chat-meta">{t("opt.history")}</span>
          <svg viewBox="-2 -2 304 64" data-testid="opt-history" role="img" aria-label={t("opt.history")}>
            <polyline points={path} fill="none" stroke="currentColor" strokeWidth={2} />
          </svg>
        </div>
      )}
      <figcaption className="vx-chat-meta">
        <strong data-testid="opt-verdict">{view.verified ? t("forge.verified") : t("forge.not_verified")}</strong>
        {` · ${t(`opt.kind_${view.kind}`)} · ${view.title} · `}
        <span data-testid="opt-objective">
          {view.objective.name} {fmt(view.objective.value, 6)}
        </span>
        {view.volumeFraction !== null && ` · ${t("opt.volume")} ${fmt(view.volumeFraction, 3)}`}
        {view.iterations !== null && ` · ${view.iterations} ${t("opt.iterations")}`}
        {failed.length > 0 && ` · ${t("forge.failed")}: ${failed.map((c) => c.name).join(", ")}`}
        {view.engines && ` · ${view.engines}`}
      </figcaption>
      {view.truss && (
        <table className="vx-forge-parts" data-testid="opt-areas">
          <thead>
            <tr>
              <th>{t("opt.member")}</th>
              <th>{t("opt.area")}</th>
              <th>|σ|/σ_allow</th>
            </tr>
          </thead>
          <tbody>
            {view.truss.areas.map((a, k) => (
              <tr key={k}>
                <td>
                  {k + 1} ({view.truss!.members[k]?.join("–")})
                </td>
                <td>{fmt(a, 5)}</td>
                <td>{fmt(Math.max(0, ...view.truss!.stressRatio.map((c) => c[k] ?? 0)), 3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <table className="vx-forge-parts" data-testid="opt-checks">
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
      {view.reference ? (
        <p className="vx-chat-meta" data-testid="opt-reference">
          {t("opt.reference")}: {view.reference.quantity} — {fmt(view.reference.computed, 6)} vs {fmt(view.reference.expected, 6)} (
          {view.reference.differencePct !== null ? `${view.reference.differencePct >= 0 ? "+" : ""}${view.reference.differencePct.toFixed(2)} %` : "—"}, {t("fea.tolerance")}{" "}
          {fmt(view.reference.tolerancePct, 2)} %) · {view.reference.source}
        </p>
      ) : (
        <p className="vx-chat-meta">{t("opt.no_reference")}</p>
      )}
      <p className="vx-chat-meta">{view.method}</p>
    </figure>
  );
}

export default OptView;
