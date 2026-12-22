/** Propulsion and flight workspace (Directive #6 M1): flight simulation with 3D playback, plus
 * propeller, hover and turbojet calculators. Every run goes through Guardian (``flight.*``). */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { createFlightScene, type FlightScene } from "./flightScene";
import { LineChart } from "./LineChart";
import { parseWaypoints, type FlightLog } from "./playback";
import "../missions/missions.css";
import "./flight.css";

type Mode = "simulate" | "propeller" | "hover" | "turbojet";
const MODES: Mode[] = ["simulate", "propeller", "hover", "turbojet"];
interface Point { J: number; CT: number; CP: number; efficiency: number }
interface SimData { vehicle: { rotors: number; arm_m: number }; log: FlightLog; summary: { crashed_at_s: number | null; assumptions: string[] } }
interface PropData { sweep: Point[]; checked: boolean; accuracy: string; basis: string }
interface Output { data: Record<string, unknown>; text: string }
interface Answer { execution: { status: string; error: { message?: string } | null }; output: Output | null }
interface Result { mode: Mode; out: Output; fail: { motor: number; at: number } | null }

const FIELDS: Record<Exclude<Mode, "simulate">, [key: string, label: MessageKey, initial: string][]> = {
  propeller: [["diameter_in", "fl.diameter_in", "10"], ["pitch_in", "fl.pitch_in", "7"], ["blades", "fl.blades", "2"], ["rpm", "fl.rpm", "5000"]],
  hover: [["mass_kg", "fl.mass", "1.5"], ["diameter_m", "fl.diameter_m", "0.25"], ["rotors", "fl.rotors", "4"], ["figure_of_merit", "fl.fom", "0.65"], ["battery_wh", "fl.battery", "74"]],
  turbojet: [["pressure_ratio", "fl.pr", "4"], ["turbine_inlet_k", "fl.tit", "1100"], ["flight_mach", "fl.mach", "0"], ["thrust_n", "fl.thrust", "400"]],
};
const START = "0 0 0 2\n4 2 0 2\n8 2 2 3\n12 0 0 2";
const num = (v: unknown) => (typeof v === "number" ? (Math.abs(v) >= 1e5 ? v.toExponential(3) : String(Number(v.toPrecision(4)))) : String(v));

function Playback({ d, fail }: { d: SimData; fail: Result["fail"] }) {
  const { t } = useI18n();
  const canvas = useRef<HTMLCanvasElement>(null), scene = useRef<FlightScene | null>(null);
  const [time, setTime] = useState(0), [playing, setPlaying] = useState(true), [ok, setOk] = useState(true);
  const end = d.log.t[d.log.t.length - 1] ?? 0;
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const s = createFlightScene(c, d.log, d.vehicle.rotors, d.vehicle.arm_m, fail);
    scene.current = s;
    setOk(s !== null);
    if (!s) return;
    const onResize = () => s.resize();
    window.addEventListener("resize", onResize);
    return () => { window.removeEventListener("resize", onResize); s.dispose(); scene.current = null; };
  }, [d, fail]);
  useEffect(() => { scene.current?.seek(time); }, [time]);
  useEffect(() => {
    if (!playing) return;
    let raf = 0, last = performance.now();
    const step = (n: number) => {
      const dt = (n - last) / 1000;
      last = n;
      setTime((s) => Math.min(end, s + dt));
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, end]);
  useEffect(() => { if (time >= end) setPlaying(false); }, [time, end]);

  const c = useMemo(() => {
    const L = d.log, col = (a: number[][], i: number) => a.map((r) => r[i] ?? 0);
    return {
      z: col(L.pos, 2), tz: col(L.target, 2),
      err: L.pos.map((p, i) => Math.hypot(...p.map((v, k) => v - (L.target[i]?.[k] ?? 0)))),
      tilt: L.euler.map((e) => { const r = Math.PI / 180; return Math.acos(Math.max(-1, Math.min(1, Math.cos((e[0] ?? 0) * r) * Math.cos((e[1] ?? 0) * r)))) / r; }),
    };
  }, [d]);
  const x = d.log.t, mark = fail ? { x: fail.at, label: t("fl.failure") } : undefined, crash = d.summary.crashed_at_s;
  const chart = (title: MessageKey, y: number[], id: string) => <LineChart title={t(title)} xLabel="s" cursor={time} mark={mark} testId={id} series={[{ name: t("fl.actual"), x, y }]} />;
  return (
    <>
      <main className="vx-ms-main vx-fl-main">
        <div className="vx-fl-stage">
          <canvas ref={canvas} role="img" aria-label={t("fl.scene")} data-testid="fl-scene" />
          <span className="vx-fl-state" data-bad={crash !== null || undefined} data-testid="fl-state">{crash !== null ? `${t("fl.crashed")} · ${crash.toFixed(1)} s` : t("fl.controlled")}</span>
          {!ok && <p role="status">{t("fl.nowebgl")}</p>}
        </div>
        <div className="vx-fl-transport">
          <button type="button" className="vx-btn" data-testid="fl-play" onClick={() => { if (!playing && time >= end) setTime(0); setPlaying(!playing); }}>{t(playing ? "fl.pause" : "fl.play")}</button>
          <input type="range" min={0} max={end} step={0.04} value={time} aria-label={t("fl.time")} data-testid="fl-time" onChange={(e) => { setPlaying(false); setTime(Number(e.target.value)); }} />
          <output>{time.toFixed(1)} / {end.toFixed(1)} s</output>
        </div>
      </main>
      <aside className="vx-ms-verify" data-testid="fl-charts">
        <LineChart title={t("fl.altitude")} xLabel="s" cursor={time} mark={mark} testId="fl-chart-z" series={[{ name: t("fl.actual"), x, y: c.z }, { name: t("fl.target"), x, y: c.tz, dashed: true }]} />
        {chart("fl.error", c.err, "fl-chart-err")}
        {chart("fl.tilt", c.tilt, "fl-chart-tilt")}
        {chart("fl.voltage", d.log.voltage, "fl-chart-v")}
        {chart("fl.power", d.log.power, "fl-chart-p")}
      </aside>
    </>
  );
}

export default function FlightWorkspace({ onClose }: { onClose: () => void }) {
  const { t, lang } = useI18n();
  const [mode, setMode] = useState<Mode>("simulate");
  const [values, setValues] = useState<Record<string, string>>({});
  const [sim, setSim] = useState({ rotors: 4, layout: "alternating", mass: "1.5", controller: "pid", duration: "18", way: START, fail: false, motor: "1", at: "10", wind: "0", est: true });
  const [family, setFamily] = useState("thin_electric");
  const [res, setRes] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const live = useRef(true);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const run = useCallback(async () => {
    if (busy) return;
    setError(null);
    let body: Record<string, unknown>, fail: Result["fail"] = null;
    if (mode === "simulate") {
      const waypoints = parseWaypoints(sim.way);
      if (!waypoints) { setError(t("fl.waypoints_bad")); return; }
      if (sim.fail) fail = { motor: Number(sim.motor) - 1, at: Number(sim.at) };
      body = { rotors: sim.rotors, layout: sim.rotors === 6 ? sim.layout : "alternating", mass_kg: Number(sim.mass), controller: sim.controller, duration_s: Number(sim.duration), waypoints, use_estimate: sim.est, wind_ms: [Number(sim.wind), 0, 0], ...(fail && { fail_motor: fail.motor, fail_time_s: fail.at }) };
    } else {
      body = Object.fromEntries(FIELDS[mode].map(([k, , init]) => [k, values[`${mode}.${k}`] ?? init]).filter(([, v]) => v !== "").map(([k, v]) => [k, Number(v)]));
      if (mode === "propeller") body.family = family;
    }
    setBusy(true);
    try {
      const a = await api.post<Answer>(`/flight/${mode}`, body);
      if (!live.current) return;
      if (!a.output) throw new Error(a.execution.error?.message ?? a.execution.status);
      setRes({ mode, out: a.output, fail });
    } catch (e) {
      if (live.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (live.current) setBusy(false);
    }
  }, [busy, mode, sim, values, family, t]);

  const set = (p: Partial<typeof sim>) => setSim((s) => ({ ...s, ...p }));
  const field = (label: string, value: string, on: (v: string) => void, id: string) => (
    <label key={id}><span>{label}</span><input type="number" step="any" value={value} data-testid={`fl-${id}`} onChange={(e) => on(e.target.value)} /></label>
  );
  const shown = res?.mode === mode ? res : null;
  const prop = shown && mode === "propeller" ? (shown.out.data as unknown as PropData) : null;
  const simData = shown && mode === "simulate" ? (shown.out.data as unknown as SimData) : null;
  const J = prop?.sweep.map((p) => p.J) ?? [];

  return (
    <section className="vx-ms vx-fl" data-sim={simData ? "" : undefined} role="dialog" aria-label={t("fl.title")} data-testid="flight" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("fl.title")}</h2>
        <span className="vx-ms-note">{t("fl.note")}</span>
        <button type="button" className="vx-ms-x" aria-label={t("fl.close")} onClick={onClose}>×</button>
      </header>
      <aside className="vx-ms-side">
        <div className="vx-fl-modes" role="group">
          {MODES.map((m) => <button key={m} type="button" className="vx-btn" aria-pressed={mode === m} data-testid={`fl-mode-${m}`} onClick={() => { setMode(m); setError(null); }}>{t(`fl.mode.${m}`)}</button>)}
        </div>
        <form className="vx-fl-form" onSubmit={(e) => { e.preventDefault(); void run(); }}>
          {mode === "simulate" ? <>
            <label><span>{t("fl.rotors")}</span><select value={sim.rotors} data-testid="fl-rotors" onChange={(e) => set({ rotors: Number(e.target.value), motor: "1" })}><option value={4}>4</option><option value={6}>6</option></select></label>
            {sim.rotors === 6 && <label><span>{t("fl.layout")}</span><select value={sim.layout} data-testid="fl-layout" onChange={(e) => set({ layout: e.target.value })}><option value="alternating">{t("fl.layout.alternating")}</option><option value="ppnnpn">{t("fl.layout.ppnnpn")}</option></select></label>}
            <label><span>{t("fl.controller")}</span><select value={sim.controller} data-testid="fl-controller" onChange={(e) => set({ controller: e.target.value })}><option value="pid">PID</option><option value="lqr">LQR</option></select></label>
            {field(t("fl.mass"), sim.mass, (v) => set({ mass: v }), "mass")}
            {field(t("fl.duration"), sim.duration, (v) => set({ duration: v }), "duration")}
            {field(t("fl.wind"), sim.wind, (v) => set({ wind: v }), "wind")}
            <label className="wide"><span>{t("fl.waypoints")}</span><textarea dir="ltr" rows={5} value={sim.way} data-testid="fl-waypoints" onChange={(e) => set({ way: e.target.value })} /></label>
            <label className="check"><input type="checkbox" checked={sim.est} onChange={(e) => set({ est: e.target.checked })} /><span>{t("fl.estimate")}</span></label>
            <label className="check"><input type="checkbox" checked={sim.fail} data-testid="fl-fail" onChange={(e) => set({ fail: e.target.checked })} /><span>{t("fl.fail")}</span></label>
            {sim.fail && <>
              <label><span>{t("fl.fail_motor")}</span><select value={sim.motor} data-testid="fl-motor" onChange={(e) => set({ motor: e.target.value })}>{Array.from({ length: sim.rotors }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}</select></label>
              {field(t("fl.fail_time"), sim.at, (v) => set({ at: v }), "fail-at")}
            </>}
          </> : <>
            {FIELDS[mode].map(([k, label, init]) => field(t(label), values[`${mode}.${k}`] ?? init, (v) => setValues((s) => ({ ...s, [`${mode}.${k}`]: v })), k))}
            {mode === "propeller" && <label><span>{t("fl.family")}</span><select value={family} data-testid="fl-family" onChange={(e) => setFamily(e.target.value)}><option value="thin_electric">{t("fl.family.thin_electric")}</option><option value="slow_flyer">{t("fl.family.slow_flyer")}</option></select></label>}
          </>}
          <button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="fl-run">{t(busy ? "fl.running" : "fl.run")}</button>
        </form>
        {error && <p className="vx-ms-error" role="alert" data-testid="fl-error">{error}</p>}
        {shown && <p className="vx-fl-text" role="status" data-testid="fl-text">{shown.out.text}</p>}
        {simData && <details><summary>{t("fl.assumptions")}</summary><ul>{simData.summary.assumptions.map((a) => <li key={a}>{a}</li>)}</ul></details>}
      </aside>
      {simData && shown ? <Playback key={shown.out.text} d={simData} fail={shown.fail} /> : (
        <main className="vx-ms-main">
          {!shown && <p className="vx-ms-dim">{t("fl.empty")}</p>}
          {prop && <>
            <p><span className="vx-fl-badge" data-bad={!prop.checked || undefined} data-testid="fl-validated">{prop.checked ? <>{t("fl.accuracy")}: <bdi>{prop.accuracy}</bdi></> : t("fl.unvalidated")}</span></p>
            <p className="vx-ms-dim">{prop.basis}</p>
            <div className="vx-fl-row">
              {([["fl.ct", "CT"], ["fl.cp", "CP"], ["fl.eta", "efficiency"]] as const).map(([k, f]) => <LineChart key={f} title={t(k)} xLabel="J" testId={`fl-chart-${f}`} series={[{ name: f, x: J, y: prop.sweep.map((p) => p[f]) }]} />)}
            </div>
          </>}
          {shown && !prop && (
            <table className="vx-fz-table" data-testid="fl-table">
              <thead><tr><th>{t("fl.quantity")}</th><th>{t("fl.value")}</th></tr></thead>
              <tbody>{Object.entries(shown.out.data).filter(([, v]) => v !== null).map(([k, v]) => <tr key={k}><td>{k.replaceAll("_", " ")}</td><td>{num(v)}</td></tr>)}</tbody>
            </table>
          )}
        </main>
      )}
    </section>
  );
}
