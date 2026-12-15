/**
 * Missions workspace (Mission Engine v0): it shows what the backend recorded and sends decisions back;
 * it never runs a step itself. The API is mocked here; the real engine is exercised by the backend
 * tests and the browser end-to-end run.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import { parseCommand } from "../components/shell/command";
import { ApiError } from "../api/client";
import { I18nProvider } from "../i18n/I18n";
import { missionAr, missionEn } from "../i18n/missionMessages";
import { depths } from "../missions/api";
import type { Mission, MissionStep } from "../missions/types";

const api = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  create: vi.fn(),
  start: vi.fn(),
  decide: vi.fn(),
  cancel: vi.fn(),
  resume: vi.fn(),
  planner: vi.fn(),
  plan: vi.fn(),
  planJob: vi.fn(),
  modelApprovals: vi.fn(),
  decideModel: vi.fn(),
}));
vi.mock("../missions/api", async (orig) => ({ ...(await orig<typeof import("../missions/api")>()), missionsApi: api }));

import MissionWorkspace from "../missions/MissionWorkspace";

const step = (id: string, over: Partial<MissionStep> = {}): MissionStep => ({
  id, title: `step ${id}`, purpose: "", owner: "engineering", tool_id: "reality.simulate", depends_on: [],
  epistemic: "computed_by_solver", required: true, status: "pending", execution_id: null, approval_id: null,
  decision: { verdict: "", rule: "", reason: "" }, summary: "", artifacts: {}, check_results: [], error: {},
  duration_ms: null, ...over,
});

const mission = (over: Partial<Mission> = {}): Mission => ({
  id: "msn_1", title: "Gear train", objective: "two gears 20/50", template: "gear_train_investigation",
  status: "awaiting_approval", running: false, digest: "abcdef0123456789", interpretation: {},
  assumptions: ["kinematics only"], limitations: ["not a validated design"],
  steps: [
    step("S1", { owner: "user", tool_id: "reality.create", status: "completed", artifacts: { scene_id: "scn_9" },
      decision: { verdict: "allow", rule: "R1", reason: "" }, summary: "2 gears meshed", duration_ms: 40,
      check_results: [{ id: "meshed", description: "gears mesh", status: "passed", observed: true, expected: true, detail: "" }] }),
    step("S2", { depends_on: ["S1"], status: "completed" }),
    step("S3", { owner: "mathematics", tool_id: "science.evaluate_model", status: "completed" }),
    step("S4", { owner: "research", tool_id: "web.search_scholarly", status: "awaiting_approval", required: false,
      decision: { verdict: "ask", rule: "network", reason: "R2 needs approval" } }),
  ],
  cross_check_results: [{ id: "output_speed", description: "solver vs maths", status: "passed", observed: -600, expected: -600, detail: "" }],
  verification: {}, report: "", created_at: "", updated_at: "", ...over,
});

const ui = (props: Partial<Parameters<typeof MissionWorkspace>[0]> = {}) =>
  render(
    <I18nProvider initial="en">
      <MissionWorkspace missionId="msn_1" onClose={() => undefined} pollMs={20} {...props} />
    </I18nProvider>,
  );

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.list.mockResolvedValue({ items: [] });
  api.planner.mockResolvedValue({ model_available: false });
});

describe("missions workspace", () => {
  it("lays steps out by dependency depth", () => {
    expect(depths([{ id: "S1", depends_on: [] }, { id: "S2", depends_on: ["S1"] }, { id: "S3", depends_on: ["S2", "S1"] }]))
      .toEqual({ S1: 0, S2: 1, S3: 2 });
  });

  it("shows agents, tools, Guardian decisions and cross-checks, and sends an approval", async () => {
    api.get.mockResolvedValue(mission());
    const done = mission({ status: "completed", steps: mission().steps.map((s) => ({ ...s, status: "completed" as const })),
      verification: { objective_achieved: true, statement: "All checks passed." }, report: "# Mission report" });
    api.decide.mockResolvedValue(done);
    const open = vi.fn();
    ui({ onOpenModeling: open });
    await screen.findByTestId("step-S4");
    expect(screen.getByTestId("step-S1").textContent).toContain("you (your stated values)");
    expect(screen.getByTestId("step-S1").textContent).toContain("allow · R1");
    expect(screen.getByTestId("check-output_speed").textContent).toContain("-600 vs -600");
    expect(screen.getByTestId("mission-approval").textContent).toContain("R2 needs approval");
    api.get.mockResolvedValue(done);
    fireEvent.click(screen.getByTestId("approve-S4"));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("msn_1", ["S4"], []));
    await waitFor(() => expect(screen.getByTestId("mission-status").textContent).toBe("completed"));
    expect(screen.queryByTestId("mission-approval")).toBeNull();
    expect(screen.getByText("All checks passed.")).toBeTruthy();
    fireEvent.click(screen.getByTestId("mission-open-scene"));
    expect(open).toHaveBeenCalledWith("scn_9");
  });

  it("polls only while the mission is active", async () => {
    api.get.mockResolvedValue(mission({ status: "running", running: true }));
    ui();
    await waitFor(() => expect(api.get.mock.calls.length).toBeGreaterThan(2));
    api.get.mockResolvedValue(mission({ status: "failed" }));
    await waitFor(() => expect(screen.getByTestId("mission-status").textContent).toBe("failed"));
    const n = api.get.mock.calls.length;
    await act(() => new Promise((r) => setTimeout(r, 120)));
    expect(api.get.mock.calls.length).toBe(n);
  });

  it("creates and starts a mission from an objective, and shows a refusal honestly", async () => {
    api.create.mockRejectedValueOnce(new ApiError(422, "nothing is assumed", {
      code: "needs_input", question: "What is the driver gear's speed in rpm?", missing: ["driver_speed_rpm"],
    }));
    ui({ missionId: null });
    fireEvent.change(screen.getByTestId("mission-objective"), { target: { value: "two gears 20/50 module 2" } });
    fireEvent.click(screen.getByTestId("mission-start"));
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "What is the driver gear's speed in rpm? (driver_speed_rpm)");
    api.create.mockResolvedValueOnce(mission({ status: "running", running: true }));
    api.get.mockResolvedValue(mission({ status: "completed" }));
    fireEvent.click(screen.getByTestId("mission-start"));
    await waitFor(() => expect(api.create).toHaveBeenLastCalledWith("two gears 20/50 module 2", true));
    await screen.findByTestId("step-S1");
  });

  it("plans with the model: shows each model call, asks before it, and opens the validated mission", async () => {
    api.planner.mockResolvedValue({ model_available: true });
    const trace = (n: number) => ({
      calls: Array.from({ length: n }, (_, i) => ({
        stage: i === 0 ? "understand" : "plan", actor: "agent:planning", provider: "openai_compat", model: "local-4b",
        latency_ms: 40000, input_tokens: 800, output_tokens: 300, decision_id: "d", cost_usd: 0, parsed: true,
      })),
      rejected_attempts: n > 1 ? [["S3: argument ratio = 2.5 is not a stated value"]] : [],
      model_latency_ms: 40000 * n, input_tokens: 800 * n, output_tokens: 300 * n, cost_usd: 0,
    });
    const job = { id: "plan_1", objective: "two gears 20/50", mission_id: null, error: null, memories: [] };
    api.plan.mockResolvedValue({ ...job, status: "awaiting_approval", trace: trace(0),
      approval: { approval_id: "a1", actor: "agent:planning", what: "model.invoke" } });
    api.planJob.mockResolvedValueOnce({ ...job, status: "awaiting_approval", trace: trace(0),
      approval: { approval_id: "a1", actor: "agent:planning", what: "model.invoke" } });
    api.decideModel.mockResolvedValue({ approval_id: "a1", actor: "agent:planning", what: "model.invoke" });
    ui({ missionId: null, pollMs: 1000 });
    fireEvent.change(screen.getByTestId("mission-objective"), { target: { value: "two gears 20/50" } });
    fireEvent.click(await screen.findByTestId("mission-plan"));
    await waitFor(() => expect(api.plan).toHaveBeenCalledWith("two gears 20/50", false));
    fireEvent.click(await screen.findByTestId("approve-model"));
    await waitFor(() => expect(api.decideModel).toHaveBeenCalledWith("a1", true));
    const planned = mission({
      status: "draft", origin: "dynamic", template: "dynamic",
      values: [{ name: "driver_teeth", value: 20, unit: "", source: "objective" }],
      planning: trace(2),
      outcome: { text: "Output -600 rpm.", by: "agent:coordinator", grounded: false, ungrounded_numbers: ["612"],
        provider: "openai_compat", model: "local-4b" },
    });
    api.planJob.mockResolvedValue({ ...job, status: "planned", mission_id: "msn_1", trace: trace(2), approval: null });
    api.get.mockResolvedValue(planned);
    await screen.findByTestId("step-S1", undefined, { timeout: 3000 });
    expect(screen.getByTestId("mission-values").textContent).toContain("driver_teeth = 20");
    expect(screen.getAllByTestId("model-calls")[0]?.textContent).toContain("agent:planning");
    expect(screen.getByTestId("mission-outcome").getAttribute("data-grounded")).toBe("false");
    expect(screen.getByTestId("mission-outcome").textContent).toContain("612");
  });

  it("is opened by name in both languages and has every string in Arabic", () => {
    expect(parseCommand("Vector, open missions")).toEqual({ kind: "missions" });
    expect(parseCommand("افتح المهام")).toEqual({ kind: "missions" });
    expect(Object.keys(missionAr).sort()).toEqual(Object.keys(missionEn).sort());
    for (const v of Object.values(missionAr)) expect(v.trim()).not.toBe("");
  });

  it("shows the team's handoffs, verification gates, root causes and per-agent activity", async () => {
    api.get.mockResolvedValue(mission({
      status: "completed_with_issues", template: "gear_train_team", origin: "template",
      steps: [
        step("S2", { status: "completed", gates: ["centre_1_2"], duration_ms: 12 }),
        step("S4", { owner: "data_analysis", tool_id: "science.statistics", depends_on: ["S2"], status: "completed" }),
        step("S5", { owner: "research", tool_id: "web.search_scholarly", depends_on: ["S4"], status: "skipped", gates: ["trajectory_speed"],
          error: { code: "verification_gate_failed", message: "gate trajectory_speed failed",
            root_cause: { gate: "trajectory_speed", agent: "verification", status: "failed" } } }),
      ],
      handoffs: [{ from_step: "S2", from_agent: "engineering", to_step: "S4", to_agent: "data_analysis",
        ref: "S2.data.outputs.times_s", kind: "list", preview: "[0, 0.1, 0.2, …] (21 items)", size: 21, status: "valid", detail: "" }],
      gate_results: [{ id: "trajectory_speed", owner: "verification", status: "failed", observed: 600, expected: -600, detail: "", blocks: ["S5"] }],
      outcome: { error: { code: "no_model" }, agents: [
        { agent: "engineering", step_ids: ["S2"], tools: ["reality.simulate"], steps_assigned: 1, steps_completed: 1, steps_failed: 0,
          steps_refused: 0, cross_checks_passed: 1, cross_checks_failed: 0, handoffs_sent: 1, duration_ms: 12 },
        { agent: "verification", step_ids: [], tools: [], steps_assigned: 0, steps_completed: 0, steps_failed: 0,
          steps_refused: 0, cross_checks_passed: 1, cross_checks_failed: 1, gates_passed: 0, gates_failed: 1 },
      ] },
    }));
    ui();
    await screen.findByTestId("mission-agents");
    expect(screen.getByTestId("mission-origin").textContent).toContain("deterministic template");
    expect(screen.getByTestId("mission-handoffs").textContent).toContain("S2 (engineering) → S4 (data_analysis)");
    expect(screen.getByTestId("step-S4").textContent).toContain("S2 · engineering");
    expect(screen.getByTestId("cause-S5").textContent).toContain("trajectory_speed (verification · failed)");
    expect(screen.getByTestId("step-S2").textContent).toContain("⛉ centre_1_2");
    expect(screen.getByTestId("mission-gates").textContent).toContain("trajectory_speed");
    expect(screen.getByTestId("agent-verification").textContent).toContain("0✓ 1✕");
    expect(screen.getByTestId("agent-engineering").textContent).toContain("12 ms");
    expect(screen.getByTestId("mission-outcome-none").textContent).toContain("no_model");
  });

  it("renders a templated mission whose planning record is empty", async () => {
    api.get.mockResolvedValue(mission({ origin: "template", planning: {} as Mission["planning"], status: "completed" }));
    ui();
    await screen.findByTestId("step-S1");
    expect(screen.queryByTestId("model-calls")).toBeNull();
  });

  it("starts the specialist team template when asked", async () => {
    api.get.mockResolvedValue(mission());
    api.create.mockResolvedValue(mission({ id: "msn_2" }));
    ui({ missionId: null });
    fireEvent.change(screen.getByTestId("mission-objective"), { target: { value: "gears 20/50, module 2 mm, 1500 rpm" } });
    fireEvent.click(screen.getByTestId("mission-team"));
    fireEvent.click(screen.getByTestId("mission-start"));
    await waitFor(() => expect(api.create).toHaveBeenCalledWith("gears 20/50, module 2 mm, 1500 rpm", true, "gear_train_team"));
  });

  it("offers resume for a mission the gateway stopped mid-run, and runs nothing until asked", async () => {
    const cut = mission({ status: "interrupted", steps: [
      step("S1", { status: "failed", error: { code: "interrupted", message: "the gateway stopped" } }),
      step("S2", { depends_on: ["S1"] }),
    ] });
    api.get.mockResolvedValue(cut);
    ui();
    await screen.findByTestId("mission-resume");
    expect(screen.getByTestId("mission-status").textContent).toBe("interrupted — waiting for you");
    expect(api.resume).not.toHaveBeenCalled();
    api.resume.mockResolvedValue(mission({ status: "running", running: true }));
    fireEvent.click(screen.getByTestId("mission-resume"));
    await waitFor(() => expect(api.resume).toHaveBeenCalledWith("msn_1"));
  });
});
