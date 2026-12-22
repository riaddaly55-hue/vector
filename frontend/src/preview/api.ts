/**
 * Integrated Preview: the real gateway calls behind every card. Nothing here computes, guesses or fills in a
 * result: each function is one existing REST endpoint, and every failure comes back as the gateway sent it
 * (HTTP status and message), so the hub can show it as it is.
 *
 * Tool-backed operations (science, simulation, geometry, programming) go through the existing tool service and
 * Guardian on the backend; when Guardian asks the owner, the execution comes back `awaiting_approval` and the
 * hub says so instead of pretending it ran.
 */
import { api, ApiError } from "../api/client";
import type { ApprovalItem, CapabilitiesResponse, SystemStatus } from "../api/types";

export type Json = Record<string, unknown>;

/** The outcome of one call: the gateway's data, or its refusal (status 0 = no HTTP answer at all). */
export type Outcome<T> = { ok: true; data: T } | { ok: false; status: number; message: string; code: string | null };

export async function attempt<T>(call: () => Promise<T>): Promise<Outcome<T>> {
  try {
    return { ok: true, data: await call() };
  } catch (e) {
    if (e instanceof ApiError) {
      const code = e.detail && typeof e.detail.code === "string" ? e.detail.code : null;
      return { ok: false, status: e.status, message: e.message, code };
    }
    return { ok: false, status: 0, message: e instanceof Error ? e.message : String(e), code: null };
  }
}

/** An execution as the tool routes report it (the shape differs slightly between routes; this is the overlap). */
export interface ExecutionRef {
  id: string;
  status: string;
  approval_id?: string | null;
  error?: unknown;
}

/** `/tools/proposals` and `/tools/executions/{id}`: the full execution record. */
export interface ExecutionView extends ExecutionRef {
  tool_id: string;
  result?: { output?: Json } | null;
}

/** `/geometry/*`, `/programming/*`: the execution and the tool output. */
export interface ToolRun {
  execution: ExecutionRef;
  output: Json | null;
}

export interface SimulationRun {
  execution: ExecutionRef;
  simulation: Json | null;
}

/**
 * Endpoints that other work packages are adding. The hub probes each one and shows "not available in this
 * build" from the real 404 until it exists. Adding or correcting one is this single line per domain.
 */
export const FUTURE_ENDPOINTS = {
} as const;
export type FutureEndpoint = keyof typeof FUTURE_ENDPOINTS;

const q = encodeURIComponent;

export const previewApi = {
  systemStatus: () => api.get<SystemStatus & { database?: Json; providers?: { configured: string[]; count: number } }>("/system/status"),
  capabilities: () => api.get<CapabilitiesResponse>("/capabilities"),
  tools: () => api.get<{ items: Json[]; execution_enabled: boolean; max_concurrent: number }>("/tools"),
  /** a probe of any GET endpoint (used for the endpoints other packages are adding) */
  probe: (path: string) => api.get<Json>(path),

  // Core intelligence: deterministic input understanding (no model call, nothing stored)
  understand: (content: string) => api.post<Json>("/core/understand", { content }),

  // Model router: a dry-run decision (decides and records, calls nothing)
  route: (task: string) => api.post<Json>("/router/route", { task }),
  providers: () => api.get<{ items: Json[] }>("/providers"),

  agents: () => api.get<{ items: Json[] }>("/agents"),

  memoryCapabilities: () => api.get<Json>("/memory/capabilities"),
  memorySearch: (text: string) =>
    api.get<{ items: Json[]; semantic_vector_search?: unknown }>(
      text.trim() ? `/memory/search?q=${q(text.trim())}&limit=10` : "/memory/search?mode=recent&limit=10",
    ),

  missionTemplates: () => api.get<{ templates: string[]; schema: string }>("/missions/templates"),
  research: () => api.get<{ items: Json[]; enabled: boolean }>("/research?limit=20"),

  scienceStatus: () => api.get<{ operations: Record<string, { available: boolean; summary: string; requires: string[] }> } & Json>("/science/status"),
  /** a math./science. tool through the Tool Registry and Guardian (there is no direct compute endpoint) */
  propose: (tool_id: string, args: Json) => api.post<ExecutionView>("/tools/proposals", { tool_id, arguments: args }),
  execution: (id: string) => api.get<ExecutionView>(`/tools/executions/${q(id)}`),

  simulate: (specification: Json) => api.post<SimulationRun>("/simulations", { specification, purpose: "integrated preview" }),

  discoveryCapabilities: () => api.get<Json>("/discovery/capabilities"),
  discoveryInterpret: (text: string) => api.post<Json>("/discovery/interpret", { text }),

  geometryCapabilities: () => api.get<Json>("/geometry/capabilities"),
  geometryCreate: (spec: Json) => api.post<ToolRun>("/geometry/models", { spec }),
  geometryCheck: (id: string) => api.post<ToolRun>(`/geometry/models/${q(id)}/check`, { volume_check: false }),

  realityScenes: () => api.get<{ items: Json[] }>("/reality/scenes?limit=20"),

  programmingCapabilities: () => api.get<Json>("/programming/capabilities"),
  programmingInspect: (path: string) => api.post<ToolRun>("/programming/projects", { path }),

  // smart home (docs/smart-home.md): every simulator response is labelled simulated
  home: () => api.get<{ simulated: boolean; simulation_notice?: string; adapters: string[]; devices: number; rooms: number; execution_enabled: boolean } & Json>("/home"),
  homeDevices: () => api.get<{ simulated: boolean; devices: Json[] } & Json>("/home/devices"),
  homeCommand: (device_id: string, action: string) => api.post<{ simulated: boolean; execution: ExecutionView } & Json>("/home/commands", { device_id, action }),
  simulationDomains: () => api.get<{ items: Json[] } & Json>("/simulation-domains"),
  simulateDomain: (domain: "structural" | "thermal", specification: Json) =>
    api.post<{ execution: ExecutionView; simulation: Json | null }>(`/simulation-domains/${domain}`, { specification, purpose: "integrated preview" }),
  cadPlate: (requirements: Json) => api.post<{ execution: ExecutionView; output: { verdict: string; text: string; data: Json } | null } & Json>("/geometry/cad/plate", { requirements }),
  cadCapabilities: () => api.get<Json>("/geometry/cad/capabilities"),
  forgeStatus: () => api.get<{ cad_available: boolean; fea_available?: boolean; opt_available?: boolean; multibody_available?: boolean; templates: string[]; materials: number; indices: Record<string, string> } & Json>("/forge/status"),
  forgeAssembly: (template: string, params: Json = {}) =>
    api.post<{ execution: ExecutionView; output: { verdict: string; text: string; data: Json; artifacts: Json[] } | null } & Json>("/forge/cad/assembly", { template, params, sweep_samples: 7 }),
  forgeFea: (template: string, analysis: "static" | "modal" = "static") =>
    api.post<{ execution: ExecutionView; output: { verdict: string; text: string; data: Json; artifacts: Json[] } | null } & Json>("/forge/fea", { template, analysis }),
  forgeOptimize: (body: Json) =>
    api.post<{ execution: ExecutionView; output: { verdict: string; text: string; data: Json; artifacts: Json[] } | null } & Json>("/forge/optimize", body),
  forgeMultibody: (body: Json) =>
    api.post<{ execution: ExecutionView; output: { verdict: string; text: string; data: Json; artifacts: Json[] } | null } & Json>("/forge/multibody", body),
  forgeBody: (body: Json) => api.post<{ execution: ExecutionView; output: { verdict: string; text: string; data: Json } | null } & Json>("/forge/body", body),
  forgeMaterials: (body: Json) => api.post<{ execution: ExecutionView; output: { verdict: string; text: string; data: Json } | null } & Json>("/forge/materials", body),
  analyzeDataset: (text: string) => api.post<{ execution: ExecutionView; output: Json | null } & Json>("/discovery/datasets/analyze", { text, format: "csv" }),
  spatialCapabilities: () => api.get<{ tools: string[]; tracking: string; face_recognition: boolean } & Json>("/spatial/capabilities"),
  voiceStatus: () => api.get<Json>("/voice/status"),
  perceptionStatus: () => api.get<Json>("/perception/status"),

  approvals: () => api.get<{ items: ApprovalItem[] }>("/guardian/approvals"),
  auditVerify: () => api.get<{ ok: boolean; records: number } & Json>("/guardian/audit/verify"),
};

/** Whether an execution is held by Guardian for the owner's decision. */
export const awaitingApproval = (x: ExecutionRef | null | undefined): boolean => x?.status === "awaiting_approval";
