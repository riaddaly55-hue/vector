/** A large chart with one axis each way: measured points, calculated lines, bands and marks, with a
 * readout under the pointer. Up to eight lines, each with its own dash and its name at the end. */
import { useMemo, useState } from "react";
import { ticks } from "../flight/playback";

export interface Trace { name: string; x: number[]; y: number[] }
interface Props { title: string; x: string; y: string; traces: Trace[]; /** measured values, in the colour of the line of the same place */ points?: Trace[]; /** where, from, to */ range?: [number, number, number]; logX?: boolean; logY?: boolean; zero?: boolean; band?: [number, number]; marks?: { x?: number; y?: number; label: string; /** name below the point */ under?: boolean }[]; id: string }
const W = 900, H = 380, L = 74, R = 118, T = 28, B = 40;
export const TONES = ["#ffd27a", "#ff8a3c", "#dca43c", "#fff0cc", "#c4602a", "#a8792c", "#e8b98a", "#8f6a3a"];
const DASH = ["", "10 5", "3 4", "14 4 3 4", "6 3", "2 6", "18 6", "8 3 2 3"];
export const n3 = (v: number) => (v === 0 ? "0" : Math.abs(v) >= 1e6 || Math.abs(v) < 1e-3 ? v.toExponential(1).replace("e+", "e") : String(Number(v.toPrecision(3))));

/** Marks of a logarithmic axis: whole powers of ten, at most eight, or 1-2-5 steps within a short range. */
export function decades(lo: number, hi: number): number[] {
  const a = Math.ceil(lo - 1e-9), b = Math.floor(hi + 1e-9), step = Math.max(1, Math.ceil((b - a) / 7));
  const out: number[] = [];
  for (let k = a; k <= b; k += step) out.push(k);
  if (b - a >= 2) return out;
  const fine: number[] = [];
  for (let k = Math.floor(lo); k <= hi; k++) for (const q of [1, 2, 5]) { const v = k + Math.log10(q); if (v >= lo - 1e-9 && v <= hi + 1e-9) fine.push(v); }
  return fine.length > 1 ? fine : ticks(lo, hi, 4);
}

export function Graph({ title, x, y, traces, points, range, logX, logY, zero, band, marks, id }: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const shape = useMemo(() => {
    const fx = (v: number) => (logX ? Math.log10(v) : v), fy = (v: number) => (logY ? Math.log10(v) : v);
    const rows = traces.map((t) => ({ ...t, p: t.x.map((v, i) => [fx(v), fy(t.y[i]!)] as const).filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b)) })).filter((t) => t.p.length);
    const dots = (points ?? []).map((t) => t.x.map((v, i) => [fx(v), fy(t.y[i]!)] as const).filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b)));
    const xs = rows.flatMap((t) => t.p.map((q) => q[0])).concat(dots.flatMap((p) => p.map((q) => q[0]))).concat((marks ?? []).flatMap((m) => (m.x === undefined ? [] : [fx(m.x)])));
    const ys = rows.flatMap((t) => t.p.map((q) => q[1])).concat(dots.flatMap((p) => p.map((q) => q[1])), range ? [fy(range[1]), fy(range[2])] : []).concat((marks ?? []).flatMap((m) => (m.y === undefined ? [] : [fy(m.y)])));
    if (xs.length < 2) return null;
    const min = (v: number[]) => v.reduce((a, b) => Math.min(a, b), Infinity), max = (v: number[]) => v.reduce((a, b) => Math.max(a, b), -Infinity);
    const x0 = min(xs), x1 = max(xs) === x0 ? x0 + 1 : max(xs);
    let y0 = zero ? Math.min(0, min(ys)) : min(ys), y1 = max(ys);
    const pad = (y1 - y0 || 1) * 0.06;
    y1 += pad;
    if (!zero || y0 < 0) y0 -= pad;
    const px = (v: number) => L + ((v - x0) / (x1 - x0)) * (W - L - R), py = (v: number) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
    return { rows, dots, x0, x1, px, py, fx, fy, xt: logX ? decades(x0, x1) : ticks(x0, x1, 7), yt: logY ? decades(y0, y1) : ticks(y0, y1, 5) };
  }, [traces, points, range, marks, logX, logY, zero]);
  if (!shape) return null;
  const { rows, dots, x0, x1, px, py, fx, fy, xt, yt } = shape, back = (v: number, log?: boolean) => n3(log ? 10 ** v : v);
  // names at the ends of the lines, moved apart
  const ends = rows.map((t, i) => ({ i, y: py(t.p[t.p.length - 1]![1]) })).sort((a, b) => a.y - b.y);
  ends.forEach((e, k) => { if (k) e.y = Math.max(e.y, ends[k - 1]!.y + 17); });
  const over = (ends[ends.length - 1]?.y ?? 0) - (H - B);
  if (over > 0) ends.forEach((e) => { e.y -= over; });
  const near = (p: readonly (readonly [number, number])[]) => p.reduce((a, q) => (Math.abs(q[0] - hover!) < Math.abs(a[0] - hover!) ? q : a));
  return (
    <figure className="vx-tl-graph" data-testid={id}>
      <figcaption>{title}{hover !== null && <span dir="ltr">{back(hover, logX)} {x}: {rows.map((t) => `${rows.length > 1 ? `${t.name} ` : ""}${back(near(t.p)[1], logY)}`).join(" · ")} {y}</span>}</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} onPointerLeave={() => setHover(null)} onPointerMove={(e) => {
        const r = e.currentTarget.getBoundingClientRect(), k = Math.min(r.width / W, r.height / H), u = (e.clientX - r.left - (r.width - W * k) / 2) / k;
        setHover(Math.max(x0, Math.min(x1, x0 + ((u - L) / (W - L - R)) * (x1 - x0))));
      }}>
        {band && <rect x={px(fx(band[0]))} y={T} width={Math.max(0, px(fx(band[1])) - px(fx(band[0])))} height={H - T - B} className="band" />}
        {yt.map((v) => <g key={v}><line className="grid" x1={L} x2={W - R} y1={py(v)} y2={py(v)} /><text x={L - 8} y={py(v) + 5} textAnchor="end">{back(v, logY)}</text></g>)}
        {xt.map((v) => <text key={v} x={px(v)} y={H - 18} textAnchor="middle">{back(v, logX)}</text>)}
        <text className="unit" x={W - R} y={H - 2} textAnchor="end">{x}</text><text className="unit" x={6} y={13}>{y}</text>
        {rows.map((t, i) => <g key={i} stroke={TONES[i % 8]} fill={TONES[i % 8]}>
          <polyline points={t.p.map(([a, b]) => `${px(a).toFixed(1)},${py(b).toFixed(1)}`).join(" ")} fill="none" strokeWidth={2} strokeDasharray={DASH[i % 8]} />
        </g>)}
        {dots.map((p, i) => <g key={i} fill={TONES[i % 8]} stroke="#14100b" data-testid="tl-points">{p.map(([a, b], k) => <circle key={k} cx={px(a)} cy={py(b)} r={4} />)}</g>)}
        {range && <path d={`M ${px(fx(range[0]))} ${py(fy(range[1]))} V ${py(fy(range[2]))} m -7 0 h 14 M ${px(fx(range[0])) - 7} ${py(fy(range[1]))} h 14`} stroke="#fff0cc" strokeWidth={1.5} fill="none" />}
        {marks?.map((m) => m.x !== undefined && m.y !== undefined
          ? <g key={m.label}><circle className="mark" cx={px(fx(m.x))} cy={py(fy(m.y))} r={6} /><text x={px(fx(m.x)) + 10} y={py(fy(m.y)) + (m.under ? 20 : -9)} className="mark">{m.label}</text></g>
          : m.x !== undefined ? <g key={m.label}><line className="mark" x1={px(fx(m.x))} x2={px(fx(m.x))} y1={T} y2={H - B} /><text x={px(fx(m.x)) + 5} y={T + 12} className="mark">{m.label}</text></g>
            : <g key={m.label}><line className="mark" x1={L} x2={W - R} y1={py(fy(m.y!))} y2={py(fy(m.y!))} /><text x={rows.length > 1 ? W - R - 6 : W - R + 6} y={py(fy(m.y!)) + (rows.length > 1 ? -6 : 5)} textAnchor={rows.length > 1 ? "end" : "start"} className="mark">{m.label}</text></g>)}
        {rows.length > 1 && ends.map((e) => <g key={e.i}><line x1={W - R + 6} x2={W - R + 24} y1={e.y} y2={e.y} stroke={TONES[e.i % 8]} strokeWidth={2} strokeDasharray={DASH[e.i % 8]} /><text x={W - R + 29} y={e.y + 5}>{rows[e.i]!.name.slice(0, 11)}</text></g>)}
        {hover !== null && <g><line className="cursor" x1={px(hover)} x2={px(hover)} y1={T} y2={H - B} />{rows.map((t, i) => { const q = near(t.p); return <circle key={i} cx={px(q[0])} cy={py(q[1])} r={5} fill={TONES[i % 8]} />; })}</g>}
      </svg>
    </figure>
  );
}
