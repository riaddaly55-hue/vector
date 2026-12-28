/**
 * The modelling workspace (Phase C Day 4): an inspectable 3D view of a Reality Engine scene.
 *
 * It is its own full-stage layer over the workspaces view (the home screen and the dashboard are left as
 * they are) and is loaded on demand with three.js. Everything it shows comes from the backend: geometry
 * buffers, materials, parameters with their sources, pair analyses and motion laws. Creating a scene,
 * editing a parameter or a material and running a solver are REST calls that go through the tool
 * service and Guardian; showing or hiding a part, exploding, sectioning and the clock are view state only.
 */
import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { usePlayback } from "../viewer/usePlayback";
import { viewers } from "../viewer/control";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { motion } from "../motion/controller";
import { realityApi, runProblem, type Edit, type SceneBrief } from "./api";
import { rpm } from "./kinematics";
import type { GeometryResponse, Parameter, SceneResponse, SimulationResult, SolverInfo } from "./types";
import { RealityViewer, type ViewerStats } from "./viewer";
import "./reality.css";

export interface ModelingWorkspaceProps {
  sceneId: string | null;
  onClose: () => void;
}

const mm = (m: number | undefined | null, d = 3) => (m === undefined || m === null ? "—" : `${(m * 1000).toFixed(d)} mm`);
const um = (m: number | undefined | null) => (m === undefined || m === null ? "—" : `${(m * 1e6).toFixed(1)} µm`);
const num = (v: number | undefined | null, d = 3) => (v === undefined || v === null ? "—" : v.toFixed(d));
const SPEEDS = [0.25, 0.5, 1, 2, 4];

function useScene(id: string | null) {
  const [scene, setScene] = useState<SceneResponse | null>(null);
  const [geometry, setGeometry] = useState<GeometryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const load = useCallback(async (sid: string) => {
    setLoading(true);
    setError(null);
    try {
      const [s, g] = await Promise.all([realityApi.scene(sid), realityApi.geometry(sid)]);
      setScene(s);
      setGeometry(g);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    if (id) void load(id);
    else {
      setScene(null);
      setGeometry(null);
    }
  }, [id, load]);
  return { scene, geometry, error, loading, reload: load };
}

export default function ModelingWorkspace({ sceneId, onClose }: ModelingWorkspaceProps) {
  const { t, lang } = useI18n();
  const [id, setId] = useState<string | null>(sceneId);
  useEffect(() => setId(sceneId), [sceneId]);
  const { scene, geometry, error, loading, reload } = useScene(id);
  const host = useRef<HTMLDivElement>(null);
  const viewer = useRef<RealityViewer | null>(null);
  const [webgl] = useState(() => RealityViewer.supported());
  const [selected, setSelected] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState(1);
  const [explode, setExplode] = useState(0);
  const [section, setSection] = useState(false);
  const [simTime, setSimTime] = useState(0);
  const [stats, setStats] = useState<ViewerStats | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<{ text: string; failed: boolean } | null>(null);
  const [solvers, setSolvers] = useState<SolverInfo[]>([]);
  const [sim, setSim] = useState<SimulationResult | null>(null);
  const [recent, setRecent] = useState<SceneBrief[]>([]);

  usePlayback(setPlaying);
  useEffect(() => viewers.register({ explode: setExplode }), []);

  // the Orb answers the opening and closing of a workspace, like every other workspace
  useEffect(() => {
    motion.emit({ type: "workspace.open", id: "modeling" });
    return () => {
      motion.emit({ type: "workspace.close", id: "modeling" });
    };
  }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      e.preventDefault();
      onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  useEffect(() => {
    void realityApi.solvers().then((r) => setSolvers(r.items), () => undefined);
    void realityApi.list().then((r) => setRecent(r.items), () => undefined);
  }, []);

  // viewer lifetime
  useEffect(() => {
    if (!webgl || !host.current) return;
    const accent = getComputedStyle(document.documentElement).getPropertyValue("--vx-accent").trim() || undefined;
    const v = new RealityViewer(host.current, { onPick: setSelected, onStats: setStats, accent });
    viewer.current = v;
    const tick = setInterval(() => setSimTime(v.time), 100);
    return () => {
      clearInterval(tick);
      v.dispose();
      viewer.current = null;
    };
  }, [webgl]);
  useEffect(() => {
    if (scene && geometry && viewer.current) {
      viewer.current.setScene(scene.document, geometry.components, scene.state.build.kinematics.laws);
      for (const c of scene.document.components) viewer.current.setVisible(c.id, c.visible && !hidden.has(c.id));
    }
    // hidden is applied by its own effect below; a new scene keeps the current view state
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scene, geometry]);
  useEffect(() => {
    if (!scene || !viewer.current) return;
    for (const c of scene.document.components) viewer.current.setVisible(c.id, c.visible && !hidden.has(c.id));
  }, [hidden, scene]);
  useEffect(() => {
    viewer.current?.select(selected);
  }, [selected, scene]);
  useEffect(() => {
    if (viewer.current) viewer.current.playing = playing;
  }, [playing]);
  useEffect(() => {
    if (viewer.current) viewer.current.speed = speed;
  }, [speed]);
  useEffect(() => {
    if (viewer.current) viewer.current.explode = explode;
  }, [explode]);
  useEffect(() => {
    viewer.current?.setSection(section, 0);
  }, [section, scene]);
  useEffect(() => setDrafts({}), [scene?.scene_version, scene?.scene_id]);

  const doc = scene?.document;
  const params = doc?.parameters ?? [];
  const built = scene?.state.build.components ?? {};
  const laws = scene?.state.build.kinematics.laws ?? {};
  const sel = doc?.components.find((c) => c.id === selected) ?? null;
  const selMat = sel ? doc?.materials[sel.material] : undefined;
  const selBuilt = sel ? built[sel.id] : undefined;
  const gearIds = useMemo(() => new Set(doc?.components.filter((c) => c.role === "gear").map((c) => c.id)), [doc]);

  const runEdits = async (edits: Edit[], reason: string) => {
    if (!id || edits.length === 0) return;
    setBusy("edit");
    setNote(null);
    try {
      const r = await realityApi.edit(id, edits, reason);
      const problem = runProblem(r);
      if (problem) setNote({ text: problem === "awaiting Guardian approval" ? t("model.approval") : problem, failed: true });
      else {
        setNote({ text: (r.output?.data.summary ?? []).join(" · ") || t("model.changed"), failed: false });
        setSim(null);
        await reload(id);
      }
    } catch (e) {
      setNote({ text: e instanceof Error ? e.message : String(e), failed: true });
    } finally {
      setBusy(null);
    }
  };

  const applyParams = (e: FormEvent) => {
    e.preventDefault();
    const edits: Edit[] = [];
    for (const p of params) {
      const raw = drafts[p.id];
      if (raw === undefined || !p.editable) continue;
      const v = Number(raw);
      if (raw.trim() === "" || !Number.isFinite(v) || v === p.value) continue;
      edits.push({ op: "set_parameter", id: p.id, value: v });
    }
    void runEdits(edits, "parameters changed in the modelling workspace");
  };

  const createScene = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const teeth = [Number(f.get("z1")), Number(f.get("z2"))];
    const module_mm = Number(f.get("module"));
    setBusy("create");
    setNote(null);
    try {
      const r = await realityApi.create({ teeth, module_mm });
      const problem = runProblem(r);
      if (problem || !r.output) setNote({ text: problem ?? "failed", failed: true });
      else setId(r.output.scene_id);
    } catch (err) {
      setNote({ text: err instanceof Error ? err.message : String(err), failed: true });
    } finally {
      setBusy(null);
    }
  };

  const runSolver = async (solver: string) => {
    if (!id) return;
    setBusy(`sim:${solver}`);
    try {
      const r = await realityApi.simulate(id, solver);
      setSim(r.output?.data ?? null);
      const problem = runProblem(r);
      if (problem) setNote({ text: problem, failed: true });
    } catch (e) {
      setNote({ text: e instanceof Error ? e.message : String(e), failed: true });
    } finally {
      setBusy(null);
    }
  };

  const sourceLabel = (p: Parameter) => t(`model.source.${p.source}` as MessageKey);

  return (
    <section className="vx-model" role="dialog" aria-modal="true" aria-label={t("model.title")} data-testid="modeling-workspace" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-model-head">
        <span className="vx-model-emblem" aria-hidden />
        <h2>{t("model.title")}</h2>
        {doc && (
          <span className="vx-model-scene">
            <bdi>{doc.name}</bdi> · {t("model.version")} <bdi>{doc.version}</bdi>
            <span className="vx-model-digest" title={scene?.digest}>{scene?.digest.slice(0, 10)}</span>
          </span>
        )}
        <span className="vx-model-note-head">{t("model.note")}</span>
        <button className="vx-model-x" onClick={onClose} aria-label={t("model.close")} title={t("model.close")}>×</button>
      </header>

      <aside className="vx-model-left">
        {!doc && (
          <div className="vx-model-box">
            <h3>{t("model.create_title")}</h3>
            <p className="vx-model-dim">{t("model.create_hint")}</p>
            <form className="vx-model-create" onSubmit={(e) => void createScene(e)}>
              <label>{t("model.teeth_1")}<input name="z1" type="number" min={6} max={400} defaultValue={24} required /></label>
              <label>{t("model.teeth_2")}<input name="z2" type="number" min={6} max={400} defaultValue={36} required /></label>
              <label>{t("model.module")}<input name="module" type="number" min={0.2} max={50} step={0.05} defaultValue={2} required /></label>
              <button type="submit" disabled={busy !== null}>{busy === "create" ? t("model.creating") : t("model.create")}</button>
            </form>
            {recent.length > 0 && (
              <>
                <h3>{t("model.recent")}</h3>
                <ul className="vx-model-recent">
                  {recent.map((r) => (
                    <li key={r.scene_id}><button onClick={() => setId(r.scene_id)}>{r.name} · {t("model.version")} {r.scene_version}</button></li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
        {doc && (
          <>
            <div className="vx-model-box" data-testid="model-tree">
              <h3>{t("model.components")}</h3>
              <ul className="vx-model-tree">
                {doc.components.map((c) => (
                  <li key={c.id} data-depth={c.parent ? 1 : 0} aria-current={selected === c.id ? "true" : undefined}>
                    <button className="vx-model-row" onClick={() => setSelected(c.id)}>{c.name}</button>
                    <button
                      className="vx-model-eye"
                      aria-pressed={!hidden.has(c.id)}
                      aria-label={`${hidden.has(c.id) ? t("model.show") : t("model.hide")} ${c.name}`}
                      title={hidden.has(c.id) ? t("model.show") : t("model.hide")}
                      onClick={() =>
                        setHidden((h) => {
                          const n = new Set(h);
                          if (n.has(c.id)) n.delete(c.id);
                          else n.add(c.id);
                          return n;
                        })
                      }
                    >
                      {hidden.has(c.id) ? "○" : "●"}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
            <form className="vx-model-box vx-model-params" onSubmit={applyParams} data-testid="model-params">
              <h3>{t("model.parameters")}</h3>
              {params.map((p) => (
                <label key={p.id} title={[p.note, p.formula].filter(Boolean).join(" · ")} data-source={p.source}>
                  <span className="vx-model-plabel">{p.label}</span>
                  {p.editable ? (
                    <input
                      name={p.id}
                      type="number"
                      step="any"
                      min={p.minimum ?? undefined}
                      max={p.maximum ?? undefined}
                      value={drafts[p.id] ?? String(p.value)}
                      onChange={(e) => setDrafts((d) => ({ ...d, [p.id]: e.target.value }))}
                    />
                  ) : (
                    <output>{typeof p.value === "number" ? Number(p.value.toFixed(4)) : p.value}</output>
                  )}
                  <span className="vx-model-unit">{p.unit}</span>
                  <span className="vx-model-src">{sourceLabel(p)}</span>
                </label>
              ))}
              <button type="submit" disabled={busy !== null || Object.keys(drafts).length === 0}>{busy === "edit" ? t("model.applying") : t("model.apply")}</button>
            </form>
          </>
        )}
        {note && <p className="vx-model-msg" data-failed={note.failed} role="status">{note.text}</p>}
      </aside>

      <div className="vx-model-view">
        <div className="vx-model-canvas-host" ref={host} />
        {!webgl && <p className="vx-model-overlay">{t("model.webgl")}</p>}
        {loading && <p className="vx-model-overlay">{t("model.loading")}</p>}
        {error && <p className="vx-model-overlay" data-failed="true">{t("model.error")}: {error}</p>}
        {!id && !loading && <p className="vx-model-overlay">{t("model.empty")}</p>}
        {doc && (
          <div className="vx-model-bar" role="toolbar" aria-label={t("model.title")}>
            <button onClick={() => setPlaying((p) => !p)} aria-pressed={playing} data-testid="model-play">{playing ? t("model.pause") : t("model.play")}</button>
            <button
              onClick={() => {
                viewer.current?.reset();
                setSimTime(0);
              }}
              data-testid="model-reset"
            >
              {t("model.reset")}
            </button>
            <label>
              {t("model.speed")}
              <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
                {SPEEDS.map((s) => <option key={s} value={s}>{s}×</option>)}
              </select>
            </label>
            <span className="vx-model-time" data-testid="model-time">{t("model.time")} = {simTime.toFixed(2)} s</span>
            <label>
              {t("model.explode")}
              <input type="range" min={0} max={1} step={0.01} value={explode} onChange={(e) => setExplode(Number(e.target.value))} data-testid="model-explode" />
            </label>
            <label className="vx-model-check">
              <input type="checkbox" checked={section} onChange={(e) => setSection(e.target.checked)} data-testid="model-section" />
              {t("model.section")}
            </label>
            <button onClick={() => viewer.current?.frame()}>{t("model.fit")}</button>
            <span className="vx-model-fps" data-testid="model-fps" data-fps={stats ? stats.fps.toFixed(1) : ""} data-frame-ms={stats ? stats.frameMs.toFixed(2) : ""} data-triangles={stats?.triangles ?? ""} data-ratio={stats?.pixelRatio ?? ""}>
              {stats ? `${stats.fps > 0 ? `${stats.fps.toFixed(stats.fps < 10 ? 1 : 0)} ${t("model.fps")}` : t("model.still")} · ${stats.triangles.toLocaleString()} △` : ""}
            </span>
          </div>
        )}
      </div>

      <aside className="vx-model-right">
        {doc && (
          <div className="vx-model-box" data-testid="model-inspector">
            <h3>{t("model.inspector")}</h3>
            {!sel && <p className="vx-model-dim">{t("model.select_hint")}</p>}
            {sel && (
              <dl className="vx-model-kv">
                <dt>{sel.name}</dt><dd className="vx-model-dim">{sel.role}</dd>
                <dt>{t("model.generator")}</dt><dd>{sel.generator.type}</dd>
                <dt>{t("model.material")}</dt>
                <dd>
                  <select
                    value={sel.material}
                    disabled={busy !== null}
                    onChange={(e) => void runEdits([{ op: "set_material", component: sel.id, material: e.target.value }], "material changed in the modelling workspace")}
                    aria-label={t("model.material")}
                  >
                    {Object.values(doc.materials).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                  </select>
                </dd>
                {selBuilt && (
                  <>
                    <dt>{t("model.triangles")}</dt><dd>{selBuilt.mesh.triangles.toLocaleString()} · {selBuilt.mesh.valid ? t("model.mesh_ok") : t("model.mesh_bad")}</dd>
                    <dt>{t("model.volume")}</dt><dd>{(selBuilt.mesh.volume_m3 * 1e6).toFixed(3)} cm³</dd>
                    <dt>{t("model.mass")}</dt>
                    <dd>{selBuilt.mass_kg !== null ? `${(selBuilt.mass_kg * 1000).toFixed(1)} g · ${t("model.mass_basis")}` : t("model.appearance_only")}</dd>
                  </>
                )}
                {selMat?.physical && (
                  <>
                    <dt />
                    <dd className="vx-model-dim">{selMat.physical.density_kg_m3} kg/m³ · {selMat.physical.status}</dd>
                  </>
                )}
                {gearIds.has(sel.id) && typeof sel.metadata.teeth === "number" && (
                  <>
                    <dt>z</dt>
                    <dd>{sel.metadata.teeth}</dd>
                  </>
                )}
              </dl>
            )}
          </div>
        )}
        {doc && (
          <div className="vx-model-box" data-testid="model-relations">
            <h3>{t("model.relationships")}</h3>
            {doc.couplings.map((cp, i) => {
              const a = scene?.state.analyses[i];
              const r1 = laws[cp.driver_joint]?.rate ?? 0;
              const r2 = laws[cp.driven_joint]?.rate ?? 0;
              return (
                <dl className="vx-model-kv" key={cp.id}>
                  <dt>{cp.driver_gear} → {cp.driven_gear}</dt><dd>z {cp.teeth_driver} : {cp.teeth_driven}</dd>
                  <dt>{t("model.ratio")}</dt><dd>ω₂/ω₁ = −{cp.teeth_driver}/{cp.teeth_driven} = {num(-cp.teeth_driver / cp.teeth_driven, 4)} · {t("model.opposite")}</dd>
                  <dt>{t("model.speeds")}</dt><dd>{num(rpm(r1), 2)} → {num(rpm(r2), 2)} rpm</dd>
                  <dt>{t("model.contact")}</dt><dd>{num(a?.contact_ratio, 3)}</dd>
                  <dt>{t("model.flank")}</dt><dd>{um(a?.min_flank_clearance_m)} – {um(a?.max_flank_clearance_m)}</dd>
                  <dt>{t("model.flank_theory")}</dt><dd>{um(a?.expected_flank_clearance_m)}</dd>
                  <dt>{t("model.tip")}</dt><dd>{mm(a?.tip_clearance_m)}</dd>
                  <dt />
                  <dd data-ok={a?.meshed === true}>{a?.meshed ? t("model.meshed") : t("model.not_meshed")}</dd>
                </dl>
              );
            })}
            {scene && <p className="vx-model-explain">{scene.state.explanation[lang === "ar" ? "ar" : "en"]}</p>}
          </div>
        )}
        {doc && (
          <div className="vx-model-box" data-testid="model-sim">
            <h3>{t("model.simulation")}</h3>
            <ul className="vx-model-solvers">
              {solvers.map((s) => (
                <li key={s.id} data-status={s.status} title={s.description}>
                  <span>{s.domain}</span>
                  {s.status === "implemented" ? (
                    <button onClick={() => void runSolver(s.id)} disabled={busy !== null}>{busy === `sim:${s.id}` ? t("model.running") : t("model.run")}</button>
                  ) : (
                    <span className="vx-model-dim">{t("model.not_implemented")}</span>
                  )}
                </li>
              ))}
            </ul>
            {sim && (
              <dl className="vx-model-kv" data-testid="model-sim-result">
                <dt>{sim.solver.id}</dt><dd>v{sim.solver.version} · {sim.ok ? t("model.verified") : sim.errors[0]}</dd>
                {(sim.validation.ratio_checks ?? []).map((c, i) => (
                  <Fragment key={i}>
                    <dt>{c.pass ? "✓" : "✗"}</dt>
                    <dd>{String(c.coupling ?? i)}: {num(c.law_ratio as number, 6)} / {num(c.expected_ratio as number, 6)}</dd>
                  </Fragment>
                ))}
                <dt /><dd className="vx-model-dim">{sim.uncertainty}</dd>
              </dl>
            )}
          </div>
        )}
      </aside>
    </section>
  );
}
