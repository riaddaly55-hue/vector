/** Reference cases, the source library, the fields covered and the computer. */
import { useEffect, useState } from "react";
import { n3 } from "../testlab/Graph";
import { getJobs, lab, resources, say, stopJob, type Job } from "./api";
import { ErrorBar } from "./charts";
import { SOURCE_KINDS, type Any } from "./setup";

type Word = (k: string) => string;
const useAsk = (ask: () => Promise<Any>, deps: unknown[]) => {
  const [d, setD] = useState<Any | null>(null), [error, setError] = useState<string | null>(null);
  useEffect(() => { let live = true; setError(null); ask().then((x) => live && setD(x)).catch((e) => live && setError(say(e))); return () => { live = false; }; }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return [d, error] as const;
};
const Wrong = ({ error }: { error: string | null }) => (error ? <p className="vx-ms-error" role="alert" data-testid="vl-error" dir="auto">{error}</p> : null);

export function Benchmarks({ w }: { w: Word }) {
  const [again, setAgain] = useState(0), [d, error] = useAsk(() => lab("benchmarks", {}).then((r) => ({ ...r.data, text: r.text })), [again]), [on, setOn] = useState<string | null>(null);
  const rows = (d?.rows ?? []) as Any[], picked = rows.find((r) => r.id === on) ?? rows[0];
  return <>
    <main className="vx-ms-main vx-vl-main vx-vl-wide"><Wrong error={error} />
      {!d ? <p className="vx-ms-dim">{w("bench_running")}</p> : <div className="vx-vl-stack">
        <table className="vx-fz-table vx-vl-bench" data-testid="vl-bench"><thead><tr>{["case", "vector", "ref", "absolute", "relative", "allowed", "place", "basis"].map((k) => <th key={k}>{w(`t.${k}`)}</th>)}</tr></thead>
          <tbody>{rows.map((r) => <tr key={r.id} tabIndex={0} data-on={picked?.id === r.id || undefined} data-bad={r.passed === false || undefined} onClick={() => setOn(r.id)} onFocus={() => setOn(r.id)}><td dir="ltr">{r.title}</td><td dir="ltr">{r.value === null ? "–" : n6(r.value)}</td><td dir="ltr">{n6(r.reference)} {r.unit}</td><td dir="ltr">{r.absolute === null ? "–" : n3(r.absolute)}</td><td dir="ltr">{r.relative_pct === null ? "–" : `${n3(r.relative_pct)} %`}</td><td dir="ltr">±{r.tolerance_pct} %</td><td>{r.passed === null ? w("not_run") : <ErrorBar off={r.relative_pct} room={r.tolerance_pct} bad={!r.passed} />}</td><td>{w(`b.${String(r.basis).replaceAll(" ", "_")}`)}</td></tr>)}</tbody></table></div>}
    </main>
    <aside className="vx-ms-verify">
      {d && <><dl className="vx-fl-tiles"><div><dt>{w("within")}</dt><dd><bdi>{d.passed} / {d.ran}</bdi></dd></div><div><dt>{w("measured")}</dt><dd>{rows.filter((r) => r.basis === "measurement").length}</dd></div></dl><p className="vx-fl-text" dir="ltr">{d.text}</p></>}
      {picked && <div className="vx-vl-case" data-testid="vl-case"><h3 dir="ltr">{picked.title}</h3><p dir="ltr">{picked.source}</p><p dir="ltr" className="vx-ms-dim">{picked.limits}</p><p dir="ltr"><code>{picked.tool} {picked.version}</code></p>{picked.error && <p className="vx-ms-error" dir="ltr">{picked.error}</p>}</div>}
      <button type="button" className="vx-btn" onClick={() => setAgain((n) => n + 1)}>{w("again")}</button>
    </aside>
  </>;
}
const n6 = (v: number) => (v !== 0 && (Math.abs(v) < 1e-3 || Math.abs(v) >= 1e7) ? v.toExponential(4) : String(Number(v.toPrecision(6))));

export function Sources({ w }: { w: Word }) {
  const [find, setFind] = useState(""), [kind, setKind] = useState(""), [again, setAgain] = useState(0), [note, setNote] = useState<string | null>(null);
  const [d, error] = useAsk(() => lab("records", { sources: true, find, kind }).then((r) => r.data), [find, kind, again]);
  const rows = (d?.sources ?? []) as Any[];
  return <>
    <aside className="vx-ms-side"><div className="vx-fl-form">
      <label className="wide"><span>{w("find")}</span><input value={find} data-testid="vl-find" onChange={(e) => setFind(e.target.value)} /></label>
      <label><span>{w("src_kind")}</span><select value={kind} onChange={(e) => setKind(e.target.value)}><option value="">{w("any")}</option>{SOURCE_KINDS.map((k) => <option key={k} value={k}>{w(`q.${k}`)}</option>)}</select></label></div>
      <h3>{w("add_source")}</h3>
      <form className="vx-fl-form" onSubmit={(e) => { e.preventDefault(); const el = e.currentTarget, f = new FormData(el), v = (k: string) => String(f.get(k) ?? ""); setNote(null); void lab("record", { action: "source", kind: v("kind"), title: v("title"), ref: v("ref"), note: v("note"), read: f.get("read") === "on" }).then(() => { el.reset(); setAgain((n) => n + 1); }).catch((x) => setNote(say(x))); }}>
        <label><span>{w("src_kind")}</span><select name="kind">{SOURCE_KINDS.map((k) => <option key={k} value={k}>{w(`q.${k}`)}</option>)}</select></label>
        <label className="wide"><span>{w("src_title")}</span><input name="title" required data-testid="vl-src-title" /></label><label className="wide"><span>{w("src_ref")}</span><input name="ref" required data-testid="vl-src-ref" /></label><label className="wide"><span>{w("src_note")}</span><input name="note" /></label><label className="check"><input type="checkbox" name="read" /><span>{w("src_read")}</span></label>
        <button type="submit" className="vx-btn vx-btn--primary" data-testid="vl-src-add">{w("save")}</button></form><Wrong error={note ?? error} /></aside>
    <main className="vx-ms-main vx-vl-main vx-vl-wide"><table className="vx-fz-table" data-testid="vl-sources"><thead><tr>{["title", "where", "kind", "note", "read"].map((k) => <th key={k}>{w(`t.${k}`)}</th>)}</tr></thead><tbody>{rows.map((r) => <tr key={r.key}><td dir="auto">{r.title}</td><td dir="auto">{r.ref}</td><td>{w(`q.${r.kind}`)}</td><td dir="auto">{r.note}</td><td>{r.read ? "✓" : "–"}</td></tr>)}</tbody></table></main>
  </>;
}

export function Fields({ w }: { w: Word }) {
  const [d, error] = useAsk(() => lab("fields", {}).then((r) => r.data), []), rows = (d?.rows ?? []) as Any[];
  return <main className="vx-ms-main vx-vl-main vx-vl-full"><Wrong error={error} /><div className="vx-vl-fields" data-testid="vl-fields">{["models", "partly", "reading"].map((l) => <section key={l}><h3>{w(`v.${l}`)}</h3><p className="vx-ms-dim">{w(`v.${l}_note`)}</p><div>{rows.filter((r) => r.level === l).map((r) => <article key={r.field} data-level={l}><h4 dir="ltr">{r.field}</h4><p dir="ltr">{(r.tools as string[]).join(", ") || "–"}</p><p className="vx-ms-dim" dir="ltr">{r.missing}</p>{r.benchmarks > 0 && <span>{w("cases")} {r.benchmarks}{r.measured > 0 && ` · ${w("measured")} ${r.measured}`}</span>}</article>)}</div></section>)}</div></main>;
}

const Gauge = ({ name, share, text }: { name: string; share: number | null; text: string }) => { const q = Math.max(0, Math.min(1, share ?? 0)), a = Math.PI * (1 - q); return <figure className="vx-vl-gauge"><svg viewBox="0 0 160 92" aria-hidden><path d="M 16 82 A 64 64 0 0 1 144 82" className="floor" />{q > 0 && <path d={`M 16 82 A 64 64 0 0 1 ${80 + 64 * Math.cos(a)} ${82 - 64 * Math.sin(a)}`} className="on" data-bad={q > 0.9 || undefined} />}</svg><strong dir="ltr">{text}</strong><figcaption>{name}</figcaption></figure>; };
export function Computer({ w }: { w: Word }) {
  const [n, setN] = useState(0), [d, error] = useAsk(resources, [n]), [jobs, setJobs] = useState<Job[]>([]);
  useEffect(() => { void getJobs().then(setJobs).catch(() => undefined); const t = setTimeout(() => setN((x) => x + 1), 2500); return () => clearTimeout(t); }, [n]);
  const gb = (v: number | null) => (v === null ? "–" : `${n3(v / 1024)} GB`);
  return <main className="vx-ms-main vx-vl-main vx-vl-full"><Wrong error={error} />{d && <div className="vx-vl-stack">
    <div className="vx-vl-gauges" data-testid="vl-resources"><Gauge name={`${w("cpu")} · ${d.cores} ${w("cores")}`} share={(d.cpu_pct ?? 0) / 100} text={d.cpu_pct === null ? "–" : `${Math.round(d.cpu_pct)} %`} /><Gauge name={`${w("memory")} · ${gb(d.memory_mb)}`} share={1 - d.memory_free_mb / d.memory_mb} text={`${gb(d.memory_free_mb)} ${w("free")}`} /><Gauge name={w("disk")} share={null} text={`${gb(d.disk_free_mb)} ${w("free")}`} /><Gauge name={w("gpu")} share={null} text={w(d.gpu ? "there" : "no_gpu")} /></div>
    <ul className="vx-vl-notes">{(d.limits as string[]).map((x) => <li key={x} dir="ltr" data-bad>{x}</li>)}{(d.rules as string[]).map((x) => <li key={x} dir="ltr">{x}</li>)}</ul>
    <h3>{w("jobs")}</h3>{jobs.length === 0 ? <p className="vx-ms-dim">{w("no_jobs")}</p> : <table className="vx-fz-table" data-testid="vl-jobs"><thead><tr>{["experiment", "state", "needs", "took", "priority", ""].map((k) => <th key={k}>{k && w(`t.${k}`)}</th>)}</tr></thead><tbody>{jobs.map((j) => <tr key={j.id}><td dir="ltr">{j.tool}</td><td dir="auto">{w(`j.${j.status}`)}{j.error?.message && j.status !== "cancelled" && `: ${j.error.message}`}</td><td dir="ltr">≤ {n3(j.estimate_s)} s</td><td dir="ltr">{j.seconds === null ? "–" : `${n3(j.seconds)} s`}</td><td>{(j as unknown as Any).priority}</td><td>{(j.status === "queued" || j.status === "running") && <button type="button" onClick={() => void stopJob(j.id).then(() => setN((x) => x + 1))}>{w("stop")}</button>}</td></tr>)}</tbody></table>}
  </div>}</main>;
}
