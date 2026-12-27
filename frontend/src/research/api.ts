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

/** A research source: discovered, retrieved (acquired), skipped, refused or failed. Its content is untrusted. */
export interface SourceRow {
  id: string;
  research_id: string;
  title: string;
  ref: string;
  kind: string;
  provider: string;
  status: string;
  trust: string;
  retrieved_at?: string | null;
  content_sha256?: string | null;
  body: {
    error?: { code?: string; message?: string } | null;
    provider_metadata?: Record<string, unknown>;
    relevance?: { current?: { class?: string; score?: number; reason?: string } };
    quality?: { tier?: string };
    final_url?: string;
    suspicious_instructions?: unknown[];
    title_basis?: string;
    [k: string]: unknown;
  };
}

export interface SourceDetail extends SourceRow {
  /** a window of the retrieved text: it starts at `text_offset` in the full document */
  document: { format: string; status: string; text: string; text_offset?: number; text_chars: number } | null;
}

/** One extracted evidence item: the excerpt, where it is in its source, and how it was classified. */
export interface EvidenceRow {
  id: string;
  run_id: string;
  source_id: string;
  evidence_type: string;
  verification_status: string;
  trust: string;
  body: {
    claim?: string;
    excerpt?: string;
    excerpt_quality?: string;
    location?: { char_start?: number; char_end?: number; page?: number | null; section?: string | null };
    quantities?: { text: string }[];
    methods?: string[];
    conditions?: string[];
    limitations?: string[];
    type_basis?: string[];
    source_relevance?: string;
    user_decisions?: { status: string; by: string; at?: string; note?: string }[];
    [k: string]: unknown;
  };
}

export type Confidence = "high" | "medium" | "low";

/** The values the sources state for the property asked about. */
export interface Figure {
  title: string;
  low: number;
  high: number;
  middle: number;
  unit: string;
  sources: number;
  confidence: Confidence;
  why: string;
  calculated: boolean;
  apart: { label: string; possible_unit_slip: boolean }[];
  rows: {
    label: string; title: string; url: string; page: number | null; evidence_id: string; sentence: string;
    low: number; high: number; written: string; conditions: string[]; cited: boolean; computed: boolean; counted: boolean;
  }[];
}

export interface AnswerView {
  text: string;
  /** an Arabic question in English, as the papers were searched */
  searched_as?: string | null;
  figure: Figure | null;
  points: {
    statement: string; claim_id: string; confidence: Confidence; why: string;
    citations: { label: string; page: number | null; url: string; evidence_id: string }[];
  }[];
}

export interface RunView {
  run: RunRow;
  stages: { stage: string; status: string }[];
  evidence: EvidenceRow[];
  claims: unknown[];
  contradictions: unknown[];
  hypotheses: unknown[];
  report: { markdown?: string; body?: { answer?: AnswerView | null } } | null;
}

export interface ResearchView {
  research: ResearchBrief;
  runs: RunRow[];
  sources: SourceRow[];
  pending_approvals: { execution_id: string; approval_id: string | null }[];
}

/** A pending tool execution as the tool service records it: what would run, with which arguments. */
export interface Execution {
  id: string;
  tool_id: string;
  status: string;
  arguments?: Record<string, unknown>;
  risk?: number | string;
  /** what the call would reach, e.g. net.fetch on api.openalex.org */
  capabilities?: { name: string; scope: string }[];
  decision?: { verdict?: string; rule?: string; reason?: string; approval_id?: string };
}

/** A Guardian approval request; it expires (`expires_at`, unix seconds) if nobody decides. */
export interface GuardianApproval {
  id: string;
  status: string;
  expires_at: number;
}

/** A knowledge-graph node: a research record (`record_ref`, `origin` = its research) or a shared work/concept. */
export interface GraphNode {
  id: string;
  kind: string;
  label: string;
  origin: string | null;
  record_ref: string | null;
  shared: boolean;
  props: Record<string, unknown>;
}

/** An edge: which research states it (`origin`) and the rule that produced it (`basis`). */
export interface GraphEdge {
  id: string;
  src: string;
  dst: string;
  kind: string;
  origin: string;
  basis: string;
}

export interface ResearchGraphView {
  research_id: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  /** other researches of the same project that share a work or a concept */
  linked_research: string[];
  truncated: boolean;
}

const id = (x: string) => encodeURIComponent(x);

export const researchApi = {
  list: () => api.get<{ items: ResearchBrief[]; enabled: boolean }>("/research?limit=12"),
  get: (r: string) => api.get<ResearchView>(`/research/${id(r)}`),
  run: (runId: string) => api.get<RunView>(`/research/runs/${id(runId)}`),
  /** start in the background: the run comes back `running` and is polled */
  create: (question: string) => api.post<RunView>("/research", { question, background: true }),
  cont: (r: string) => api.post<RunView>(`/research/${id(r)}/continue`, { background: true }),
  /** per item: completed | denied | expired (stale approval, never run) | failed */
  decide: (r: string, approve: string[], deny: string[]) =>
    api.post<{ results: { execution_id: string; status: string; error?: string }[] }>(`/research/${id(r)}/approvals`, {
      approve,
      deny,
    }),
  execution: (e: string) => api.get<Execution>(`/tools/executions/${id(e)}`),
  approvals: () => api.get<{ items: GuardianApproval[] }>("/guardian/approvals"),
  /** `around`: a character offset (an evidence location) the text window should include */
  source: (s: string, around?: number) =>
    api.get<SourceDetail>(`/research/sources/${id(s)}${around != null ? `?around=${Math.max(0, Math.floor(around))}` : ""}`),
  /** the user's decision on an evidence item (audited on the gateway) */
  setEvidence: (e: string, status: "user_verified" | "rejected", note = "") =>
    api.patch<unknown>(`/research/evidence/${id(e)}`, { status, note }),
  /** the research's knowledge graph, with same-project links */
  graph: (r: string) => api.get<ResearchGraphView>(`/knowledge/research/${id(r)}?connected=true`),
  /** a user document (txt, md, csv, docx, pdf; at most 10 MB); its content is untrusted */
  upload: (r: string, filename: string, contentBase64: string) =>
    api.post<SourceDetail>(`/research/${id(r)}/documents`, { filename, content_base64: contentBase64 }),
};
