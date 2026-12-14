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
  | "cancelled";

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
  error: { code?: string; message?: string };
  duration_ms: number | null;
}

export interface Mission {
  id: string;
  title: string;
  objective: string;
  template: string;
  status: MissionStatus;
  running: boolean;
  digest: string;
  interpretation: Record<string, unknown>;
  assumptions: string[];
  limitations: string[];
  steps: MissionStep[];
  cross_check_results: CheckResult[];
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
