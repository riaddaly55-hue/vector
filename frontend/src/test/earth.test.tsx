/**
 * Earth twin workspace: grid decoding and colouring, the time scrubber, provenance labels and the command.
 * The API is mocked and every payload here is a FIXTURE (not live data). jsdom has no WebGL2, so the
 * globe falls back to its notice while the data panels still work.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import { parseCommand } from "../components/shell/command";
import type { Era5Data, GutenbergData, HindcastData, Provenance, QuakeData, RegionalData, TerrainData, ToolAnswer, TrendData } from "../earth/api";
import { ANOMALY_RAMP, anomalyColor, coastLines, decodeGrid, elevationColor, fieldColor, MEAN_RAMP, latLonToVec3, NO_DATA, quakesAt, sampleField, sampleGrid, sphereMesh, vec3ToLatLon, type Quake } from "../earth/grid";
import { earthAr, earthEn } from "../i18n/earthMessages";
import { I18nProvider } from "../i18n/I18n";

const api = vi.hoisted(() => ({
  layers: vi.fn(), terrain: vi.fn(), earthquakes: vi.fn(), station: vi.fn(), trend: vi.fn(), energy: vi.fn(), gutenbergSynthetic: vi.fn(),
  globalTemperature: vi.fn(), hindcast: vi.fn(), era5: vi.fn(), regional: vi.fn(),
}));
vi.mock("../earth/api", async (orig) => ({ ...(await orig<typeof import("../earth/api")>()), earthApi: api }));

import EarthWorkspace from "../earth/EarthWorkspace";

function b64Int16(values: number[]): string {
  const bytes = new Uint8Array(values.length * 2);
  values.forEach((v, i) => {
    const u = v < 0 ? v + 0x10000 : v;
    bytes[2 * i] = u & 255;
    bytes[2 * i + 1] = u >> 8;
  });
  return btoa(String.fromCharCode(...bytes));
}

const prov = (layer: string, kind: Provenance["kind"]): Provenance => ({
  layer, kind, title: layer, citation: `FIXTURE citation ${layer}`, licence: "fixture", resolution: "fixture res",
  time_coverage: "fixture time", origin: "network", retrieved: [{ url: "https://x", from: "network", fetched_at: "2026-12-21T00:00:00Z" }],
  warnings: [],
});

const quake = (id: string, h: number, mag: number): Quake => ({
  id, time: "", time_ms: Date.UTC(2026, 11, 14) + h * 3_600_000, magnitude: mag, place: `FIXTURE ${id}`,
  latitude: 10, longitude: 20, depth_km: 10,
});

function answer<D>(data: D, p: Provenance): ToolAnswer<D> {
  return { execution: { id: "exe_1", status: "completed" }, output: { tool: "t", kind: p.kind, data, provenance: p, text: "" } };
}

describe("earth grid helpers", () => {
  it("decodes int16 little-endian with nodata as NaN and samples with wrap", () => {
    // 4x2 grid: north row 100..400, south row -1000 and nodata
    const g = decodeGrid(b64Int16([100, 200, 300, 400, -1000, -1000, -32768, -1000]), 4, 2, -32768);
    expect(Array.from(g.values.slice(0, 4))).toEqual([100, 200, 300, 400]);
    expect(Number.isNaN(g.values[6]!)).toBe(true);
    // cell centres: d = 90°, first column centred at -135°, first row at 45° N
    expect(sampleGrid(g, 45, -135)).toBeCloseTo(100);
    expect(sampleGrid(g, 45, -90)).toBeCloseTo(150);
    expect(sampleGrid(g, 45, 180)).toBeCloseTo(250); // halfway between the last and (wrapped) first column
    expect(Number.isNaN(sampleGrid(g, -45, 45))).toBe(true); // touches the nodata cell: never invented
    expect(() => decodeGrid(b64Int16([1, 2]), 4, 2, -32768)).toThrow();
  });

  it("colours on the warm ramp and places points consistently", () => {
    expect(elevationColor(NaN)).toEqual(NO_DATA);
    const deep = elevationColor(-6000), high = elevationColor(5000);
    expect(deep[0]).toBeLessThan(high[0]);
    for (const c of [deep, high, elevationColor(0), elevationColor(1200)]) expect(c[0]).toBeGreaterThanOrEqual(c[2]); // warm: red ≥ blue
    const [x, y, z] = latLonToVec3(30, -60, 1);
    const [lat, lon] = vec3ToLatLon(x, y, z);
    expect(lat).toBeCloseTo(30);
    expect(lon).toBeCloseTo(-60);
    expect(latLonToVec3(90, 0, 1)[1]).toBeCloseTo(1);
  });

  it("builds a sphere mesh with relief only above sea level", () => {
    const g = decodeGrid(b64Int16(Array(8).fill(6371)), 4, 2, -32768);
    const m = sphereMesh(g, 2, 1000);
    expect(m.positions.length).toBe(3 * 3 * 5);
    expect(m.indices.length).toBe(2 * 4 * 6);
    expect(Math.hypot(m.positions[0]!, m.positions[1]!, m.positions[2]!)).toBeCloseTo(2); // 1 + 1000·6371/6371000
    const sea = sphereMesh(decodeGrid(b64Int16(Array(8).fill(-4000)), 4, 2, -32768), 2, 1000);
    expect(Math.hypot(sea.positions[0]!, sea.positions[1]!, sea.positions[2]!)).toBeCloseTo(1);
  });

  it("filters events by scrub time", () => {
    const ev = [quake("a", 0, 5), quake("b", 24, 4.6), quake("c", 48, 6)];
    expect(quakesAt(ev, ev[1]!.time_ms).map((e) => e.id)).toEqual(["a", "b"]);
    expect(quakesAt(ev, ev[2]!.time_ms, 20 * 3_600_000).map((e) => e.id)).toEqual(["c"]);
  });
});

describe("earth workspace", () => {
  beforeEach(() => {
    Object.values(api).forEach((f) => f.mockReset());
    api.layers.mockResolvedValue({
      layers: [{ id: "ghcn_daily", title: "GHCN", kind: "observation", citation: "FIXTURE GHCN" }],
      stations: [{ id: "GM000003319", name: "Berlin-Dahlem", country: "Germany", latitude: 52.46, longitude: 13.3, elevation_m: 51 }],
      status: { online: true },
      kinds: {},
    });
    const terrain: TerrainData = {
      width: 4, height: 2, zoom: 2, nodata: -32768, data: b64Int16([100, 200, 300, 400, -1000, -1000, -32768, -1000]),
      stats: {}, checks: [{ name: "ocean area fraction", value: 0.705, reference: 0.708, passed: true }],
    };
    api.terrain.mockResolvedValue(answer(terrain, prov("terrain", "reference")));
    const quakes: QuakeData = {
      feed: "4.5_week", title: "", generated: null, count: 3, returned: 3, skipped: 1, max_magnitude: 6,
      events: [quake("a", 0, 5), quake("b", 24, 4.6), quake("c", 48, 6)],
    };
    api.earthquakes.mockResolvedValue(answer(quakes, prov("earthquakes", "observation")));
  });

  const ui = () =>
    render(
      <I18nProvider initial="en">
        <EarthWorkspace onClose={() => undefined} />
      </I18nProvider>,
    );

  it("loads terrain and earthquakes with their kind, source and time labels, and scrubs time", async () => {
    ui();
    await waitFor(() => expect(screen.getByTestId("prov-terrain")).toBeTruthy());
    expect(screen.getByTestId("prov-terrain").textContent).toContain("reference dataset");
    expect(screen.getByTestId("prov-earthquakes").textContent).toContain("observation");
    expect(screen.getByTestId("prov-earthquakes").textContent).toContain("FIXTURE citation earthquakes");
    expect(screen.getByText(/ocean area fraction/).textContent).toContain("passed");
    expect(api.terrain).toHaveBeenCalledWith(2, 360);
    expect(api.earthquakes).toHaveBeenCalledWith("4.5", "week");
    await waitFor(() => expect(screen.getByTestId("scrub-label").textContent).toContain("3 shown"));
    const slider = screen.getByLabelText("Time") as HTMLInputElement;
    fireEvent.change(slider, { target: { value: String(Date.UTC(2026, 11, 15, 1)) } });
    expect(screen.getByTestId("scrub-label").textContent).toContain("2026-12-15 01:00 UTC · 2 shown");
    expect(await screen.findByText(/no WebGL2/)).toBeTruthy();
  });

  it("says when Guardian waits for approval instead of showing data", async () => {
    api.earthquakes.mockResolvedValue({ execution: { id: "exe_2", status: "awaiting_approval", approval_id: "apr_1" }, output: null });
    ui();
    await waitFor(() => expect(screen.getByText(/waiting for your approval/)).toBeTruthy());
  });

  it("runs the energy-balance model and labels a forced run as a scenario", async () => {
    api.energy.mockResolvedValue(
      answer(
        {
          kind: "scenario", effective_temperature_k: 254.58, surface_temperature_unforced_k: 288, surface_temperature_equilibrium_k: 289.11,
          warming_k: 1.11, e_folding_years: 2.7, inputs: {}, series: { years: [], temperature_k: [] },
          checks: [{ name: "relaxation", value: 0.367, reference: 0.368, passed: true }], assumptions: ["no feedbacks"],
        },
        prov("energy_balance", "scenario"),
      ),
    );
    ui();
    fireEvent.click(screen.getByText("Run"));
    await waitFor(() => expect(screen.getByTestId("energy").textContent).toContain("scenario"));
    expect(api.energy).toHaveBeenCalledWith({ co2_ratio: 2, years: 50 });
    expect(screen.getByTestId("energy").textContent).toContain("289.11 K");
  });
});

describe("earth station trend", () => {
  beforeEach(() => {
    Object.values(api).forEach((f) => f.mockReset());
    api.layers.mockResolvedValue({
      layers: [],
      stations: [{ id: "GM000003319", name: "Berlin-Dahlem", country: "Germany", latitude: 52.46, longitude: 13.3, elevation_m: 51 }],
      status: { online: true },
      kinds: {},
    });
    api.terrain.mockReturnValue(new Promise(() => undefined));
    api.earthquakes.mockReturnValue(new Promise(() => undefined));
  });

  it("runs the hindcast for a chosen station and labels the scenario", async () => {
    api.trend.mockResolvedValue(
      answer(
        {
          station: "GM000003319", station_name: "Berlin-Dahlem", element: "TMAX", complete_years: 60, incomplete_years_excluded: 0, labels: {},
          fit: { years: [1961, 2000], n_years: 40, slope_per_decade: 0.35, slope_per_decade_95: [0.12, 0.58], mean: 13.2, residual_sd: 0.8 },
          hindcast: {
            years: [2001, 2003], n_years: 3, bias: 0.3, rmse: 0.9, rmse_climatology: 1.7, skill_vs_climatology: 0.73, inside_95: 3,
            rows: [2001, 2002, 2003].map((y) => ({ year: y, observed: 14, predicted: 14.2, interval_95: [12.5, 16] as [number, number], inside: true })),
          },
          fit_series: [{ year: 1961, observed: 12.9 }, { year: 2000, observed: 14.1 }],
          scenario: { year: 2040, value: 15.2, interval_95: [13.1, 17.4], assumption: "fixture" },
        },
        prov("station_trend", "scenario"),
      ),
    );
    render(
      <I18nProvider initial="en">
        <EarthWorkspace onClose={() => undefined} />
      </I18nProvider>,
    );
    await waitFor(() => expect(screen.getByText(/Berlin-Dahlem \(Germany\)/)).toBeTruthy());
    fireEvent.change(screen.getByLabelText("Weather stations"), { target: { value: "GM000003319" } });
    fireEvent.click(await screen.findByText(/Fit 1961–2000/));
    await waitFor(() => expect(screen.getByTestId("trend")).toBeTruthy());
    expect(api.trend).toHaveBeenCalledWith("GM000003319", 2040);
    const text = screen.getByTestId("trend").textContent ?? "";
    expect(text).toContain("0.35 °C per decade");
    expect(text).toContain("3/3 inside the 95 % interval");
    expect(text).toContain("not a climate projection");
    expect(screen.getByTestId("trend-chart")).toBeTruthy();
  });
});

describe("earth command and strings", () => {
  it("opens from the command bar in English and Arabic", () => {
    expect(parseCommand("open the earth twin")).toEqual({ kind: "earth" });
    expect(parseCommand("Vector, show globe")).toEqual({ kind: "earth" });
    expect(parseCommand("افتح الأرض")).toEqual({ kind: "earth" });
  });
  it("has every string in both languages", () => {
    expect(Object.keys(earthAr).sort()).toEqual(Object.keys(earthEn).sort());
    for (const v of Object.values(earthAr)) expect(v.length).toBeGreaterThan(0);
  });
});

// FIXTURE b-value result (shape of earth.gutenberg_richter / earth.earthquakes; numbers are made up)
const gr = (over: Partial<GutenbergData> = {}): GutenbergData => ({
  b: 1.02, b_sigma: 0.05, b_95: [0.92, 1.12], b_sigma_aki: 0.05, b_tinti_mulargia: 1.03, a: 8.1, completeness_magnitude: 4.7,
  mc_method: "maximum curvature (most populated bin M4.5) + 0.2 (Woessner & Wiemer 2005)", bin_width: 0.1, n_total: 500, n_used: 310,
  max_magnitude: 7.1,
  fmd: [4.5, 4.6, 4.7, 4.8, 4.9, 5.0].map((m, i) => ({ magnitude: m, count: 10, cumulative: 500 - i * 60 })),
  fit: [4.7, 4.8, 4.9, 5.0].map((m) => ({ magnitude: m, cumulative: 10 ** (8.1 - 1.02 * m) })),
  method: "Aki (1965) maximum-likelihood b", warnings: ["the feed mixes magnitude types (mb, mww)"],
  checks: [{ name: "b-value against the published global average", value: 1.02, reference: 1.0, tolerance: "0.8–1.2", passed: true }],
  ...over,
});

describe("earth round 2: b-value, strings, station results", () => {
  beforeEach(() => {
    Object.values(api).forEach((f) => f.mockReset());
    api.layers.mockResolvedValue({
      layers: [],
      stations: [
        { id: "GM000003319", name: "Berlin-Dahlem", country: "Germany", latitude: 52.46, longitude: 13.3, elevation_m: 51 },
        { id: "JA000047662", name: "Tokyo", country: "Japan", latitude: 35.68, longitude: 139.77, elevation_m: 36 },
      ],
      status: { online: true },
      kinds: {},
    });
    api.terrain.mockReturnValue(new Promise(() => undefined));
  });

  const ui = (lang: "en" | "ar" = "en") =>
    render(
      <I18nProvider initial={lang}>
        <EarthWorkspace onClose={() => undefined} />
      </I18nProvider>,
    );

  it("shows the feed's b-value as a model with Mc, n, the global check and the chart", async () => {
    const quakes: QuakeData = {
      feed: "4.5_month", title: "", generated: null, count: 500, returned: 500, skipped: 0, max_magnitude: 7.1,
      events: [quake("a", 0, 5)], gutenberg_richter: gr(),
    };
    api.earthquakes.mockResolvedValue(answer(quakes, prov("earthquakes", "observation")));
    ui();
    const panel = await screen.findByTestId("gr-feed");
    const text = panel.textContent ?? "";
    expect(text).toContain("1.02 ± 0.05");
    expect(text).toContain("M4.7");
    expect(text).toContain("310 / 500");
    expect(text).toContain("model");
    expect(text).toContain("mixes magnitude types");
    expect(text).toMatch(/passed.*global average/);
    expect(screen.getByTestId("fmd-chart")).toBeTruthy();
  });

  it("says when the feed has no b-value instead of inventing one", async () => {
    const quakes: QuakeData = {
      feed: "4.5_hour", title: "", generated: null, count: 1, returned: 1, skipped: 0, max_magnitude: 5,
      events: [quake("a", 0, 5)], gutenberg_richter: { error: "only 1 magnitudes; at least 2 are needed", kind: "model" },
    };
    api.earthquakes.mockResolvedValue(answer(quakes, prov("earthquakes", "observation")));
    ui();
    expect((await screen.findByTestId("gr-none")).textContent).toContain("only 1 magnitudes");
    expect(screen.queryByTestId("gr-feed")).toBeNull();
  });

  it("runs the synthetic verification and labels it FIXTURE", async () => {
    api.earthquakes.mockRejectedValue(new Error("earthquake.usgs.gov refused (blocked)"));
    api.gutenbergSynthetic.mockResolvedValue(
      answer(gr({ checks: [{ name: "recovers the known b of the synthetic catalogue", value: 0.99, reference: 1, passed: true }] }), prov("seismic_b", "model")),
    );
    ui();
    fireEvent.click(await screen.findByText("Verify on a synthetic catalogue (b = 1)"));
    const panel = await screen.findByTestId("gr-fixture");
    expect(panel.textContent).toContain("FIXTURE");
    expect(panel.textContent).toContain("recovers the known b");
    expect(screen.getByText(/refused \(blocked\)/)).toBeTruthy();
  });

  const trend: TrendData = {
      station: "GM000003319", station_name: "Berlin-Dahlem", element: "TMAX", complete_years: 60, incomplete_years_excluded: 0, labels: {},
      fit: { years: [1961, 2000], n_years: 40, slope_per_decade: 0.35, slope_per_decade_95: [0.12, 0.58], mean: 13.2, residual_sd: 0.8 },
      hindcast: { years: [2001, 2003], n_years: 3, bias: 0.3, rmse: 0.9, rmse_climatology: 1.7, skill_vs_climatology: 0.73, inside_95: 3, rows: [] },
      fit_series: [{ year: 1961, observed: 12.9 }, { year: 2000, observed: 14.1 }],
  };

  it("clears the previous station's trend when another station is picked", async () => {
    api.earthquakes.mockReturnValue(new Promise(() => undefined));
    api.trend.mockResolvedValue(answer(trend, prov("station_trend", "model")));
    ui();
    await screen.findByText(/Tokyo \(Japan\)/);
    const select = screen.getByLabelText("Weather stations");
    fireEvent.change(select, { target: { value: "GM000003319" } });
    fireEvent.click(await screen.findByText(/Fit 1961–2000/));
    await screen.findByTestId("trend");
    fireEvent.change(select, { target: { value: "JA000047662" } });
    await waitFor(() => expect(screen.queryByTestId("trend")).toBeNull());
  });

  it("drops a late trend answer for a station that is no longer picked", async () => {
    api.earthquakes.mockReturnValue(new Promise(() => undefined));
    let resolve: (v: unknown) => void = () => undefined;
    api.trend.mockReturnValue(new Promise((r) => (resolve = r)));
    ui();
    await screen.findByText(/Tokyo \(Japan\)/);
    const select = screen.getByLabelText("Weather stations");
    fireEvent.change(select, { target: { value: "GM000003319" } });
    fireEvent.click(await screen.findByText(/Fit 1961–2000/));
    fireEvent.change(select, { target: { value: "JA000047662" } });
    resolve(answer(trend, prov("station_trend", "model")));
    await waitFor(() => expect(api.trend).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("trend")).toBeNull();
  });

  it("shows the formerly hard-coded labels in Arabic", async () => {
    const quakes: QuakeData = {
      feed: "4.5_week", title: "", generated: null, count: 3, returned: 3, skipped: 1, max_magnitude: 6,
      events: [quake("a", 0, 5)], gutenberg_richter: gr(),
    };
    api.earthquakes.mockResolvedValue(answer(quakes, prov("earthquakes", "observation")));
    ui("ar");
    const panel = await screen.findByTestId("gr-feed");
    expect(panel.textContent).toContain(earthAr["earth.ref"]);
    expect(panel.textContent).not.toContain("(ref ");
    expect(screen.getByText(new RegExp(earthAr["earth.skipped"]))).toBeTruthy();
    expect(earthAr["earth.grid"]).not.toBe(earthEn["earth.grid"]);
  });
});

// ---- round 3: global temperature, forced hindcast, ERA5 frames, SCEDC and Omori (FIXTURE payloads) ----

describe("earth round 3 helpers", () => {
  it("samples a centred field with longitude wrap and clamped poles", () => {
    // 4 x 2 cells of 90°: column 0 centred on 180°, row 0 centred on 45° N
    const f = { width: 4, height: 2, lon0: -180, lat0: 45, step: 90, values: [0, 1, 2, 3, 10, 11, 12, 13] };
    expect(sampleField(f, 45, -180)).toBeCloseTo(0);
    expect(sampleField(f, 45, -90)).toBeCloseTo(1);
    expect(sampleField(f, 45, 180)).toBeCloseTo(0); // wraps
    expect(sampleField(f, 45, 135)).toBeCloseTo(1.5); // between column 3 (90°) and column 0 (180°)
    expect(sampleField(f, 0, -180)).toBeCloseTo(5); // halfway between the rows
    expect(sampleField(f, 89, -90)).toBeCloseTo(1); // clamps north of the first row centre
  });

  it("colours anomalies on a warm/neutral diverging ramp", () => {
    expect(anomalyColor(-99)).toEqual(ANOMALY_RAMP[0]![1]);
    expect(anomalyColor(99)).toEqual(ANOMALY_RAMP[ANOMALY_RAMP.length - 1]![1]);
    expect(anomalyColor(NaN)).toEqual(NO_DATA);
    const lum = (c: number[]) => c[0]! + c[1]! + c[2]!;
    expect(lum(anomalyColor(0))).toBeLessThan(lum(anomalyColor(-3)));
    expect(lum(anomalyColor(0))).toBeLessThan(lum(anomalyColor(3)));
    for (const [, [r, g, b]] of ANOMALY_RAMP) {
      // neutral or warm: red >= green >= blue (no cool or green hue)
      expect(r).toBeGreaterThanOrEqual(g);
      expect(g).toBeGreaterThanOrEqual(b);
    }
  });
});

const hindcastFixture: HindcastData = {
  dataset: "hadcrut5", observed_label: "observation (FIXTURE)", forcing_label: "FIXTURE forcing",
  lambda_w_m2_k: 1.24, implied_ecs_k: 3.17,
  fit: { years: [1850, 1990], n_years: 141, rmse: 0.13 },
  hindcast: { years: [1991, 2024], n_years: 34, rmse: 0.19, bias: 0.12, rmse_climatology: 0.85, rmse_linear_trend: 0.53, skill_vs_climatology: 0.95, skill_vs_linear_trend: 0.87 },
  uncalibrated_cmip5_mean: { lambda_w_m2_k: 1.13, rmse: 0.25, bias: 0.19 },
  series: { years: [1850, 1990, 1991, 2024], observed: [0, 0.4, null, 1.5], model: [0, 0.45, 0.5, 1.6], model_cmip5_mean_lambda: [0, 0.5, 0.55, 1.7], forcing_total: [0.3, 1.5, 1.6, 3.3] },
  baseline: [1850, 1900],
  checks: [{ name: "hindcast 1991–2024 beats the fit-period climatology", value: 0.95, reference: "> 0", passed: true }],
  assumptions: ["FIXTURE assumption"],
};

const eraFixture: Era5Data = {
  year: 2016, months: [1, 2], variable: "temperature", title: "2 m temperature", unit: "K", anomaly_span: 6,
  grid: { width: 4, height: 2, lon0: -180, lat0: 45, step_deg: 90, layout: "fixture" },
  climatology: "fixture", method: "FIXTURE method",
  frames: [
    { month: "2016-01", steps: 124, global_mean: 286.1, global_anomaly: 0.53, hadcrut5_anomaly: 0.57, anomaly: [1, 1, 1, 1, 2, 2, 2, 2], mean: [], anomaly_range: [1, 2] },
    { month: "2016-02", steps: 116, global_mean: 286.6, global_anomaly: 0.68, hadcrut5_anomaly: 0.67, anomaly: [3, 3, 3, 3, 3, 3, 3, 3], mean: [], anomaly_range: [3, 3] },
  ],
  checks: [{ name: "ERA5 global-mean anomaly against HadCRUT5", value: 0.04, reference: "< 0.15 K", passed: true }],
};

const regionalFixture = (): RegionalData => ({
  year: 2019, region: "southern_california", count: 3, returned: 2, max_magnitude: 7.1, skipped: { "event type qb": 1 }, magnitude_types: { l: 2, w: 1 },
  gutenberg_richter: gr({ checks: [] }),
  aftershocks: {
    mainshock: { id: "m", time: "2019-07-06T03:19:53Z", magnitude: 7.1, magnitude_type: "w", latitude: 35.77, longitude: -117.6 },
    radius_km: 50, count: 2,
    omori: { K: 37.6, c_days: 0.0007, p: 1.12, sigma: { K: 5, c: 0.04, p: 0.05 }, n: 245, window_days: [0.1, 178], ks_distance: 0.05, ks_critical_5pct: 0.087, min_magnitude: 3.4, min_magnitude_rule: "fixture rule", warnings: [], method: "FIXTURE Omori method" },
    observed_rate: [{ t_days: 0.2, rate_per_day: 100, count: 20 }, { t_days: 2, rate_per_day: 10, count: 20 }],
    fitted_rate: [{ t_days: 0.1, rate_per_day: 200 }, { t_days: 100, rate_per_day: 0.2 }],
  },
  events: [quake("r1", 0, 7.1), quake("r2", 1, 3.0)],
  checks: [
    { name: "b-value against the published Southern California value", value: 1.16, reference: "≈ 1.0 (0.8–1.2)", passed: true, caveat: "the catalogue mixes magnitude types (l: 2, w: 1)" },
    { name: "Omori–Utsu p of the aftershock sequence", value: 1.12, reference: "typical 0.9–1.5", passed: true },
  ],
});

describe("coast lines", () => {
  it("run where the height crosses sea level", () => {
    const values = new Float32Array(32).fill(-100);
    for (const y of [1, 2]) for (const x of [3, 4]) values[y * 8 + x] = 100; // an island of four cells of 45°
    const line = coastLines({ width: 8, height: 4, values });
    expect(line.length).toBe(4 * 8); // one piece in each of the eight squares around it
    const lats = line.filter((_, i) => i % 2 === 0), lons = line.filter((_, i) => i % 2 === 1);
    expect([Math.min(...lats), Math.max(...lats)]).toEqual([-45, 45]);
    expect([Math.min(...lons), Math.max(...lons)]).toEqual([-45, 45]);
    expect(coastLines({ width: 8, height: 4, values: new Float32Array(32).fill(NaN) })).toEqual([]);
  });
});

describe("earth round 3 workspace", () => {
  beforeEach(() => {
    Object.values(api).forEach((f) => f.mockReset());
    api.layers.mockResolvedValue({ layers: [], stations: [], status: { online: true }, kinds: {} });
    api.terrain.mockReturnValue(new Promise(() => undefined));
    const quakes: QuakeData = { feed: "4.5_week", title: "", generated: null, count: 1, returned: 1, skipped: 0, max_magnitude: 5, events: [quake("u", 0, 5)] };
    api.earthquakes.mockResolvedValue(answer(quakes, prov("earthquakes", "observation")));
  });

  const ui = () =>
    render(
      <I18nProvider initial="en">
        <EarthWorkspace onClose={() => undefined} />
      </I18nProvider>,
    );

  it("runs the forced hindcast and labels it a model with unseen test years", async () => {
    api.hindcast.mockResolvedValue(answer(hindcastFixture, prov("climate_hindcast", "model")));
    ui();
    fireEvent.click(screen.getByText("Hindcast: fit 1850–1990, test 1991–2024"));
    const box = await screen.findByTestId("hindcast");
    expect(api.hindcast).toHaveBeenCalledWith(1990);
    expect(screen.getByTestId("hindcast-chart")).toBeTruthy();
    expect(box.textContent).toContain("1.24 W m⁻² K⁻¹");
    expect(box.textContent).toContain("1991–2024");
    expect(box.textContent).toContain("model");
    expect(screen.getByTestId("prov-climate_hindcast")).toBeTruthy();
  });

  it("shows ERA5 frames on the month scrubber with legend, checks and the reanalysis label", async () => {
    api.era5.mockResolvedValue(answer(eraFixture, prov("era5_monthly", "reanalysis")));
    ui();
    const layer = screen.getByTestId("era-layer");
    fireEvent.click(layer.querySelector("button")!);
    await waitFor(() => expect(screen.getByTestId("era-frame").textContent).toContain("2016-01"));
    expect(api.era5).toHaveBeenCalledWith(2016, "temperature");
    expect(screen.getByTestId("anomaly-legend")).toBeTruthy();
    expect(screen.getByTestId("prov-era5_monthly").textContent).toContain("reanalysis");
    expect(screen.getByTestId("era-frame").textContent).toContain("HadCRUT5 (observation) +0.57 K");
    fireEvent.change(screen.getByLabelText("Month"), { target: { value: "1" } });
    expect(screen.getByTestId("era-scrub-label").textContent).toContain("2016-02 · +0.68 K");
  });

  it("shows sea temperature with the Niño 3.4 value and leaves land empty", async () => {
    const sst: Era5Data = {
      ...eraFixture,
      variable: "sea_surface_temperature",
      anomaly_span: 3,
      frames: [{ month: "2015-12", steps: 124, global_mean: 291.86, global_anomaly: 0.34, nino34_anomaly: 2.43, anomaly: [null, 1, 1, 1, 2, 2, 2, 2], mean: [null, 290, 291, 292, 293, 294, 295, 296], anomaly_range: [1, 2] }],
    };
    api.era5.mockResolvedValue(answer(sst, prov("era5_monthly", "reanalysis")));
    ui();
    fireEvent.change(screen.getByTestId("era-variable"), { target: { value: "sea_surface_temperature" } });
    fireEvent.click(screen.getByTestId("era-layer").querySelector("button")!);
    expect((await screen.findByTestId("nino")).textContent).toContain("+2.43 K warm, as in an El Niño");
    expect(api.era5).toHaveBeenCalledWith(2016, "sea_surface_temperature");
    expect(screen.getByTestId("anomaly-legend").textContent).toContain("+3");
    fireEvent.click(screen.getByTestId("era-mean"));
    expect(screen.getByTestId("anomaly-legend").textContent).toContain("Monthly mean (K)");

    const f = { width: 4, height: 2, lon0: -180, lat0: 45, step: 90, values: sst.frames[0]!.anomaly, span: 3 };
    expect(sampleField(f, 45, -180)).toBeNaN(); // the empty cell
    expect(sampleField(f, 45, -130)).toBeCloseTo(1); // beside it: only the cells with a value count
    expect(fieldColor(f, NaN)).toEqual(NO_DATA);
    expect(fieldColor(f, 3)).toEqual(anomalyColor(6));
    fieldColor({ ...f, range: [0, 10] }, 10).forEach((v, i) => expect(v).toBeCloseTo(MEAN_RAMP[MEAN_RAMP.length - 1]![i]!));
  });

  it("loads an SCEDC year onto the globe and shows the b-value and the Omori fit", async () => {
    api.regional.mockResolvedValue(answer(regionalFixture(), prov("regional_catalogue", "observation")));
    ui();
    await waitFor(() => expect(screen.getByTestId("scrub-label").textContent).toContain("1 shown"));
    const layer = screen.getByTestId("regional-layer");
    fireEvent.click(layer.querySelector("button")!);
    await waitFor(() => expect(screen.getByTestId("omori").textContent).toContain("1.12 ± 0.05"));
    expect(api.regional).toHaveBeenCalledWith("southern_california", 2019, true);
    expect(screen.getByTestId("omori-chart")).toBeTruthy();
    expect(screen.getByTestId("gr-regional").textContent).toContain("SCEDC");
    // the mixed-magnitude caveat sits beside the pass mark of the b-value check
    const caveat = screen.getByTestId("gr-regional").querySelector("[data-testid=check-caveat]")!;
    expect(caveat.textContent).toContain("mixes magnitude types");
    expect(caveat.previousElementSibling?.textContent).toBe("passed");
    expect(screen.getByTestId("scrub-label").textContent).toContain("2 shown");
    // back to the USGS feed
    fireEvent.change(screen.getByLabelText("Globe shows"), { target: { value: "usgs" } });
    expect(screen.getByTestId("scrub-label").textContent).toContain("1 shown");
  });
});
