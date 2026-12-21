/** The plan card's model: what a model-planned engine mission (Core toolplan) shows in chat.
 *
 * Built live from `plan.*` events (drafting → proposed → step runs → checked) and, after the
 * request settles, from the stored message's `metadata.toolplan`. Nothing here is inferred:
 * every state is one the backend reported. */

export type StepState = "pending" | "run" | "completed" | "failed" | "awaiting_approval" | "refused" | string;

export interface PlanStepView {
  id: string;
  toolId: string;
  purpose: string;
  role: string;
  /** the specialist agent that runs the step (Guardian decides the call as that agent) */
  agent?: string;
  /** "standing" when Guardian allowed the step under the owner's standing grant (no approval asked) */
  grant?: string;
  /** the planned arguments (shown when the owner is asked to approve this step) */
  args?: Record<string, unknown>;
  state: StepState;
  executionId?: string | null;
  latencyS?: number;
  toolVerification?: string | null;
  error?: string | null;
}

export interface PlanCheckView {
  step: string;
  path: string;
  op: string;
  passed: boolean;
  detail: string;
}

export interface PlanView {
  /** drafting: the model is planning · proposed/running · done: checks reported · skipped */
  status: "drafting" | "running" | "done" | "skipped" | "awaiting_approval" | "interrupted" | "failed";
  plannedBy?: string;
  plannedByFallback?: boolean;
  summary?: string;
  steps: PlanStepView[];
  checks: PlanCheckView[];
  verified?: boolean;
  errors?: string[];
  /** steps that failed and were repaired by the planner (kept apart, not results) */
  retried?: number;
  /** the durable plan run (GET /core/plans/{id}); needed to approve and continue */
  runId?: string;
  /** references re-pointed to the same key one level down in the tool's output (core/toolplan relocate) */
  pathFixes?: string[];
  /** project memory the planner was given as CONTEXT (never evidence) */
  context?: PlanMemoryView[];
  /** step arguments whose value came from a remembered item, not from the mission text */
  memoryInputs?: { step: string; path: string; memoryId: string }[];
  /** memories this verified result was saved as (the owner can forget them) */
  remembered?: string[];
  /** the specialist agents of a team plan, in step order */
  team?: string[];
  /** the Verification agent's review of a team plan */
  review?: { verdict: string; note: string; issues: string[]; by?: string | null };
}

export interface PlanMemoryView {
  id: string;
  kind: string;
  content: string;
}

type Raw = Record<string, unknown>;
const str = (v: unknown): string => (typeof v === "string" ? v : "");
const strs = (v: unknown): string[] | undefined => (Array.isArray(v) && v.length ? v.map(String) : undefined);
const arr = (v: unknown): Raw[] => (Array.isArray(v) ? (v.filter((x) => x && typeof x === "object") as Raw[]) : []);

function contextOf(v: unknown): PlanMemoryView[] | undefined {
  const items = arr(v).map((c) => ({ id: str(c.id), kind: str(c.kind), content: str(c.content) })).filter((c) => c.id);
  return items.length ? items : undefined;
}

function memoryInputsOf(v: unknown): PlanView["memoryInputs"] {
  const items = arr(v).map((m) => ({ step: str(m.step), path: str(m.path), memoryId: str(m.memory_id) }));
  return items.length ? items : undefined;
}

function reviewOf(v: unknown): PlanView["review"] {
  if (!v || typeof v !== "object") return undefined;
  const r = v as Raw;
  return { verdict: str(r.verdict), note: str(r.note), issues: Array.isArray(r.issues) ? r.issues.map(String) : [], by: (r.by as string | null) ?? null };
}

function plannedBy(v: unknown): string | undefined {
  if (!v || typeof v !== "object") return undefined;
  const p = v as Raw;
  return p.provider ? `${str(p.provider)}/${str(p.model)}` : undefined;
}

/** True when the router fell back from its first-choice planning model (e.g. a used-up quota). */
function plannedByFallback(v: unknown): boolean | undefined {
  return v && typeof v === "object" && (v as Raw).fallback === true ? true : undefined;
}

function stepsOf(plan: unknown): PlanStepView[] {
  const p = (plan ?? {}) as Raw;
  return arr(p.steps).map((s) => ({
    id: str(s.id),
    toolId: str(s.tool_id),
    purpose: str(s.purpose),
    role: str(s.role) || "compute",
    agent: str(s.agent) || undefined,
    grant: str(s.grant) || undefined,
    args: s.arguments && typeof s.arguments === "object" ? (s.arguments as Record<string, unknown>) : undefined,
    state: "pending",
  }));
}

function checksOf(v: unknown): PlanCheckView[] {
  return arr(v).map((c) => ({
    step: str(c.step),
    path: str(c.path),
    op: str(c.op),
    passed: c.passed === true,
    detail: str(c.detail),
  }));
}

/** Merge reported step runs into the plan's steps (a repaired plan may add or replace steps). */
function withRuns(steps: PlanStepView[], runs: Raw[]): PlanStepView[] {
  const out = steps.map((s) => ({ ...s }));
  for (const r of runs) {
    const id = str(r.id ?? r.step);
    let s = out.find((x) => x.id === id);
    if (!s) {
      s = { id, toolId: str(r.tool_id), purpose: "", role: str(r.role) || "compute", state: "pending" };
      out.push(s);
    }
    s.state = str(r.status ?? r.state) || s.state;
    if (r.execution_id !== undefined) s.executionId = r.execution_id as string | null;
    if (typeof r.latency_s === "number") s.latencyS = r.latency_s;
    if (r.tool_verification !== undefined) s.toolVerification = r.tool_verification as string | null;
    if (r.error !== undefined) s.error = r.error as string | null;
    if (typeof r.agent === "string" && r.agent) s.agent = r.agent;
    if (typeof r.grant === "string" && r.grant) s.grant = r.grant;
  }
  return out;
}

/** The next plan view after a live `plan.*` event; `undefined` for any other event. */
export function reducePlan(prev: PlanView | undefined, ev: Raw): PlanView | undefined {
  switch (ev.type) {
    case "plan.drafting":
      return { status: "drafting", steps: [], checks: [] };
    case "plan.skipped":
      return { ...(prev ?? { steps: [], checks: [] }), status: "skipped", plannedBy: plannedBy(ev.planned_by), plannedByFallback: plannedByFallback(ev.planned_by), errors: Array.isArray(ev.errors) ? ev.errors.map(String) : undefined };
    case "plan.proposed": {
      const plan = (ev.plan ?? {}) as Raw;
      return { status: "running", plannedBy: plannedBy(ev.planned_by), plannedByFallback: plannedByFallback(ev.planned_by), summary: str(plan.summary), steps: stepsOf(plan), checks: [], runId: str(ev.run_id) || undefined, context: contextOf(ev.context), memoryInputs: memoryInputsOf(ev.memory_inputs) };
    }
    case "plan.step": {
      const base = prev ?? { status: "running" as const, steps: [], checks: [] };
      const steps = withRuns(base.steps, [ev]);
      const state = str(ev.state);
      const status = state === "awaiting_approval" ? "awaiting_approval" : base.status;
      return { ...base, status, steps };
    }
    case "plan.checked": {
      const base = prev ?? { status: "running" as const, steps: [], checks: [] };
      // a check repair may re-point paths: keep runs, take the final plan's steps/summary
      const steps = ev.plan ? withRuns(stepsOf(ev.plan), base.steps.filter((s) => s.state !== "pending").map(toRaw)) : base.steps;
      return { ...base, steps, status: "done", checks: checksOf(ev.checks), verified: ev.verified === true, pathFixes: strs(ev.path_fixes), team: strs(ev.team), review: reviewOf(ev.review) };
    }
    default:
      return undefined;
  }
}

function toRaw(s: PlanStepView): Raw {
  return { id: s.id, tool_id: s.toolId, role: s.role, agent: s.agent, grant: s.grant, status: s.state, execution_id: s.executionId, latency_s: s.latencyS, tool_verification: s.toolVerification, error: s.error };
}

/** The plan view stored with a toolplan message (`metadata.toolplan`), if any. */
export function planFromStored(meta: Raw): PlanView | undefined {
  const tp = meta.toolplan;
  if (!tp || typeof tp !== "object") return undefined;
  const t = tp as Raw;
  return planFromReport(t, str(t.run_id) || undefined);
}

/** The plan view of a saved run report (`metadata.toolplan`, or `report` of GET /core/plans). */
export function planFromReport(t: Raw, runId?: string, runStatus?: string): PlanView {
  const status = runStatus ?? str(t.status);
  return {
    runId,
    status:
      status === "awaiting_approval"
        ? "awaiting_approval"
        : status === "interrupted"
          ? "interrupted"
          : status === "running" || status === "planned"
            ? "running"
            : status === "failed" || status === "refused"
              ? "failed"
              : "done",
    plannedBy: plannedBy(t.planned_by),
    plannedByFallback: plannedByFallback(t.planned_by),
    summary: str(((t.plan ?? {}) as Raw).summary),
    steps: withRuns(stepsOf(t.plan), arr(t.steps)),
    checks: checksOf(t.checks),
    verified: t.verified === true,
    retried: arr(t.retried).length || undefined,
    pathFixes: strs(t.path_fixes),
    context: contextOf(t.context),
    memoryInputs: memoryInputsOf(t.memory_inputs),
    remembered: strs(t.remembered),
    team: strs(t.team),
    review: reviewOf(t.review),
  };
}

/** The i18n key of a plan's one-line status (plan card and mission theater). */
export function planHeadline(plan: PlanView): string {
  if (plan.status === "drafting") return "plan.drafting";
  if (plan.status === "skipped") return "plan.skipped";
  if (plan.status === "awaiting_approval") return "plan.awaiting_approval";
  if (plan.status === "interrupted") return "plan.interrupted";
  if (plan.status === "done" || plan.status === "failed") {
    if (plan.verified) return plan.review?.verdict === "needs_review" ? "plan.done_verified_review" : "plan.done_verified";
    return plan.status === "failed" && !plan.checks.length ? "plan.failed" : "plan.done_unverified";
  }
  return "plan.running";
}
