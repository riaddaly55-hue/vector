/** The window shared by the calculation labs (headset, lighting): views at the left with a form each,
 * a drawing in the middle, values, text and charts at the right. Every run goes through Guardian. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { LineChart } from "../flight/LineChart";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { pick, type Data } from "../sensors/spec";
import type { Field, Head, Plot } from "./form";
import "../missions/missions.css";
import "../flight/flight.css";
import "../sensors/sensors.css";
import "../headset/headset.css";

/** longest table the tools take; a cut one would lose the end of the test */
const MOST = 200_000;
interface Answer { execution: { status: string; error: { message?: string } | null }; output: { data: Data; text: string; verdict?: string } | null }
export interface Result { body: Data; data: Data; text: string }
const show = (v: number, unit: string, share: boolean) => `${share ? Number((v * 100).toPrecision(3)) : Number(v.toPrecision(v >= 1000 ? 4 : 3))}${unit === "°" || !unit ? unit : ` ${unit}`}`;

export interface Lab<M extends string> {
  /** prefix of the words and test ids: "hs" */
  id: string;
  /** REST path and class of the window */
  route: string;
  /** another REST path for some views */
  path?: (m: M) => string;
  /** views that take a minute: they wait for the button, and show this meanwhile */
  slow?: readonly M[];
  waiting?: ReactNode;
  name: string;
  modes: readonly M[];
  spec: Record<M, Field[]>;
  heads: Record<M, Head[]>;
  fill: (m: M, value: (f: Field) => string) => { body: Data } | { wrong: Field };
  /** choices shown as they are, without a translated label */
  plain: (f: Field) => boolean;
  /** values that are shares, shown in percent */
  share: RegExp;
  /** sizes that work for a choice in the first field of a view */
  start?: Partial<Record<M, Record<string, Record<string, string>>>>;
  plots: (m: M, d: Data, name: (k: MessageKey) => string) => Plot[];
  /** how many charts belong in the middle */
  big: (m: M) => number;
  stage: (m: M, r: Result) => ReactNode;
  more?: (m: M, r: Result) => ReactNode;
  /** views that are no calculation: they bring their own columns and get the buttons of the views */
  live?: Partial<Record<M, (tabs: ReactNode) => ReactNode>>;
}

export function LabWorkspace<M extends string>({ lab, onClose }: { lab: Lab<M>; onClose: () => void }) {
  const { t, lang } = useI18n();
  const { id: P, spec: SPEC, heads: HEADS } = lab, word = (k: string) => t(`${P}.${k}` as MessageKey), tid = (k: string) => `${P}-${k}`;
  const visible = (m: M, first: string) => SPEC[m].filter((x) => !x.when || x.when.includes(first));
  const [mode, setMode] = useState<M>(lab.modes[0]!), [values, setValues] = useState<Record<string, string>>({}), [res, setRes] = useState<Partial<Record<M, Result>>>({});
  const [busy, setBusy] = useState<M | null>(null), [error, setError] = useState<string | null>(null), live = useRef(true), last = useRef(0);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const run = useCallback(async (m: M, v: Record<string, string>) => {
    const value = (f: Field) => v[`${m}.${f.key}`] ?? f.init, made = lab.fill(m, value);
    if ("wrong" in made) { setError(`${t(`${P}.f.${made.wrong.key}` as MessageKey)}: ${value(made.wrong)}`); return; }
    const id = ++last.current;
    setError(null);
    setBusy(m);
    try {
      const a = await api.post<Answer>(`/${lab.path?.(m) ?? lab.route}/${m}`, made.body);
      if (!live.current || id !== last.current) return;
      if (!a.output) throw new Error(a.execution.error?.message ?? a.execution.status);
      const failed = pick(a.output.data, "error.message");
      if (typeof failed === "string") throw new Error(failed);
      setRes((s) => ({ ...s, [m]: { body: made.body, ...a.output! } }));
    } catch (e) {
      if (live.current && id === last.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (live.current && id === last.current) setBusy(null);
    }
  }, [t, lab, P]);
  // each view opens with a worked generic example
  useEffect(() => { if (!res[mode] && !lab.slow?.includes(mode) && !lab.live?.[mode]) void run(mode, values); }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps

  const top = SPEC[mode][0], first = top ? values[`${mode}.${top.key}`] ?? top.init : "", r = res[mode], d = r?.data ?? {}, charts = r ? lab.plots(mode, d, t) : [], big = lab.big(mode);
  const on = (f: Field, v: string) => {
    const next = { ...values, [`${mode}.${f.key}`]: v };
    // another kind needs other sizes: start from a set that works
    const set = f === SPEC[mode][0] ? lab.start?.[mode]?.[v] : undefined;
    if (set) Object.assign(next, Object.fromEntries(Object.entries(set).map(([k, x]) => [`${mode}.${k}`, x])));
    setValues(next);
    if (f.options || f.check) void run(mode, next);
  };
  const tabs = <div className="vx-fl-modes" role="group">{lab.modes.map((m) => <button key={m} type="button" className="vx-btn" aria-pressed={mode === m} data-testid={tid(`mode-${m}`)} onClick={() => { setMode(m); setError(null); }}>{word(`mode.${m}`)}</button>)}</div>;
  return (
    <section className={`vx-ms vx-fl vx-sn vx-hs vx-${P}`} data-sim="" role="dialog" aria-label={word("title")} data-testid={lab.name} dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{word("title")}</h2>
        <span className="vx-ms-note">{word("note")}</span>
        <button type="button" className="vx-ms-x" aria-label={word("close")} onClick={onClose}>×</button>
      </header>
      {lab.live?.[mode] ? lab.live[mode]!(tabs) : <>
      <aside className="vx-ms-side">
        {tabs}
        <form className="vx-fl-form" onSubmit={(e) => { e.preventDefault(); void run(mode, values); }}>
          {visible(mode, first).map((f) => {
            const id = `${mode}.${f.key}`, v = values[id] ?? f.init, test = tid(f.key), label = word(`f.${f.key}`);
            if (f.check) return <label key={id} className="check"><input type="checkbox" checked={v === "1"} data-testid={test} onChange={(e) => on(f, e.target.checked ? "1" : "0")} /><span>{label}</span></label>;
            return <label key={id} className={f.rows ? "wide" : undefined}><span>{label}</span>
              {f.options ? <select value={v} data-testid={test} onChange={(e) => on(f, e.target.value)}>{f.options.map((o) => <option key={o} value={o}>{lab.plain(f) ? o.toUpperCase() : word(`o.${o}`)}</option>)}</select>
                : f.rows ? <><textarea dir="ltr" rows={f.short ?? (f.text ? 5 : 3)} value={v} data-testid={test} onChange={(e) => on(f, e.target.value)} />
                  {f.text && !f.short && <span className="vx-tl-file"><span className="vx-btn" aria-hidden>{word("open")}</span><input type="file" accept=".csv,.txt,.tsv,text/*" aria-label={word("open")} data-testid={tid("file")} onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) void file.text().then((s) => { if (s.length > MOST) { setError(word("too_big")); return; } const next = { ...values, [id]: s }; setValues(next); void run(mode, next); }); }} /></span>}</>
                  : f.list ? <input dir="ltr" value={v} data-testid={test} onChange={(e) => on(f, e.target.value)} />
                    : <input type="number" step="any" value={v} data-testid={test} onChange={(e) => on(f, e.target.value)} />}
            </label>;
          })}
          <button type="submit" className="vx-btn vx-btn--primary" disabled={busy !== null} data-testid={tid("run")}>{word(busy === mode ? "running" : "run")}</button>
        </form>
        {error && <p className="vx-ms-error" role="alert" data-testid={tid("error")}>{error}</p>}
      </aside>
      <main className="vx-ms-main vx-fl-main">
        {!r || (busy === mode && lab.slow?.includes(mode)) ? (busy === mode && lab.waiting) || <p className="vx-ms-dim">{word(busy ? "running" : "empty")}</p>
          : lab.stage(mode, r) ?? <div className="vx-sn-plots" data-testid={tid("plots")}>{charts.slice(0, big).map((c) => <LineChart key={c.id} title={c.unit ? `${t(c.title)} (${c.unit})` : t(c.title)} xLabel={c.x} series={c.series} marks={c.marks} testId={tid(`chart-${c.id}`)} />)}</div>}
      </main>
      <aside className="vx-ms-verify" data-testid={tid("results")} aria-busy={busy === mode}>
        {r && <>
          <dl className="vx-fl-tiles">{HEADS[mode].map(([path, unit, bad]) => {
            const v = pick(d, path);
            return typeof v === "number" ? <div key={path} data-bad={bad?.(v) || undefined}><dt>{word(`h.${path}`)}</dt><dd><bdi>{path === "longest_m" && d.beyond ? "> " : ""}{show(v, unit, lab.share.test(path))}</bdi></dd></div> : null;
          })}</dl>
          <p className="vx-fl-text" role="status" data-testid={tid("text")} dir="ltr">{r.text}</p>
          {charts.slice(big).map((c) => <LineChart key={c.id} title={c.unit ? c.unit ? `${t(c.title)} (${c.unit})` : t(c.title) : t(c.title)} xLabel={c.x} series={c.series} marks={c.marks} testId={tid(`chart-${c.id}`)} />)}
          {lab.more?.(mode, r)}
        </>}
      </aside>
      </>}
    </section>
  );
}
