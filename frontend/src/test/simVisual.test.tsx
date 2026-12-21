import { render, screen, waitFor } from "@testing-library/react";
import { I18nProvider } from "../i18n/I18n";
import { SimulationVisual } from "../sim/SimulationVisual";
import { deformedElement, eng, hermite, niceScale, ramp } from "../sim/visual";
import { cantileverSpec } from "../preview/TryPanels";

/** A stored solver result for the preview cantilever at P = 10 kN (copied from a real run). */
const BEAM_RESULT = {"displacements": {"n0": {"rz": 0.0, "ux": 0.0, "uy": 0.0}, "n1": {"rz": -0.00546875, "ux": 0.0, "uy": -0.00143229166667}, "n2": {"rz": -0.009375, "ux": 0.0, "uy": -0.00520833333333}, "n3": {"rz": -0.01171875, "ux": 0.0, "uy": -0.010546875}, "n4": {"rz": -0.0125, "ux": 0.0, "uy": -0.0166666666667}}, "members": {"e0": {"axial_force_end": -0.0, "axial_force_start": -0.0, "length": 0.5, "max_abs_axial_force": 0.0, "max_abs_moment": 20000.0, "max_moment_at": 0.0, "max_stress": 250000000.0, "moment_end": -15000.0, "moment_start": -20000.0, "safety_factor": 1.0, "shear_end": 10000.0, "shear_start": 10000.0, "state": "unloaded", "type": "beam"}, "e1": {"axial_force_end": -0.0, "axial_force_start": -0.0, "length": 0.5, "max_abs_axial_force": 0.0, "max_abs_moment": 15000.0, "max_moment_at": 0.0, "max_stress": 187500000.0, "moment_end": -10000.0, "moment_start": -15000.0, "safety_factor": 1.33333333333, "shear_end": 10000.0, "shear_start": 10000.0, "state": "unloaded", "type": "beam"}, "e2": {"axial_force_end": -0.0, "axial_force_start": -0.0, "length": 0.5, "max_abs_axial_force": 0.0, "max_abs_moment": 10000.0, "max_moment_at": 0.0, "max_stress": 125000000.0, "moment_end": -5000.0, "moment_start": -10000.0, "safety_factor": 2.0, "shear_end": 10000.0, "shear_start": 10000.0, "state": "unloaded", "type": "beam"}, "e3": {"axial_force_end": -0.0, "axial_force_start": -0.0, "length": 0.5, "max_abs_axial_force": 0.0, "max_abs_moment": 5000.0, "max_moment_at": 0.0, "max_stress": 62500000.0, "moment_end": 0.0, "moment_start": -5000.0, "safety_factor": 4.0, "shear_end": 10000.0, "shear_start": 10000.0, "state": "unloaded", "type": "beam"}}, "units": {"area": "m^2", "distributed_load": "N/m", "force": "N", "length": "m", "modulus": "Pa", "moment": "N*m", "rotation": "rad", "second_moment": "m^4", "stress": "Pa"}, "max": {"displacement": {"node": "n4", "value": 0.0166666666667}, "min_safety_factor": {"element": "e0", "value": 1.0}, "stress": {"element": "e0", "value": 250000000.0}}, "analytic": [{"case": "cantilever, tip point load", "formula": "tip deflection P L^3/(3 E I) = -0.0166667 m", "max_abs_deflection_analytic": 0.0166666666667, "max_abs_deflection_computed": 0.0166666666667, "max_abs_difference": 3.46944695195e-18, "max_abs_moment_analytic": 20000.0, "max_abs_moment_computed": 20000.0, "moment_relative_difference": 0.0, "outcome": "passed", "relative_difference": 2.08166817117e-16, "tolerance": 1e-06}]};

const get = vi.fn();
vi.mock("../api/client", async (orig) => ({ ...(await orig<typeof import("../api/client")>()), api: { get: (p: string) => get(p), post: vi.fn() } }));

describe("simulation visual math", () => {
  it("the beam's Hermite shape reproduces the exact cantilever curve from the solver's nodes", () => {
    // tip-loaded cantilever: v(x) = -P x² (3L - x) / (6 E I); P = 10 kN, L = 2 m, E I = 1.6e6 N m²
    const P = 1e4, L = 2, EI = 200e9 * 8e-6;
    const exact = (x: number) => (-P * x * x * (3 * L - x)) / (6 * EI);
    const d = BEAM_RESULT.displacements as Record<string, { ux: number; uy: number; rz: number }>;
    const pts = deformedElement({ id: "n1", x: 0.5, y: 0 }, { id: "n2", x: 1, y: 0 }, d.n1!, d.n2!, "beam", 1, 10);
    for (const [x, y] of pts) expect(y).toBeCloseTo(exact(x), 9);
    expect(hermite(0)).toEqual([1, 0, 0, 0]);
    expect(hermite(1)).toEqual([0, 0, 1, 0]);
  });

  it("a bar stays straight; the display scale is a round number and labelled", () => {
    const pts = deformedElement({ id: "a", x: 0, y: 0 }, { id: "b", x: 1, y: 0 }, { ux: 0, uy: 0 }, { ux: 0.001, uy: -0.002 }, "bar", 10);
    expect(pts).toHaveLength(2);
    expect(pts[1]![0]).toBeCloseTo(1.01);
    expect(pts[1]![1]).toBeCloseTo(-0.02);
    expect(niceScale(0.0166667, 2)).toBe(10);
    expect(niceScale(1, 2)).toBe(1); // never shrinks
    expect(ramp(0)).toBe("#4a3312");
    expect(ramp(1)).toBe("#fff6e0");
    expect(eng(250e6)).toBe("2.50e+8");
    expect(eng(0.0166666)).toBe("0.0167");
  });
});

describe("SimulationVisual", () => {
  it("draws the solver's deformed cantilever with stress colours and the closed-form check beside it", async () => {
    get.mockImplementation(async (p: string) => {
      if (p.endsWith("/specification")) return { specification: cantileverSpec(10000) };
      if (p.endsWith("/result")) return { result: BEAM_RESULT };
      return { domain: "structural", verification_status: "numerically_verified" };
    });
    render(<I18nProvider><SimulationVisual simulationId="sim1" /></I18nProvider>);
    await waitFor(() => expect(screen.getByTestId("sim-structural")).toBeInTheDocument());
    expect(screen.getByTestId("sim-structural")).toHaveAttribute("data-scale", "10");
    const members = screen.getAllByTestId("sim-member");
    expect(members).toHaveLength(4);
    // the root element carries the largest stress: the brightest colour of the ramp
    expect(members[0]).toHaveAttribute("stroke", ramp(1));
    expect(members[0]!.textContent).toContain("250 MPa");
    expect(screen.getByTestId("sim-caption")).toHaveTextContent("×10");
    expect(screen.getByTestId("sim-caption")).toHaveTextContent("16.7 mm");
    const check = screen.getByTestId("sim-analytic");
    expect(check).toHaveAttribute("data-outcome", "passed");
    expect(check).toHaveTextContent("P L^3/(3 E I)");
    expect(screen.getByTestId("sim-legend")).toHaveTextContent("MPa");
  });

  it("draws a 2D temperature field cell by cell with its real range", async () => {
    const T = [[300, 300, 300], [300, 315, 300], [300, 300, 300]];
    get.mockImplementation(async (p: string) => {
      if (p.endsWith("/specification")) return { specification: {} };
      if (p.endsWith("/result")) {
        return { result: {
          dimension: 2, units: { temperature: "K" }, grid: { x: [0, 0.2, 0.4], y: [0, 0.1, 0.2] }, temperature: T,
          summary: { min: 300, max: 315, mean: 301.7, max_at: { x: 0.2, y: 0.1 } },
          analytic: { case: "2D steady rectangle", max_abs_difference: 0.0127, relative_difference: 8.4e-4, tolerance: 0.01, outcome: "passed" },
        } };
      }
      return { domain: "thermal", verification_status: "numerically_verified" };
    });
    render(<I18nProvider><SimulationVisual simulationId="sim2" /></I18nProvider>);
    await waitFor(() => expect(screen.getByTestId("sim-thermal")).toBeInTheDocument());
    expect(screen.getByTestId("sim-thermal")).toHaveAttribute("data-cells", "9");
    expect(screen.getByTestId("sim-legend")).toHaveTextContent("300 – 315 K");
    expect(screen.getByTestId("sim-analytic")).toHaveTextContent("2D steady rectangle");
  });
});
