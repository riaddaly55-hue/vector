import { PerspectiveCamera } from "three";

/** Reference stage geometry: 1600×900, orb centre at (816, 378), orb radius ≈ 220 px. */
export const STAGE_W = 1600;
export const STAGE_H = 900;
export const ORB_X = 816;
export const ORB_Y = 378;
const PX_PER_UNIT = 220;
const DIST = 5.77;
const ELEVATION = (-8 * Math.PI) / 180; // slightly below the orb, looking up

/**
 * Camera whose full frame is the 1600×900 stage. `window` selects a sub-rectangle in stage
 * pixels (used by the fitting lab to render only the orb at identical projection).
 */
export function createStageCamera(window?: { x: number; y: number; w: number; h: number }): PerspectiveCamera {
  const fov = (2 * Math.atan(STAGE_H / 2 / PX_PER_UNIT / DIST) * 180) / Math.PI;
  const camera = new PerspectiveCamera(fov, STAGE_W / STAGE_H, 0.1, 80);
  camera.position.set(0, Math.sin(ELEVATION) * DIST, Math.cos(ELEVATION) * DIST);
  camera.lookAt(0, 0, 0);
  // The principal point (orb) sits at the frame centre; shift it to (ORB_X, ORB_Y).
  const dx = STAGE_W / 2 - ORB_X;
  const dy = STAGE_H / 2 - ORB_Y;
  const w = window ?? { x: 0, y: 0, w: STAGE_W, h: STAGE_H };
  camera.setViewOffset(STAGE_W, STAGE_H, w.x + dx, w.y + dy, w.w, w.h);
  return camera;
}
