/** Mission documents (mission.v0) as the backend returns them. */
export type StepStatus =
  | "pending"
  | "running"
  | "awaiting_approval"
  | "completed"
  | "check_failed"
  | "refused"
  | "failed"
  | "skipped"
  | "cancelled";

export type MissionStatus =
  | "draft"
  | "running"
  | "awaiting_approval"
  | "completed"
  | "completed_with_issues"
  | "failed"
  | "cancelled"
  /** the gateway stopped mid-run; the mission waits for the owner to resume or cancel it */
  | "interrupted";

export interface CheckResult {
  id: string;
  description: string;
  status: "passed" | "failed" | "not_evaluable";
  observed: unknown;
  expected: unknown;
  detail: string;
}

export interface MissionStep {
  id: string;
  title: string;
  purpose: string;
  owner: string;
  tool_id: string;
  depends_on: string[];
  epistemic: string;
  required: boolean;
  status: StepStatus;
  execution_id: string | null;
  approval_id: string | null;
  decision: { verdict: string; rule: string; reason: string };
  summary: string;
  artifacts: Record<string, string>;
  check_results: CheckResult[];
  error: { code?: string; message?: string; root_cause?: RootCause };
  duration_ms: number | null;
  gates?: string[];
  attempts?: number;
}

/** Why a step could not run: the upstream step or verification gate that failed first. */
export interface RootCause {
  step?: string;
  gate?: string;
  agent?: string;
  status?: string;
  code?: string;
}

/** A value passed from one agent's step to another's, validated before the consumer ran. */
export interface Handoff {
  from_step: string;
  from_agent: string;
  to_step: string;
  to_agent: string;
  ref: string;
  kind: string;
  preview: string;
  size: number;
  status: "valid" | "invalid";
  detail: string;
}

export interface GateResult {
  id: string;
  owner: string;
  status: "passed" | "failed" | "not_evaluable";
  observed: unknown;
  expected: unknown;
  detail: string;
  blocks: string[];
}

/** Per-agent record, derived from the mission's recorded results (never from model text). */
export interface AgentWork {
  agent: string;
  step_ids: string[];
  tools: string[];
  steps_assigned: number;
  steps_completed: number;
  steps_failed: number;
  steps_refused: number;
  cross_checks_passed: number;
  cross_checks_failed: number;
  handoffs_sent?: number;
  handoffs_received?: number;
  handoffs_invalid?: number;
  gates_passed?: number;
  gates_failed?: number;
  duration_ms?: number;
}

/** One language-model call made while planning or consolidating (as the router recorded it). */
export interface ModelCall {
  stage: string;
  actor: string;
  provider: string;
  model: string;
  latency_ms: number;
  input_tokens: number | null;
  output_tokens: number | null;
  decision_id: string | null;
  cost_usd: number | null;
  parsed: boolean;
}

export interface PlanTrace {
  calls: ModelCall[];
  rejected_attempts: string[][];
  notes?: string[];
  model_latency_ms: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  tools_offered?: string[];
}

export interface ModelApproval {
  approval_id: string;
  actor: string;
  what: string;
}

/** A dynamic planning job: the Planning agent reads the objective and proposes a plan that is validated. */
export interface PlanJob {
  id: string;
  objective: string;
  status: "planning" | "awaiting_approval" | "planned" | "started" | "needs_input" | "failed";
  trace: PlanTrace;
  mission_id: string | null;
  error: { code?: string; message?: string; question?: string; missing?: string[]; errors?: string[] } | null;
  memories: { id: string; text: string; why: string }[];
  approval: ModelApproval | null;
}

export interface StatedValue {
  name: string;
  value: number | string;
  unit: string;
  source: string;
}

export interface MissionOutcome {
  text?: string;
  by?: string;
  grounded?: boolean;
  ungrounded_numbers?: string[];
  provider?: string;
  model?: string;
  latency_ms?: number;
  memory?: string[];
  agents?: AgentWork[];
  pending_approval?: ModelApproval;
  error?: { code?: string; message?: string };
}

export interface Mission {
  id: string;
  title: string;
  objective: string;
  template: string;
  origin?: "template" | "dynamic";
  values?: StatedValue[];
  planning?: PlanTrace;
  memory_used?: { id: string; text: string; why?: string; missions?: string[] }[];
  outcome?: MissionOutcome;
  status: MissionStatus;
  running: boolean;
  digest: string;
  interpretation: Record<string, unknown>;
  assumptions: string[];
  limitations: string[];
  steps: MissionStep[];
  cross_check_results: CheckResult[];
  handoffs?: Handoff[];
  gate_results?: GateResult[];
  verification: {
    objective_achieved?: boolean;
    statement?: string;
    issues?: string[];
    checks?: Record<string, number>;
    cross_checks?: Record<string, number>;
  };
  report: string;
  created_at: string;
  updated_at: string;
}

export interface MissionBrief {
  id: string;
  title: string;
  template: string;
  status: MissionStatus;
  updated_at: string;
}
