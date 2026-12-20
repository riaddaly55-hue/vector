/** Owner actions on a durable plan run (backend: api/planruns.py).
 *
 * Approving goes through Guardian exactly as in the Tasks panel: the owner decides the approval
 * of the held step, then asks the Core to continue. The Core runs the held call only if the
 * grant is valid (single use, bound to the stored arguments) and never re-runs completed steps. */
import { api } from "../api/client";

export interface ResumeResult {
  resumed: boolean;
  reason?: string;
  run: { id: string; status: string };
}

const enc = encodeURIComponent;

export async function decidePlanStep(runId: string, executionId: string, approve: boolean): Promise<ResumeResult> {
  const ex = await api.get<{ approval_id?: string | null; status: string }>(`/tools/executions/${enc(executionId)}`);
  if (ex.approval_id && ex.status === "awaiting_approval") {
    await api.post(`/guardian/approvals/${enc(ex.approval_id)}`, { approve });
  }
  return api.post<ResumeResult>(`/core/plans/${enc(runId)}/resume`, {});
}

export async function resumePlan(runId: string): Promise<ResumeResult> {
  return api.post<ResumeResult>(`/core/plans/${enc(runId)}/resume`, {});
}

/** After the Tasks panel ran an approved call: continue the plan it belongs to, if any. */
export async function resumeByExecution(executionId: string): Promise<ResumeResult | null> {
  try {
    return await api.post<ResumeResult>(`/core/plans/by-execution/${enc(executionId)}/resume`, {});
  } catch {
    return null; // not a plan step (404) — nothing to continue
  }
}
