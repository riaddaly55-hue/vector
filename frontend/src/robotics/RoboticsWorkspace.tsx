/** Robotics workspace (Directive #6 M2): assembly cells with several robots, motion around
 * obstacles, trajectories, poses and reach. Every run goes through Guardian (``robot.*``). */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { usePlayback } from "../viewer/usePlayback";
import { api } from "../api/client";
import { LineChart } from "../flight/LineChart";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { frames, numbers, type BoxSpec, type CellMove, type CellSpec, type PartSpec, type RobotModel, type Step, type V3 } from "./pose";
import { createRobotScene, type Eye, type RobotScene, type SceneInput } from "./robotScene";
import "../missions/missions.css";
import "../flight/flight.css";
import "./robotics.css";

const MODES = ["cell", "plan", "trajectory", "kinematics", "workspace"] as const;
type Mode = (typeof MODES)[number];
const EXAMPLES = ["two_arms", "gantry_and_arm", "scara_pair"] as const;
const MODELS = ["six_axis", "puma560", "stanford", "scara", "gantry", "planar2", "dh", "urdf"] as const;
const RATES = [0.25, 0.5, 1, 2, 4];
const DH = "0 90 0.4 0\n0.35 0 0 0\n0.3 0 0 0";
/** A worked start for each robot: start joints, target, orientation, one obstacle in the way. */
const START: Record<(typeof MODELS)[number], { from: string; target: string; rpy: string; obstacles: string }> = {
  six_axis: { from: "-42 31 3 0 56 138", target: "0.5 0.45 0.4", rpy: "180 0 0", obstacles: "0.62 0 0.27 0.12 0.12 0.54" },
  puma560: { from: "-25.8 -34.3 15.3 27.1 -72.9 -8.5", target: "0.29 0.51 0.88", rpy: "0 90 0", obstacles: "0.56 0.09 0.48 0.12 0.12 0.97" },
  stanford: { from: "-60 60 0.6 0 40 0", target: "0.45 0.6 0.6", rpy: "", obstacles: "0.65 0.05 0.39 0.14 0.14 0.79" },
  scara: { from: "8.19 79.1 0.03 97.83", target: "0.6 -0.25 0.2", rpy: "", obstacles: "0.6 0.12 0.19 0.12 0.12 0.38" },
  gantry: { from: "1.33 0.53 0.79 0", target: "0.27 0.62 0.38", rpy: "180 0 0", obstacles: "0.25 0.17 0.24 0.12 0.12 0.49" },
  planar2: { from: "-50 60", target: "0.4 1.4 0", rpy: "", obstacles: "1.43 0.73 0 0.15 0.15 0.2" },
  dh: { from: "-50 20 -30", target: "0.35 0.35 0.45", rpy: "", obstacles: "0.55 0 0.28 0.1 0.1 0.56" },
  urdf: { from: "", target: "0.4 0.2 0.4", rpy: "", obstacles: "" },
};
type Data = Record<string, unknown>;
interface Answer { execution: { status: string; error: { message?: string } | null }; output: { data: Data; text: string } | null }
interface Result { mode: Mode; data: Data; text: string }
interface CellRobot { parts: number; busy_s: number; wait_s: number; utilisation: number; path_m: number; steps: Step[]; q: number[][]; model: RobotModel }
const num = (v: unknown) => (typeof v === "number" ? v : 0);
const KIND: Record<string, string> = { approach: "move", descend: "move", retreat: "move", grip: "hand", release: "hand", lift: "carry", transfer: "carry", place: "carry", home: "home", wait: "wait" };

function sceneOf(r: Result): SceneInput {
  const d = r.data;
  if (r.mode === "cell") {
    const cell = d.cell as CellSpec, robots = d.robots as Record<string, CellRobot>;
    return { robots: Object.entries(robots).map(([name, v]) => ({ name, model: v.model, q: v.q, ts: num(d.dt_s) })), boxes: cell.tables, solid: true, parts: cell.parts, moves: d.moves as CellMove[] };
  }
  const model = d.robot as RobotModel, q = d.q_rad as number[] | number[][];
  if (r.mode === "plan" || r.mode === "trajectory") { const tool = d.tool as V3[]; return { robots: [{ model, q: q as number[][], ts: d.t_s as number[] }], boxes: (d.obstacles as BoxSpec[] | undefined) ?? [], path: tool, targets: [tool[0]!, tool.at(-1)!] }; }
  return { robots: [{ model, q: [q as number[]], ts: 1 }], cloud: d.points as V3[] | undefined, section: (d.section as [number, number, number][] | null | undefined) ?? undefined };
}
const endOf = (r: Result) => (r.mode === "cell" ? num(r.data.cycle_s) : num(r.data.duration_s));

function Stage({ r, q, time, onMove, seek }: { r: Result; q: number[] | null; time: number; onMove: (part: string, end: "start" | "goal", at: V3) => void; seek: (f: (t: number) => number) => void }) {
  const { t } = useI18n();
  const canvas = useRef<HTMLCanvasElement>(null), scene = useRef<RobotScene | null>(null), last = useRef<{ key: string; eye: Eye } | null>(null);
  const [playing, setPlaying] = useState(true), [rate, setRate] = useState(1), [ok, setOk] = useState(true);
  usePlayback(setPlaying);
  const end = endOf(r), moved = useRef(onMove);
  useEffect(() => { moved.current = onMove; });
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const input = sceneOf(r), key = `${r.mode}:${input.robots.map((x) => x.model.name)}`;
    const s = createRobotScene(c, input, r.mode === "cell" ? (...a) => moved.current(...a) : undefined, last.current?.key === key ? last.current.eye : undefined);
    scene.current = s;
    setOk(s !== null);
    if (!s) return;
    const watch = new ResizeObserver(() => s.resize());
    watch.observe(c);
    return () => { last.current = { key, eye: s.eye() }; watch.disconnect(); s.dispose(); scene.current = null; };
  }, [r]);
  useEffect(() => { if (q) scene.current?.pose(q); else scene.current?.seek(time); }, [time, q, r]);
  useEffect(() => {
    if (!playing || !end) return;
    let raf = 0, last = performance.now();
    const step = (now: number) => { const dt = Math.min(0.1, Math.max(0, now - last) / 1000) * rate; last = now; seek((v) => (v >= end + 0.6 ? 0 : v + dt)); raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, rate, end, seek]);
  const at = Math.min(time, end), robots = r.mode === "cell" ? Object.entries(r.data.robots as Record<string, CellRobot>) : [];
  return (
    <>
      <div className="vx-fl-stage">
        <canvas ref={canvas} data-testid="rb-canvas" aria-label={t(`rb.mode.${r.mode}`)} role="img" />
        {robots.length > 0 && <ul className="vx-rb-now" data-testid="rb-now">{robots.map(([name, v]) => { const s = v.steps.find((x) => at >= x.from && at < x.to); return <li key={name}><bdi>{name}</bdi>: <b>{t(`rb.k.${s ? s.kind : at >= end ? "done" : "rest"}` as MessageKey)}</b> {s?.part && <bdi>{s.part}</bdi>}</li>; })}</ul>}
        <div className="vx-rb-views">{(["iso", "top", "front"] as const).map((k) => <button key={k} type="button" className="vx-btn" data-testid={`rb-view-${k}`} onClick={() => scene.current?.view(k)}>{t(`rb.view.${k}`)}</button>)}</div>
        {r.mode !== "kinematics" && <p className="vx-fl-legend">{t(r.mode === "cell" ? "rb.legend.cell" : r.mode === "workspace" ? "rb.legend.cloud" : "rb.legend.plan")}</p>}
        {!ok && <p role="status">{t("rb.nowebgl")}</p>}
      </div>
      {end > 0 && <div className="vx-fl-transport">
        <button type="button" className="vx-btn" data-testid="rb-play" onClick={() => setPlaying(!playing)}>{t(playing ? "rb.pause" : "rb.play")}</button>
        <input type="range" min={0} max={end} step={0.01} value={at} aria-label={t("rb.time")} data-testid="rb-time" onChange={(e) => { const v = Number(e.target.value); setPlaying(false); seek(() => v); }} />
        <output><bdi>{`${at.toFixed(1)} / ${end.toFixed(1)} s`}</bdi></output>
        <select value={rate} aria-label={t("rb.rate")} onChange={(e) => setRate(Number(e.target.value))}>{RATES.map((v) => <option key={v} value={v}>{v}×</option>)}</select>
      </div>}
      {robots.length > 0 && <div className="vx-rb-line" role="group" aria-label={t("rb.timeline")} data-testid="rb-timeline">
        {robots.map(([name, v]) => <div key={name}><span title={name}>{name}</span>
          <svg viewBox={`0 0 ${end} 10`} preserveAspectRatio="none" onClick={(e) => { const b = e.currentTarget.getBoundingClientRect(), to = ((e.clientX - b.left) / b.width) * end; setPlaying(false); seek(() => to); }}>
            {v.steps.map((s, i) => <rect key={i} data-k={KIND[s.kind]} x={s.from} y={1} width={Math.max(0, s.to - s.from)} height={8}><title>{`${t(`rb.k.${s.kind}` as MessageKey)}${s.part ? ` · ${s.part}` : ""} · ${s.from.toFixed(1)}–${s.to.toFixed(1)} s`}</title></rect>)}
            <line x1={at} x2={at} y1={0} y2={10} />
          </svg></div>)}
        <p className="vx-rb-key">{([["carry", "rb.k.transfer", "var(--vx-accent)"], ["hand", "rb.k.grip", "var(--vx-orange)"], ["move", "rb.k.approach", "rgba(220,164,60,.42)"], ["home", "rb.k.home", "rgba(220,164,60,.18)"]] as const).map(([k, label, color]) => <span key={k}><i style={{ background: color }} />{t(label)}</span>)}</p>
      </div>}
    </>
  );
}

const Xyz = ({ v, on, label }: { v: readonly number[]; on: (v: number[]) => void; label: string }) => (
  <span className="xyz">{v.map((x, i) => <input key={i} type="number" step="0.01" value={x} aria-label={`${label} ${i + 1}`} onChange={(e) => { const y = Number(e.target.value); if (Number.isFinite(y)) on(v.map((o, k) => (k === i ? y : o))); }} />)}</span>
);

export default function RoboticsWorkspace({ onClose }: { onClose: () => void }) {
  const { t, lang } = useI18n();
  const [mode, setMode] = useState<Mode>("cell");
  const [results, setResults] = useState<Partial<Record<Mode, Result>>>({});
  const [busy, setBusy] = useState(false), [error, setError] = useState<string | null>(null), [time, setTime] = useState(0);
  const [example, setExample] = useState<(typeof EXAMPLES)[number]>("two_arms"), [cell, setCell] = useState<CellSpec | null>(null), [part, setPart] = useState(0);
  const [model, setModel] = useState<(typeof MODELS)[number]>("six_axis"), [dh, setDh] = useState(DH), [modified, setModified] = useState(false), [urdf, setUrdf] = useState("");
  const [form, setForm] = useState({ ...START.six_axis, margin: "10", to: "", path: "joint", profile: "quintic", duration: "" });
  const [joints, setJoints] = useState<number[] | null>(null), [joint, setJoint] = useState(0);
  const live = useRef(true), last = useRef(0), timer = useRef(0);
  useEffect(() => { live.current = true; return () => { live.current = false; window.clearTimeout(timer.current); }; }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const send = useCallback(async (m: Mode, body: Data): Promise<Result | null> => {
    const id = ++last.current;
    setError(null);
    setBusy(true);
    try {
      const a = await api.post<Answer>(`/robotics/${m}`, body);
      if (!live.current || id !== last.current) return null;
      if (!a.output) throw new Error(a.execution.error?.message ?? a.execution.status);
      const r: Result = { mode: m, ...a.output };
      setResults((s) => ({ ...s, [m]: r }));
      setTime(0);
      return r;
    } catch (e) {
      if (live.current && id === last.current) setError(e instanceof Error ? e.message : String(e));
      return null;
    } finally {
      if (live.current && id === last.current) setBusy(false);
    }
  }, []);

  /** The robot as the backend wants it, or null with a message. */
  const robot = useCallback((): Data | null => {
    if (model === "urdf") { if (urdf.trim()) return { urdf }; setError(t("rb.urdf")); return null; }
    if (model !== "dh") return { model };
    const rows = numbers(dh, 4);
    if (!rows?.length) { setError(t("rb.dh")); return null; }
    return { dh: rows.map(([a, alpha, d, theta]) => ({ a, alpha, d, theta })), modified_dh: modified };
  }, [model, urdf, dh, modified, t]);

  const row = (text: string, label: MessageKey, width?: number): number[] | undefined | null => {
    if (!text.trim()) return undefined;
    const v = numbers(text.replace(/\n/g, " "), width)?.[0];
    if (!v) { setError(`${t(label)}: ${text}`); return null; }
    return v;
  };
  const goal = () => {
    const xyz = row(form.target, "rb.target", 3), rpy = row(form.rpy, "rb.rpy", 3);
    if (xyz === null || rpy === null) return null;
    return xyz ? { xyz, rpy_deg: rpy } : undefined;
  };
  const run = async (m: Mode, more: Data = {}, changed: CellSpec | null = cell) => {
    if (m === "cell") {
      const r = await send("cell", changed ? { ...changed } : { example });
      if (r) setCell(r.data.cell as CellSpec);
      return;
    }
    const rb = robot();
    if (!rb) return;
    const body: Data = { robot: rb, ...more };
    if (m === "plan" || m === "trajectory") {
      const start = row(form.from, "rb.from"), to = m === "trajectory" ? row(form.to, "rb.to") : undefined, g = to ? undefined : goal();
      if (start === null || to === null || g === null) return;
      Object.assign(body, { start, end: to, target: g });
      if (m === "plan") {
        const boxes = form.obstacles.trim() ? numbers(form.obstacles, 6) : [];
        if (!boxes) { setError(`${t("rb.obstacles")}`); return; }
        Object.assign(body, { margin_mm: Number(form.margin) || 0, obstacles: boxes.map((b) => ({ centre: b.slice(0, 3), size: b.slice(3) })) });
      } else {
        Object.assign(body, { path: form.path, profile: form.profile });
        if (form.duration.trim()) body.duration_s = Number(form.duration);
      }
    }
    const r = await send(m, body);
    if (r && m === "kinematics") setJoints(r.data.q_rad as number[]);
  };
  // each view opens with a worked generic example
  useEffect(() => { if (!results[mode] && !(mode !== "cell" && model === "urdf" && !urdf)) void run(mode); }, [mode]); // eslint-disable-line react-hooks/exhaustive-deps
  const choose = (m: (typeof MODELS)[number]) => { setModel(m); setJoints(null); setJoint(0); setForm((f) => ({ ...f, ...START[m], to: "" })); setResults((s) => ({ cell: s.cell })); };
  useEffect(() => { if (mode !== "cell" && model !== "urdf" && !results[mode]) void run(mode); }, [model]); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = results[mode] ?? null, d = shown?.data ?? {};
  const seek = useCallback((f: (v: number) => number) => setTime(f), []);
  const rm = shown && mode !== "cell" ? (d.robot as RobotModel) : null;
  const deg = (i: number, v: number) => (rm?.joints[i]?.kind === "prismatic" ? v : (v * 180) / Math.PI);
  const turn = (i: number, v: number) => {
    const next = (joints ?? (d.q_rad as number[])).map((o, k) => (k === i ? v : o));
    setJoints(next);
    window.clearTimeout(timer.current);
    // the drawing follows at once; the numbers come from the calculation
    timer.current = window.setTimeout(() => void run("kinematics", { q: next.map((x, k) => { const j = rm!.joints[k]!, y = Math.min(j.upper, Math.max(j.lower, x)); return j.kind === "prismatic" ? y : (y * 180) / Math.PI; }) }), 220);
  };
  const tool = rm && joints && mode === "kinematics" ? frames(rm, joints).tool.elements : null;
  const setP = (more: Partial<PartSpec>) => setCell((c) => c && { ...c, parts: c.parts.map((p, i) => (i === part ? { ...p, ...more } : p)) });
  const p = cell?.parts[Math.min(part, cell.parts.length - 1)];
  const move = (name: string, end: "start" | "goal", at: V3) => {
    if (!cell) return;
    const next = { ...cell, parts: cell.parts.map((x) => (x.name === name ? { ...x, [end]: at } : x)) };
    setCell(next);
    setPart(Math.max(0, next.parts.findIndex((x) => x.name === name)));
    void run("cell", {}, next);
  };
  const field = (key: keyof typeof form, label: MessageKey, rows = 0): ReactNode => (
    <label className={rows ? "wide" : undefined}><span>{t(label)}</span>{rows ? <textarea dir="ltr" rows={rows} value={form[key]} data-testid={`rb-${key}`} onChange={(e) => setForm({ ...form, [key]: e.target.value })} /> : <input dir="ltr" value={form[key]} data-testid={`rb-${key}`} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />}</label>
  );
  const mm = (v: unknown) => (typeof v === "number" ? `${(v * 1000).toFixed(0)} mm` : "—");
  const tiles: [MessageKey, string, boolean?][] = !shown ? [] : mode === "cell" ? [["rb.t.cycle", `${num(d.cycle_s).toFixed(1)} s`], ["rb.t.rate", num(d.cycles_per_hour).toFixed(0)], ["rb.t.gap", mm(d.min_robot_gap_m)], ["rb.t.near", mm(d.min_obstacle_gap_m)], ["rb.t.speedup", `${num(d.speed_up).toFixed(2)}×`]]
    : mode === "plan" ? [["rb.t.duration", `${num(d.duration_s).toFixed(2)} s`], ["rb.t.length", `${num(d.tool_path_m).toFixed(2)} m`], ["rb.t.clear", mm(d.min_clearance_m)], ["rb.t.direct", num(d.direct_path_clearance_m) < 0 ? t("rb.t.hits") : mm(d.direct_path_clearance_m), num(d.direct_path_clearance_m) < 0]]
      : mode === "trajectory" ? [["rb.t.duration", `${num(d.duration_s).toFixed(2)} s`], ["rb.t.length", `${num(d.tool_path_m).toFixed(2)} m`], ["rb.t.speed", `${num(d.peak_tool_speed_m_s).toFixed(2)} m/s`], ["rb.t.busiest", `${(Math.max(...(d.peak_speed_share as number[])) * 100).toFixed(0)} %`, d.within_limits === false]]
        : mode === "workspace" ? [["rb.t.reach", `${num(d.max_reach_m).toFixed(3)} m`], ["rb.t.side", `${num(d.horizontal_reach_m).toFixed(3)} m`], ["rb.t.volume", `${num(d.volume_m3).toPrecision(3)} ± ${num(d.volume_error_m3).toPrecision(1)} m³`], ["rb.t.height", (d.box_m as number[][]).map((b) => (b[2] ?? 0).toFixed(2)).join(" … ") + " m"]]
          : [["rb.t.x", `${(tool?.[12] ?? 0).toFixed(3)} m`], ["rb.t.y", `${(tool?.[13] ?? 0).toFixed(3)} m`], ["rb.t.z", `${(tool?.[14] ?? 0).toFixed(3)} m`], ["rb.t.manip", num(d.manipulability).toPrecision(3), d.near_singular === true]];
  const charts = useMemo(() => {
    if (!shown) return null;
    const v = shown.data;
    if (shown.mode === "cell") { const y = v.robot_gap_m as number[] | null; return y && [["gap", "rb.c.gap", [{ name: t("rb.c.gap"), x: y.map((_, i) => i * num(v.dt_s)), y: y.map((g) => g * 1000) }]]] as const; }
    const x = v.t_s as number[] | undefined;
    if (!x) return null;
    if (shown.mode === "plan") { const y = v.clearance_m as number[] | null; return y && [["clear", "rb.c.clear", [{ name: t("rb.c.clear"), x, y: y.map((g) => g * 1000) }]]] as const; }
    return [["speed", "rb.c.speed", [{ name: t("rb.c.speed"), x, y: v.tool_speed as number[] }]], ["joint", "rb.c.joint", [{ name: t("rb.c.joint"), x, y: (v.q as number[][]).map((r) => r[joint] ?? 0) }]], ["jointspeed", "rb.c.jointspeed", [{ name: t("rb.c.jointspeed"), x, y: (v.qd as number[][]).map((r) => r[joint] ?? 0) }]]] as const;
  }, [shown, t, joint]);
  const save = () => { const a = document.createElement("a"), url = URL.createObjectURL(new Blob([String(d.urdf)], { type: "application/xml" })); a.href = url; a.download = "robot.urdf"; a.click(); URL.revokeObjectURL(url); };

  return (
    <section className="vx-ms vx-fl vx-rb" data-sim="" role="dialog" aria-label={t("rb.title")} data-testid="robotics" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("rb.title")}</h2>
        <span className="vx-ms-note">{t("rb.note")}</span>
        <button type="button" className="vx-ms-x" aria-label={t("rb.close")} onClick={onClose}>×</button>
      </header>
      <aside className="vx-ms-side">
        <div className="vx-fl-modes" role="group">
          {MODES.map((m) => <button key={m} type="button" className="vx-btn" aria-pressed={mode === m} data-testid={`rb-mode-${m}`} onClick={() => { setMode(m); setError(null); setTime(0); }}>{t(`rb.mode.${m}`)}</button>)}
        </div>
        <form className="vx-fl-form" onSubmit={(e) => { e.preventDefault(); void run(mode); }}>
          {mode === "cell" ? <>
            <label><span>{t("rb.example")}</span><select value={example} data-testid="rb-example" onChange={(e) => { const v = e.target.value as typeof example; setExample(v); setCell(null); setPart(0); void send("cell", { example: v }).then((r) => { if (r) setCell(r.data.cell as CellSpec); }); }}>{EXAMPLES.map((v) => <option key={v} value={v}>{t(`rb.ex.${v}`)}</option>)}</select></label>
            {cell && p && <>
              <fieldset><legend>{t("rb.parts")}</legend>
                <label><span>{t("rb.part")}</span><select value={Math.min(part, cell.parts.length - 1)} data-testid="rb-part" onChange={(e) => setPart(Number(e.target.value))}>{cell.parts.map((x, i) => <option key={x.name} value={i}>{x.name}</option>)}</select></label>
                <label className="wide"><span>{t("rb.start")}</span><Xyz v={p.start} label={t("rb.start")} on={(v) => setP({ start: v as V3 })} /></label>
                <label className="wide"><span>{t("rb.goal")}</span><Xyz v={p.goal} label={t("rb.goal")} on={(v) => setP({ goal: v as V3 })} /></label>
                <label><span>{t("rb.by")}</span><select value={p.robot ?? ""} data-testid="rb-by" onChange={(e) => setP({ robot: e.target.value || null })}><option value="">{t("rb.any")}</option>{cell.robots.map((x) => <option key={x.name} value={x.name}>{x.name}</option>)}</select></label>
                <span style={{ display: "flex", gap: 6 }}>
                  <button type="button" className="vx-btn" data-testid="rb-add" disabled={cell.parts.length >= 12} onClick={() => { let k = cell.parts.length + 1; while (cell.parts.some((x) => x.name === `part ${k}`)) k++; setCell({ ...cell, parts: [...cell.parts, { ...p, name: `part ${k}`, start: [p.start[0], p.start[1] + 0.1, p.start[2]], goal: [p.goal[0], p.goal[1] + 0.1, p.goal[2]], after: [] }] }); setPart(cell.parts.length); }}>{t("rb.add")}</button>
                  <button type="button" className="vx-btn" disabled={cell.parts.length < 2} onClick={() => { setCell({ ...cell, parts: cell.parts.filter((x) => x !== p).map((x) => ({ ...x, after: x.after.filter((n) => n !== p.name) })) }); setPart(0); }}>{t("rb.remove")}</button>
                </span>
              </fieldset>
              <fieldset><legend>{t("rb.robots")}</legend>
                {cell.robots.map((x, i) => <label key={x.name} className="wide"><span>{x.name}: {t("rb.base")}</span><Xyz v={[...x.xyz, x.yaw_deg]} label={x.name} on={(v) => setCell({ ...cell, robots: cell.robots.map((o, k) => (k === i ? { ...o, xyz: v.slice(0, 3) as V3, yaw_deg: v[3] ?? 0 } : o)) })} /></label>)}
              </fieldset>
              <label><span>{t("rb.grip")}</span><input type="number" step="0.05" min="0.05" value={cell.grip_s} data-testid="rb-grip" onChange={(e) => setCell({ ...cell, grip_s: Number(e.target.value) })} /></label>
              <label><span>{t("rb.gap")}</span><input type="number" step="5" min="5" value={cell.robot_gap_mm} data-testid="rb-gap" onChange={(e) => setCell({ ...cell, robot_gap_mm: Number(e.target.value) })} /></label>
            </>}
          </> : <>
            <label><span>{t("rb.robot")}</span><select value={model} data-testid="rb-model" onChange={(e) => choose(e.target.value as typeof model)}>{MODELS.map((v) => <option key={v} value={v}>{t(`rb.m.${v}`)}</option>)}</select></label>
            {model === "dh" && <><label className="wide"><span>{t("rb.dh")}</span><textarea dir="ltr" rows={4} value={dh} data-testid="rb-dh" onChange={(e) => setDh(e.target.value)} /></label><label className="check"><input type="checkbox" checked={modified} onChange={(e) => setModified(e.target.checked)} /><span>{t("rb.modified")}</span></label></>}
            {model === "urdf" && <label className="wide"><span>{t("rb.urdf")}</span><textarea dir="ltr" rows={8} value={urdf} data-testid="rb-urdf" onChange={(e) => setUrdf(e.target.value)} /></label>}
            {mode === "kinematics" && rm && <fieldset><legend>{t("rb.joints")}</legend>{rm.joints.map((j, i) => { const v = joints?.[i] ?? 0; return <div key={j.name} className="vx-rb-joint"><span>{j.name}</span><input type="range" min={j.lower} max={j.upper} step={(j.upper - j.lower) / 720 || 0.001} value={v} aria-label={j.name} data-testid={`rb-q${i}`} onChange={(e) => turn(i, Number(e.target.value))} /><output><bdi>{j.kind === "prismatic" ? `${v.toFixed(3)} m` : `${deg(i, v).toFixed(1)}°`}</bdi></output></div>; })}</fieldset>}
            {(mode === "plan" || mode === "trajectory") && field("from", "rb.from")}
            {mode === "trajectory" && field("to", "rb.to")}
            {mode !== "workspace" && <>{field("target", "rb.target")}{field("rpy", "rb.rpy")}</>}
            {mode === "kinematics" && <button type="button" className="vx-btn" data-testid="rb-solve" disabled={busy} onClick={() => { const g = goal(); if (g) void run("kinematics", { target: g }); }}>{t("rb.solve")}</button>}
            {mode === "plan" && <>{field("obstacles", "rb.obstacles", 4)}{field("margin", "rb.margin")}</>}
            {mode === "trajectory" && <>
              <label><span>{t("rb.path")}</span><select value={form.path} data-testid="rb-path" onChange={(e) => setForm({ ...form, path: e.target.value })}><option value="joint">{t("rb.path.joint")}</option><option value="line">{t("rb.path.line")}</option></select></label>
              {form.path === "joint" && <label><span>{t("rb.profile")}</span><select value={form.profile} data-testid="rb-profile" onChange={(e) => setForm({ ...form, profile: e.target.value })}><option value="quintic">{t("rb.p.quintic")}</option><option value="trapezoid">{t("rb.p.trapezoid")}</option></select></label>}
              {field("duration", "rb.duration")}
            </>}
          </>}
          {mode !== "kinematics" || model === "dh" || model === "urdf" ? <button type="submit" className="vx-btn vx-btn--primary" disabled={busy} data-testid="rb-run">{t(busy ? "rb.running" : "rb.run")}</button> : null}
        </form>
        {error && <p className="vx-ms-error" role="alert" data-testid="rb-error">{error}</p>}
      </aside>
      <main className="vx-ms-main vx-fl-main">
        {shown ? <Stage key={`${mode}-${mode === "kinematics" ? rm?.name : shown.text}`} r={mode === "kinematics" ? (keep(shown)) : shown} q={mode === "kinematics" ? joints : null} time={time} onMove={move} seek={seek} /> : <p className="vx-ms-dim">{t(busy ? "rb.running" : "rb.empty")}</p>}
      </main>
      <aside className="vx-ms-verify" data-testid="rb-results">
        {shown && <>
          <dl className="vx-fl-tiles">{tiles.map(([label, value, bad]) => <div key={label} data-bad={bad || undefined}><dt>{t(label)}</dt><dd><bdi>{value}</bdi></dd></div>)}</dl>
          {mode === "kinematics" && d.near_singular === true && <p role="status">{t("rb.t.singular")}</p>}
          <p className="vx-fl-text" role="status" data-testid="rb-text" dir="ltr">{shown.text}</p>
          {mode === "cell" && <section aria-label={t("rb.usage")}><h3>{t("rb.usage")}</h3><div className="vx-rb-use">{Object.entries(d.robots as Record<string, CellRobot>).map(([name, v]) => <div key={name}><bdi>{name}</bdi><span>{(v.utilisation * 100).toFixed(0)} %</span><progress max={1} value={v.utilisation} aria-label={name} /><small>{v.parts} {t("rb.u.parts")} · {t("rb.u.busy")} {v.busy_s.toFixed(1)} s · {t("rb.u.wait")} {v.wait_s.toFixed(1)} s</small></div>)}</div></section>}
          {mode === "kinematics" && <>
            {(d.solutions_rad as number[][]).length > 0 && <div className="vx-fl-modes" role="group" aria-label={t("rb.t.found")}>{(d.solutions_rad as number[][]).slice(0, 8).map((s, i) => <button key={i} type="button" className="vx-btn" data-testid={`rb-sol-${i}`} aria-pressed={joints === s} onClick={() => setJoints(s)}>{t("rb.posture").replace("{n}", String(i + 1))}</button>)}</div>}
            <button type="button" className="vx-btn" data-testid="rb-save-urdf" onClick={save}>{t("rb.save_urdf")}</button>
          </>}
          {mode === "trajectory" && rm && <div className="vx-fl-modes vx-rb-pick" role="group" aria-label={t("rb.joints")}>{rm.joints.map((j, i) => <button key={j.name} type="button" className="vx-btn" aria-pressed={joint === i} data-testid={`rb-joint-${i}`} onClick={() => setJoint(i)}>{j.name}</button>)}</div>}
          {charts?.map(([id, title, series]) => <LineChart key={id} title={t(title)} xLabel="s" series={[...series]} cursor={Math.min(time, endOf(shown))} testId={`rb-chart-${id}`} />)}
          {Array.isArray(d.assumed) && <details><summary>{t("rb.assumed")}</summary><ul dir="ltr">{(d.assumed as string[]).map((a) => <li key={a}>{a}</li>)}</ul></details>}
        </>}
      </aside>
    </section>
  );
}

/** While a joint is being turned the robot stays the same: keep its scene, move only the pose. */
const seen = new Map<string, Result>();
function keep(r: Result): Result {
  const id = JSON.stringify(r.data.robot), old = seen.get(id);
  if (old) return old;
  seen.clear();
  seen.set(id, r);
  return r;
}
