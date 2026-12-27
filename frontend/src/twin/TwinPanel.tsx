import { useCallback, useEffect, useRef, useState } from "react";
import { useI18n } from "../i18n/I18n";
import { MultibodyStage } from "../forge/MultibodyStage";
import { boundsOf, type Box2, type Plane } from "../forge/multibodyMath";
import { saturated, torqueLimits, trackPeaks, type TwinModelFile, farthest } from "./designTwin";
import { controlRange, TwinClient, type Loaded, type Telemetry, type TwinEvent } from "./twinClient";

/** Trace colours: gold, orange, ember, light gold, grey (brand palette only). */
const TRACE = ["#dca43c", "#ef792f", "#af5500", "#ffd27a", "#b6b6b6", "#c48a2c"];
const WINDOW_S = 10;
/** A side view with the vertical up (every preset moves in, or shows best in, the x–z plane). */
const STAGE: Plane = "xz";
/** Sensor-style reading: fixed decimals, so that a joint at rest reads 0 and not 1.9e-4. */
const reading = (n: number | null | undefined, digits: number) => (n === null || n === undefined || !Number.isFinite(n) ? "—" : (Math.round(n * 10 ** digits) / 10 ** digits + 0).toFixed(digits));
const fmt = (n: number | null | undefined, p = 4) => (n === null || n === undefined || !Number.isFinite(n) ? "—" : String(Number(n.toPrecision(p))));

/** Live plot of every joint position over the last ten seconds of simulated time. */
function TelemetryPlot({ history, label, pick = (f) => f.q, testId = "twin-plot" }: { history: Telemetry[]; label: string; pick?: (f: Telemetry) => number[]; testId?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current;
    const ctx = c?.getContext?.("2d");
    if (!c || !ctx || history.length < 2) return;
    const w = c.width, h = c.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#000000";
    ctx.fillRect(0, 0, w, h);
    const t1 = history[history.length - 1]!.t, t0 = t1 - WINDOW_S;
    const n = pick(history[0]!).length;
    let lo = Infinity, hi = -Infinity;
    for (const f of history) for (const v of pick(f)) {
      lo = Math.min(lo, v);
      hi = Math.max(hi, v);
    }
    if (hi - lo < 1e-9) {
      lo -= 1;
      hi += 1;
    }
    ctx.strokeStyle = "#2e2e2e";
    ctx.lineWidth = 1;
    ctx.beginPath();
    const zero = h - ((0 - lo) / (hi - lo)) * h;
    ctx.moveTo(0, zero);
    ctx.lineTo(w, zero);
    ctx.stroke();
    for (let k = 0; k < n; k++) {
      ctx.strokeStyle = TRACE[k % TRACE.length]!;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      history.forEach((f, i) => {
        const x = ((f.t - t0) / WINDOW_S) * w;
        const y = h - (((pick(f)[k] ?? 0) - lo) / (hi - lo)) * h;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    }
    ctx.fillStyle = "#b6b6b6";
    ctx.font = "11px sans-serif";
    ctx.fillText(`${fmt(hi, 4)}`, 4, 12);
    ctx.fillText(`${fmt(lo, 4)}`, 4, h - 4);
  }, [history, pick]);
  return <canvas ref={ref} width={480} height={140} className="vx-twin-plot" data-testid={testId} role="img" aria-label={label} />;
}

/** The studio's own design for the twin: its model spec and, optionally, its motion study. */
export interface TwinDesign {
  label: string;
  model: TwinModelFile["model"];
  /** a keyframed study (joint targets in degrees at time t) the servos can be driven with */
  study?: { keys: { t: number; angles: Record<string, number> }[]; at: (t: number) => Record<string, number> };
}

const pickTau = (f: Telemetry) => f.tau;
const DESIGN = "this design";

/** Digital-twin control panel: a MuJoCo session in a sandboxed worker, driven over the twin WebSocket. */
export function TwinPanel({ design, auto = false, goal, onPose }: {
  design?: TwinDesign;
  /** connect, load the design and run it at once, and load it again whenever it changes */
  auto?: boolean;
  /** where the studio's sliders stand (degrees): the drives of its own twin are sent there */
  goal?: Record<string, number>;
  /** the simulated joint values of every frame while the design's twin is loaded; null when it ends */
  onPose?: (q: Record<string, number> | null) => void;
} = {}) {
  const { t } = useI18n();
  const client = useRef<TwinClient | null>(null);
  const [open, setOpen] = useState(false);
  const [session, setSession] = useState<string | null>(null);
  const [presets, setPresets] = useState<string[]>(["robot_arm", "double_pendulum", "pendulum", "slider_crank"]);
  const [preset, setPreset] = useState(design ? DESIGN : "robot_arm");
  const [driving, setDriving] = useState(false);
  const studyRef = useRef(design?.study);
  studyRef.current = design?.study;
  const limits = design && preset === DESIGN ? torqueLimits(design.model) : {};
  const [model, setModel] = useState<Loaded | null>(null);
  const [tel, setTel] = useState<Telemetry | null>(null);
  const [history, setHistory] = useState<Telemetry[]>([]);
  const [targets, setTargets] = useState<Record<string, number>>({});
  const [gains, setGains] = useState<Record<string, { kp: string; kv: string }>>({});
  const [error, setError] = useState<string | null>(null);
  const [network, setNetwork] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const bounds = useRef<Box2 | null>(null);
  const geoms = useRef<Loaded["geoms"]>([]);
  const [, force] = useState(0);
  /** the largest distance of a joint from where the driven study wants it (degrees) */
  const [lag, setLag] = useState<{ joint: string; deg: number } | null>(null);
  const [peaks, setPeaks] = useState<Record<string, number>>({});
  const joints = useRef<string[]>([]);
  const told = useRef<Record<string, number>>({}); // the last position sent to each drive
  const limitsRef = useRef(limits);
  limitsRef.current = limits;
  const own = useRef(false); // the loaded model is the studio's design
  const poseRef = useRef(onPose);
  poseRef.current = onPose;

  const onEvent = useCallback((e: TwinEvent) => {
    if (e.type === "ready") {
      setSession(e.session);
      if (autoRef.current) loadRef.current();
      setPresets(e.presets);
      setNetwork(String(e.isolation?.network ?? ""));
    } else if (e.type === "loaded") {
      setDriving(false);
      setModel(e);
      setBusy(false);
      setHistory([]);
      bounds.current = null;
      geoms.current = e.geoms;
      setPeaks({}); setLag(null);
      joints.current = e.joints.map((j) => j.name);
      told.current = {};
      if (autoRef.current && own.current) client.current?.send({ cmd: "run", rate_hz: 50 });
      setTargets(Object.fromEntries(e.joints.map((j) => [j.name, j.initial])));
      setGains(Object.fromEntries(e.actuators.map((a) => [a.joint, { kp: String(a.kp), kv: String(a.kv) }])));
      setError(null);
    } else if (e.type === "telemetry") {
      // a fixed drawing scale: the union of every pose seen since the model was loaded
      if (e.pose.length && geoms.current.length) {
        const b = boundsOf(geoms.current, [e.pose], STAGE);
        const u = bounds.current;
        const pad = 0.05;
        bounds.current = u
          ? { x0: Math.min(u.x0, b.x0), x1: Math.max(u.x1, b.x1), y0: Math.min(u.y0, b.y0), y1: Math.max(u.y1, b.y1) }
          : { x0: b.x0 - pad, x1: b.x1 + pad, y0: b.y0 - pad, y1: b.y1 + pad };
      }
      setTel(e);
      const at = e.follow_s ?? null;
      setDriving(at !== null);
      if (at !== null && studyRef.current) {
        const now = studyRef.current.at(at);
        setTargets((s) => ({ ...s, ...now }));
        setLag((l) => farthest(l, joints.current, e.q, now));
      }
      if (own.current) {
        setPeaks((p) => trackPeaks(p, joints.current, e.tau_max ?? e.tau, limitsRef.current));
        poseRef.current?.(Object.fromEntries(joints.current.map((j, i) => [j, e.q[i] ?? 0])));
      }
      setHistory((h) => {
        const out = [...h, e].filter((f) => f.t >= e.t - WINDOW_S && f.t <= e.t);
        return out.length > 1000 ? out.slice(-1000) : out;
      });
    } else if (e.type === "error") {
      setBusy(false);
      setError(`${e.code}${e.message ? `: ${e.message}` : ""}`);
    } else if (e.type === "closed" || e.type === "bye") {
      setError(e.reason ? `${t("twin.closed")}: ${e.reason}` : t("twin.closed"));
    }
  }, [t]);

  useEffect(() => () => {
    client.current?.close();
    poseRef.current?.(null);
  }, []);
  useEffect(() => {
    const id = setInterval(() => force((x) => x + 1), 1000);  // refresh the rate and latency labels
    return () => clearInterval(id);
  }, []);

  const autoRef = useRef(auto);
  const loadRef = useRef<() => void>(() => undefined);
  useEffect(() => {
    if (auto) connect();
    // connects once; the design is loaded when the session is ready
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const ref = design?.model;
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (!auto || !ref) return;
    const id = setTimeout(() => { if (own.current) loadRef.current(); }, 400);
    return () => clearTimeout(id);
  }, [auto, ref]);

  function connect() {
    if (open) {
      client.current?.close();
      return;
    }
    const c = new TwinClient(onEvent, (o) => {
      setOpen(o);
      if (!o) {
        setSession(null);
        if (own.current) poseRef.current?.(null);
      }
    });
    client.current = c;
    if (!c.connect()) setError(t("twin.no_token"));
  }
  const send = (cmd: Record<string, unknown> & { cmd: string }) => client.current?.send(cmd);
  const load = () => {
    setBusy(true);
    if (own.current && preset !== DESIGN) poseRef.current?.(null);
    own.current = preset === DESIGN && Boolean(design);
    if (preset === DESIGN && design) send({ cmd: "load", model: design.model });
    else send({ cmd: "load", preset });
  };
  loadRef.current = load;
  // servo-driven study: the worker follows the keyframed joint targets at the physics timestep;
  // MuJoCo decides whether the servos can keep up within their torque limits
  const stopDrive = () => send({ cmd: "follow", keys: [] });
  const startDrive = () => {
    const st = design?.study;
    if (!st || !model) return;
    const known = new Set(model.actuators.map((a) => a.joint)); // the joints of a linkage have no drive
    send({ cmd: "run", rate_hz: 50 });
    setPeaks({}); setLag(null);
    send({ cmd: "follow", keys: st.keys.map((k) => ({ t: k.t, targets: Object.fromEntries(Object.entries(k.angles).filter(([j]) => known.has(j))) })) });
  };

  // the sliders of the studio are the positions its servos are told to go to
  useEffect(() => {
    if (!goal || !model || !own.current || driving) return;
    for (const { joint } of model.actuators) {
      const v = goal[joint];
      if (v === undefined || v === told.current[joint]) continue;
      told.current[joint] = v;
      setTargets((s) => ({ ...s, [joint]: v }));
      client.current?.send({ cmd: "set_target", joint, value: v });
    }
  }, [goal, model, driving]);

  const stats = client.current?.stats;
  const now = performance.now();
  return (
    <section className="vx-twin" data-testid="twin-panel">
      <p className="vx-ms-dim">{t("twin.note")}</p>
      <div className="vx-pv-actions">
        <button type="button" className="vx-btn" data-testid="twin-connect" onClick={connect}>
          {open ? t("twin.disconnect") : t("twin.connect")}
        </button>
        <select value={preset} onChange={(e) => setPreset(e.target.value)} disabled={!open} aria-label={t("twin.preset")} data-testid="twin-preset">
          {design && <option value={DESIGN}>{design.label}</option>}
          {presets.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
        <button type="button" className="vx-btn" disabled={!open || busy} onClick={load} data-testid="twin-load">
          {busy ? t("twin.loading") : t("twin.load")}
        </button>
      </div>
      {model && (
        <>
          <div className="vx-pv-actions">
            <button type="button" className="vx-btn" disabled={!open} onClick={() => send({ cmd: "run", rate_hz: 50 })} data-testid="twin-run">
              {t("twin.run")}
            </button>
            <button type="button" className="vx-btn" disabled={!open} onClick={() => send({ cmd: "pause" })} data-testid="twin-pause">
              {t("twin.pause")}
            </button>
            <button type="button" className="vx-btn" disabled={!open} onClick={() => send({ cmd: "step", n: Math.max(1, Math.round(0.02 / model.timestep)) })} data-testid="twin-step">
              {t("twin.step")}
            </button>
            <button type="button" className="vx-btn" disabled={!open} onClick={() => { setPeaks({}); setLag(null); send({ cmd: "reset" }); }} data-testid="twin-reset">
              {t("twin.reset")}
            </button>
            {design?.study && preset === DESIGN && (
              <button type="button" className="vx-btn" disabled={!open} aria-pressed={driving} onClick={driving ? stopDrive : startDrive} data-testid="twin-drive">
                {driving ? t("twin.drive_stop") : t("twin.drive")}
              </button>
            )}
          </div>
          {tel && bounds.current && (
            <MultibodyStage geoms={model.geoms} frame={tel.pose} plane={STAGE} bounds={bounds.current} label={t("twin.view")} width={480} height={260} />
          )}
          {design && preset === DESIGN && Object.keys(peaks).length > 0 && (
            <p className="vx-twin-peak" data-testid="twin-peak">
              {(() => {
                const [j, v] = Object.entries(peaks).sort((a, b) => b[1] - a[1])[0]!;
                return `${t("twin.peak")}: ${j} ${Math.round(100 * v)} % ${t("twin.of_limit")} · ${v >= 0.97 ? t("twin.cannot_hold") : t("twin.holds")}`;
              })()}
              {lag && <span data-testid="twin-lag"> · {t("twin.farthest")}: {lag.joint} {lag.deg.toFixed(1)}°</span>}
            </p>
          )}
          <div className="vx-twin-scroll">
            <table className="vx-forge-parts vx-twin-joints" data-testid="twin-joints">
              <thead>
                <tr>
                  <th>{t("mb.joint")}</th>
                  <th>{t("twin.target")}</th>
                  <th>q</th>
                  <th>τ (N·m)</th>
                  {design && preset === DESIGN && <th>{t("twin.limit")}</th>}
                  {design && preset === DESIGN && <th>{t("twin.peak")}</th>}
                </tr>
              </thead>
              <tbody>
                {model.joints.map((j, k) => {
                  const a = model.actuators.find((x) => x.joint === j.name);
                  const [lo, hi] = controlRange(j, a);
                  return (
                    <tr key={j.name}>
                      <td style={{ color: TRACE[k % TRACE.length] }}>{j.name}</td>
                      <td>
                        {a ? (
                          <input
                            type="range"
                            min={lo}
                            max={hi}
                            step={(hi - lo) / 400}
                            value={targets[j.name] ?? 0}
                            disabled={!open}
                            aria-label={`${j.name} ${t("twin.target")} (${j.unit}, ${a.kind})`}
                            title={`${fmt(targets[j.name], 4)} ${j.unit} (${a.kind})`}
                            data-testid={`twin-slider-${j.name}`}
                            onChange={(e) => {
                              const v = Number(e.target.value);
                              setTargets((s) => ({ ...s, [j.name]: v }));
                              send({ cmd: "set_target", joint: j.name, value: v });
                            }}
                          />
                        ) : (
                          <span className="vx-chat-meta">{t("twin.passive")}</span>
                        )}
                      </td>
                      <td title={`q̇ ${fmt(tel?.qd[k])} ${j.unit}/s`}>{reading(tel?.q[k], j.unit === "deg" ? 1 : 3)} {j.unit === "deg" ? "°" : j.unit}</td>
                      <td>{reading(tel?.tau[k], 2)}</td>
                      {design && preset === DESIGN && (
                        <td data-testid={`twin-limit-${j.name}`}>
                          {fmt(limits[j.name] ?? null, 3)}
                          {saturated(tel?.tau[k], limits[j.name]) && <strong className="vx-twin-sat" data-testid={`twin-sat-${j.name}`}> {t("twin.saturated")}</strong>}
                        </td>
                      )}
                      {design && preset === DESIGN && <td data-testid={`twin-peak-${j.name}`}>{peaks[j.name] === undefined ? "—" : `${Math.round(100 * peaks[j.name]!)} %`}</td>}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <details className="vx-twin-tune" data-testid="twin-gains">
            <summary>{t("twin.gains")}</summary>
            {model.actuators.filter((a) => a.kind !== "motor" && gains[a.joint]).map((a) => {
              const g = gains[a.joint]!;
              return (
                <span key={a.joint} className="vx-twin-gains">
                  <span>{a.joint}</span>
                  <input value={g.kp} size={5} inputMode="decimal" aria-label={`${a.joint} kp`} onChange={(e) => setGains((s) => ({ ...s, [a.joint]: { ...g, kp: e.target.value } }))} />
                  <input value={g.kv} size={4} inputMode="decimal" aria-label={`${a.joint} kv`} onChange={(e) => setGains((s) => ({ ...s, [a.joint]: { ...g, kv: e.target.value } }))} />
                  <button type="button" className="vx-btn" disabled={!open} onClick={() => send({ cmd: "set_gains", joint: a.joint, kp: Number(g.kp) || 0, kv: Number(g.kv) || 0 })}>
                    {t("twin.apply")}
                  </button>
                </span>
              );
            })}
          </details>
          <TelemetryPlot history={history} label={t("twin.plot")} />
          <TelemetryPlot history={history} label={t("twin.plot_tau")} pick={pickTau} testId="twin-plot-tau" />
        </>
      )}
      <p className="vx-chat-meta" data-testid="twin-status">
        {open ? `${t("twin.session")} ${session ?? "…"}` : t("twin.offline")}
        {model && ` · ${model.model}, ${model.dof} DOF, ${fmt(model.mass_kg, 4)} kg`}
        {tel && ` · t = ${tel.t.toFixed(2)} s${tel.running ? "" : ` (${t("twin.paused")})`}${tel.lag ? ` · ${t("twin.lag")}` : ""}`}
        {stats && ` · ${t("twin.rate")} ${fmt(stats.rate(now), 3)} Hz`}
        {stats && stats.samples > 0 && ` · ${t("twin.latency")} p50 ${fmt(stats.p50, 3)} ms, p95 ${fmt(stats.p95, 3)} ms (n = ${stats.samples})`}
        {network && ` · ${network.startsWith("enforced") ? t("twin.net_isolated") : t("twin.net_tripwire")}`}
      </p>
      {error && (
        <p className="vx-chat-meta vx-twin-error" role="alert" data-testid="twin-error">
          {error}
        </p>
      )}
    </section>
  );
}

export default TwinPanel;
