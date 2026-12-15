/** Mission Engine REST calls. Every step runs through the tool service and Guardian on the backend. */
import { api } from "../api/client";
import type { Mission, MissionBrief, ModelApproval, PlanJob } from "./types";

const BASE = "/missions";
const id = (m: string) => encodeURIComponent(m);

export const missionsApi = {
  list: () => api.get<{ items: MissionBrief[] }>(`${BASE}?limit=12`),
  get: (m: string) => api.get<Mission>(`${BASE}/${id(m)}`),
  create: (objective: string, start: boolean, template?: string) =>
    api.post<Mission>(BASE, template ? { objective, start, template } : { objective, start }),
  start: (m: string) => api.post<Mission>(`${BASE}/${id(m)}/start`, {}),
  decide: (m: string, approve: string[], deny: string[]) =>
    api.post<Mission>(`${BASE}/${id(m)}/approvals`, { approve, deny }),
  cancel: (m: string) => api.post<Mission>(`${BASE}/${id(m)}/cancel`, {}),
  /** continue a mission the gateway stopped mid-run (only steps that never ran, or safe re-runs) */
  resume: (m: string) => api.post<Mission>(`${BASE}/${id(m)}/resume`, {}),
  /** dynamic planning: a language model proposes the plan; the backend validates it before storing it */
  planner: () => api.get<{ model_available: boolean }>(`${BASE}/planner`),
  plan: (objective: string, start: boolean) => api.post<PlanJob>(`${BASE}/plan`, { objective, start }),
  planJob: (p: string) => api.get<PlanJob>(`${BASE}/plan/${id(p)}`),
  modelApprovals: () => api.get<{ items: ModelApproval[] }>(`${BASE}/model-approvals`),
  decideModel: (approvalId: string, approve: boolean) =>
    api.post<ModelApproval>(`${BASE}/model-approvals/${id(approvalId)}`, { approve }),
};

export const PLANNING: ReadonlySet<string> = new Set(["planning", "awaiting_approval"]);

/** Dependency depth of every step: the column it is drawn in. */
export function depths(steps: { id: string; depends_on: string[] }[]): Record<string, number> {
  const by = new Map(steps.map((s) => [s.id, s]));
  const out: Record<string, number> = {};
  const visit = (sid: string, seen: Set<string>): number => {
    if (out[sid] !== undefined) return out[sid];
    const s = by.get(sid);
    if (!s || seen.has(sid)) return 0;
    seen.add(sid);
    const d = s.depends_on.length ? 1 + Math.max(...s.depends_on.map((x) => visit(x, seen))) : 0;
    out[sid] = d;
    return d;
  };
  steps.forEach((s) => visit(s.id, new Set()));
  return out;
}

export const ACTIVE: ReadonlySet<string> = new Set(["running", "awaiting_approval"]);
