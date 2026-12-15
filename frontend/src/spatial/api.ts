/** Spatial REST calls (WP-SPATIAL). Only corner and pixel coordinates are sent; no call uploads an image. */
import { api } from "../api/client";

const BASE = "/spatial";

export type XY = [number, number];
export interface Board { cols: number; rows: number; square_m: number }
export interface CameraParams {
  fx: number; fy: number; cx: number; cy: number; k1: number; k2: number; width: number; height: number;
  calibrated?: boolean;
}
export interface PoseParams { rvec: [number, number, number]; tvec: [number, number, number]; covariance?: number[][] | null }

export interface Execution<T> {
  execution: { id: string; status: string; approval_id: string | null; error: unknown };
  output: { data: T; text: string } | null;
}

export interface CalibrationData {
  camera: CameraParams;
  sigma: Record<"fx" | "fy" | "cx" | "cy" | "k1" | "k2", number>;
  rms_px: number;
  per_view_rms_px: number[];
  views: number;
  points: number;
  converged: boolean;
}

export interface PoseData { pose: { rvec: [number, number, number]; tvec: [number, number, number]; camera_position: number[] }; rms_px: number; distance_m: number; covariance: number[][] }

export interface MeasureData {
  points_m: [number, number][];
  point_sigma_m: [number, number][];
  distance_m: number | null;
  distance_sigma_m: number | null;
  level: "metric_3d" | "relative_3d";
  basis: string[];
  pose?: PoseData;
}

export interface Anchor {
  id: string; name: string; kind: "point" | "plane"; frame: string;
  position: [number, number, number]; normal: [number, number, number] | null; extent_m: number | null;
  sigma_m: number | null; note: string; created_at: string;
}

export interface ProjectedAnchor {
  id: string; name: string; kind: "point" | "plane";
  pixel: XY | null; depth_m: number; in_front: boolean; in_image: boolean; drawable: boolean;
  corners?: (XY | null)[]; facing_camera?: boolean; sigma_px?: number;
}

export const spatialApi = {
  capabilities: () => api.get<Record<string, unknown>>(`${BASE}/capabilities`),
  calibrate: (board: Board, width: number, height: number, views: XY[][]) =>
    api.post<Execution<CalibrationData>>(`${BASE}/calibrate`, { board, width, height, views }),
  pose: (camera: CameraParams, board: Board, pixels: XY[]) =>
    api.post<Execution<PoseData>>(`${BASE}/pose`, { camera, board, pixels }),
  measure: (camera: CameraParams, board: Board, boardPixels: XY[], pixels: XY[], pixelSigma = 0.5) =>
    api.post<Execution<MeasureData>>(`${BASE}/measure`, { camera, board, board_pixels: boardPixels, pixels, pixel_sigma: pixelSigma }),
  depthFromSize: (camera: CameraParams, sizeM: number, extentPx: number, centre?: XY) =>
    api.post<Execution<Record<string, unknown>>>(`${BASE}/depth`, { camera, mode: "size", size_m: sizeM, extent_px: extentPx, pixel: centre ?? null }),
  anchors: (frame?: string) =>
    api.get<{ items: Anchor[] }>(`${BASE}/anchors${frame ? `?frame=${encodeURIComponent(frame)}` : ""}`),
  createAnchor: (body: { name: string; frame: string; kind?: "point" | "plane"; position?: [number, number, number]; pixel?: XY; camera?: CameraParams; pose?: PoseParams; extent_m?: number; note?: string }) =>
    api.post<Execution<Anchor>>(`${BASE}/anchors`, body),
  project: (camera: CameraParams, frame: string, board: Board, boardPixels: XY[]) =>
    api.post<Execution<{ anchors: ProjectedAnchor[] }>>(`${BASE}/anchors/project`, { camera, frame, board, board_pixels: boardPixels }),
  deleteAnchor: (id: string) => api.delete<{ deleted: boolean }>(`${BASE}/anchors/${encodeURIComponent(id)}`),
};

export const toXY = (pts: { x: number; y: number }[]): XY[] => pts.map((p) => [p.x, p.y]);
