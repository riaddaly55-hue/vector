/** Wire types of the `vector.chat.v1` WebSocket protocol and the stored records (docs/core.md). */

export type TaskState =
  | "received" | "understanding" | "context_loading" | "model_selection" | "executing"
  | "reasoning" | "planning" | "verifying" | "completed" | "waiting_for_clarification" | "blocked" | "failed" | "cancelled";

export const TERMINAL_STATES: ReadonlySet<string> = new Set([
  "completed", "waiting_for_clarification", "blocked", "failed", "cancelled",
]);

/**
 * What the HUD shows for a live request. `waiting` = sent, no lifecycle event yet;
 * `generating` = executing and at least one response token has arrived. Every other phase is
 * a backend lifecycle state received over the socket.
 */
export type Phase = "waiting" | "generating" | TaskState;

export type Cause =
  | "no_model_configured" | "no_eligible_model" | "budget_exhausted" | "provider_unavailable"
  | "guardian_refused" | "timeout" | "stream_incomplete" | "context_exceeded" | "cancelled"
  | "interrupted" | "provider_error" | "verification_failed" | "internal_error";

export interface TaskError {
  code?: string;
  cause?: Cause | string;
  message?: string;
  decision_id?: string | null;
}

export interface Check {
  name: string;
  status: "passed" | "warning" | "failed" | "not_applicable";
  detail: string;
}

export interface VerificationResult {
  status: "passed" | "passed_with_warnings" | "failed";
  checks: Check[];
  note: string;
}

export interface Understanding {
  language: string;
  intent: string;
  task: string;
  complexity: string;
  privacy: string;
  uncertain: boolean;
}

/** Server -> client frames. Task events carry request_id, task_id and conversation_id. */
export interface ServerEvent {
  type: string;
  execution_id?: string;
  request_id?: string;
  task_id?: string;
  conversation_id?: string;
  state?: string;
  detail?: Record<string, unknown>;
  understanding?: Understanding;
  index?: number;
  text?: string;
  provider?: string | null;
  model?: string | null;
  decision_id?: string | null;
  fallback?: boolean;
  /** `task.route`: the answering model runs off this device (a hosted provider) */
  leaves_device?: boolean;
  /** `task.route`: the router's cost eligibility (e.g. `owner_free_tier`) */
  cost_status?: string | null;
  verification?: VerificationResult;
  error?: TaskError | null;
  code?: string;
  result_message_id?: string | null;
  /** `perception.request`: the Core asks the browser for a camera observation (Phase C Day 5). */
  perception_request_id?: string;
  kind?: string;
  language?: string;
  timeout_s?: number;
  /** `reality.scene`: the Reality Engine scene a modelling request created (Phase C Day 4). */
  scene_id?: string;
  /** `engine.intent`: the Core selected an engine by rules (no model); docs/core.md. */
  engine?: string;
  tool_id?: string;
  job?: string;
  /** `mission.started`: the Core launched a mission (Mission Engine v0); the workspace opens on it. */
  mission_id?: string;
  max_concurrent?: number;
  /** `reasoning.stage` events and reasoning `chat.complete` (docs/reasoning.md). */
  reasoning_id?: string;
  stage?: { index: number; name: string; status: string; [key: string]: unknown } | string;
  /** `plan.stage` / `plan.created` events and plan `chat.complete` (docs/planning.md). */
  plan_id?: string;
  strategy?: string;
  tasks?: number;
  valid?: boolean;
  version?: number;
  digest?: string;
  status?: string;
}

export interface Conversation {
  id: string;
  project_id: string | null;
  title: string;
  status: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface StoredMessage {
  id: string;
  conversation_id: string;
  seq: number;
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface TaskRecord {
  id: string;
  conversation_id: string;
  request_id: string;
  state: TaskState;
  user_message_id: string | null;
  result_message_id: string | null;
  routing_decision_id: string | null;
  provider: string | null;
  model: string | null;
  verification: Partial<VerificationResult> | Record<string, never>;
  error: TaskError | Record<string, never>;
}

export interface Project {
  id: string;
  name: string;
  version?: number;
  /** `privacy: "confidential"` marks the project local only: none of it ever leaves this device */
  metadata?: Record<string, unknown>;
}

/** A project marked local only (its conversations never reach a hosted model). */
export function projectLocalOnly(p: Project | undefined): boolean {
  return p?.metadata?.privacy === "confidential";
}
