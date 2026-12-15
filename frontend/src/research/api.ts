/** Research REST calls. Every search and retrieval is a tool execution that Guardian decides on the backend. */
import { api } from "../api/client";

export interface ResearchBrief {
  id: string;
  question: string;
  status: string;
  privacy: string;
  updated_at: string;
}

export interface RunRow {
  id: string;
  research_id: string;
  seq: number;
  status: string;
  mode: string;
  summary: Record<string, unknown> & { job_id?: string };
  error?: { code?: string; message?: string } | null;
  created_at: string;
  finished_at?: string | null;
}

export interface RunView {
  run: RunRow;
  stages: { stage: string; status: string }[];
  evidence: unknown[];
  claims: unknown[];
  contradictions: unknown[];
  hypotheses: unknown[];
  report: { markdown?: string } | null;
}

export interface ResearchView {
  research: ResearchBrief;
  runs: RunRow[];
  sources: { id: string; title: string; ref: string; kind: string; status: string }[];
  pending_approvals: { execution_id: string; approval_id: string | null }[];
}

/** A pending tool execution as the tool service records it: what would run, with which arguments. */
export interface Execution {
  id: string;
  tool_id: string;
  status: string;
  arguments?: Record<string, unknown>;
  risk?: string;
}

const id = (x: string) => encodeURIComponent(x);

export const researchApi = {
  list: () => api.get<{ items: ResearchBrief[]; enabled: boolean }>("/research?limit=12"),
  get: (r: string) => api.get<ResearchView>(`/research/${id(r)}`),
  run: (runId: string) => api.get<RunView>(`/research/runs/${id(runId)}`),
  /** start in the background: the run comes back `running` and is polled */
  create: (question: string) => api.post<RunView>("/research", { question, background: true }),
  cont: (r: string) => api.post<RunView>(`/research/${id(r)}/continue`, { background: true }),
  decide: (r: string, approve: string[], deny: string[]) =>
    api.post<unknown>(`/research/${id(r)}/approvals`, { approve, deny }),
  execution: (e: string) => api.get<Execution>(`/tools/executions/${id(e)}`),
};
