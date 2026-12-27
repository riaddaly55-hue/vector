/** Test data beside a calculation: the table, what its columns are, values to fit; measured points on the calculated line. */
import { useCallback, useEffect, useRef, useState } from "react";
import { Graph, n3, type Trace } from "../testlab/Graph";
import { lab, say } from "./api";
import { choices, headings, trial, TRIALS, type Trial } from "./compare";
import { known, type Any, type Run, type Setup } from "./setup";

type Word = (k: string) => string;
const VERDICTS = ["agrees", "differs", "pattern", "offset", "unknown"] as const;

export function Compare({ w, trialOf, setTrial, run, setRun }: { w: Word; trialOf: Trial; setTrial: (t: Trial) => void; run: Run | null; setRun: (r: Run) => void }) {
  const t = trialOf, [example, setExample] = useState("boiling"), [busy, setBusy] = useState(false), [error, setError] = useState<string | null>(null), live = useRef(true), last = useRef(0), file = useRef<HTMLInputElement>(null);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  const go = useCallback(async (x: Trial) => {
    const id = ++last.current, mine = () => live.current && id === last.current;
    setError(null); setBusy(true);
    try { const r = await lab("compare", trial(x)); if (mine()) setRun(r); } catch (e) { if (mine()) setError(say(e)); } finally { if (mine()) setBusy(false); }
  }, [setRun]);
  useEffect(() => { if (!run) void go(t); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const put = (x: Partial<Trial>) => setTrial({ ...t, ...x }), values = Object.keys(known(t as unknown as Setup)), heads = headings(t.csv), found = run && run.data.target === (t.tool || "model") ? [String(run.data.result)] : [], can = choices(t, values, found), used = new Set(Object.values(t.names));
  const bare = (h: string) => h.replace(/[[(].*/, "").trim(), measured = (k: string) => used.has(k) || heads.some((h) => bare(h) === k && !t.names[h]);
  const read = (f: File | undefined) => { if (!f) return; if (f.size > 200_000) { setError(w("too_big")); return; } void f.text().then((csv) => { if (live.current) setTrial({ ...t, csv, names: {}, source: "" }); }); };
  return <>
    <aside className="vx-ms-side">
      <form className="vx-fl-form vx-vl-form" onSubmit={(e) => { e.preventDefault(); void go(t); }}>
        <label className="wide"><span>{w("example")}</span><select value={example} data-testid="vl-trial" onChange={(e) => { const x = TRIALS[e.target.value]!; setExample(e.target.value); setTrial(x); void go(x); }}>{Object.keys(TRIALS).map((k) => <option key={k} value={k}>{w(`c.${k}`)}</option>)}</select></label>
        <label className="wide"><span>{w("table")}</span><textarea dir="ltr" rows={6} spellCheck={false} value={t.csv} data-testid="vl-csv" onChange={(e) => put({ csv: e.target.value, source: "" })} /></label>
        <input ref={file} type="file" accept=".csv,.tsv,.txt,text/csv" hidden data-testid="vl-csv-file" onChange={(e) => { read(e.target.files?.[0]); e.target.value = ""; }} />
        <button type="button" className="vx-btn" onClick={() => file.current?.click()}>{w("open_file")}</button>
        <div className="vx-vl-two" role="group"><button type="button" className="vx-btn" aria-pressed={!t.tool} onClick={() => put({ tool: "", model: t.model || TRIALS.boiling!.model, fit: [], names: {} })}>{w("of_model")}</button><button type="button" className="vx-btn" aria-pressed={!!t.tool} data-testid="vl-compare-tool" onClick={() => { if (!t.tool) put({ tool: "flight.hover", args: '{"mass_kg": 2, "diameter_m": 0.4}', fit: [], names: {} }); }}>{w("of_tool")}</button></div>
        {t.tool ? <>
          <label className="wide"><span>{w("tool")}</span><input dir="ltr" value={t.tool} onChange={(e) => put({ tool: e.target.value })} /></label>
          <label className="wide"><span>{w("args")}</span><textarea dir="ltr" rows={3} spellCheck={false} value={t.args} onChange={(e) => put({ args: e.target.value })} /></label>
        </> : <label className="wide"><span>{w("equations")}</span><textarea dir="ltr" rows={6} spellCheck={false} value={t.model} data-testid="vl-compare-model" onChange={(e) => put({ model: e.target.value })} /></label>}
        {heads.length > 1 && <fieldset><legend>{w("columns")}</legend>{heads.slice(0, 12).map((h) => <label key={h} className="vx-vl-pair"><bdi>{h}</bdi><select dir="auto" value={t.names[h] ?? ""} aria-label={h} onChange={(e) => put({ names: { ...t.names, [h]: e.target.value } })}><option value="">{w("by_heading")}</option><option value="-">{w("leave_out")}</option>{can.map((k) => <option key={k}>{k}</option>)}{t.names[h] && t.names[h] !== "-" && !can.includes(t.names[h]!) && <option>{t.names[h]}</option>}</select></label>)}</fieldset>}
        <fieldset><legend>{w("to_fit")}</legend><div className="vx-vl-picks">{values.filter((k) => !measured(k)).map((k) => { const on = t.fit.includes(k); return <button key={k} type="button" className="vx-btn" dir="ltr" aria-pressed={on} disabled={!on && t.fit.length > 3} data-testid={`vl-fit-${k}`} onClick={() => put({ fit: on ? t.fit.filter((q) => q !== k) : [...t.fit, k] })}>{k}</button>; })}</div></fieldset>
        <label><span>{w("known_sd")}</span><input type="number" step="any" min={0} value={t.sd} data-testid="vl-sd" onChange={(e) => put({ sd: e.target.value })} /></label>
        <label><span>{w("allowed")}</span><input type="number" step="any" min={0} value={t.limit} data-testid="vl-allowed" onChange={(e) => put({ limit: e.target.value })} /></label>
        <button type="submit" className="vx-btn vx-btn--primary" disabled={busy || heads.length < 2} data-testid="vl-compare-run">{w(busy ? "running" : "compare_do")}</button>
      </form>
      {error && <p className="vx-ms-error" role="alert" data-testid="vl-error" dir="auto">{error}</p>}
    </aside>
    <main className="vx-ms-main vx-fl-main vx-vl-main" aria-busy={busy}>{!run ? <p className="vx-ms-dim">{w(busy ? "running" : "empty")}</p> : <div className="vx-vl-stack" key={run.id}><ComparePicture d={run.data} w={w} /></div>}</main>
  </>;
}

/** Measured points on the calculated lines, and below what is left between them. */
export function ComparePicture({ d, w }: { d: Any; w: Word }) {
  const p = d.points as { test: number[]; calc: (number | null)[]; x: Record<string, number[]> }, lines = (d.lines ?? []) as { factor: string; at: Record<string, number>; x: number[]; y: (number | null)[] }[], unit = String(d.unit ?? ""), units = (d.units ?? {}) as Record<string, string>;
  const main = lines[0]?.factor ?? (d.factors as string[]).reduce((a, b) => (new Set(p.x[b]).size > new Set(p.x[a]).size ? b : a)), x = p.x[main]!, name = (k: string) => (units[k] ? `${k} (${units[k]})` : k), wide = lines.length > 0 && Math.min(...x) > 0 && Math.max(...x) / Math.min(...x) > 50 && main !== "t";
  const others = (d.factors as string[]).filter((k) => k !== main), groups: Trace[] = lines.map((l) => { const on = x.map((_, i) => i).filter((i) => others.every((k) => Math.abs(p.x[k]![i]! - l.at[k]!) <= 1e-9 * Math.abs(l.at[k]!))); return { name: "", x: on.map((i) => x[i]!), y: on.map((i) => p.test[i]!) }; });
  const lo = Math.min(...p.test), hi = Math.max(...p.test), sd = d.match.sd as number | null, left = p.test.map((v, i) => (p.calc[i] ?? NaN) - v);
  return <>
    {lines.length > 0 ? <Graph id="vl-beside" title={`${d.result}: ${w("beside")}`} x={name(main)} y={unit} logX={wide} traces={lines.map((l) => ({ name: Object.entries(l.at).map(([k, v]) => `${k} ${n3(v)}`).join(" ") || w("calculated"), x: l.x, y: l.y.map((v) => v ?? NaN) }))} points={groups} />
      : <Graph id="vl-parity" title={`${d.result}: ${w("beside")}`} x={`${w("by_test")} ${unit}`} y={`${w("calculated")} ${unit}`} traces={[{ name: "=", x: [lo, hi], y: [lo, hi] }]} points={[{ name: "", x: p.test, y: p.calc.map((v) => v ?? NaN) }]} />}
    <Graph id="vl-left" title={w("left_over")} x={name(main)} y={unit} logX={wide} traces={[]} points={[{ name: "", x, y: left }]} marks={[{ y: 0, label: "0" }, ...(sd ? [{ y: 2 * sd, label: `+2 s` }, { y: -2 * sd, label: `−2 s` }] : [])]} />
  </>;
}

/** The verdict, the numbers behind it and the values found. */
export function Verdict({ d, text, w }: { d: Any; text: string; w: Word }) {
  const m = d.match as Any, unit = d.unit ? ` ${d.unit}` : "", said = m.verdict === "pattern" && m.pattern?.kind === "offset" ? "offset" : m.verdict, v = VERDICTS.find((k) => k === said) ?? "unknown", bad = v === "differs" || v === "pattern" || v === "offset";
  const tiles: [string, string][] = [[w("typical"), `${n3(m.rmse)}${unit}`], [w("average"), `${m.mean > 0 ? "+" : ""}${n3(m.mean)}${unit}`], [w("relative"), `${n3(m.rms_pct)} %`], [w("rows"), String(m.rows)]];
  if (m.sd) tiles.push([w("scatter_of"), `${n3(m.sd)}${unit}`]);
  if (m.limit) tiles.push([`≤ ${n3(m.limit.pct)} %`, `${m.limit.within} / ${m.limit.of}`]);
  return <>
    <div className="vx-vl-standing" data-testid="vl-verdict" data-bad={bad || undefined}><strong>{w(`v.${v}`)}</strong><span>{w(`v.${v}_why`)}</span></div>
    <dl className="vx-fl-tiles" data-testid="vl-tiles">{tiles.map(([k, x]) => <div key={k}><dt dir="auto">{k}</dt><dd><bdi>{x}</bdi></dd></div>)}</dl>
    {d.fit && <table className="vx-fz-table vx-vl-values" data-testid="vl-found"><thead><tr><th>{w("found")}</th><th>{w("value")}</th><th>{w("sure_range")}</th></tr></thead><tbody>{(d.fit.rows as Any[]).map((r) => <tr key={r.name} data-bad={!r.range || undefined}><td dir="ltr">{r.name}</td><td dir="ltr">{r.free ? "–" : n3(r.value)}</td><td dir="ltr">{r.range ? `${n3(r.range[0])} … ${n3(r.range[1])}` : w(r.free ? "not_told" : "at_edge")}</td></tr>)}</tbody></table>}
    <p className="vx-fl-text" role="status" data-testid="vl-text" dir="ltr">{text}</p>
  </>;
}
