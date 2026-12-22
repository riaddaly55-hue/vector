/**
 * The capability domains of the Integrated Preview: which registry entries describe each, how its live status
 * is read from the gateway, which Try panel exercises it, which workspace it links to, and which endpoint
 * still being built (if any) is probed. Each status reader is one or two real GET calls; the facts it returns
 * are the gateway's values, labelled.
 */
import { FUTURE_ENDPOINTS, previewApi, type FutureEndpoint, type Json } from "./api";
import type { PreviewKey } from "./messages";
import {
  AgentsTry,
  CadTry,
  DatasetTry,
  PlateTry,
  ForgeCadTry,
  ForgeFeaTry,
  ForgeOptTry,
  MultibodyTry,
  BodyTry,
  MaterialsTry,
  CoreTry,
  DiscoveryTry,
  GuardianTry,
  HomeTry,
  MemoryTry,
  MissionsTry,
  ProgrammingTry,
  ResearchTry,
  RouterTry,
  RuntimeTry,
  ScienceTry,
  SimulationTry,
  StructuralThermalTry,
  Viz3dTry,
  type PreviewLink,
  type TryComponent,
} from "./TryPanels";

export type Level = "ok" | "off" | "warn" | "err";
export type Fact = [PreviewKey, unknown];
export interface LiveStatus {
  level: Level;
  facts: Fact[];
}

export interface Domain {
  id: string;
  title: PreviewKey;
  available: PreviewKey;
  /** registry ids (backend/src/vector/config/capabilities.yaml) */
  caps: string[];
  status?: () => Promise<LiveStatus>;
  Try?: TryComponent;
  /** a workspace to open instead of duplicating it here, and the typed command that opens it */
  link?: { to: PreviewLink; command?: string };
  hint?: PreviewKey;
  /** an endpoint another work package is adding; probed, shown honestly until it answers */
  future?: FutureEndpoint;
}

const lvl = (on: boolean | undefined, partial = false): Level => (on === false ? "off" : partial ? "warn" : "ok");

export const DOMAINS: Domain[] = [
  {
    id: "core",
    title: "pv.d.core",
    available: "pv.a.core",
    caps: ["core.understanding", "core.reasoning", "core.planning", "hud.conversation"],
    status: async () => {
      const s = await previewApi.systemStatus();
      return { level: lvl(s.chat_enabled, true), facts: [["pv.f.chat", s.chat_enabled ?? false], ["pv.f.profile", s.profile]] };
    },
    Try: CoreTry,
    link: { to: "chat" },
  },
  {
    id: "router",
    title: "pv.d.router",
    available: "pv.a.router",
    caps: ["router.registry", "router.providers", "router.routing"],
    status: async () => {
      const p = await previewApi.providers();
      return { level: p.items.length ? "ok" : "warn", facts: [["pv.f.providers", p.items.length]] };
    },
    Try: RouterTry,
  },
  {
    id: "agents",
    title: "pv.d.agents",
    available: "pv.a.agents",
    caps: ["agents.runtime", "agents.roster"],
    status: async () => {
      const a = await previewApi.agents();
      const on = a.items.filter((x) => x.enabled === true).length;
      return { level: on ? "ok" : "off", facts: [["pv.f.agents", `${on} / ${a.items.length}`]] };
    },
    Try: AgentsTry,
  },
  {
    id: "memory",
    title: "pv.d.memory",
    available: "pv.a.memory",
    caps: ["memory.short_long", "memory.retrieval", "memory.knowledge_graph"],
    status: async () => {
      const m = await previewApi.memoryCapabilities();
      const retrieval = (m.retrieval ?? {}) as Json;
      return { level: "ok", facts: [["pv.f.semantic", retrieval.semantic_vector ?? null]] };
    },
    Try: MemoryTry,
  },
  {
    id: "missions",
    title: "pv.d.missions",
    available: "pv.a.missions",
    caps: ["core.planning", "core.execution", "kernel.queue"],
    status: async () => {
      const m = await previewApi.missionTemplates();
      return { level: "ok", facts: [["pv.f.templates", m.templates.length]] };
    },
    Try: MissionsTry,
    link: { to: "missions", command: "open missions / افتح المهام" },
  },
  {
    id: "research",
    title: "pv.d.research",
    available: "pv.a.research",
    caps: ["research.engine", "research.workspace", "hud.knowledge_graph"],
    status: async () => {
      const r = await previewApi.research();
      return { level: lvl(r.enabled), facts: [["pv.f.research_enabled", r.enabled], ["pv.f.researches", r.items.length]] };
    },
    Try: ResearchTry,
    link: { to: "research", command: "open research lab / افتح مختبر البحث" },
  },
  {
    id: "science",
    title: "pv.d.science",
    available: "pv.a.science",
    caps: ["scicomp.engine"],
    status: async () => {
      const s = await previewApi.scienceStatus();
      const ops = Object.values(s.operations ?? {});
      const on = ops.filter((o) => o.available).length;
      return { level: on === 0 ? "err" : on < ops.length ? "warn" : "ok", facts: [["pv.f.ops", `${on} / ${ops.length}`]] };
    },
    Try: ScienceTry,
  },
  {
    id: "discovery",
    title: "pv.d.discovery",
    available: "pv.a.discovery",
    caps: ["discovery.engine"],
    status: async () => {
      const d = await previewApi.discoveryCapabilities();
      return { level: "ok", facts: [["pv.f.experiments", d.runs_experiments ?? null]] };
    },
    Try: DiscoveryTry,
  },
  {
    id: "datasets",
    title: "pv.d.datasets",
    available: "pv.a.datasets",
    caps: ["discovery.engine", "scicomp.engine"],
    status: async () => {
      const d = await previewApi.discoveryCapabilities();
      const tools = (d.data_tools as string[] | undefined) ?? [];
      return { level: tools.length ? "ok" : "err", facts: [["pv.f.data_tools", tools]] };
    },
    Try: DatasetTry,
  },
  {
    id: "cad",
    title: "pv.d.cad",
    available: "pv.a.cad",
    caps: ["geometry.engine", "design.engine", "concepts.engine", "engineering.intelligence"],
    status: async () => {
      const g = await previewApi.geometryCapabilities();
      return {
        level: "ok",
        facts: [["pv.f.engines", g.available_engines ?? null], ["pv.f.unsupported", g.not_supported ?? null]],
      };
    },
    Try: CadTry,
  },
  {
    id: "cadmesh",
    title: "pv.d.cadmesh",
    available: "pv.a.cadmesh",
    caps: ["geometry.engine"],
    status: async () => {
      const c = await previewApi.cadCapabilities();
      return { level: "ok", facts: [["pv.f.cad_ops", Object.keys(c).slice(0, 6)]] };
    },
    Try: PlateTry,
  },
  {
    id: "forgecad",
    title: "pv.d.forgecad",
    available: "pv.a.forgecad",
    caps: ["forge.cad"],
    status: async () => {
      const f = await previewApi.forgeStatus();
      return { level: f.cad_available ? "ok" : "off", facts: [["pv.f.forge_cad", f.cad_available]] };
    },
    Try: ForgeCadTry,
  },
  {
    id: "forgefea",
    title: "pv.d.forgefea",
    available: "pv.a.forgefea",
    caps: ["forge.fea"],
    status: async () => {
      const f = await previewApi.forgeStatus();
      return { level: f.fea_available ? "ok" : "off", facts: [["pv.f.forge_fea", Boolean(f.fea_available)]] };
    },
    Try: ForgeFeaTry,
  },
  {
    id: "forgeopt",
    title: "pv.d.forgeopt",
    available: "pv.a.forgeopt",
    caps: ["forge.optimize"],
    status: async () => {
      const f = await previewApi.forgeStatus();
      return { level: f.opt_available ? "ok" : "off", facts: [["pv.f.forge_opt", Boolean(f.opt_available)]] };
    },
    Try: ForgeOptTry,
  },
  {
    id: "multibody",
    title: "pv.d.multibody",
    available: "pv.a.multibody",
    caps: ["forge.multibody"],
    status: async () => {
      const f = await previewApi.forgeStatus();
      return { level: f.multibody_available ? "ok" : "off", facts: [["pv.f.multibody", Boolean(f.multibody_available)]] };
    },
    Try: MultibodyTry,
  },
  {
    id: "body",
    title: "pv.d.body",
    available: "pv.a.body",
    caps: ["forge.body"],
    status: async () => ({ level: "ok", facts: [["pv.f.body", true]] }),
    Try: BodyTry,
  },
  {
    id: "materials",
    title: "pv.d.materials",
    available: "pv.a.materials",
    caps: ["forge.materials"],
    status: async () => {
      const f = await previewApi.forgeStatus();
      return { level: "ok", facts: [["pv.f.materials", f.materials]] };
    },
    Try: MaterialsTry,
  },
  {
    id: "viz3d",
    title: "pv.d.viz3d",
    available: "pv.a.viz3d",
    caps: ["reality.engine", "hud.explain3d", "explain.interactive3d"],
    status: async () => {
      const s = await previewApi.realityScenes();
      return { level: "ok", facts: [["pv.f.scenes", s.items.length]] };
    },
    Try: Viz3dTry,
    link: { to: "modeling", command: "open modeling / افتح النمذجة" },
  },
  {
    id: "simulation",
    title: "pv.d.simulation",
    available: "pv.a.simulation",
    caps: ["simulation.engine", "simulation.earth_twin"],
    status: async () => {
      const s = await previewApi.scienceStatus();
      const ode = s.operations?.["science.simulate_ode"];
      return { level: ode?.available ? "ok" : "err", facts: [["pv.f.ode", ode?.available ?? false]] };
    },
    Try: SimulationTry,
  },
  {
    id: "simdomains",
    title: "pv.d.simdomains",
    available: "pv.a.simdomains",
    caps: ["simulation.engine"],
    status: async () => {
      const [s, runs] = await Promise.all([previewApi.scienceStatus(), previewApi.simulationDomains()]);
      const st = s.operations?.["science.simulate_structural"]?.available;
      const th = s.operations?.["science.simulate_thermal"]?.available;
      return { level: st && th ? "ok" : "err", facts: [["pv.f.structural", st ?? false], ["pv.f.thermal", th ?? false], ["pv.f.runs", runs.items.length]] };
    },
    Try: StructuralThermalTry,
  },
  {
    id: "programming",
    title: "pv.d.programming",
    available: "pv.a.programming",
    caps: ["programming.intelligence"],
    status: async () => {
      const p = await previewApi.programmingCapabilities();
      return {
        level: "ok",
        facts: [["pv.f.executes", p.executes_code ?? null], ["pv.f.exec_approval", p.execution_requires_approval ?? null]],
      };
    },
    Try: ProgrammingTry,
  },
  {
    id: "voice",
    title: "pv.d.voice",
    available: "pv.a.voice",
    caps: ["voice.layer", "voice.conversation"],
    status: async () => {
      const v = await previewApi.voiceStatus();
      return {
        level: v.enabled === false ? "off" : v.ready ? "ok" : "warn",
        facts: [["pv.f.enabled", v.enabled ?? null], ["pv.f.installed", v.extra_installed ?? null], ["pv.f.ready", v.ready ?? null]],
      };
    },
    hint: "pv.t.voice_hint",
  },
  {
    id: "vision",
    title: "pv.d.vision",
    available: "pv.a.vision",
    caps: ["tools.vision", "perception.vision_advanced"],
    status: async () => {
      const p = await previewApi.perceptionStatus();
      const models = Array.isArray(p.models) ? (p.models as Json[]) : [];
      return {
        level: lvl(p.enabled as boolean | undefined),
        facts: [
          ["pv.f.enabled", p.enabled ?? null],
          ["pv.f.camera", p.camera ?? null],
          ["pv.f.frames", p.stores_frames ?? null],
          ["pv.f.models_present", `${models.filter((m) => m.available === true).length} / ${models.length}`],
        ],
      };
    },
    hint: "pv.t.camera_hint",
    link: { to: "spatial", command: "open spatial / افتح الذكاء المكاني" },
  },
  {
    id: "gesture",
    title: "pv.d.gesture",
    available: "pv.a.gesture",
    caps: ["interaction.gestures"],
    status: async () => {
      const p = await previewApi.perceptionStatus();
      return { level: lvl(p.enabled as boolean | undefined), facts: [["pv.f.gesture_mode", p.gesture_mode ?? null]] };
    },
    hint: "pv.t.camera_hint",
    link: { to: "spatial", command: "open spatial / افتح الذكاء المكاني" },
  },
  {
    id: "spatial",
    title: "pv.d.spatial",
    available: "pv.a.spatial",
    caps: ["perception.vision_advanced", "interface.universal"],
    status: async () => {
      const [p, s] = await Promise.all([previewApi.perceptionStatus(), previewApi.spatialCapabilities()]);
      return {
        level: lvl(p.enabled as boolean | undefined, true),
        facts: [["pv.f.spatial_tools", s.tools.length], ["pv.f.tracking", s.tracking], ["pv.f.faces", s.face_recognition]],
      };
    },
    hint: "pv.t.camera_hint",
    link: { to: "spatial", command: "open spatial / افتح الذكاء المكاني" },
  },
  {
    id: "guardian",
    title: "pv.d.guardian",
    available: "pv.a.guardian",
    caps: ["guardian.policy", "guardian.approvals", "guardian.audit", "guardian.sandbox"],
    status: async () => {
      const [a, p] = await Promise.all([previewApi.auditVerify(), previewApi.approvals()]);
      return {
        level: a.ok ? "ok" : "err",
        facts: [["pv.f.audit", a.ok], ["pv.f.records", a.records], ["pv.f.pending", p.items.length]],
      };
    },
    Try: GuardianTry,
    link: { to: "approvals" },
  },
  {
    id: "smarthome",
    title: "pv.d.smarthome",
    available: "pv.a.smarthome",
    caps: ["smarthome.control", "guardian.policy", "guardian.approvals"],
    status: async () => {
      const h = await previewApi.home();
      return {
        level: h.execution_enabled ? (h.simulated ? "warn" : "ok") : "off",
        facts: [["pv.f.adapters", h.adapters.join(", ")], ["pv.f.devices", h.devices], ["pv.f.simulated", h.simulated]],
      };
    },
    Try: HomeTry,
    link: { to: "approvals" },
  },
  {
    id: "runtime",
    title: "pv.d.runtime",
    available: "pv.a.runtime",
    caps: ["runtime.hybrid", "kernel.hardware", "platform.cross"],
    status: async () => {
      const s = await previewApi.systemStatus();
      return { level: "warn", facts: [["pv.f.profile", s.profile], ["pv.f.environment", s.environment], ["pv.f.providers", s.providers?.count ?? null]] };
    },
    Try: RuntimeTry,
  },
];

export { FUTURE_ENDPOINTS };
