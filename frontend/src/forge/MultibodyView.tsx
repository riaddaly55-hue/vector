import { useEffect, useMemo, useRef, useState } from "react";
import { usePlayback } from "../viewer/usePlayback";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import { JOB, jobOfExecution } from "./AssemblyView";
import { MultibodyChart, MultibodyStage } from "./MultibodyStage";
import { bestPlane, boundsOf, mbFromResult, type MbView, type Plane } from "./multibodyMath";

type Raw = Record<string, unknown>;
const fmt = (n: number | null, p = 6) => (n === null || !Number.isFinite(n) ? "—" : String(Number(n.toPrecision(p))));

/** A forge multibody result: the trajectory animated from MuJoCo's own frames, series, checks, reference. */
export function MultibodyView({ job, executionId, start }: { job?: string; executionId?: string; start?: Plane }) {
  const { t } = useI18n();
  const [view, setView] = useState<MbView | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [frame, setFrame] = useState(0);
  const [playing, setPlaying] = useState(true);
  usePlayback(setPlaying);
  const [plane, setPlane] = useState<Plane | null>(start ?? null);
  const [seriesKey, setSeriesKey] = useState<string | null>(null);
  const raf = useRef<number | null>(null);

  useEffect(() => {
    let live = true;
    (async () => {
      const ref = job ? { job } : executionId ? await jobOfExecution(executionId) : null;
      if (!ref || !JOB.test(ref.job)) throw new Error("no_job");
      return mbFromResult(ref.job, await api.get<Raw>(`/forge/artifacts/${ref.job}/result.json`));
    })().then(
      (v) => live && setView(v),
      (e: Error) => live && setProblem(e.message),
    );
    return () => {
      live = false;
    };
  }, [job, executionId]);

  const shown: Plane = plane ?? (view ? bestPlane(view.geoms, view.frames) : "xz");
  const bounds = useMemo(() => (view ? boundsOf(view.geoms, view.frames, shown) : { x0: -1, x1: 1, y0: -1, y1: 1 }), [view, shown]);

  useEffect(() => {
    if (!view || !playing || view.frames.length < 2) return;
    let last = performance.now();
    let acc = 0;
    const tick = (now: number) => {
      acc += (now - last) / 1000;
      last = now;
      const steps = Math.floor(acc / view.frameDt);
      if (steps > 0) {
        acc -= steps * view.frameDt;
        setFrame((f) => (f + steps) % view.frames.length);
      }
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => {
      if (raf.current !== null) cancelAnimationFrame(raf.current);
    };
  }, [view, playing]);

  if (problem) return <p className="vx-chat-meta" data-testid="mb-view-problem">{t("forge.unavailable")} ({problem})</p>;
  if (!view) return <p className="vx-chat-meta">{t("forge.loading")}</p>;
  const keys = Object.keys(view.series).filter((k) => k !== "t");
  const key = seriesKey && keys.includes(seriesKey) ? seriesKey : keys[0];
  const failed = view.checks.filter((c) => !c.passed);
  const tNow = frame * view.frameDt;
  return (
    <figure className="vx-part vx-forge vx-mb" data-testid="mb-view" data-job={view.job} data-verified={view.verified ? "true" : "false"}>
      {view.frames.length > 0 && (
        <>
          <MultibodyStage geoms={view.geoms} frame={view.frames[Math.min(frame, view.frames.length - 1)]!} plane={shown} bounds={bounds} label={t("mb.stage")} />
          <div className="vx-pv-actions vx-mb-controls">
            <button type="button" className="vx-btn" data-testid="mb-play" onClick={() => setPlaying((p) => !p)}>
              {playing ? t("mb.pause") : t("mb.play")}
            </button>
            <input
              type="range"
              min={0}
              max={view.frames.length - 1}
              value={Math.min(frame, view.frames.length - 1)}
              onChange={(e) => {
                setPlaying(false);
                setFrame(Number(e.target.value));
              }}
              aria-label={t("mb.time")}
              data-testid="mb-scrub"
            />
            <span className="vx-chat-meta" data-testid="mb-time">
              t = {tNow.toFixed(2)} s
            </span>
            <select value={shown} onChange={(e) => setPlane(e.target.value as Plane)} aria-label={t("mb.plane")}>
              <option value="xz">x–z</option>
              <option value="yz">y–z</option>
              <option value="xy">x–y</option>
            </select>
          </div>
        </>
      )}
      {key && view.series.t && (
        <div className="vx-mb-series">
          <select value={key} onChange={(e) => setSeriesKey(e.target.value)} aria-label={t("mb.series")} data-testid="mb-series">
            {keys.map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
          <MultibodyChart t={view.series.t} y={view.series[key] ?? []} label={key} cursor={view.series.t[0]! + tNow} />
        </div>
      )}
      <figcaption className="vx-chat-meta">
        <strong data-testid="mb-verdict">{view.verified ? t("forge.verified") : t("forge.not_verified")}</strong>
        {` · ${view.title}`}
        {view.regime && (
          <span data-testid="mb-regime">
            {` · ${view.regime}`}
            {view.lyapunov !== null && ` (λ ≈ ${fmt(view.lyapunov, 3)} /s)`}
          </span>
        )}
        {failed.length > 0 && ` · ${t("forge.failed")}: ${failed.map((c) => c.name).join(", ")}`}
      </figcaption>
      {view.runs.length > 0 && (
        <table className="vx-forge-parts" data-testid="mb-runs">
          <thead>
            <tr>
              <th>θ0 (°)</th>
              <th>{t("mb.period")} (s)</th>
              <th>{t("mb.exact")} (s)</th>
              <th>2π√(L/g) (s)</th>
            </tr>
          </thead>
          <tbody>
            {view.runs.map((r) => (
              <tr key={r.amplitude}>
                <td>{r.amplitude}</td>
                <td>{fmt(r.period, 8)}</td>
                <td>{fmt(r.exact, 8)}</td>
                <td>{fmt(r.small, 8)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {view.torques.length > 0 && (
        <table className="vx-forge-parts" data-testid="mb-torques">
          <thead>
            <tr>
              <th>{t("mb.pose")}</th>
              <th>{t("mb.joint")}</th>
              <th>MuJoCo (N·m)</th>
              <th>Σ m g x (N·m)</th>
            </tr>
          </thead>
          <tbody>
            {view.torques.map((r, i) => (
              <tr key={i}>
                <td>{r.pose}</td>
                <td>{r.joint}</td>
                <td>{fmt(r.mujoco, 7)}</td>
                <td>{fmt(r.hand, 7)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <table className="vx-forge-parts" data-testid="mb-checks">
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
        <p className="vx-chat-meta" data-testid="mb-reference">
          {t("mb.reference")}: {view.reference.quantity} — {fmt(view.reference.computed)} vs {fmt(view.reference.expected)}
          {view.reference.differencePct !== null && ` (${view.reference.differencePct >= 0 ? "+" : ""}${view.reference.differencePct.toExponential(2)} %)`}
          {view.reference.toleranceAbs !== null && ` (${t("fea.tolerance")} ${fmt(view.reference.toleranceAbs, 3)})`} · {view.reference.source}
        </p>
      ) : (
        <p className="vx-chat-meta">{view.evidence || t("mb.no_reference")}</p>
      )}
      <p className="vx-chat-meta">
        {view.method}
        {view.engines.mujoco && ` · MuJoCo ${view.engines.mujoco}`}
      </p>
    </figure>
  );
}

export default MultibodyView;
