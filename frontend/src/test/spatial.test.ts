/**
 * Checkerboard corner detection and grid ordering (WP-SPATIAL) on synthetic images: a board is rendered
 * through a known homography with anti-aliasing and pixel noise, and the detected, ordered corners are
 * compared to the analytic corner positions. This checks the algorithm, not a camera.
 */
import { describe, expect, it } from "vitest";
import { applyH, findChessboard, homography4, hull, orderGrid, outerQuad, toGray, type Gray, type Pt } from "../spatial/corners";

function lcg(seed: number) {
  let s = seed >>> 0;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
}

/** Render a board with (cols + 1) x (rows + 1) squares plus a white margin; dst = image of the board's outer
 *  squares' corners (top-left, top-right, bottom-right, bottom-left in board coordinates). */
function render(w: number, h: number, cols: number, rows: number, dst: Pt[], noise = 0, seed = 1): { gray: Gray; truth: Pt[] } {
  const W = cols + 1, H = rows + 1; // squares
  const toImg = homography4([{ x: 0, y: 0 }, { x: W, y: 0 }, { x: W, y: H }, { x: 0, y: H }], dst)!;
  const toBoard = homography4(dst, [{ x: 0, y: 0 }, { x: W, y: 0 }, { x: W, y: H }, { x: 0, y: H }])!;
  const rnd = lcg(seed);
  const data = new Float32Array(w * h);
  const ss = 4;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      let acc = 0;
      for (let sy = 0; sy < ss; sy++) {
        for (let sx = 0; sx < ss; sx++) {
          const b = applyH(toBoard, { x: x + (sx + 0.5) / ss, y: y + (sy + 0.5) / ss });
          let v = 235; // paper
          if (b.x >= 0 && b.x < W && b.y >= 0 && b.y < H) v = (Math.floor(b.x) + Math.floor(b.y)) % 2 === 0 ? 25 : 230;
          else if (b.x < -0.8 || b.x > W + 0.8 || b.y < -0.8 || b.y > H + 0.8) v = 120; // background
          acc += v;
        }
      }
      const n = noise ? (rnd() + rnd() + rnd() - 1.5) * 2 * noise : 0;
      data[y * w + x] = acc / (ss * ss) + n;
    }
  }
  const truth: Pt[] = [];
  for (let j = 1; j <= rows; j++) for (let i = 1; i <= cols; i++) {
    const p = applyH(toImg, { x: i, y: j });
    truth.push({ x: p.x - 0.5, y: p.y - 0.5 }); // sample (x, y) is the pixel whose centre is at x + 0.5
  }
  return { gray: { width: w, height: h, data }, truth };
}

const dist = (a: Pt, b: Pt) => Math.hypot(a.x - b.x, a.y - b.y);
const crossAt = (o: Pt, a: Pt, b: Pt) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);

/** Every detected corner is within tol of some truth corner, one-to-one, and the labelling is a proper
 *  grid symmetry of the truth (identity or 180-degree rotation for a non-square board). */
function check(found: Pt[], truth: Pt[], cols: number, rows: number, tol: number) {
  expect(found).toHaveLength(truth.length);
  const at = (a: Pt[], k: number) => a[k]!;
  const ident = found.every((p, k) => dist(p, at(truth, k)) < tol);
  const rot = found.every((p, k) => dist(p, at(truth, truth.length - 1 - k)) < tol);
  expect(ident || rot).toBe(true);
  // row direction x column direction is positive in image coordinates (y down)
  expect(crossAt(at(found, 0), at(found, cols - 1), at(found, (rows - 1) * cols))).toBeGreaterThan(0);
  // the first corner is the outer corner nearest the image's top-left
  const first = at(found, 0);
  const outer = [first, at(found, cols - 1), at(found, cols * rows - 1), at(found, (rows - 1) * cols)];
  expect(outer.every((p) => first.x + first.y <= p.x + p.y + 1e-9)).toBe(true);
}

describe("checkerboard corners", () => {
  it("finds and orders a fronto-parallel board with sub-pixel accuracy", () => {
    const { gray, truth } = render(360, 280, 7, 5, [{ x: 60.3, y: 50.7 }, { x: 300.2, y: 50.7 }, { x: 300.2, y: 222.1 }, { x: 60.3, y: 222.1 }]);
    const r = findChessboard(gray, 7, 5);
    expect(r.reason).toBe("ok");
    check(r.corners!, truth, 7, 5, 0.25);
  });

  it("handles perspective, in-plane rotation and noise", () => {
    const { gray, truth } = render(
      400, 320, 7, 5,
      [{ x: 95, y: 40 }, { x: 345, y: 92 }, { x: 300, y: 285 }, { x: 48, y: 210 }],
      6, 42,
    );
    const r = findChessboard(gray, 7, 5);
    expect(r.reason).toBe("ok");
    check(r.corners!, truth, 7, 5, 0.4);
  });

  it("orders a board seen upside down consistently (a proper relabelling, not a mirror)", () => {
    const { gray, truth } = render(360, 300, 6, 4, [{ x: 300, y: 250 }, { x: 70, y: 235 }, { x: 85, y: 60 }, { x: 290, y: 75 }]);
    const r = findChessboard(gray, 6, 4);
    expect(r.reason).toBe("ok");
    check(r.corners!, truth, 6, 4, 0.3);
  });

  it("reports failure instead of guessing", () => {
    const { gray } = render(300, 240, 7, 5, [{ x: 40, y: 40 }, { x: 260, y: 40 }, { x: 260, y: 200 }, { x: 40, y: 200 }]);
    const r = findChessboard(gray, 8, 5); // wrong size
    expect(r.corners).toBeNull();
    const blank = findChessboard({ width: 120, height: 90, data: new Float32Array(120 * 90).fill(128) }, 4, 3);
    expect(blank.corners).toBeNull();
  });
});

describe("grid ordering", () => {
  it("orders a shuffled exact grid row by row", () => {
    const H = homography4([{ x: 0, y: 0 }, { x: 4, y: 0 }, { x: 4, y: 2 }, { x: 0, y: 2 }], [{ x: 10, y: 20 }, { x: 210, y: 35 }, { x: 200, y: 140 }, { x: 15, y: 120 }])!;
    const truth: Pt[] = [];
    for (let j = 0; j < 3; j++) for (let i = 0; i < 5; i++) truth.push(applyH(H, { x: i, y: j }));
    const shuffled = [...truth].sort((a, b) => Math.sin(a.x * 7.1 + a.y) - Math.sin(b.x * 7.1 + b.y));
    expect(orderGrid(shuffled, 5, 3)).toEqual(truth);
    expect(orderGrid(shuffled.slice(1), 5, 3)).toBeNull();
    // rounding can leave nearly collinear edge points on the hull; the largest quadrilateral is the 4 corners
    const quad = outerQuad(hull(truth))!;
    expect(new Set(quad)).toEqual(new Set([truth[0], truth[4], truth[14], truth[10]]));
  });

  it("converts RGBA to luma", () => {
    const g = toGray({ width: 2, height: 1, data: new Uint8ClampedArray([255, 255, 255, 255, 255, 0, 0, 255]) });
    expect(g.data[0]).toBeCloseTo(255, 3);
    expect(g.data[1]).toBeCloseTo(76.245, 3);
  });
});
