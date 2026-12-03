/**
 * Fold silk of the Energy Core.
 *
 * The luminous lines of the reference orb are the silhouettes of thin glowing sheets: a sheet
 * that emits light evenly through its thickness looks brighter where the line of sight crosses
 * it obliquely (∝ 1/cos of the angle to its normal), so where it turns edge-on its light piles
 * up into a bright fold that rises steeply on the sheet's side and stops sharply on the other,
 * exactly the profile measured across the folds of the reference. Each `Fold` is one such sheet,
 * built so that its silhouette lies exactly on a fold line traced from the reference image:
 *
 *   - the fold line is a curve in stage pixels (`pts`);
 *   - across it the sheet leaves the line along the view direction and then turns towards
 *     the viewer, spreading `width` px to one `side` of the line (image offset 1 - cos(πt/2),
 *     depth rise sin(πt/2): at t = 0 the surface tangent is the view ray, so the line is a
 *     true silhouette; at the far side the sheet faces the viewer and only its stipple shows);
 *   - every vertex is placed on the camera ray through its image point at a depth inside the
 *     unit sphere, so the sheets are real 3D surfaces: they keep their reference silhouette
 *     in the canonical view and show parallax when the orb sways.
 */
import { BufferAttribute, BufferGeometry, CustomBlending, DoubleSide, Group, Mesh, OneFactor, ShaderMaterial, Vector3, ZeroFactor } from "three";
import type { IUniform } from "three";
import { CAMERA_DIST, createStageCamera, FOCAL_PX, ORB_X, ORB_Y, PX_PER_UNIT, SHELL_EDGE_PX, SHELL_RADIUS, SHELL_X, SHELL_Y } from "./stageCamera";

export interface Fold {
  name: string;
  /** +1: the sheet lies to the screen-left of the direction of travel, -1: to the right. */
  side: 1 | -1;
  /** extent of the sheet in the image, px */
  width: number;
  /** depth of the fold line as a fraction of the sphere's half-depth there (-1 back … +1 front) */
  depth: number;
  /** depth gained across the sheet, relative to its width */
  lift: number;
  /** brightness of the fold line (the light that piles up where the sheet turns edge-on) */
  gain: number;
  /** brightness of the sheet's face (its light where it faces the viewer) */
  body?: number;
  /** brightness of the glow beside the fold (falls off with image distance, FOLD_GLOW_PX) */
  halo?: number;
  /** brightness of the sheet's stipple */
  dots: number;
  /** fold line, x/y pairs in stage px */
  pts: number[];
  /**
   * Lens sheet: a second fold line. The sheet then spans from `pts` to `q` (both edges are
   * silhouettes) instead of spreading `width` px to one side. Its depth runs from `depth` to
   * `depthQ` (fractions of the sphere's half-depth) and it bows by `bulge` times its local
   * image width towards (+) or away from (−) the viewer, so its cross-section is a half ellipse;
   * the two edges have their own brightness (`gain`/`halo` at `pts`, `gainQ`/`haloQ` at `q`).
   */
  q?: number[];
  depthQ?: number;
  bulge?: number;
  gainQ?: number;
  haloQ?: number;
}

const F = FOCAL_PX;
const RIM_PX = SHELL_EDGE_PX - 5; // sheets stay inside the glass
const DOT_SPACING = 0.024; // world units between stipple dots

/** Catmull-Rom resampling of a polyline to roughly `step` px. */
function resample(pts: number[], step: number): { x: number[]; y: number[] } {
  const n = pts.length / 2;
  const P = (i: number) => {
    const k = Math.max(0, Math.min(n - 1, i));
    return [pts[2 * k]!, pts[2 * k + 1]!] as const;
  };
  let len = 0;
  for (let i = 1; i < n; i++) len += Math.hypot(pts[2 * i]! - pts[2 * i - 2]!, pts[2 * i + 1]! - pts[2 * i - 1]!);
  const m = Math.max(2, Math.round(len / step) + 1);
  const x: number[] = [];
  const y: number[] = [];
  for (let j = 0; j < m; j++) {
    const g = (j / (m - 1)) * (n - 1);
    const i = Math.min(n - 2, Math.floor(g));
    const t = g - i;
    const [x0, y0] = P(i - 1);
    const [x1, y1] = P(i);
    const [x2, y2] = P(i + 1);
    const [x3, y3] = P(i + 2);
    const t2 = t * t;
    const t3 = t2 * t;
    const cr = (a: number, b: number, c: number, d: number) =>
      0.5 * (2 * b + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t2 + (-a + 3 * b - 3 * c + d) * t3);
    x.push(cr(x0, x1, x2, x3));
    y.push(cr(y0, y1, y2, y3));
  }
  return { x, y };
}

const smooth = (e0: number, e1: number, v: number) => {
  const k = Math.min(1, Math.max(0, (v - e0) / (e1 - e0)));
  return k * k * (3 - 2 * k);
};

/** Builds the merged geometry of all folds in world space (rest pose). */
export function buildFoldGeometry(folds: Fold[], opts: { low: boolean }): BufferGeometry {
  const camera = createStageCamera();
  camera.updateMatrixWorld();
  const q = camera.quaternion;
  const c = camera.position;
  const D = CAMERA_DIST;

  // the glass shell in camera coordinates (centre and radius measured on the reference)
  const cx = ((SHELL_X - ORB_X) * D) / F;
  const cy = (-(SHELL_Y - ORB_Y) * D) / F;
  const cc = cx * cx + cy * cy + D * D - SHELL_RADIUS * SHELL_RADIUS;
  /** Depth range [back, front] of the glass shell along the ray through image point (px, py). */
  const span = (px: number, py: number): [number, number] => {
    const rx = (px - ORB_X) / F;
    const ry = -(py - ORB_Y) / F;
    const r2 = rx * rx + ry * ry + 1;
    const rc = rx * cx + ry * cy + D; // ray · centre (the ray's z is -1, the centre's -D)
    const disc = rc * rc - r2 * cc;
    if (disc <= 0) return [0, 0];
    const s = Math.sqrt(disc);
    return [D - (rc + s) / r2, D - (rc - s) / r2];
  };
  const toWorld = (px: number, py: number, z: number, out: Vector3) => {
    const d = D - z;
    return out.set(((px - ORB_X) * d) / F, (-(py - ORB_Y) * d) / F, -d).applyQuaternion(q).add(c);
  };

  const rows = opts.low ? 12 : 18;
  const step = opts.low ? 3 : 2;
  const pos: number[] = [];
  const dot: number[] = [];
  const info: number[] = [];
  const halo: number[] = [];
  const body: number[] = [];
  const dist: number[] = [];
  const index: number[] = [];

  for (const fold of folds) {
    const lens = fold.q !== undefined && fold.q.length >= 4;
    let { x, y } = resample(fold.pts, step);
    let qx: number[] = [];
    let qy: number[] = [];
    if (lens) {
      // both edges with the same number of samples (arc-length parametrised each)
      const qq = resample(fold.q!, step);
      const m = Math.max(x.length, qq.x.length);
      ({ x, y } = resample(fold.pts, (step * x.length) / m));
      ({ x: qx, y: qy } = resample(fold.q!, (step * qq.x.length) / m));
      const k = Math.min(x.length, qx.length);
      x = x.slice(0, k); y = y.slice(0, k); qx = qx.slice(0, k); qy = qy.slice(0, k);
    }
    const n = x.length;
    const nRows = lens ? rows + 6 : rows;
    const base = pos.length / 3;
    const grid: Vector3[] = [];
    for (let i = 0; i < n; i++) {
      const s = i / (n - 1);
      const [b0, f0] = span(x[i]!, y[i]!);
      const half0 = Math.max(0.05, (f0 - b0) / 2);
      // one-sided sheet: screen-left normal of the direction of travel (y points down)
      const a = Math.max(0, i - 2);
      const b = Math.min(n - 1, i + 2);
      let tx = x[b]! - x[a]!;
      let ty = y[b]! - y[a]!;
      const tl = Math.hypot(tx, ty) || 1;
      tx /= tl;
      ty /= tl;
      const nx = fold.side * ty;
      const ny = -fold.side * tx;
      const w = fold.width * (0.3 + 0.7 * Math.pow(Math.sin(Math.PI * s), 0.6));
      const env = lens ? smooth(0, 0.06, s) * smooth(1, 0.94, s) : smooth(0, 0.25, s) * smooth(1, 0.75, s);
      // the one-sided sheet curls back towards the middle of the sphere
      const dir = fold.depth > 0 ? -1 : 1;
      for (let j = 0; j < nRows; j++) {
        const t = j / (nRows - 1);
        let px: number;
        let py: number;
        let d: number;
        if (lens) {
          const u = (1 - Math.cos(Math.PI * t)) / 2; // both edges are silhouettes
          px = x[i]! + (qx[i]! - x[i]!) * u;
          py = y[i]! + (qy[i]! - y[i]!) * u;
          d = Math.min(Math.hypot(px - x[i]!, py - y[i]!), Math.hypot(px - qx[i]!, py - qy[i]!));
        } else {
          const u = 1 - Math.cos((Math.PI * t) / 2);
          px = x[i]! + nx * w * u;
          py = y[i]! + ny * w * u;
          d = w * u;
        }
        const rr = Math.hypot(px - SHELL_X, py - SHELL_Y);
        if (rr > RIM_PX) {
          px = SHELL_X + ((px - SHELL_X) * RIM_PX) / rr;
          py = SHELL_Y + ((py - SHELL_Y) * RIM_PX) / rr;
        }
        const [bk, fr] = span(px, py);
        const mid = (bk + fr) / 2;
        const half = Math.max(0.02, (fr - bk) / 2) * 0.93;
        let z: number;
        if (lens) {
          // half-ellipse cross-section: bows by `bulge` × the local width (world units)
          const wl = Math.hypot(qx[i]! - x[i]!, qy[i]! - y[i]!) / PX_PER_UNIT;
          const raw = (fold.depth * (1 - t) + (fold.depthQ ?? fold.depth) * t) * half + (fold.bulge ?? 0.35) * wl * Math.sin(Math.PI * t);
          z = mid + half * Math.tanh(raw / half);
        } else {
          const raw = fold.depth * half0 + dir * fold.lift * (w / PX_PER_UNIT) * Math.sin((Math.PI * t) / 2);
          z = mid + half * Math.tanh(raw / half);
        }
        grid.push(toWorld(px, py, z, new Vector3()));
        const g = lens ? fold.gain + ((fold.gainQ ?? fold.gain) - fold.gain) * t : fold.gain;
        const h0 = fold.halo ?? fold.gain;
        const h = lens ? h0 + ((fold.haloQ ?? fold.gainQ ?? h0) - h0) * t : h0;
        info.push(lens ? 0 : t, env, g, fold.dots);
        halo.push(h);
        body.push(fold.body ?? 0);
        dist.push(d);
      }
    }
    // stipple coordinates: world arc length along the fold line and across the sheet
    let along = 0;
    for (let i = 0; i < n; i++) {
      if (i > 0) along += grid[i * nRows]!.distanceTo(grid[(i - 1) * nRows]!);
      let across = 0;
      for (let j = 0; j < nRows; j++) {
        const p = grid[i * nRows + j]!;
        if (j > 0) across += p.distanceTo(grid[i * nRows + j - 1]!);
        pos.push(p.x, p.y, p.z);
        dot.push(along / DOT_SPACING, across / DOT_SPACING);
      }
    }
    for (let i = 0; i < n - 1; i++)
      for (let j = 0; j < nRows - 1; j++) {
        const a = base + i * nRows + j;
        const b = a + nRows;
        index.push(a, b, a + 1, b, b + 1, a + 1);
      }
  }
  const geo = new BufferGeometry();
  geo.setAttribute("position", new BufferAttribute(new Float32Array(pos), 3));
  geo.setAttribute("aDot", new BufferAttribute(new Float32Array(dot), 2));
  geo.setAttribute("aInfo", new BufferAttribute(new Float32Array(info), 4));
  geo.setAttribute("aHalo", new BufferAttribute(new Float32Array(halo), 1));
  geo.setAttribute("aBody", new BufferAttribute(new Float32Array(body), 1));
  geo.setAttribute("aDist", new BufferAttribute(new Float32Array(dist), 1));
  geo.setIndex(index);
  geo.computeVertexNormals();
  return geo;
}

const FOLD_VERT = /* glsl */ `
  uniform float uTime;
  uniform float uEnergy;
  attribute vec2 aDot;
  attribute vec4 aInfo;
  attribute float aHalo;
  attribute float aBody;
  attribute float aDist;
  varying float vBody;
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec2 vDot;
  varying vec4 vInfo;
  varying float vHalo;
  varying float vDist;
  varying float vDepth;
  void main() {
    // a slow ripple across the sheets; zero in the rest pose (uTime = 0)
    float ripple = 0.014 * uEnergy * aInfo.x * min(uTime, 1.0)
      * sin(uTime * 0.9 + position.x * 2.3 + position.y * 1.7 + aInfo.x * 2.0);
    vec3 p = position + normal * ripple;
    vec4 world = modelMatrix * vec4(p, 1.0);
    vNormal = normalize(mat3(modelMatrix) * normal);
    vView = normalize(cameraPosition - world.xyz);
    vDot = aDot;
    vInfo = aInfo;
    vHalo = aHalo;
    vBody = aBody;
    vDist = aDist;
    vDepth = 0.55 + 0.45 * smoothstep(-1.0, 0.7, dot(world.xyz, normalize(cameraPosition)));
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`;

const FOLD_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform vec3 uEdge;
  uniform float uGlow;
  uniform vec4 uFold;   // fold gain, density cap, glow gain, stipple gain
  uniform float uGlowPx; // width of the glow beside a fold, stage px
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec2 vDot;
  varying vec4 vInfo;   // t across a one-sided sheet (0 for a lens), envelope along the fold, fold gain, stipple gain
  varying float vHalo;  // glow gain
  varying float vBody;  // face gain
  varying float vDist;  // image distance from the fold line, stage px
  varying float vDepth;
  void main() {
    float facing = abs(dot(normalize(vNormal), normalize(vView)));
    // a thin sheet glowing through its thickness: light along the view ray ∝ 1 / cos
    float dens = min(1.0 / max(facing, 1e-3), uFold.y);
    float fold = dens - 1.0;                                  // the light piled up towards a fold
    float glow = exp(-vDist / uGlowPx);                       // light scattered beside it
    vec2 g = fract(vDot) - 0.5;
    float dots = smoothstep(0.27, 0.07, length(g)) * min(dens, 3.0);
    // a one-sided sheet fades out before its open edge, which is not a fold
    float fade = 1.0 - smoothstep(0.5, 1.0, vInfo.x);
    float a = ((fold * vInfo.z + vBody) * uFold.x + glow * uFold.z * vHalo + dots * uFold.w * vInfo.w) * fade * vInfo.y * vDepth * uGlow;
    float edge = clamp(fold / 6.0 + glow * 0.3, 0.0, 1.0);
    vec3 col = mix(uColor, uEdge, edge);
    // pure emitted light: adds to the colour and leaves coverage (alpha) to the glass body
    gl_FragColor = vec4(col * a, 0.0);
  }
`;

/** Material of the orb that goes with a set of folds (generated with them by core_design/export.py). */
export interface FoldLook {
  /** fold gain, density cap, glow gain, stipple gain */
  shade: number[];
  /** width of the glow beside a fold, stage px */
  glowPx: number;
  /** glass shell: rim gain, body gain, rim power, inner glow */
  shell: number[];
  /** surface points gain */
  points: number;
  /** glass body opacity */
  absorb: number;
}

/** Fold gain, density cap, glow gain, stipple gain (per-sheet gains carry the fitted brightness). */
export const FOLD_SHADE: [number, number, number, number] = [1, 12, 1, 1];
/** Width of the glow beside a fold, stage px. */
export const FOLD_GLOW_PX = 5;

export interface FoldSilk {
  group: Group;
  setFolds(folds: Fold[]): void;
  /** fold gain, density cap, glow gain, stipple gain[, glow width px] */
  setShade(shade: number[]): void;
  dispose(): void;
}

export function createFoldSilk(shared: Record<string, IUniform>, folds: Fold[], opts: { low: boolean }): FoldSilk {
  const group = new Group();
  const shade = { value: [...FOLD_SHADE] as number[] };
  const glowPx = { value: FOLD_GLOW_PX };
  const mat = new ShaderMaterial({
    vertexShader: FOLD_VERT,
    fragmentShader: FOLD_FRAG,
    uniforms: { ...shared, uFold: shade, uGlowPx: glowPx },
    transparent: true,
    depthWrite: false,
    side: DoubleSide,
    blending: CustomBlending,
    blendSrc: OneFactor,
    blendDst: OneFactor,
    blendSrcAlpha: ZeroFactor,
    blendDstAlpha: OneFactor,
  });
  let geo = buildFoldGeometry(folds, opts);
  const mesh = new Mesh(geo, mat);
  mesh.frustumCulled = false;
  group.add(mesh);
  return {
    group,
    setFolds(next) {
      geo.dispose();
      geo = buildFoldGeometry(next, opts);
      mesh.geometry = geo;
    },
    setShade(s) {
      shade.value = s.slice(0, 4);
      if (s[4] !== undefined && s[4] > 0) glowPx.value = s[4];
    },
    dispose() {
      geo.dispose();
      mat.dispose();
    },
  };
}
