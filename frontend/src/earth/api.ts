/** Earth twin REST calls (docs/earth-twin.md). Every data call is one `earth.*` tool execution decided by Guardian. */
import { api } from "../api/client";
import type { Quake } from "./grid";

export type LayerKind = "observation" | "reanalysis" | "reference" | "model" | "scenario";

export interface LayerInfo {
  id: string;
  title: string;
  kind: LayerKind;
  provider: string;
  host: string | null;
  licence: string;
  licence_url: string;
  citation: string;
  time_coverage: string;
  resolution: string;
  tool: string;
  notes?: string;
}

export interface StationInfo {
  id: string;
  name: string;
  country: string;
  latitude: number;
  longitude: number;
  elevation_m: number;
}

export interface LayersResponse {
  layers: LayerInfo[];
  stations: StationInfo[];
  status: { online: boolean; cache?: { entries: number; bytes: number } };
  kinds: Record<string, string>;
}

export interface Provenance {
  layer: string;
  kind: LayerKind;
  title: string;
  citation: string;
  licence: string;
  resolution: string;
  time_coverage: string;
  origin: "network" | "cache" | "stale_cache" | "computed";
  retrieved: { url: string; from: string; fetched_at?: string }[];
  warnings: string[];
}

export interface Check {
  name: string;
  value: unknown;
  reference: unknown;
  tolerance?: string;
  passed: boolean | null;
  source?: string;
  note?: string;
  /** a limitation shown beside the pass mark (e.g. mixed magnitude scales) */
  caveat?: string;
}

export interface ToolAnswer<D> {
  execution: { id: string; status: string; approval_id?: string | null; error?: { code?: string; message?: string } | null };
  output: { tool: string; kind: string; data: D; provenance: Provenance; text: string } | null;
}

export interface TerrainData {
  width: number;
  height: number;
  zoom: number;
  nodata: number;
  data: string;
  stats: Record<string, number | string | null>;
  checks: Check[];
}

export interface GutenbergData {
  b: number;
  b_sigma: number;
  b_95: [number, number];
  b_sigma_aki: number;
  b_tinti_mulargia: number | null;
  a: number;
  completeness_magnitude: number;
  mc_method: string;
  bin_width: number;
  n_total: number;
  n_used: number;
  max_magnitude: number;
  fmd: { magnitude: number; count: number; cumulative: number }[];
  fit: { magnitude: number; cumulative: number }[];
  method: string;
  warnings: string[];
  checks: Check[];
  kind?: string;
  input?: { kind: string; label: string };
}

export interface QuakeData {
  feed: string;
  title: string;
  generated: string | null;
  count: number;
  returned: number;
  skipped: number;
  max_magnitude: number | null;
  magnitude_types?: Record<string, number>;
  gutenberg_richter?: GutenbergData | { error: string; kind?: string };
  events: Quake[];
}

export interface StationData {
  station: string;
  year: number;
  element: string;
  time: string[];
  values: number[];
  days_with_data: number;
  quality_flagged_excluded: number;
  mean: number | null;
  max: number | null;
  min: number | null;
  station_meta: StationInfo | null;
}

export interface TrendData {
  station: string;
  station_name: string | null;
  element: string;
  complete_years: number;
  incomplete_years_excluded: number;
  labels: Record<string, string>;
  fit: { years: [number, number]; n_years: number; slope_per_decade: number; slope_per_decade_95: [number, number]; mean: number; residual_sd: number };
  hindcast: {
    years: [number, number];
    n_years: number;
    bias: number;
    rmse: number;
    rmse_climatology: number;
    skill_vs_climatology: number | null;
    inside_95: number;
    rows: { year: number; observed: number; predicted: number; interval_95: [number, number]; inside: boolean }[];
  };
  fit_series: { year: number; observed: number }[];
  scenario?: { year: number; value: number; interval_95: [number, number]; assumption: string };
}

export interface EnergyData {
  kind: string;
  effective_temperature_k: number;
  surface_temperature_unforced_k: number;
  surface_temperature_equilibrium_k: number;
  warming_k: number;
  e_folding_years: number;
  inputs: Record<string, unknown>;
  series: { years: number[]; temperature_k: number[] };
  checks: Check[];
  assumptions: string[];
}

export interface GlobalTempData {
  dataset: string;
  dataset_name: string;
  baseline: [number, number];
  annual: { years: number[]; anomaly: number[] };
  monthly: { time: string[]; anomaly: number[] };
  incomplete_years: { year: number; months: number }[];
  latest_month: string;
  checks: Check[];
}

export interface HindcastData {
  dataset: string;
  observed_label: string;
  forcing_label: string;
  lambda_w_m2_k: number;
  implied_ecs_k: number;
  fit: { years: [number, number]; n_years: number; rmse: number };
  hindcast: {
    years: [number, number];
    n_years: number;
    rmse: number;
    bias: number;
    rmse_climatology: number;
    rmse_linear_trend: number;
    skill_vs_climatology: number | null;
    skill_vs_linear_trend: number | null;
  };
  uncalibrated_cmip5_mean: { lambda_w_m2_k: number; rmse: number; bias: number };
  series: { years: number[]; observed: (number | null)[]; model: number[]; model_cmip5_mean_lambda: number[]; forcing_total: number[] };
  baseline: [number, number];
  checks: Check[];
  assumptions: string[];
}

export interface Era5Frame {
  month: string;
  steps: number;
  global_mean: number;
  global_anomaly: number;
  hadcrut5_anomaly?: number | null;
  nino34_anomaly?: number | null;
  /** null where the source has no value (sea temperature on land) */
  anomaly: (number | null)[];
  mean: (number | null)[];
  anomaly_range: [number, number];
}

export const ERA5_VARIABLES = ["temperature", "sea_level_pressure", "wind_speed", "precipitation", "sea_surface_temperature"] as const;
export type Era5Variable = (typeof ERA5_VARIABLES)[number];
export type Region = "southern_california" | "northern_california";

export interface Era5Data {
  year: number;
  variable: Era5Variable;
  title: string;
  unit: string;
  anomaly_span: number;
  months: number[];
  grid: { width: number; height: number; lon0: number; lat0: number; step_deg: number; layout: string };
  climatology: string;
  frames: Era5Frame[];
  checks: Check[];
  method: string;
}

export interface OmoriFit {
  K: number;
  c_days: number;
  p: number;
  sigma: { K: number | null; c: number | null; p: number | null };
  n: number;
  window_days: [number, number];
  ks_distance: number;
  ks_critical_5pct: number;
  min_magnitude: number;
  min_magnitude_rule: string;
  warnings: string[];
  method: string;
}

export interface RegionalData {
  year: number;
  region: Region;
  count: number;
  returned: number;
  max_magnitude: number;
  skipped: Record<string, number>;
  magnitude_types: Record<string, number>;
  gutenberg_richter: GutenbergData;
  aftershocks?: {
    mainshock: { id: string; time: string; magnitude: number; magnitude_type: string; latitude: number; longitude: number };
    radius_km: number;
    count: number;
    error?: string;
    aftershock_b?: { b: number; b_sigma: number; completeness_magnitude: number; n_used: number };
    omori?: OmoriFit;
    observed_rate?: { t_days: number; rate_per_day: number; count: number }[];
    fitted_rate?: { t_days: number; rate_per_day: number }[];
  };
  events: Quake[];
  checks: Check[];
}

export const earthApi = {
  layers: () => api.get<LayersResponse>("/earth/layers"),
  terrain: (zoom = 2, width = 360) => api.post<ToolAnswer<TerrainData>>("/earth/terrain", { zoom, width }),
  earthquakes: (magnitude = "4.5", period = "week") =>
    api.post<ToolAnswer<QuakeData>>("/earth/earthquakes", { magnitude, period }),
  station: (station_id: string, year: number, element = "TMAX") =>
    api.post<ToolAnswer<StationData>>("/earth/stations", { station_id, year, element }),
  trend: (station_id: string, scenario_year: number) =>
    api.post<ToolAnswer<TrendData>>("/earth/station-trend", {
      station_id,
      element: "TMAX",
      fit_start_year: 1961,
      fit_end_year: 2000,
      test_start_year: 2001,
      test_end_year: 2024,
      scenario_year,
    }),
  gutenbergSynthetic: (b = 1, n = 2000, mc = 3, seed = 0) =>
    api.post<ToolAnswer<GutenbergData>>("/earth/gutenberg-richter", { synthetic: { b, n, mc, seed } }),
  energy: (args: { co2_ratio?: number; forcing_w_m2?: number; years?: number }) =>
    api.post<ToolAnswer<EnergyData>>("/earth/energy-balance", args),
  globalTemperature: (dataset = "hadcrut5") => api.post<ToolAnswer<GlobalTempData>>("/earth/global-temperature", { dataset }),
  hindcast: (fit_end_year = 1990) =>
    api.post<ToolAnswer<HindcastData>>("/earth/climate-hindcast", {
      fit_start_year: 1850,
      fit_end_year,
      test_start_year: fit_end_year + 1,
      test_end_year: 2024,
    }),
  era5: (year: number, variable: Era5Variable) => api.post<ToolAnswer<Era5Data>>("/earth/era5-anomaly", { year, variable }),
  regional: (region: Region, year: number, aftershocks: boolean) =>
    api.post<ToolAnswer<RegionalData>>("/earth/regional-catalogue", { region, year, aftershocks }),
};
