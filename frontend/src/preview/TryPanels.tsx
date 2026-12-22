/**
 * The "Try" panels of the Integrated Preview. Each runs exactly one real operation against the existing
 * gateway and shows what came back: a short summary read from the response, the raw response, the refusal
 * when there is one, and Guardian's hold when the operation waits for the owner's approval. Any number shown
 * as a reference is computed from the inputs by a closed formula, next to (never instead of) the backend value.
 */
import { lazy, Suspense, useState, type FormEvent, type ReactNode } from "react";
import { attempt, awaitingApproval, previewApi, type ExecutionRef, type Json, type Outcome } from "./api";
import { usePreviewText, type PreviewKey } from "./messages";
import { SimulationVisual } from "../sim/SimulationVisual";

const AssemblyView = lazy(() => import("../forge/AssemblyView"));
const FeaView = lazy(() => import("../forge/FeaView"));
const OptView = lazy(() => import("../forge/OptView"));
const MultibodyView = lazy(() => import("../forge/MultibodyView"));
const TwinPanel = lazy(() => import("../twin/TwinPanel"));

export type PreviewLink = "chat" | "missions" | "research" | "modeling" | "spatial" | "approvals";
export type OpenFn = (to: PreviewLink, arg?: string) => void;

export interface TryProps {
  onOpen?: OpenFn;
}

/** A summary row: label and the value exactly as the gateway sent it. */
export type Row = [string, unknown];

interface Shown {
  rows: Row[];
  raw: unknown;
  execution?: ExecutionRef | null;
  list?: string[];
}

/** The first value under `key` anywhere in `obj` (depth-first), or undefined. */
export function pick(obj: unknown, key: string, depth = 0): unknown {
  if (depth > 6 || obj === null || typeof obj !== "object") return undefined;
  if (!Array.isArray(obj) && key in (obj as Json)) return (obj as Json)[key];
  for (const v of Object.values(obj as Json)) {
    const found = pick(v, key, depth + 1);
    if (found !== undefined) return found;
  }
  return undefined;
}

export function fmt(v: unknown, yes = "yes", no = "no"): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? yes : no;
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toPrecision(8).replace(/\.?0+$/u, "");
  if (typeof v === "string") return v;
  const s = JSON.stringify(v);
  return s.length > 300 ? `${s.slice(0, 300)}…` : s;
}

const rawText = (v: unknown): string => {
  const s = JSON.stringify(v, null, 2) ?? "";
  return s.length > 6000 ? `${s.slice(0, 6000)}\n…` : s;
};

/** Runs one call, keeps its outcome; the panel turns the data into a summary. */
function useRun() {
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState<Shown | null>(null);
  const [failure, setFailure] = useState<Extract<Outcome<unknown>, { ok: false }> | null>(null);
  const run = async <T,>(call: () => Promise<T>, summarise: (d: T) => Shown) => {
    setBusy(true);
    setFailure(null);
    const out = await attempt(call);
    if (out.ok) setShown(summarise(out.data));
    else {
      setShown(null);
      setFailure(out);
    }
    setBusy(false);
  };
  return { busy, shown, failure, run, setShown };
}

function Failure({ f }: { f: Extract<Outcome<unknown>, { ok: false }> }) {
  const { t } = usePreviewText();
  return (
    <p className="vx-ms-err" role="alert" data-testid="pv-error">
      {t("pv.error")} {f.status ? `HTTP ${f.status}` : t("pv.no_answer")}
      {f.code ? ` · ${f.code}` : ""} · {f.message}
    </p>
  );
}

function Result({ shown, onOpen, onRecheck }: { shown: Shown; onOpen?: OpenFn; onRecheck?: () => void }) {
  const { t } = usePreviewText();
  const ex = shown.execution;
  return (
    <div className="vx-pv-result" data-testid="pv-result" aria-live="polite">
      {ex && awaitingApproval(ex) && (
        <div className="vx-ms-approval" data-testid="pv-awaiting">
          <strong>{t("pv.awaiting")}</strong>
          <span className="vx-ms-dim">
            {t("pv.approval_id")}: <code>{ex.approval_id ?? "—"}</code> · <code>{ex.id}</code>
          </span>
          <div className="vx-pv-actions">
            {onOpen && (
              <button type="button" onClick={() => onOpen("approvals")}>
                {t("pv.open_approvals")}
              </button>
            )}
            {onRecheck && (
              <button type="button" onClick={onRecheck}>
                {t("pv.check_again")}
              </button>
            )}
          </div>
        </div>
      )}
      {shown.rows.length > 0 && (
        <dl className="vx-rs-dl">
          {shown.rows.map(([k, v], i) => (
            <div key={`${k}:${i}`} className="vx-pv-pair">
              <dt>{k}</dt>
              <dd data-testid={`pv-row-${k}`}>{fmt(v, t("pv.yes"), t("pv.no"))}</dd>
            </div>
          ))}
        </dl>
      )}
      {shown.list && (shown.list.length === 0 ? <p className="vx-ms-dim">{t("pv.t.empty")}</p> : (
        <ul className="vx-ms-list">
          {shown.list.map((s, i) => <li key={i}>{s}</li>)}
        </ul>
      ))}
      <details className="vx-pv-raw">
        <summary>{t("pv.raw")}</summary>
        <pre>{rawText(shown.raw)}</pre>
      </details>
    </div>
  );
}

/** A labelled one-field form with a Run button. */
function Form({ id, label, children, busy, onSubmit, submit }: { id: string; label: string; children: ReactNode; busy: boolean; onSubmit: () => void; submit?: string }) {
  const { t } = usePreviewText();
  const go = (e: FormEvent) => {
    e.preventDefault();
    onSubmit();
  };
  return (
    <form className="vx-pv-form" onSubmit={go}>
      <label htmlFor={id}>{label}</label>
      <div className="vx-pv-field">
        {children}
        <button type="submit" className="vx-ms-primary" disabled={busy} data-testid={`${id}-run`}>
          {busy ? t("pv.running") : (submit ?? t("pv.run"))}
        </button>
      </div>
    </form>
  );
}

/** A Try panel that is only a button (lists and reads). */
function Button({ id, busy, onClick, label }: { id: string; busy: boolean; onClick: () => void; label?: string }) {
  const { t } = usePreviewText();
  return (
    <button type="button" className="vx-ms-primary" data-testid={`${id}-run`} disabled={busy} onClick={onClick}>
      {busy ? t("pv.running") : (label ?? t("pv.t.list"))}
    </button>
  );
}

function Panel({ r, children, onOpen, onRecheck }: { r: ReturnType<typeof useRun>; children: ReactNode; onOpen?: OpenFn; onRecheck?: () => void }) {
  return (
    <>
      {children}
      {r.failure && <Failure f={r.failure} />}
      {r.shown && <Result shown={r.shown} onOpen={onOpen} onRecheck={onRecheck} />}
    </>
  );
}

// ---- the panels --------------------------------------------------------------------------------------------

export function CoreTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const [text, setText] = useState(() => t("pv.t.understand_default"));
  const r = useRun();
  const go = () =>
    r.run(
      () => previewApi.understand(text),
      (d) => ({
        raw: d,
        rows: ["language", "intent", "task", "task_confidence", "complexity", "privacy", "needs_clarification", "output_format"].map((k) => [k, d[k]] as Row),
      }),
    );
  return (
    <Panel r={r} onOpen={onOpen}>
      <Form id="pv-core" label={t("pv.t.understand_label")} busy={r.busy || !text.trim()} onSubmit={go}>
        <input id="pv-core" value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} />
      </Form>
    </Panel>
  );
}

const TASKS = ["general", "reasoning", "programming", "math_science", "quick", "vision", "embeddings", "speech"];

export function RouterTry() {
  const { t } = usePreviewText();
  const [task, setTask] = useState("math_science");
  const r = useRun();
  const go = () =>
    r.run(
      () => previewApi.route(task),
      (d) => ({ raw: d, rows: ["outcome", "status", "task_category", "selected_provider", "selected_model", "reason"].map((k) => [k, d[k]] as Row) }),
    );
  return (
    <Panel r={r}>
      <Form id="pv-router" label={t("pv.t.route_label")} busy={r.busy} onSubmit={go}>
        <select id="pv-router" value={task} onChange={(e) => setTask(e.target.value)}>
          {TASKS.map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
      </Form>
    </Panel>
  );
}

export function AgentsTry() {
  const r = useRun();
  const go = () =>
    r.run(previewApi.agents, (d) => ({
      raw: d,
      rows: [],
      list: d.items.map((a) => `${fmt(a.id)} · ${fmt(a.name ?? a.role ?? "")} · enabled: ${fmt(a.enabled)}`),
    }));
  return <Panel r={r}><Button id="pv-agents" busy={r.busy} onClick={go} /></Panel>;
}

export function MemoryTry() {
  const { t } = usePreviewText();
  const [text, setText] = useState("");
  const r = useRun();
  const go = () =>
    r.run(
      () => previewApi.memorySearch(text),
      (d) => ({
        raw: d,
        rows: [["semantic_vector_search", d.semantic_vector_search]],
        list: d.items.map((m) => `${fmt(m.content)} · ${fmt(m.category)} · score ${fmt(m.score)}`),
      }),
    );
  return (
    <Panel r={r}>
      <Form id="pv-memory" label={t("pv.t.memory_label")} busy={r.busy} onSubmit={go}>
        <input id="pv-memory" value={text} maxLength={500} onChange={(e) => setText(e.target.value)} />
      </Form>
    </Panel>
  );
}

export function MissionsTry() {
  const r = useRun();
  const go = () => r.run(previewApi.missionTemplates, (d) => ({ raw: d, rows: [["schema", d.schema]], list: d.templates.map(String) }));
  return <Panel r={r}><Button id="pv-missions" busy={r.busy} onClick={go} /></Panel>;
}

export function ResearchTry() {
  const r = useRun();
  const go = () =>
    r.run(previewApi.research, (d) => ({
      raw: d,
      rows: [["enabled", d.enabled]],
      list: d.items.map((x) => `${fmt(x.question)} · ${fmt(x.status)}`),
    }));
  return <Panel r={r}><Button id="pv-research" busy={r.busy} onClick={go} /></Panel>;
}

/** Parse a list of numbers typed by the user; null when any entry is not a finite number. */
export function parseNumbers(text: string): number[] | null {
  const parts = text.split(/[\s,،;]+/u).filter(Boolean);
  const xs = parts.map(Number);
  return xs.length && xs.every(Number.isFinite) ? xs : null;
}

export function ScienceTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const [nums, setNums] = useState("2, 4, 4, 4, 5, 5, 7, 9");
  const [eq, setEq] = useState("x**2 - 5*x + 6 = 0");
  const stats = useRun();
  const solve = useRun();
  const xs = parseNumbers(nums);
  const fromExecution = (d: { id: string; status: string; approval_id?: string | null; error?: unknown; result?: { output?: Json } | null }, extra: Row[]): Shown => ({
    raw: d,
    execution: d,
    rows: [["status", d.status], ...extra, ...(d.error ? ([["error", d.error]] as Row[]) : [])],
  });
  const runStats = () => {
    if (!xs) return;
    // the reference mean is the plain arithmetic mean of the same inputs, shown beside the backend's value
    const reference = xs.reduce((a, b) => a + b, 0) / xs.length;
    return stats.run(
      () => previewApi.propose("science.statistics", { analysis: "describe", x: xs }),
      (d) => {
        const mean = pick(d.result?.output, "mean");
        const agrees = typeof mean === "number" ? Math.abs(mean - reference) <= 1e-9 * Math.max(1, Math.abs(reference)) : null;
        return fromExecution(d, [
          [t("pv.t.mean"), mean],
          [t("pv.reference"), reference],
          ...(agrees === null ? [] : ([["check", agrees ? t("pv.agrees") : t("pv.differs")]] as Row[])),
          ["verification", pick(d.result?.output, "verification") && pick(pick(d.result?.output, "verification"), "status")],
        ]);
      },
    );
  };
  const recheck = (r: ReturnType<typeof useRun>) => {
    const id = r.shown?.execution?.id;
    if (id) void r.run(() => previewApi.execution(id), (d) => fromExecution(d, [["result", pick(d.result?.output, "result")]]));
  };
  const runSolve = () =>
    solve.run(
      () => previewApi.propose("math.solve", { equations: [eq] }),
      (d) => fromExecution(d, [["solutions", pick(d.result?.output, "solutions") ?? pick(d.result?.output, "result")]]),
    );
  return (
    <>
      <Panel r={stats} onOpen={onOpen} onRecheck={() => recheck(stats)}>
        <Form id="pv-stats" label={t("pv.t.stats_label")} busy={stats.busy || !xs} onSubmit={() => void runStats()}>
          <input id="pv-stats" value={nums} maxLength={2000} onChange={(e) => setNums(e.target.value)} aria-invalid={!xs} />
        </Form>
      </Panel>
      <Panel r={solve} onOpen={onOpen} onRecheck={() => recheck(solve)}>
        <Form id="pv-solve" label={t("pv.t.solve_label")} busy={solve.busy || !eq.trim()} onSubmit={() => void runSolve()}>
          <input id="pv-solve" dir="ltr" value={eq} maxLength={500} onChange={(e) => setEq(e.target.value)} />
        </Form>
      </Panel>
    </>
  );
}

export function DiscoveryTry() {
  const { t } = usePreviewText();
  const [text, setText] = useState(() => t("pv.t.discovery_default"));
  const r = useRun();
  const go = () =>
    r.run(
      () => previewApi.discoveryInterpret(text),
      (d) => ({
        raw: d,
        rows: [
          ["is_discovery_request", d.is_discovery_request],
          ["language", d.language],
          ["draft name", pick(d.draft_spec, "name")],
          ["note", d.note],
        ],
      }),
    );
  return (
    <Panel r={r}>
      <Form id="pv-discovery" label={t("pv.t.discovery_label")} busy={r.busy || !text.trim()} onSubmit={go}>
        <input id="pv-discovery" value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} />
      </Form>
    </Panel>
  );
}

/** A one-part geometry spec: a sphere of the given radius (mm), placed at the origin. */
export const sphereSpec = (radiusMm: number): Json => ({
  title: "Integrated preview sphere",
  parts: [
    {
      id: "sphere",
      name: "Sphere",
      kind: "sphere",
      dims: { radius: { value: radiusMm, unit: "mm", origin: "assumed" } },
      placement: { translation: [0, 0, 0], unit: "mm" },
    },
  ],
});

export function CadTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const [radius, setRadius] = useState("50");
  const r = useRun();
  const rad = Number(radius);
  const valid = Number.isFinite(rad) && rad > 0 && rad <= 100000;
  const go = () => {
    // closed-form reference: V = 4/3·π·r³, in m³
    const reference = (4 / 3) * Math.PI * (rad / 1000) ** 3;
    return r.run(
      async () => {
        const created = await previewApi.geometryCreate(sphereSpec(rad));
        const gid = created.output && typeof created.output.geometry_id === "string" ? created.output.geometry_id : null;
        if (!gid || awaitingApproval(created.execution)) return { created, checked: null };
        return { created, checked: await previewApi.geometryCheck(gid) };
      },
      ({ created, checked }) => {
        const execution = checked?.execution ?? created.execution;
        const volume = pick(checked?.output, "volume_total_m3");
        const rows: Row[] = [
          ["geometry_id", pick(created.output, "geometry_id")],
          ["status", execution.status],
          [`${t("pv.t.volume")} (m³)`, volume],
          [`${t("pv.reference")} 4/3·π·r³`, reference],
          ["verdict", pick(checked?.output, "verdict")],
        ];
        if (typeof volume === "number") {
          rows.push(["check", Math.abs(volume - reference) <= 1e-9 * reference ? t("pv.agrees") : `${t("pv.differs")} (${((volume / reference - 1) * 100).toPrecision(3)} %)`]);
        }
        if (execution.error) rows.push(["error", execution.error]);
        return { raw: { create: created, check: checked }, execution, rows };
      },
    );
  };
  return (
    <Panel r={r} onOpen={onOpen}>
      <Form id="pv-cad" label={t("pv.t.radius_label")} busy={r.busy || !valid} onSubmit={() => void go()}>
        <input id="pv-cad" type="number" min="0.001" step="any" value={radius} onChange={(e) => setRadius(e.target.value)} />
      </Form>
    </Panel>
  );
}

export function Viz3dTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const r = useRun();
  const [scenes, setScenes] = useState<Json[]>([]);
  const go = () =>
    r.run(previewApi.realityScenes, (d) => {
      setScenes(d.items);
      return { raw: d, rows: [[t("pv.count"), d.items.length]] };
    });
  return (
    <Panel r={r}>
      <Button id="pv-viz3d" busy={r.busy} onClick={go} />
      {r.shown && scenes.length > 0 && (
        <ul className="vx-ms-list" data-testid="pv-scenes">
          {scenes.map((s) => (
            <li key={String(s.scene_id)}>
              {fmt(s.name)} · v{fmt(s.scene_version)}{" "}
              {onOpen && (
                <button type="button" onClick={() => onOpen("modeling", String(s.scene_id))}>
                  {t("pv.open")}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/** dy/dt = −k·y, y(0) = 1 on [0, 4], with its analytic solution as the reference the backend checks against. */
export const decaySpec = (k: number): Json => ({
  name: "Integrated preview exponential decay",
  states: [{ name: "y", initial: 1 }],
  equations: { y: "-k*y" },
  parameters: [{ name: "k", value: k }],
  t_span: [0, 4],
  output_points: 41,
  reference: [{ state: "y", expression: "exp(-k*t)" }],
});

export function SimulationTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const [k, setK] = useState("0.5");
  const r = useRun();
  const kv = Number(k);
  const valid = Number.isFinite(kv) && kv >= 0 && kv <= 10;
  const go = () => {
    const reference = Math.exp(-kv * 4);
    return r.run(
      () => previewApi.simulate(decaySpec(kv)),
      (d) => {
        const final = pick(d.simulation, "final");
        const y = final && typeof final === "object" ? (final as Json).y : undefined;
        const rows: Row[] = [
          ["status", d.execution.status],
          ["simulation_id", pick(d.simulation, "simulation_id")],
          [t("pv.t.final"), y],
          [`${t("pv.reference")} e^(−4k)`, reference],
          ["verification", pick(d.simulation, "verification_status")],
          ["verification_summary", pick(d.simulation, "verification_summary")],
        ];
        if (d.execution.error) rows.push(["error", d.execution.error]);
        return { raw: d, execution: d.execution, rows };
      },
    );
  };
  return (
    <Panel r={r} onOpen={onOpen}>
      <Form id="pv-sim" label={t("pv.t.ode_label")} busy={r.busy || !valid} onSubmit={() => void go()}>
        <input id="pv-sim" type="number" min="0" max="10" step="any" value={k} onChange={(e) => setK(e.target.value)} />
      </Form>
    </Panel>
  );
}

export function ProgrammingTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const [path, setPath] = useState(".");
  const r = useRun();
  const go = () =>
    r.run(
      () => previewApi.programmingInspect(path),
      (d) => ({
        raw: d,
        execution: d.execution,
        rows: [
          ["status", d.execution.status],
          ["record_id", pick(d.output, "record_id")],
          ["summary", pick(d.output, "text")],
          ...(d.execution.error ? ([["error", d.execution.error]] as Row[]) : []),
        ],
      }),
    );
  return (
    <Panel r={r} onOpen={onOpen}>
      <Form id="pv-prog" label={t("pv.t.path_label")} busy={r.busy || !path.trim()} onSubmit={go}>
        <input id="pv-prog" dir="ltr" value={path} maxLength={1024} onChange={(e) => setPath(e.target.value)} />
      </Form>
    </Panel>
  );
}

export function GuardianTry({ onOpen }: TryProps) {
  const r = useRun();
  const go = () =>
    r.run(previewApi.approvals, (d) => ({
      raw: d,
      rows: [],
      list: d.items.map((a) => `${a.tool} · ${a.summary} · risk ${a.risk} · ${a.status}`),
    }));
  return <Panel r={r} onOpen={onOpen}><Button id="pv-guardian" busy={r.busy} onClick={go} /></Panel>;
}

export function RuntimeTry() {
  const { t } = usePreviewText();
  const r = useRun();
  const go = () =>
    r.run(
      async () => ({ status: await previewApi.systemStatus(), tools: await previewApi.tools() }),
      ({ status, tools }) => ({
        raw: { status, tools: { execution_enabled: tools.execution_enabled, max_concurrent: tools.max_concurrent, count: tools.items.length } },
        rows: [
          [t("pv.f.profile"), status.profile],
          [t("pv.f.environment"), status.environment],
          [t("pv.f.tools_exec"), tools.execution_enabled],
          ["tools", tools.items.length],
          ["os", status.hardware?.os],
          [t("pv.f.cpu"), status.hardware?.cpu_count],
          [t("pv.f.memory_mb"), status.hardware?.mem_total_mb],
        ],
      }),
    );
  return <Panel r={r}><Button id="pv-runtime" busy={r.busy} onClick={go} label={t("pv.run")} /></Panel>;
}

export type TryComponent = (p: TryProps) => JSX.Element;
export type { PreviewKey };

export function HomeTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const list = useRun();
  const cmd = useRun();
  const runList = () =>
    list.run(
      () => previewApi.homeDevices(),
      (d) => ({
        raw: d,
        rows: [[t("pv.f.simulated"), d.simulated]],
        list: d.devices.map((x) => `${pick(x, "id")} · ${pick(x, "device_class") ?? pick(x, "class") ?? ""} · ${rawText(pick(x, "state") ?? "")}`),
      }),
    );
  // a real command through the tool service: Guardian decides (a light in the labelled simulator is low risk)
  const runCommand = () =>
    cmd.run(
      () => previewApi.homeCommand("sim.living_room.light", "turn_on"),
      (d) => ({
        raw: d,
        execution: d.execution,
        rows: [["status", d.execution.status], [t("pv.f.simulated"), d.simulated], ["verification", pick(d.execution.result?.output, "verification")]],
      }),
    );
  const recheck = () => {
    const id = cmd.shown?.execution?.id;
    if (id) void cmd.run(() => previewApi.execution(id), (d) => ({ raw: d, execution: d, rows: [["status", d.status], ["verification", pick(d.result?.output, "verification")]] }));
  };
  return (
    <>
      <p className="vx-ms-dim">{t("pv.t.home_note")}</p>
      <Panel r={list}>
        <Button id="pv-home-list" busy={list.busy} onClick={runList} />
      </Panel>
      <Panel r={cmd} onOpen={onOpen} onRecheck={recheck}>
        <Button id="pv-home-light" busy={cmd.busy} onClick={runCommand} label={t("pv.t.home_light")} />
      </Panel>
    </>
  );
}

/** A 2 m steel cantilever (E = 200 GPa, I = 8·10⁻⁶ m⁴) with a tip load P, in four beam elements. */
export const BEAM = { E: 200e9, I: 8e-6, L: 2 };
export function cantileverSpec(P: number): Json {
  const n = 4;
  return {
    name: "integrated preview cantilever",
    nodes: Array.from({ length: n + 1 }, (_, i) => ({ id: `n${i}`, x: (BEAM.L * i) / n, y: 0 })),
    materials: [{ id: "steel", elastic_modulus: BEAM.E, yield_strength: 250e6 }],
    sections: [{ id: "s", area: 5e-3, second_moment: BEAM.I, extreme_fibre: 0.1 }],
    elements: Array.from({ length: n }, (_, i) => ({ id: `e${i}`, type: "beam", start: `n${i}`, end: `n${i + 1}`, material: "steel", section: "s" })),
    supports: [{ node: "n0", ux: true, uy: true, rz: true }],
    point_loads: [{ node: `n${n}`, fy: -P }],
    distributed_loads: [],
  };
}
export const WALL_SPEC: Json = {
  name: "integrated preview plane wall",
  length: 0.5,
  nx: 11,
  material: { conductivity: 2.0 },
  boundaries: { left: { type: "temperature", temperature: 400 }, right: { type: "temperature", temperature: 300 } },
};

/** A 0.4 × 0.2 m plate (k = 15 W/m·K) generating 50 kW/m³, every edge held at 300 K: a 2D field. */
export const HEATED_SPEC: Json = {
  name: "integrated preview heated plate",
  dimension: 2,
  length: 0.4,
  height: 0.2,
  nx: 41,
  ny: 21,
  material: { conductivity: 15 },
  heat_generation: 50000,
  boundaries: {
    left: { type: "temperature", temperature: 300 },
    right: { type: "temperature", temperature: 300 },
    bottom: { type: "temperature", temperature: 300 },
    top: { type: "temperature", temperature: 300 },
  },
};

const simId = (d: { simulation: Json | null }): string | null => {
  const id = pick(d.simulation, "simulation_id");
  return typeof id === "string" ? id : null;
};

export function StructuralThermalTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const [p, setP] = useState("1000");
  const beam = useRun();
  const wall = useRun();
  const heated = useRun();
  // the stored simulations the visuals draw (set only from a completed run's own id)
  const [shown, setShown] = useState<{ beam?: string | null; wall?: string | null; heated?: string | null }>({});
  const pv = Number(p);
  const valid = Number.isFinite(pv) && pv > 0 && pv <= 1e6;
  const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const agreement = (computed: number | null, reference: number): Row[] =>
    computed === null
      ? []
      : [["check", Math.abs(computed - reference) <= 1e-6 * Math.max(1e-12, Math.abs(reference)) ? t("pv.agrees") : t("pv.differs")]];
  const rowsOf = (d: { execution: ExecutionRef; simulation: Json | null }, extra: Row[]): Shown => ({
    raw: d,
    execution: d.execution,
    rows: [
      ["status", d.execution.status],
      ["simulation_id", pick(d.simulation, "simulation_id")],
      ...extra,
      ["verification", pick(d.simulation, "verification_status")],
      ...(d.execution.error ? ([["error", d.execution.error]] as Row[]) : []),
    ],
  });
  const runBeam = () => {
    // closed form beside the solver's value: tip deflection P·L³ / (3·E·I)
    const reference = -(pv * BEAM.L ** 3) / (3 * BEAM.E * BEAM.I);
    return beam.run(
      () => previewApi.simulateDomain("structural", cantileverSpec(pv)),
      (d) => {
        // the solver reports the largest displacement magnitude; the closed form is signed (downwards)
        const computed = num(pick(pick(pick(d.simulation, "max"), "displacement"), "value"));
        setShown((v) => ({ ...v, beam: simId(d) }));
        return rowsOf(d, [
          ["max |deflection| (m)", computed ?? "—"],
          [`${t("pv.reference")} −PL³/3EI (m)`, reference],
          ...agreement(computed, Math.abs(reference)),
        ]);
      },
    );
  };
  const runWall = () =>
    wall.run(
      () => previewApi.simulateDomain("thermal", WALL_SPEC),
      (d) => {
        // a linear steady profile between 400 K and 300 K has mean (400 + 300) / 2
        const computed = num(pick(pick(d.simulation, "summary"), "mean"));
        setShown((v) => ({ ...v, wall: simId(d) }));
        return rowsOf(d, [
          ["mean T (K)", computed ?? "—"],
          [`${t("pv.reference")} (400 + 300) / 2 (K)`, 350],
          ...agreement(computed, 350),
        ]);
      },
    );
  const runHeated = () =>
    heated.run(
      () => previewApi.simulateDomain("thermal", HEATED_SPEC),
      (d) => {
        setShown((v) => ({ ...v, heated: simId(d) }));
        return rowsOf(d, [
          ["max T (K)", num(pick(pick(d.simulation, "summary"), "max")) ?? "—"],
          ["mean T (K)", num(pick(pick(d.simulation, "summary"), "mean")) ?? "—"],
        ]);
      },
    );
  return (
    <>
      <Panel r={beam} onOpen={onOpen}>
        <Form id="pv-beam" label={t("pv.t.beam_label")} busy={beam.busy || !valid} onSubmit={() => void runBeam()}>
          <input id="pv-beam" type="number" min="1" max="1000000" step="any" value={p} onChange={(e) => setP(e.target.value)} />
        </Form>
      </Panel>
      {shown.beam && <SimulationVisual simulationId={shown.beam} />}
      <Panel r={wall} onOpen={onOpen}>
        <Button id="pv-wall" busy={wall.busy} onClick={() => void runWall()} label={t("pv.t.wall")} />
      </Panel>
      {shown.wall && <SimulationVisual simulationId={shown.wall} />}
      <Panel r={heated} onOpen={onOpen}>
        <Button id="pv-heated" busy={heated.busy} onClick={() => void runHeated()} label={t("pv.t.heated")} />
      </Panel>
      {shown.heated && <SimulationVisual simulationId={shown.heated} />}
    </>
  );
}

/** A plate with a row of holes, built from requirements (no file is written: no export block). */
export const PLATE = { length: 120, width: 80, thickness: 8, hole_count: 4, hole_diameter: 10, pitch: 25 };
/** The same plate's volume with each hole as the 32-gon the mesh uses, and with true circles (mm³). */
export function plateReference(p = PLATE, segments = 32): { polygon: number; circle: number } {
  const r = p.hole_diameter / 2;
  const gon = (segments / 2) * r * r * Math.sin((2 * Math.PI) / segments);
  const block = p.length * p.width * p.thickness;
  return { polygon: block - p.hole_count * gon * p.thickness, circle: block - p.hole_count * Math.PI * r * r * p.thickness };
}

export function PlateTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const r = useRun();
  const go = () => {
    const ref = plateReference();
    return r.run(
      () => previewApi.cadPlate(PLATE),
      (d) => {
        const display = pick(pick(pick(pick(d.output?.data, "report"), "properties"), "display"), "volume");
        return {
          raw: d,
          execution: d.execution,
          rows: [
            ["status", d.execution.status],
            ["verdict", d.output?.verdict],
            [`${t("pv.t.volume")} (mm³)`, display],
            [`${t("pv.reference")} 32-gon`, ref.polygon],
            [`${t("pv.reference")} π r²`, ref.circle],
          ],
          list: d.output?.text ? [d.output.text] : undefined,
        };
      },
    );
  };
  return (
    <Panel r={r} onOpen={onOpen}>
      <p className="vx-ms-dim">{t("pv.t.plate_note")}</p>
      <Button id="pv-plate" busy={r.busy} onClick={() => void go()} label={t("pv.t.plate")} />
    </Panel>
  );
}

/** 60 rows with y = 2x + noise and an unrelated z: the planted relation must survive, z must not. */
export function plantedCsv(n = 60): string {
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const gauss = () => Math.sqrt(-2 * Math.log(rnd() || 1e-12)) * Math.cos(2 * Math.PI * rnd());
  const rows = ["x,y,z"];
  for (let i = 0; i < n; i++) {
    const x = rnd() * 10;
    rows.push(`${x.toFixed(3)},${(2 * x + gauss()).toFixed(3)},${gauss().toFixed(3)}`);
  }
  return rows.join("\n");
}

export function DatasetTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const r = useRun();
  const go = () =>
    r.run(
      () => previewApi.analyzeDataset(plantedCsv()),
      (d) => ({
        raw: d,
        execution: d.execution,
        rows: [["status", d.execution.status], ["status_counts", pick(d.output, "status_counts")], ["hypothesis_label", pick(d.output, "hypothesis_label")]],
        list: String(pick(d.output, "text") ?? "").split("\n").filter(Boolean).slice(0, 6),
      }),
    );
  return (
    <Panel r={r} onOpen={onOpen}>
      <p className="vx-ms-dim">{t("pv.t.dataset_note")}</p>
      <Button id="pv-dataset" busy={r.busy} onClick={() => void go()} label={t("pv.t.dataset")} />
    </Panel>
  );
}

// ---- Directive #4: engineering forge ------------------------------------------------------------------------

/** Generic textbook assemblies built by the CAD engine, shown in 3D with movable joints. */
export function ForgeCadTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const r = useRun();
  const [job, setJob] = useState<{ id: string; artifacts: string[] } | null>(null);
  const go = (template: string) =>
    r.run(
      () => previewApi.forgeAssembly(template),
      (d) => {
        const data = (d.output?.data ?? {}) as Json;
        const id = typeof data.job === "string" ? data.job : "";
        const artifacts = ((d.output?.artifacts ?? []) as Json[]).map((a) => String(a.name));
        setJob(id ? { id, artifacts } : null);
        return {
          raw: d,
          execution: d.execution,
          rows: [
            ["status", d.execution.status],
            ["verdict", d.output?.verdict],
            [`${t("pv.t.mass")} (kg)`, pick(pick(data, "mass_properties"), "mass_kg")],
            [t("pv.t.files"), artifacts.filter((a) => a !== "result.json").join(", ")],
          ],
          list: d.output?.text ? [d.output.text] : undefined,
        };
      },
    );
  return (
    <Panel r={r} onOpen={onOpen}>
      <p className="vx-ms-dim">{t("pv.t.forge_note")}</p>
      <div className="vx-pv-actions">
        <Button id="pv-forge-linkage" busy={r.busy} onClick={() => void go("two_bar_linkage")} label={t("pv.t.forge_linkage")} />
        <Button id="pv-forge-arm" busy={r.busy} onClick={() => void go("robot_arm")} label={t("pv.t.forge_arm")} />
      </div>
      {job && (
        <Suspense fallback={<p className="vx-ms-dim">{t("pv.running")}</p>}>
          <AssemblyView key={job.id} job={job.id} artifacts={job.artifacts} />
        </Suspense>
      )}
    </Panel>
  );
}

/** 3D FEA on textbook benchmarks: each result is checked against its closed form. */
export function ForgeFeaTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const r = useRun();
  const [job, setJob] = useState<string | null>(null);
  const go = (template: string, analysis: "static" | "modal") =>
    r.run(
      () => previewApi.forgeFea(template, analysis),
      (d) => {
        const data = (d.output?.data ?? {}) as Json;
        const id = typeof data.job === "string" ? data.job : "";
        setJob(id || null);
        const ref = (data.reference ?? null) as Json | null;
        return {
          raw: d,
          execution: d.execution,
          rows: [
            ["status", d.execution.status],
            ["verdict", d.output?.verdict],
            [t("pv.t.fea_reference"), ref ? `${Number(ref.difference_pct).toFixed(2)} % (≤ ${String(ref.tolerance_pct)} %)` : "—"],
            [t("pv.t.fea_nodes"), pick(pick(data, "mesh"), "nodes")],
          ],
          list: d.output?.text ? [d.output.text] : undefined,
        };
      },
    );
  return (
    <Panel r={r} onOpen={onOpen}>
      <p className="vx-ms-dim">{t("pv.t.fea_note")}</p>
      <div className="vx-pv-actions">
        <Button id="pv-fea-cantilever" busy={r.busy} onClick={() => void go("cantilever", "static")} label={t("pv.t.fea_cantilever")} />
        <Button id="pv-fea-plate" busy={r.busy} onClick={() => void go("plate_with_hole", "static")} label={t("pv.t.fea_plate")} />
        <Button id="pv-fea-modal" busy={r.busy} onClick={() => void go("cantilever", "modal")} label={t("pv.t.fea_modal")} />
        <Button id="pv-fea-le1" busy={r.busy} onClick={() => void go("nafems_le1", "static")} label={t("pv.t.fea_le1")} />
      </div>
      {job && (
        <Suspense fallback={<p className="vx-ms-dim">{t("pv.running")}</p>}>
          <FeaView key={job} job={job} />
        </Suspense>
      )}
    </Panel>
  );
}

/** Structural optimization on generic benchmarks: each optimum is checked against a published or closed form. */
export function ForgeOptTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const r = useRun();
  const [job, setJob] = useState<string | null>(null);
  const go = (body: Json) =>
    r.run(
      () => previewApi.forgeOptimize(body),
      (d) => {
        const data = (d.output?.data ?? {}) as Json;
        const id = typeof data.job === "string" ? data.job : "";
        setJob(id || null);
        const ref = (data.reference ?? null) as Json | null;
        return {
          raw: d,
          execution: d.execution,
          rows: [
            ["status", d.execution.status],
            ["verdict", d.output?.verdict],
            [String(pick(pick(data, "objective"), "name") ?? t("pv.t.opt_objective")), pick(pick(data, "objective"), "value")],
            [t("pv.t.opt_reference"), ref ? `${Number(ref.difference_pct).toFixed(2)} % (≤ ${String(ref.tolerance_pct)} %)` : "—"],
          ],
          list: d.output?.text ? [d.output.text] : undefined,
        };
      },
    );
  return (
    <Panel r={r} onOpen={onOpen}>
      <p className="vx-ms-dim">{t("pv.t.opt_note")}</p>
      <div className="vx-pv-actions">
        <Button id="pv-opt-three-bar" busy={r.busy} onClick={() => void go({ kind: "truss", truss: { benchmark: "three_bar" } })} label={t("pv.t.opt_three_bar")} />
        <Button id="pv-opt-ten-bar" busy={r.busy} onClick={() => void go({ kind: "truss", truss: { benchmark: "ten_bar" } })} label={t("pv.t.opt_ten_bar")} />
        <Button id="pv-opt-mbb" busy={r.busy} onClick={() => void go({ kind: "topology", topology: { problem: "mbb" } })} label={t("pv.t.opt_mbb")} />
        <Button id="pv-opt-tie" busy={r.busy} onClick={() => void go({ kind: "topology", topology: { problem: "tie_bar", nelx: 60, nely: 30, volume_fraction: 0.3 } })} label={t("pv.t.opt_tie")} />
        <Button id="pv-opt-sizing" busy={r.busy} onClick={() => void go({ kind: "fea_sizing" })} label={t("pv.t.opt_sizing")} />
      </div>
      {job && (
        <Suspense fallback={<p className="vx-ms-dim">{t("pv.running")}</p>}>
          <OptView key={job} job={job} />
        </Suspense>
      )}
    </Panel>
  );
}

/** Multibody motion (MuJoCo): benchmarks with independent references, the robot arm, and the live twin. */
export function MultibodyTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const r = useRun();
  const [job, setJob] = useState<string | null>(null);
  const [twin, setTwin] = useState(false);
  const go = (body: Json) =>
    r.run(
      () => previewApi.forgeMultibody(body),
      (d) => {
        const data = (d.output?.data ?? {}) as Json;
        const id = typeof data.job === "string" ? data.job : "";
        setJob(id || null);
        const ref = (data.reference ?? null) as Json | null;
        return {
          raw: d,
          execution: d.execution,
          rows: [
            ["status", d.execution.status],
            ["verdict", d.output?.verdict],
            [t("pv.t.opt_reference"), ref ? `${String(ref.quantity)}: ${fmt(ref.computed)} vs ${fmt(ref.expected)}` : "—"],
          ],
          list: d.output?.text ? [d.output.text] : undefined,
        };
      },
    );
  const arm = { template: "robot_arm" };
  return (
    <Panel r={r} onOpen={onOpen}>
      <p className="vx-ms-dim">{t("pv.t.mb_note")}</p>
      <div className="vx-pv-actions">
        <Button id="pv-mb-pendulum" busy={r.busy} onClick={() => void go({ kind: "benchmark", benchmark: { name: "pendulum" } })} label={t("pv.t.mb_pendulum")} />
        <Button id="pv-mb-double" busy={r.busy} onClick={() => void go({ kind: "benchmark", benchmark: { name: "double_pendulum" } })} label={t("pv.t.mb_double")} />
        <Button id="pv-mb-slider" busy={r.busy} onClick={() => void go({ kind: "benchmark", benchmark: { name: "slider_crank" } })} label={t("pv.t.mb_slider")} />
        <Button id="pv-mb-arm-statics" busy={r.busy} onClick={() => void go({ kind: "benchmark", benchmark: { name: "arm_statics" } })} label={t("pv.t.mb_arm_statics")} />
        <Button
          id="pv-mb-arm-sim"
          busy={r.busy}
          onClick={() =>
            void go({
              kind: "assembly",
              analysis: "simulate",
              assembly: arm,
              simulation: {
                duration_s: 4,
                controls: [
                  { t: 0, values: { servo_turret: 0, servo_upper_arm: 30, servo_forearm: 60 } },
                  { t: 1.5, values: { servo_turret: 60, servo_upper_arm: 70, servo_forearm: 20 } },
                  { t: 3, values: { servo_turret: -30, servo_upper_arm: 10, servo_forearm: 90 } },
                ],
              },
            })
          }
          label={t("pv.t.mb_arm_sim")}
        />
      </div>
      {job && (
        <Suspense fallback={<p className="vx-ms-dim">{t("pv.running")}</p>}>
          <MultibodyView key={job} job={job} />
        </Suspense>
      )}
      <div className="vx-pv-actions">
        <button type="button" className="vx-btn" id="pv-mb-twin" data-testid="pv-mb-twin" aria-expanded={twin} onClick={() => setTwin((x) => !x)}>
          {twin ? t("pv.t.mb_twin_hide") : t("pv.t.mb_twin")}
        </button>
      </div>
      {twin && (
        <Suspense fallback={<p className="vx-ms-dim">{t("pv.running")}</p>}>
          <TwinPanel />
        </Suspense>
      )}
    </Panel>
  );
}

type Pt = [number, number];

/** Sagittal stick figure (x forward, z up) with the whole-body centre of mass, or a reach cloud. */
export function BodyFigure({ joints, com, reach, label }: { joints?: Record<string, Pt>; com?: Pt; reach?: Pt[]; label: string }) {
  const pts: Pt[] = [...Object.values(joints ?? {}), ...(reach ?? []), ...(reach ? [[0, 0] as Pt] : []), ...(com ? [com] : [])];
  if (!pts.length) return null;
  const xs = pts.map((p) => p[0]), zs = pts.map((p) => p[1]);
  const pad = 0.08;
  let x0 = Math.min(...xs) - pad, x1 = Math.max(...xs) + pad, z0 = Math.min(...zs) - pad, z1 = Math.max(...zs) + pad;
  // same scale on both axes, with the narrow axis widened (centred) so a standing figure is not a thin line
  const wide = Math.max(x1 - x0, 0.6 * (z1 - z0)), tall = Math.max(z1 - z0, 0.5 * (x1 - x0));
  const cx = (x0 + x1) / 2, cz = (z0 + z1) / 2;
  [x0, x1, z0, z1] = [cx - wide / 2, cx + wide / 2, cz - tall / 2, cz + tall / 2];
  const W = 220, H = Math.round((W * tall) / wide);
  const sx = (x: number) => ((x - x0) / (x1 - x0)) * W, sz = (z: number) => H - ((z - z0) / (z1 - z0)) * H;
  const j = joints ?? {};
  const bones: [string, string][] = [["heel", "toe"], ["ankle", "knee"], ["knee", "hip"], ["hip", "shoulder"], ["shoulder", "vertex"], ["shoulder", "elbow"], ["elbow", "wrist"], ["wrist", "fingertip"], ["heel", "ankle"]];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="vx-body-figure" data-testid="body-figure" role="img" aria-label={label} style={{ maxHeight: 250 }}>
      {reach?.map((p, i) => <circle key={`r${i}`} cx={sx(p[0])} cy={sz(p[1])} r={1.6} className="vx-body-reach" />)}
      {reach && <circle cx={sx(0)} cy={sz(0)} r={4} className="vx-body-com" data-testid="body-shoulder" />}
      {bones.map(([a, b]) => j[a] && j[b] && <line key={`${a}-${b}`} x1={sx(j[a]![0])} y1={sz(j[a]![1])} x2={sx(j[b]![0])} y2={sz(j[b]![1])} className="vx-body-bone" />)}
      {joints && <line x1={0} x2={W} y1={sz(0)} y2={sz(0)} className="vx-body-floor" />}
      {com && (
        <g data-testid="body-com">
          <circle cx={sx(com[0])} cy={sz(com[1])} r={5} className="vx-body-com" />
          <line x1={sx(com[0])} x2={sx(com[0])} y1={sz(com[1])} y2={sz(0)} className="vx-body-plumb" />
        </g>
      )}
    </svg>
  );
}

/** Generic adult body model: posture centre of mass, reach, shoulder moment, ranges of motion. */
export function BodyTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const r = useRun();
  const [height, setHeight] = useState("1.75");
  const [mass, setMass] = useState("70");
  const [fig, setFig] = useState<{ joints?: Record<string, Pt>; com?: Pt; reach?: Pt[] } | null>(null);
  const size = () => ({ height_m: Number(height) || 1.75, mass_kg: Number(mass) || 70 });
  const go = (body: Json) =>
    r.run(
      () => previewApi.forgeBody({ ...size(), ...body }),
      (d) => {
        const data = (d.output?.data ?? {}) as Json;
        const ranges = (data.ranges ?? null) as Json[] | null;
        setFig(
          data.joints || data.points
            ? { joints: data.joints as Record<string, Pt> | undefined, com: data.com_m as Pt | undefined, reach: data.points as Pt[] | undefined }
            : null,
        );
        const warnings = (data.warnings ?? []) as string[];
        return {
          raw: d,
          execution: d.execution,
          rows: [
            ["status", d.execution.status],
            ["result", d.output?.text],
            ...(data.com_height_fraction !== undefined ? ([["CoM / H", data.com_height_fraction]] as [string, unknown][]) : []),
            ...(data.shoulder_moment_nm !== undefined ? ([["M (N·m)", data.shoulder_moment_nm]] as [string, unknown][]) : []),
            [t("pv.t.source"), ((data.sources ?? []) as string[]).map((x) => x.split(",")[0]).join("; ")],
          ],
          list: ranges ? ranges.map((x) => `${String(x.joint)} ${String(x.motion).replace(/_/g, " ")}: ${fmt(x.typical_max_deg)}°`) : warnings.length ? warnings : undefined,
        };
      },
    );
  return (
    <Panel r={r} onOpen={onOpen}>
      <p className="vx-ms-dim">{t("pv.t.body_note")}</p>
      <div className="vx-pv-actions">
        <label>
          {t("pv.t.body_height")} <input id="pv-body-h" value={height} onChange={(e) => setHeight(e.target.value)} inputMode="decimal" size={5} />
        </label>
        <label>
          {t("pv.t.body_mass")} <input id="pv-body-m" value={mass} onChange={(e) => setMass(e.target.value)} inputMode="decimal" size={5} />
        </label>
      </div>
      <div className="vx-pv-actions">
        <Button id="pv-body-stand" busy={r.busy} onClick={() => void go({ action: "pose" })} label={t("pv.t.body_stand")} />
        <Button id="pv-body-squat" busy={r.busy} onClick={() => void go({ action: "pose", angles: { knee_flexion: 90, ankle_dorsiflexion: 20, trunk_lean: 45, shoulder_flexion: 90 } })} label={t("pv.t.body_squat")} />
        <Button id="pv-body-reach" busy={r.busy} onClick={() => void go({ action: "reach" })} label={t("pv.t.body_reach")} />
        <Button id="pv-body-load" busy={r.busy} onClick={() => void go({ action: "shoulder_load", payload_kg: 5, shoulder_flexion_deg: 90 })} label={t("pv.t.body_load")} />
        <Button id="pv-body-rom" busy={r.busy} onClick={() => void go({ action: "rom" })} label={t("pv.t.body_rom")} />
      </div>
      {fig && <BodyFigure {...fig} label={t("pv.t.body_figure")} />}
    </Panel>
  );
}

/** Materials database: a cited lookup, or an Ashby ranking after screening. */
export function MaterialsTry({ onOpen }: TryProps) {
  const { t } = usePreviewText();
  const r = useRun();
  const [name, setName] = useState("Ti-6Al-4V");
  const [index, setIndex] = useState("stiff_light_beam");
  const lookup = () =>
    r.run(
      () => previewApi.forgeMaterials({ action: "get", material: name }),
      (d) => {
        const m = (pick(d.output?.data, "material") ?? {}) as Json;
        return {
          raw: d,
          execution: d.execution,
          rows: [
            ["status", d.execution.status],
            [t("pv.t.material"), m.name],
            ["ρ (kg/m³)", m.density_kg_m3],
            ["E (GPa)", m.youngs_modulus_gpa],
            ["σy (MPa)", m.yield_strength_mpa],
            ["σu (MPa)", m.ultimate_strength_mpa],
            ["k (W/m·K)", m.thermal_conductivity_w_mk],
            [t("pv.t.source"), m.source_text],
          ],
        };
      },
    );
  const rank = () =>
    r.run(
      () => previewApi.forgeMaterials({ action: "select", index, limit: 8 }),
      (d) => {
        const ranked = (pick(d.output?.data, "ranked") ?? []) as Json[];
        return {
          raw: d,
          execution: d.execution,
          rows: [["status", d.execution.status], [t("pv.t.index"), pick(d.output?.data, "formula") ?? index]],
          list: ranked.map((x, i) => `${i + 1}. ${String(x.name ?? x.id)} — ${fmt(x.index)}`),
        };
      },
    );
  return (
    <Panel r={r} onOpen={onOpen}>
      <Form id="pv-material" label={t("pv.t.material_lookup")} busy={r.busy} onSubmit={() => void lookup()}>
        <input id="pv-material" value={name} onChange={(e) => setName(e.target.value)} maxLength={64} />
      </Form>
      <Form id="pv-ashby" label={t("pv.t.ashby")} busy={r.busy} onSubmit={() => void rank()}>
        <select id="pv-ashby" value={index} onChange={(e) => setIndex(e.target.value)}>
          {["stiff_light_tie", "stiff_light_beam", "stiff_light_panel", "strong_light_tie", "strong_light_beam", "strong_cheap_beam", "spring", "heat_spreader"].map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
      </Form>
    </Panel>
  );
}
