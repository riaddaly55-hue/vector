/**
 * The official Orb artwork: V.E.C.T.O.R.'s one permanent visual identity.
 *
 * The asset is a byte-identical copy of `docs/design/reference/official/orb-identity-1330x1183.webp`
 * (checked by `src/test/orb.test.ts`). It is never re-encoded, cropped, recoloured or swapped for another
 * picture; renderers may only translate it and scale it uniformly (docs/orb-identity-and-motion-spec.md,
 * rules I-1 and I-2). Its embedded ICC profile is the compact sRGB profile, so its pixel values are sRGB.
 *
 * Coordinates are art pixels with the edge convention (pixel i spans [i, i+1]), like CSS.
 */
import url from "./assets/orb-identity-1330x1183.webp";
import mapUrl from "./assets/orb-layer-map-665x592.webp";

export const ORB_ART = {
  url,
  width: 1330,
  height: 1183,
  sha256: "2d4495391eb8b6c35aca4f723105969c5dc146e78e6cdf46b23e7c2c1bb3e826",
  /**
   * The Orb's centre: centroid of its orange mask (HSV H 5–32, S ≥ 70, V ≥ 80). Every placement puts this
   * point somewhere on the stage and scales around it.
   */
  anchor: { x: 645.5, y: 564.24 },
  /** r95 of the orange mask, art px. */
  radius: 417.5,
  /** Every non-black pixel of the art lies in this box; outside it the art is exactly 0. */
  content: { x0: 28, y0: 44, x1: 1240, y1: 1096 },
} as const;

/**
 * The art's image-derived layer map (scripts/visual_qa/orb/layers.py, from the official art above), at half
 * the art's resolution, covering the art's full extent: map uv = art px / art size. Lossless WebP, no alpha,
 * no colour profile, so every value arrives exactly as written.
 * - R: how much of each pixel moves with the shell (the middle rings and outer ribs) rather than with the inner
 *   body (core, filaments, internal circles), smoothed so that the blended motion never folds.
 * - G: the art's own particles and luminous details (16 levels), which twinkle.
 * - B: each particle's identity (8 k, k = 1..31), so that every particle twinkles on its own.
 * It only says how the art's own pixels move and shine; it is never drawn.
 */
export const ORB_LAYER_MAP = {
  url: mapUrl,
  width: 665,
  height: 592,
  sha256: "d37006343b57c3e561329cba73c3008cc914f6b4049a079ecfd4141c06bc018e",
  /** source art the map was derived from */
  artSha256: ORB_ART.sha256,
} as const;
