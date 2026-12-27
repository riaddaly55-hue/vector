/** Project board (Directive #4, capability 15): long projects with tasks, forecast, milestones and decisions. */
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { bars, board, COLUMNS, columnOf, columns, dayNo, edit, isoOf, marks, remove, type Board, type Forecast, type Plan, type Status, type Task } from "./plan";
import "../missions/missions.css";
import "../flight/flight.css";
import "../vlab/vlab.css";
import "./projects.css";

type Word = (k: string) => string;
const VIEWS = ["board", "plan", "decisions", "log"] as const, MOST = 60;
const text = (d: FormData, k: string) => String(d.get(k) ?? "").trim();
const num = (d: FormData, k: string) => (text(d, k) ? Number(text(d, k)) : undefined);
const list = (v: string) => v.split(/[,،]/).map((x) => x.trim()).filter(Boolean);
const say = (e: unknown) => (e instanceof Error ? e.message : String(e));
const form = (work: (d: FormData, el: HTMLFormElement) => unknown) => (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); void work(new FormData(e.currentTarget), e.currentTarget); };

function Fold({ title, id, open, children }: { title: string; id: string; open?: boolean; children: ReactNode }) {
  return <details className="vx-pj-fold" open={open} data-testid={`pj-fold-${id}`}><summary>{title}</summary>{children}</details>;
}

function Gantt({ plan, f, w, picked, pick, lang }: { plan: Plan; f: Forecast; w: Word; picked: string; pick: (id: string) => void; lang: string }) {
  const ref = useRef<HTMLDivElement>(null), [width, setWidth] = useState(700);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const o = new ResizeObserver(() => setWidth(Math.max(200, el.clientWidth - 230)));
    o.observe(el);
    return () => o.disconnect();
  }, []);
  const { rows, from, to } = useMemo(() => bars(plan.tasks, f), [plan, f]), at = (d: number) => `${((d - from) / (to - from)) * 100}%`;
  const date = (d: number) => new Date(d * 86_400_000).toLocaleDateString(lang === "ar" ? "ar" : "en-GB", { day: "numeric", month: "short", timeZone: "UTC", ...(to - from > 300 ? { year: "2-digit" } : {}) });
  const stones = f.milestones.filter((m) => m.due || m.plan);
  return <div className="vx-pj-gantt" ref={ref} data-testid="pj-gantt">
    <div className="vx-pj-axis"><span /><div>{marks(from, to, width).map((d) => <i key={d} style={{ insetInlineStart: at(d) }}>{date(d)}</i>)}</div></div>
    <div className="vx-pj-rows">
      <div className="vx-pj-lines" aria-hidden><div>
        {marks(from, to, width).map((d) => <i key={d} style={{ insetInlineStart: at(d) }} />)}
        <i data-today style={{ insetInlineStart: at(dayNo(f.today)) }} />
        {f.end && <i data-end style={{ insetInlineStart: at(dayNo(f.end) + 1) }} />}
        {f.p80 && f.p80 !== f.end && <i data-likely style={{ insetInlineStart: at(dayNo(f.p80) + 1) }} />}
      </div></div>
      {stones.map((m) => <div key={m.id} className="vx-pj-row" data-stone><span dir="auto" title={m.title}>{m.title}</span><div>
        {m.plan && <b data-plan style={{ insetInlineStart: at(dayNo(m.plan) + 1) }} title={`${w("planned")} ${m.plan}`} />}
        {m.due && <b data-due style={{ insetInlineStart: at(dayNo(m.due) + 1) }} title={`${w("due")} ${m.due}`} />}
      </div></div>)}
      {rows.map((r) => "task" in r
        ? <button type="button" key={r.task.id} className="vx-pj-row" aria-pressed={picked === r.task.id} onClick={() => pick(r.task.id)} data-testid={`pj-bar-${r.task.id}`}>
          <span dir="auto" title={r.task.title}><em>{r.task.id}</em> {r.task.title}</span>
          <div><u data-state={r.task.status} data-chain={r.chain || undefined} style={{ insetInlineStart: at(r.from), width: `${((r.to - r.from) / (to - from)) * 100}%` }} title={`${isoOf(r.from)} – ${isoOf(r.to - 1)}`} /></div>
        </button>
        : <h4 key={`part ${r.part}`}><bdi>{r.part || w("no_part")}</bdi></h4>)}
    </div>
    <p className="vx-pj-key"><span data-k="chain">{w("k.chain")}</span><span data-k="open">{w("k.open")}</span><span data-k="done">{w("c.done")}</span><span data-k="today">{w("today")}</span><span data-k="end">{w("planned_end")}</span><span data-k="likely">{w("likely_end")}</span><span data-k="due">◆ {w("due")}</span><span data-k="plan">◇ {w("planned")}</span></p>
  </div>;
}

function Detail({ t, plan, f, w, act, busy, close }: { t: Task; plan: Plan; f: Forecast; w: Word; act: (body: object) => Promise<boolean>; busy: boolean; close: () => void }) {
  const [ask, setAsk] = useState<Status | null>(null), s = f.tasks[t.id], of = new Map(plan.tasks.map((x) => [x.id, x])), left = t.needs.filter((n) => !["done", "dropped"].includes(of.get(n)?.status ?? "")), then = plan.tasks.filter((x) => x.needs.includes(t.id));
  useEffect(() => setAsk(null), [t.id, t.status]);
  const ways: Status[] = (["doing", "done", "blocked", "open", "dropped"] as Status[]).filter((x) => x !== t.status);
  const set = (status: Status) => { if (status === "blocked" || status === "dropped" || status === "done" || ((status === "doing") && left.length > 0) || (status === "open" && t.status === "done")) setAsk(status); else void act({ action: "state", task: t.id, status }); };
  const must = ask === "blocked" || ask === "dropped" || ((ask === "doing" || ask === "done") && left.length > 0);
  return <section className="vx-pj-detail" data-testid="pj-detail">
    <header><em>{t.id}</em><h3 dir="auto">{t.title}</h3><button type="button" className="vx-ms-x" aria-label={w("back")} onClick={close}>×</button></header>
    <p className="vx-ms-dim"><b>{w(`c.${columnOf(t, new Set(f.ready)) ?? "dropped"}`)}</b>{t.why && <span dir="auto"> · {t.why}</span>}</p>
    <div className="vx-pj-ways">{ways.map((x) => <button key={x} type="button" className="vx-btn" disabled={busy} aria-pressed={ask === x} data-testid={`pj-to-${x}`} onClick={() => set(x)}>{w(`to.${x}`)}</button>)}</div>
    {ask && <form className="vx-fl-form" data-testid="pj-ask" onSubmit={form(async (d) => { if (await act({ action: "state", task: t.id, status: ask, why: text(d, "why"), ...(num(d, "spent") ? { spent: num(d, "spent") } : {}) })) setAsk(null); })}>
      {left.length > 0 && (ask === "doing" || ask === "done") && <p className="vx-pj-warn">{w("still_waits")} <bdi>{left.join(", ")}</bdi></p>}
      {ask === "done" && <label><span>{w("spent")}</span><input name="spent" type="number" step="any" min="0.1" max="1000" data-testid="pj-spent" /></label>}
      <label className="wide"><span>{w("why")}</span><input name="why" required={must} dir="auto" data-testid="pj-why" /></label>
      <button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="pj-confirm">{w(`to.${ask}`)}</button></form>}
    <dl className="vx-pj-facts">
      <div><dt>{w("days")}</dt><dd>{t.low !== null || t.high !== null ? <bdi>{t.low ?? "?"} – {t.days} – {t.high ?? "?"}</bdi> : t.days}{t.spent !== null && ` · ${w("spent")} ${t.spent}`}</dd></div>
      {s ? <><div><dt>{w("planned")}</dt><dd><bdi>{s.from} – {s.to}</bdi></dd></div>
        <div><dt>{w("slack")}</dt><dd>{s.chain ? w("holds_end") : `${Number(s.slack.toFixed(1))} ${w("d")}`}</dd></div>
        <div><dt>{w("often")}</dt><dd>{Math.round(s.often * 100)} %</dd></div></>
        : t.finished && <div><dt>{w("c.done")}</dt><dd><bdi>{t.started} – {t.finished}</bdi></dd></div>}
      {t.needs.length > 0 && <div><dt>{w("needs")}</dt><dd>{t.needs.map((n) => <span key={n} dir="auto" data-ok={!left.includes(n) || undefined}>{n} {of.get(n)?.title}</span>)}</dd></div>}
      {then.length > 0 && <div><dt>{w("then")}</dt><dd>{then.slice(0, 8).map((x) => <span key={x.id} dir="auto">{x.id} {x.title}</span>)}</dd></div>}
      {t.links.length > 0 && <div><dt>{w("results")}</dt><dd>{t.links.map((x) => <span key={x.ref} dir="auto">{x.kind === "address" ? <a href={x.ref} target="_blank" rel="noreferrer noopener">{x.title}</a> : `${x.title} (${x.ref})`}</span>)}</dd></div>}
    </dl>
    {t.note && <p className="vx-pj-note" dir="auto">{t.note}</p>}
    <Fold title={w("change")} id="change"><form key={`${t.id} ${t.title} ${t.days} ${t.needs.join()}`} className="vx-fl-form" onSubmit={form((d) => act({ action: "change", task: t.id, title: text(d, "title"), days: num(d, "days") ?? t.days, ...(num(d, "low") ? { low: num(d, "low") } : {}), ...(num(d, "high") ? { high: num(d, "high") } : {}), needs: list(text(d, "needs")), part: text(d, "part"), milestone: text(d, "milestone"), note: text(d, "note") }))}><Fields w={w} plan={plan} t={t} /><button type="submit" className="vx-btn" disabled={busy}>{w("save")}</button></form></Fold>
    <Fold title={w("add_link")} id="link"><form className="vx-fl-form" onSubmit={form(async (d, el) => { if (await act({ action: "link", task: t.id, link: text(d, "link"), ref: text(d, "ref"), title: text(d, "title") })) el.reset(); })}>
      <label><span>{w("kind")}</span><select name="link">{["address", "execution", "investigation"].map((k) => <option key={k} value={k}>{w(`l.${k}`)}</option>)}</select></label>
      <label className="wide"><span>{w("ref")}</span><input name="ref" required dir="ltr" /></label><label className="wide"><span>{w("title_of")}</span><input name="title" dir="auto" /></label>
      <button type="submit" className="vx-btn" disabled={busy}>{w("save")}</button></form></Fold>
  </section>;
}

function Fields({ w, plan, t }: { w: Word; plan: Plan; t?: Task }) {
  return <>
    <label className="wide"><span>{w("task")}</span><input name="title" required maxLength={200} defaultValue={t?.title} dir="auto" data-testid={t ? undefined : "pj-new-title"} /></label>
    <label><span>{w("days")}</span><input name="days" type="number" step="any" min="0.1" max="1000" defaultValue={t?.days} data-testid={t ? undefined : "pj-new-days"} /></label>
    <label><span>{w("low")}</span><input name="low" type="number" step="any" min="0.1" max="1000" defaultValue={t?.low ?? undefined} /></label>
    <label><span>{w("high")}</span><input name="high" type="number" step="any" min="0.1" max="1000" defaultValue={t?.high ?? undefined} /></label>
    <label className="wide"><span>{w("needs")}</span><input name="needs" dir="ltr" placeholder="T1, T4" defaultValue={t?.needs.join(", ")} /></label>
    <label><span>{w("part")}</span><input name="part" list="pj-parts" defaultValue={t?.part} dir="auto" /></label>
    <datalist id="pj-parts">{[...new Set(plan.tasks.map((x) => x.part))].filter(Boolean).map((p) => <option key={p} value={p} />)}</datalist>
    <label><span>{w("milestone")}</span><select name="milestone" defaultValue={t?.milestone ?? ""}><option value="">–</option>{plan.milestones.map((m) => <option key={m.id} value={m.id}>{m.title}</option>)}</select></label>
    {t && <label className="wide"><span>{w("note_of")}</span><textarea name="note" rows={3} defaultValue={t.note} dir="auto" /></label>}
  </>;
}

export default function ProjectsWorkspace({ onClose }: { onClose: () => void }) {
  const { t: tr, lang } = useI18n(), w: Word = (k) => tr(`pj.${k}` as MessageKey);
  const [b, setB] = useState<Board | null>(null), [view, setView] = useState<(typeof VIEWS)[number]>("board"), [picked, setPicked] = useState(""), [find, setFind] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState<string | null>(null), [note, setNote] = useState<string | null>(null), [sure, setSure] = useState(false), [all, setAll] = useState<Record<string, boolean>>({});
  const live = useRef(true), last = useRef(0);
  const load = useCallback(async (id: string) => {
    const n = ++last.current;
    let got = await board(id);
    if (!got.project && got.projects[0]) got = await board(got.projects[0].id);
    if (live.current && n === last.current) setB(got);
  }, []);
  const work = useCallback(async (go: () => Promise<unknown>) => {
    setBusy(true); setError(null); setNote(null);
    try { await go(); return true; } catch (e) { if (live.current) setError(say(e)); return false; } finally { if (live.current) setBusy(false); }
  }, []);
  useEffect(() => { live.current = true; void work(() => load("")); return () => { live.current = false; }; }, [load, work]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const id = b?.id ?? "", plan = b?.project, f = b?.forecast, task = plan?.tasks.find((x) => x.id === picked);
  const act = (body: object) => work(async () => { const r = await edit({ project: id, ...body }); await load(r.id); if (live.current) setNote(r.text.split(". ")[0] ?? null); });
  const open = (x: string) => { setPicked(""); setSure(false); setFind(""); void work(() => load(x)); };
  const save = () => work(async () => { const r = await board(id, true), a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([r.report ?? ""], { type: "text/markdown" })); a.download = "project.md"; a.click(); URL.revokeObjectURL(a.href); });
  const cols = useMemo(() => (plan && f ? columns(plan.tasks, f, find) : null), [plan, f, find]), ready = useMemo(() => new Set(f?.ready), [f]);
  return (
    <section className="vx-ms vx-fl vx-vl vx-pj" data-sim="" role="dialog" aria-label={w("title")} data-testid="projects-workspace" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head"><span className="vx-ms-emblem" aria-hidden /><h2>{w("title")}</h2><span className="vx-ms-note">{w("note")}</span><button type="button" className="vx-ms-x" aria-label={w("close")} onClick={onClose}>×</button></header>
      <aside className="vx-ms-side">
        <h3>{w("projects")}</h3>
        {b && b.projects.length === 0 && <p className="vx-ms-dim" data-testid="pj-none">{w("none")}</p>}
        <ul className="vx-vl-list" data-testid="pj-list">{b?.projects.map((p) => <li key={p.id}><button type="button" aria-pressed={p.id === id} onClick={() => open(p.id)}><strong dir="auto">{p.name}</strong><span>{p.done}/{p.tasks} {w("c.done")}</span></button></li>)}</ul>
        {plan && <Fold title={w("add_task")} id="add" open={plan.tasks.length === 0}><form className="vx-fl-form" onSubmit={form(async (d, el) => { if (await act({ action: "add", tasks: [{ title: text(d, "title"), ...(num(d, "days") ? { days: num(d, "days") } : {}), ...(num(d, "low") ? { low: num(d, "low") } : {}), ...(num(d, "high") ? { high: num(d, "high") } : {}), needs: list(text(d, "needs")), part: text(d, "part"), milestone: text(d, "milestone") }] })) el.reset(); })}><Fields w={w} plan={plan} /><button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="pj-add">{w("add")}</button></form></Fold>}
        {plan && <Fold title={w("add_many")} id="many"><form className="vx-fl-form" onSubmit={form(async (d, el) => { if (await act({ action: "add", lines: text(d, "lines") })) el.reset(); })}><p className="vx-ms-dim">{w("lines_note")}</p><label className="wide"><span>{w("lines")}</span><textarea name="lines" rows={6} required maxLength={7900} dir="ltr" placeholder={"Choose the sensor | 1-2-3\nBuild the rig | 5 | #1"} data-testid="pj-lines" /></label><button type="submit" className="vx-btn" disabled={busy} data-testid="pj-add-lines">{w("add")}</button></form></Fold>}
        {plan && <Fold title={w("milestones")} id="stone"><form className="vx-fl-form" onSubmit={form(async (d, el) => { if (await act({ action: "milestone", milestone: text(d, "which"), title: text(d, "title"), due: text(d, "due") })) el.reset(); })}>
          <label><span>{w("which")}</span><select name="which"><option value="">{w("new")}</option>{plan.milestones.map((m) => <option key={m.id} value={m.id}>{m.title}</option>)}</select></label>
          <label className="wide"><span>{w("name")}</span><input name="title" maxLength={120} dir="auto" data-testid="pj-stone" /></label><label><span>{w("due")}</span><input name="due" type="date" data-testid="pj-due" /></label><button type="submit" className="vx-btn" disabled={busy} data-testid="pj-add-stone">{w("save")}</button></form></Fold>}
        {plan && <Fold title={w("settings")} id="settings"><form key={`${id} ${plan.start} ${plan.people} ${plan.week.join()}`} className="vx-fl-form" onSubmit={form((d) => act({ action: "settings", start: text(d, "start"), people: num(d, "people"), week: d.getAll("week").map(Number), free: list(text(d, "free").replace(/\s+/g, ",")) }))}>
          <label><span>{w("start")}</span><input name="start" type="date" required defaultValue={plan.start} /></label><label><span>{w("people")}</span><input name="people" type="number" min={1} max={50} required defaultValue={plan.people} data-testid="pj-people" /></label>
          <fieldset className="vx-pj-week"><legend>{w("week")}</legend>{[0, 1, 2, 3, 4, 5, 6].map((d) => <label key={d}><input type="checkbox" name="week" value={d} defaultChecked={plan.week.includes(d)} /><span>{new Date(Date.UTC(2024, 0, 1 + d)).toLocaleDateString(lang === "ar" ? "ar" : "en-GB", { weekday: "short", timeZone: "UTC" })}</span></label>)}</fieldset>
          <label className="wide"><span>{w("free")}</span><input name="free" dir="ltr" placeholder="2026-12-25" defaultValue={plan.free.join(", ")} /></label><button type="submit" className="vx-btn" disabled={busy} data-testid="pj-settings">{w("save")}</button></form></Fold>}
        <Fold title={w("new_project")} id="new" open={b !== null && b.projects.length === 0}><form className="vx-fl-form" onSubmit={form(async (d, el) => { const made = { action: "create", name: text(d, "name"), goal: text(d, "goal"), lines: text(d, "lines") }; if (await work(async () => { const r = await edit(made); await load(r.id); setPicked(""); })) el.reset(); })}>
          <label className="wide"><span>{w("name")}</span><input name="name" required maxLength={200} dir="auto" data-testid="pj-name" /></label><label className="wide"><span>{w("goal")}</span><textarea name="goal" rows={2} dir="auto" /></label><label className="wide"><span>{w("lines")}</span><textarea name="lines" rows={4} maxLength={7900} dir="ltr" data-testid="pj-new-lines" /></label>
          <button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="pj-create">{w("create")}</button></form>
          <button type="button" className="vx-btn" disabled={busy} data-testid="pj-example" onClick={() => void work(async () => { const r = await edit({ action: "example" }); await load(r.id); })}>{w("example")}</button></Fold>
        {error && <p className="vx-ms-error" role="alert" data-testid="pj-error" dir="auto">{error}</p>}
        {note && <p className="vx-ms-dim" role="status" data-testid="pj-note" dir="auto">{note}</p>}
      </aside>
      <main className="vx-ms-main vx-pj-main" aria-busy={busy}>
        {!plan || !f || !cols ? <p className="vx-ms-dim">{w(b ? "start_here" : "loading")}</p> : <>
          <div className="vx-pj-top"><div className="vx-pj-views" role="group">{VIEWS.map((v) => <button key={v} type="button" className="vx-btn" aria-pressed={view === v} data-testid={`pj-view-${v}`} onClick={() => setView(v)}>{w(`v.${v}`)}</button>)}</div>
            {view === "board" && <input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder={w("find")} aria-label={w("find")} data-testid="pj-find" dir="auto" />}</div>
          {view === "board" && <div className="vx-pj-board" data-testid="pj-board">{COLUMNS.map((c) => { const l = cols[c], show = all[c] ? l : l.slice(0, MOST); return <section key={c} data-col={c}><h3>{w(`c.${c}`)} <span>{l.length}</span></h3><ul>
            {show.map((x) => { const s = f.tasks[x.id]; return <li key={x.id}><button type="button" aria-pressed={picked === x.id} data-chain={s?.chain || undefined} data-testid={`pj-card-${x.id}`} onClick={() => setPicked(x.id)}><small><em>{x.id}</em>{x.part && <span dir="auto">{x.part}</span>}<span>{x.days} {w("d")}</span></small><strong dir="auto">{x.title}</strong>
              {c === "blocked" ? <small dir="auto">{x.why}</small> : c === "waiting" ? <small>{w("after")} <bdi>{x.needs.filter((n) => plan.tasks.some((q) => q.id === n && q.status !== "done" && q.status !== "dropped")).slice(0, 5).join(", ")}</bdi></small> : c === "done" ? <small><bdi>{x.finished}</bdi></small> : s && <small>{w("until")} <bdi>{s.to}</bdi></small>}</button></li>; })}
            {l.length > show.length && <li><button type="button" onClick={() => setAll((a) => ({ ...a, [c]: true }))}>{w("more")} ({l.length - show.length})</button></li>}</ul></section>; })}</div>}
          {view === "plan" && (plan.tasks.length ? <Gantt plan={plan} f={f} w={w} picked={picked} pick={setPicked} lang={lang} /> : <p className="vx-ms-dim">{w("no_tasks")}</p>)}
          {view === "decisions" && <div className="vx-vl-stack vx-pj-scroll"><form className="vx-fl-form vx-pj-decide" onSubmit={form(async (d, el) => { if (await act({ action: "decide", what: text(d, "what"), why: text(d, "why"), instead: text(d, "instead"), replaces: text(d, "replaces"), about: list(text(d, "about")) })) el.reset(); })}>
            <label className="wide"><span>{w("what")}</span><input name="what" required maxLength={1000} dir="auto" data-testid="pj-what" /></label><label className="wide"><span>{w("reason")}</span><input name="why" required maxLength={2000} dir="auto" data-testid="pj-reason" /></label><label className="wide"><span>{w("instead")}</span><input name="instead" dir="auto" /></label>
            <label className="wide"><span>{w("about")}</span><input name="about" dir="ltr" placeholder="T3, T4" /></label><label className="wide"><span>{w("replaces")}</span><select name="replaces"><option value="">–</option>{plan.decisions.filter((d) => !d.replaced).map((d) => <option key={d.id} value={d.id}>{d.id} {d.what.slice(0, 50)}</option>)}</select></label><button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="pj-decide">{w("decide")}</button></form>
            <ol className="vx-pj-decisions" data-testid="pj-decisions">{[...plan.decisions].reverse().map((d) => <li key={d.id} data-old={d.replaced || undefined}><header><em>{d.id}</em><strong dir="auto">{d.what}</strong><time>{d.at.slice(0, 10)}</time></header><p dir="auto">{d.why}</p>{d.instead && <p className="vx-ms-dim" dir="auto">{w("not_taken")} {d.instead}</p>}{(d.tasks.length > 0 || d.replaced || d.replaces) && <p className="vx-ms-dim"><bdi>{d.tasks.join(", ")}</bdi>{d.replaces && ` ${w("replaces")} ${d.replaces}`}{d.replaced && ` ${w("replaced_by")} ${d.replaced}`}</p>}</li>)}</ol>
            {plan.decisions.length === 0 && <p className="vx-ms-dim">{w("no_decisions")}</p>}</div>}
          {view === "log" && <ol className="vx-pj-log vx-pj-scroll">{[...plan.log].reverse().map((x, i) => <li key={i}><time>{x.at.slice(0, 16).replace("T", " ")}</time><span dir="auto">{x.text}</span></li>)}</ol>}
        </>}
      </main>
      <aside className="vx-ms-verify" data-testid="pj-side">
        {plan && f && (task ? <Detail t={task} plan={plan} f={f} w={w} act={act} busy={busy} close={() => setPicked("")} /> : <>
          <h3 dir="auto" className="vx-pj-name">{b?.name}</h3>
          {plan.goal && <p className="vx-ms-dim" dir="auto">{plan.goal}</p>}
          <div className="vx-pj-progress" role="img" aria-label={`${w("progress")} ${Math.round(f.progress * 100)} %`}><i style={{ width: `${f.progress * 100}%` }} /></div>
          <dl className="vx-fl-tiles" data-testid="pj-tiles">
            <div><dt>{w("progress")}</dt><dd>{Math.round(f.progress * 100)} %</dd></div><div><dt>{w("planned_end")}</dt><dd><bdi>{f.end ?? "–"}</bdi>{f.end_chance !== null && f.end_chance !== undefined && <small data-testid="pj-chance"> {w("holds_at")} {f.end_chance < 0.01 ? "< 1" : Math.round(f.end_chance * 100)} %</small>}</dd></div><div><dt>{w("even_end")}</dt><dd><bdi>{f.p50 ?? "–"}</bdi></dd></div><div><dt>{w("likely_end")}</dt><dd><bdi>{f.p80 ?? "–"}</bdi></dd></div><div><dt>{w("days_left")}</dt><dd>{Number(f.days.toFixed(1))}</dd></div></dl>
          {f.milestones.length > 0 && <><h3>{w("milestones")}</h3><table className="vx-fz-table vx-pj-stones"><thead><tr><th>{w("name")}</th><th>{w("c.done")}</th><th>{w("likely")}</th><th>{w("due")}</th></tr></thead><tbody>{f.milestones.map((m) => <tr key={m.id} data-bad={(m.chance !== null && m.chance < 0.5) || undefined}><td dir="auto">{m.title}</td><td>{m.done}/{m.tasks}</td><td><bdi>{m.likely ?? "–"}</bdi></td><td><bdi>{m.due || "–"}</bdi>{m.chance !== null && <small>{w("chance")} {Math.round(m.chance * 100)} %</small>}</td></tr>)}</tbody></table></>}
          {f.ready.length > 0 && <><h3>{w("next")}</h3><ul className="vx-pj-next">{f.ready.slice(0, 5).map((k) => <li key={k}><button type="button" onClick={() => setPicked(k)} dir="auto"><em>{k}</em> {plan.tasks.find((x) => x.id === k)?.title}</button></li>)}</ul></>}
          <h3>{w("holds")}</h3><p className="vx-ms-dim">{w("holds_note")}</p>
          <ul className="vx-pj-next">{f.chain.slice(0, 6).map((k) => <li key={k}><button type="button" onClick={() => setPicked(k)} dir="auto"><em>{k}</em> {plan.tasks.find((x) => x.id === k)?.title}{ready.has(k) && ` · ${w("c.ready")}`}</button></li>)}</ul>
          <p className="vx-ms-dim" data-testid="pj-basis">{f.pace ? `${w("pace")} ${f.pace.toFixed(2)}` : w("no_pace")} {f.runs > 0 && `${w("from_runs")} ${f.runs}.`}</p>
          <div className="vx-pj-foot"><button type="button" className="vx-btn" disabled={busy} onClick={() => void save()} data-testid="pj-report">{w("report")}</button><button type="button" className="vx-btn vx-vl-danger" disabled={busy} data-testid="pj-delete" onClick={() => { if (!sure) { setSure(true); return; } void work(async () => { await remove(id); setSure(false); setB(null); await load(""); }); }}>{w(sure ? "delete_sure" : "delete")}</button></div>
        </>)}
      </aside>
    </section>
  );
}
