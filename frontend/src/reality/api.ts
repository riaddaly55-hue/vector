/** Reality Engine REST calls. Creating, editing and solving go through the tool service and Guardian. */
import { api } from "../api/client";
import type { GeometryResponse, SceneResponse, SimulationResult, SolverInfo, ToolRun } from "./types";

const BASE = "/reality";

export interface SceneBrief {
  scene_id: string;
  name: string;
  scene_version: number;
  updated_at: string;
}

export type Edit =
  | { op: "set_parameter"; id: string; value: number }
  | { op: "set_material"; component: string; material: string }
  | { op: "set_visible"; component: string; visible: boolean };

export const realityApi = {
  list: () => api.get<{ items: SceneBrief[] }>(`${BASE}/scenes?limit=20`),
  scene: (id: string) => api.get<SceneResponse>(`${BASE}/scenes/${encodeURIComponent(id)}`),
  geometry: (id: string) => api.get<GeometryResponse>(`${BASE}/scenes/${encodeURIComponent(id)}/geometry`),
  solvers: () => api.get<{ items: SolverInfo[] }>(`${BASE}/solvers`),
  create: (request: { teeth: number[]; module_mm: number }) =>
    api.post<ToolRun<{ explanation: { en: string; ar: string } }>>(`${BASE}/scenes`, { request, reason: "created in the modelling workspace" }),
  edit: (id: string, edits: Edit[], reason: string) =>
    api.post<ToolRun<{ changes: Record<string, string>; summary: string[] }>>(`${BASE}/scenes/${encodeURIComponent(id)}/edit`, { edits, reason }),
  simulate: (id: string, solver: string) =>
    api.post<ToolRun<SimulationResult>>(`${BASE}/scenes/${encodeURIComponent(id)}/simulate`, { solver, duration_s: 10, steps: 50 }),
};

/** A tool run that did not complete, as one line for the user. */
export function runProblem(run: ToolRun<unknown>): string | null {
  const ex = run.execution;
  if (ex.status === "completed") return null;
  if (ex.status === "awaiting_approval") return "awaiting Guardian approval";
  return ex.error?.message ?? ex.status;
}
