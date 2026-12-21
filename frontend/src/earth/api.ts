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
};
