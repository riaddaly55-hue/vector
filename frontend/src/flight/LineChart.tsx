/** A small single-axis line chart with a crosshair and a readout; the brand palette only. */
import { useState } from "react";
import { ticks } from "./playback";

export interface Series { name: string; x: number[]; y: number[]; dashed?: boolean }
const W = 330, H = 128, L = 40, R = 8, T = 8, B = 20;
const short = (v: number) => (Math.abs(v) >= 1000 ? v.toFixed(0) : String(Number(v.toPrecision(3))));

export function LineChart({ title, xLabel, series, cursor, mark, testId }: { title: string; xLabel: string; series: Series[]; cursor?: number; mark?: { x: number; label: string }; testId?: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const xs = series.flatMap((s) => s.x), ys = series.flatMap((s) => s.y).filter(Number.isFinite);
  if (xs.length < 2 || ys.length < 2) return null;
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  let y0 = Math.min(...ys), y1 = Math.max(...ys);
  const pad = (y1 - y0 || Math.abs(y1) || 1) * 0.08;
  y0 -= pad; y1 += pad;
  const px = (x: number) => L + ((x - x0) / (x1 - x0 || 1)) * (W - L - R);
  const py = (y: number) => T + (1 - (y - y0) / (y1 - y0)) * (H - T - B);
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
        {ticks(y0, y1, 3).map((v) => <g key={`y${v}`}><line className="grid" x1={L} x2={W - R} y1={py(v)} y2={py(v)} /><text x={L - 4} y={py(v) + 3} textAnchor="end">{short(v)}</text></g>)}
        {ticks(x0, x1, 5).filter((v) => px(v) < W - R - 16).map((v) => <text key={`x${v}`} x={px(v)} y={H - 6} textAnchor="middle">{short(v)}</text>)}
        <text className="unit" x={W - R} y={H - 6} textAnchor="end">{xLabel}</text>
        {mark && mark.x >= x0 && mark.x <= x1 && <g><line className="mark" x1={px(mark.x)} x2={px(mark.x)} y1={T} y2={H - B} /><text className="mark" x={px(mark.x) + 3} y={T + 8}>{mark.label}</text></g>}
        {series.map((s) => <polyline key={s.name} data-dashed={s.dashed || undefined} points={s.x.map((x, i) => `${px(x).toFixed(1)},${py(s.y[i] ?? 0).toFixed(1)}`).join(" ")} />)}
        {at !== null && at >= x0 && at <= x1 && <line className="cursor" x1={px(at)} x2={px(at)} y1={T} y2={H - B} />}
      </svg>
    </figure>
  );
}
