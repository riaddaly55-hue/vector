/** Drawings of the materials test lab: curves, threads, joints and plans from the calculated values. */
import { type ReactNode } from "react";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { heat } from "../lighting/stages";
import { along } from "../protection/spec";
import { Bars, Player } from "../protection/stages";
import { list, type Data } from "../sensors/spec";
import { Graph, n3, type Trace } from "./Graph";

type Props = { d: Data; body: Data };
const num = (v: unknown) => Number(v), rows = (v: unknown) => (v ?? []) as Data[], nums = (v: unknown) => (v ?? []) as number[];
const GOLD = "#dca43c", LIGHT = "#ffd27a", FIRE = "#ff8a3c", PALE = "#fff0cc", DARK = "#14100b", BROWN = "#6b4a1c";
const rgb = (v: number) => { const [r, g, b] = heat(v); return `rgb(${r} ${g} ${b})`; };
const figure = (title: string, body: ReactNode) => <figure><figcaption>{title}</figcaption>{body}</figure>;
const maybe = (v: unknown, unit = "") => (typeof v === "number" ? `${n3(v)}${unit}` : "–");
const useWord = () => { const { t } = useI18n(); return (k: string) => t(`tl.${k}` as MessageKey); };

function Table({ heads, lines, id }: { heads: string[]; lines: (string | number)[][]; id: string }) {
  return <div className="vx-tl-scroll"><table className="vx-fz-table" data-testid={id}><thead><tr>{heads.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
    <tbody>{lines.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}><bdi dir={/\d/.test(String(c)) ? "ltr" : "auto"}>{c}</bdi></td>)}</tr>)}</tbody></table></div>;
}

/** The broken test piece as the curve says it failed. */
function Piece({ kind, strain }: { kind: string; strain: number }) {
  const long = 150 * Math.min(1.9, 1 + strain * (kind === "brittle" ? 1 : 0.6)), neck = { brittle: 0, ductile: 3, necked: 11, drawn: 13, rubber: 6 }[kind] ?? 0, gap = kind === "rubber" ? 26 : 14;
  const half = (s: 1 | -1) => {
    const x = (v: number) => 450 + s * v, e = gap / 2, thin = kind === "drawn" || kind === "rubber";
    return `M ${x(e + (kind === "brittle" ? 0 : 3))} ${30 + neck} ${thin ? `L ${x(long - 40)} ${30 + neck}` : `Q ${x(e + 26)} ${30 + neck} ${x(e + 48)} 30`} L ${x(long)} 30 Q ${x(long + 14)} 28 ${x(long + 18)} 12 H ${x(long + 70)} V 78 H ${x(long + 18)} Q ${x(long + 14)} 62 ${x(long)} 60 ${thin ? `L ${x(long - 40)} ${60 - neck}` : `L ${x(e + 48)} 60 Q ${x(e + 26)} ${60 - neck}`} ${thin ? "L" : ""} ${x(e)} ${60 - neck} Z`;
  };
  return <svg viewBox="0 0 900 90" aria-hidden data-testid="tl-piece" data-kind={kind}><path d={half(1)} fill={BROWN} stroke={GOLD} /><path d={half(-1)} fill={BROWN} stroke={GOLD} /></svg>;
}

export function TensileStage({ d }: Props) {
  const w = useWord(), all = rows(d.curves), each = rows(d.specimens), line = d.line as Data, e = num(line.e), last = all[all.length - 1]!;
  const traces: Trace[] = all.slice(0, 8).map((c) => ({ name: String(c.name), x: nums(c.strain), y: nums(c.mpa) }));
  const top = Math.max(...nums(last.mpa)), one = all.length === 1, soft = d.kind === "rubber";
  const marks = one ? [
    { x: 100 * num(d.strength_strain), y: num(d.strength_mpa), label: `${n3(num(d.strength_mpa))} MPa` },
    ...(typeof d.yield_mpa === "number" ? [{ x: 100 * num(d.yield_strain), y: num(d.yield_mpa), label: w("h.yield_mpa"), under: true }] : typeof d.proof_mpa === "number" && !soft && d.kind !== "brittle" ? [{ x: 100 * (num(d.proof_mpa) / e + num(d.offset)), y: num(d.proof_mpa), label: `Rp ${n3(100 * num(d.offset))}`, under: true }] : []),
  ] : undefined;
  if (one && !soft) traces.push({ name: "E", x: [0, (100 * top * 0.9) / e], y: [0, top * 0.9] });
  return <div className="vx-li-stack" data-testid="tl-tensile">
    <Graph id="tl-graph" title={w("s.tensile")} x="%" y="MPa" traces={traces} marks={marks} zero />
    {figure(`${w("s.piece")}: ${w(`kind.${String(d.kind)}`)}`, <Piece kind={String(d.kind)} strain={num(d.break_strain)} />)}
    {!one && <Table id="tl-specimens" heads={[w("t.specimen"), "E MPa", "Rm MPa", "ε %", "MJ/m³", ""]} lines={each.map((r) => [String(r.name), n3(num(r.e_mpa)), n3(num(r.strength_mpa)), n3(100 * num(r.break_strain)), n3(num(r.tough_mj)), w(`kind.${String(r.kind)}`)])} />}
  </div>;
}

export function RheologyStage({ d }: Props) {
  const w = useWord(), temps = nums(d.temps), pts = d.points as Data, warm = pts.temp_c as number[] | null, lines = rows(d.lines);
  const traces: Trace[] = lines.slice(0, 8).map((l) => {
    const pick = nums(pts.rate).map((_, i) => i).filter((i) => !warm || Math.abs(warm[i]! - num(l.temp_c)) < 0.06);
    return { name: l.temp_c === null ? w("t.data") : `${n3(num(l.temp_c))} °C`, x: nums(l.rate), y: nums(l.pa_s), dots: pick.map((i) => [nums(pts.rate)[i]!, nums(pts.pa_s)[i]!]) };
  });
  const dots = (traces as (Trace & { dots: number[][] })[]).map((t) => ({ name: "", x: t.dots.map((q) => q[0]!), y: t.dots.map((q) => q[1]!) }));
  return <div className="vx-li-stack" data-testid="tl-rheology">
    <Graph id="tl-graph" title={`${w("s.rheology")}: ${w(`o.${String(d.law)}`)}`} x="1/s" y="Pa·s" logX logY traces={traces} points={dots} marks={[{ x: num(d.asked_rate), y: num(d.asked_pa_s), label: `${n3(num(d.asked_pa_s))} Pa·s${temps.length > 1 ? `, ${n3(num(d.asked_temp_c))} °C` : ""}` }]} />
    <Table id="tl-laws" heads={[w("t.law"), w("t.off"), w("t.worse")]} lines={rows(d.laws).map((l) => [w(`o.${String(l.key)}`), `${n3(100 * num(l.rms))} %`, n3(num(l.worse))])} />
  </div>;
}

export function ProcessStage({ d, body }: Props) {
  const w = useWord(), y = list(d, "profile.y"), v = list(d, "profile.m_s"), most = v[0]!, slit = body.shape === "slit";
  const pts = [...y.map((q, i) => [q, v[i]!] as const).reverse(), ...y.slice(1).map((q, i) => [-q, v[i + 1]!] as const)], X = (s: number) => 330 + (s / most) * 340, Y = (q: number) => 170 - q * 100;
  return <div className="vx-li-stack" data-testid="tl-process">
    {figure(w("s.process"), <svg viewBox="0 0 900 340" role="img" aria-label={w("s.process")}>
      <rect x={120} y={40} width={660} height={30} fill={BROWN} /><rect x={120} y={270} width={660} height={30} fill={BROWN} />
      <rect x={120} y={70} width={660} height={200} fill={rgb(0.3)} fillOpacity={0.5} />
      <path d={`M 330 ${Y(1)} ${pts.map(([q, s]) => `L ${X(s).toFixed(1)} ${Y(q).toFixed(1)}`).join(" ")} L 330 ${Y(-1)} Z`} fill={rgb(0.75)} fillOpacity={0.75} stroke={LIGHT} strokeWidth={2} data-testid="tl-profile" />
      {[-0.8, -0.4, 0, 0.4, 0.8].map((q) => { const i = Math.round(Math.abs(q) * (y.length - 1)), x = X(v[i]!); return <path key={q} d={`M 330 ${Y(q)} H ${x - 2} m -9 -5 l 9 5 l -9 5`} fill="none" stroke={DARK} strokeWidth={2} />; })}
      <text x={X(most) + 12} y={175} fill={PALE}>{n3(most)} m/s</text>
      <text x={135} y={165} fill={PALE}>{n3(num(d.bar))} bar</text><path d="M 135 180 H 220 m -10 -6 l 10 6 l -10 6" stroke={FIRE} strokeWidth={3} fill="none" />
      <text x={792} y={175} fill={PALE}>0 bar</text>
      <text x={450} y={326} textAnchor="middle" fill={LIGHT}>{slit ? `${n3(num(body.width_mm))} × ` : "Ø "}{n3(num(body.size_mm))} mm, {n3(num(body.length_mm))} mm</text>
    </svg>)}
    <Graph id="tl-graph" title={w("s.curve")} x="1/s" y="Pa·s" logX logY traces={[{ name: String(d.name), x: list(d, "curve.rate"), y: list(d, "curve.pa_s") }]} marks={[{ x: num(d.wall_rate), y: num(d.wall_pa_s), label: w("t.wall") }]} />
  </div>;
}

export function MeltSpinStage({ d, body }: Props) {
  const w = useWord(), m = list(d, "line.m"), um = list(d, "line.um"), c = list(d, "line.c"), end = m[m.length - 1]!, hot = c[0]!, cold = num(body.air_c), wide = (u: number) => 3 + 46 * Math.sqrt(u / um[0]!);
  const X = (s: number) => 90 + (s / end) * 700, solid = d.freeze_m === null ? null : num(d.freeze_m);
  return <div className="vx-li-stack" data-testid="tl-melt_spin">
    {figure(w("s.melt_spin"), <svg viewBox="0 0 900 330" role="img" aria-label={w("s.melt_spin")}>
      <path d="M 20 70 H 74 L 90 126 V 174 L 74 230 H 20 Z" fill={BROWN} stroke={GOLD} />
      {m.slice(1).map((s, i) => { const a = wide(um[i]!), b = wide(um[i + 1]!); return <path key={i} d={`M ${X(m[i]!)} ${150 - a / 2} L ${X(s) + 0.6} ${150 - b / 2} V ${150 + b / 2} L ${X(m[i]!)} ${150 + a / 2} Z`} fill={rgb(0.15 + 0.85 * ((c[i]! - cold) / (hot - cold)))} />; })}
      {[0.12, 0.3, 0.5, 0.7].map((k) => <path key={k} d={`M ${90 + 700 * k} 285 V 215 m -6 10 l 6 -10 l 6 10`} stroke={GOLD} strokeOpacity={0.6} fill="none" />)}
      {solid !== null && <g data-testid="tl-freeze"><line x1={X(solid)} x2={X(solid)} y1={60} y2={205} stroke={FIRE} strokeDasharray="6 4" /><text x={X(solid) + 8} y={72} fill={PALE}>{n3(num(d.freeze_c))} °C, {n3(solid)} m</text></g>}
      <circle cx={835} cy={150} r={46} fill={DARK} stroke={GOLD} strokeWidth={3} /><circle cx={835} cy={150} r={8} fill={GOLD} />
      <text x={90} y={40} fill={LIGHT}>{n3(num(d.melt_c))} °C, {n3(um[0]!)} µm</text><text x={880} y={230} textAnchor="end" fill={LIGHT}>{n3(num(d.d_um))} µm, {n3(num(body.speed_m_min))} m/min</text>
      <text x={450} y={315} textAnchor="middle" fill={PALE}>{w("s.not_scale")}</text>
    </svg>)}
    <Graph id="tl-graph" title={w("s.diameter")} x="m" y="µm" logY traces={[{ name: "", x: m, y: um }]} marks={solid === null ? undefined : [{ x: solid, label: w("t.solid") }]} />
  </div>;
}

export function DrySpinStage({ d }: Props) {
  const w = useWord(), s = list(d, "line.s"), core = list(d, "line.core"), skin = list(d, "line.skin"), um = list(d, "line.um"), c = list(d, "line.c"), end = s[s.length - 1]!, top = core[0]!;
  const tone = (v: number) => rgb(0.95 - 0.75 * Math.min(1, v / top));
  return <div className="vx-li-stack" data-testid="tl-dry_spin">
    <Player end={end} rest={end * 0.25} unit="s">{(now) => {
      const r = 120 * (along(s, um, now) / um[0]!), a = along(s, core, now), b = along(s, skin, now);
      return figure(w("s.dry_spin"), <svg viewBox="0 0 900 330" role="img" aria-label={w("s.dry_spin")}>
        <defs><radialGradient id="tl-wet"><stop offset="0" stopColor={tone(a)} /><stop offset="0.55" stopColor={tone(a * 0.75 + b * 0.25)} /><stop offset="1" stopColor={tone(b)} /></radialGradient></defs>
        <circle cx={210} cy={165} r={120} fill="none" stroke={GOLD} strokeDasharray="5 5" /><circle cx={210} cy={165} r={r} fill="url(#tl-wet)" stroke={LIGHT} data-testid="tl-thread" />
        <text x={420} y={90} fill={PALE}>{w("c.core")}: {n3(100 * a)} %</text><text x={420} y={125} fill={PALE}>{w("c.skin")}: {n3(100 * b)} %</text>
        <text x={420} y={160} fill={PALE}>{n3(along(s, um, now))} µm</text><text x={420} y={195} fill={PALE}>{n3(along(s, c, now))} °C</text><text x={420} y={230} fill={PALE}>{n3((num(d.line && list(d, "line.m")[s.length - 1]) * now) / end)} m</text>
      </svg>);
    }}</Player>
  </div>;
}

export function PeelStage({ d }: Props) {
  const w = useWord(), all = rows(d.curves), each = rows(d.specimens);
  return <div className="vx-li-stack" data-testid="tl-peel">
    <Graph id="tl-graph" title={w("s.peel")} x="mm" y="N" zero traces={all.slice(0, 8).map((c) => ({ name: String(c.name), x: nums(c.mm), y: nums(c.n) }))} band={all.length === 1 ? [num(d.used_from), num(d.used_to)] : undefined} marks={[{ y: num(d.mean_n), label: `${n3(num(d.mean_n))} N` }]} />
    {all.length > 1 ? <Table id="tl-specimens" heads={[w("t.specimen"), "N/mm", "J/m²", w("t.range")]} lines={each.map((r) => [String(r.name), n3(num(r.n_mm)), n3(num(r.g_j_m2)), `${n3(num(r.least_n))} – ${n3(num(r.most_n))} N`])} /> : <p className="vx-ms-dim">{w(d.sticks ? "s.sticks" : "s.steady")}</p>}
  </div>;
}

export function LapStage({ d, body }: Props) {
  const w = useWord(), mm = list(d, "along.mm"), shear = list(d, "along.shear"), peel = list(d, "along.peel"), over = num(body.overlap_mm), k = Math.min(300 / over, 40), a = 450 - (over * k) / 2, b = 450 + (over * k) / 2;
  const thick = (v: unknown) => Math.max(14, Math.min(46, num(v) * 14)), t1 = thick(body.t1_mm), t2 = thick(body.t2_mm), both = body.double === true, y = 130, line = 12, top = Math.max(...shear.map(Math.abs));
  const cells = (yy: number) => mm.slice(1).map((x, i) => <rect key={i} x={a + mm[i]! * k} y={yy} width={(x - mm[i]!) * k + 0.6} height={line} fill={rgb(0.12 + 0.88 * (Math.abs(shear[i]!) / top))} />);
  return <div className="vx-li-stack" data-testid="tl-lap">
    {figure(w("s.lap"), <svg viewBox="0 0 900 270" role="img" aria-label={w("s.lap")}>
      <rect x={60} y={y - t1} width={b - 60} height={t1} fill={BROWN} stroke={GOLD} />{cells(y)}
      <rect x={a} y={y + line} width={840 - a} height={t2} fill={BROWN} stroke={GOLD} />
      {both && <>{cells(y + line + t2)}<rect x={60} y={y + 2 * line + t2} width={b - 60} height={t1} fill={BROWN} stroke={GOLD} /></>}
      <path d={`M 50 ${y - t1 / 2} H 14 m 9 -6 l -9 6 l 9 6`} stroke={FIRE} strokeWidth={3} fill="none" /><path d={`M 850 ${y + line + t2 / 2} H 888 m -9 -6 l 9 6 l -9 6`} stroke={FIRE} strokeWidth={3} fill="none" />
      <text x={450} y={40} textAnchor="middle" fill={PALE}>{n3(over)} × {n3(num(body.width_mm))} mm, {n3(num(body.load_n))} N</text>
      <text x={450} y={255} textAnchor="middle" fill={LIGHT}>{w(`s.weak_${String(d.weak)}`)}: {n3(num(d.holds_n))} N</text>
    </svg>)}
    <Graph id="tl-graph" title={w("s.along")} x="mm" y="MPa" traces={[{ name: w("t.shear"), x: mm, y: shear }, ...(both ? [] : [{ name: w("t.peel"), x: mm, y: peel }])]} />
    <Bars rows={[["tl.h.shear_mpa", num(d.shear_mpa), num(d.limit_shear), "MPa"], ...(both ? [] : [["tl.h.peel_mpa", num(d.peel_mpa), num(d.limit_peel), "MPa"] as [string, number, number, string]])]} />
  </div>;
}

export function AgeingStage({ d, body }: Props) {
  const w = useWord(), all = rows(d.curves), lives = nums(d.lives_h), levels = nums(d.levels);
  return <div className="vx-li-stack" data-testid="tl-ageing">
    <Graph id="tl-graph" title={w("s.ageing")} x="h" y="" zero traces={all.slice(0, 8).map((c) => ({ name: `${n3(num(c.temp_c))} °C`, x: nums(c.line_h), y: nums(c.line) }))} points={all.slice(0, 8).map((c) => ({ name: "", x: nums(c.h), y: nums(c.share) }))} marks={[{ y: num(d.limit), label: w("t.worn") }]} />
    <Graph id="tl-life" title={w("s.life")} x="°C" y="h" logY traces={[{ name: "", x: list(d, "arrhenius.c"), y: list(d, "arrhenius.log_h").map((v) => 10 ** v) }]} points={[{ name: "", x: levels, y: lives }]}
      marks={[{ x: num(body.use_c), y: num(d.life_h), label: `${n3(num(d.life_h))} h` }]} range={typeof d.low_h === "number" ? [num(body.use_c), num(d.low_h), num(d.high_h)] : undefined} />
  </div>;
}

export function RelaxStage({ d }: Props) {
  const w = useWord();
  return <div className="vx-li-stack" data-testid="tl-relax">
    <Graph id="tl-graph" title={w("s.relax")} x="s" y="MPa" logX traces={[{ name: "", x: list(d, "line.log_s").map((v) => 10 ** v), y: list(d, "line.mpa") }]} points={[{ name: "", x: list(d, "points.log_s").map((v) => 10 ** v), y: list(d, "points.mpa") }]} zero />
    <Table id="tl-parts" heads={["τ s", "E MPa"]} lines={[...nums(d.tau_s).map((t, i) => [n3(t), n3(nums(d.parts_mpa)[i]!)]), ["∞", n3(num(d.rest_mpa))]]} />
  </div>;
}

const save = (text: string, name: string) => {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" })), a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

export function PlanStage({ d }: Props) {
  const w = useWord(), f = rows(d.factors), x = d.coded as number[][], sheet = rows(d.sheet), three = f.length > 2;
  // the first three factors as a cube, seen from the side
  const at = (p: number[]) => [340 + 105 * p[0]! + (three ? 62 * p[2]! : 0), 178 - 88 * (p[1] ?? 0) - (three ? 40 * p[2]! : 0)] as const;
  const corners = three ? [[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]] : [[-1, -1], [1, -1], [1, 1], [-1, 1]];
  const edges = three ? [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]] : [[0, 1], [1, 2], [2, 3], [3, 0]];
  const name = (i: number) => (f[i] ? `${String(f[i]!.name)}${f[i]!.unit ? ` (${String(f[i]!.unit)})` : ""}` : "");
  return <div className="vx-li-stack" data-testid="tl-plan">
    {figure(w("s.plan"), <svg viewBox="0 0 900 340" role="img" aria-label={w("s.plan")}>
      {edges.map(([a, b], i) => { const p = at(corners[a!]!), q = at(corners[b!]!); return <line key={i} x1={p[0]} y1={p[1]} x2={q[0]} y2={q[1]} stroke={BROWN} />; })}
      {x.map((p, i) => { const q = at(p); return <g key={i}><circle cx={q[0]} cy={q[1]} r={9} fill={DARK} stroke={LIGHT} strokeWidth={2} /><text x={q[0] + 13} y={q[1] - 9} fill={PALE}>{f.length < 4 && x.findIndex((o) => String(o) === String(p)) === i ? x.flatMap((o, k) => (String(o) === String(p) ? [k + 1] : [])).join(", ") : ""}</text></g>; })}
      <text x={three ? 278 : 340} y={332} textAnchor="middle" fill={GOLD}>{name(0)} →</text>{f[1] && <text x={three ? 152 : 210} y={three ? 215 : 180} textAnchor="end" fill={GOLD}>{name(1)} ↑</text>}{three && <text x={455} y={292} fill={GOLD}>{name(2)} ↗</text>}
      {[["total", "h.total"], ["settings", "h.settings"], ["repeats", "h.repeats"]].map(([k, label], i) => <g key={k}><text x={620} y={95 + 70 * i} fill={LIGHT} style={{ fontSize: 40 }}>{n3(num(d[k!]))}</text><text x={720} y={92 + 70 * i} fill={PALE}>{w(label!)}</text></g>)}
    </svg>)}
    <div className="vx-tl-file"><button type="button" className="vx-btn" data-testid="tl-save" onClick={() => save(String(d.csv), "plan.csv")}>{w("save")}</button></div>
    <Table id="tl-sheet" heads={[w("t.run"), w("t.block"), w("t.setting"), w("t.repeat"), ...f.map((_, i) => name(i)), String(d.response)]} lines={sheet.map((s) => [num(s.run), num(s.block), num(s.setting), num(s.repeat), ...nums(s.values), ""])} />
    <div className="vx-tl-steps" dir="ltr">
      <section><h4>{String(d.standard)}</h4><ol>{(d.steps as string[]).map((q) => <li key={q}>{q}</li>)}</ol></section>
      <section><h4>{w("t.record")}</h4><ul>{(d.record as string[]).map((q) => <li key={q}>{q}</li>)}</ul></section>
      <section><h4>{w("t.common")}</h4><ul>{(d.common as string[]).map((q) => <li key={q}>{q}</li>)}</ul></section>
      <section><h4>{w("t.danger")}</h4><ul>{(d.danger as string[]).map((q) => <li key={q}>{q}</li>)}</ul></section>
    </div>
  </div>;
}

export function CompareStage({ d }: Props) {
  const w = useWord(), g = rows(d.groups), all = g.flatMap((q) => nums(q.values)), lo = Math.min(...all, ...g.map((q) => num(q.low))), hi = Math.max(...all, ...g.map((q) => num(q.high))), Y = (v: number) => 300 - ((v - lo) / (hi - lo || 1)) * 250, step = 760 / g.length;
  const chance = rows(d.weibull);
  return <div className="vx-li-stack" data-testid="tl-compare">
    {figure(w("s.compare"), <svg viewBox="0 0 900 350" role="img" aria-label={w("s.compare")}>
      {[0, 0.25, 0.5, 0.75, 1].map((k) => { const v = lo + k * (hi - lo); return <g key={k}><line x1={80} x2={870} y1={Y(v)} y2={Y(v)} stroke={BROWN} strokeOpacity={0.5} /><text x={70} y={Y(v) + 5} textAnchor="end" fill={PALE}>{n3(v)}</text></g>; })}
      {g.map((q, i) => { const x = 90 + step * (i + 0.5); return <g key={i} data-testid="tl-group">
        {nums(q.values).map((v, j) => <circle key={j} cx={x - 26 + ((j * 7) % 21) - 10} cy={Y(v)} r={4} fill={GOLD} fillOpacity={0.75} />)}
        <line x1={x + 22} x2={x + 22} y1={Y(num(q.low))} y2={Y(num(q.high))} stroke={LIGHT} strokeWidth={3} /><circle cx={x + 22} cy={Y(num(q.mean))} r={7} fill={LIGHT} stroke={DARK} strokeWidth={2} />
        <text x={x + 36} y={Y(num(q.mean)) + 5} fill={PALE}>{n3(num(q.mean))}</text><text x={x} y={335} textAnchor="middle" fill={PALE}>{String(q.name).slice(0, Math.max(4, Math.floor(step / 9)))}</text></g>; })}
    </svg>)}
    <p className="vx-ms-dim">{w("s.interval")}</p>
    {rows(d.pairs).length > 0 && <Table id="tl-pairs" heads={[w("t.pair"), w("t.diff"), w("t.range95"), "p (Holm)", ""]} lines={rows(d.pairs).map((q) => [`${String(q.b)} − ${String(q.a)}`, n3(num(q.diff)), `${n3(num(q.low))} – ${n3(num(q.high))}`, num(q.holm) < 0.001 ? "< 0.001" : n3(num(q.holm)), w(num(q.holm) < 0.05 ? "t.real" : "t.unsure")])} />}
    {chance.length > 0 && <Graph id="tl-weibull" title={w("s.weibull")} x="" y="ln(−ln(1−F))" logX traces={chance.slice(0, 8).map((q) => { const m = num(q.m), k = num(q.scale), v = nums(q.mpa), a = v[0]! * 0.97, b = v[v.length - 1]! * 1.03; return { name: String(q.name), x: [a, b], y: [a, b].map((s) => m * Math.log(s / k)) }; })} points={chance.slice(0, 8).map((q) => ({ name: "", x: nums(q.mpa), y: nums(q.chance).map((p) => Math.log(-Math.log(1 - p))) }))} />}
  </div>;
}

export function EffectsStage({ d }: Props) {
  const w = useWord(), all = rows(d.rows).slice(0, 12), top = Math.max(...all.map((r) => Math.abs(num(r.effect)) + num(r.range))), X = (v: number) => 560 + (v / top) * 270, high = 44 + all.length * 34;
  const fit = nums(d.fit), real = nums(d.measured), ends = [Math.min(...fit, ...real), Math.max(...fit, ...real)];
  return <div className="vx-li-stack" data-testid="tl-effects">
    {figure(w("s.effects"), <svg viewBox={`0 0 900 ${high}`} role="img" aria-label={w("s.effects")}>
      <line x1={560} x2={560} y1={8} y2={high - 14} stroke={GOLD} />
      {all.map((r, i) => { const e = num(r.effect), q = num(r.range), sure = num(r.p) < 0.05, y = 28 + i * 34; return <g key={i} data-testid="tl-effect" data-sure={sure || undefined}>
        <text x={270} y={y + 5} textAnchor="end" fill={sure ? LIGHT : PALE}>{String(r.name)}</text><rect x={Math.min(560, X(e))} y={y - 8} width={Math.abs(X(e) - 560)} height={16} fill={sure ? FIRE : BROWN} />
        <path d={`M ${X(e - q)} ${y} H ${X(e + q)} M ${X(e - q)} ${y - 5} v 10 M ${X(e + q)} ${y - 5} v 10`} stroke={PALE} strokeWidth={1.5} /></g>; })}
    </svg>)}
    <p className="vx-ms-dim">{w("s.effects_note")}</p>
    <Graph id="tl-graph" title={w("s.fit")} x={w("t.calculated")} y={w("t.measured")} traces={[{ name: "", x: ends, y: ends }]} points={[{ name: "", x: fit, y: real }]} />
    <p className="vx-ms-dim" dir="ltr">{w("t.best")}: {Object.entries(d.best as Record<string, number>).map(([k, v]) => `${k} ${n3(v)}`).join(", ")} → {maybe(d.best_value)}{d.top ? <><br />{w("t.top")}: {Object.entries(d.top as Record<string, number>).map(([k, v]) => `${k} ${n3(v)}`).join(", ")} → {maybe(d.top_value)}</> : null}</p>
  </div>;
}
