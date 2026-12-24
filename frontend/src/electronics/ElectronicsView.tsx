/** The result of one electronics run: circuit diagram with courses, board in 3D with its files, or a program with its trial. */
import { useEffect, useRef, useState } from "react";
import { api, getToken } from "../api/client";
import { LineChart, type Series } from "../flight/LineChart";
import { download, jobOfExecution } from "../forge/AssemblyView";
import { useI18n } from "../i18n/I18n";
import type { BoardData, BoardViewer } from "./boardViewer";
import { Schematic, type Stress } from "./Schematic";
import { levels, type PartRow } from "./schematicMath";
import "./electronics.css";

type Lines = Record<string, number[]>;
interface Check { name: string; status: string; detail: string }
interface Common { checks: Check[]; assumed: string[] }
interface CircuitRun extends Common { analysis: "time" | "frequency" | "dc"; output: string; nodes: string[]; parts: PartRow[]; stress?: Stress[]; course: { t?: number[]; v?: Lines; near_t?: number[]; near?: Lines; dc?: Record<string, number>; hz?: number[]; db?: Lines; phase?: Lines } }
interface BoardRun extends Common { size_mm: number[]; nets: { net: string; amps: number; width_mm: number | null; rise_k: number }[]; bom: { value: string; footprint: string; names: string[]; count: number }[] }
interface ProgramRun extends Common { mode: string; target: number; course: { t: number[]; y: number[]; u: number[]; model: number[] } }
export type Run = CircuitRun | BoardRun | ProgramRun;

function Circuit({ d }: { d: CircuitRun }) {
  const { t } = useI18n(), c = d.course;
  const [on, setOn] = useState<ReadonlySet<string>>(() => new Set([d.output, ...[...d.parts].filter((p) => p.kind === "V").sort((a, b) => Number(/→|Hz/.test(b.label)) - Number(/→|Hz/.test(a.label))).map((p) => p.nodes[0]!).filter((n) => n !== "0").slice(0, 1)]));
  const all = Object.keys(c.v ?? c.db ?? {}), pick = (x: number[] | undefined, y: Lines | undefined, names: string[]): Series[] => names.filter((n) => y?.[n]).map((n, i) => ({ name: n, x: x ?? [], y: y![n]!, dashed: i % 2 === 1 }));
  const volts = all.filter((n) => on.has(n) && !n.startsWith("i(")), amps = all.filter((n) => n.startsWith("i(")), log = (c.hz ?? []).map(Math.log10);
  const span = c.t?.[c.t.length - 1] ?? 1, [k, u] = span < 1e-3 ? [1e6, "µs"] : span < 1 ? [1e3, "ms"] : [1, "s"], t1 = c.t?.map((x) => x * k), t2 = c.near_t?.map((x) => x * k);
  return (
    <div className="vx-el-circuit">
      <div className="vx-el-scroll"><Schematic parts={d.parts} level={levels(c, d.nodes)} stress={d.stress ?? []} output={d.output} /></div>
      {all.length > 0 && <div className="vx-el-row" role="group" aria-label={t("el.nodes")}>{all.filter((n) => !n.startsWith("i(")).map((n) => <button key={n} type="button" className="vx-btn" dir="ltr" aria-pressed={on.has(n)} data-testid={`el-node-${n}`} onClick={() => setOn((s) => { const x = new Set(s); if (!x.delete(n)) x.add(n); return x; })}>{n}</button>)}</div>}
      <div className="vx-el-charts">
        {c.t && <><LineChart title={`${t("el.p.volts")} (V)`} xLabel={u} series={pick(t1, c.v, volts)} testId="el-chart-volts" />
          <LineChart title={`${t("el.p.near")} (V)`} xLabel={u} series={pick(t2, c.near, volts)} testId="el-chart-near" />
          {amps.length > 0 && <LineChart title={`${t("el.p.amps")} (A)`} xLabel={u} series={pick(t2, c.near, amps)} testId="el-chart-amps" />}</>}
        {c.hz && <><LineChart title={`${t("el.p.gain")} (dB)`} xLabel="log Hz" series={pick(log, c.db, volts)} testId="el-chart-gain" />
          <LineChart title={`${t("el.p.phase")} (°)`} xLabel="log Hz" series={pick(log, c.phase, volts)} testId="el-chart-phase" /></>}
        {c.dc && <table className="vx-fz-table" data-testid="el-dc"><tbody>{Object.entries(c.dc).map(([n, v]) => <tr key={n}><td>{n}</td><td>{Number(v.toPrecision(4))} V</td></tr>)}</tbody></table>}
      </div>
    </div>
  );
}

function Board({ d, job }: { d: BoardRun; job: string }) {
  const { t } = useI18n(), host = useRef<HTMLDivElement>(null), viewer = useRef<BoardViewer | null>(null);
  const [parts, setParts] = useState(true), [under, setUnder] = useState(false), [net, setNet] = useState<string | null>(null), [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    (async () => {
      const [data, m] = await Promise.all([api.get<BoardData>(`/forge/artifacts/${job}/board.json`), import("./boardViewer")]);
      if (live && host.current) viewer.current = new m.BoardViewer(host.current, data);
    })().catch((e: Error) => live && setProblem(e.message));
    return () => { live = false; viewer.current?.dispose(); viewer.current = null; };
  }, [job]);
  useEffect(() => { viewer.current?.show({ parts, net }); }, [parts, net]);
  const save = (name: string) => void download(job, name).catch((e: Error) => setProblem(e.message));
  return (
    <div className="vx-el-board">
      <div className="vx-part-canvas" ref={host} role="img" aria-label={t("el.board")} data-testid="el-board" />
      <div className="vx-el-row">
        <button type="button" className="vx-btn" aria-pressed={parts} data-testid="el-parts" onClick={() => setParts((p) => !p)}>{t("el.parts")}</button>
        <button type="button" className="vx-btn" aria-pressed={under} data-testid="el-under" onClick={() => { viewer.current?.look(!under); setUnder(!under); }}>{t("el.under")}</button>
        <span />
        <button type="button" className="vx-btn" data-testid="el-gerbers" onClick={() => save("gerbers.zip")}>{t("el.gerbers")}</button>
        <button type="button" className="vx-btn" data-testid="el-list" onClick={() => save("parts.csv")}>{t("el.list")}</button>
      </div>
      <div className="vx-el-row" role="group" aria-label={t("el.nets")}><span className="dim">{t("el.nets")}</span>{d.nets.map((n) => <button key={n.net} type="button" className="vx-btn" dir="ltr" aria-pressed={net === n.net} data-testid={`el-net-${n.net}`} title={n.width_mm ? `${n.amps.toPrecision(2)} A, ${n.width_mm} mm, +${n.rise_k.toFixed(1)} K` : undefined} onClick={() => setNet((x) => (x === n.net ? null : n.net))}>{n.net}</button>)}</div>
      {problem && <p className="vx-chat-meta" role="alert">{problem}</p>}
    </div>
  );
}

function Program({ d, job }: { d: ProgramRun; job: string }) {
  const { t } = useI18n(), [code, setCode] = useState(""), [problem, setProblem] = useState<string | null>(null), c = d.course;
  useEffect(() => {
    let live = true;
    const token = getToken();
    fetch(`/api/v1/forge/artifacts/${job}/firmware.c`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, credentials: "same-origin" })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`)))).then((s) => live && setCode(s)).catch((e: Error) => live && setProblem(e.message));
    return () => { live = false; };
  }, [job]);
  const save = (name: string) => void download(job, name).catch((e: Error) => setProblem(e.message)), run = d.mode !== "monitor";
  return (
    <div className="vx-el-program">
      <div className="vx-el-charts">
        <LineChart title={t("el.p.value")} xLabel="s" series={[{ name: t("el.p.value"), x: c.t, y: c.y }, ...(run ? [{ name: t("el.p.target"), x: [c.t[0]!, c.t[c.t.length - 1]!], y: [d.target, d.target], dashed: true }] : [])]} testId="el-chart-value" />
        {run && <LineChart title={`${t("el.p.effort")} (%)`} xLabel="s" series={[{ name: t("el.p.chip"), x: c.t, y: c.u }, { name: t("el.p.model"), x: c.t, y: c.model, dashed: true }]} testId="el-chart-effort" />}
      </div>
      <div className="vx-el-row"><span className="dim">firmware.c</span><span /><button type="button" className="vx-btn" data-testid="el-c" onClick={() => save("firmware.c")}>{t("el.c")}</button><button type="button" className="vx-btn" data-testid="el-hex" onClick={() => save("firmware.hex")}>{t("el.hex")}</button></div>
      <pre dir="ltr" data-testid="el-code" tabIndex={0}>{code}</pre>
      {problem && <p className="vx-chat-meta" role="alert">{problem}</p>}
    </div>
  );
}

export function Notes({ d }: { d: Common }) {
  return <><ul className="vx-mc-found" dir="ltr" data-testid="el-checks">{d.checks.map((c) => <li key={c.name} data-bad={c.status !== "passed" || undefined}>{c.detail}</li>)}</ul>
    <ul className="vx-mc-open" dir="ltr">{d.assumed.map((x) => <li key={x}>{x}</li>)}</ul></>;
}

export function ElectronicsView({ job, executionId, notes }: { job?: string; executionId?: string; notes?: boolean }) {
  const { t } = useI18n(), [on, setOn] = useState<{ job: string; d: Run } | null>(null), [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    (async () => {
      const id = job ?? (await jobOfExecution(executionId ?? "")).job, d = await api.get<Run>(`/forge/artifacts/${id}/result.json`);
      if (live) setOn({ job: id, d });
    })().catch((e: Error) => live && setProblem(e.message));
    return () => { live = false; };
  }, [job, executionId]);
  if (problem) return <p className="vx-chat-meta" role="alert">{t("forge.unavailable")} ({problem})</p>;
  if (!on) return <p className="vx-chat-meta">{t("forge.loading")}</p>;
  const { d } = on;
  return <div className="vx-el" data-testid="electronics-view">{"analysis" in d ? <Circuit d={d} /> : "size_mm" in d ? <Board d={d} job={on.job} /> : <Program d={d} job={on.job} />}{notes && <Notes d={d} />}</div>;
}
export default ElectronicsView;
