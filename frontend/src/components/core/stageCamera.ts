import { PerspectiveCamera, Vector3 } from "three";

/** Reference stage geometry: 1600×900, orb centre at (816, 378), orb radius ≈ 220 px. */
export const STAGE_W = 1600;
export const STAGE_H = 900;
export const ORB_X = 816;
export const ORB_Y = 378;
export const PX_PER_UNIT = 220;
export const CAMERA_DIST = 5.77;
const ELEVATION = (-8 * Math.PI) / 180; // slightly below the orb, looking up
/** Focal length of the stage camera, px. */
export const FOCAL_PX = PX_PER_UNIT * CAMERA_DIST;

/**
 * Glass shell of the orb, measured on the reference: its rim ring is a circle centred at
 * (815.5, 381.4) stage px whose outer edge (half maximum) lies at 217.9 px. The sphere is placed
 * on the camera ray through that centre with the radius whose silhouette is that edge:
 * F·R / sqrt(D² − R²) = 217.9 px.
 */
export const SHELL_X = 815.5;
export const SHELL_Y = 381.4;
export const SHELL_EDGE_PX = 217.9;
export const SHELL_RADIUS = (CAMERA_DIST * SHELL_EDGE_PX) / Math.hypot(FOCAL_PX, SHELL_EDGE_PX);

/**
 * Camera whose full frame is the 1600×900 stage. `window` selects a sub-rectangle in stage
 * pixels (used by the fitting lab to render only the orb at identical projection).
 */
export function createStageCamera(window?: { x: number; y: number; w: number; h: number }): PerspectiveCamera {
  const fov = (2 * Math.atan(STAGE_H / 2 / PX_PER_UNIT / CAMERA_DIST) * 180) / Math.PI;
  const camera = new PerspectiveCamera(fov, STAGE_W / STAGE_H, 0.1, 80);
  camera.position.set(0, Math.sin(ELEVATION) * CAMERA_DIST, Math.cos(ELEVATION) * CAMERA_DIST);
  camera.lookAt(0, 0, 0);
  // The principal point (orb) sits at the frame centre; shift it to (ORB_X, ORB_Y).
  const dx = STAGE_W / 2 - ORB_X;
  const dy = STAGE_H / 2 - ORB_Y;
  const w = window ?? { x: 0, y: 0, w: STAGE_W, h: STAGE_H };
  camera.setViewOffset(STAGE_W, STAGE_H, w.x + dx, w.y + dy, w.w, w.h);
  return camera;
}

/**
 * World position of the point seen at stage pixel (px, py) at depth `z` in front of the orb's
 * centre plane (world units, positive towards the camera). `camera` is a stage camera.
 */
export function stageToWorld(camera: PerspectiveCamera, px: number, py: number, z: number, out = new Vector3()): Vector3 {
  const d = CAMERA_DIST - z;
  return out
    .set(((px - ORB_X) * d) / FOCAL_PX, (-(py - ORB_Y) * d) / FOCAL_PX, -d)
    .applyQuaternion(camera.quaternion)
    .add(camera.position);
}
