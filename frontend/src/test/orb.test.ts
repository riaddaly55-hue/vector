import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { stageFit } from "../components/shell/stage";
import { ORB_ART, ORB_LAYER_MAP } from "../orb/art";
import { backingSize, cssArtBox, DASHBOARD_PLACEMENT, deviceFrame, HOME_PLACEMENT, stageHitCircle } from "../orb/placement";

const file = (rel: string) => fileURLToPath(new URL(rel, import.meta.url));
const ASSET = file("../orb/assets/orb-identity-1330x1183.webp");
const LAYER_MAP = file("../orb/assets/orb-layer-map-665x592.webp");
const OFFICIAL = file("../../../docs/design/reference/official/orb-identity-1330x1183.webp");
const sha256 = (path: string) => createHash("sha256").update(readFileSync(path)).digest("hex");

/** Canvas size from a VP8X (extended) WebP header: 24-bit little-endian width−1 and height−1. */
function webpSize(bytes: Buffer) {
  expect(bytes.toString("latin1", 0, 4)).toBe("RIFF");
  expect(bytes.toString("latin1", 8, 16)).toBe("WEBPVP8X");
  const u24 = (o: number) => bytes[o]! | (bytes[o + 1]! << 8) | (bytes[o + 2]! << 16);
  return { width: u24(24) + 1, height: u24(27) + 1, iccFlag: (bytes[20]! & 0x20) !== 0 };
}

describe("official Orb art", () => {
  it("is byte-identical to the official reference and pinned by its hash", () => {
    expect(sha256(ASSET)).toBe(ORB_ART.sha256);
    expect(sha256(OFFICIAL)).toBe(ORB_ART.sha256);
  });

  it("declares the real dimensions of the asset", () => {
    const size = webpSize(readFileSync(ASSET));
    expect(size.width).toBe(ORB_ART.width);
    expect(size.height).toBe(ORB_ART.height);
    expect(size.iccFlag).toBe(true); // the compact sRGB profile, kept as delivered
    const c = ORB_ART.content;
    expect(0 <= c.x0 && c.x0 < ORB_ART.anchor.x && ORB_ART.anchor.x < c.x1 && c.x1 <= ORB_ART.width).toBe(true);
    expect(0 <= c.y0 && c.y0 < ORB_ART.anchor.y && ORB_ART.anchor.y < c.y1 && c.y1 <= ORB_ART.height).toBe(true);
  });
});

describe("Orb layer map", () => {
  // (Day 2.1, new) the image-derived map that says how the art's own pixels move and twinkle
  // (scripts/visual_qa/orb/layers.py writes it from the official art)
  it("is pinned by its hash, derived from the official art, and covers the art at half resolution", () => {
    const bytes = readFileSync(LAYER_MAP);
    expect(sha256(LAYER_MAP)).toBe(ORB_LAYER_MAP.sha256);
    expect(ORB_LAYER_MAP.artSha256).toBe(ORB_ART.sha256);
    // a simple lossless WebP (VP8L): 14-bit width-1 and height-1 after the 0x2f signature, no alpha
    expect(bytes.toString("latin1", 0, 4)).toBe("RIFF");
    expect(bytes.toString("latin1", 8, 16)).toBe("WEBPVP8L");
    expect(bytes[20]).toBe(0x2f);
    const bits = bytes.readUInt32LE(21);
    expect((bits & 0x3fff) + 1).toBe(ORB_LAYER_MAP.width);
    expect(((bits >>> 14) & 0x3fff) + 1).toBe(ORB_LAYER_MAP.height);
    expect((bits >>> 28) & 1).toBe(0);
    expect(ORB_LAYER_MAP.width).toBe(Math.ceil(ORB_ART.width / 2));
    expect(ORB_LAYER_MAP.height).toBe(Math.ceil(ORB_ART.height / 2));
    expect(bytes.length).toBeLessThan(100_000);
  });
});

describe("Orb placement", () => {
  // The official home reference is 1671×941: the 1600×900 stage at scale 1.044375 with a 0.531 px letterbox.
  const ref = stageFit(1671, 941);
  const anchorAt = (f: ReturnType<typeof deviceFrame>) => [f.originX + ORB_ART.anchor.x * f.scaleX, f.originY + ORB_ART.anchor.y * f.scaleY];

  it("reproduces the registration measured on the reference viewport", () => {
    expect(ref.scale).toBeCloseTo(1.044375, 6);
    expect(ref.left).toBeCloseTo(0, 6);
    expect(ref.top).toBeCloseTo(0.53125, 6);
    const f = deviceFrame(HOME_PLACEMENT, ref, 1, 1);
    const [x, y] = anchorAt(f);
    expect(x).toBeCloseTo(827.652, 2);
    expect(y).toBeCloseTo(447.147, 2);
    expect(f.scaleX).toBeCloseTo(0.6989595, 5);
  });

  it("only translates and scales the art uniformly, at any viewport and pixel ratio", () => {
    for (const [w, h, dpr] of [[1366, 768, 1], [1920, 1080, 1], [1280, 800, 2], [800, 1280, 1.5], [1671, 941, 1.25]] as const) {
      const fit = stageFit(w, h);
      for (const p of [HOME_PLACEMENT, DASHBOARD_PLACEMENT]) {
        const css = deviceFrame(p, fit, 1, 1);
        const dev = deviceFrame(p, fit, dpr, dpr);
        expect(dev.scaleX).toBe(dev.scaleY);
        expect(dev.scaleX).toBeCloseTo(css.scaleX * dpr, 9);
        expect(dev.originX).toBeCloseTo(css.originX * dpr, 9);
        // the anchor lands on the placement's stage point
        const [x, y] = anchorAt(css);
        expect(x).toBeCloseTo(fit.left + p.x * fit.scale, 6);
        expect(y).toBeCloseTo(fit.top + p.y * fit.scale, 6);
      }
    }
  });

  it("gives the <img> fallback exactly the WebGL frame", () => {
    const f = deviceFrame(HOME_PLACEMENT, ref, 1, 1);
    const box = cssArtBox(HOME_PLACEMENT, ref);
    expect(box.left).toBe(f.originX);
    expect(box.top).toBe(f.originY);
    expect(box.width / ORB_ART.width).toBeCloseTo(box.height / ORB_ART.height, 12);
  });

  it("puts the hit circle on the Orb", () => {
    const c = stageHitCircle(HOME_PLACEMENT);
    expect([c.cx, c.cy]).toEqual([HOME_PLACEMENT.x, HOME_PLACEMENT.y]);
    expect(c.r).toBeCloseTo(ORB_ART.radius * HOME_PLACEMENT.scale, 9);
  });
});

describe("Orb canvas backing store", () => {
  it("is CSS size × devicePixelRatio without a device-pixel box", () => {
    expect(backingSize([1671, 941], 1)).toEqual([1671, 941]);
    expect(backingSize([1280, 800], 2)).toEqual([2560, 1600]);
    expect(backingSize([1366, 768], 1.25)).toEqual([1708, 960]);
    expect(backingSize([800, 600], 0)).toEqual([800, 600]);
  });

  it("uses the browser's exact device-pixel box when it agrees with CSS × DPR", () => {
    // 1366 × 1.25 = 1707.5: the browser's snapped box decides between 1707 and 1708
    expect(backingSize([1366, 768], 1.25, [1707, 960])).toEqual([1707, 960]);
  });

  it("ignores a device-pixel box in CSS px under device-scale emulation (DPR 2 rendered at half resolution)", () => {
    // Measured on Day 1: Playwright at deviceScaleFactor 2 reported devicePixelContentBoxSize 1280×800.
    expect(backingSize([1280, 800], 2, [1280, 800])).toEqual([2560, 1600]);
  });
});

