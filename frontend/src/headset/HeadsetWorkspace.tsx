/** Headset workspace (Directive #6 M6): display optics, displays, overlay registration, head
 * tracking, microphones, loudspeaker, radio links, fit and surroundings. Every run goes through
 * Guardian (``headset.*``); no device is connected. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { LineChart } from "../flight/LineChart";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { pick, type Data } from "../sensors/spec";
import { OpticsStage } from "./OpticsStage";
import { OverlayStage } from "./OverlayStage";
import { DisplayList, FitStage, RadioStage, Surroundings } from "./panels";
import { SoundStage } from "./SoundStage";
import { bodyOf, headKey, HEADS, MODES, plain, plots, SPEC, visible, type Field, type Mode } from "./spec";
import "../missions/missions.css";
import "../flight/flight.css";
import "../sensors/sensors.css";
import "./headset.css";

interface Answer { execution: { status: string; error: { message?: string } | null }; output: { data: Data; text: string; verdict?: string } | null }
interface Result { body: Data; data: Data; text: string }
const show = (v: number, unit: string, share: boolean) => `${share ? Number((v * 100).toPrecision(3)) : Number(v.toPrecision(v >= 1000 ? 4 : 3))}${unit === "°" || !unit ? unit : ` ${unit}`}`;

export default function HeadsetWorkspace({ onClose }: { onClose: () => void }) {
  const { t, lang } = useI18n();
  const [mode, setMode] = useState<Mode>("optics"), [values, setValues] = useState<Record<string, string>>({}), [res, setRes] = useState<Partial<Record<Mode, Result>>>({});
  const [busy, setBusy] = useState<Mode | null>(null), [error, setError] = useState<string | null>(null), live = useRef(true), last = useRef(0);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const run = useCallback(async (m: Mode, v: Record<string, string>) => {
    const value = (f: Field) => v[`${m}.${f.key}`] ?? f.init, made = bodyOf(m, value);
    if ("wrong" in made) { setError(`${t(`hs.f.${made.wrong.key}` as MessageKey)}: ${value(made.wrong)}`); return; }
    const id = ++last.current;
    setError(null);
    setBusy(m);
    try {
      const a = await api.post<Answer>(`/headset/${m}`, made.body);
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
  }, [t]);
  // each view opens with a worked generic example
  useEffect(() => { if (!res[mode]) void run(mode, values); }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps

  const first = values[`${mode}.${SPEC[mode][0]!.key}`] ?? SPEC[mode][0]!.init, r = res[mode], d = r?.data ?? {}, charts = r ? plots(mode, d, t) : [], big = mode === "track" || mode === "speaker" ? 2 : 0;
  const on = (f: Field, v: string) => {
    const next = { ...values, [`${mode}.${f.key}`]: v };
    // a mirror design needs other sizes than a lens: start from a set that works
    if (mode === "optics" && f.key === "kind") Object.assign(next, Object.fromEntries(Object.entries(START[v] ?? {}).map(([k, x]) => [`optics.${k}`, x])));
    setValues(next);
    if (f.options || f.check) void run(mode, next);
  };
  return (
    <section className="vx-ms vx-fl vx-sn vx-hs" data-sim="" role="dialog" aria-label={t("hs.title")} data-testid="headset" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("hs.title")}</h2>
        <span className="vx-ms-note">{t("hs.note")}</span>
        <button type="button" className="vx-ms-x" aria-label={t("hs.close")} onClick={onClose}>×</button>
      </header>
      <aside className="vx-ms-side">
        <div className="vx-fl-modes" role="group">{MODES.map((m) => <button key={m} type="button" className="vx-btn" aria-pressed={mode === m} data-testid={`hs-mode-${m}`} onClick={() => { setMode(m); setError(null); }}>{t(`hs.mode.${m}`)}</button>)}</div>
        <form className="vx-fl-form" onSubmit={(e) => { e.preventDefault(); void run(mode, values); }}>
          {visible(mode, first).map((f) => {
            const id = `${mode}.${f.key}`, v = values[id] ?? f.init, test = `hs-${f.key}`, label = t(`hs.f.${f.key}` as MessageKey);
            if (f.check) return <label key={id} className="check"><input type="checkbox" checked={v === "1"} data-testid={test} onChange={(e) => on(f, e.target.checked ? "1" : "0")} /><span>{label}</span></label>;
            return <label key={id} className={f.rows ? "wide" : undefined}><span>{label}</span>
              {f.options ? <select value={v} data-testid={test} onChange={(e) => on(f, e.target.value)}>{f.options.map((o) => <option key={o} value={o}>{plain(f) ? o.toUpperCase() : t(`hs.o.${o}` as MessageKey)}</option>)}</select>
                : f.rows ? <textarea dir="ltr" rows={3} value={v} data-testid={test} onChange={(e) => on(f, e.target.value)} />
                  : f.list ? <input dir="ltr" value={v} data-testid={test} onChange={(e) => on(f, e.target.value)} />
                    : <input type="number" step="any" value={v} data-testid={test} onChange={(e) => on(f, e.target.value)} />}
            </label>;
          })}
          <button type="submit" className="vx-btn vx-btn--primary" disabled={busy !== null} data-testid="hs-run">{t(busy === mode ? "hs.running" : "hs.run")}</button>
        </form>
        {error && <p className="vx-ms-error" role="alert" data-testid="hs-error">{error}</p>}
      </aside>
      <main className="vx-ms-main vx-fl-main">
        {!r ? <p className="vx-ms-dim">{t(busy ? "hs.running" : "hs.empty")}</p>
          : mode === "optics" ? <OpticsStage d={d} body={r.body} />
            : mode === "overlay" ? <OverlayStage d={d} />
              : mode === "microphones" ? <SoundStage d={d} body={r.body} />
                : mode === "radio" ? <RadioStage d={d} />
                  : mode === "fit" ? <FitStage d={d} body={r.body} />
                    : mode === "display" ? <DisplayList d={d} />
                      : mode === "surroundings" ? <Surroundings d={d} />
                        : <div className="vx-sn-plots" data-testid="hs-plots">{charts.slice(0, big).map((c) => <LineChart key={c.id} title={`${t(c.title)} (${c.unit})`} xLabel={c.x} series={c.series} marks={c.marks} testId={`hs-chart-${c.id}`} />)}</div>}
      </main>
      <aside className="vx-ms-verify" data-testid="hs-results" aria-busy={busy === mode}>
        {r && <>
          <dl className="vx-fl-tiles">{HEADS[mode].map(([path, unit, bad]) => {
            const v = pick(d, path);
            return typeof v === "number" ? <div key={path} data-bad={bad?.(v) || undefined}><dt>{t(headKey(path))}</dt><dd><bdi>{path === "longest_m" && d.beyond ? "> " : ""}{show(v, unit, /^(people|reliable)/.test(path))}</bdi></dd></div> : null;
          })}</dl>
          <p className="vx-fl-text" role="status" data-testid="hs-text" dir="ltr">{r.text}</p>
          {charts.slice(big).map((c) => <LineChart key={c.id} title={c.unit ? `${t(c.title)} (${c.unit})` : t(c.title)} xLabel={c.x} series={c.series} marks={c.marks} testId={`hs-chart-${c.id}`} />)}
          {(mode === "track" || mode === "microphones" || mode === "overlay") && <p role="note">{t("hs.simulated")}</p>}
        </>}
      </aside>
    </section>
  );
}

/** Sizes that work for each kind of optics. */
const START: Record<string, Record<string, string>> = {
  singlet: { focal_mm: "50", lens_mm: "45", eye_relief_mm: "15", display_w_mm: "45", display_h_mm: "45", pixels_w: "1440", pixels_h: "1440" },
  aspheric: { focal_mm: "50", lens_mm: "45", eye_relief_mm: "15", display_w_mm: "45", display_h_mm: "45", pixels_w: "1440", pixels_h: "1440" },
  eyepiece: { focal_mm: "30", lens_mm: "24", eye_relief_mm: "8", display_w_mm: "15.6", display_h_mm: "8.7", pixels_w: "1920", pixels_h: "1080" },
  birdbath: { focal_mm: "40", lens_mm: "36", eye_relief_mm: "16", display_w_mm: "15.6", display_h_mm: "8.7", pixels_w: "1920", pixels_h: "1080", display_nits: "1800" },
  combiner: { focal_mm: "100", lens_mm: "90", eye_relief_mm: "85", display_w_mm: "40", display_h_mm: "20", pixels_w: "1280", pixels_h: "640", display_nits: "1000" },
};
