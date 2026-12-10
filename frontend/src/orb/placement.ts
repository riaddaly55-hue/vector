/**
 * Where the one Orb sits. A placement puts the art's anchor (its centre) at a stage point and scales the art
 * uniformly around it; nothing else about the Orb can change (spec rules I-1, I-2).
 */
import type { StageFit } from "../components/shell/stage";
import { ORB_ART } from "./art";

export interface OrbPlacement {
  /** Stage px (1600×900) where the art's anchor lands. */
  x: number;
  y: number;
  /** Uniform scale: stage px per art px. */
  scale: number;
}

/**
 * Home screen, measured on `hud-idle-1671x941.webp`: the art registers there at scale 0.69896 (ECC 0.9856;
 * `docs/orb-identity-and-motion-spec.md` §2) with its anchor at (827.65, 447.15) reference px. The 1671×941
 * reference is the 1600×900 stage at scale 1.044375 with a 0.531 px letterbox, which gives these values.
 */
export const HOME_PLACEMENT: OrbPlacement = { x: 792.486, y: 427.639, scale: 0.669261 };

/**
 * The dashboard's centre slot (formerly the cyan core with its pedestal): the same Orb, moved and scaled
 * uniformly so its r95 (≈ 221 stage px) fills the slot the old core used, centred on (816, 378).
 */
export const DASHBOARD_PLACEMENT: OrbPlacement = { x: 816, y: 378, scale: 0.53 };

/** The art mapped to device pixels of a full-viewport canvas: device = origin + scale · art. */
export interface DeviceFrame {
  originX: number;
  originY: number;
  scaleX: number;
  scaleY: number;
}

/**
 * Device frame for a placement. `fit` is the stage fit in CSS px; `pxX`/`pxY` are device px per CSS px of
 * the canvas (its backing-store size divided by its CSS size, ≈ devicePixelRatio).
 */
export function deviceFrame(p: OrbPlacement, fit: StageFit, pxX: number, pxY: number): DeviceFrame {
  const cssScale = p.scale * fit.scale;
  const cssX = fit.left + (p.x - ORB_ART.anchor.x * p.scale) * fit.scale;
  const cssY = fit.top + (p.y - ORB_ART.anchor.y * p.scale) * fit.scale;
  return { originX: cssX * pxX, originY: cssY * pxY, scaleX: cssScale * pxX, scaleY: cssScale * pxY };
}

/**
 * Backing-store size (device px) for a canvas of `css` CSS px at `dpr`. The browser's exact device-pixel box
 * (ResizeObserver `devicePixelContentBoxSize`) is used when it agrees with css × dpr to within 1 px; under
 * device-scale emulation (DevTools, Playwright) Chromium reports CSS px there, which would halve the
 * resolution on a DPR 2 screen (Day 1 measurement). Otherwise css × dpr, rounded.
 */
export function backingSize(
  css: readonly [number, number],
  dpr: number,
  devicePx?: readonly [number, number] | null,
): [number, number] {
  const d = dpr > 0 && Number.isFinite(dpr) ? dpr : 1;
  const want: [number, number] = [Math.round(css[0] * d), Math.round(css[1] * d)];
  if (devicePx && Math.abs(devicePx[0] - css[0] * d) <= 1 && Math.abs(devicePx[1] - css[1] * d) <= 1) {
    return [devicePx[0], devicePx[1]];
  }
  return want;
}

/** CSS box (viewport px) of the whole art for a placement; used by the `<img>` fallback. */
export function cssArtBox(p: OrbPlacement, fit: StageFit) {
  const f = deviceFrame(p, fit, 1, 1);
  return { left: f.originX, top: f.originY, width: ORB_ART.width * f.scaleX, height: ORB_ART.height * f.scaleY };
}

/** Stage-px circle around the Orb (its r95), for the hit target. */
export function stageHitCircle(p: OrbPlacement) {
  return { cx: p.x, cy: p.y, r: ORB_ART.radius * p.scale };
}
