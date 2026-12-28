/**
 * Earth twin charts for round 3 (docs/earth-twin.md): the observed global temperature series, the forced
 * two-layer hindcast (fit years, unseen test years), the Omori–Utsu aftershock decay and the anomaly legend.
 * SVG only, no chart library; they draw exactly what the tools returned.
 */
import { useI18n } from "../i18n/I18n";
import type { GlobalTempData, HindcastData, RegionalData } from "./api";
import { ANOMALY_RAMP, MEAN_RAMP } from "./grid";

const W = 300;

function poly(xs: number[], ys: (number | null)[], x: (v: number) => number, y: (v: number) => number): string {
  let d = "";
  let pen = false;
  xs.forEach((xv, i) => {
    const yv = ys[i];
    if (yv === null || yv === undefined) {
      pen = false;
      return;
    }
    d += `${pen ? "L" : "M"}${x(xv).toFixed(1)},${y(yv).toFixed(1)}`;
    pen = true;
  });
  return d;
}

/** Annual global mean anomaly against the chosen baseline. */
export function GlobalTempChart({ d }: { d: GlobalTempData }) {
  const { t } = useI18n();
  const H = 110;
  const xs = d.annual.years, ys = d.annual.anomaly;
  if (xs.length < 2) return null;
  const x0 = xs[0]!, x1 = xs[xs.length - 1]!;
  const y0 = Math.min(...ys, 0), y1 = Math.max(...ys, 0);
  const x = (v: number) => ((v - x0) / Math.max(x1 - x0, 1)) * W;
  const y = (v: number) => H - 4 - ((v - y0) / Math.max(y1 - y0, 1e-6)) * (H - 14);
  return (
    <svg className="vx-earth-series" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("earth.gt_chart")} data-testid="gt-chart">
      <line className="vx-earth-zero" x1={0} x2={W} y1={y(0)} y2={y(0)} />
      <path d={poly(xs, ys, x, y)} />
      <text x={2} y={10}>
        {y1.toFixed(2)} °C
      </text>
      <text x={2} y={H - 2}>
        {x0} – {x1} · {d.baseline.join("–")} = 0
      </text>
    </svg>
  );
}

/** Observed annual anomaly, the fitted model and the uncalibrated CMIP5-mean run; the fit/test split is marked. */
export function HindcastChart({ d }: { d: HindcastData }) {
  const { t } = useI18n();
  const H = 130;
  const s = d.series;
  const all = [...s.model, ...s.model_cmip5_mean_lambda, ...s.observed.filter((v): v is number => v !== null)];
  const x0 = s.years[0]!, x1 = s.years[s.years.length - 1]!;
  const y0 = Math.min(...all), y1 = Math.max(...all);
  const x = (v: number) => ((v - x0) / Math.max(x1 - x0, 1)) * W;
  const y = (v: number) => H - 4 - ((v - y0) / Math.max(y1 - y0, 1e-6)) * (H - 14);
  const split = x(d.hindcast.years[0] - 0.5);
  return (
    <svg className="vx-earth-series" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("earth.hc_chart")} data-testid="hindcast-chart">
      <rect className="vx-earth-testzone" x={split} y={0} width={W - split} height={H} />
      <line className="vx-earth-mc" x1={split} x2={split} y1={0} y2={H} />
      <path className="vx-earth-ref" d={poly(s.years, s.model_cmip5_mean_lambda, x, y)} />
      <path d={poly(s.years, s.model, x, y)} />
      {s.years.map((yr, i) =>
        s.observed[i] === null ? null : (
          <circle key={yr} cx={x(yr)} cy={y(s.observed[i]!)} r={1.3} data-test={yr >= d.hindcast.years[0] ? "1" : "0"} />
        ),
      )}
      <text x={2} y={10}>
        {y1.toFixed(2)} °C
      </text>
      <text x={2} y={H - 2}>
        {x0} – {x1}
      </text>
      <text x={W - 3} y={H - 2} textAnchor="end">
        {t("earth.hc_test")}
      </text>
    </svg>
  );
}

/** Aftershock rate (events/day) against time since the mainshock, log–log: observed bins and the fitted law. */
export function OmoriChart({ a }: { a: NonNullable<RegionalData["aftershocks"]> }) {
  const { t } = useI18n();
  const obs = (a.observed_rate ?? []).filter((r) => r.rate_per_day > 0);
  const fit = a.fitted_rate ?? [];
  if (obs.length < 2 || fit.length < 2) return null;
  const H = 120;
  const ts = [...obs.map((r) => r.t_days), ...fit.map((r) => r.t_days)].map(Math.log10);
  const rs = [...obs.map((r) => r.rate_per_day), ...fit.map((r) => r.rate_per_day)].map(Math.log10);
  const tx0 = Math.min(...ts), tx1 = Math.max(...ts), ry0 = Math.min(...rs), ry1 = Math.max(...rs);
  const x = (tt: number) => ((Math.log10(tt) - tx0) / Math.max(tx1 - tx0, 1e-6)) * W;
  const y = (r: number) => H - 4 - ((Math.log10(r) - ry0) / Math.max(ry1 - ry0, 1e-6)) * (H - 14);
  const line = fit.map((r, i) => `${i ? "L" : "M"}${x(r.t_days).toFixed(1)},${y(r.rate_per_day).toFixed(1)}`).join("");
  return (
    <svg className="vx-earth-series" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("earth.omori_chart")} data-testid="omori-chart">
      <path d={line} />
      {obs.map((r) => (
        <circle key={r.t_days} cx={x(r.t_days)} cy={y(r.rate_per_day)} r={2} />
      ))}
      <text x={2} y={10}>
        {(10 ** ry1).toFixed(0)} /{t("earth.day")}
      </text>
      <text x={2} y={H - 2}>
        {(10 ** tx0).toPrecision(2)} – {(10 ** tx1).toFixed(0)} {t("earth.days")}
      </text>
    </svg>
  );
}

/** The diverging anomaly ramp with its kelvin ticks. */
export function AnomalyLegend({ span = 6, unit = "K", range = null }: { span?: number; unit?: string; range?: [number, number] | null }) {
  const { t } = useI18n();
  const css = (c: [number, number, number]) => `rgb(${c.map((v) => Math.round(v * 255)).join(" ")})`;
  const end = ANOMALY_RAMP[ANOMALY_RAMP.length - 1]![0];
  const gradient = range
    ? MEAN_RAMP.map(css).join(", ")
    : ANOMALY_RAMP.map(([k, c]) => `${css(c)} ${(((k + end) / (2 * end)) * 100).toFixed(0)}%`).join(", ");
  const short = (v: number) => (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1));
  const ticks = range ? [short(range[0]), short((range[0] + range[1]) / 2), short(range[1])] : [`−${span}`, "0", `+${span}`];
  const label = t(range ? "earth.era_legend_mean" : "earth.era_legend").replace("{unit}", unit);
  return (
    <div className="vx-earth-legend" data-testid="anomaly-legend" aria-label={label}>
      <span className="vx-ms-dim">{label}</span>
      <span className="vx-earth-legend-bar" style={{ background: `linear-gradient(90deg, ${gradient})` }} />
      <span className="vx-earth-legend-ticks">
        {ticks.map((v) => (
          <span key={v} dir="ltr">
            {v}
          </span>
        ))}
      </span>
    </div>
  );
}
