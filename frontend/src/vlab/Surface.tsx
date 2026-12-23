/** One result over two factors as a surface that can be turned, with a readout under the pointer.
 * Height and colour show the same value; a wide range is drawn on a logarithmic scale. */
import { useMemo, useRef, useState } from "react";
import { n3 } from "../testlab/Graph";

const W = 900, H = 470;
const STEPS = ["#2a1a0a", "#4d2f10", "#7a4a16", "#a8691c", "#d08c2c", "#ecb452", "#ffd98a", "#fff3d0"];
/** Colour between the steps of one gold ramp, 0 to 1. */
export function tone(q: number): string {
  const at = Math.max(0, Math.min(1, q)) * (STEPS.length - 1), i = Math.min(STEPS.length - 2, Math.floor(at)), t = at - i;
  const part = (c: string, k: number) => parseInt(c.slice(1 + 2 * k, 3 + 2 * k), 16);
  return `rgb(${[0, 1, 2].map((k) => Math.round(part(STEPS[i]!, k) * (1 - t) + part(STEPS[i + 1]!, k) * t)).join(",")})`;
}

export function Surface({ x, y, z, names, unit, most, faded, title }: { x: number[]; y: number[]; z: (number | null)[][]; names: [string, string]; unit: string; /** words for the faded part */ faded: string; /** highest value allowed: drawn as a line */ most?: number; title: string }) {
  const [turn, setTurn] = useState(-0.75), [tilt, setTilt] = useState(0.62), [on, setOn] = useState<[number, number] | null>(null), drag = useRef<[number, number] | null>(null);
  const shape = useMemo(() => {
    const all = z.flat().filter((v): v is number => v !== null && Number.isFinite(v));
    if (!all.length) return null;
    const lo = Math.min(...all), hi = Math.max(...all), log = lo > 0 && hi / lo > 30, g = (v: number) => (log ? Math.log10(v) : v), a = g(lo), b = g(hi) === a ? a + 1 : g(hi);
    return { lo, hi, log, share: (v: number) => (g(v) - a) / (b - a) };
  }, [z]);
  if (!shape) return null;
  const cells = [];
  const cos = Math.cos(turn), sin = Math.sin(turn), S = 300;
  const raw = (u: number, v: number, w: number): [number, number, number] => {
    const p = u - 0.5, q = v - 0.5, a = p * cos - q * sin, b = p * sin + q * cos;
    return [a * S * 1.45, b * S * 1.45 * tilt - w * S * 0.75 * (1.15 - tilt * 0.55), b];
  };
  // the whole box always fits, with room for the scales below and the colour ramp above
  const box = [0, 1].flatMap((u) => [0, 1].flatMap((v) => [raw(u, v, 0), raw(u, v, 1)])), xs = box.map((q) => q[0]), ys = box.map((q) => q[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys), k = Math.min((W - 220) / (x1 - x0), (H - 106) / (y1 - y0));
  const at = (u: number, v: number, w: number): [number, number, number] => { const [a, b, c] = raw(u, v, w); return [W / 2 + (a - (x0 + x1) / 2) * k, 46 + (b - y0) * k, c]; };
  // z[row of y][column of x]
  for (let j = 0; j + 1 < y.length; j++) for (let i = 0; i + 1 < x.length; i++) {
    const v = [z[j]?.[i], z[j]?.[i + 1], z[j + 1]?.[i + 1], z[j + 1]?.[i]];
    if (v.some((q) => q === null || q === undefined)) continue;
    const n = x.length - 1, m = y.length - 1, p = [at(i / n, j / m, shape.share(v[0]!)), at((i + 1) / n, j / m, shape.share(v[1]!)), at((i + 1) / n, (j + 1) / m, shape.share(v[2]!)), at(i / n, (j + 1) / m, shape.share(v[3]!))];
    const mean = (v[0]! + v[1]! + v[2]! + v[3]!) / 4;
    cells.push({ i, j, p, mean, deep: (p[0]![2] + p[2]![2]) / 2, over: most !== undefined && mean > most });
  }
  cells.sort((a, b) => a.deep - b.deep);
  const floor = [at(0, 0, 0), at(1, 0, 0), at(1, 1, 0), at(0, 1, 0)], pts = (p: [number, number, number][]) => p.map((q) => `${q[0].toFixed(1)},${q[1].toFixed(1)}`).join(" ");
  // the two floor edges nearest to the viewer carry the scales
  const nearV = cos > 0 ? 1 : 0, nearU = sin > 0 ? 1 : 0;
  const edge = (k: number, along: "u" | "v") => { const p = along === "u" ? at(k, nearV, 0) : at(nearU, k, 0), c = at(0.5, 0.5, 0), dx = p[0] - c[0], dy = p[1] - c[1], l = Math.hypot(dx, dy) || 1; const m = along === "u" ? at(0.5, nearV, 0) : at(nearU, 0.5, 0); return [p[0] + (dx / l) * 24 + Math.sign(m[0] - c[0]) * (k === 0.5 ? 0 : 20), p[1] + (dy / l) * 18 + 5] as const; };
  const pick = on && z[on[1]]?.[on[0]];
  return (
    <figure className="vx-vl-surface" data-testid="vl-surface">
      <figcaption>{title}<span dir="ltr">{on && typeof pick === "number" ? `${names[0]} = ${n3(x[on[0]]!)}, ${names[1]} = ${n3(y[on[1]]!)}: ${n3(pick)} ${unit}` : `${n3(shape.lo)} … ${n3(shape.hi)} ${unit}${shape.log ? " (log)" : ""}`}{!on && cells.some((c) => c.over) && ` · ${faded} \u2066≤ ${n3(most!)}\u2069`}</span></figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} tabIndex={0}
        onKeyDown={(e) => { const d = { ArrowLeft: -0.1, ArrowRight: 0.1 }[e.key], u = { ArrowUp: 0.06, ArrowDown: -0.06 }[e.key]; if (d) setTurn((t) => t + d); if (u) setTilt((t) => Math.max(0.15, Math.min(1, t + u))); if (d || u) e.preventDefault(); }}
        onPointerDown={(e) => { drag.current = [e.clientX, e.clientY]; e.currentTarget.setPointerCapture(e.pointerId); }}
        onPointerUp={() => { drag.current = null; }} onPointerLeave={() => setOn(null)}
        onPointerMove={(e) => { const d = drag.current; if (!d) return; setTurn((t) => t - (e.clientX - d[0]) * 0.008); setTilt((t) => Math.max(0.15, Math.min(1, t + (e.clientY - d[1]) * 0.005))); drag.current = [e.clientX, e.clientY]; }}>
        <polygon points={pts(floor)} className="floor" />
        {cells.map((c) => <polygon key={`${c.i}.${c.j}`} points={pts(c.p)} fill={tone(shape.share(c.mean))} data-over={c.over || undefined} data-on={(on && on[0] === c.i && on[1] === c.j) || undefined} onPointerEnter={() => { if (!drag.current) setOn([c.i, c.j]); }} />)}
        {[0, 0.5, 1].map((k) => { const p = edge(k, "u"), q = edge(k, "v"); return <g key={k}><text x={p[0]} y={p[1]} textAnchor="middle">{n3(x[Math.round(k * (x.length - 1))]!)}</text><text x={q[0]} y={q[1]} textAnchor="middle">{n3(y[Math.round(k * (y.length - 1))]!)}</text></g>; })}
        {(["u", "v"] as const).map((a, i) => { const p = edge(0.27, a), c = at(0.5, 0.5, 0); return <text key={a} className="name" x={p[0] + (p[0] > c[0] ? 14 : -14)} y={p[1] + 8} textAnchor={p[0] > c[0] ? "start" : "end"}>{names[i]}</text>; })}
        <defs><linearGradient id="vl-ramp">{STEPS.map((c, i) => <stop key={c} offset={i / (STEPS.length - 1)} stopColor={c} />)}</linearGradient></defs>
        <rect x={W - 200} y={16} width={170} height={9} fill="url(#vl-ramp)" /><text x={W - 200} y={41}>{n3(shape.lo)}</text><text x={W - 30} y={41} textAnchor="end">{n3(shape.hi)} {unit}</text>
      </svg>
    </figure>
  );
}
