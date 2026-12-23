/** Investigations: from the question to the report, with every failure kept in view. */
import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { investigation, lab, measure, remove, say } from "./api";
import { n3 } from "../testlab/Graph";
import { SOURCE_KINDS, STAGES, study, target, type Any, type Run, type Setup } from "./setup";

type Word = (k: string) => string;
export interface Brief { id: string; title: string; stage: string; status: string }
export const investigations = () => lab("records", {}).then((r) => r.data as { investigations: Brief[]; labels: { id: string; name: string; needs: string }[] });
const text = (d: FormData, k: string) => String(d.get(k) ?? "").trim();

/** Keep the last run in an investigation, a new one or one that is open. */
export function Keep({ w, run, onKept }: { w: Word; run: Run; onKept: (id: string) => void }) {
  const [all, setAll] = useState<Brief[]>([]), [to, setTo] = useState(""), [faults, setFaults] = useState<Any[]>([]), [note, setNote] = useState<string | null>(null);
  useEffect(() => { void investigations().then((d) => setAll(d.investigations)).catch(() => setAll([])); }, []);
  useEffect(() => { setFaults([]); if (to) void investigation(to).then((r) => setFaults((r.state.failures as Any[]).filter((f) => f.status === "repaired"))).catch(() => undefined); }, [to]);
  const keep = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const d = new FormData(e.currentTarget);
    try {
      const id = to || ((await lab("record", { action: "create", question: text(d, "question") })).data.id as string);
      await lab("record", { action: "run", id, execution: run.id, failure: text(d, "failure") });
      onKept(id);
    } catch (x) { setNote(say(x)); }
  };
  return <form className="vx-fl-form vx-vl-keep" onSubmit={(e) => void keep(e)}>
    <h3>{w("keep")}</h3>
    <label className="wide"><span>{w("keep_in")}</span><select value={to} data-testid="vl-keep-in" onChange={(e) => setTo(e.target.value)}><option value="">{w("new")}</option>{all.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}</select></label>
    {!to && <label className="wide"><span>{w("question")}</span><input name="question" required minLength={5} data-testid="vl-question" /></label>}
    {faults.length > 0 && <label className="wide"><span>{w("retest_of")}</span><select name="failure"><option value="">–</option>{faults.map((f) => <option key={f.id} value={f.id}>{f.id}: {String(f.what).slice(0, 60)}</option>)}</select></label>}
    <button type="submit" className="vx-btn" data-testid="vl-keep">{w("keep_do")}</button>
    {note && <p className="vx-ms-error" role="alert" dir="auto">{note}</p>}
  </form>;
}

function Fold({ title, id, children }: { title: string; id: string; children: ReactNode }) { return <details className="vx-vl-fold" data-testid={`vl-fold-${id}`}><summary>{title}</summary>{children}</details>; }

export function Investigations({ w, setup, open, setOpen }: { w: Word; setup: Setup; open: string; setOpen: (id: string) => void }) {
  const [all, setAll] = useState<Brief[]>([]), [labels, setLabels] = useState<{ id: string; name: string; needs: string }[]>([]), [got, setGot] = useState<Any | null>(null), [error, setError] = useState<string | null>(null), [busy, setBusy] = useState(false), [label, setLabel] = useState("design"), [checkRun, setCheckRun] = useState(""), [sure, setSure] = useState(false);
  const list = useCallback(() => investigations().then((d) => { setAll(d.investigations); setLabels(d.labels); return d.investigations; }), []);
  const load = useCallback((id: string) => investigation(id).then(setGot), []);
  useEffect(() => { void list().then((x) => { if (!open && x[0]) setOpen(x[0].id); }).catch((e) => setError(say(e))); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setGot(null); setSure(false); if (open) void load(open).catch((e) => setError(say(e))); }, [open, load]);
  const act = async (work: () => Promise<unknown>) => { setError(null); setBusy(true); try { await work(); } catch (e) { setError(say(e)); } finally { setBusy(false); } };
  const record = (action: string, body: Any) => act(async () => { await lab("record", { id: open, action, ...body }); await load(open); });
  const form = (work: (d: FormData) => Promise<unknown>) => (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); const el = e.currentTarget; void work(new FormData(el)); };
  const s = got?.state as Any | undefined, ids = (v: string) => v.split(/[\s,،]+/).filter(Boolean);
  const start = (d: FormData) => act(async () => {
    const exp = setup.factors.length ? study(setup) : target(setup), out = text(d, "ref_output"), body: Any = { ...exp, seconds: Math.min(120, Number(exp.seconds ?? 60)), question: text(d, "question"), literature: d.get("literature") === "on" };
    if (out) body.reference = { output: out, value: Number(text(d, "ref_value")), tolerance_pct: Number(text(d, "ref_tol") || 5), title: text(d, "ref_title"), ref: text(d, "ref_ref"), kind: text(d, "ref_kind") };
    const r = await lab("investigate", body);
    await list(); setOpen(r.data.id as string);
  });
  const runs = (s?.runs ?? []) as Any[], chosen = runs.find((r) => r.id === checkRun) ?? runs.filter((r) => r.ok).at(-1);
  return <>
    <aside className="vx-ms-side">
      <h3>{w("investigations")}</h3>
      {all.length === 0 && <p className="vx-ms-dim">{w("none_yet")}</p>}
      <ul className="vx-vl-list" data-testid="vl-investigations">{all.map((x) => <li key={x.id}><button type="button" aria-pressed={open === x.id} onClick={() => setOpen(x.id)}><strong dir="auto">{x.title}</strong><span>{w(`s.${x.stage}`)}</span></button></li>)}</ul>
      <h3>{w("whole")}</h3>
      <form className="vx-fl-form" data-testid="vl-whole" onSubmit={form(start)}>
        <p className="vx-ms-dim">{w("whole_note")}</p>
        <label className="wide"><span>{w("question")}</span><textarea name="question" rows={2} required minLength={5} data-testid="vl-whole-question" /></label>
        <label className="check"><input type="checkbox" name="literature" /><span>{w("literature")}</span></label>
        <Fold title={w("reference")} id="reference">
          <label><span>{w("ref_output")}</span><input dir="ltr" name="ref_output" data-testid="vl-ref-output" /></label>
          <label><span>{w("ref_value")}</span><input type="number" step="any" name="ref_value" data-testid="vl-ref-value" /></label>
          <label><span>{w("tolerance")}</span><input type="number" step="any" name="ref_tol" defaultValue="5" /></label>
          <label className="wide"><span>{w("src_title")}</span><input name="ref_title" data-testid="vl-ref-title" /></label>
          <label className="wide"><span>{w("src_ref")}</span><input name="ref_ref" data-testid="vl-ref-ref" /></label>
          <label><span>{w("src_kind")}</span><select name="ref_kind" defaultValue="textbook">{SOURCE_KINDS.map((k) => <option key={k} value={k}>{w(`q.${k}`)}</option>)}</select></label>
        </Fold>
        <button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="vl-investigate">{w(busy ? "running" : "investigate")}</button>
      </form>
      {error && <p className="vx-ms-error" role="alert" data-testid="vl-error" dir="auto">{error}</p>}
    </aside>
    <main className="vx-ms-main vx-vl-main" aria-busy={busy}>
      {!s ? <p className="vx-ms-dim">{w(open ? "running" : "none_yet")}</p> : <div className="vx-vl-stack">
        <h3 className="vx-vl-question" dir="auto">{s.question}</h3>
        <ol className="vx-vl-stages" data-testid="vl-stages">{STAGES.map((k) => {
          const mine = (s.entries as Any[]).filter((e) => e.stage === k), left = s.waived[k] as string | undefined, state = k === "idea" || mine.length ? "done" : left !== undefined ? "left" : "open";
          return <li key={k} data-state={state}><header><i aria-hidden />{w(`s.${k}`)}{state === "left" && <em>{w("left_out")}</em>}</header>
            {k === "idea" && !mine.length && <p dir="auto">{s.question}</p>}{left !== undefined && <p className="vx-ms-dim" dir="auto">{left}</p>}
            {mine.map((e) => <p key={e.id} dir="auto"><b data-label={e.label}>{w(`l.${e.label}`)}</b> {e.text}{(e.sources.length > 0 || e.refs.length > 0) && <small> ({[...e.sources, ...e.refs].join(", ")})</small>}</p>)}</li>;
        })}</ol>
        {(s.failures as Any[]).length > 0 && <section data-testid="vl-failures"><h3>{w("failures")}</h3>{(s.failures as Any[]).map((f) => {
          const at = !f.why ? 0 : !f.change ? 1 : !f.retest ? 2 : 3, steps: [string, string][] = [["failed", f.what], ["analyzed", f.why], ["repaired", f.change], ["retested", f.retest]];
          return <div key={f.id} className="vx-vl-fault"><ol>{steps.map(([k, v], i) => <li key={k} data-on={i <= at || undefined}><strong>{w(`x.${k}`)}</strong><span dir="auto">{v || "…"}</span></li>)}</ol>
            <p className="vx-ms-dim">{f.id} · {w(`y.${String(f.status).replaceAll(" ", "_")}`)}</p>
            {(at === 0 || at === 1) && <form className="vx-vl-inline" onSubmit={form((d) => record(at === 0 ? "analyze" : "repair", { failure: f.id, text: text(d, "text") }))}><input name="text" required aria-label={w(at === 0 ? "ask_why" : "ask_change")} placeholder={w(at === 0 ? "ask_why" : "ask_change")} data-testid={`vl-fix-${f.id}`} /><button type="submit" className="vx-btn" disabled={busy}>{w("save")}</button></form>}
            {f.check && at < 3 && <details className="vx-vl-wrong"><summary>{w("ref_wrong")}</summary><form className="vx-vl-inline" onSubmit={form((d) => record("correct", { failure: f.id, reference: Number(text(d, "value")), text: text(d, "text") }))}><input name="value" type="number" step="any" required aria-label={w("ref_right")} placeholder={w("ref_right")} data-testid={`vl-right-${f.id}`} /><input name="text" required aria-label={w("ref_why")} placeholder={w("ref_why")} /><button type="submit" className="vx-btn" disabled={busy}>{w("save")}</button></form></details>}
            {at === 2 && <p>{w("retest_how")}</p>}{f.status === "to be checked" && <p>{w("check_how")}</p>}</div>;
        })}</section>}
        {(s.checks as Any[]).length > 0 && <section><h3>{w("checks")}</h3><table className="vx-fz-table"><thead><tr>{["output", "vector", "ref", "absolute", "relative", "allowed", "against", "result"].map((k) => <th key={k}>{w(`t.${k}`)}</th>)}</tr></thead><tbody>{(s.checks as Any[]).map((c) => <tr key={c.id} data-bad={!c.passed || undefined}><td dir="ltr">{c.output}</td><td dir="ltr">{n3(c.value)}</td><td dir="ltr">{n3(c.reference)}</td><td dir="ltr">{n3(c.absolute)}</td><td dir="ltr">{c.relative === null ? "–" : `${n3(100 * c.relative)} %`}</td><td dir="ltr">±{c.tolerance_pct} %</td><td>{c.against}</td><td>{w(c.passed ? "passed" : "outside")}</td></tr>)}</tbody></table></section>}
        <section><h3>{w("kept_runs")}</h3><div className="vx-tl-scroll"><table className="vx-fz-table"><thead><tr>{["run", "tool", "settings", "results", "state"].map((k) => <th key={k}>{w(`t.${k}`)}</th>)}</tr></thead><tbody>{runs.map((r) => { const some = (x: Any) => Object.entries(x).slice(0, 5).map(([k, v]) => `${k} ${typeof v === "number" ? n3(v) : v}`).join(", "); return <tr key={r.id} data-bad={!r.ok || undefined}><td>{r.id}</td><td dir="ltr">{r.tool} {r.version}</td><td dir="ltr">{some(r.settings)}</td><td dir="ltr">{some(r.outputs)}</td><td>{w(r.ok ? "finished" : "x.failed")}</td></tr>; })}</tbody></table></div></section>
        {(s.sources as Any[]).length > 0 && <section><h3>{w("sources")}</h3><ul className="vx-vl-sources">{(s.sources as Any[]).map((x) => <li key={x.id} dir="auto"><b>{x.id}</b> {x.title} <small>{x.ref} · {w(`q.${x.kind}`)}{x.note && ` · ${x.note}`}</small></li>)}</ul></section>}
        {(s.measurements as Any[]).length > 0 && <section><h3>{w("measurements")}</h3><ul className="vx-vl-sources">{(s.measurements as Any[]).map((x) => <li key={x.id} dir="auto"><b>{x.id}</b> {x.what} = {n3(x.value)} {x.unit}{x.sd !== null && ` ± ${n3(x.sd)}`} <small>{x.how} · {x.set}</small></li>)}</ul></section>}
      </div>}
    </main>
    <aside className="vx-ms-verify" data-testid="vl-side">
      {s && <>
        <p className="vx-vl-standing" data-testid="vl-standing"><span>{w("standing")}</span><strong>{w(`z.${String(got!.standing).replace(/[^a-z]+/g, "_")}`)}</strong></p>
        <Fold title={w("add_check")} id="check"><form className="vx-fl-form" onSubmit={form((d) => record("check", { run: chosen?.id ?? "", output: text(d, "output"), against: text(d, "against"), reference: Number(text(d, "reference") || 0), tolerance_pct: Number(text(d, "tol") || 5) }))}>
          <label><span>{w("t.run")}</span><select value={chosen?.id ?? ""} onChange={(e) => setCheckRun(e.target.value)}>{runs.filter((r) => r.ok).map((r) => <option key={r.id}>{r.id}</option>)}</select></label>
          <label><span>{w("t.output")}</span><select name="output" dir="ltr">{Object.keys(chosen?.outputs ?? {}).map((k) => <option key={k}>{k}</option>)}</select></label>
          <label><span>{w("t.against")}</span><select name="against">{[...(s.sources as Any[]), ...(s.measurements as Any[])].map((x) => <option key={x.id} value={x.id}>{x.id} {String(x.title ?? x.what).slice(0, 40)}</option>)}</select></label>
          <label><span>{w("ref_value")}</span><input type="number" step="any" name="reference" /></label>
          <label><span>{w("tolerance")}</span><input type="number" step="any" name="tol" defaultValue="5" /></label>
          <button type="submit" className="vx-btn" disabled={busy || !chosen}>{w("compare")}</button></form></Fold>
        <Fold title={w("add_entry")} id="entry"><form className="vx-fl-form" onSubmit={form((d) => record("entry", { stage: text(d, "stage"), label: text(d, "label"), text: text(d, "text"), because: text(d, "because"), sources: ids(text(d, "links")).filter((x) => x.startsWith("S")), refs: ids(text(d, "links")).filter((x) => !x.startsWith("S")), waive: text(d, "waive") }))}>
          <label><span>{w("stage")}</span><select name="stage" defaultValue={s.stage}>{STAGES.map((k) => <option key={k} value={k}>{w(`s.${k}`)}</option>)}</select></label>
          <label><span>{w("label")}</span><select name="label" value={label} onChange={(e) => setLabel(e.target.value)}>{labels.map((x) => <option key={x.id} value={x.id}>{w(`l.${x.id}`)}</option>)}</select></label>
          <p className="vx-ms-dim">{w(`n.${label}`)}</p>
          <label className="wide"><span>{w("words")}</span><textarea name="text" rows={3} required dir="auto" /></label>
          <label className="wide"><span>{w("because")}</span><input name="because" dir="auto" /></label>
          <label className="wide"><span>{w("links")}</span><input name="links" dir="ltr" placeholder="S1, R1" /></label>
          <label className="wide"><span>{w("waive")}</span><input name="waive" dir="auto" /></label>
          <button type="submit" className="vx-btn" disabled={busy}>{w("save")}</button></form></Fold>
        <Fold title={w("add_measure")} id="measure"><form className="vx-fl-form" onSubmit={form((d) => act(async () => { const sd = text(d, "sd"); await measure({ id: open, what: text(d, "what"), value: Number(text(d, "value")), unit: text(d, "unit"), how: text(d, "how"), dataset: text(d, "set"), ...(sd ? { sd: Number(sd) } : {}) }); await load(open); }))}>
          <p className="vx-ms-dim">{w("measure_note")}</p>
          <label><span>{w("m_what")}</span><input name="what" required /></label><label><span>{w("value")}</span><input type="number" step="any" name="value" required /></label><label><span>{w("unit")}</span><input name="unit" dir="ltr" /></label><label><span>{w("sd")}</span><input type="number" step="any" min={0} name="sd" /></label>
          <label className="wide"><span>{w("m_how")}</span><input name="how" required minLength={3} /></label><label className="wide"><span>{w("m_set")}</span><input name="set" /></label>
          <button type="submit" className="vx-btn" disabled={busy}>{w("save")}</button></form></Fold>
        <Fold title={w("add_source")} id="source"><form className="vx-fl-form" onSubmit={form((d) => act(async () => { const r = await lab("record", { action: "source", kind: text(d, "kind"), title: text(d, "title"), ref: text(d, "ref"), read: d.get("read") === "on" }); await lab("record", { action: "cite", id: open, source: r.data.source.key }); await load(open); }))}>
          <label><span>{w("src_kind")}</span><select name="kind">{SOURCE_KINDS.map((k) => <option key={k} value={k}>{w(`q.${k}`)}</option>)}</select></label><label className="wide"><span>{w("src_title")}</span><input name="title" required /></label><label className="wide"><span>{w("src_ref")}</span><input name="ref" required /></label><label className="check"><input type="checkbox" name="read" /><span>{w("src_read")}</span></label>
          <button type="submit" className="vx-btn" disabled={busy}>{w("save")}</button></form></Fold>
        <button type="button" className="vx-btn" data-testid="vl-report" onClick={() => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([got!.report as string], { type: "text/markdown" })); a.download = "investigation.md"; a.click(); URL.revokeObjectURL(a.href); }}>{w("save_report")}</button>
        <button type="button" className="vx-btn vx-vl-danger" data-testid="vl-delete" onClick={() => { if (!sure) { setSure(true); return; } void act(async () => { await remove(open); setOpen(""); setGot(null); const x = await list(); if (x[0]) setOpen(x[0].id); }); }}>{w(sure ? "delete_sure" : "delete")}</button>
      </>}
    </aside>
  </>;
}
