/**
 * Checkerboard inner-corner detection on a still frame the user captured (WP-SPATIAL).
 *
 * Runs only on an image the caller passes in (a canvas the user filled by pressing "Capture view" while the
 * permission-controlled camera was already running); it never opens a camera and never sends pixels anywhere.
 * Only the resulting corner coordinates go to the gateway.
 *
 * Pipeline:
 * 1. grayscale + 3x3 box blur;
 * 2. ChESS response (Bennett & Lasenby 2014): 16 samples on a ring of radius r; X-corners give a large
 *    "sum" term (opposite quadrants alike, adjacent ones different) and a small "diff" term, edges and
 *    L-corners do not;
 * 3. non-maximum suppression, keep the strongest cols x rows;
 * 4. sub-pixel refinement by the gradient-orthogonality method (as in OpenCV's cornerSubPix);
 * 5. grid ordering: the 4 outer corners from the convex hull, a homography from the grid to them, every
 *    grid position matched to a unique detection; row by row, first corner nearest the image's top-left,
 *    rows run so that (row direction) x (column direction) is positive in image coordinates (y down).
 *
 * The ordering is a proper (orientation-preserving) labelling, so the same physical board always gets a
 * labelling that differs at most by an in-plane rotation, which calibration absorbs into the pose.
 */

export interface Pt { x: number; y: number }
export interface Corner extends Pt { score: number }
export interface Gray { width: number; height: number; data: Float32Array }

export interface BoardResult {
  /** ordered inner corners (cols x rows, row by row), or null when the board was not found */
  corners: Pt[] | null;
  candidates: Corner[];
  radius: number;
  reason: string;
}

/** Luma (Rec. 601) of RGBA pixels, 0..255. */
export function toGray(img: { width: number; height: number; data: Uint8ClampedArray | Uint8Array }): Gray {
  const { width, height, data } = img;
  const out = new Float32Array(width * height);
  for (let i = 0, p = 0; i < out.length; i++, p += 4) out[i] = 0.299 * data[p]! + 0.587 * data[p + 1]! + 0.114 * data[p + 2]!;
  return { width, height, data: out };
}

export function blur3(g: Gray): Gray {
  const { width: w, height: h, data } = g;
  const tmp = new Float32Array(w * h);
  const out = new Float32Array(w * h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const a = data[y * w + Math.max(0, x - 1)]!, b = data[y * w + x]!, c = data[y * w + Math.min(w - 1, x + 1)]!;
      tmp[y * w + x] = (a + b + c) / 3;
    }
  }
  for (let y = 0; y < h; y++) {
    const y0 = Math.max(0, y - 1) * w, y1 = y * w, y2 = Math.min(h - 1, y + 1) * w;
    for (let x = 0; x < w; x++) out[y1 + x] = (tmp[y0 + x]! + tmp[y1 + x]! + tmp[y2 + x]!) / 3;
  }
  return { width: w, height: h, data: out };
}

function sample(g: Gray, x: number, y: number): number {
  const { width: w, height: h, data } = g;
  const x0 = Math.max(0, Math.min(w - 2, Math.floor(x)));
  const y0 = Math.max(0, Math.min(h - 2, Math.floor(y)));
  const fx = Math.max(0, Math.min(1, x - x0)), fy = Math.max(0, Math.min(1, y - y0));
  const i = y0 * w + x0;
  return (data[i]! * (1 - fx) + data[i + 1]! * fx) * (1 - fy) + (data[i + w]! * (1 - fx) + data[i + w + 1]! * fx) * fy;
}

/** ChESS response map (0 outside the valid border). */
export function chessResponse(g: Gray, radius: number): Float32Array {
  const { width: w, height: h, data } = g;
  const out = new Float32Array(w * h);
  const ox: number[] = [], oy: number[] = [];
  for (let k = 0; k < 16; k++) {
    ox.push(radius * Math.cos((2 * Math.PI * k) / 16));
    oy.push(radius * Math.sin((2 * Math.PI * k) / 16));
  }
  const r = Math.ceil(radius) + 1;
  const s = new Float32Array(16);
  for (let y = r; y < h - r; y++) {
    for (let x = r; x < w - r; x++) {
      let mean = 0;
      for (let k = 0; k < 16; k++) {
        s[k] = sample(g, x + ox[k]!, y + oy[k]!);
        mean += s[k]!;
      }
      mean /= 16;
      let sum = 0, diff = 0;
      for (let n = 0; n < 4; n++) sum += Math.abs(s[n]! + s[n + 8]! - s[n + 4]! - s[n + 12]!);
      for (let n = 0; n < 8; n++) diff += Math.abs(s[n]! - s[n + 8]!);
      const i = y * w + x;
      const local = (data[i]! + data[i - 1]! + data[i + 1]! + data[i - w]! + data[i + w]!) / 5;
      out[i] = sum - diff - 16 * Math.abs(mean - local);
    }
  }
  return out;
}

/** Local maxima of the response, strongest first. */
export function peaks(resp: Float32Array, w: number, h: number, nms: number, minScore: number): Corner[] {
  const out: Corner[] = [];
  for (let y = nms; y < h - nms; y++) {
    for (let x = nms; x < w - nms; x++) {
      const v = resp[y * w + x]!;
      if (v <= minScore) continue;
      let best = true;
      for (let dy = -nms; dy <= nms && best; dy++) {
        for (let dx = -nms; dx <= nms; dx++) {
          if ((dx || dy) && resp[(y + dy) * w + x + dx]! > v) { best = false; break; }
          // ties: keep the first in scan order
          if ((dx || dy) && resp[(y + dy) * w + x + dx]! === v && (dy < 0 || (dy === 0 && dx < 0))) { best = false; break; }
        }
      }
      if (best) out.push({ x, y, score: v });
    }
  }
  return out.sort((a, b) => b.score - a.score);
}

/** Gradient-orthogonality sub-pixel refinement of saddle points. */
export function refine(g: Gray, pts: Pt[], half: number, iterations = 10): Pt[] {
  const { width: w, height: h, data } = g;
  return pts.map((p0) => {
    let p = { ...p0 };
    for (let it = 0; it < iterations; it++) {
      let a = 0, b = 0, c = 0, bx = 0, by = 0;
      const cx = Math.round(p.x), cy = Math.round(p.y);
      for (let y = cy - half; y <= cy + half; y++) {
        for (let x = cx - half; x <= cx + half; x++) {
          if (x < 1 || y < 1 || x >= w - 1 || y >= h - 1) continue;
          const i = y * w + x;
          const gx = (data[i + 1]! - data[i - 1]!) / 2, gy = (data[i + w]! - data[i - w]!) / 2;
          // a small Gaussian weight keeps the neighbouring corners' edges out
          const d2 = (x - p.x) ** 2 + (y - p.y) ** 2;
          const wt = Math.exp(-d2 / (2 * (half * 0.6) ** 2));
          const gxx = gx * gx * wt, gxy = gx * gy * wt, gyy = gy * gy * wt;
          a += gxx; b += gxy; c += gyy;
          bx += gxx * x + gxy * y;
          by += gxy * x + gyy * y;
        }
      }
      const det = a * c - b * b;
      if (Math.abs(det) < 1e-9) break;
      const nx = (c * bx - b * by) / det, ny = (a * by - b * bx) / det;
      if (!Number.isFinite(nx) || !Number.isFinite(ny) || Math.hypot(nx - p0.x, ny - p0.y) > half) break;
      const moved = Math.hypot(nx - p.x, ny - p.y);
      p = { x: nx, y: ny };
      if (moved < 1e-3) break;
    }
    return p;
  });
}

// ---- grid ordering -------------------------------------------------------------------------------------

const cross = (o: Pt, a: Pt, b: Pt) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);

/** Convex hull (Andrew's monotone chain), collinear points removed. */
export function hull(pts: Pt[]): Pt[] {
  const p = [...pts].sort((a, b) => a.x - b.x || a.y - b.y);
  if (p.length < 3) return p;
  const lower: Pt[] = [], upper: Pt[] = [];
  for (const q of p) {
    while (lower.length >= 2 && cross(lower[lower.length - 2]!, lower[lower.length - 1]!, q) <= 0) lower.pop();
    lower.push(q);
  }
  for (let i = p.length - 1; i >= 0; i--) {
    const q = p[i]!;
    while (upper.length >= 2 && cross(upper[upper.length - 2]!, upper[upper.length - 1]!, q) <= 0) upper.pop();
    upper.push(q);
  }
  return [...lower.slice(0, -1), ...upper.slice(0, -1)];
}

function area(q: Pt[]): number {
  let s = 0;
  for (let i = 0; i < q.length; i++) {
    const a = q[i]!, b = q[(i + 1) % q.length]!;
    s += a.x * b.y - b.x * a.y;
  }
  return Math.abs(s) / 2;
}

/** The 4 hull vertices spanning the largest quadrilateral, in hull order. */
export function outerQuad(h: Pt[]): Pt[] | null {
  const n = h.length;
  if (n < 4) return null;
  if (n === 4) return h;
  if (n > 40) return null;
  let best: Pt[] | null = null, bestA = -1;
  for (let a = 0; a < n; a++)
    for (let b = a + 1; b < n; b++)
      for (let c = b + 1; c < n; c++)
        for (let d = c + 1; d < n; d++) {
          const q = [h[a]!, h[b]!, h[c]!, h[d]!];
          const ar = area(q);
          if (ar > bestA) { bestA = ar; best = q; }
        }
  return best;
}

/** Homography (3x3, row-major) mapping 4 source points exactly to 4 destination points. */
export function homography4(src: Pt[], dst: Pt[]): number[] | null {
  const A: number[][] = [];
  for (let i = 0; i < 4; i++) {
    const { x, y } = src[i]!, { x: u, y: v } = dst[i]!;
    A.push([x, y, 1, 0, 0, 0, -u * x, -u * y, u]);
    A.push([0, 0, 0, x, y, 1, -v * x, -v * y, v]);
  }
  // Gaussian elimination on the 8x9 augmented system
  for (let c = 0; c < 8; c++) {
    let piv = c;
    for (let r = c + 1; r < 8; r++) if (Math.abs(A[r]![c]!) > Math.abs(A[piv]![c]!)) piv = r;
    if (Math.abs(A[piv]![c]!) < 1e-12) return null;
    [A[c], A[piv]] = [A[piv]!, A[c]!];
    for (let r = 0; r < 8; r++) {
      if (r === c) continue;
      const f = A[r]![c]! / A[c]![c]!;
      for (let k = c; k < 9; k++) A[r]![k]! -= f * A[c]![k]!;
    }
  }
  const h = A.map((row, i) => row[8]! / row[i]!);
  return [...h, 1];
}

export function applyH(H: number[], p: Pt): Pt {
  const [h0, h1, h2, h3, h4, h5, h6, h7, h8] = H as [number, number, number, number, number, number, number, number, number];
  const w = h6 * p.x + h7 * p.y + h8;
  return { x: (h0 * p.x + h1 * p.y + h2) / w, y: (h3 * p.x + h4 * p.y + h5) / w };
}

/**
 * Order detected inner corners into a cols x rows grid (row by row). Returns null unless every grid
 * position matches a distinct detection. Exactly cols x rows points are expected.
 */
export function orderGrid(pts: Pt[], cols: number, rows: number, tolerance = 0.35): Pt[] | null {
  if (pts.length !== cols * rows || cols < 2 || rows < 2) return null;
  const quad = outerQuad(hull(pts));
  if (!quad) return null;
  let best: { order: Pt[]; key: number } | null = null;
  for (let s = 0; s < 4; s++) {
    for (const dir of [1, -1]) {
      const q = [0, 1, 2, 3].map((k) => quad[(s + dir * k + 8) % 4]!);
      if (cross(q[0]!, q[1]!, q[3]!) <= 0) continue; // keep the labelling orientation-preserving (y down)
      const H = homography4(
        [{ x: 0, y: 0 }, { x: cols - 1, y: 0 }, { x: cols - 1, y: rows - 1 }, { x: 0, y: rows - 1 }],
        q,
      );
      if (!H) continue;
      const used = new Set<number>();
      const order: Pt[] = [];
      let ok = true;
      for (let j = 0; j < rows && ok; j++) {
        for (let i = 0; i < cols && ok; i++) {
          const pred = applyH(H, { x: i, y: j });
          // local grid spacing at this position
          const ni = applyH(H, { x: i + (i < cols - 1 ? 1 : -1), y: j });
          const nj = applyH(H, { x: i, y: j + (j < rows - 1 ? 1 : -1) });
          const spacing = Math.min(Math.hypot(ni.x - pred.x, ni.y - pred.y), Math.hypot(nj.x - pred.x, nj.y - pred.y));
          let bi = -1, bd = Infinity;
          pts.forEach((p, k) => {
            const d = Math.hypot(p.x - pred.x, p.y - pred.y);
            if (d < bd) { bd = d; bi = k; }
          });
          if (bi < 0 || bd > tolerance * spacing || used.has(bi)) ok = false;
          else { used.add(bi); order.push(pts[bi]!); }
        }
      }
      if (!ok) continue;
      const key = q[0]!.x + q[0]!.y;
      if (!best || key < best.key) best = { order, key };
    }
  }
  return best?.order ?? null;
}

/** Find a cols x rows inner-corner checkerboard in a grayscale still. Tries a few ring radii. */
export function findChessboard(gray: Gray, cols: number, rows: number, radii: number[] = [5, 4, 7, 9, 3]): BoardResult {
  const g = blur3(gray);
  const n = cols * rows;
  let last: BoardResult = { corners: null, candidates: [], radius: radii[0] ?? 5, reason: "no corners found" };
  for (const r of radii) {
    const resp = chessResponse(g, r);
    let max = 0;
    for (let i = 0; i < resp.length; i++) if (resp[i]! > max) max = resp[i]!;
    if (max <= 0) continue;
    const cand = peaks(resp, g.width, g.height, Math.max(2, Math.round(r * 0.8)), 0.08 * max);
    if (cand.length < n) {
      last = { corners: null, candidates: cand, radius: r, reason: `found ${cand.length} of ${n} corners` };
      continue;
    }
    const strongest = cand.slice(0, n);
    const refined = refine(gray, strongest, Math.max(3, r));
    const ordered = orderGrid(refined, cols, rows);
    if (ordered) return { corners: ordered, candidates: cand, radius: r, reason: "ok" };
    last = { corners: null, candidates: cand, radius: r, reason: "corners do not form the expected grid" };
  }
  return last;
}
