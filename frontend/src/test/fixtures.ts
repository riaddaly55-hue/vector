import type { CapabilitiesResponse, SystemStatus } from "../api/types";

export const TOKEN = "a".repeat(43);

export const status: SystemStatus = {
  version: "0.1.0.dev1",
  profile: "edge-lite",
  environment: "development",
  admin_actions_enabled: true,
  uptime_s: 12,
  hardware: {
    os: "Linux", arch: "x86_64", python: "3.12.3", cpu_count: 2, cpu_model: "Intel Celeron N4020",
    has_avx2: false, mem_total_mb: 2800, mem_available_mb: 1400, disk_free_mb: 9000,
    is_crostini: true, process_rss_mb: 61.5, recommended_hud_tier: "balanced",
    recommended_max_heavy_jobs: 1, local_llm_feasible: false,
  },
  metrics: { cpu_percent: 34, mem_percent: 57, gpu_percent: null, load_percent: 84 },
  cpu_history: [10, 20, 30],
  guardian: { audit_ok: true, audit_records: 7, pending_approvals: 1 },
  events: { subscribers: 1 },
  capabilities: { M0: 0, M1: 40, M2: 3, M3: 11, M4: 0, M5: 0 },
};

export const caps: CapabilitiesResponse = {
  labels: { M0: "Proposed", M1: "Approved design", M2: "Implementation started", M3: "Implementation completed", M4: "Tested and verified", M5: "Production-ready" },
  items: [
    { id: "guardian.policy", name: "Guardian policy enforcement point", phase: 14, maturity: "M3", notes: "" },
    { id: "simulation.engine", name: "Simulation engine", phase: 10, maturity: "M1", notes: "" },
    { id: "hud.energy_core", name: "Energy Core", phase: 1, maturity: "M2", notes: "" },
    { id: "core.reasoning", name: "Reasoning engine", phase: 3, maturity: "M1", notes: "" },
    { id: "memory.short_long", name: "Memory", phase: 5, maturity: "M3", notes: "", depends_on: [] },
    { id: "knowledge_graph.explorer", name: "Interactive knowledge graph", phase: 5, maturity: "M1", notes: "", depends_on: ["memory.short_long", "core.reasoning"] },
  ],
};

export function mockFetch(routes: Record<string, unknown>, statusCode = 200) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = String(input).split("?")[0] ?? "";
    const key = Object.keys(routes).find((k) => url.endsWith(k));
    const body = key ? routes[key] : { detail: "not found" };
    return new Response(JSON.stringify(body), {
      status: key ? statusCode : 404,
      headers: { "Content-Type": "application/json" },
    });
  });
}
