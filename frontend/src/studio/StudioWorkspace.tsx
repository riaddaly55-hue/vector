/**
 * Engineering studio (Directive #5 item A): a design built by the real CAD engine (CadQuery /
 * OpenCascade through the sandboxed forge worker), shown in the PBR studio renderer.
 *
 * Feature tree and timeline, parameters panel (type a value, the engine rebuilds), assembly tree
 * with show / hide / opacity, joint sliders with the design's own limits, measure, section,
 * exploded view, undo / redo and named versions. Dimensions on the model and library parts dropped onto
 * it are edits of the same design. Every rebuild is one `forge.design` tool
 * execution decided by Guardian: the same tool the chat planner calls, on the same model, so
 * chat and direct edits meet on one job id.
 */
import { power } from "../render3d/power";
import { viewers } from "../viewer/control";
import { newLamp, type Lamp } from "../render3d/lamps";
import { LightPanel, NO_LAMPS, referenceLux, type LightState } from "./LightPanel";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import * as THREE from "three";
import { api, getToken } from "../api/client";
import { useI18n } from "../i18n/I18n";
import { say } from "./words";
import type { MessageKey } from "../i18n/messages";
import { clampAngles, linkMatrices, settable, type CoupledLimit, type JointDef, type FootDef, type StrutDef } from "../render3d/kinematics";
import { StudioRenderer, type BrepPick, type Look, type RenderOptions, type SelectMode } from "../render3d/StudioRenderer";
import { History, loadVersions, saveVersion, type StudioState, type Version } from "./history";
import { exportGif, exportMp4, frameTimes } from "./export";
import { mateFromPick, newKey, specOf, type AddedRow, type AddedSpec, type MateSpec } from "./added";
import { DimensionLayer, EditableValue, type Dimension, type DimensionValue } from "./DimensionLayer";
import { withGearbox, withPayload, type TwinModelFile } from "../twin/designTwin";
import type { TwinDesign } from "../twin/TwinPanel";
import { duration, explodeStudy, jointSweepStudy, sample, sortKeys, type Keyframe } from "./motion";
import { StudioAsk } from "./StudioAsk";
import type { ChatStore } from "../chat/store";
import type { HoloStageProps } from "../holo/HoloStage";
import "../missions/missions.css";
import "./studio.css";

const HoloStage = lazy(() => import("../holo/HoloStage"));

export interface StudioWorkspaceProps {
  onClose: () => void;
  /** open an existing forge.design job (from the chat) instead of building the default */
  job?: string | null;
  design?: string;
  /** the words that made this job, for the timeline */
  asked?: string;
  /** a lamp calculated in the light lab: it lights the model */
  lamp?: Partial<Lamp>;
  /** a ready-made motion to set when the job is open; it plays, unless the twin is asked for */
  motion?: string;
  /** open the physics twin with gearboxes of this ratio */
  ratio?: number;
  /** what the cup carries in the twin, kg */
  payload?: number;
  /** the motion takes this many times longer */
  slower?: number;
  /** the conversation: words typed here change the open model */
  chat?: ChatStore;
}

interface Param { name: string; value: number; default: number; min: number; max: number; unit: string; label: string }
interface Feature { name: string; kind: string; dims: Record<string, number>; drives?: Record<string, string> }
interface BomRow { item: string; qty: number; kind?: string; material?: string; unit_mass_g?: number; [k: string]: unknown }
interface Check { name: string; status: string; value?: unknown; detail?: string }
export interface DesignResult {
  design: string;
  name: string;
  parameters: Param[];
  features: Feature[];
  dimensions?: Dimension[];
  added?: AddedRow[];
  links: string[];
  tree: Record<string, string[]>;
  joints: JointDef[];
  coupled_limits: CoupledLimit[];
  struts?: StrutDef[];
  /** what it stands on: the lowest foot stays on the ground */
  feet?: FootDef[];
  /** ready-made motions of the design */
  motions?: { name: string; label: string; keys: { t: number; angles: Record<string, number> }[] }[];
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
interface TimelineEntry { at: string; label: string; seconds: number | null; job: string | null; ok: boolean; state: StudioState | null }

/** the detailed designs of the CAD engine (`forge.design`) */
const DESIGNS = ["arm6", "enclosure", "walker"] as const;
const NO_DIMS: Dimension[] = [];
const NO_POINTS: THREE.Vector3[] = [];
const JOB_RE = /^fj_[0-9a-f]{16}$/;
const TwinPanel = lazy(() => import("../twin/TwinPanel"));

/** A part of the component library (``forge.design`` action ``library``). */
export interface LibPart { id: string; family: string; name: string; dims_mm: Record<string, number>; mass_g: number | null; material?: string; params?: string[]; mates?: { name: string }[] }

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

export default function StudioWorkspace({ onClose, job: initialJob = null, design: first = "arm6", chat, asked, lamp, motion, ratio, payload, slower }: StudioWorkspaceProps) {
  const { t, lang } = useI18n();
  // which design is open; the chat's jobs and the history can bring another one
  const [design, setDesign] = useState(first);
  const host = useRef<HTMLDivElement>(null);
  const r = useRef<StudioRenderer | null>(null);
  const history = useRef<History | null>(null);
  const [result, setResult] = useState<DesignResult | null>(null);
  const [job, setJob] = useState<string | null>(null);
  const [params, setParams] = useState<Record<string, number>>({});
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [angles, setAngles] = useState<Record<string, number>>({});
  const [holo, setHolo] = useState<Omit<HoloStageProps, "onClose"> | null>(null);
  const [status, setStatus] = useState<{ kind: "idle" | "busy" | "error" | "awaiting"; text: string }>({ kind: "idle", text: "" });
  const [timeline, setTimeline] = useState<TimelineEntry[]>([]);
  const [versions, setVersions] = useState<Version[]>(() => loadVersions(first));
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
  const [light, setLight] = useState<LightState>(NO_LAMPS);
  const [fps, setFps] = useState(0);
  const [speed, setSpeed] = useState<string | null>(null);
  const lightMode = useSyncExternalStore(power.subscribe, () => power.light);
  const [loaded, setLoaded] = useState(0);
  const [selMode, setSelMode] = useState<SelectMode>("part");
  const [brep, setBrep] = useState<BrepPick | null>(null);
  const [lib, setLib] = useState<LibPart[]>([]);
  const [libFamilies, setLibFamilies] = useState<Record<string, number>>({});
  const [libFamily, setLibFamily] = useState("");
  const [libQuery, setLibQuery] = useState("");
  // every library part seen so far: names, families and adjustable lengths of the added parts
  const catalogue = useRef(new Map<string, LibPart>());
  const added = useMemo(() => result?.added ?? [], [result]);
  const [showDims, setShowDims] = useState(true);
  const [ready, setReady] = useState<StudioRenderer | null>(null);
  const [keys, setKeys] = useState<Keyframe[]>([]);
  const [playT, setPlayT] = useState<number | null>(null);
  const [flip, setFlip] = useState(false);
  const [scrubT, setScrubT] = useState(0);
  const playing = useRef<{ raf: number } | null>(null);
  const [twin, setTwin] = useState(false);
  const twinLive = useRef(false);
  const [twinFile, setTwinFile] = useState<TwinModelFile | null>(null);
  // the design draws its motors without gearboxes: the twin applies an assumed reduction
  const [gearRatio, setGearRatio] = useState(50);
  const [gearEff, setGearEff] = useState(0.8);
  const [load, setLoad] = useState(0); // kg at the cup of the arm
  const [exportInfo, setExportInfo] = useState("");
  const resultRef = useRef<DesignResult | null>(null);
  const anglesRef = useRef<Record<string, number>>({});
  /** the pose on the screen: the joint sliders', a study's or the physics twin's */
  const shown = useRef<Record<string, number>>({});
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
    setReady(rr);
    rr.onFrame = (f) => setFps(f);
    rr.onSelect = (name) => {
      if (measureRef.current) rr.select(null);
      else setSelected(name);
    };
    rr.onPickBrep = (p) => setBrep(p);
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
      setReady(null);
    };
    // the renderer is created once; options are applied below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => r.current?.setOptions(opts), [opts]);
  useEffect(() => { if (lamp && loaded) setLight((s) => ({ ...s, lamps: [newLamp(r.current?.modelRadius ?? 200, lamp)] })); }, [lamp, loaded > 0]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => r.current?.setLamps({ ...light, reference: referenceLux(light, r.current.modelRadius) }), [light, ready, loaded]);
  useEffect(() => {
    if (!r.current) return;
    r.current.selectMode = selMode;
    r.current.clearOverlay();
    setBrep(null);
  }, [selMode]);
  useEffect(() => r.current?.setExplode(explode), [explode]);
  useEffect(() => r.current?.setSection(section, offset, flip), [section, offset, flip]);

  const pose = useCallback((res: DesignResult, a: Record<string, number>) => {
    const rr = r.current;
    if (!rr) return;
    shown.current = a;
    const mats = linkMatrices(res.links, res.joints, a, res.struts, res.feet);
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
    pose(res, a);
    rr.setSection(section, offset, flip);
    setBrep(null);
    setSelected(null);
    setPoints([]);
    setLoaded((n) => n + 1);
  }, [pose, section, offset, flip]);

  // the state being built towards (edits made during a build start from it) and the last one built
  const wanted = useRef<StudioState>({ params: {}, angles: {}, parts: [] });
  const good = useRef<StudioState>(wanted.current);

  const adopt = useCallback((j: string, res: DesignResult, a?: Record<string, number>) => {
    const p = Object.fromEntries(res.parameters.map((x) => [x.name, x.value]));
    const ang = clampAngles(res.joints, res.coupled_limits, a ?? Object.fromEntries(res.joints.map((x) => [x.name, 0])));
    setResult(res);
    setJob(j);
    setParams(p);
    setDraft({});
    setAngles(ang);
    const state: StudioState = { design: res.design, params: p, angles: ang, parts: (res.added ?? []).map(specOf) };
    if (good.current.design !== res.design) {
      setDesign(res.design);
      setVersions(loadVersions(res.design));
      setKeys([]);
      setTwinFile(null);
      setHidden(new Set());
      setOpacityState({});
    }
    wanted.current = state;
    good.current = state;
    return state;
  }, []);

  // one build at a time: a request made while one runs waits (the latest one wins); a repeat of
  // the running request (the blur that follows Enter) is dropped
  const inFlight = useRef<string | null>(null);
  const queued = useRef<{ s: StudioState; label: string; record: boolean; quality: "draft" | "standard" } | null>(null);
  const buildRef = useRef<(s: StudioState, label: string, record?: boolean, quality?: "draft" | "standard") => Promise<boolean>>(async () => false);
  const build = useCallback(async (s: StudioState, label: string, record = true, quality: "draft" | "standard" = "draft"): Promise<boolean> => {
    const which = s.design ?? good.current.design ?? first;
    const sig = JSON.stringify([which, s.params, s.parts ?? [], quality]);
    wanted.current = s;
    if (inFlight.current !== null) {
      queued.current = inFlight.current === sig ? null : { s, label, record, quality };
      return false;
    }
    inFlight.current = sig;
    setStatus({ kind: "busy", text: t("studio.building") });
    const t0 = performance.now();
    try {
      const ans = await api.post<ToolAnswer>("/forge/design", { action: "build", design: which, params: s.params, added: s.parts ?? [], quality });
      if (ans.execution.status === "awaiting_approval") {
        setStatus({ kind: "awaiting", text: t("studio.awaiting") });
        wanted.current = good.current;
        return false;
      }
      const data = ans.output?.data as (DesignResult & { job: string; error?: { message: string } }) | undefined;
      if (!data || ans.output?.verdict === "failed" || !JOB_RE.test(data.job ?? "")) {
        throw new Error(data?.error?.message ?? ans.execution.error?.message ?? ans.execution.status);
      }
      const full = await loadDesign(data.job);
      // the pose the user has now, unless the request restores one of its own
      const later = queued.current as { s: StudioState } | null;
      const state = adopt(data.job, full, Object.keys(s.angles).length ? s.angles : which === good.current.design ? anglesRef.current : undefined);
      if (later) wanted.current = later.s;
      await show(data.job, full, state.angles);
      const secs = (performance.now() - t0) / 1000;
      setTimeline((tl) => [...tl, { at: new Date().toLocaleTimeString(), label, seconds: secs, job: data.job, ok: true, state }].slice(-40));
      if (record) {
        if (!history.current) history.current = new History(state);
        else history.current.push(state);
      }
      const lost = (full.added ?? []).filter((x) => x.status === "lost").map((x) => x.name);
      setStatus({ kind: "idle", text: `${t("studio.rebuilt")} · ${secs.toFixed(1)} s${lost.length ? ` · ${lost.join(", ")}: ${t("studio.mate_lost")}` : ""}` });
      force((n) => n + 1);
      return true;
    } catch (e) {
      wanted.current = good.current;
      setTimeline((tl) => [...tl, { at: new Date().toLocaleTimeString(), label, seconds: null, job: null, ok: false, state: null }].slice(-40));
      setStatus({ kind: "error", text: `${t("studio.failed")}: ${e instanceof Error ? e.message : String(e)}` });
      return false;
    } finally {
      r.current?.setMarker(null);
      inFlight.current = null;
      const q = queued.current;
      queued.current = null;
      if (q) void buildRef.current(q.s, q.label, q.record, q.quality);
    }
  }, [adopt, first, show, t]);
  buildRef.current = build;
  resultRef.current = result;
  anglesRef.current = angles;

  // the chat's jobs open in the studio that is already there, as one more step of its history
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      if (initialJob && JOB_RE.test(initialJob)) {
        try {
          setStatus({ kind: "busy", text: t("studio.loading") });
          const full = await loadDesign(initialJob);
          if (cancelled) return;
          setLimited(null);
          const state = adopt(initialJob, full, history.current && full.design === good.current.design ? anglesRef.current : undefined);
          await show(initialJob, full, state.angles);
          if (history.current) history.current.push(state);
          else history.current = new History(state);
          setTimeline((tl) => [...tl, { at: new Date().toLocaleTimeString(), label: asked ? `“${asked.slice(0, 60)}”` : t("studio.from_chat"), seconds: null, job: initialJob, ok: true, state }].slice(-40));
          setStatus({ kind: "idle", text: t("studio.from_chat") });
          if (motion) setOpening({ motion, ratio, payload, slower });
          return;
        } catch (e) {
          setStatus({ kind: "error", text: String(e) });
        }
      }
      if (!cancelled && !history.current) await build({ params: {}, angles: {}, parts: [] }, t("studio.build"));
    })();
    return () => {
      cancelled = true;
    };
    // run once per opened job
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialJob]);

  // ---- edits
  const [limited, setLimited] = useState<string | null>(null);
  const setParam = (name: string, v: number) => {
    const spec = result?.parameters.find((x) => x.name === name);
    if (!spec) return;
    const clamped = Math.min(spec.max, Math.max(spec.min, v));
    setDraft((d) => { const n = { ...d }; delete n[name]; return n; });
    setLimited(clamped === v ? null : `${spec.label}: ${t("studio.limited")} ${spec.min}–${spec.max} ${spec.unit} (${v} → ${clamped})`);
    if (clamped === wanted.current.params[name]) return;
    void build({ ...wanted.current, angles: {}, params: { ...wanted.current.params, [name]: clamped } }, `${spec.label} = ${clamped} ${spec.unit}`);
  };
  const commitParam = (name: string) => {
    const raw = draft[name];
    if (raw !== undefined && raw.trim() && Number.isFinite(Number(raw))) setParam(name, Number(raw));
    else setDraft((d) => { const n = { ...d }; delete n[name]; return n; });
  };
  const values = useMemo(() => Object.fromEntries((result?.parameters ?? []).map((x) => [x.name, x as DimensionValue])), [result]);

  const setJoint = (name: string, deg: number) => {
    if (!result) return;
    const a = clampAngles(result.joints, result.coupled_limits, { ...angles, [name]: deg });
    anglesRef.current = a;
    setAngles(a);
    if (!twinLive.current) pose(result, a); // else the servos of the twin go there
  };
  const commitJoints = () => {
    const s: StudioState = { ...good.current, angles: anglesRef.current };
    good.current = s;
    history.current?.push(s);
    force((n) => n + 1);
  };

  const [turned, setTurned] = useState(0);
  const applyState = async (s: StudioState | null, label: string) => {
    if (!s || !result) return;
    setTurned((n) => n + 1);
    setLimited(null);
    const key = (x: StudioState) => JSON.stringify([x.design ?? good.current.design, Object.entries(x.params).sort(), x.parts ?? []]);
    if (key(s) === key(good.current)) {
      const a = clampAngles(result.joints, result.coupled_limits, s.angles);
      setAngles(a);
      pose(result, a);
      good.current = { ...good.current, angles: a };
      wanted.current = good.current;
    } else {
      await build(s, label, false);
    }
    force((n) => n + 1);
  };
  /** Go back to a saved or earlier state as a new step, so undo returns to where you were. */
  const restore = (s: StudioState, label: string) => {
    history.current?.push(s);
    void applyState(s, `${t("studio.restore")}: ${label}`);
  };

  const undo = () => void applyState(history.current?.undo() ?? null, t("studio.undo"));
  const redo = () => void applyState(history.current?.redo() ?? null, t("studio.redo"));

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

  // ---- library parts (Directive #5 item C): drag in, mate flush to a face, BOM and mass update
  useEffect(() => {
    let off = false;
    const tmr = setTimeout(() => {
      void api
        .post<ToolAnswer>("/forge/design", { action: "library", query: libQuery, family: libFamily || null })
        .then((ans) => {
          const d = ans.output?.data as { parts?: LibPart[]; families?: Record<string, number> } | undefined;
          if (off || !d) return;
          setLib(d.parts ?? []);
          for (const x of d.parts ?? []) catalogue.current.set(x.id, x);
          if (d.families) setLibFamilies(d.families);
        })
        .catch(() => undefined);
    }, 250);
    return () => {
      off = true;
      clearTimeout(tmr);
    };
  }, [libQuery, libFamily]);

  const setParts = (parts: AddedSpec[], label: string) => void build({ ...wanted.current, angles: {}, parts }, label);

  const addPart = (part: LibPart, target: BrepPick | null) => {
    const parts = wanted.current.parts ?? [];
    const mate = mateFromPick(target, part.family);
    if (target) r.current?.setMarker(target.point);
    const where = mate ? `${t(mate.kind === "axis" ? "studio.mate_axis" : "studio.mate_face")} ${mate.host}` : target ? t("studio.mate_curved") : t("studio.mate_ground");
    setParts([...parts, { key: newKey(part.id, parts), component: part.id, length: null, mate }], `+ ${part.name} — ${where}`);
  };

  /** Change one added part (its length, or how it sits on its mate). */
  const editPart = (key: string, over: { length?: number; mate?: Partial<MateSpec> }, label: string) => {
    const parts = (wanted.current.parts ?? []).map((p) => (p.key !== key ? p : {
      ...p, length: over.length ?? p.length, mate: p.mate && over.mate ? { ...p.mate, ...over.mate } : p.mate,
    }));
    setParts(parts, label);
  };

  const removePart = (key: string) => {
    const gone = added.find((p) => p.key === key);
    setParts((wanted.current.parts ?? []).filter((p) => p.key !== key), `− ${gone?.name ?? key}`);
  };

  /** Build once more with a STEP file and save it (skipped in normal rebuilds to keep them fast). */
  const exportStep = async () => {
    setStatus({ kind: "busy", text: t("studio.step_building") });
    try {
      const st = good.current;
      const ans = await api.post<ToolAnswer>("/forge/design", { action: "build", design, params: st.params, added: st.parts ?? [], quality: "draft", step: true });
      const d = ans.output?.data as { job?: string; files?: Record<string, string>; error?: { message: string } } | undefined;
      if (!d?.job || !d.files?.step) throw new Error(d?.error?.message ?? ans.execution.status);
      saveBlob(await artifact(d.job, d.files.step), d.files.step);
      setStatus({ kind: "idle", text: `${t("studio.exported")}: ${d.files.step}` });
    } catch (e) {
      setStatus({ kind: "error", text: `${t("studio.failed")}: ${e instanceof Error ? e.message : String(e)}` });
    }
  };

  const onDrop = (ev: React.DragEvent) => {
    ev.preventDefault();
    const id = ev.dataTransfer.getData("text/x-vector-part");
    const part = lib.find((p) => p.id === id);
    const rr = r.current;
    if (!part || !rr) return;
    const hit = rr.pick(ev.clientX, ev.clientY);
    const face = hit ? rr.pickBrep(hit, "face") : null;
    rr.clearOverlay();
    addPart(part, face);
  };

  // ---- the physics twin of exactly this build (forge writes <design>_twin.json per build)
  const twinName = result?.files.twin;
  useEffect(() => {
    if (!twin || !job || !twinName) return;
    let live = true;
    void artifact(job, twinName)
      .then((b) => { if (live) setTwinFile(JSON.parse(new TextDecoder().decode(b)) as TwinModelFile); })
      .catch(() => { if (live) setTwinFile(null); });
    return () => { live = false; };
  }, [twin, job, twinName]);
  const carries = result?.design === "arm6"; // the only design with a cup
  const twinDesign = useMemo<TwinDesign | undefined>(() => {
    if (!twinFile || !result) return undefined;
    return {
      label: `${result.name} (${t("studio.twin_this")})`,
      model: withPayload(withGearbox(twinFile.model, gearRatio, gearEff, twinFile.links), carries ? load : 0),
      study: keys.length >= 2 ? { keys: sortKeys(keys).map((k) => ({ ...k, angles: clampAngles(result.joints, [], k.angles) })), at: (tt: number) => clampAngles(result.joints, [], sample(keys, tt).angles) } : undefined,
    };
  }, [twinFile, result, gearRatio, gearEff, load, carries, keys, t]);
  // the twin drives the detailed model: MuJoCo's joint angles, straight to the renderer
  const onTwin = useCallback((q: Record<string, number> | null) => {
    const res = resultRef.current;
    twinLive.current = q !== null;
    if (res) pose(res, q ? { ...anglesRef.current, ...q } : anglesRef.current);
  }, [pose]);
  useEffect(() => {
    if (!twin && resultRef.current) pose(resultRef.current, anglesRef.current);
  }, [twin, pose]);

  // ---- motion studies (Directive #5 item E): keyframes, play, animated explode, video export
  const applyFrame = (pose_: { angles: Record<string, number>; explode: number }) => {
    const res = resultRef.current;
    if (!res) return;
    const a = clampAngles(res.joints, res.coupled_limits, { ...anglesRef.current, ...pose_.angles });
    anglesRef.current = a;
    setAngles(a);
    pose(res, a);
    setExplode(pose_.explode);
    // a rebuild (full detail, a new size) keeps the pose of the study
    const now: StudioState = { ...good.current, angles: a };
    if (wanted.current === good.current) wanted.current = now;
    good.current = now;
  };

  const stopPlay = () => {
    const p = playing.current;
    if (!p) return;
    cancelAnimationFrame(p.raf);
    playing.current = null;
    setPlayT(null);
  };

  const play = () => {
    if (!keys.length || playing.current) return;
    const total = duration(keys);
    const t0 = performance.now();
    const step = () => {
      const el = (performance.now() - t0) / 1000;
      applyFrame(sample(keys, Math.min(el, total)));
      setPlayT(el);
      if (el >= total) {
        stopPlay();
        return;
      }
      playing.current!.raf = requestAnimationFrame(step);
    };
    playing.current = { raf: requestAnimationFrame(step) };
  };

  // a run of the whole chain opens with its motion, playing or as the twin's task
  const [opening, setOpening] = useState<{ motion: string; ratio?: number; payload?: number; slower?: number } | null>(null);
  useEffect(() => {
    const m = opening && result?.motions?.find((x) => x.name === opening.motion);
    if (!m) return;
    if (!keys.length) { readyMade(m.keys.map((k) => ({ ...k, t: k.t * (opening.slower ?? 1) }))); return; } // set first: it is played once it is there
    setOpening(null);
    if (opening.ratio) { setGearRatio(opening.ratio); setLoad(opening.payload ?? 0); setTwin(true); } else play();
  }, [opening, result, keys]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => stopPlay(), []); // eslint-disable-line react-hooks/exhaustive-deps

  // frame-exact export: pose and draw every frame of the study, then encode (MP4 or GIF)
  const readyMade = (motion: { t: number; angles: Record<string, number> }[]) => {
    const res = resultRef.current, rr = r.current;
    if (!res) return;
    const keep = { ...anglesRef.current };
    const at = (a: Record<string, number>) => () => pose(res, clampAngles(res.joints, res.coupled_limits, a));
    rr?.roomFor([...motion.map((k) => at({ ...keep, ...k.angles })), at(keep)]);
    setKeys(motion.map((k) => ({ ...k, explode: 0 })));
  };

  const exportStudy = async (format: "mp4" | "gif") => {
    const res = resultRef.current, rr = r.current;
    if (!res || !rr || !keys.length || busy) return;
    stopPlay();
    const keep = { ...anglesRef.current }, keepExplode = explode;
    const fps = format === "gif" ? 15 : 30;
    const times = frameTimes(duration(keys), fps);
    setStatus({ kind: "busy", text: t("studio.exporting") });
    const draw = (_i: number, tt: number) => {
      const f = sample(keys, tt);
      pose(res, clampAngles(res.joints, res.coupled_limits, { ...keep, ...f.angles }));
      rr.setExplode(f.explode);
      return rr.renderNow();
    };
    try {
      const src = format === "mp4" ? { width: 1920, height: 1080 } : { width: 960, height: 540 };
      rr.film(src); // full HD, whatever the size of the window
      const progress = (done: number, total: number) => setStatus({ kind: "busy", text: `${t("studio.exporting")} ${done}/${total}` });
      const out = format === "gif" ? await exportGif(times, draw, src, fps, 640, progress) : await exportMp4(times, draw, src, fps, 1920, progress);
      saveBlob(await out.blob.arrayBuffer(), `${design}-motion.${out.ext}`);
      const info = `${out.ext.toUpperCase()} · ${out.frames} ${t("studio.frames")} · ${out.width}×${out.height} · ${out.codec} · ${(out.blob.size / 1024).toFixed(0)} KB`;
      setExportInfo(info);
      setStatus({ kind: "idle", text: `${t("studio.exported")}: ${info}` });
    } catch (e) {
      setStatus({ kind: "error", text: `${t("studio.failed")}: ${e instanceof Error ? e.message : String(e)}` });
    } finally {
      rr.film(null);
      pose(res, keep);
      rr.setExplode(keepExplode);
    }
  };

  const distance = points.length === 2 ? points[0]!.distanceTo(points[1]!) : null;
  const nodesByLink = useMemo(() => {
    const m = new Map<string, string[]>();
    for (const [n, l] of nodesOf.current) m.set(l, [...(m.get(l) ?? []), n]);
    return m;
    // recomputed after every load: the node map is filled by show(), after the result is set
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result, loaded]);
  const selInfo = useMemo(() => {
    if (!selected || !r.current) return null;
    return r.current.nodeList().find((n) => n.name === selected) ?? null;
  }, [selected]);
  const busy = status.kind === "busy";
  // the same remote control as every view, plus what only the studio can do
  const remoteNow = useRef({ undo, redo, play: () => {}, pause: stopPlay });
  remoteNow.current = {
    undo, redo, pause: stopPlay,
    play: () => {
      if (keys.length) return play();
      const m = result?.motions?.[0];
      if (m) setOpening({ motion: m.name }); // the design's own first motion
    },
  };
  const canPlay = keys.length > 0 || !!result?.motions?.length;
  useEffect(() => viewers.register({
    explode: setExplode, undo: () => remoteNow.current.undo(), redo: () => remoteNow.current.redo(),
    ...(canPlay ? { play: () => remoteNow.current.play(), pause: () => remoteNow.current.pause() } : {}),
  }), [canPlay]);
  const h = history.current;
  const openHolo = async () => {
    if (!job || !result) return;
    stopPlay();
    try {
      setHolo({ glb: await artifact(job, result.files.glb ?? `${result.design}.glb`), linkOf: new Map(nodesOf.current), result, angles: { ...anglesRef.current } });
    } catch (e) {
      setStatus({ kind: "error", text: `${t("studio.failed")}: ${e instanceof Error ? e.message : String(e)}` });
    }
  };

  return (
    <section className="vx-ms vx-studio" role="dialog" aria-label={t("studio.title")} data-testid="studio" dir={lang === "ar" ? "rtl" : "ltr"}>
      {holo && <Suspense fallback={null}><HoloStage {...holo} onClose={() => setHolo(null)} /></Suspense>}
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("studio.title")}</h2>
        <span className="vx-ms-note" data-testid="studio-name">{lang === "ar" ? t(`studio.design.${design}` as MessageKey) : (result?.name ?? design)}</span>
        <select className="vx-studio-pick" value={design} disabled={busy} aria-label={t("studio.design")} data-testid="studio-design" onChange={(e) => void build({ design: e.target.value, params: {}, angles: {}, parts: [] }, t(`studio.design.${e.target.value}` as MessageKey))}>
          {DESIGNS.map((d) => <option key={d} value={d}>{t(`studio.design.${d}` as MessageKey)}</option>)}
        </select>
        <div className="vx-studio-bar">
          <button type="button" disabled={!h?.canUndo || busy} onClick={undo} data-testid="studio-undo" title="Ctrl+Z">↶ {t("studio.undo")}</button>
          <button type="button" disabled={!h?.canRedo || busy} onClick={redo} data-testid="studio-redo" title="Ctrl+Shift+Z">↷ {t("studio.redo")}</button>
          {job && result && (
            <>
              <button type="button" onClick={() => void artifact(job, result.files.glb ?? "").then((b) => saveBlob(b, result.files.glb ?? "model.glb"))}>{t("studio.download_glb")}</button>
              <button type="button" disabled={busy} data-testid="studio-full" title={t("studio.full_hint")} onClick={() => void build(good.current, t("studio.full"), false, "standard")}>{t("studio.full")}</button>
              <button type="button" disabled={busy} data-testid="studio-holo" title={t("studio.holo.open_hint")} onClick={() => void openHolo()}>{t("studio.holo.open")}</button>
              <button type="button" disabled={busy} data-testid="studio-step" onClick={() => void exportStep()}>{t("studio.download_step")}</button>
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
              <span className="vx-studio-kind">{say(f.kind, lang)}</span> {say(f.name, lang)}
              <small> {Object.entries(f.dims).map(([k, v], i) => {
                const spec = f.drives?.[k] ? values[f.drives[k]!] : undefined;
                return (
                  <span key={k}>{i ? " · " : ""}{spec
                    ? <EditableValue className="vx-studio-dimlink" text={`${say(k, lang)} ${v}`} value={spec.value} spec={spec} testId={`feature-${f.name}-${k}`} report onCommit={(x) => setParam(f.drives![k]!, x)} />
                    : `${say(k, lang)} ${v}`}</span>
                );
              })}</small>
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

        <h3>{t("studio.lib_title")}</h3>
        <div className="vx-studio-lib" data-testid="studio-library">
          <div className="vx-studio-row">
            <input type="search" placeholder={t("studio.lib_search")} value={libQuery} maxLength={60} data-testid="studio-lib-search" onChange={(e) => setLibQuery(e.target.value)} />
            <select value={libFamily} data-testid="studio-lib-family" onChange={(e) => setLibFamily(e.target.value)}>
              <option value="">{t("studio.lib_all")}</option>
              {Object.entries(libFamilies).map(([f, n]) => <option key={f} value={f}>{f} ({n})</option>)}
            </select>
          </div>
          <p className="vx-ms-dim" data-testid="studio-lib-count">{lib.length} {t("studio.of")} {Object.values(libFamilies).reduce((a, n) => a + n, 0)} · {t("studio.lib_hint")}</p>
          <ul className="vx-studio-libparts">
            {lib.map((p) => (
              <li
                key={p.id}
                draggable
                data-testid={`lib-${p.id}`}
                onDragStart={(e) => { e.dataTransfer.setData("text/x-vector-part", p.id); e.dataTransfer.effectAllowed = "copy"; }}
                title={Object.entries(p.dims_mm).map(([k, v]) => `${k} ${v}`).join(" · ")}
              >
                <span className="vx-studio-kind">{p.family}</span>
                <span className="vx-studio-libname">{p.name}</span>
                <small>{p.mass_g !== null ? `${p.mass_g} g` : ""}</small>
                <button type="button" disabled={!result} data-testid={`lib-add-${p.id}`} onClick={() => addPart(p, brep)}>{t("studio.lib_add")}</button>
              </li>
            ))}
          </ul>
        </div>
        {added.length > 0 && (
          <>
            <h3>{t("studio.added")}</h3>
            <ul className="vx-studio-added" data-testid="studio-added">
              {added.map((p) => {
                const lib_ = catalogue.current.get(p.component);
                const where = p.status === "mated" ? `${t(p.mate?.kind === "axis" ? "studio.mate_axis" : "studio.mate_face")} ${p.mate?.host}` : p.status === "lost" ? t("studio.mate_lost") : t("studio.mate_ground");
                return (
                  <li key={p.key} data-status={p.status} data-testid={`added-${p.key}`}>
                    <div className="vx-studio-row">
                      <span><strong>{p.name}</strong> <small>{where} · {p.link}</small></span>
                      <button type="button" onClick={() => removePart(p.key)}>{t("studio.remove")}</button>
                    </div>
                    <div className="vx-studio-row">
                      {lib_?.params?.includes("length") && (
                        <label>{t("studio.length")} <EditableValue className="vx-studio-dimlink" text={`${p.length ?? lib_.dims_mm.length ?? "?"} mm`} value={Number(p.length ?? lib_.dims_mm.length ?? 8)} spec={{ value: 0, min: 2, max: 200, unit: "mm", label: `${p.name} ${t("studio.length")}` }} testId={`added-length-${p.key}`} onCommit={(v) => editPart(p.key, { length: v }, `${p.name}: ${v} mm`)} /></label>
                      )}
                      {p.mate && p.status === "mated" && (
                        <>
                          <button type="button" onClick={() => editPart(p.key, { mate: { flip: !p.mate!.flip } }, `${p.name}: ${t("studio.flip")}`)} data-testid={`added-flip-${p.key}`}>{t("studio.flip")}</button>
                          <button type="button" onClick={() => editPart(p.key, { mate: { spin: ((p.mate!.spin ?? 0) + 90) % 360 } }, `${p.name}: +90°`)}>+90°</button>
                          <label>{t("studio.depth")} <EditableValue className="vx-studio-dimlink" text={`${p.mate.depth ?? 0} mm`} value={p.mate.depth ?? 0} spec={{ value: 0, min: -500, max: 500, unit: "mm", label: `${p.name} ${t("studio.depth")}` }} onCommit={(v) => editPart(p.key, { mate: { depth: v } }, `${p.name}: ${t("studio.depth")} ${v} mm`)} /></label>
                        </>
                      )}
                    </div>
                    {p.overlaps.map((o) => <small key={o.with} className="vx-studio-overlap">⚠ {t("studio.overlaps")} {o.with}{o.volume_mm3 !== null ? ` (${o.volume_mm3} mm³)` : ""}</small>)}
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </aside>

      <main className="vx-ms-main vx-studio-main">
        <div className="vx-studio-view" ref={host} data-testid="studio-view" onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; }} onDrop={onDrop}>
          <div className="vx-studio-hud">
            <span data-testid="studio-fps">{fps} {t("studio.fps")}</span>
            {lightMode && <span data-testid="studio-light">{t("studio.light")}</span>}
            {result && <span>{result.counts.triangles?.toLocaleString()} {t("studio.triangles")}</span>}
            {measure && <span>{t("studio.measure_hint")}</span>}
            {distance !== null && <span data-testid="studio-distance">{t("studio.distance")} {distance.toFixed(2)} mm</span>}
          </div>
          {result && (
            <DimensionLayer
              renderer={ready} dims={showDims && explode === 0 && playT === null ? result.dimensions ?? NO_DIMS : NO_DIMS} values={values}
              matrices={() => linkMatrices(result.links, result.joints, shown.current, result.struts, result.feet)} onCommit={setParam} points={measure ? points : NO_POINTS}
            />
          )}
          {limited && <p className="vx-studio-status vx-studio-error vx-studio-limited" role="status" dir="ltr" data-testid="studio-limited">{limited}</p>}
          {status.text && <p className={`vx-studio-status vx-studio-${status.kind}`} role="status" data-testid="studio-status">{status.text}</p>}
        </div>
        {chat && <StudioAsk chat={chat} model={() => ({ design, params: wanted.current.params, added: wanted.current.parts ?? [] })} undo={undo} turned={turned} />}
        <div className="vx-studio-tools" aria-label={t("studio.tools")}>
          <label>{t("studio.select_mode")}
            <select value={selMode} data-testid="studio-select-mode" onChange={(e) => setSelMode(e.target.value as SelectMode)}>
              {(["part", "face", "edge"] as const).map((m) => <option key={m} value={m}>{t(`studio.mode.${m}` as MessageKey)}</option>)}
            </select>
          </label>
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
          {section && <button type="button" aria-pressed={flip} data-testid="studio-flip" onClick={() => setFlip((x) => !x)}>{t("studio.section_flip")}</button>}
          <label>{t("studio.explode")}
            <input type="range" min={0} max={1.5} step={0.01} value={explode} data-testid="studio-explode" onChange={(e) => setExplode(Number(e.target.value))} />
          </label>
          <label>{t("studio.look")}
            <select value={opts.look} onChange={(e) => setOpts((o) => ({ ...o, look: e.target.value as Look }))}>
              {(["studio", "clay", "hologram"] as const).map((l) => <option key={l} value={l}>{t(`studio.look.${l}` as MessageKey)}</option>)}
            </select>
          </label>
          <label className="vx-studio-check">
            <input type="checkbox" checked={showDims} data-testid="studio-show-dims" onChange={(e) => setShowDims(e.target.checked)} />
            {t("studio.dimensions")}
          </label>
          {(["edges", "shadows", "ao", "bloom", "dof"] as const).map((k) => (
            <label key={k} className="vx-studio-check">
              <input type="checkbox" checked={opts[k]} onChange={(e) => setOpts((o) => ({ ...o, [k]: e.target.checked }))} />
              {t(`studio.${k}` as MessageKey)}
            </label>
          ))}
          <button type="button" data-testid="studio-speed" title={t("studio.speed_note")} disabled={!result || busy || speed === "…"} onClick={() => {
            setSpeed("…");
            void r.current?.benchmark().then((m) => setSpeed(`1920 × 1080 · ${result?.counts.triangles?.toLocaleString()} ${t("studio.triangles")} · ${m.fps} ${t("studio.fps")} · ${t("studio.speed_result")} ${m.p95} ms`), () => setSpeed(t("studio.speed_failed")));
          }}>{t("studio.speed")}</button>
          {speed && <span data-testid="studio-speed-result" dir="ltr">{speed}</span>}
        </div>
        <div className="vx-studio-timeline" aria-label={t("studio.timeline")} data-testid="studio-timeline">
          <strong>{t("studio.timeline")}</strong>
          {timeline.map((e, i) => (
            <button key={i} type="button" className="vx-studio-tick" data-ok={e.ok} disabled={!e.state || busy} title={e.state ? `${t("studio.restore")} · ${e.job ?? ""}` : ""} onClick={() => e.state && restore(e.state, e.label)}>
              {e.at} · {e.label}{e.seconds !== null ? ` · ${e.seconds.toFixed(1)} s` : ""}
            </button>
          ))}
        </div>
      </main>

      <aside className="vx-ms-verify vx-studio-right">
        <h3>{t("studio.parameters")}</h3>
        <p className="vx-ms-dim">{t("studio.chat_note")}</p>
        <div data-testid="studio-params">
          {result?.parameters.map((p) => (
            <label key={p.name} className="vx-studio-param">
              <span>{say(p.label, lang)}</span>
              <input
                type="number"
                min={p.min}
                max={p.max}
                step={p.unit === "" ? 1 : 1}
                data-testid={`param-${p.name}`}
                value={draft[p.name] ?? String(params[p.name] ?? p.value)}
                onChange={(e) => setDraft((d) => ({ ...d, [p.name]: e.target.value }))}
                onKeyDown={(e) => { if (e.key === "Enter") commitParam(p.name); }}
                onBlur={() => commitParam(p.name)}
              />
              <small>{say(p.unit, lang)} <bdi>[{p.min}–{p.max}]</bdi></small>
            </label>
          ))}
        </div>

        <h3>{t("studio.joints")}</h3>
        <div data-testid="studio-joints">
          {settable(result?.joints ?? []).map((j) => (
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
            <button type="button" onClick={() => { const a = clampAngles(result.joints, result.coupled_limits, {}); anglesRef.current = a; setAngles(a); pose(result, a); commitJoints(); }}>{t("studio.home_pose")}</button>
          )}
        </div>

        <h3>{t("studio.light.title")}</h3>
        <LightPanel s={light} set={setLight} radius={ready?.modelRadius ?? 200} selected={selected} />

        <h3>{t("studio.versions")}</h3>
        <div className="vx-studio-row">
          <input type="text" placeholder={t("studio.version_name")} value={versionName} maxLength={60} data-testid="studio-version-name" onChange={(e) => setVersionName(e.target.value)} />
          <button type="button" disabled={!result} data-testid="studio-save-version" onClick={() => { setVersions(saveVersion(design, { name: versionName, at: new Date().toISOString(), job, state: good.current })); setVersionName(""); }}>{t("studio.save_version")}</button>
        </div>
        <ul className="vx-studio-versions" data-testid="studio-versions">
          {versions.map((v) => (
            <li key={v.name}>
              <strong>{v.name}</strong> <small>{v.at.slice(0, 16).replace("T", " ")}</small>
              <button type="button" disabled={busy} data-testid={`restore-${v.name}`} onClick={() => restore(v.state, v.name)}>{t("studio.restore")}</button>
            </li>
          ))}
        </ul>

        {brep && (
          <>
            <h3>{brep.mode === "face" ? t("studio.face") : t("studio.edge")} — {brep.node}</h3>
            <dl className="vx-studio-dl" data-testid="studio-brep">
              <dt>{t("studio.face")}</dt><dd>{brep.face.kind === "planar" ? t("studio.planar") : t("studio.curved")} · {brep.face.triangles} △</dd>
              <dt>{t("studio.area")}</dt><dd data-testid="studio-brep-area">{brep.face.area_mm2.toFixed(1)} mm²</dd>
              {brep.face.normal && (<><dt>{t("studio.normal")}</dt><dd>({brep.face.normal.map((x) => x.toFixed(2)).join(", ")})</dd></>)}
              <dt>{t("studio.centroid")}</dt><dd>({brep.face.centroid.map((x) => x.toFixed(1)).join(", ")}) mm</dd>
              {brep.edge && (
                <>
                  <dt>{t("studio.length")}</dt><dd data-testid="studio-brep-length">{brep.edge.length_mm.toFixed(2)} mm · {brep.edge.closed ? t("studio.closed_loop") : t("studio.open_chain")}</dd>
                  {brep.edge.circle && (<><dt>{t("studio.diameter")}</dt><dd data-testid="studio-brep-diameter">Ø {brep.edge.circle.diameter_mm.toFixed(2)} mm</dd></>)}
                </>
              )}
            </dl>
          </>
        )}

        <h3>{t("studio.motion_study")}</h3>
        <div className="vx-studio-motion" data-testid="studio-motion">
          <div className="vx-studio-row">
            <button type="button" disabled={!result || playT !== null} data-testid="studio-add-key" onClick={() => setKeys((k) => [...k, { t: k.length ? duration(k) + 2 : 0, angles: { ...angles }, explode }])}>{t("studio.add_key")}</button>
            <button type="button" disabled={!result || playT !== null} data-testid="studio-study-explode" onClick={() => setKeys(explodeStudy(angles))}>{t("studio.study_explode")}</button>
            <button type="button" disabled={!result || playT !== null} data-testid="studio-study-sweep" onClick={() => result && setKeys(jointSweepStudy(settable(result.joints)))}>{t("studio.study_sweep")}</button>
            {result?.motions?.map((m) => (
              <button key={m.name} type="button" disabled={playT !== null} data-testid={`studio-study-${m.name}`} onClick={() => readyMade(m.keys)}>{t(`studio.motion.${m.name}` as MessageKey)}</button>
            ))}
          </div>
          <div className="vx-studio-row">
            {playT === null ? (
              <>
                <button type="button" disabled={!keys.length} data-testid="studio-play" onClick={play}>▶ {t("studio.play")}</button>
                <button type="button" disabled={!keys.length || busy} data-testid="studio-export-mp4" onClick={() => void exportStudy("mp4")}>{t("studio.export_mp4")}</button>
                <button type="button" disabled={!keys.length || busy} data-testid="studio-export-gif" onClick={() => void exportStudy("gif")}>{t("studio.export_gif")}</button>
              </>
            ) : (
              <button type="button" data-testid="studio-stop" onClick={stopPlay}>■ {t("studio.stop")}</button>
            )}
            <button type="button" disabled={!keys.length || playT !== null} onClick={() => setKeys([])}>{t("studio.clear_keys")}</button>
          </div>
          <div className="vx-studio-row">
            <input type="range" min={0} max={Math.max(duration(keys), 0.1)} step={0.05} disabled={!keys.length || playT !== null} value={playT ?? scrubT} aria-label={t("studio.scrub")} data-testid="studio-scrub" onChange={(e) => { const v = Number(e.target.value); setScrubT(v); applyFrame(sample(keys, v)); }} />
            {exportInfo && <small data-testid="studio-export-info">{exportInfo}</small>}
            <small data-testid="studio-keys">{keys.length} {t("studio.keys")} · {duration(keys).toFixed(1)} s{playT !== null ? ` · ${Math.min(playT, duration(keys)).toFixed(1)} s` : ""}</small>
          </div>
        </div>

        <h3>{t("studio.physics")}</h3>
        <button type="button" aria-pressed={twin} data-testid="studio-physics" onClick={() => setTwin((v) => !v)}>{t("studio.physics")}</button>
        {twin && (
          <div className="vx-studio-twin" data-testid="studio-twin">
            <p className="vx-ms-dim">{t("studio.physics_note")}</p>
            {twinFile && (
              <>
                <div className="vx-studio-row" data-testid="studio-gearbox">
                  <label>{t("studio.gear_ratio")} <input type="number" min={1} max={500} step={1} value={gearRatio} onChange={(e) => setGearRatio(Math.min(500, Math.max(1, Number(e.target.value) || 1)))} data-testid="studio-gear-ratio" /></label>
                  <label>{t("studio.gear_eff")} <input type="number" min={0.3} max={1} step={0.05} value={gearEff} onChange={(e) => setGearEff(Math.min(1, Math.max(0.3, Number(e.target.value) || 0.8)))} data-testid="studio-gear-eff" /></label>
                  {carries && <label>{t("studio.payload")} <input type="number" min={0} max={5} step={0.1} value={load} onChange={(e) => setLoad(Math.min(5, Math.max(0, Number(e.target.value) || 0)))} data-testid="studio-payload" /></label>}
                </div>
                <small className="vx-ms-dim" data-testid="studio-twin-basis">
                  {twinFile.links.reduce((a, l) => a + l.mass_kg, 0).toFixed(3)} kg{carries && load > 0 ? ` + ${load} kg` : ""} · {twinFile.links.length} {t("studio.links")} · {t("studio.gear_assumed")} · {twinFile.basis}
                </small>
              </>
            )}
            <Suspense fallback={<p className="vx-ms-dim">{t("studio.loading")}</p>}>
              {twinDesign ? <TwinPanel design={twinDesign} auto goal={playT === null ? angles : undefined} onPose={onTwin} /> : <p className="vx-ms-dim">{t("studio.loading")}</p>}
            </Suspense>
          </div>
        )}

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
              {Object.entries(result.counts).map(([k, v]) => (<span key={k} style={{ display: "contents" }}><dt>{say(k, lang)}</dt><dd>{v.toLocaleString()}</dd></span>))}
              <dt>{t("studio.mass")}</dt><dd data-testid="studio-mass-total">{(result.mass_g / 1000).toFixed(2)} kg</dd>
              {added.length > 0 && (<><dt>{t("studio.added")}</dt><dd>{added.length}</dd></>)}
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
                  <tr key={`${b.item}-${i}`} data-added={added.some((x) => b.item.startsWith(x.name)) || undefined}><td>{b.qty}×</td><td>{b.item}</td><td>{b.material ?? b.kind ?? ""}</td><td>{b.unit_mass_g !== undefined ? `${Number(b.unit_mass_g).toFixed(1)} g` : ""}</td></tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </aside>
    </section>
  );
}
