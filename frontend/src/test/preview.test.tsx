/**
 * Integrated Preview: every domain card reads its live status from the gateway, Try panels send exactly one
 * real request and show what came back (including refusals and Guardian holds), endpoints still being built
 * show the real 404, and nothing starts a camera or a microphone. API mocked.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { vi } from "vitest";
import { ApiError } from "../api/client";
import { I18nProvider } from "../i18n/I18n";
import type { Lang } from "../i18n/messages";

const api = vi.hoisted(() => ({
  systemStatus: vi.fn(),
  capabilities: vi.fn(),
  tools: vi.fn(),
  probe: vi.fn(),
  understand: vi.fn(),
  route: vi.fn(),
  providers: vi.fn(),
  agents: vi.fn(),
  memoryCapabilities: vi.fn(),
  memorySearch: vi.fn(),
  missionTemplates: vi.fn(),
  research: vi.fn(),
  scienceStatus: vi.fn(),
  propose: vi.fn(),
  execution: vi.fn(),
  simulate: vi.fn(),
  discoveryCapabilities: vi.fn(),
  discoveryInterpret: vi.fn(),
  geometryCapabilities: vi.fn(),
  geometryCreate: vi.fn(),
  geometryCheck: vi.fn(),
  realityScenes: vi.fn(),
  programmingCapabilities: vi.fn(),
  programmingInspect: vi.fn(),
  voiceStatus: vi.fn(),
  perceptionStatus: vi.fn(),
  approvals: vi.fn(),
  auditVerify: vi.fn(),
  home: vi.fn(),
  homeDevices: vi.fn(),
  homeCommand: vi.fn(),
  simulationDomains: vi.fn(),
  simulateDomain: vi.fn(),
  cadPlate: vi.fn(),
  cadCapabilities: vi.fn(),
  forgeStatus: vi.fn(),
  forgeAssembly: vi.fn(),
  forgeFea: vi.fn(),
  forgeMaterials: vi.fn(),
  forgeBody: vi.fn(),
  forgeMultibody: vi.fn(),
  analyzeDataset: vi.fn(),
  spatialCapabilities: vi.fn(),
}));
vi.mock("../preview/api", async (orig) => ({ ...(await orig<typeof import("../preview/api")>()), previewApi: api }));

import { parseCommand } from "../components/shell/command";
import { messages } from "../i18n/messages";
import PreviewWorkspace from "../preview/PreviewWorkspace";
import { DOMAINS } from "../preview/domains";
import { previewAr, previewEn } from "../preview/messages";
import { decaySpec, parseNumbers, plantedCsv, plateReference, sphereSpec } from "../preview/TryPanels";

const status = {
  version: "0.1", profile: "dev", environment: "local", admin_actions_enabled: true, chat_enabled: false, uptime_s: 1,
  hardware: { os: "linux", cpu_count: 4, mem_total_mb: 8000 }, guardian: { audit_ok: true, audit_records: 3, pending_approvals: 0 },
  events: { subscribers: 0 }, capabilities: {}, providers: { configured: [], count: 0 },
};

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.systemStatus.mockResolvedValue(status);
  api.capabilities.mockResolvedValue({
    labels: { M0: "Proposed", M1: "Approved design", M2: "Started", M3: "Completed", M4: "Tested", M5: "Production" },
    items: [
      { id: "scicomp.engine", name: "Scientific computing engine", phase: 1, maturity: "M2", notes: "" },
      { id: "runtime.hybrid", name: "Local/cloud/hybrid placement", phase: 1, maturity: "M1", notes: "" },
    ],
  });
  api.tools.mockResolvedValue({ items: [{}, {}], execution_enabled: true, max_concurrent: 2 });
  api.probe.mockRejectedValue(new ApiError(404, "Not Found"));
  api.providers.mockResolvedValue({ items: [{ id: "local" }] });
  api.agents.mockResolvedValue({ items: [{ id: "researcher", enabled: true }, { id: "coder", enabled: false }] });
  api.memoryCapabilities.mockResolvedValue({ retrieval: { semantic_vector: false } });
  api.missionTemplates.mockResolvedValue({ templates: ["research_brief"], schema: "mission.v0" });
  api.research.mockResolvedValue({ items: [], enabled: true });
  api.scienceStatus.mockResolvedValue({
    operations: {
      "science.statistics": { available: true, summary: "", requires: [] },
      "math.solve": { available: false, summary: "", requires: ["sympy"] },
      "science.simulate_ode": { available: false, summary: "", requires: ["numpy", "scipy"] },
    },
  });
  api.discoveryCapabilities.mockResolvedValue({ runs_experiments: false });
  api.geometryCapabilities.mockResolvedValue({ available_engines: ["science.evaluate_model"], not_supported: ["booleans"] });
  api.realityScenes.mockResolvedValue({ items: [{ scene_id: "scn_1", name: "Gear train", scene_version: 2 }] });
  api.programmingCapabilities.mockResolvedValue({ executes_code: false });
  api.voiceStatus.mockResolvedValue({ enabled: false, extra_installed: false, ready: false });
  api.perceptionStatus.mockResolvedValue({ enabled: true, camera: "off", stores_frames: false, gesture_mode: "off", models: [], spatial: {} });
  api.approvals.mockResolvedValue({ items: [] });
  api.auditVerify.mockResolvedValue({ ok: true, records: 3 });
  api.simulationDomains.mockResolvedValue({ items: [] });
  api.cadCapabilities.mockResolvedValue({ operations: [], formats: [] });
  api.spatialCapabilities.mockResolvedValue({ tools: ["spatial.calibrate"], tracking: "none", face_recognition: false });
  api.home.mockResolvedValue({ simulated: true, adapters: ["simulator"], devices: 8, rooms: 5, execution_enabled: true });
  api.forgeStatus.mockResolvedValue({ cad_available: true, fea_available: true, templates: ["robot_arm", "two_bar_linkage"], materials: 50, indices: {} });
});

const ui = (lang: Lang = "en", onOpen = vi.fn()) => {
  render(
    <I18nProvider initial={lang}>
      <PreviewWorkspace onClose={() => undefined} onOpen={onOpen} />
    </I18nProvider>,
  );
  return onOpen;
};

describe("integrated preview", () => {
  it("shows every approved domain with registry maturity, live status and honest probes", async () => {
    ui();
    expect(DOMAINS).toHaveLength(28);
    for (const d of DOMAINS) expect(screen.getByTestId(`pv-card-${d.id}`)).toBeTruthy();
    const sci = screen.getByTestId("pv-card-science");
    await waitFor(() => expect(within(sci).getByText(/M2 · Started/)).toBeTruthy());
    // live status is the gateway's: 1 of 3 operations available here
    await waitFor(() => expect(within(screen.getByTestId("pv-status-science")).getByText("1 / 3")).toBeTruthy());
    expect(within(screen.getByTestId("pv-card-memory")).getAllByText(/not in the registry/)).toHaveLength(3);
    // the simulation solver is missing in this build: the card says so instead of offering a fake run
    await waitFor(() => expect(screen.getByTestId("pv-level-simulation").getAttribute("data-level")).toBe("err"));
    // smart home: the gateway's own status, labelled simulated
    await waitFor(() => expect(screen.getByTestId("pv-status-smarthome").textContent).toContain("simulator"));
    expect(screen.getByTestId("pv-level-smarthome").getAttribute("data-level")).toBe("warn");
  });

  it("runs descriptive statistics through the tool service and checks the mean against the inputs", async () => {
    api.propose.mockResolvedValue({
      id: "ex_1", tool_id: "science.statistics", status: "completed", approval_id: null,
      result: { output: { result: { descriptive: { mean: 5, n: 8 } }, verification: { status: "verified" } } },
    });
    ui();
    fireEvent.click(screen.getByTestId("pv-stats-run"));
    await waitFor(() => expect(api.propose).toHaveBeenCalledWith("science.statistics", { analysis: "describe", x: [2, 4, 4, 4, 5, 5, 7, 9] }));
    const res = await screen.findByTestId("pv-result");
    expect(within(res).getByTestId("pv-row-mean").textContent).toBe("5");
    expect(within(res).getByTestId("pv-row-Independent reference").textContent).toBe("5");
    expect(within(res).getByTestId("pv-row-check").textContent).toBe("agrees");
  });

  it("says when Guardian holds an operation and links to the approvals", async () => {
    api.propose.mockResolvedValue({ id: "ex_2", tool_id: "math.solve", status: "awaiting_approval", approval_id: "apr_9", result: null });
    const onOpen = ui();
    fireEvent.click(screen.getByTestId("pv-solve-run"));
    const held = await screen.findByTestId("pv-awaiting");
    expect(held.textContent).toContain("apr_9");
    fireEvent.click(within(held).getByText("Open approvals"));
    expect(onOpen).toHaveBeenCalledWith("approvals");
  });

  it("shows refusals as the gateway sent them", async () => {
    api.simulate.mockRejectedValue(new ApiError(403, "tools are disabled in this profile", { code: "tools_disabled" }));
    ui();
    fireEvent.click(screen.getByTestId("pv-sim-run"));
    const err = await screen.findByTestId("pv-error");
    expect(err.textContent).toContain("HTTP 403");
    expect(err.textContent).toContain("tools_disabled");
    expect(api.simulate).toHaveBeenCalledWith(decaySpec(0.5));
  });

  it("creates a sphere, checks it and compares the volume with 4/3·π·r³", async () => {
    const v = (4 / 3) * Math.PI * 0.05 ** 3;
    api.geometryCreate.mockResolvedValue({ execution: { id: "ex_3", status: "completed" }, output: { geometry_id: "geo_1" } });
    api.geometryCheck.mockResolvedValue({
      execution: { id: "ex_4", status: "completed" },
      output: { geometry_id: "geo_1", data: { checks: { volume_total_m3: v, verdict: "consistent_in_model" } } },
    });
    ui();
    fireEvent.click(screen.getByTestId("pv-cad-run"));
    await waitFor(() => expect(api.geometryCheck).toHaveBeenCalledWith("geo_1"));
    expect(api.geometryCreate).toHaveBeenCalledWith(sphereSpec(50));
    const card = screen.getByTestId("pv-card-cad");
    await waitFor(() => expect(within(card).getByTestId("pv-row-check").textContent).toBe("agrees"));
  });

  it("links to existing workspaces, renders Arabic right-to-left and never starts a camera or microphone", async () => {
    const gum = vi.fn();
    Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: gum }, configurable: true });
    const onOpen = ui("ar");
    expect(screen.getByTestId("preview").getAttribute("dir")).toBe("rtl");
    expect(screen.getByRole("dialog", { name: "المعاينة المتكاملة" })).toBeTruthy();
    fireEvent.click(screen.getByTestId("pv-open-research"));
    expect(onOpen).toHaveBeenCalledWith("research");
    fireEvent.click(screen.getByTestId("pv-open-vision"));
    expect(onOpen).toHaveBeenCalledWith("spatial");
    await waitFor(() => expect(api.perceptionStatus).toHaveBeenCalled());
    expect(gum).not.toHaveBeenCalled();
  });

  it("filters domains and keeps both string tables complete", () => {
    ui();
    fireEvent.change(screen.getByLabelText("Filter domains"), { target: { value: "memory" } });
    expect(screen.getByTestId("pv-card-memory")).toBeTruthy();
    expect(screen.queryByTestId("pv-card-voice")).toBeNull();
    expect(Object.keys(previewAr).sort()).toEqual(Object.keys(previewEn).sort());
    expect(parseNumbers("1, 2 ،3")).toEqual([1, 2, 3]);
    expect(parseNumbers("1, x")).toBeNull();
  });

  it("opens from the command bar in English and Arabic, and its strings are in the shared tables", () => {
    expect(parseCommand("open preview")).toEqual({ kind: "preview" });
    expect(parseCommand("افتح المعاينة")).toEqual({ kind: "preview" });
    expect(messages.en["pv.title"]).toBe(previewEn["pv.title"]);
    expect(messages.ar["pv.title"]).toBe(previewAr["pv.title"]);
  });

  it("sends a simulated light command through Guardian and shows the verified result", async () => {
    api.homeCommand.mockResolvedValue({
      simulated: true,
      execution: { id: "exe-9", status: "completed", approval_id: null, result: { output: { verification: "verified" } } },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-home-light-run"));
    await waitFor(() => expect(api.homeCommand).toHaveBeenCalledWith("sim.living_room.light", "turn_on"));
    const card = screen.getByTestId("pv-card-smarthome");
    await waitFor(() => expect(within(card).getByTestId("pv-row-verification").textContent).toBe("verified"));
  });

  it("runs a cantilever through the structural solver and shows PL³/3EI beside it", async () => {
    api.simulateDomain.mockResolvedValue({
      execution: { id: "exe-s", status: "completed", approval_id: null, error: null },
      // the real response shape: the solver reports the displacement magnitude under max.displacement
      simulation: { simulation_id: "sim-1", verification_status: "numerically_verified", max: { displacement: { node: "n4", value: 0.00166666666667 } } },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-beam-run"));
    await waitFor(() => expect(api.simulateDomain).toHaveBeenCalledWith("structural", expect.objectContaining({ point_loads: [{ node: "n4", fy: -1000 }] })));
    const card = screen.getByTestId("pv-card-simdomains");
    await waitFor(() => expect(within(card).getByTestId("pv-row-verification").textContent).toBe("numerically_verified"));
    // −1000·8 / (3·200e9·8e-6)
    expect(within(card).getByText(/PL³\/3EI/)).toBeTruthy();
    expect(within(card).getByTestId("pv-row-check").textContent).toBe("agrees");
  });

  it("marks a plane-wall mean temperature that is off the closed form as differing", async () => {
    api.simulateDomain.mockResolvedValue({
      execution: { id: "exe-t", status: "completed", approval_id: null, error: null },
      simulation: { simulation_id: "sim-2", verification_status: "numerically_verified", summary: { mean: 351, min: 300, max: 400 } },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-wall-run"));
    const card = screen.getByTestId("pv-card-simdomains");
    await waitFor(() => expect(within(card).getByTestId("pv-row-check").textContent).toBe("differs"));
  });

  it("builds the plate mesh and shows the 32-gon and circle references beside the backend volume", async () => {
    const ref = plateReference();
    expect(ref.polygon).toBeCloseTo(74302.8438782, 4); // the value the backend reported for this plate
    expect(ref.circle).toBeLessThan(ref.polygon);
    api.cadPlate.mockResolvedValue({
      execution: { id: "exe-p", status: "completed", approval_id: null },
      output: { verdict: "valid", text: "Plate plate: valid", data: { report: { properties: { display: { volume: 74302.8438782 } } } } },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-plate-run"));
    const card = screen.getByTestId("pv-card-cadmesh");
    await waitFor(() => expect(within(card).getByTestId("pv-row-verdict").textContent).toBe("valid"));
  });

  it("sends a planted table to pattern discovery", async () => {
    const csv = plantedCsv();
    expect(csv.split("\n")).toHaveLength(61);
    api.analyzeDataset.mockResolvedValue({
      execution: { id: "exe-d", status: "completed", approval_id: null },
      output: { status_counts: { survived: 2 }, hypothesis_label: "HYPOTHESIS", text: "F1 y tends to increase as x increases" },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-dataset-run"));
    await waitFor(() => expect(api.analyzeDataset).toHaveBeenCalledWith(csv));
    const card = screen.getByTestId("pv-card-datasets");
    await waitFor(() => expect(within(card).getAllByText(/y tends to increase/).length).toBeGreaterThan(0));
  });

  it("ranks materials by an Ashby index through the tool service", async () => {
    api.forgeMaterials.mockResolvedValue({
      execution: { id: "exe-m", status: "completed", approval_id: null },
      output: { verdict: "data", text: "", data: { index: "stiff_light_beam", formula: "E^½/ρ", ranked: [{ id: "cfrp-ud", name: "CFRP (UD)", index: 0.0079 }] } },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-ashby-run"));
    await waitFor(() => expect(api.forgeMaterials).toHaveBeenCalledWith({ action: "select", index: "stiff_light_beam", limit: 8 }));
    const card = screen.getByTestId("pv-card-materials");
    await waitFor(() => expect(within(card).getByText(/1\. CFRP \(UD\)/)).toBeTruthy());
  });

  it("draws the generic body model's posture with its centre of mass", async () => {
    api.forgeBody.mockResolvedValue({
      execution: { id: "exe-b", status: "completed", approval_id: null },
      output: {
        verdict: "data",
        text: "centre of mass 1.006 m high (0.575 of stature), over the feet - generic adult model",
        data: {
          com_m: [0.002, 1.006],
          com_height_fraction: 0.5746,
          joints: { heel: [-0.07, 0], toe: [0.2, 0], ankle: [0, 0.07], knee: [0, 0.5], hip: [0, 0.93], shoulder: [0, 1.43], vertex: [0, 1.75], elbow: [0, 1.1], wrist: [0, 0.85], fingertip: [0, 0.66] },
          warnings: [],
          sources: ["D. A. Winter, Biomechanics and Motor Control of Human Movement, 4th ed."],
        },
      },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-body-stand-run"));
    await waitFor(() => expect(api.forgeBody).toHaveBeenCalledWith({ height_m: 1.75, mass_kg: 70, action: "pose" }));
    const card = screen.getByTestId("pv-card-body");
    await waitFor(() => expect(within(card).getByTestId("body-figure")).toBeTruthy());
    expect(within(card).getByTestId("body-com")).toBeTruthy();
    // review: the standing figure was clipped below the hip; every drawn point must lie inside the viewBox
    const svg = within(card).getByTestId("body-figure");
    const [, , vw, vh] = (svg.getAttribute("viewBox") ?? "").split(" ").map(Number);
    for (const el of Array.from(svg.querySelectorAll("line, circle"))) {
      for (const [a, lim] of [["x1", vw], ["x2", vw], ["cx", vw], ["y1", vh], ["y2", vh], ["cy", vh]] as const) {
        const v = el.getAttribute(a);
        if (v !== null) expect(Number(v)).toBeGreaterThanOrEqual(-0.01), expect(Number(v)).toBeLessThanOrEqual(lim! + 0.01);
      }
    }
    expect(within(card).getAllByText(/0\.575 of stature/).length).toBeGreaterThan(0);
  });

  it("builds a generic robot arm and reports the engine's verdict", async () => {
    api.forgeAssembly.mockResolvedValue({
      execution: { id: "exe-a", status: "completed", approval_id: null },
      output: { verdict: "verified", text: "forge.cad_assembly: verified", data: { job: "fj_0123456789abcdef", mass_properties: { mass_kg: 2.5 } }, artifacts: [{ name: "robot_arm.step" }, { name: "result.json" }] },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-forge-arm-run"));
    await waitFor(() => expect(api.forgeAssembly).toHaveBeenCalledWith("robot_arm"));
    const card = screen.getByTestId("pv-card-forgecad");
    await waitFor(() => expect(within(card).getByTestId("pv-row-verdict").textContent).toBe("verified"));
    expect(within(card).getByTestId("pv-row-files").textContent).toBe("robot_arm.step");
  });

  it("runs the cantilever FEA benchmark and shows the closed-form comparison", async () => {
    api.forgeFea.mockResolvedValue({
      execution: { id: "exe-f", status: "completed", approval_id: null },
      output: {
        verdict: "verified",
        text: "forge.fea: verified",
        data: { job: "fj_00112233445566aa", mesh: { nodes: 4321 }, reference: { difference_pct: -0.78, tolerance_pct: 2 } },
        artifacts: [{ name: "fea.inp" }],
      },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-fea-cantilever-run"));
    await waitFor(() => expect(api.forgeFea).toHaveBeenCalledWith("cantilever", "static"));
    const card = screen.getByTestId("pv-card-forgefea");
    await waitFor(() => expect(within(card).getByTestId("pv-row-verdict").textContent).toBe("verified"));
    expect(within(card).getByText(/-0\.78 % \(≤ 2 %\)/)).toBeTruthy();
    fireEvent.click(screen.getByTestId("pv-fea-modal-run"));
    await waitFor(() => expect(api.forgeFea).toHaveBeenCalledWith("cantilever", "modal"));
  });
  it("runs a multibody benchmark and opens the twin panel from the card", async () => {
    api.forgeMultibody.mockResolvedValue({
      execution: { id: "exe-m", status: "completed", approval_id: null },
      output: {
        verdict: "verified",
        text: "slider-crank: max piston error 0.00026 mm vs the closed form",
        data: { job: "fj_0123456789abcdef", reference: { quantity: "max piston position error (mm)", computed: 0.00026, expected: 0 } },
        artifacts: [],
      },
    });
    ui();
    fireEvent.click(await screen.findByTestId("pv-mb-slider-run"));
    await waitFor(() => expect(api.forgeMultibody).toHaveBeenCalledWith({ kind: "benchmark", benchmark: { name: "slider_crank" } }));
    const card = screen.getByTestId("pv-card-multibody");
    await waitFor(() => expect(within(card).getAllByText(/max piston/).length).toBeGreaterThan(0));
    fireEvent.click(within(card).getByTestId("pv-mb-twin"));
    expect(await within(card).findByTestId("twin-panel")).toBeTruthy();
  });
});
