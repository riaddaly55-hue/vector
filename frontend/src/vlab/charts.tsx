/** Pictures of the experiments: what matters, scatter, room to move, search and small formulas. */
import { useEffect, useState } from "react";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { Graph, n3 } from "../testlab/Graph";
import { lab } from "./api";
import { Surface } from "./Surface";
import type { Any } from "./setup";

const W = 900;
const useWord = () => { const { t } = useI18n(); return (k: string) => t(`vl.${k}` as MessageKey); };
const list = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);

/** The course of a model with rates; without rates its values as a table. */
export function ModelPicture({ d }: { d: Any }) {
  const w = useWord(), line = d.line as Record<string, number[]> | null, names = list<string>(d.names), units = (d.units ?? {}) as Record<string, string>;
  if (!line?.t) return <table className="vx-fz-table vx-vl-values" data-testid="vl-values"><thead><tr><th>{w("name")}</th><th>{w("value")}</th><th>{w("unit")}</th></tr></thead><tbody>{[...Object.keys(d.values ?? {}).map((k) => [k, d.values[k], true] as const), ...names.filter((k) => !(k in (d.values ?? {}))).map((k) => [k, d[k], false] as const)].map(([k, v, was]) => <tr key={k} data-given={was || undefined}><td dir="ltr">{k}</td><td dir="ltr">{typeof v === "number" ? n3(v) : "–"}</td><td dir="ltr">{units[k] ?? ""}</td></tr>)}</tbody></table>;
  // lines of very different size each get their own chart
  const kept = names.filter((k) => line[k]), size = (k: string) => Math.max(...line[k]!.map(Math.abs)) || 1, groups: string[][] = [];
  for (const k of kept) { const g = groups.find((q) => { const r = size(q[0]!) / size(k); return r < 8 && r > 1 / 8 && (units[q[0]!] ?? "") === (units[k] ?? ""); }); if (g) g.push(k); else groups.push([k]); }
  return <>{groups.slice(0, 3).map((g) => <Graph key={g.join()} id={`vl-line-${g[0]}`} title={g.join(", ")} x="t" y={units[g[0]!] ?? ""} traces={g.map((k) => ({ name: k, x: line.t!, y: line[k]! }))} zero={g.every((k) => Math.min(...line[k]!) >= 0)} />)}</>;
}

function Sensitivity({ r }: { r: Any }) {
  const w = useWord(), sobol = r.method === "sobol";
  return <>{list<Any>(r.tables).map((t) => {
    const rows = list<Any>(t.rows), top = Math.max(...rows.map((q) => (sobol ? Math.max(q.whole + q.whole_err, 0.05) : q.effect ?? 0)), 1e-300), L = 170, wide = W - L - 130, px = (v: number) => (Math.max(0, v) / top) * wide;
    return <figure key={t.output} className="vx-vl-bars" data-testid="vl-sense"><figcaption>{t.output}<span>{w(sobol ? "share" : "effect")}</span></figcaption>
      {t.still ? <p className="vx-ms-dim">{w("still")}</p> : <svg viewBox={`0 0 ${W} ${rows.length * 46 + 26}`} role="img" aria-label={t.output}>
        {rows.map((q, i) => { const y = i * 46 + 8, v = sobol ? q.whole : q.effect ?? 0; return <g key={q.factor}>
          <text x={L - 12} y={y + 20} textAnchor="end">{q.factor}</text>
          <rect x={L} y={y} width={px(v)} height={26} rx={3} className="whole" />{sobol && <rect x={L} y={y} width={px(q.alone)} height={26} rx={3} className="alone" />}
          {sobol && <path d={`M ${L + px(v - q.whole_err)} ${y + 13} H ${L + px(v + q.whole_err)}`} className="err" />}
          <text x={L + px(sobol ? v + q.whole_err : v) + 10} y={y + 20} className="v">{sobol ? `${Math.round(100 * Math.min(1, Math.max(0, v)))} %` : `${q.signed < 0 ? "−" : "+"}${n3(Math.abs(q.effect ?? 0))}`}</text></g>; })}
        {sobol && <g><rect x={L} y={rows.length * 46 + 10} width={14} height={9} className="alone" /><text x={L + 20} y={rows.length * 46 + 19} className="s">{w("alone")}</text><rect x={L + 170} y={rows.length * 46 + 10} width={14} height={9} className="whole" /><text x={L + 190} y={rows.length * 46 + 19} className="s">{w("together")}</text></g>}
      </svg>}</figure>;
  })}</>;
}

function Scatter({ r, outputs }: { r: Any; outputs: Any[] }) {
  const w = useWord();
  return <>{list<Any>(r.rows).map((q) => {
    const e = q.bars.edges as number[], c = q.bars.count as number[], o = outputs.find((x) => x.name === q.output) ?? {}, limits = [o.least, o.most].filter((v): v is number => typeof v === "number"), H = 300, B = 262, lo = Math.min(e[0]!, ...limits), hi = Math.max(e[e.length - 1]!, ...limits), px = (v: number) => 40 + ((v - lo) / (hi - lo || 1)) * (W - 80), top = Math.max(...c), out = (v: number) => (typeof o.most === "number" && v > o.most) || (typeof o.least === "number" && v < o.least);
    return <figure key={q.output} className="vx-vl-bars" data-testid="vl-scatter"><figcaption>{q.output}<span dir="ltr">{n3(q.mean)} ± {n3(q.sd)}{q.breaks !== undefined && ` · ${w("broken")} ${n3(100 * q.breaks)} %`}</span></figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={q.output}>
        {c.map((v, i) => <rect key={i} x={px(e[i]!) + 1} width={Math.max(1, px(e[i + 1]!) - px(e[i]!) - 2)} y={B - (v / top) * 225} height={(v / top) * 225} rx={2} className={out((e[i]! + e[i + 1]!) / 2) ? "bad" : "whole"} />)}
        <line x1={40} x2={W - 40} y1={B} y2={B} className="axis" />
        {[q.low, q.middle, q.high].map((v: number, i) => <g key={i}><line x1={px(v)} x2={px(v)} y1={B} y2={B + 8} className="axis" /><text x={px(v)} y={B + 25} textAnchor="middle">{n3(v)}</text></g>)}
        {limits.map((v) => <g key={v}><line x1={px(v)} x2={px(v)} y1={16} y2={B} className="limit" /><text x={px(v) - 6} y={26} textAnchor="end" className="v">{w("limit")} {n3(v)}</text></g>)}
      </svg>
      {q.cloud && <Graph id="vl-cloud" title={`${q.output}: ${w("strongest")}`} x={q.cloud.factor} y="" traces={[]} points={[{ name: q.output, x: q.cloud.x, y: q.cloud.y }]} marks={limits.map((v) => ({ y: v, label: n3(v) }))} />}</figure>;
  })}</>;
}

function Limits({ r, factors, outputs }: { r: Any; factors: Any[]; outputs: Any[] }) {
  const w = useWord(), rows = list<Any>(r.rows), L = 170, R = 40;
  const ways = rows.filter((q) => q.base > 0 && list(q.way).length > 2), one = outputs.find((o) => o.name === r.output) ?? {}, held = [one.least, one.most].filter((v): v is number => typeof v === "number");
  return <figure className="vx-vl-bars" data-testid="vl-limits"><figcaption>{w("room")}<span>{w("room_note")}</span></figcaption>
    <svg viewBox={`0 0 ${W} ${rows.length * 74 + 12}`} role="img" aria-label={w("room")}>{rows.map((q, i) => {
      const f = factors.find((x) => x.name === q.factor) ?? { low: 0, high: 1 }, px = (v: number) => L + ((v - f.low) / (f.high - f.low)) * (W - L - R), y = i * 74 + 30, a = q.down?.value ?? f.low, b = q.up?.value ?? f.high;
      return <g key={q.factor}><text x={L - 12} y={y + 15} textAnchor="end">{q.factor}</text><rect x={L} y={y} width={W - L - R} height={20} rx={3} className="floor" /><rect x={px(a)} y={y} width={Math.max(2, px(b) - px(a))} height={20} rx={3} className="whole" />
        <text x={L} y={y + 38} className="s">{n3(f.low)}</text><text x={W - R} y={y + 38} className="s" textAnchor="end">{n3(f.high)}</text>
        {q.down && <text x={px(a)} y={y + 38} textAnchor="middle" className="v">{n3(q.down.value)}</text>}{q.up && <text x={px(b)} y={y + 38} textAnchor="middle" className="v">{n3(q.up.value)}</text>}
        <line x1={px(q.base)} x2={px(q.base)} y1={y - 6} y2={y + 26} className="now" /><text x={px(q.base)} y={y - 10} textAnchor="middle" className="s">{w("now")} {n3(q.base)}</text></g>;
    })}</svg>
    {ways.length > 0 && <Graph id="vl-ways" title={`${r.output}: ${w("course_of")}`} x="×" y="" traces={ways.map((q) => ({ name: q.factor, x: q.way.map((p: number[]) => p[0]! / q.base), y: q.way.map((p: number[]) => p[1]!) }))} marks={held.map((v) => ({ y: v, label: n3(v) }))} />}</figure>;
}

function Best({ r, names, first }: { r: Any; names: string[]; first: string }) {
  const w = useWord(), tried = r.tried as { settings: number[][]; outputs: number[][]; kept: boolean[] }, h = list<number | null>(r.history).map((v, i) => [list<number>(r.steps)[i] ?? i + 1, v] as const).filter((q): q is readonly [number, number] => q[1] !== null);
  const kept = (yes: boolean) => ({ name: w(yes ? "kept" : "breaks"), x: tried.settings.filter((_, i) => tried.kept[i] === yes).map((s) => s[0]!), y: tried.outputs.filter((_, i) => tried.kept[i] === yes).map((s) => s[0]!) });
  return <>
    <Graph id="vl-tried" title={w("tried")} x={names[0] ?? ""} y={first} traces={[]} points={[kept(true), kept(false)]} marks={r.found ? [{ x: r.setting[names[0]!], y: r.outputs[first], label: w("best_is") }] : []} />
    {h.length > 1 && <Graph id="vl-history" title={w("history")} x={w(r.wide ? "runs" : "rounds")} y={first} logX={r.wide} traces={[{ name: first, x: h.map((q) => q[0]), y: h.map((q) => q[1]) }]} />}
  </>;
}

function Reduced({ r, factors }: { r: Any; factors: Any[] }) {
  const w = useWord();
  return <>{list<Any>(r.models).map((m) => {
    const lo = m.range[0] as number, hi = m.range[1] as number, c = m.chosen;
    const term = (k: number[]) => k.map((i) => factors[i]?.name ?? "").reduce<string[]>((a, n) => (a.length && a[a.length - 1] === n ? [...a.slice(0, -1), `${n}²`] : [...a, n]), []).join("·");
    return <div key={m.output}>{m.fitted && <Graph id="vl-fit" title={`${m.output}: ${w("formula")}`} x={w("full")} y={w("small")} traces={[{ name: "=", x: [lo, hi], y: [lo, hi] }]} points={[{ name: m.output, x: m.real, y: m.fitted }]} />}
      {list<number[]>(m.settings).length > 0 && factors.slice(0, 1).map((f, i) => <Graph key={f.name} id="vl-over" title={`${m.output}: ${w("full")}, ${f.name}`} x={f.name} y="" traces={[]} points={[{ name: f.name, x: m.settings.map((s: number[]) => s[i]!), y: m.real }]} />)}
      <p className="vx-vl-formula" dir="ltr">{c.kind === "power" ? <>{m.output} ≈ {n3(Math.exp(c.coef[0]))}{factors.map((f, i) => <span key={f.name}>·{f.name}<sup>{Number(c.coef[i + 1].toFixed(3))}</sup></span>)}</> : c.coef?.length ? <>{c.kind.endsWith("_log") ? "ln " : ""}{m.output} ≈ {(c.coef as number[]).map((v, i) => `${v < 0 ? "− " : i ? "+ " : ""}${n3(Math.abs(v))}${c.keys[i]?.length ? `·${term(c.keys[i])}` : ""}`).join(" ")}</> : w("smooth")}</p>
      {c.coef?.length > 0 && c.kind !== "power" && <p className="vx-ms-dim">{w("scaled")}</p>}</div>;
  })}</>;
}

/** How a model with rates runs at the lowest, the middle and the highest value of the factor that matters most. */
function Courses({ d }: { d: Any }) {
  const w = useWord(), [got, setGot] = useState<{ v: number; line: Record<string, number[]> }[]>([]), factors = list<Any>(d.factors), model = String(d.model ?? ""), out = String(list<Any>(d.outputs)[0]?.name ?? "").replace(/\.(most|least)$/, "");
  const sense = list<Any>((d.result as Any)?.tables)[0]?.rows?.[0]?.factor as string | undefined, f = factors.find((x) => x.name === sense) ?? factors[0];
  useEffect(() => {
    let live = true;
    if (!f || !/dt\s*=/.test(model)) return;
    const at = [f.low, (f.low + f.high) / 2, f.high] as number[];
    void Promise.all(at.map((v) => lab("model", { model, end: d.end, values: { [f.name]: v } }).then((r) => ({ v, line: r.data.line as Record<string, number[]> })))).then((x) => { if (live) setGot(x.filter((q) => q.line?.[out])); }).catch(() => undefined);
    return () => { live = false; };
  }, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!got.length) return null;
  return <Graph id="vl-courses" title={`${out}: ${w("courses")} ${f!.name}`} x="t" y="" traces={got.map((q) => ({ name: `${f!.name} ${n3(q.v)}`, x: q.line.t!, y: q.line[out]! }))} />;
}

export function StudyPicture({ d }: { d: Any }) { return <><Study d={d} />{d.kind !== "map" && d.kind !== "best" && <Courses d={d} />}</>; }
function Study({ d }: { d: Any }) {
  const w = useWord();
  const r = (d.result ?? {}) as Any, factors = list<Any>(d.factors), outputs = list<Any>(d.outputs), one = outputs[0] ?? {};
  switch (d.kind) {
    case "map": return <>{outputs.slice(0, 2).map((o) => <Surface key={o.name} x={r.x} y={r.y} z={r.z[o.name]} names={[factors[0]?.name, factors[1]?.name]} unit="" faded={w("faded")} most={o.most ?? undefined} title={o.name} />)}</>;
    case "sweep": return <>{outputs.slice(0, 3).map((o) => <Graph key={o.name} id="vl-sweep" title={o.name} x={factors[0]?.name} y="" traces={[{ name: o.name, x: r.x, y: list<number | null>(r.y?.[o.name]).map((v) => v ?? NaN) }]} logX={factors[0]?.log} marks={[...(typeof o.most === "number" ? [{ y: o.most, label: `≤ ${n3(o.most)}` }] : []), ...(typeof o.least === "number" ? [{ y: o.least, label: `≥ ${n3(o.least)}` }] : [])]} />)}</>;
    case "sensitivity": return <Sensitivity r={r} />;
    case "scatter": return <Scatter r={r} outputs={outputs} />;
    case "limits": return <Limits r={r} factors={factors} outputs={outputs} />;
    case "best": return <Best r={r} names={factors.map((f) => f.name)} first={one.name} />;
    default: return <Reduced r={r} factors={factors} />;
  }
}

/** Every error against what is allowed for it: the middle is the reference, the edges the tolerance. */
export function ErrorBar({ off, room, bad }: { off: number; room: number; bad: boolean }) {
  const q = Math.max(-1.15, Math.min(1.15, off / room));
  return <svg viewBox="0 0 120 14" className="vx-vl-error" data-bad={bad || undefined} aria-hidden><rect x={10} y={3} width={100} height={8} className="floor" /><line x1={60} x2={60} y1={0} y2={14} className="axis" /><circle cx={60 + 50 * q} cy={7} r={4} /></svg>;
}
