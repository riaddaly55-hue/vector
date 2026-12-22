/** Propulsion and flight workspace (Directive #6 M1): multirotor and lift-plus-cruise simulation
 * with 3D playback, conceptual design, and propeller, hover, turbojet and gas-turbine cycle
 * calculators. Every run goes through Guardian (``flight.*``). */
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { DesignView, type DesignData } from "./DesignView";
import { LineChart } from "./LineChart";
import { Playback, type Events, type SimData } from "./Playback";
import { parseStations, parseWaypoints } from "./playback";
import "../missions/missions.css";
import "./flight.css";

type Mode = "simulate" | "design" | "vtol" | "propeller" | "hover" | "turbojet" | "brayton";
const MODES: Mode[] = ["simulate", "design", "vtol", "propeller", "hover", "turbojet", "brayton"];
const ROTORS = [4, 6, 8, 10, 12, 16];
interface Point { J: number; CT: number; CP: number; efficiency: number }
interface PropData { sweep: Point[]; checked: boolean; accuracy: string; basis: string }
interface Output { data: Record<string, unknown>; text: string }
interface Answer { execution: { status: string; error: { message?: string } | null }; output: Output | null }
interface Result { mode: Mode; out: Output; body: Record<string, unknown>; events: Events }

const FIELDS: Record<Exclude<Mode, "simulate">, [key: string, label: MessageKey, initial: string][]> = {
  design: [["payload_kg", "fl.payload", "100"], ["rotor_diameter_m", "fl.diameter_m", "1.6"], ["endurance_min", "fl.endurance", "10"], ["thrust_to_weight", "fl.d.tw", "2"], ["battery_wh_kg", "fl.battery_density", "180"], ["motor_kw_kg", "fl.motor_density", "3"], ["structure_fraction", "fl.structure_fraction", "0.25"], ["systems_kg", "fl.systems", "3"]],
  vtol: [["mass_kg", "fl.mass", "12"], ["rotor_diameter_m", "fl.diameter_m", "0.55"], ["stall_ms", "fl.stall", "13"], ["aspect_ratio", "fl.aspect", "9"], ["height_m", "fl.height", "30"], ["cruise_ms", "fl.cruise", "20"], ["distance_m", "fl.distance", "500"], ["gust_ms", "fl.gust_up", "0"]],
  propeller: [["diameter_in", "fl.diameter_in", "10"], ["pitch_in", "fl.pitch_in", "7"], ["blades", "fl.blades", "2"], ["rpm", "fl.rpm", "5000"]],
  hover: [["mass_kg", "fl.mass", "1.5"], ["diameter_m", "fl.diameter_m", "0.25"], ["rotors", "fl.rotors", "4"], ["figure_of_merit", "fl.fom", "0.65"], ["battery_wh", "fl.battery", "74"]],
  turbojet: [["pressure_ratio", "fl.pr", "4"], ["turbine_inlet_k", "fl.tit", "1100"], ["flight_mach", "fl.mach", "0"], ["thrust_n", "fl.thrust", "400"]],
  brayton: [["pressure_ratio", "fl.pr", "8"], ["inlet_k", "fl.inlet", "300"], ["turbine_inlet_k", "fl.tit", "1300"], ["eta_compressor", "fl.eta_c", "0.85"], ["eta_turbine", "fl.eta_t", "0.9"], ["regenerator", "fl.regen", "0"], ["power_w", "fl.shaft", "100000"]],
};
// gas-turbine cycle quantities whose names carry no unit
const CYCLE_UNITS: Record<string, [string, string]> = {
  t1: ["T1 compressor inlet", "K"], t2: ["T2 compressor outlet", "K"], t3: ["T3 turbine inlet", "K"], t4: ["T4 turbine outlet", "K"],
  compressor_work: ["compressor work", "J/kg"], turbine_work: ["turbine work", "J/kg"], heat_added: ["heat added", "J/kg"], net_work: ["net work", "J/kg"], air_mass_flow_kg_s: ["air mass flow", "kg/s"],
};
const num = (v: unknown) => (typeof v === "number" ? (Math.abs(v) >= 1e6 ? v.toExponential(3) : String(Number(v.toPrecision(4)))) : String(v));

export default function FlightWorkspace({ onClose }: { onClose: () => void }) {
  const { t, lang } = useI18n();
  const [mode, setMode] = useState<Mode>("simulate");
  const [values, setValues] = useState<Record<string, string>>({});
  const [sim, setSim] = useState({ rotors: 4, layout: "alternating", mass: "1.5", controller: "pid", duration: "", way: "", fail: false, motor: "1", at: "10", wind: "0", turb: "0", gust: "0", gustAt: "16", est: true });
  const [family, setFamily] = useState("thin_electric");
  const [stations, setStations] = useState("");
  const [frame, setFrame] = useState({ rotors: 8, vtol: 4, layout: "alternating", arm_material: "al6061_t6" });
  // a sized design handed to the simulator: its inputs and its take-off mass
  const [craft, setCraft] = useState<{ body: Record<string, unknown>; rotors: number; kg: number } | null>(null);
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
    let body: Record<string, unknown>;
    const events: Events = { fail: null, gustAt: null };
    if (mode === "simulate") {
      const waypoints = parseWaypoints(sim.way);
      if (!waypoints) { setError(t("fl.waypoints_bad")); return; }
      if (sim.fail) events.fail = { motor: Number(sim.motor) - 1, at: Number(sim.at) };
      if (Number(sim.gust)) events.gustAt = Number(sim.gustAt);
      body = {
        ...(craft ? { design: craft.body } : { rotors: sim.rotors, layout: sim.rotors === 6 ? sim.layout : "alternating", mass_kg: Number(sim.mass) }),
        controller: sim.controller, waypoints, use_estimate: sim.est, wind_ms: [Number(sim.wind), 0, 0], turbulence_ms: Number(sim.turb),
        ...(sim.duration !== "" && { duration_s: Number(sim.duration) }),
        ...(events.gustAt !== null && { gust_ms: [0, Number(sim.gust), 0], gust_time_s: events.gustAt }),
        ...(events.fail && { fail_motor: events.fail.motor, fail_time_s: events.fail.at }),
      };
    } else {
      body = Object.fromEntries(FIELDS[mode].map(([k, , init]) => [k, values[`${mode}.${k}`] ?? init]).filter(([, v]) => v !== "").map(([k, v]) => [k, Number(v)]));
      if (mode === "propeller") {
        const rows = parseStations(stations);
        if (rows === null) { setError(t("fl.stations_bad")); return; }
        Object.assign(body, { family, ...(rows && { stations: rows }) });
      }
      if (mode === "vtol") body.rotors = frame.vtol;
      if (mode === "design") Object.assign(body, { rotors: frame.rotors, arm_material: frame.arm_material, layout: frame.rotors === 6 ? frame.layout : "alternating" });
    }
    setBusy(true);
    try {
      const a = await api.post<Answer>(`/flight/${mode}`, body);
      if (!live.current) return;
      if (!a.output) throw new Error(a.execution.error?.message ?? a.execution.status);
      setRes({ mode, out: a.output, events, body });
    } catch (e) {
      if (live.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (live.current) setBusy(false);
    }
  }, [busy, mode, sim, values, family, stations, frame, craft, t]);

  const set = (p: Partial<typeof sim>) => setSim((s) => ({ ...s, ...p }));
  const field = (label: string, value: string, on: (v: string) => void, id: string, hint?: string) => (
    <label key={id}><span>{label}</span><input type="number" step="any" value={value} placeholder={hint} data-testid={`fl-${id}`} onChange={(e) => on(e.target.value)} /></label>
  );
  const layoutField = (value: string, on: (v: string) => void) => (
    <label><span>{t("fl.layout")}</span><select value={value} data-testid="fl-layout" onChange={(e) => on(e.target.value)}><option value="alternating">{t("fl.layout.alternating")}</option><option value="ppnnpn">{t("fl.layout.ppnnpn")}</option></select></label>
  );
  const flyDesign = (d: DesignData, body: Record<string, unknown>) => {
    setCraft({ body, rotors: Number(body.rotors), kg: d.mass.takeoff_kg });
    set({ fail: true, motor: "1", at: "12", gust: "5", gustAt: "28", way: "0 0 0 5\n45 10 4 5", duration: "70", wind: "0", turb: "0.5" });
    setMode("simulate");
    setError(null);
  };
  const shown = res?.mode === mode ? res : null;
  const prop = shown && mode === "propeller" ? (shown.out.data as unknown as PropData) : null;
  const simData = shown && (mode === "simulate" || mode === "vtol") ? (shown.out.data as unknown as SimData) : null;
  const design = shown && mode === "design" ? (shown.out.data as unknown as DesignData) : null;
  const count = craft?.rotors ?? sim.rotors;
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
            {craft ? <p className="vx-fl-chip" data-testid="fl-craft"><span>{t("fl.craft")}: <bdi>{craft.rotors} × · {craft.kg.toFixed(0)} kg</bdi></span><button type="button" className="vx-btn" onClick={() => setCraft(null)}>{t("fl.craft_clear")}</button></p> : <>
              <label><span>{t("fl.rotors")}</span><select value={sim.rotors} data-testid="fl-rotors" onChange={(e) => set({ rotors: Number(e.target.value), motor: "1" })}>{ROTORS.map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
              {sim.rotors === 6 && layoutField(sim.layout, (v) => set({ layout: v }))}
              {field(t("fl.mass"), sim.mass, (v) => set({ mass: v }), "mass")}
            </>}
            <label><span>{t("fl.controller")}</span><select value={sim.controller} data-testid="fl-controller" onChange={(e) => set({ controller: e.target.value })}><option value="pid">PID</option><option value="lqr">LQR</option></select></label>
            {field(t("fl.duration"), sim.duration, (v) => set({ duration: v }), "duration", t("fl.auto"))}
            {field(t("fl.wind"), sim.wind, (v) => set({ wind: v }), "wind")}
            {field(t("fl.turbulence"), sim.turb, (v) => set({ turb: v }), "turbulence")}
            {field(t("fl.gust_side"), sim.gust, (v) => set({ gust: v }), "gust")}
            {Number(sim.gust) !== 0 && field(t("fl.gust_time"), sim.gustAt, (v) => set({ gustAt: v }), "gust-at")}
            <label className="wide"><span>{t("fl.waypoints")}</span><textarea dir="ltr" rows={4} placeholder={t("fl.tour")} value={sim.way} data-testid="fl-waypoints" onChange={(e) => set({ way: e.target.value })} /></label>
            <label className="check"><input type="checkbox" checked={sim.est} onChange={(e) => set({ est: e.target.checked })} /><span>{t("fl.estimate")}</span></label>
            <label className="check"><input type="checkbox" checked={sim.fail} data-testid="fl-fail" onChange={(e) => set({ fail: e.target.checked })} /><span>{t("fl.fail")}</span></label>
            {sim.fail && <>
              <label><span>{t("fl.fail_motor")}</span><select value={sim.motor} data-testid="fl-motor" onChange={(e) => set({ motor: e.target.value })}>{Array.from({ length: count }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}</select></label>
              {field(t("fl.fail_time"), sim.at, (v) => set({ at: v }), "fail-at")}
            </>}
          </> : <>
            {(mode === "design" || mode === "vtol") && <label><span>{t("fl.rotors")}</span><select value={mode === "vtol" ? frame.vtol : frame.rotors} data-testid="fl-frame-rotors" onChange={(e) => setFrame({ ...frame, [mode === "vtol" ? "vtol" : "rotors"]: Number(e.target.value) })}>{(mode === "vtol" ? [4, 6, 8, 12] : ROTORS).map((n) => <option key={n} value={n}>{n}</option>)}</select></label>}
            {mode === "design" && frame.rotors === 6 && layoutField(frame.layout, (v) => setFrame({ ...frame, layout: v }))}
            {FIELDS[mode].map(([k, label, init]) => field(t(label), values[`${mode}.${k}`] ?? init, (v) => setValues((s) => ({ ...s, [`${mode}.${k}`]: v })), k))}
            {mode === "propeller" && <label><span>{t("fl.family")}</span><select value={family} data-testid="fl-family" onChange={(e) => setFamily(e.target.value)}><option value="thin_electric">{t("fl.family.thin_electric")}</option><option value="slow_flyer">{t("fl.family.slow_flyer")}</option></select></label>}
            {mode === "propeller" && <label className="wide"><span>{t("fl.stations")}</span><textarea dir="ltr" rows={5} value={stations} placeholder={t("fl.stations_hint")} data-testid="fl-stations" onChange={(e) => setStations(e.target.value)} /></label>}
            {mode === "design" && <label><span>{t("fl.material")}</span><select value={frame.arm_material} onChange={(e) => setFrame({ ...frame, arm_material: e.target.value })}><option value="al6061_t6">Al 6061-T6</option><option value="al7075_t6">Al 7075-T6</option><option value="cfrp_qi">{t("fl.material.cfrp")}</option></select></label>}
          </>}
          <button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="fl-run">{t(busy ? "fl.running" : "fl.run")}</button>
        </form>
        {error && <p className="vx-ms-error" role="alert" data-testid="fl-error">{error}</p>}
        {shown && <p className="vx-fl-text" role="status" data-testid="fl-text">{shown.out.text}</p>}
        {design?.mass.closed && shown && <button type="button" className="vx-btn" data-testid="fl-fly" onClick={() => flyDesign(design, shown.body)}>{t("fl.fly")}</button>}
        {simData && <details><summary>{t("fl.assumptions")}</summary><ul>{simData.summary.assumptions.map((a) => <li key={a}>{a}</li>)}</ul></details>}
      </aside>
      {simData && shown ? <Playback key={shown.out.text} d={simData} events={shown.events} /> : (
        <main className="vx-ms-main">
          {!shown && <p className="vx-ms-dim">{t("fl.empty")}</p>}
          {prop && <>
            <p><span className="vx-fl-badge" data-bad={!prop.checked || undefined} data-testid="fl-validated">{prop.checked ? <>{t("fl.accuracy")}: <bdi>{prop.accuracy}</bdi></> : t("fl.unvalidated")}</span></p>
            <p className="vx-ms-dim">{prop.basis}</p>
            <div className="vx-fl-row">
              {([["fl.ct", "CT"], ["fl.cp", "CP"], ["fl.eta", "efficiency"]] as const).map(([k, f]) => <LineChart key={f} title={t(k)} xLabel="J" testId={`fl-chart-${f}`} series={[{ name: f, x: J, y: prop.sweep.map((p) => p[f]) }]} />)}
            </div>
          </>}
          {design && <DesignView d={design} />}
          {shown && !prop && !design && (
            <table className="vx-fz-table" data-testid="fl-table">
              <thead><tr><th>{t("fl.quantity")}</th><th>{t("fl.value")}</th></tr></thead>
              <tbody>{Object.entries(shown.out.data).filter(([, v]) => v !== null).map(([k, v]) => <tr key={k}><td>{(CYCLE_UNITS[k]?.[0] ?? k).replaceAll("_", " ")}</td><td><bdi>{num(v)}{CYCLE_UNITS[k] && ` ${CYCLE_UNITS[k][1]}`}</bdi></td></tr>)}</tbody>
            </table>
          )}
        </main>
      )}
    </section>
  );
}
