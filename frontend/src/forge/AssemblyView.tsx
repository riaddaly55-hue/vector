import { useEffect, useRef, useState } from "react";
import { api, getToken } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { InlineMesh, InstanceInfo, JointInfo } from "./assemblyMath";

type Raw = Record<string, unknown>;
const obj = (v: unknown): Raw => (v && typeof v === "object" && !Array.isArray(v) ? (v as Raw) : {});
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const fmt = (n: number | null, p = 4) => (n === null ? "—" : String(Number(n.toPrecision(p))));

export interface ForgeView {
  job: string;
  name: string;
  verified: boolean;
  massKg: number | null;
  parts: { name: string; material: string | null; massKg: number | null; mesh: InlineMesh | null; color: string | null }[];
  instances: InstanceInfo[];
  joints: JointInfo[];
  failedChecks: string[];
  checks: number;
  sweeps: { joint: string; samples: number; clear: number }[];
  artifacts: string[];
  engines: string;
}

/** The viewer's model from a cad.part or cad.assembly result (result.json in the artifact store). */
export function viewFromResult(job: string, res: Raw, artifacts: string[] = []): ForgeView {
  const partsRaw = obj(res.parts);
  const single = res.parts === undefined; // a cad.part result (its mesh may be null if too large)
  const parts = single
    ? [{ name: String(res.name ?? "part"), material: (res.material as string) ?? null, massKg: num(obj(res.mass_properties).mass_kg), mesh: (res.mesh as InlineMesh) ?? null, color: (res.color as string) ?? null }]
    : Object.entries(partsRaw).map(([name, p]) => {
        const r = obj(p);
        return { name, material: (r.material as string) ?? null, massKg: num(obj(r.mass_properties).mass_kg), mesh: (r.mesh as InlineMesh) ?? null, color: (r.color as string) ?? null };
      });
  const instances: InstanceInfo[] = single
    ? [{ name: parts[0]!.name, parent: null }]
    : (Array.isArray(res.instances) ? res.instances : []).map((i) => ({ name: String(obj(i).name), parent: (obj(i).parent as string) ?? null }));
  const checks = (Array.isArray(res.checks) ? res.checks : []).map(obj);
  const sweeps = (Array.isArray(res.joint_ranges) ? res.joint_ranges : []).map((r) => {
    const s = Array.isArray(obj(r).samples) ? (obj(r).samples as Raw[]) : [];
    return { joint: String(obj(r).joint), samples: s.length, clear: s.filter((x) => x.clear === true).length };
  });
  const engines = Object.entries(obj(res.engines)).map(([k, v]) => `${k} ${String(v)}`).join(", ");
  return {
    job,
    name: String(res.name ?? ""),
    verified: res.verified === true,
    massKg: num(obj(res.mass_properties).mass_kg),
    parts,
    instances,
    joints: (Array.isArray(res.joints) ? res.joints : []) as JointInfo[],
    failedChecks: checks.filter((c) => c.status !== "passed").map((c) => String(c.name)),
    checks: checks.length,
    sweeps,
    artifacts,
    engines,
  };
}

export const JOB = /^fj_[0-9a-f]{16}$/;

export async function load(job: string, name: string): Promise<Blob> {
  const token = getToken();
  const res = await fetch(`/api/v1/forge/artifacts/${job}/${encodeURIComponent(name)}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.blob();
}

export async function download(job: string, name: string): Promise<void> {
  const url = URL.createObjectURL(await load(job, name));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** The job behind a forge tool execution (its output names it). */
export async function jobOfExecution(executionId: string): Promise<{ job: string; artifacts: string[] }> {
  const view = await api.get<Raw>(`/tools/executions/${encodeURIComponent(executionId)}`);
  const out = obj(obj(view.result).output);
  const job = String(obj(out.data).job ?? "");
  if (!JOB.test(job)) throw new Error("no_job");
  const artifacts = (Array.isArray(out.artifacts) ? out.artifacts : []).map((a) => String(obj(a).name));
  return { job, artifacts };
}

/** An interactive 3D view of a forge CAD result: rotate, zoom, and move each joint within its limits. */
export function AssemblyView({ job, executionId, artifacts, apart = 0 }: { job?: string; executionId?: string; artifacts?: string[]; apart?: number }) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const start = useRef(apart); // opened already taken apart (0 assembled … 1 apart)
  const viewer = useRef<{ setJoints(v: Record<string, number>): void; explode(amount: number): void; dispose(): void } | null>(null);
  const [view, setView] = useState<ForgeView | null>(null);
  const [values, setValues] = useState<Record<string, number>>({});
  const valuesRef = useRef(values);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    (async () => {
      const ref = job ? { job, artifacts: artifacts ?? [] } : executionId ? await jobOfExecution(executionId) : null;
      if (!ref || !JOB.test(ref.job)) throw new Error("no_job");
      const res = await api.get<Raw>(`/forge/artifacts/${ref.job}/result.json`);
      return viewFromResult(ref.job, res, ref.artifacts);
    })().then(
      (v) => {
        if (!live) return;
        setView(v);
        setValues(Object.fromEntries(v.joints.filter((j) => j.type !== "fixed").map((j) => [j.child, j.value])));
      },
      (e: Error) => live && setProblem(e.message),
    );
    return () => {
      live = false;
    };
  }, [job, executionId, artifacts]);

  useEffect(() => {
    if (!view || !host.current) return;
    let live = true;
    import("./assemblyViewer")
      .then(({ AssemblyViewer }) => {
        if (live && host.current) {
          viewer.current = new AssemblyViewer(host.current, view.parts, view.instances, view.joints);
          viewer.current.setJoints(valuesRef.current); // slider moves made while loading
          if (start.current) viewer.current.explode(start.current);
        }
      })
      .catch(() => live && setProblem("webgl"));
    return () => {
      live = false;
      viewer.current?.dispose();
      viewer.current = null;
    };
  }, [view]);

  useEffect(() => {
    valuesRef.current = values;
    viewer.current?.setJoints(values);
  }, [values]);

  if (problem) return <p className="vx-chat-meta" data-testid="forge-view-problem">{t("forge.unavailable")} ({problem})</p>;
  if (!view) return <p className="vx-chat-meta">{t("forge.loading")}</p>;
  const moving = view.joints.filter((j) => j.type !== "fixed");
  const step = view.artifacts.find((a) => /\.(step|stp)$/i.test(a));
  return (
    <figure className="vx-part vx-forge" data-testid="forge-view" data-job={view.job} data-verified={view.verified ? "true" : "false"}>
      <div className="vx-part-canvas" ref={host} aria-label={t("forge.canvas")} role="img" />
      {moving.length > 0 && (
        <fieldset className="vx-forge-joints">
          <legend>{t("forge.joints")}</legend>
          {moving.map((j) => (
            <label key={j.child} className="vx-forge-joint">
              <span>
                {j.child} ({j.type === "revolute" ? "°" : "mm"}) {fmt(values[j.child] ?? j.value, 4)}
              </span>
              <input
                type="range"
                data-testid={`forge-joint-${j.child}`}
                min={j.lower}
                max={j.upper}
                step={j.type === "revolute" ? 0.5 : Math.max((j.upper - j.lower) / 400, 0.01)}
                value={values[j.child] ?? j.value}
                onChange={(e) => setValues((v) => ({ ...v, [j.child]: Number(e.target.value) }))}
              />
            </label>
          ))}
        </fieldset>
      )}
      {view.parts.some((p) => !p.mesh) && (
        <p className="vx-chat-meta" data-testid="forge-no-mesh">
          {t("forge.no_mesh")}: {view.parts.filter((p) => !p.mesh).map((p) => p.name).join(", ")}
        </p>
      )}
      <figcaption className="vx-chat-meta">
        <strong data-testid="forge-verdict">{view.verified ? t("forge.verified") : t("forge.not_verified")}</strong>
        {` · ${view.name} · ${t("forge.mass")} ${fmt(view.massKg)} kg · ${view.parts.length} ${t("forge.parts")} · ${view.checks} ${t("forge.checks")}`}
        {view.failedChecks.length > 0 && ` · ${t("forge.failed")}: ${view.failedChecks.join(", ")}`}
        {view.sweeps.map((s) => ` · ${s.joint}: ${s.clear}/${s.samples} ${t("forge.clear")}`).join("")}
        {view.engines && ` · ${view.engines}`}
        {" · "}
        {t("forge.note")}
      </figcaption>
      <table className="vx-forge-parts">
        <thead>
          <tr>
            <th>{t("forge.part")}</th>
            <th>{t("forge.material")}</th>
            <th>{t("forge.mass")} (kg)</th>
          </tr>
        </thead>
        <tbody>
          {view.parts.map((p) => (
            <tr key={p.name}>
              <td>{p.name}</td>
              <td>{p.material ?? "—"}</td>
              <td>{fmt(p.massKg)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {step && (
        <button type="button" className="vx-btn" data-testid="forge-download-step" onClick={() => void download(view.job, step).catch((e: Error) => setProblem(e.message))}>
          {t("forge.download")} {step}
        </button>
      )}
    </figure>
  );
}

export default AssemblyView;
