/** Actuators and mechanisms workspace (Directive #6 M3): motors, servo axes, gear drives, screws,
 * belts, shafts, bearings and small elements, each with its calculation and a moving 3D drawing.
 * Every run goes through Guardian (``actuator.*``). */
import { useCallback, useEffect, useRef, useState } from "react";
import { usePlayback } from "../viewer/usePlayback";
import { api } from "../api/client";
import { LineChart, type Mark, type Series } from "../flight/LineChart";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { createActuatorScene, type ActuatorScene } from "./actuatorScene";
import { flatten, HEADS, MODES, parseRows, pick, SPEC, toolOf, type Data, type Mode } from "./spec";
import "../missions/missions.css";
import "../flight/flight.css";
import "./actuators.css";

interface Output { data: Data; text: string }
interface Answer { execution: { status: string; error: { message?: string } | null }; output: Output | null }
interface Result { mode: Mode; out: Output; body: Data }
const TAU = 2 * Math.PI, RATES = [0.25, 0.5, 1, 2, 4], TURNS_PER_S = 0.25;
const arr = (d: Data, path: string) => (pick(d, path) as number[] | undefined) ?? [];
const short = (v: unknown) => (typeof v === "number" ? (v !== 0 && (Math.abs(v) >= 1e6 || Math.abs(v) < 1e-3) ? v.toExponential(2) : String(Number(v.toPrecision(4)))) : String(v));

/** The moving drawing with its transport: the input angle, or the simulated time for a servo. */
function Stage({ r }: { r: Result }) {
  const { t } = useI18n();
  const canvas = useRef<HTMLCanvasElement>(null), scene = useRef<ActuatorScene | null>(null);
  const [turn, setTurn] = useState(0), [playing, setPlaying] = useState(true), [rate, setRate] = useState(1), [ok, setOk] = useState(true);
  usePlayback(setPlaying);
  const end = r.mode === "servo" ? (arr(r.out.data, "simulation.log.t_s").at(-1) ?? 1) : 0;
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const s = createActuatorScene(c, toolOf(r.mode), r.out.data, r.body);
    scene.current = s;
    setOk(s !== null);
    if (!s) return;
    const watch = new ResizeObserver(() => s.resize());
    watch.observe(c);
    return () => { watch.disconnect(); s.dispose(); scene.current = null; };
  }, [r]);
  useEffect(() => { scene.current?.seek(turn); }, [turn, r]);
  useEffect(() => {
    if (!playing) return;
    let raf = 0, last = performance.now();
    const speed = rate * TAU * (end ? 1 / end : TURNS_PER_S);
    const step = (now: number) => { const dt = Math.min(0.1, Math.max(0, now - last) / 1000); last = now; setTurn((v) => v + dt * speed); raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, rate, end]);
  const deg = ((turn % TAU) * 360) / TAU, twist = Number(pick(r.out.data, "deflection_deg") ?? 0);
  const tool = toolOf(r.mode);
  const note = tool === "servo" ? t("ac.servo_scene") : tool === "shaft" ? t("ac.shaft_scene") : tool.endsWith("_screw") ? t("ac.screw_scene")
    : tool === "series_elastic" ? t("ac.spring_scene").replace("{n}", short(Math.min(0.35, Math.max((twist * Math.PI) / 180, 0.16)) / ((twist * Math.PI) / 180 || 1)))
      : tool === "motor" || tool === "bearing" || r.mode === "coupling" || r.mode === "universal_joint" ? t("ac.generic") : r.mode === "cable" ? t("ac.cable_scene") : tool === "element" ? t("ac.scale_scene") : t("ac.slow");
  return (
    <>
      <div className="vx-fl-stage">
        <canvas ref={canvas} data-testid="ac-canvas" aria-label={t(`ac.mode.${r.mode}`)} role="img" />
        <p className="vx-fl-legend">{note}</p>
        {!ok && <p role="status">{t("ac.nowebgl")}</p>}
      </div>
      <div className="vx-fl-transport">
        <button type="button" className="vx-btn" data-testid="ac-play" onClick={() => setPlaying(!playing)}>{t(playing ? "ac.pause" : "ac.play")}</button>
        <input type="range" min={0} max={360} step={0.5} value={deg} aria-label={t(end ? "ac.time" : "ac.angle")} data-testid="ac-angle" onChange={(e) => { setPlaying(false); setTurn((v) => Math.floor(v / TAU) * TAU + (Number(e.target.value) / 360) * TAU); }} />
        <output>{end ? `${((deg / 360) * end).toFixed(2)} / ${end.toFixed(1)} s` : `${deg.toFixed(0)}°`}</output>
        <select value={rate} aria-label={t("ac.rate")} onChange={(e) => setRate(Number(e.target.value))}>{RATES.map((v) => <option key={v} value={v}>{v}×</option>)}</select>
      </div>
    </>
  );
}

function Charts({ r }: { r: Result }) {
  const { t } = useI18n(), d = r.out.data;
  const one = (name: MessageKey, x: string, y: string): Series[] => [{ name: t(name), x: arr(d, x), y: arr(d, y) }];
  const list: [MessageKey, string, string, Series[]][] = [];
  let marks: Mark[] = [];
  if (r.mode === "motor") {
    marks = [{ x: Number(pick(d, "nominal.torque_nm")), label: t("ac.c.cont") }];
    list.push(["ac.c.speed", "rpm", "N·m", one("ac.c.speed", "curves.torque_nm", "curves.speed_rpm")], ["ac.c.current", "A", "N·m", one("ac.c.current", "curves.torque_nm", "curves.current_a")], ["ac.c.eta", "", "N·m", one("ac.c.eta", "curves.torque_nm", "curves.efficiency")], ["ac.c.power", "W", "N·m", one("ac.c.power", "curves.torque_nm", "curves.power_w")]);
    if (pick(d, "heating.t_s")) list.push(["ac.c.heat", "°C", "s", one("ac.c.heat", "heating.t_s", "heating.winding_c")]);
  } else if (r.mode === "servo") {
    const L = "simulation.log.";
    list.push(["ac.c.pos", "°", "s", [...one("ac.c.actual", `${L}t_s`, `${L}angle_deg`), { name: t("ac.c.target"), x: arr(d, `${L}t_s`), y: arr(d, `${L}target_deg`), dashed: true }]], ["ac.c.err", "°", "s", one("ac.c.err", `${L}t_s`, `${L}error_deg`)], ["ac.c.current", "A", "s", one("ac.c.current", `${L}t_s`, `${L}current_a`)], ["ac.c.torque", "N·m", "s", one("ac.c.torque", "size.log.t_s", "size.log.torque_nm")]);
  } else if (r.mode === "shaft") {
    list.push(["ac.c.moment", "N·m", "mm", one("ac.c.moment", "plot.x_mm", "plot.moment_nm")], ["ac.c.defl", "mm", "mm", one("ac.c.defl", "plot.x_mm", "plot.deflection_mm")]);
  }
  return <>{list.map(([title, unit, x, series]) => <LineChart key={title} title={unit ? `${t(title)} (${unit})` : t(title)} xLabel={x} series={series} marks={x === "N·m" ? marks : undefined} testId={`ac-chart-${title.slice(5)}`} />)}</>;
}

export default function ActuatorWorkspace({ onClose }: { onClose: () => void }) {
  const { t, lang } = useI18n();
  const [mode, setMode] = useState<Mode>("planetary");
  const [values, setValues] = useState<Record<string, string>>({});
  const [res, setRes] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const live = useRef(true), last = useRef(0);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const run = useCallback(async (m: Mode, v: Record<string, string>) => {
    const id = ++last.current;
    const body: Data = {}, motor: Data = {};
    for (const f of SPEC[m]) {
      const raw = (v[`${m}.${f.key}`] ?? f.init).trim();
      if (raw === "") continue;
      const value = f.rows ? parseRows(raw, f.rows) : f.options && !f.numeric ? raw : Number(raw);
      if (value === null || (typeof value === "number" && !Number.isFinite(value))) { setError(`${t(f.label)}: ${raw}`); return; }
      (f.motor ? motor : body)[f.key] = f.rows === 2 && f.single ? (value as number[][])[0] : value;
    }
    if (m === "servo") body.motor = motor;
    setError(null);
    setBusy(true);
    const tool = toolOf(m), sent = tool === "element" ? { element: { kind: m, ...body } } : body;
    try {
      const a = await api.post<Answer>(`/actuators/${tool}`, sent);
      if (!live.current || id !== last.current) return;
      if (!a.output) throw new Error(a.execution.error?.message ?? a.execution.status);
      setRes({ mode: m, out: a.output, body: sent });
    } catch (e) {
      if (live.current && id === last.current) { setError(e instanceof Error ? e.message : String(e)); setRes(null); }
    } finally {
      if (live.current && id === last.current) setBusy(false);
    }
  }, [t]);
  // each drive opens with a worked generic example
  useEffect(() => { void run(mode, values); }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = res?.mode === mode ? res : null;
  const flat = shown ? flatten(shown.out.data) : [];
  const assumed = (shown?.out.data.assumed as string[] | undefined) ?? [];
  return (
    <section className="vx-ms vx-fl vx-ac" data-sim="" role="dialog" aria-label={t("ac.title")} data-testid="actuators" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("ac.title")}</h2>
        <span className="vx-ms-note">{t("ac.note")}</span>
        <button type="button" className="vx-ms-x" aria-label={t("ac.close")} onClick={onClose}>×</button>
      </header>
      <aside className="vx-ms-side">
        <div className="vx-fl-modes" role="group">
          {MODES.map((m) => <button key={m} type="button" className="vx-btn" aria-pressed={mode === m} data-testid={`ac-mode-${m}`} onClick={() => { setMode(m); setError(null); }}>{t(`ac.mode.${m}`)}</button>)}
        </div>
        <form className="vx-fl-form" onSubmit={(e) => { e.preventDefault(); void run(mode, values); }}>
          {SPEC[mode].map((f) => {
            const id = `${mode}.${f.key}`, value = values[id] ?? f.init, on = (v: string) => setValues((s) => ({ ...s, [id]: v }));
            return (
              <label key={id} className={f.rows ? "wide" : undefined}>
                <span>{t(f.label)}</span>
                {f.options ? <select value={value} data-testid={`ac-${f.key}`} onChange={(e) => on(e.target.value)}>{f.options.map(([v, l]) => <option key={v} value={v}>{l.startsWith("ac.") ? t(l as MessageKey) : l}</option>)}</select>
                  : f.rows ? <textarea dir="ltr" rows={f.single ? 1 : 3} value={value} data-testid={`ac-${f.key}`} onChange={(e) => on(e.target.value)} />
                    : <input type="number" step="any" value={value} data-testid={`ac-${f.key}`} onChange={(e) => on(e.target.value)} />}
              </label>
            );
          })}
          <button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="ac-run">{t(busy ? "ac.running" : "ac.run")}</button>
        </form>
        {error && <p className="vx-ms-error" role="alert" data-testid="ac-error">{error}</p>}
      </aside>
      <main className="vx-ms-main vx-fl-main">
        {shown ? <Stage key={shown.out.text} r={shown} /> : <p className="vx-ms-dim">{t(busy ? "ac.running" : "ac.empty")}</p>}
      </main>
      <aside className="vx-ms-verify" data-testid="ac-results">
        {shown && <>
          <dl className="vx-fl-tiles">
            {HEADS[mode].map(([path, label, unit, limit]) => {
              const v = pick(shown.out.data, path);
              if (v === undefined || v === null) return null;
              const bad = (v === false && unit !== "?") || (limit !== undefined && typeof v === "number" && v < limit);
              return <div key={path} data-bad={bad || undefined}><dt>{t(label)}</dt><dd><bdi>{typeof v === "boolean" ? t(unit === "?" ? (v ? "ac.yes" : "ac.no") : v ? "ac.ok" : "ac.bad") : unit === "%" ? `${(Number(v) * 100).toFixed(1)} %` : `${short(v)}${unit && ` ${unit}`}`}</bdi></dd></div>;
            })}
          </dl>
          <p className="vx-fl-text" role="status" data-testid="ac-text" dir="ltr">{shown.out.text}</p>
          <Charts r={shown} />
          {assumed.length > 0 && <details><summary>{t("ac.assumed")}</summary><ul dir="ltr">{assumed.map((a) => <li key={a}>{a}</li>)}</ul></details>}
          <details data-testid="ac-all"><summary>{t("ac.all")}</summary>
            <table className="vx-fz-table" dir="ltr"><thead><tr><th>{t("ac.quantity")}</th><th>{t("ac.value")}</th></tr></thead><tbody>{flat.map(([k, v]) => <tr key={k}><td>{k}</td><td>{typeof v === "boolean" ? (v ? "yes" : "no") : short(v)}</td></tr>)}</tbody></table>
          </details>
        </>}
      </aside>
    </section>
  );
}
