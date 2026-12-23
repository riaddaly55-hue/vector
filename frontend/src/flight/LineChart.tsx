/** A small single-axis line chart with a crosshair and a readout; the brand palette only. */
import { useMemo, useState } from "react";
import { ticks } from "./playback";

export interface Series { name: string; x: number[]; y: number[]; dashed?: boolean }
export interface Mark { x: number; label: string }
const W = 330, H = 128, L = 40, R = 8, T = 8, B = 20;
const short = (v: number) => (Math.abs(v) < 1e-12 ? "0" : Math.abs(v) >= 1000 ? v.toFixed(0) : String(Number(v.toPrecision(3))));

export function LineChart({ title, xLabel, series, cursor, marks, testId }: { title: string; xLabel: string; series: Series[]; cursor?: number; marks?: Mark[]; testId?: string }) {
  const [hover, setHover] = useState<number | null>(null);
  // everything but the cursor is fixed for one run: build it once, not on every animation frame
  const plot = useMemo(() => {
    const xs = series.flatMap((s) => s.x), ys = series.flatMap((s) => s.y).filter(Number.isFinite);
    if (xs.length < 2 || ys.length < 2) return null;
    const least = (v: number[]) => v.reduce((m, q) => Math.min(m, q), Infinity), most = (v: number[]) => v.reduce((m, q) => Math.max(m, q), -Infinity);
    const x0 = least(xs), x1 = most(xs);
    let y0 = least(ys), y1 = most(ys);
    const pad = (y1 - y0 || Math.abs(y1) || 1) * 0.08;
    y0 -= pad; y1 += pad;
    const px = (x: number) => L + ((x - x0) / (x1 - x0 || 1)) * (W - L - R);
    const py = (y: number) => T + (1 - (y - y0) / (y1 - y0)) * (H - T - B);
    const lines = (
      <>
        {ticks(y0, y1, 3).map((v) => <g key={`y${v}`}><line className="grid" x1={L} x2={W - R} y1={py(v)} y2={py(v)} /><text x={L - 4} y={py(v) + 3} textAnchor="end">{short(v)}</text></g>)}
        {ticks(x0, x1, 5).filter((v) => px(v) < W - R - 16).map((v) => <text key={`x${v}`} x={px(v)} y={H - 6} textAnchor="middle">{short(v)}</text>)}
        <text className="unit" x={W - R} y={H - 6} textAnchor="end">{xLabel}</text>
        {marks?.filter((m) => m.x >= x0 && m.x <= x1).map((m) => <g key={m.label}><line className="mark" x1={px(m.x)} x2={px(m.x)} y1={T} y2={H - B} /><text className="mark" x={px(m.x) + 3} y={T + 8}>{m.label}</text></g>)}
        {series.map((s) => <polyline key={s.name} data-dashed={s.dashed || undefined} points={s.x.flatMap((x, i) => (Number.isFinite(s.y[i] ?? 0) ? [`${px(x).toFixed(1)},${py(s.y[i] ?? 0).toFixed(1)}`] : [])).join(" ")} />)}
      </>
    );
    return { x0, x1, px, lines };
  }, [series, marks, xLabel]);
  if (!plot) return null;
  const { x0, x1, px, lines } = plot;
  const at = hover ?? cursor ?? null;
  const read = (s: Series) => {
    if (at === null) return null;
    let k = 0;
    for (let i = 1; i < s.x.length; i++) if (Math.abs((s.x[i] ?? 0) - at) < Math.abs((s.x[k] ?? 0) - at)) k = i;
    return s.y[k] ?? null;
  };
  return (
    <figure className="vx-fl-chart" data-testid={testId}>
      <figcaption>
        <strong>{title}</strong>
        {series.map((s) => {
          const v = read(s);
          return <span key={s.name} data-dashed={s.dashed || undefined}>{series.length > 1 && <><i aria-hidden />{s.name} </>}{v !== null && <b>{short(v)}</b>}</span>;
        })}
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}
        onPointerMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const x = x0 + ((((e.clientX - r.left) / r.width) * W - L) / (W - L - R)) * (x1 - x0);
          setHover(Math.max(x0, Math.min(x1, x)));
        }}
        onPointerLeave={() => setHover(null)}>
        {lines}
        {at !== null && at >= x0 && at <= x1 && <line className="cursor" x1={px(at)} x2={px(at)} y1={T} y2={H - B} />}
      </svg>
    </figure>
  );
}
