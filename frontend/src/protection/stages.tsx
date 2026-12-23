/** Drawings of the protection lab: sizes, movements and colours follow the calculated values. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { heat } from "../lighting/stages";
import { list, type Data } from "../sensors/spec";
import { along } from "./spec";

const num = (v: unknown) => Number(v), n3 = (v: number) => String(Number(v.toPrecision(3)));
const GOLD = "#dca43c", LIGHT = "#ffd27a", FIRE = "#ff8a3c", PALE = "#fff0cc", DARK = "#14100b", BROWN = "#6b4a1c";
const rgb = (v: number) => { const [r, g, b] = heat(v); return `rgb(${r} ${g} ${b})`; };
const figure = (title: string, body: ReactNode) => <figure><figcaption>{title}</figcaption>{body}</figure>;

/** A time from 0 to the end that runs once and can be moved by hand; opens at ``rest``. */
export function Player({ end, rest, unit, seconds = 3, children }: { end: number; rest: number; unit: string; seconds?: number; children: (t: number) => ReactNode }) {
  const { t } = useI18n(), [now, setNow] = useState(rest), [on, setOn] = useState(false), from = useRef(0);
  useEffect(() => { setNow(rest); setOn(false); }, [end, rest]);
  useEffect(() => {
    if (!on) return;
    let id = 0, start: number | null = null;
    const tick = (ms: number) => {
      start ??= ms;
      const x = from.current + ((ms - start) / 1000 / seconds) * end;
      if (x >= end) { setNow(end); setOn(false); return; }
      setNow(x); id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [on, end, seconds]);
  return <>
    {children(now)}
    <div className="vx-pr-time">
      <button type="button" className="vx-btn" data-testid="pr-play" onClick={() => { from.current = now >= end ? 0 : now; setOn(!on); }}>{t(on ? "pr.pause" : "pr.play")}</button>
      <input type="range" min={0} max={1000} value={(1000 * now) / end} aria-label={t("pr.time")} data-testid="pr-time" onChange={(e) => { setOn(false); setNow((Number(e.target.value) / 1000) * end); }} />
      <output dir="ltr">{n3(now)} {unit}</output>
    </div>
  </>;
}

export function CushionStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), ms = list(d, "pulse.ms"), g = list(d, "pulse.g"), mm = list(d, "pulse.mm"), thick = num(body.thick_mm), end = ms[ms.length - 1]!;
  const rows = d.foams as Data[], limit = num(body.limit_g), pad = 150, ball = body.ball_mm ? num(body.ball_mm) : 0;
  return (
    <div className="vx-li-stack" data-testid="pr-cushion">
      <Player end={end} rest={ms[mm.indexOf(Math.max(...mm))]!} unit="ms">{(now) => {
        const x = along(ms, mm, now), pull = along(ms, g, now), down = (x / thick) * pad, top = 330 - pad, y = top + down, press = Math.min(1, x / thick / 0.9);
        const r = ball ? Math.min(150, Math.max(40, (ball / thick) * pad)) : 0;
        return figure(t("pr.s.cushion"), <svg viewBox="0 0 900 380" role="img" aria-label={t("pr.s.cushion")}>
          <rect x={0} y={330} width={900} height={14} fill={BROWN} />
          <path d={`M 200 ${top} H 300 ${ball ? `Q 450 ${top + 2 * down} 600 ${top}` : `L 310 ${y} H 590 L 600 ${top}`} H 700 V 330 H 200 Z`} fill={rgb(0.28 + 0.5 * press)} stroke={GOLD} />
          {[0.2, 0.4, 0.6, 0.8].map((k) => <path key={k} d={`M 200 ${top + pad * k} H 300 Q 450 ${top + pad * k + 2 * down * (1 - k) * 0.9} 600 ${top + pad * k} H 700`} fill="none" stroke={DARK} strokeOpacity={0.45} />)}
          {ball ? <circle cx={450} cy={y - r} r={r} fill={DARK} stroke={LIGHT} strokeWidth={2} /> : <rect x={310} y={y - 110} width={280} height={110} rx={6} fill={DARK} stroke={LIGHT} strokeWidth={2} />}
          <text x={450} y={y - (ball ? r : 55) + 6} textAnchor="middle" fill={PALE}>{n3(num(body.mass_kg))} kg</text>
          <line x1={760} x2={760} y1={330} y2={330 - Math.min(300, (300 * pull) / Math.max(limit, num(d.peak_g)))} stroke={pull > limit ? FIRE : LIGHT} strokeWidth={22} />
          <line x1={735} x2={860} y1={330 - (300 * limit) / Math.max(limit, num(d.peak_g))} y2={330 - (300 * limit) / Math.max(limit, num(d.peak_g))} stroke={GOLD} strokeDasharray="6 5" />
          <text x={785} y={322} fill={PALE}>{n3(pull)} g</text><text x={785} y={324 - (300 * limit) / Math.max(limit, num(d.peak_g))} fill={GOLD}>{n3(limit)} g</text>
          <text x={30} y={y + 5} fill={LIGHT}>{n3(x)} / {n3(thick)} mm</text>
          <line x1={185} x2={185} y1={top} y2={y} stroke={LIGHT} strokeWidth={3} />
        </svg>);
      }}</Player>
      <table className="vx-fz-table" data-testid="pr-foams"><thead><tr>{["foam", "least", "peak", "weight"].map((k) => <th key={k}>{t(`pr.t.${k}` as MessageKey)}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={String(r.key)} data-on={r.key === body.foam || undefined}>
          <td>{t(`pr.o.${String(r.key)}` as MessageKey)}</td><td dir="ltr">{r.least_mm === null ? t("pr.t.none") : `${n3(num(r.least_mm))} mm`}</td>
          <td dir="ltr">{r.bottomed ? t("pr.t.through") : `${n3(num(r.peak_g))} g`}</td><td dir="ltr">{r.pad_kg === null ? "–" : `${n3(1000 * num(r.pad_kg))} g`}</td></tr>)}</tbody></table>
    </div>
  );
}

export function StrikeStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), us = list(d, "waves.us"), n = list(d, "waves.n"), um = list(d, "waves.um"), end = us[us.length - 1]!;
  const span = 760, scale = span / num(body.length_mm), h = Math.max(6, num(body.thick_mm) * scale), r = Math.max(8, num(body.ball_mm) * scale);
  // movements are far too small to see: enlarged by a round number
  const most = Math.max(...um.map(Math.abs), 1e-6) / 1000, big = 10 ** Math.floor(Math.log10(46 / (most * scale))), last = us[n.reduce((k, v, i) => (v > 0 ? i : k), 0)]!;
  return (
    <div className="vx-li-stack" data-testid="pr-strike">
      <Player end={end} rest={us[n.indexOf(Math.max(...n))]!} unit="µs">{(now) => {
        const w = (along(us, um, now) / 1000) * scale * big, force = along(us, n, now), pts = Array.from({ length: 41 }, (_, i) => i / 40);
        const mid = (p: number) => 220 + w * Math.sin(Math.PI * p) ** (body.shape === "plate" ? 2 : 1), away = now > last ? ((num(d.rebound) * (now - last)) / 1000) * scale * big : 0;
        const up = pts.map((p) => `${70 + p * span},${mid(p)}`), low = [...pts].reverse().map((p) => `${70 + p * span},${mid(p) + h}`);
        return figure(t("pr.s.strike"), <svg viewBox="0 0 900 360" role="img" aria-label={t("pr.s.strike")}>
          <polygon points={[...up, ...low].join(" ")} fill={rgb(0.3 + 0.5 * Math.min(1, num(d.stress_mpa) / num(d.yield_mpa)))} stroke={GOLD} />
          {[70, 830].map((x) => <path key={x} d={`M ${x} ${222 + h} l -16 30 h 32 Z`} fill={BROWN} stroke={GOLD} />)}
          <circle cx={450} cy={Math.max(r - 400, mid(0.5) - r - Math.min(away, 90))} r={r} fill={DARK} stroke={LIGHT} strokeWidth={2} />
          {force > 0 && <g stroke={FIRE} strokeWidth={4}><line x1={450} x2={450} y1={mid(0.5) + h + 8} y2={mid(0.5) + h + 8 + 70 * (force / num(d.force_n))} /></g>}
          <text x={470} y={mid(0.5) + h + 60} fill={PALE}>{n3(force)} N</text>
          <text x={70} y={340} fill={GOLD}>{t("pr.s.enlarged")} × {big.toLocaleString("en")}</text>
        </svg>);
      }}</Player>
    </div>
  );
}

export function CrushStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), L = num(body.length_mm), D = num(body.size_mm), w = num(body.wall_mm), used = num(d.crush_mm), share = num(d.most_mm) / L;
  // half a fold after Alexander (round) and Abramowicz (square), the same theory as the force
  const half = body.shape === "round" ? 0.95 * Math.sqrt(D * w) : 0.99 * D ** (2 / 3) * w ** (1 / 3), k = Math.min(300 / L, 210 / D);
  const tube = (x0: number, gone: number, label: string) => {
    const folded = Math.min(L, gone / share), left = folded - gone, folds = Math.max(folded > 0 ? 1 : 0, Math.round(folded / (2 * half))), top = 330 - (L - gone) * k, r = (D / 2) * k, out = Math.min(half, D / 3) * k * 0.62;
    const side = (s: number) => {
      let p = `M ${x0 + s * r} ${330} L ${x0 + s * r} ${top + left * k}`;
      for (let i = folds - 1; i >= 0; i--) { const a = top + (left * k * (i + 1)) / folds, b = top + (left * k * i) / folds; p += ` Q ${x0 + s * (r + 2 * out)} ${(a + b) / 2} ${x0 + s * r} ${b}`; }
      return p + (folds ? "" : ` L ${x0 + s * r} ${top}`);
    };
    return <g>
      <path d={`${side(-1)} M ${x0 - r} ${top}`} fill="none" stroke={LIGHT} strokeWidth={Math.max(2, w * k)} /><path d={side(1)} fill="none" stroke={LIGHT} strokeWidth={Math.max(2, w * k)} />
      <rect x={x0 - r} y={top} width={2 * r} height={330 - top} fill={GOLD} fillOpacity={0.13} />
      <rect x={x0 - r - 34} y={top - 18} width={2 * r + 68} height={18} fill={DARK} stroke={GOLD} />
      <text x={x0} y={360} textAnchor="middle" fill={PALE}>{label}</text>
    </g>;
  };
  return (
    <div className="vx-li-stack" data-testid="pr-crush">
      {figure(t("pr.s.crush"), <svg viewBox="0 0 900 380" role="img" aria-label={t("pr.s.crush")}>
        <rect x={40} y={330} width={820} height={8} fill={BROWN} />
        {tube(230, 0, `${n3(L)} mm`)}{tube(650, used, `${n3(L - used)} mm`)}
        <path d="M 400 200 h 70 m -14 -10 l 14 10 l -14 10" fill="none" stroke={GOLD} strokeWidth={3} /><text x={435} y={180} textAnchor="middle" fill={PALE}>{n3(num(d.energy_j))} J</text>
      </svg>)}
      <Bars rows={[["pr.h.crush_mm", used, num(d.most_mm), "mm"], ["pr.b.energy", Math.min(num(d.energy_j), num(d.holds_j)), num(d.holds_j), "J"]]} />
    </div>
  );
}

export function Bars({ rows }: { rows: [string, number, number, string][] }) {
  const { t } = useI18n();
  return <ul className="vx-li-bars">{rows.map(([k, v, top, unit]) => <li key={k}><span>{t(k as MessageKey)}</span><i style={{ width: `${Math.min(100, (100 * v) / (top || 1))}%` }} /><b dir="ltr">{n3(v)} / {n3(top)} {unit}</b></li>)}</ul>;
}

export function LaminateStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), plies = d.plies as Data[], shown = plies.slice(0, 24), first = num(d.first_factor), step = Math.min(34, 300 / shown.length), deg = list(d, "polar.deg"), ex = list(d, "polar.ex"), top = Math.max(...ex);
  return (
    <div className="vx-li-stack" data-testid="pr-laminate">
      {figure(t("pr.s.laminate"), <svg viewBox="0 0 900 430" role="img" aria-label={t("pr.s.laminate")}>
        <defs>{shown.map((p, i) => <pattern key={i} id={`pr-ply-${i}`} width={9} height={9} patternUnits="userSpaceOnUse" patternTransform={`rotate(${-num(p.angle)})`}><line x1={0} x2={9} y1={4.5} y2={4.5} stroke={DARK} strokeWidth={3} strokeOpacity={0.75} /></pattern>)}</defs>
        {shown.map((p, i) => {
          const y = 330 - i * step, weak = num(p.reserve) <= first * 1.001, tone = Math.min(1, first / num(p.reserve));
          return <g key={i}>
            <g transform={`matrix(0.9 -0.32 0.9 0.32 40 ${y})`}><rect width={210} height={210} fill={rgb(0.25 + 0.5 * tone)} stroke={weak ? PALE : GOLD} /><rect width={210} height={210} fill={`url(#pr-ply-${i})`} /></g>
            <text x={436} y={y + 5} textAnchor="start" fill={weak ? PALE : GOLD} fontSize={Math.min(15, step)}>{i + 1} · {n3(num(p.angle))}°</text>
            <line x1={510} x2={510 + 110 * Math.min(1, num(p.reserve) / (4 * first))} y1={y} y2={y} stroke={weak ? FIRE : GOLD} strokeWidth={Math.min(10, step * 0.6)} />
            <text x={632} y={y + 5} fill={PALE} fontSize={Math.min(15, step)}>×{n3(num(p.reserve))}</text>
          </g>;
        })}
        <g transform="translate(790 190)">
          {[0.5, 1].map((k) => <circle key={k} r={88 * k} fill="none" stroke={GOLD} strokeOpacity={0.3} />)}
          <line x1={-95} x2={95} stroke={GOLD} strokeOpacity={0.3} /><line y1={-95} y2={95} stroke={GOLD} strokeOpacity={0.3} />
          <polygon points={deg.map((a, i) => { const q = (a * Math.PI) / 180, r = (88 * ex[i]!) / top; return `${r * Math.cos(q)},${-r * Math.sin(q)}`; }).join(" ")} fill={GOLD} fillOpacity={0.2} stroke={LIGHT} strokeWidth={2} />
          <text x={0} y={-104} textAnchor="middle" fill={PALE}>{t("pr.s.polar")}</text><text x={0} y={116} textAnchor="middle" fill={GOLD}>{n3(Math.min(...ex))} – {n3(top)} GPa</text>
        </g>
      </svg>)}
      <p className="vx-ms-dim">{t("pr.s.laminate2")}{plies.length > shown.length ? ` ${t("pr.s.first24")}` : ""}{num(body.cooled_k) ? ` ${t("pr.s.cured")}` : ""}</p>
    </div>
  );
}

export function WallStage({ d }: { d: Data }) {
  const { t } = useI18n(), layers = d.layers as Data[], faces = list(d, "faces_c"), hot = num(d.hot_c), cold = num(d.cold_c), all = layers.reduce((a, l) => a + num(l.mm), 0);
  // thin layers stay visible: every layer gets a base width
  const base = 26, room = 620 - base * layers.length, wide = layers.map((l) => base + (Math.max(room, 0) * num(l.mm)) / all), x = wide.reduce<number[]>((a, w) => [...a, a[a.length - 1]! + w], [140]);
  const tone = (c: number) => 0.18 + (0.62 * (c - cold)) / (hot - cold), y = (c: number) => 300 - (240 * (c - cold)) / (hot - cold), inside = (d.wet_inside as { layer: number; at: number }[] | undefined) ?? [];
  const wet: [number, number][] = [...((d.wet as number[] | undefined) ?? []).map((k): [number, number] => [x[k]!, faces[k]!]), ...inside.map((i): [number, number] => [x[i.layer]! + i.at * wide[i.layer]!, faces[i.layer]! + i.at * (faces[i.layer + 1]! - faces[i.layer]!)])];
  const line = [[20, hot], [105, hot], ...faces.map((c, i) => [x[i]!, c]), [795, cold], [880, cold]] as [number, number][];
  return (
    <div className="vx-li-stack" data-testid="pr-wall">
      {figure(t("pr.s.wall"), <svg viewBox="0 0 900 400" role="img" aria-label={t("pr.s.wall")}>
        <defs>{layers.map((_, i) => <linearGradient key={i} id={`pr-heat-${i}`}>{[0, 0.5, 1].map((k) => <stop key={k} offset={k} stopColor={rgb(tone(faces[i]! + k * (faces[i + 1]! - faces[i]!)))} />)}</linearGradient>)}</defs>
        {layers.map((l, i) => <g key={i}><rect x={x[i]} y={40} width={wide[i]} height={280} fill={`url(#pr-heat-${i})`} stroke={DARK} strokeWidth={2} />
          <text x={x[i]! + wide[i]! / 2} y={i % 2 ? 372 : 346} textAnchor="middle" fill={PALE}>{t(`pr.o.${String(l.key)}` as MessageKey)}</text>
          <text x={x[i]! + wide[i]! / 2} y={i % 2 ? 390 : 28} textAnchor="middle" fill={GOLD}>{n3(num(l.mm))} mm</text></g>)}
        <polyline points={line.map(([a, c]) => `${a},${y(c)}`).join(" ")} fill="none" stroke={DARK} strokeWidth={7} strokeOpacity={0.6} />
        <polyline points={line.map(([a, c]) => `${a},${y(c)}`).join(" ")} fill="none" stroke={PALE} strokeWidth={3} data-testid="pr-profile" />
        {typeof d.dew_c === "number" && d.dew_c > cold && d.dew_c < hot && <g><line x1={20} x2={880} y1={y(d.dew_c)} y2={y(d.dew_c)} stroke={LIGHT} strokeDasharray="4 6" /><text x={880} y={y(d.dew_c) - 6} textAnchor="end" fill={LIGHT}>{t("pr.h.dew_c")} {n3(d.dew_c)} °C</text></g>}
        {wet.map(([px, c]) => <g key={px} data-testid="pr-wet"><circle cx={px} cy={y(c)} r={13} fill={DARK} stroke={FIRE} strokeWidth={3} /><path d={`M ${px} ${y(c) - 7} q 9 11 0 13 q -9 -2 0 -13`} fill={LIGHT} /></g>)}
        <text x={20} y={y(hot) - 10} fill={PALE}>{n3(hot)} °C</text><text x={880} y={y(cold) + 24} textAnchor="end" fill={PALE}>{n3(cold)} °C</text>
      </svg>)}
      <p className="vx-ms-dim">{t(wet.length ? "pr.s.wet" : "pr.s.wall2")}</p>
    </div>
  );
}

export function BlanketStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), n = num(d.shields), drawn = Math.min(n, 40), hot = num(body.hot_c), cold = num(body.cold_c), thin = Math.max(3, 60 * Math.sqrt(num(d.flux) / num(d.bare)));
  return (
    <div className="vx-li-stack" data-testid="pr-blanket">
      {figure(t("pr.s.blanket"), <svg viewBox="0 0 900 330" role="img" aria-label={t("pr.s.blanket")}>
        <rect x={70} y={30} width={40} height={260} fill={rgb(0.75)} /><rect x={790} y={30} width={40} height={260} fill={rgb(0.15)} stroke={GOLD} />
        {Array.from({ length: drawn }, (_, i) => { const x = 110 + (680 * (i + 1)) / (drawn + 1); return <path key={i} d={`M ${x} 30 ${Array.from({ length: 13 }, (_, k) => `q ${k % 2 ? 4 : -4} 10 0 20`).join(" ")}`} fill="none" stroke={LIGHT} strokeOpacity={0.9 - (0.5 * i) / drawn} strokeWidth={2} />; })}
        <path d={`M 130 ${160 - thin / 2} H 740 v ${-thin / 2} L ${740 + thin + 6} 160 L 740 ${160 + thin} v ${-thin / 2} H 130 Z`} fill={FIRE} fillOpacity={0.55} />
        <text x={90} y={318} textAnchor="middle" fill={PALE}>{n3(hot)} °C</text><text x={810} y={318} textAnchor="middle" fill={PALE}>{n3(cold)} °C</text>
        <text x={450} y={318} textAnchor="middle" fill={PALE}>{n3(num(d.flux))} W/m²</text>
      </svg>)}
      <Bars rows={[["pr.b.bare", num(d.bare), num(d.bare), "W/m²"], ["pr.b.foils", num(d.flux), num(d.bare), "W/m²"]]} />
    </div>
  );
}

export function SpacingStage({ d }: { d: Data }) {
  const { t } = useI18n(), clear = num(d.clearance_mm), creep = num(d.creepage_mm), slot = Math.max(0, (creep - clear) / 2), k = Math.min(420 / clear, 150 / Math.max(slot, 0.01)), gap = clear * k, deep = slot * k, x0 = 450 - gap / 2, x1 = 450 + gap / 2;
  const half = Math.min(gap / 2 - 4, Math.max(8, gap * 0.22)), s0 = 450 - half, s1 = 450 + half, y = 150;
  return (
    <div className="vx-li-stack" data-testid="pr-spacing">
      {figure(t("pr.s.spacing"), <svg viewBox="0 0 900 390" role="img" aria-label={t("pr.s.spacing")}>
        <path d={`M 60 ${y} H ${deep ? `${s0} v ${deep} H ${s1} v ${-deep} H` : ""} 840 V ${y + Math.max(110, deep + 50)} H 60 Z`} fill={BROWN} fillOpacity={0.55} stroke={GOLD} />
        <rect x={Math.max(80, x0 - 170)} y={y - 26} width={x0 - Math.max(80, x0 - 170)} height={26} fill={LIGHT} /><rect x={x1} y={y - 26} width={Math.min(820, x1 + 170) - x1} height={26} fill={LIGHT} />
        <line x1={x0} x2={x1} y1={y - 40} y2={y - 40} stroke={FIRE} strokeWidth={3} /><path d={`M ${x0} ${y - 48} v 16 M ${x1} ${y - 48} v 16`} stroke={FIRE} strokeWidth={3} />
        <text x={450} y={y - 56} textAnchor="middle" fill={FIRE}>{t("pr.h.clearance_mm")} {n3(clear)} mm</text>
        <path d={`M ${x0} ${y + 3} H ${deep ? `${s0 - 3} v ${deep} H ${s1 + 3} v ${-deep} H` : ""} ${x1}`} fill="none" stroke={PALE} strokeWidth={4} strokeDasharray="9 5" data-testid="pr-creep" />
        <text x={450} y={y + Math.max(110, deep + 50) + 28} textAnchor="middle" fill={PALE}>{t("pr.h.creepage_mm")} {n3(creep)} mm</text>
      </svg>)}
      <p className="vx-ms-dim">{t(deep ? "pr.s.slot" : "pr.s.flat")}</p>
    </div>
  );
}

export function SealStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), depth = num(d.depth_mm), width = num(d.width_mm), gap = num(d.gap_mm), cord = num(d.thin_cord), k = Math.min(520 / width, 200 / depth), h = depth + gap, wrong = d.wrong as string[];
  // the squeezed cord keeps its area: flat where it touches, round at the sides
  const flat = Math.max(0, (Math.PI * (cord * cord - h * h)) / 4 / h), x0 = 450 - (width * k) / 2, y0 = 120, r = Math.min(h, cord) / 2, tall = Math.min(h, cord), push = Math.max(0, width - flat - tall) * (num(body.bar) > 0 ? 1 : 0.5), left = x0 + push * k, top = y0 + (h - tall) * k;
  const states = d.states as Record<string, Data>;
  return (
    <div className="vx-li-stack" data-testid="pr-seal">
      {figure(t(`pr.s.seal_${String(body.kind)}` as MessageKey), <svg viewBox="0 0 900 390" role="img" aria-label={t("pr.mode.seal")}>
        <rect x={60} y={y0 - 70} width={780} height={70} fill={BROWN} stroke={GOLD} />
        <path d={`M 60 ${y0 + gap * k} H ${x0} v ${depth * k} h ${width * k} v ${-depth * k} H 840 V 370 H 60 Z`} fill={BROWN} fillOpacity={0.7} stroke={GOLD} />
        <rect x={left} y={top} width={(flat + tall) * k} height={tall * k} rx={r * k} fill={DARK} stroke={wrong.length ? FIRE : LIGHT} strokeWidth={3} data-testid="pr-ring" />
        <circle cx={left + ((flat + tall) * k) / 2} cy={top + (tall * k) / 2} r={(cord * k) / 2} fill="none" stroke={PALE} strokeDasharray="5 5" strokeOpacity={0.7} />
        {num(body.bar) > 0 && <><path d={`M 80 ${y0 + (gap * k) / 2 + 1} H ${x0 - 12} m -12 -8 l 12 8 l -12 8`} fill="none" stroke={FIRE} strokeWidth={3} /><text x={80} y={y0 + gap * k + 28} fill={PALE}>{n3(num(body.bar))} bar</text></>}
        <text x={450} y={y0 + (gap + depth) * k + 26} textAnchor="middle" fill={PALE}>{n3(width)} × {n3(depth)} mm</text>
      </svg>)}
      <table className="vx-fz-table"><thead><tr><th>{t("pr.t.state")}</th><th>{t("pr.h.squeeze")}</th><th>{t("pr.h.fill")}</th><th>{t("pr.t.cord")}</th></tr></thead>
        <tbody>{["cold", "room", "hot"].map((s) => <tr key={s}><td>{t(`pr.t.${s}` as MessageKey)}</td><td dir="ltr">{n3(100 * num(states[s]!.squeeze))} %</td><td dir="ltr">{n3(100 * num(states[s]!.fill))} %</td><td dir="ltr">{n3(num(states[s]!.cord))} mm</td></tr>)}</tbody></table>
      {wrong.length > 0 && <ul className="vx-pr-wrong" data-testid="pr-wrong">{wrong.map((w) => <li key={w}>{t(`pr.w.${w}` as MessageKey)}</li>)}</ul>}
    </div>
  );
}

export function GasketStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), n = num(body.screws), size = d.thread === null ? 64 : num(d.thread), hole = (num(body.outer_mm) + 2 * size) / 2, k = 150 / (hole + 1.6 * size), at = (i: number) => (2 * Math.PI * (i + 0.5)) / n;
  return (
    <div className="vx-li-stack" data-testid="pr-gasket">
      {figure(t("pr.s.gasket"), <svg viewBox="0 0 900 340" role="img" aria-label={t("pr.s.gasket")}>
        <circle cx={300} cy={168} r={150} fill={BROWN} fillOpacity={0.6} stroke={GOLD} />
        <circle cx={300} cy={168} r={(num(body.outer_mm) / 2) * k} fill={LIGHT} fillOpacity={0.8} />
        <circle cx={300} cy={168} r={(num(d.mean_mm) / 2) * k} fill="none" stroke={DARK} strokeDasharray="4 4" />
        <circle cx={300} cy={168} r={(num(body.inner_mm) / 2) * k} fill={DARK} stroke={GOLD} />
        <text x={300} y={174} textAnchor="middle" fill={PALE}>{n3(num(body.bar))} bar</text>
        {Array.from({ length: n }, (_, i) => <circle key={i} cx={300 + hole * k * Math.cos(at(i))} cy={168 + hole * k * Math.sin(at(i))} r={Math.max(2.5, (size / 2) * k)} fill={PALE} stroke={d.thread === null ? FIRE : DARK} strokeWidth={2} data-testid="pr-screw" />)}
        <text x={700} y={150} textAnchor="middle" fill={LIGHT} style={{ fontSize: 48 }}>{n} × {d.thread === null ? "> M64" : `M${size}`}</text>
        <text x={700} y={190} textAnchor="middle" fill={PALE}>{n3(num(d.each_n))} N</text>
      </svg>)}
      <Bars rows={(["seat_n", "lift_n", "grip_n"] as const).map((x) => [`pr.h.${x}`, num(d[x]), num(d.need_n), "N"])} />
    </div>
  );
}

export function EnclosureStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), L = num(body.length_mm), W = num(body.width_mm), F = num(body.flange_mm), k = Math.min(560 / (L + 2 * F), 270 / (W + 2 * F)), w = (L + F) * k, h = (W + F) * k, x0 = 330 - w / 2, y0 = 165 - h / 2, n = Math.max(1, num(d.count));
  const at = (s: number): [number, number] => (s < w ? [x0 + s, y0] : s < w + h ? [x0 + w, y0 + s - w] : s < 2 * w + h ? [x0 + 2 * w + h - s, y0 + h] : [x0, y0 + 2 * (w + h) - s]);
  return (
    <div className="vx-li-stack" data-testid="pr-enclosure">
      {figure(t("pr.s.enclosure"), <svg viewBox="0 0 900 340" role="img" aria-label={t("pr.s.enclosure")}>
        <rect x={x0 - (F * k) / 2} y={y0 - (F * k) / 2} width={w + F * k} height={h + F * k} rx={10} fill={BROWN} fillOpacity={0.6} stroke={GOLD} />
        <rect x={x0 + (F * k) / 2} y={y0 + (F * k) / 2} width={w - F * k} height={h - F * k} fill={DARK} stroke={d.tight ? LIGHT : FIRE} strokeWidth={5} />
        {n <= 200 && Array.from({ length: n }, (_, i) => { const [x, y] = at((2 * (w + h) * (i + 0.5)) / n); return <circle key={i} cx={x} cy={y} r={Math.min(9, Math.max(3, F * k * 0.28))} fill={PALE} stroke={DARK} data-testid="pr-screw" />; })}
        <text x={330} y={172} textAnchor="middle" fill={PALE}>{n3(L)} × {n3(W)} mm</text>
        <text x={760} y={120} textAnchor="middle" fill={LIGHT} style={{ fontSize: 64 }}>{String(d.code)}</text>
        <text x={760} y={170} textAnchor="middle" fill={PALE}>{t(`pr.ip.s${String(body.solid)}` as MessageKey)}</text>
        <text x={760} y={200} textAnchor="middle" fill={PALE}>{t(`pr.ip.w${String(body.water)}` as MessageKey)}</text>
      </svg>)}
      <p className="vx-ms-dim">{t("pr.s.enclosure2")}</p>
    </div>
  );
}
