export type Maturity = "M0" | "M1" | "M2" | "M3" | "M4" | "M5";

export interface HardwareProfile {
  os: string;
  arch: string;
  python: string;
  cpu_count: number;
  cpu_model: string | null;
  has_avx2: boolean | null;
  mem_total_mb: number | null;
  mem_available_mb: number | null;
  disk_free_mb: number | null;
  is_crostini: boolean;
  process_rss_mb: number | null;
  recommended_hud_tier: "static" | "low" | "balanced" | "ultra";
  recommended_max_heavy_jobs: number;
  local_llm_feasible: boolean;
}

export interface Metrics {
  cpu_percent: number | null;
  mem_percent: number | null;
  gpu_percent: number | null;
  load_percent: number | null;
}

export interface SystemStatus {
  version: string;
  profile: string;
  environment: string;
  admin_actions_enabled: boolean;
  /** Conversation WebSocket available (false in the preview profile). */
  chat_enabled?: boolean;
  uptime_s: number;
  hardware: HardwareProfile;
  metrics?: Metrics;
  cpu_history?: (number | null)[];
  guardian: { audit_ok: boolean; audit_records: number; pending_approvals: number };
  events: { subscribers: number };
  capabilities: Record<Maturity, number>;
}

export interface Capability {
  id: string;
  name: string;
  phase: number;
  maturity: Maturity;
  notes: string;
  depends_on?: string[];
  feasibility?: "high" | "medium" | "low" | null;
  complexity?: "low" | "medium" | "high" | "very_high" | null;
  priority?: "P0" | "P1" | "P2" | "P3" | null;
  hardware?: string;
  security?: string;
}

export interface CapabilitiesResponse {
  labels: Record<Maturity, string>;
  items: Capability[];
}

export interface ApprovalItem {
  id: string;
  actor: string;
  tool: string;
  summary: string;
  risk: string;
  reason: string;
  status: string;
  expires_at: number;
}

export interface VectorEvent {
  id: string;
  topic: string;
  ts: string;
  source: string;
  payload: Record<string, unknown>;
}
