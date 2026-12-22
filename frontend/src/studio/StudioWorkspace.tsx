/**
 * Engineering studio (Directive #5 item A): a design built by the real CAD engine (CadQuery /
 * OpenCascade through the sandboxed forge worker), shown in the PBR studio renderer.
 *
 * Feature tree and timeline, parameters panel (type a value, the engine rebuilds), assembly tree
 * with show / hide / opacity, joint sliders with the design's own limits, measure, section,
 * exploded view, undo / redo and named versions. Every rebuild is one `forge.design` tool
 * execution decided by Guardian: the same tool the chat planner calls, on the same model, so
 * chat and direct edits meet on one job id.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { api, getToken } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { clampAngles, linkMatrices, type CoupledLimit, type JointDef } from "../render3d/kinematics";
import { StudioRenderer, type Look, type RenderOptions } from "../render3d/StudioRenderer";
import { History, loadVersions, saveVersion, type StudioState, type Version } from "./history";
import "../missions/missions.css";
import "./studio.css";

export interface StudioWorkspaceProps {
  onClose: () => void;
  /** open an existing forge.design job (from the chat) instead of building the default */
  job?: string | null;
  design?: string;
}

interface Param { name: string; value: number; default: number; min: number; max: number; unit: string; label: string }
interface Feature { name: string; kind: string; dims: Record<string, number> }
interface BomRow { item: string; qty: number; kind?: string; material?: string; unit_mass_g?: number; [k: string]: unknown }
interface Check { name: string; status: string; value?: unknown; detail?: string }
export interface DesignResult {
  design: string;
  name: string;
  parameters: Param[];
  features: Feature[];
  links: string[];
  tree: Record<string, string[]>;
  joints: JointDef[];
  coupled_limits: CoupledLimit[];
  counts: Record<string, number>;
  checks: Check[];
  verified: boolean;
  bom: BomRow[];
  mass_g: number;
  centre_of_mass_mm?: number[];
  notes: string[];
  timing_s?: Record<string, number>;
  files: Record<string, string>;
}
interface ToolAnswer { execution: { id: string; status: string; error?: { message?: string } | null }; output: { verdict: string; text: string; data: Record<string, unknown> } | null }
interface TimelineEntry { at: string; label: string; seconds: number | null; job: string | null; ok: boolean }

const JOB_RE = /^fj_[0-9a-f]{16}$/;

async function artifact(job: string, name: string): Promise<ArrayBuffer> {
  const token = getToken();
  const res = await fetch(`/api/v1/forge/artifacts/${job}/${encodeURIComponent(name)}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.arrayBuffer();
}

/** The full design sidecar (tree, joints, features, BOM) of a forge.design job, with its file names. */
async function loadDesign(job: string): Promise<DesignResult> {
  const head = await api.get<{ files: Record<string, string> }>(`/forge/artifacts/${job}/result.json`);
  const name = head.files?.json;
  if (!name) throw new Error("the job has no design sidecar");
  const side = JSON.parse(new TextDecoder().decode(await artifact(job, name))) as DesignResult;
  return { ...side, files: head.files };
}

function saveBlob(buf: ArrayBuffer, name: string): void {
  const url = URL.createObjectURL(new Blob([buf]));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Map the tree (link → part names, glTF-sanitized) to renderer node names. */
export function nodeLinks(nodes: { name: string; extras: Record<string, unknown> }[], tree: Record<string, string[]>): Map<string, string> {
  const sanitize = (s: string) => s.replace(/\s/g, "_").replace(/[[\]./:\\]/g, "");
  const byName = new Map<string, string>();
  for (const [link, parts] of Object.entries(tree)) for (const p of parts) byName.set(sanitize(p), link);
  const out = new Map<string, string>();
  for (const n of nodes) {
    const link = typeof n.extras.link === "string" ? n.extras.link : byName.get(n.name);
    if (link) out.set(n.name, link);
  }
  return out;
}

export default function StudioWorkspace({ onClose, job: initialJob = null, design = "arm6" }: StudioWorkspaceProps) {
  const { t, lang } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const r = useRef<StudioRenderer | null>(null);
  const history = useRef<History | null>(null);
  const [result, setResult] = useState<DesignResult | null>(null);
  const [job, setJob] = useState<string | null>(null);
  const [params, setParams] = useState<Record<string, number>>({});
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [angles, setAngles] = useState<Record<string, number>>({});
  const [status, setStatus] = useState<{ kind: "idle" | "busy" | "error" | "awaiting"; text: string }>({ kind: "idle", text: "" });
  const [timeline, setTimeline] = useState<TimelineEntry[]>([]);
  const [versions, setVersions] = useState<Version[]>(() => loadVersions(design));
  const [versionName, setVersionName] = useState("");
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [opacity, setOpacityState] = useState<Record<string, number>>({});
  const [openLinks, setOpenLinks] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<string | null>(null);
  const [measure, setMeasure] = useState(false);
  const [points, setPoints] = useState<THREE.Vector3[]>([]);
  const [section, setSection] = useState<"x" | "y" | "z" | null>(null);
  const [offset, setOffset] = useState(0);
  const [explode, setExplode] = useState(0);
  const [opts, setOpts] = useState<RenderOptions>({ ao: true, bloom: true, dof: false, shadows: true, edges: false, look: "studio", exposure: 1 });
  const [fps, setFps] = useState(0);
  const [, force] = useState(0);
  const nodesOf = useRef<Map<string, string>>(new Map());
  const measureRef = useRef(measure);
  measureRef.current = measure;

  // a spare CAD worker starts now, so the first parameter edit skips the worker start-up
  useEffect(() => {
    void api.post("/forge/warm", {}).catch(() => undefined);
  }, []);

  // ---- renderer lifecycle
  useEffect(() => {
    if (!host.current) return;
    const rr = new StudioRenderer(host.current, opts);
    r.current = rr;
    rr.onFrame = (f) => setFps(f);
    rr.onSelect = (name) => setSelected(name);
    const el = rr.renderer.domElement;
    const onClick = (ev: MouseEvent) => {
      if (!measureRef.current) return;
      const hit = rr.pick(ev.clientX, ev.clientY);
      if (hit) setPoints((p) => (p.length >= 2 ? [hit.modelPoint] : [...p, hit.modelPoint]));
    };
    el.addEventListener("click", onClick);
    return () => {
      el.removeEventListener("click", onClick);
      rr.dispose();
      r.current = null;
    };
    // the renderer is created once; options are applied below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => r.current?.setOptions(opts), [opts]);
  useEffect(() => r.current?.setExplode(explode), [explode]);
  useEffect(() => r.current?.setSection(section, offset), [section, offset]);

  const pose = useCallback((res: DesignResult, a: Record<string, number>) => {
    const rr = r.current;
    if (!rr) return;
    const mats = linkMatrices(res.links, res.joints, a);
    const list: [string, THREE.Matrix4][] = [];
    for (const [node, link] of nodesOf.current) if (mats[link]) list.push([node, mats[link]!]);
    rr.setNodeMatrices(list);
  }, []);

  // ---- loading a built design
  const show = useCallback(async (j: string, res: DesignResult, a: Record<string, number>) => {
    const rr = r.current;
    if (!rr) return;
    const glb = await artifact(j, res.files.glb ?? `${res.design}.glb`);
    await rr.load(glb);
    nodesOf.current = nodeLinks(rr.nodeList(), res.tree);
    for (const n of hidden) rr.setVisible(n, false);
    pose(res, a);
    rr.setExplode(explode);
    rr.setSection(section, offset);
  }, [hidden, pose, explode, section, offset]);

  const adopt = useCallback((j: string, res: DesignResult, a?: Record<string, number>) => {
    const p = Object.fromEntries(res.parameters.map((x) => [x.name, x.value]));
    const ang = clampAngles(res.joints, res.coupled_limits, a ?? Object.fromEntries(res.joints.map((x) => [x.name, 0])));
    setResult(res);
    setJob(j);
    setParams(p);
    setDraft({});
    setAngles(ang);
    return { p, ang };
  }, []);

  const build = useCallback(async (p: Record<string, number>, label: string, record = true): Promise<boolean> => {
    setStatus({ kind: "busy", text: t("studio.building") });
    const t0 = performance.now();
    try {
      const ans = await api.post<ToolAnswer>("/forge/design", { action: "build", design, params: p, quality: "draft" });
      if (ans.execution.status === "awaiting_approval") {
        setStatus({ kind: "awaiting", text: t("studio.awaiting") });
        return false;
      }
      const data = ans.output?.data as (DesignResult & { job: string; error?: { message: string } }) | undefined;
      if (!data || ans.output?.verdict === "failed" || !JOB_RE.test(data.job ?? "")) {
        throw new Error(data?.error?.message ?? ans.execution.error?.message ?? ans.execution.status);
      }
      const full = await loadDesign(data.job);
      const { ang } = adopt(data.job, full, angles);
      await show(data.job, full, ang);
      const secs = (performance.now() - t0) / 1000;
      setTimeline((tl) => [...tl, { at: new Date().toLocaleTimeString(), label, seconds: secs, job: data.job, ok: true }].slice(-40));
      if (record) {
        if (!history.current) history.current = new History({ params: p, angles: ang });
        else history.current.push({ params: p, angles: ang });
      }
      setStatus({ kind: "idle", text: `${t("studio.rebuilt")} · ${secs.toFixed(1)} s` });
      force((n) => n + 1);
      return true;
    } catch (e) {
      setTimeline((tl) => [...tl, { at: new Date().toLocaleTimeString(), label, seconds: null, job: null, ok: false }].slice(-40));
      setStatus({ kind: "error", text: `${t("studio.failed")}: ${e instanceof Error ? e.message : String(e)}` });
      return false;
    }
  }, [adopt, angles, design, show, t]);

  // first load: an existing job from the chat, else a fresh default build
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      if (initialJob && JOB_RE.test(initialJob)) {
        try {
          setStatus({ kind: "busy", text: t("studio.loading") });
          const full = await loadDesign(initialJob);
          if (cancelled) return;
          const { p, ang } = adopt(initialJob, full);
          await show(initialJob, full, ang);
          history.current = new History({ params: p, angles: ang });
          setTimeline([{ at: new Date().toLocaleTimeString(), label: `job ${initialJob}`, seconds: null, job: initialJob, ok: true }]);
          setStatus({ kind: "idle", text: "" });
          return;
        } catch (e) {
          setStatus({ kind: "error", text: String(e) });
        }
      }
      if (!cancelled) await build({}, t("studio.build"));
    })();
    return () => {
      cancelled = true;
    };
    // run once per opened job
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialJob]);

  // ---- edits
  const commitParam = (name: string) => {
    const raw = draft[name];
    if (raw === undefined || !result) return;
    const spec = result.parameters.find((x) => x.name === name)!;
    const v = Number(raw);
    if (!Number.isFinite(v)) return;
    const clamped = Math.min(spec.max, Math.max(spec.min, v));
    if (clamped === params[name]) {
      setDraft((d) => ({ ...d, [name]: String(clamped) }));
      return;
    }
    void build({ ...params, [name]: clamped }, `${spec.label} = ${clamped} ${spec.unit}`);
  };

  const setJoint = (name: string, deg: number) => {
    if (!result) return;
    const a = clampAngles(result.joints, result.coupled_limits, { ...angles, [name]: deg });
    setAngles(a);
    pose(result, a);
  };
  const commitJoints = () => {
    history.current?.push({ params, angles });
    force((n) => n + 1);
  };

  const applyState = async (s: StudioState | null) => {
    if (!s || !result) return;
    const sameParams = Object.entries(s.params).every(([k, v]) => params[k] === v) && Object.keys(params).every((k) => k in s.params);
    if (sameParams) {
      const a = clampAngles(result.joints, result.coupled_limits, s.angles);
      setAngles(a);
      pose(result, a);
    } else {
      setAngles(s.angles);
      await build(s.params, t("studio.undo"), false);
    }
    force((n) => n + 1);
  };

  const undo = () => void applyState(history.current?.undo() ?? null);
  const redo = () => void applyState(history.current?.redo() ?? null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || (e.target as HTMLElement)?.tagName === "INPUT") return;
      if (e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
      } else if (e.key.toLowerCase() === "y") {
        e.preventDefault();
        redo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const toggleNode = (name: string) => {
    const next = new Set(hidden);
    if (next.has(name)) next.delete(name);
    else next.add(name);
    setHidden(next);
    r.current?.setVisible(name, !next.has(name));
  };
  const toggleLink = (link: string) => {
    const names = [...nodesOf.current].filter(([, l]) => l === link).map(([n]) => n);
    const allHidden = names.every((n) => hidden.has(n));
    const next = new Set(hidden);
    for (const n of names) {
      if (allHidden) next.delete(n);
      else next.add(n);
      r.current?.setVisible(n, allHidden);
    }
    setHidden(next);
  };
  const linkOpacity = (link: string, o: number) => {
    setOpacityState((s) => ({ ...s, [link]: o }));
    for (const [n, l] of nodesOf.current) if (l === link) r.current?.setOpacity(n, o);
  };

  const distance = points.length === 2 ? points[0]!.distanceTo(points[1]!) : null;
  const nodesByLink = useMemo(() => {
    const m = new Map<string, string[]>();
    for (const [n, l] of nodesOf.current) m.set(l, [...(m.get(l) ?? []), n]);
    return m;
    // recomputed after every load (result changes)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result]);
  const selInfo = useMemo(() => {
    if (!selected || !r.current) return null;
    return r.current.nodeList().find((n) => n.name === selected) ?? null;
  }, [selected]);
  const busy = status.kind === "busy";
  const h = history.current;

  return (
    <section className="vx-ms vx-studio" role="dialog" aria-label={t("studio.title")} data-testid="studio" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("studio.title")}</h2>
        <span className="vx-ms-note" data-testid="studio-name">{result?.name ?? design}</span>
        <div className="vx-studio-bar">
          <button type="button" disabled={!h?.canUndo || busy} onClick={undo} data-testid="studio-undo" title="Ctrl+Z">↶ {t("studio.undo")}</button>
          <button type="button" disabled={!h?.canRedo || busy} onClick={redo} data-testid="studio-redo" title="Ctrl+Shift+Z">↷ {t("studio.redo")}</button>
          {job && result && (
            <>
              <button type="button" onClick={() => void artifact(job, result.files.glb ?? "").then((b) => saveBlob(b, result.files.glb ?? "model.glb"))}>{t("studio.download_glb")}</button>
              {result.files.step && (
                <button type="button" onClick={() => void artifact(job, result.files.step!).then((b) => saveBlob(b, result.files.step!))}>{t("studio.download_step")}</button>
              )}
            </>
          )}
        </div>
        <button type="button" className="vx-ms-x" aria-label={t("studio.close")} onClick={onClose}>×</button>
      </header>

      <aside className="vx-ms-side vx-studio-side">
        <h3>{t("studio.features")}</h3>
        <ol className="vx-studio-features" data-testid="studio-features">
          {result?.features.map((f) => (
            <li key={f.name} title={JSON.stringify(f.dims)}>
              <span className="vx-studio-kind">{f.kind}</span> {f.name}
              <small> {Object.entries(f.dims).map(([k, v]) => `${k} ${v}`).join(" · ")}</small>
            </li>
          ))}
        </ol>
        <h3>{t("studio.assembly")}</h3>
        <ul className="vx-studio-tree" data-testid="studio-tree">
          {result?.links.map((link) => {
            const names = nodesByLink.get(link) ?? [];
            const allHidden = names.length > 0 && names.every((n) => hidden.has(n));
            return (
              <li key={link}>
                <div className="vx-studio-row">
                  <button type="button" className="vx-studio-twisty" aria-expanded={openLinks.has(link)} onClick={() => setOpenLinks((s) => { const n = new Set(s); if (n.has(link)) n.delete(link); else n.add(link); return n; })}>
                    {openLinks.has(link) ? "▾" : "▸"}
                  </button>
                  <strong>{link}</strong> <small>({names.length})</small>
                  <button type="button" className="vx-studio-eye" aria-pressed={!allHidden} data-testid={`eye-${link}`} onClick={() => toggleLink(link)}>
                    {allHidden ? t("studio.show") : t("studio.hide")}
                  </button>
                  <input type="range" min={0.1} max={1} step={0.05} value={opacity[link] ?? 1} aria-label={`${t("studio.opacity")} ${link}`} data-testid={`opacity-${link}`} onChange={(e) => linkOpacity(link, Number(e.target.value))} />
                </div>
                {openLinks.has(link) && (
                  <ul>
                    {names.map((n) => (
                      <li key={n} className="vx-studio-row" data-selected={selected === n}>
                        <button type="button" className="vx-studio-name" onClick={() => { r.current?.select(n); setSelected(n); }}>{n}</button>
                        <button type="button" className="vx-studio-eye" aria-pressed={!hidden.has(n)} onClick={() => toggleNode(n)}>{hidden.has(n) ? t("studio.show") : t("studio.hide")}</button>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      </aside>

      <main className="vx-ms-main vx-studio-main">
        <div className="vx-studio-view" ref={host} data-testid="studio-view">
          <div className="vx-studio-hud">
            <span data-testid="studio-fps">{fps} {t("studio.fps")}</span>
            {result && <span>{result.counts.triangles?.toLocaleString()} {t("studio.triangles")}</span>}
            {measure && <span>{t("studio.measure_hint")}</span>}
            {distance !== null && <span data-testid="studio-distance">{t("studio.distance")} {distance.toFixed(2)} mm</span>}
          </div>
          {status.text && <p className={`vx-studio-status vx-studio-${status.kind}`} role="status" data-testid="studio-status">{status.text}</p>}
        </div>
        <div className="vx-studio-tools" aria-label={t("studio.tools")}>
          <button type="button" aria-pressed={measure} data-testid="studio-measure" onClick={() => { setMeasure((m) => !m); setPoints([]); }}>{t("studio.measure")}</button>
          <label>{t("studio.section")}
            <select value={section ?? ""} data-testid="studio-section" onChange={(e) => setSection((e.target.value || null) as "x" | "y" | "z" | null)}>
              <option value="">{t("studio.section_off")}</option>
              <option value="x">X</option><option value="y">Y</option><option value="z">Z</option>
            </select>
          </label>
          {section && (
            <label>{t("studio.offset")}
              <input type="range" min={-200} max={200} step={1} value={offset} onChange={(e) => setOffset(Number(e.target.value))} />
              <span>{offset} mm</span>
            </label>
          )}
          <label>{t("studio.explode")}
            <input type="range" min={0} max={1.5} step={0.01} value={explode} data-testid="studio-explode" onChange={(e) => setExplode(Number(e.target.value))} />
          </label>
          <label>{t("studio.look")}
            <select value={opts.look} onChange={(e) => setOpts((o) => ({ ...o, look: e.target.value as Look }))}>
              {(["studio", "clay", "hologram"] as const).map((l) => <option key={l} value={l}>{t(`studio.look.${l}` as MessageKey)}</option>)}
            </select>
          </label>
          {(["edges", "shadows", "ao", "bloom", "dof"] as const).map((k) => (
            <label key={k} className="vx-studio-check">
              <input type="checkbox" checked={opts[k]} onChange={(e) => setOpts((o) => ({ ...o, [k]: e.target.checked }))} />
              {t(`studio.${k}` as MessageKey)}
            </label>
          ))}
        </div>
        <div className="vx-studio-timeline" aria-label={t("studio.timeline")} data-testid="studio-timeline">
          <strong>{t("studio.timeline")}</strong>
          {timeline.map((e, i) => (
            <span key={i} className="vx-studio-tick" data-ok={e.ok} title={e.job ?? ""}>
              {e.at} · {e.label}{e.seconds !== null ? ` · ${e.seconds.toFixed(1)} s` : ""}
            </span>
          ))}
        </div>
      </main>

      <aside className="vx-ms-verify vx-studio-right">
        <h3>{t("studio.parameters")}</h3>
        <p className="vx-ms-dim">{t("studio.chat_note")}</p>
        <div data-testid="studio-params">
          {result?.parameters.map((p) => (
            <label key={p.name} className="vx-studio-param">
              <span>{p.label}</span>
              <input
                type="number"
                min={p.min}
                max={p.max}
                step={p.unit === "" ? 1 : 1}
                disabled={busy}
                data-testid={`param-${p.name}`}
                value={draft[p.name] ?? String(params[p.name] ?? p.value)}
                onChange={(e) => setDraft((d) => ({ ...d, [p.name]: e.target.value }))}
                onKeyDown={(e) => { if (e.key === "Enter") commitParam(p.name); }}
                onBlur={() => commitParam(p.name)}
              />
              <small>{p.unit} [{p.min}–{p.max}]</small>
            </label>
          ))}
        </div>

        <h3>{t("studio.joints")}</h3>
        <div data-testid="studio-joints">
          {result?.joints.map((j) => (
            <label key={j.name} className="vx-studio-joint">
              <span>{j.name}</span>
              <input type="range" min={j.lower_deg} max={j.upper_deg} step={1} value={angles[j.name] ?? 0} data-testid={`joint-${j.name}`} onChange={(e) => setJoint(j.name, Number(e.target.value))} onPointerUp={commitJoints} onKeyUp={commitJoints} />
              <output>{(angles[j.name] ?? 0).toFixed(0)}°</output>
            </label>
          ))}
          {result?.coupled_limits.map((c) => (
            <p key={c.joints.join("+")} className="vx-ms-dim">{t("studio.coupled")}: {c.joints.join(" + ")} ≥ {c.min_sum_deg}°</p>
          ))}
          {result && (
            <button type="button" onClick={() => { const a = Object.fromEntries(result.joints.map((j) => [j.name, 0])); setAngles(a); pose(result, a); commitJoints(); }}>{t("studio.home_pose")}</button>
          )}
        </div>

        <h3>{t("studio.versions")}</h3>
        <div className="vx-studio-row">
          <input type="text" placeholder={t("studio.version_name")} value={versionName} maxLength={60} data-testid="studio-version-name" onChange={(e) => setVersionName(e.target.value)} />
          <button type="button" disabled={!result} data-testid="studio-save-version" onClick={() => { setVersions(saveVersion(design, { name: versionName, at: new Date().toISOString(), job, state: { params, angles } })); setVersionName(""); }}>{t("studio.save_version")}</button>
        </div>
        <ul className="vx-studio-versions" data-testid="studio-versions">
          {versions.map((v) => (
            <li key={v.name}>
              <strong>{v.name}</strong> <small>{v.at.slice(0, 16).replace("T", " ")}</small>
              <button type="button" disabled={busy} onClick={() => { history.current?.push(v.state); void applyState(v.state); }}>{t("studio.restore")}</button>
            </li>
          ))}
        </ul>

        {selInfo && (
          <>
            <h3>{t("studio.selected")}</h3>
            <dl className="vx-studio-dl" data-testid="studio-selected">
              <dt>{t("studio.part")}</dt><dd>{selInfo.name}</dd>
              <dt>{t("studio.link")}</dt><dd>{String(selInfo.extras.link ?? "")}</dd>
              <dt>{t("studio.material")}</dt><dd>{String(selInfo.extras.material ?? "")}</dd>
              {selInfo.extras.library ? (<><dt>{t("studio.library")}</dt><dd>{String(selInfo.extras.library)}</dd></>) : null}
            </dl>
          </>
        )}

        {result && (
          <>
            <h3>{t("studio.counts")}</h3>
            <dl className="vx-studio-dl" data-testid="studio-counts">
              {Object.entries(result.counts).map(([k, v]) => (<span key={k} style={{ display: "contents" }}><dt>{k}</dt><dd>{v.toLocaleString()}</dd></span>))}
              <dt>{t("studio.mass")}</dt><dd>{(result.mass_g / 1000).toFixed(2)} kg</dd>
            </dl>
            <p className="vx-ms-dim">{t("studio.mass_note")}</p>
            <h3>{t("studio.checks")} — {result.verified ? t("studio.verified") : t("studio.not_verified")}</h3>
            <ul className="vx-ms-checks">
              {result.checks.map((c) => (
                <li key={c.name} data-status={c.status}>
                  <span>{c.status === "passed" ? "✓" : "✗"}</span>
                  <span>{c.name}{c.detail ? ` — ${c.detail}` : ""}</span>
                </li>
              ))}
            </ul>
            <h3>{t("studio.bom")}</h3>
            <table className="vx-studio-bom" data-testid="studio-bom">
              <tbody>
                {result.bom.slice(0, 60).map((b, i) => (
                  <tr key={`${b.item}-${i}`}><td>{b.qty}×</td><td>{b.item}</td><td>{b.material ?? b.kind ?? ""}</td><td>{b.unit_mass_g !== undefined ? `${Number(b.unit_mass_g).toFixed(1)} g` : ""}</td></tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </aside>
    </section>
  );
}
