/** Sensors workspace (Directive #6 M4): fields of view and coverage in a room, cameras, thermal
 * imagers, distance sensors, inertial units, fusion, calibration, diagnostics, environment and the
 * data-sheet library. Every run goes through Guardian (``sensor.*``); no sensor is read. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { usePlayback } from "../viewer/usePlayback";
import { api } from "../api/client";
import { LineChart } from "../flight/LineChart";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { SensorPicture } from "./SensorPicture";
import { TrackChart } from "./TrackChart";
import { createSensorScene, enlarged, TINTS, type Eye, type SceneInput, type SensorScene } from "./sensorScene";
import type { Block, Mount, V3 } from "./sight";
import { bodyOf, headsOf, list, MODES, pick, plots, SPEC, visible, type Data, type Field, type Mode } from "./spec";
import "../missions/missions.css";
import "../flight/flight.css";
import "./sensors.css";

interface Part { key: string; name: string; maker: string; kind: string; note: string; spec: { name: string; value: number; unit: string }[] }
interface Choice { key: string; name: string; kind: string; most: number | null; error: number | null; wrong: string[]; not_stated: string[]; fits: boolean; may_fit: boolean }
interface Answer { execution: { status: string; error: { message?: string } | null }; output: { data: Data; text: string } | null }
interface Result { mode: Mode; first: string; body: Data; data: Data; text: string }
const n = (v: unknown) => (typeof v === "number" ? v : 0);
const short = (v: number) => (v !== 0 && (Math.abs(v) >= 1e6 || Math.abs(v) < 1e-3) ? v.toExponential(2) : String(Number(v.toPrecision(4))));
/** A value in a unit with a fitting prefix for lengths and currents. */
const show = (v: number, unit: string) => (unit === "%" ? `${short(v * 100)} %` : ["m", "A", "V", "W"].includes(unit) && v !== 0 && Math.abs(v) < 0.1 ? (Math.abs(v) < 1e-4 ? `${short(v * 1e6)} µ${unit}` : `${short(v * 1e3)} m${unit}`) : `${short(v)}${unit === "°" ? "°" : unit && ` ${unit}`}`);

function sceneOf(r: Result, chosen: number): SceneInput | null {
  const d = r.data, D = n(r.body.distance_m) || 1;
  if (r.mode === "coverage") { const sensors = d.sensors as Mount[], area = d.area_m as [number, number]; return { kind: "room", area, top: Math.max(2, ...sensors.map((s) => s.at[2] + 0.2)), height: n(d.height_m), grid: d.grid as [number, number], seen: d.seen_by as number[], need: n(d.overlap), boxes: d.boxes as Block[], sensors, chosen }; }
  if (r.mode === "camera") { const k = d.intrinsics as { fx: number; fy: number; cx: number; cy: number }, [w, h] = d.footprint_m as [number, number], s = d.depth_of_field as { near_m: number; far_m: number | null }; return { kind: "view", distance: D, width: w, height: h, target: n(r.body.target_m), sharp: [s.near_m, s.far_m], lines: (d.grid as [number, number][][]).map((l) => l.map(([u, v]) => [((u - k.cx) / k.fx) * D, ((v - k.cy) / k.fy) * D])) }; }
  if (r.mode === "thermal") { const w = (n(d.spot_mm) / 1000) * n(d.width); return { kind: "view", distance: D, width: w, height: (w * n(d.height)) / n(d.width), target: n(r.body.target_m), hot: true }; }
  if (r.mode === "range") { const s = d.spacing_m as { across_m: number; down_m: number } | undefined; return { kind: "beam", distance: D, method: r.first, angle: r.first === "ultrasonic" ? n(d.beam_deg) : r.first === "lidar" ? 1 : r.first === "tof" ? 25 : 60, spacing: s && [s.across_m, s.down_m], reach: n(d.max_range_m) || null }; }
  if (r.mode === "imu") return { kind: "attitude", truth: d.q_true as number[][], filter: d.q_kalman as number[][], gyro: d.q_gyro as number[][] };
  if (r.mode === "calibrate") return d.kind === "camera" ? { kind: "boards", poses: d.poses as number[][], target: d.target_m as [number, number][], hfov: n(pick(d, "fov_deg.horizontal")), vfov: n(pick(d, "fov_deg.vertical")) } : { kind: "sphere", raw: d.raw as V3[], fixed: d.fixed as V3[], length: n(d.length) };
  return null;
}

function Stage({ r, chosen, onPick, onMove }: { r: Result; chosen: number; onPick: (i: number) => void; onMove: (i: number, at: V3) => void }) {
  const { t } = useI18n();
  const canvas = useRef<HTMLCanvasElement>(null), scene = useRef<SensorScene | null>(null), last = useRef<{ key: string; eye: Eye } | null>(null), touch = useRef({ onPick, onMove });
  const [time, setTime] = useState(0), [playing, setPlaying] = useState(true), [ok, setOk] = useState(true);
  usePlayback(setPlaying);
  const input = useMemo(() => sceneOf(r, chosen)!, [r, chosen]), moving = input.kind === "attitude" || input.kind === "beam";
  const span = input.kind === "attitude" ? n(r.body.seconds) || 60 : 3;
  useEffect(() => { touch.current = { onPick, onMove }; });
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const key = `${input.kind}:${input.kind === "room" ? input.area : r.text}`;
    const s = createSensorScene(c, input, { pick: (i) => touch.current.onPick(i), move: (i, at) => touch.current.onMove(i, at) }, last.current?.key === key ? last.current.eye : undefined);
    scene.current = s;
    setOk(s !== null);
    if (!s) return;
    const watch = new ResizeObserver(() => s.resize());
    watch.observe(c);
    return () => { last.current = { key, eye: s.eye() }; watch.disconnect(); s.dispose(); scene.current = null; };
  }, [input]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { scene.current?.seek(time); }, [time, input]);
  useEffect(() => {
    if (!moving || !playing) return;
    let raf = 0, at = performance.now();
    const step = (now: number) => { const dt = Math.min(0.1, Math.max(0, now - at) / 1000) / span; at = now; setTime((v) => (v + dt) % 1); raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [moving, playing, span]);
  const note = input.kind === "view" ? (input.hot ? "sn.s.thermal" : "sn.s.camera") : input.kind === "sphere" ? "sn.s.sphere" : `sn.s.${input.kind}`;
  return (
    <>
      <div className="vx-fl-stage">
        <canvas ref={canvas} data-testid="sn-canvas" role="img" aria-label={t(`sn.mode.${r.mode}`)} />
        <div className="vx-sn-views">{(["iso", "top", "front"] as const).map((k) => <button key={k} type="button" className="vx-btn" data-testid={`sn-view-${k}`} onClick={() => scene.current?.view(k)}>{t(`rb.view.${k}`)}</button>)}</div>
        <p className="vx-fl-legend">{t(note as MessageKey).replace("{n}", input.kind === "sphere" ? String(enlarged(input)) : "")}</p>
        {!ok && <p role="status">{t("rb.nowebgl")}</p>}
      </div>
      {moving && <div className="vx-fl-transport">
        <button type="button" className="vx-btn" data-testid="sn-play" onClick={() => setPlaying(!playing)}>{t(playing ? "rb.pause" : "rb.play")}</button>
        <input type="range" min={0} max={0.999} step={0.001} value={time} aria-label={t("rb.time")} data-testid="sn-time" onChange={(e) => { setPlaying(false); setTime(Number(e.target.value)); }} />
        <output><bdi>{input.kind === "attitude" ? `${(time * span).toFixed(1)} / ${span} s` : `${((time < 0.5 ? time : 1 - time) * 2 * n(r.body.distance_m)).toFixed(2)} m`}</bdi></output>
      </div>}
      {input.kind === "room" && <p className="vx-sn-key">{([["sn.k.blind", "#5a200a"], ["sn.k.once", "#8f6420"], ["sn.k.more", "#ffc75a"]] as const).map(([k, c]) => <span key={k}><i style={{ background: c }} />{t(k)}</span>)}</p>}
      {input.kind === "attitude" && <p className="vx-sn-key">{([["sn.k.real", "#dca43c"], ["sn.k.kalman", "#ffd27a"], ["sn.k.gyro", "#ef792f"]] as const).map(([k, c]) => <span key={k}><i style={{ background: c }} />{t(k)}</span>)}</p>}
      {input.kind === "sphere" && <p className="vx-sn-key">{([["sn.k.raw", "#ef792f"], ["sn.k.fixed", "#ffd27a"]] as const).map(([k, c]) => <span key={k}><i style={{ background: c }} />{t(k)}</span>)}</p>}
    </>
  );
}

function Library({ parts, use }: { parts: Part[]; use: (p: Part) => void }) {
  const { t } = useI18n(), [kind, setKind] = useState(""), [text, setText] = useState("");
  const kinds = [...new Set(parts.map((p) => p.kind))], words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = parts.filter((p) => (!kind || p.kind === kind) && words.every((w) => `${p.name} ${p.maker} ${p.kind} ${p.note}`.toLowerCase().includes(w)));
  return (
    <div className="vx-sn-lib" data-testid="sn-library">
      <div className="vx-fl-transport"><select value={kind} aria-label={t("sn.l.kind")} data-testid="sn-kind" onChange={(e) => setKind(e.target.value)}><option value="">{t("sn.l.all")}</option>{kinds.map((k) => <option key={k} value={k}>{t(`sn.p.${k}` as MessageKey)}</option>)}</select><input type="search" value={text} placeholder={t("sn.l.search")} aria-label={t("sn.l.search")} onChange={(e) => setText(e.target.value)} /><output>{rows.length}</output></div>
      <p role="note">{t("sn.l.note")}</p>
      <table><thead><tr><th>{t("sn.l.sensor")}</th><th>{t("sn.l.kind")}</th><th>{t("sn.l.values")}</th></tr></thead><tbody>{rows.map((p) => <tr key={p.key}>
        <td><bdi>{p.name}</bdi><br /><small><bdi>{p.maker}</bdi></small>{TARGET[p.kind] && <><br /><button type="button" className="vx-btn" data-testid={`sn-use-${p.key}`} onClick={() => use(p)}>{t("sn.l.use")}</button></>}</td><td>{t(`sn.p.${p.kind}` as MessageKey)}</td>
        <td dir="ltr">{p.spec.map((s) => <span key={s.name}>{s.name.replaceAll("_", " ").replace(/ (um|mm|deg|mk|m|hz|nm|khz|ghz|mhz|dbm|db|k|hpa|pa|ppm|dps|ug|dph|g|ut|v|a|uv)$/, "")} {short(s.value)}{s.unit && ` ${s.unit}`}</span>)}{p.note && <><br /><small>{p.note}</small></>}</td></tr>)}</tbody></table>
    </div>
  );
}
/** The view in which a library sensor can be used at once. */
const TARGET: Partial<Record<string, "camera" | "thermal" | "imu" | "coverage">> = { camera: "camera", thermal: "thermal", imu: "imu", tof: "coverage", lidar: "coverage", ultrasonic: "coverage" };

export default function SensorWorkspace({ onClose }: { onClose: () => void }) {
  const { t, lang } = useI18n();
  const [mode, setMode] = useState<Mode>("coverage"), [values, setValues] = useState<Record<string, string>>({}), [res, setRes] = useState<Partial<Record<Mode, Result>>>({});
  const [busy, setBusy] = useState(false), [error, setError] = useState<string | null>(null), [parts, setParts] = useState<Part[]>([]), [chosen, setChosen] = useState(0), [aim, setAim] = useState<Mount[] | null>(null);
  const live = useRef(true), last = useRef(0), timer = useRef(0);
  useEffect(() => { live.current = true; return () => { live.current = false; window.clearTimeout(timer.current); }; }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  useEffect(() => { api.post<Answer>("/sensors/library", {}).then((a) => { if (live.current && a.output) setParts(a.output.data.parts as Part[]); }, () => {}); }, []);

  const run = useCallback(async (m: Mode, v: Record<string, string>, sensors?: Mount[]) => {
    if (m === "library") return;
    const value = (f: Field) => v[`${m}.${f.key}`] ?? f.init, made = bodyOf(m, value), first = value(SPEC[m][0]!);
    if ("wrong" in made) { setError(`${t(made.wrong.label)}: ${value(made.wrong)}`); return; }
    const body = made.body, id = ++last.current;
    if (sensors) body.sensors = sensors.map(({ name, at, yaw_deg, pitch_deg, h_fov_deg, v_fov_deg, far_m, near_m, shape }) => ({ name, at, yaw_deg, pitch_deg, h_fov_deg, v_fov_deg, far_m, near_m, shape }));
    setError(null);
    setBusy(true);
    try {
      const a = await api.post<Answer>(`/sensors/${m}`, body);
      if (!live.current || id !== last.current) return;
      if (!a.output) throw new Error(a.execution.error?.message ?? a.execution.status);
      setRes((s) => ({ ...s, [m]: { mode: m, first, body, ...a.output! } }));
      if (m === "coverage") { setAim(a.output.data.sensors as Mount[]); setChosen((c) => Math.min(c, (a.output!.data.sensors as Mount[]).length - 1)); }
    } catch (e) {
      if (live.current && id === last.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (live.current && id === last.current) setBusy(false);
    }
  }, [t]);
  // each view opens with a worked generic example
  useEffect(() => { if (!res[mode]) void run(mode, values); }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps

  const spec = mode === "library" ? null : SPEC[mode], first = spec ? (values[`${mode}.${spec[0]!.key}`] ?? spec[0]!.init) : "";
  const got = res[mode], shown = got && (mode === "coverage" || mode === "camera" || mode === "thermal" || mode === "imu" || mode === "fuse" || got.first === first) ? got : null, d = shown?.data ?? {};
  const on = (f: Field, v: string) => {
    const next = { ...values, [`${mode}.${f.key}`]: v };
    if (mode === "range") {
      if (f.key === "method") next["range.part"] = parts.find((p) => p.kind === v)?.key ?? "";
      // what the data sheet states is used unless the owner types something else
      for (const s of parts.find((p) => p.key === next["range.part"])?.spec ?? []) if (f.key !== s.name && SPEC.range.some((x) => x.key === s.name)) next[`range.${s.name}`] = "";
    }
    setValues(next);
    // another method has other fields: show its example at once
    if (f === spec?.[0] && f.options) { setError(null); void run(mode, next); }
  };
  const part = spec?.find((f) => f.part), pickPart = part && parts.find((p) => p.key === (values[`${mode}.${part.key}`] ?? part.init));
  const from = (key: string) => pickPart?.spec.find((s) => s.name === (key === "far_m" ? "max_m" : key))?.value;
  const change = (more: Partial<Mount>, i = chosen) => {
    if (!aim) return;
    const next = aim.map((s, k) => (k === i ? { ...s, ...more } : s));
    setAim(next); setChosen(i);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void run("coverage", values, next), 160);
  };
  const use = (p: Part) => { const m = TARGET[p.kind]!, next = { ...values, [`${m}.part`]: p.key }; setValues(next); setMode(m); void run(m, next); };
  const charts = shown ? plots(mode, shown.first, d, t) : [], tiles = shown ? headsOf(mode, shown.first) : [], flat = shown && !sceneOf(shown, 0);
  const track = mode === "fuse" && shown?.data.kind === "track" ? shown.data : null, rows = track ? (track.sensors as { name: string; readings: [number, number][]; rms_m: number | null; count: number }[]) : [];
  const lines = useMemo(() => track && { t: list(track, "t"), truth: list(track, "truth_m"), fused: list(track, "estimate_m"), sd: list(track, "sd_m"), sensors: track.sensors as { name: string; readings: [number, number][] }[] }, [track]);
  const mount = aim?.[chosen];

  return (
    <section className="vx-ms vx-fl vx-sn" data-sim="" role="dialog" aria-label={t("sn.title")} data-testid="sensors" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("sn.title")}</h2>
        <span className="vx-ms-note">{t("sn.note")}</span>
        <button type="button" className="vx-ms-x" aria-label={t("sn.close")} onClick={onClose}>×</button>
      </header>
      <aside className="vx-ms-side">
        <div className="vx-fl-modes" role="group">{MODES.map((m) => <button key={m} type="button" className="vx-btn" aria-pressed={mode === m} data-testid={`sn-mode-${m}`} onClick={() => { setMode(m); setError(null); }}>{t(`sn.mode.${m}`)}</button>)}</div>
        {mode !== "library" && <form className="vx-fl-form" onSubmit={(e) => { e.preventDefault(); void run(mode, values); }}>
          {visible(mode, first).map((f) => {
            const id = `${mode}.${f.key}`, v = values[id] ?? f.init, test = f.key === "error" ? "sn-most-error" : `sn-${f.key}`, given = from(f.key);
            if (f.check) return <label key={id} className="check"><input type="checkbox" checked={v === "1"} data-testid={test} onChange={(e) => on(f, e.target.checked ? "1" : "0")} /><span>{t(f.label)}</span></label>;
            return <label key={id} className={f.rows || f.part ? "wide" : undefined}><span>{t(f.label)}</span>
              {f.part ? <select value={v} data-testid={test} onChange={(e) => on(f, e.target.value)}><option value="">{t("sn.own")}</option>{parts.filter((p) => f.part!.split(" ").includes(p.kind) && (mode !== "range" || p.kind === first) && (mode !== "coverage" || p.spec.some((s) => s.name === "h_fov_deg"))).map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}</select>
                : f.options ? <select value={v} data-testid={test} onChange={(e) => on(f, e.target.value)}>{f.options.map((o) => <option key={o} value={o}>{f.numeric || f.key === "grade" ? o : t(`sn.o.${o}` as MessageKey)}</option>)}</select>
                  : f.rows ? <textarea dir="ltr" rows={3} value={v} data-testid={test} onChange={(e) => on(f, e.target.value)} />
                    : f.list || f.text ? <input dir="ltr" value={v} data-testid={test} onChange={(e) => on(f, e.target.value)} />
                      : <input type="number" step="any" value={v} placeholder={given === undefined ? "" : short(given)} data-testid={test} onChange={(e) => on(f, e.target.value)} />}
            </label>;
          })}
          <button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="sn-run">{t(busy ? "sn.running" : mode === "coverage" ? "sn.place" : "sn.run")}</button>
        </form>}
        {error && <p className="vx-ms-error" role="alert" data-testid="sn-error">{error}</p>}
      </aside>
      <main className="vx-ms-main vx-fl-main">
        {mode === "library" ? <Library parts={parts} use={use} /> : !shown ? <p className="vx-ms-dim">{t(busy ? "sn.running" : "sn.empty")}</p>
          : flat ? <div className="vx-sn-plots" data-testid="sn-plots">
            {lines && <TrackChart {...lines} />}
            {lines && <LineChart title={`${t("sn.c.off")} (mm)`} xLabel="s" series={[{ name: t("sn.c.off"), x: lines.t, y: lines.fused.map((v, i) => (v - lines.truth[i]!) * 1000) }]} testId="sn-chart-off" />}
            {mode === "choose" && <table className="vx-fz-table" data-testid="sn-choose"><thead><tr>{(["sensor", "reach", "error", "missing"] as const).map((k) => <th key={k}>{t(`sn.t.${k}`)}</th>)}</tr></thead><tbody>{(d.sensors as Choice[]).map((r) => <tr key={r.key} data-fits={r.fits || undefined}>
              <td>{r.fits ? "✓ " : r.may_fit ? "? " : ""}<bdi>{r.name}</bdi><br /><small>{t(`sn.p.${r.kind}` as MessageKey)}</small></td><td dir="ltr">{r.most === null ? "–" : `${short(r.most)} ${String(d.unit)}`}</td>
              <td dir="ltr">{r.error === null ? "–" : `± ${show(r.error, String(d.unit))}`}</td><td>{[...r.wrong.map((k) => t(`sn.w.${k}` as MessageKey)), ...r.not_stated.map((k) => `${t(`sn.w.${k}` as MessageKey)}: ${t("sn.w.unstated")}`)].join(", ")}</td></tr>)}</tbody></table>}
            {mode === "budget" && <div className="vx-sn-shares" data-testid="sn-shares">{(d.parts as { name: string; share: number; sd: number }[]).map((r) => <div key={r.name}><bdi>{r.name}</bdi><i><b style={{ width: `${r.share * 100}%` }} /></i><span dir="ltr">{(r.share * 100).toFixed(0)} % · {short(r.sd)} {String(d.unit)}</span></div>)}</div>}
            {charts.slice(0, mode === "filter" ? 1 : 2).map((c) => <LineChart key={c.id} title={c.unit ? `${t(c.title)} (${c.unit})` : t(c.title)} xLabel={c.x} series={c.series} marks={c.marks} testId={`sn-chart-${c.id}`} />)}
          </div>
            : <Stage key={mode} r={shown} chosen={chosen} onPick={setChosen} onMove={(i, at) => change({ at }, i)} />}
      </main>
      <aside className="vx-ms-verify" data-testid="sn-results">
        {shown && <>
          <dl className="vx-fl-tiles">{tiles.map(([path, label, unit, bad]) => {
            const v = pick(d, path);
            if (v === undefined || (v === null && unit !== "fault" && unit !== "m")) return null;
            return <div key={path} data-bad={bad?.(v) || undefined}><dt>{t(label)}</dt><dd><bdi>{unit === "fault" ? t(v ? (`sn.o.${String(v)}` as MessageKey) : (d.on_shaft_line as string[] | undefined)?.length ? "sn.unclear" : "sn.none") : v === null ? "∞" : typeof v === "boolean" ? t(v ? "sn.yes" : "sn.no") : typeof v === "string" ? v : show(n(v), unit)}</bdi></dd></div>;
          })}</dl>
          <p className="vx-fl-text" role="status" data-testid="sn-text" dir="ltr">{shown.text}</p>
          {mode === "coverage" && aim && mount && <section aria-label={t("sn.sensors")}><h3>{t("sn.sensors")}</h3>
            <ul className="vx-sn-list">{(d.sensors as (Mount & { share: number; only_this: number })[]).map((s, i) => <li key={s.name}><button type="button" aria-pressed={i === chosen} data-testid={`sn-pick-${i}`} onClick={() => setChosen(i)}><i style={{ background: `#${TINTS[i % TINTS.length]!.toString(16).padStart(6, "0")}` }} /><bdi>{s.name}</bdi><span>{(s.share * 100).toFixed(0)} % · {t("sn.only")} {(s.only_this * 100).toFixed(0)} %</span></button></li>)}</ul>
            <div className="vx-sn-aim">{([["yaw_deg", -180, 180], ["pitch_deg", -90, 30]] as const).map(([k, lo, hi]) => [<span key={k}>{t(`sn.${k}`)}</span>, <input key={`${k}i`} type="range" min={lo} max={hi} step={1} value={mount[k]} aria-label={t(`sn.${k}`)} data-testid={`sn-${k}`} onChange={(e) => change({ [k]: Number(e.target.value) })} />, <output key={`${k}o`}>{mount[k].toFixed(0)}°</output>])}</div>
          </section>}
          {mode === "thermal" && <SensorPicture width={n(d.width)} height={n(d.height)} pixels={n(d.pixels_on_target)} contrast={n(d.contrast_k)} noise={n(d.netd_mk) / 1000} label={t("sn.picture")} />}
          {rows.length > 0 && <table className="vx-fz-table"><thead><tr><th>{t("sn.l.sensor")}</th><th>{t("sn.c.count")}</th><th>{t("sn.c.rms")}</th></tr></thead><tbody>{rows.map((r) => <tr key={r.name}><td><bdi>{r.name}</bdi></td><td>{r.count}</td><td><bdi>{r.rms_m === null ? "–" : show(r.rms_m, "m")}</bdi></td></tr>)}</tbody></table>}
          {track && <LineChart title={`${t("sn.c.sd")} (mm)`} xLabel="s" series={[{ name: t("sn.c.sd"), x: list(track, "t"), y: list(track, "sd_m").map((v) => v * 1000) }]} testId="sn-chart-sd" />}
          {charts.slice(flat ? (mode === "filter" ? 1 : 2) : 0).map((c) => <LineChart key={c.id} title={c.unit ? `${t(c.title)} (${c.unit})` : t(c.title)} xLabel={c.x} series={c.series} marks={c.marks} testId={`sn-chart-${c.id}`} />)}
          {d.simulated === true && <p role="note">{t("sn.simulated")}</p>}
        </>}
      </aside>
    </section>
  );
}
