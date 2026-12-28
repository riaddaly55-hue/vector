/** 3D playback of one simulated flight with live telemetry and charts that share its clock. */
import { useEffect, useMemo, useRef, useState } from "react";
import { usePlayback } from "../viewer/usePlayback";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { createFlightScene, type FlightScene } from "./flightScene";
import { LineChart, type Mark, type Series } from "./LineChart";
import { sampleAt, type FlightLog, type FlightVehicle } from "./playback";

export interface SimData {
  vehicle: FlightVehicle; log: FlightLog;
  summary: { crashed_at_s: number | null; assumptions: string[]; in_control?: boolean; on_target?: boolean; lost_control_at_s?: number | null; battery_empty_at_s?: number | null; completed?: boolean; last_phase?: string };
}
export interface Events { fail: { motor: number; at: number } | null; gustAt: number | null }
const RATES = [0.25, 0.5, 1, 2, 4];
const col = (a: number[][] | undefined, i: number) => (a ?? []).map((r) => r[i] ?? 0);
const f1 = (v: number, d = 1) => v.toFixed(d);
const PHASES = ["climb", "transition", "cruise", "braking", "landing"];

/** What the run proved, never more: "in control" needs the simulator's positive evidence. */
export function outcome(s: SimData["summary"]): { key: MessageKey; at: number | null; bad: boolean } {
  if (typeof s.battery_empty_at_s === "number") return { key: "fl.empty_battery", at: s.battery_empty_at_s, bad: true };
  if (s.crashed_at_s !== null) return { key: "fl.crashed", at: s.crashed_at_s, bad: true };
  if (s.completed !== undefined) return s.completed ? { key: "fl.completed", at: null, bad: false } : { key: "fl.unfinished", at: null, bad: true };
  if (s.in_control && s.on_target === false) return { key: "fl.off_target", at: null, bad: true };
  if (s.in_control) return { key: "fl.controlled", at: null, bad: false };
  if (typeof s.lost_control_at_s === "number") return { key: "fl.lost", at: s.lost_control_at_s, bad: true };
  return { key: "fl.unproven", at: null, bad: true };
}

export function Playback({ d, events }: { d: SimData; events: Events }) {
  const { t } = useI18n();
  const L = d.log, v = d.vehicle, vtol = v.wing_span_m !== undefined, fail = events.fail;
  const canvas = useRef<HTMLCanvasElement>(null), scene = useRef<FlightScene | null>(null);
  const [time, setTime] = useState(0), [playing, setPlaying] = useState(true), [ok, setOk] = useState(true), [rate, setRate] = useState(1);
  const [follow, setFollow] = useState(vtol), [cell, setCell] = useState(1);
  const followed = useRef(follow);
  const end = L.t[L.t.length - 1] ?? 0;
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const s = createFlightScene(c, d.log, d.vehicle, fail, followed.current);
    scene.current = s;
    setOk(s !== null);
    if (!s) return;
    setCell(s.cell);
    const watch = new ResizeObserver(() => s.resize());
    watch.observe(c);
    return () => { watch.disconnect(); s.dispose(); scene.current = null; };
  }, [d, fail]);
  useEffect(() => { scene.current?.seek(time); }, [time]);
  useEffect(() => {
    if (!playing) return;
    let raf = 0, last = performance.now();
    const step = (n: number) => {
      const dt = ((n - last) / 1000) * rate;
      last = n;
      setTime((s) => Math.min(end, s + dt));
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, end, rate]);
  usePlayback((on) => { if (on) setTime((now) => (now >= end ? 0 : now)); setPlaying(on); });
  useEffect(() => { if (time >= end) setPlaying(false); }, [time, end]);

  const charts = useMemo(() => {
    const x = L.t, now = t("fl.actual"), one = (y: number[]): Series[] => [{ name: now, x, y }];
    const against = (y: number[], ref: number[], name: MessageKey): Series[] => [{ name: now, x, y }, { name: t(name), x, y: ref, dashed: true }];
    const err = L.pos.map((p, i) => Math.hypot(...p.map((q, k) => q - ((L.ref ?? L.target)[i]?.[k] ?? 0))));
    const list: [MessageKey, string, Series[]][] = [["fl.altitude", "z", against(col(L.pos, 2), col(L.ref ?? L.target, 2), L.ref ? "fl.reference" : "fl.target")]];
    if (vtol) {
      list.push(["fl.airspeed", "airspeed", one(L.airspeed ?? [])], ["fl.lift", "lift", [{ name: t("fl.lift.wing"), x, y: L.wing_lift_n ?? [] }, { name: t("fl.lift.rotors"), x, y: L.rotor_lift_n ?? [], dashed: true }]], ["fl.pitch", "pitch", one(col(L.euler, 1))], ["fl.pusher", "pusher", one(L.pusher_n ?? [])]);
    } else {
      list.push(["fl.roll", "roll", against(col(L.euler, 0), col(L.euler_cmd, 0), "fl.commanded")], ["fl.pitch", "pitch", against(col(L.euler, 1), col(L.euler_cmd, 1), "fl.commanded")], ["fl.error", "err", one(err)]);
      if (fail) list.push(["fl.thrust_pair", "thrust", [{ name: `${t("fl.fail_motor")} ${((fail.motor + v.rotors / 2) % v.rotors) + 1}`, x, y: col(L.thrust, (fail.motor + v.rotors / 2) % v.rotors) }, { name: `${t("fl.fail_motor")} ${fail.motor + 1}`, x, y: col(L.thrust, fail.motor), dashed: true }]]);
      list.push(["fl.est_error", "est", one(L.est.map((p, i) => Math.hypot(...p.map((q, k) => q - (L.pos[i]?.[k] ?? 0)))))], ["fl.voltage", "v", one(L.voltage ?? [])]);
    }
    list.push(["fl.power", "p", one(L.power)]);
    return list;
  }, [L, t, vtol, fail, v.rotors]);
  const marks = useMemo<Mark[]>(() => [...(fail ? [{ x: fail.at, label: t("fl.failure") }] : []), ...(events.gustAt !== null ? [{ x: events.gustAt, label: t("fl.gust") }] : [])], [fail, events.gustAt, t]);

  const k = sampleAt(L.t, time), at = (a: number[][] | undefined, i: number) => a?.[k]?.[i] ?? 0;
  const tilt = (Math.acos(Math.min(1, Math.max(-1, Math.cos((at(L.euler, 0) * Math.PI) / 180) * Math.cos((at(L.euler, 1) * Math.PI) / 180)))) * 180) / Math.PI;
  const wind = Math.hypot(at(L.wind, 0), at(L.wind, 1), at(L.wind, 2)), phase = L.phase?.[k];
  const live: [MessageKey, string][] = [
    ["fl.t.altitude", `${f1(at(L.pos, 2))} m`], ["fl.t.speed", `${f1(Math.hypot(at(L.vel, 0), at(L.vel, 1), at(L.vel, 2)))} m/s`], ["fl.t.tilt", `${f1(tilt)}°`], ["fl.t.power", (L.power[k] ?? 0) >= 1000 ? `${f1((L.power[k] ?? 0) / 1000)} kW` : `${f1(L.power[k] ?? 0, 0)} W`],
    ...(vtol ? [["fl.t.airspeed", `${f1(L.airspeed?.[k] ?? 0)} m/s`]] as [MessageKey, string][] : [["fl.t.battery", `${f1(L.voltage?.[k] ?? 0)} V · ${f1((L.soc?.[k] ?? 0) * 100, 0)} %`], ["fl.t.wind", `${f1(wind)} m/s`]] as [MessageKey, string][]),
  ];
  const most = useMemo(() => Math.max(1e-9, ...L.thrust.map((r) => Math.max(...r))), [L]);
  const end_ = outcome(d.summary);
  return (
    <>
      <main className="vx-ms-main vx-fl-main">
        <div className="vx-fl-stage">
          <canvas ref={canvas} role="img" aria-label={t("fl.scene")} data-testid="fl-scene" />
          <span className="vx-fl-state" data-bad={end_.bad || undefined} data-testid="fl-state">{t(end_.key)}{end_.at !== null && ` · ${end_.at.toFixed(1)} s`}</span>
          <dl className="vx-fl-live" data-testid="fl-live">
            {phase && <div><dt>{t("fl.t.phase")}</dt><dd>{PHASES.includes(phase) ? t(`fl.phase.${phase}` as MessageKey) : phase}</dd></div>}
            {live.map(([key, val]) => <div key={key}><dt>{t(key)}</dt><dd><bdi>{val}</bdi></dd></div>)}
            <div className="vx-fl-motors" role="img" aria-label={t("fl.t.motors")}>
              {(L.thrust[k] ?? []).map((q, i) => <span key={i} data-dead={(fail && fail.motor === i && time >= fail.at) || undefined}><i style={{ blockSize: `${Math.max(2, (100 * q) / most)}%` }} />{i + 1}</span>)}
            </div>
          </dl>
          <p className="vx-fl-legend">{t("fl.legend")} · {t("fl.grid")} {cell} m</p>
          {!ok && <p role="status">{t("fl.nowebgl")}</p>}
        </div>
        <div className="vx-fl-transport">
          <button type="button" className="vx-btn" data-testid="fl-play" onClick={() => { if (!playing && time >= end) setTime(0); setPlaying(!playing); }}>{t(playing ? "fl.pause" : "fl.play")}</button>
          <input type="range" min={0} max={end} step={0.04} value={time} aria-label={t("fl.time")} data-testid="fl-time" onChange={(e) => { setPlaying(false); setTime(Number(e.target.value)); }} />
          <output>{time.toFixed(1)} / {end.toFixed(1)} s</output>
          <select value={rate} aria-label={t("fl.rate")} onChange={(e) => setRate(Number(e.target.value))}>{RATES.map((r) => <option key={r} value={r}>{r}×</option>)}</select>
          <button type="button" className="vx-btn" aria-pressed={follow} data-testid="fl-follow" onClick={() => { followed.current = !follow; setFollow(!follow); scene.current?.follow(!follow); }}>{t("fl.follow")}</button>
        </div>
      </main>
      <aside className="vx-ms-verify" data-testid="fl-charts">
        {charts.map(([title, id, series]) => <LineChart key={id} title={t(title)} xLabel="s" cursor={time} marks={marks} testId={`fl-chart-${id}`} series={series} />)}
      </aside>
    </>
  );
}
