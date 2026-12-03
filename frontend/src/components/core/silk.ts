/**
 * Silk geometry of the Energy Core.
 *
 * Each sheet is one continuous ruled surface inside the unit sphere. Its two edges run
 * along closed curves A(u) and B(u) on the sphere surface; the cloth between them is the
 * great-circle arc from A to B, pulled towards the centre by a bulge profile. Where the
 * surface turns edge-on to the viewer the fresnel term produces the luminous folds and
 * cusps of the reference; where it faces the viewer only the stipple grid is visible.
 *
 * The rest pose (`FITTED_SILK`) was obtained by fitting these parameters to the reference
 * image with `scripts/visual_qa/fit_core.cjs`; animation only perturbs it slightly so the
 * silhouette stays recognisable.
 */
import { AdditiveBlending, DoubleSide, Euler, Group, Matrix3, Matrix4, Mesh, PlaneGeometry, ShaderMaterial } from "three";
import type { IUniform } from "three";

/** One sheet: 15 numbers. */
export interface SheetParams {
  a: [number, number, number]; // Euler XYZ of curve A's frame
  aAmp: number; // out-of-plane amplitude of curve A (0 = great circle)
  aPhase: number;
  b: [number, number, number];
  bAmp: number;
  bPhase: number;
  twist: number; // parameter offset of B relative to A (fraction of the loop)
  bulge0: number; // mean inward pull of the cloth, 0..0.9
  bulge1: number; // variation of the pull along the loop
  bulgePhase: number;
  k: number; // lobes of the edge curves (1..3)
}

export type SilkParams = SheetParams[];

export const SHEET_SIZE = 15;

export function toVector(params: SilkParams): number[] {
  return params.flatMap((s) => [
    ...s.a, s.aAmp, s.aPhase, ...s.b, s.bAmp, s.bPhase, s.twist, s.bulge0, s.bulge1, s.bulgePhase, s.k,
  ]);
}

export function fromVector(v: number[]): SilkParams {
  const out: SilkParams = [];
  for (let i = 0; i + SHEET_SIZE <= v.length; i += SHEET_SIZE) {
    const x = (j: number) => v[i + j] ?? 0;
    out.push({
      a: [x(0), x(1), x(2)], aAmp: x(3), aPhase: x(4),
      b: [x(5), x(6), x(7)], bAmp: x(8), bPhase: x(9),
      twist: x(10), bulge0: x(11), bulge1: x(12), bulgePhase: x(13), k: x(14),
    });
  }
  return out;
}

// Fitted to docs/design/reference/hud-dashboard-1600x900.jpg (see fidelity report): Round-B
// geometry search, then material fit with the production atmosphere behind the orb (Round D).
export const FITTED_SILK: SilkParams = fromVector([
  1.4305, 1.0873, -2.3495, 0.2946, 1.0539, -2.8382, -3.088, 0.3766, 0.2949, 4.4953, -0.1571, 0.7413, 0.2089, 5.129, 2.1771,
  3.1419, -2.9715, -1.6559, 0.0384, 1.7727, 2.9053, -1.2576, -1.2378, 0.3318, 6.2409, 0.3146, 0.1104, 0.0107, 0.3548, 2.4436,
]);

const SILK_VERT = /* glsl */ `
  uniform float uTime;
  uniform float uEnergy;
  uniform mat3 uA;
  uniform mat3 uB;
  uniform vec4 uAP;     // amp, phase, k, -
  uniform vec4 uBP;     // amp, phase, twist, -
  uniform vec4 uBulge;  // b0, b1, phase, -
  varying vec3 vPos;
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec2 vUv;
  const float TAU = 6.28318530718;

  vec3 curve(mat3 m, float u, float amp, float phase, float k) {
    float th = TAU * u;
    return m * normalize(vec3(cos(th), sin(th), amp * sin(k * th + phase)));
  }

  vec3 surf(float u, float v) {
    float wob = 0.04 * uEnergy * sin(uTime * 0.7 + u * TAU) * min(uTime, 1.0);
    vec3 a = curve(uA, u, uAP.x, uAP.y + 0.25 * sin(uTime * 0.31) + wob, uAP.z);
    vec3 b = curve(uB, u + uBP.z, uBP.x, uBP.y - 0.22 * sin(uTime * 0.23 + 1.0) + 0.22 * sin(1.0) - wob, uAP.z);
    vec3 m = mix(a, b, v);
    float len = max(length(m), 1e-3);
    float bulge = clamp(uBulge.x + uBulge.y * sin(TAU * u + uBulge.z + 0.3 * sin(uTime * 0.2)), 0.0, 0.92);
    float pull = 1.0 - bulge * pow(sin(3.14159265 * v), 0.8);
    return (m / len) * pull * 0.985;
  }

  void main() {
    float u = position.x + 0.5;
    float v = position.y + 0.5;
    vec3 p = surf(u, v);
    vec3 pu = surf(u + 0.002, v) - p;
    vec3 pv = surf(u, min(v + 0.01, 1.0)) - surf(u, max(v - 0.01, 0.0));
    vec3 n = normalize(cross(pu, pv));
    vec4 world = modelMatrix * vec4(p, 1.0);
    vPos = p;
    vNormal = normalize(mat3(modelMatrix) * n);
    vView = normalize(cameraPosition - world.xyz);
    vUv = vec2(u, v);
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`;

const SILK_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform vec3 uEdge;
  uniform float uGlow;
  uniform vec4 uShade;  // fresnel gain, fresnel power, edge gain, stipple gain
  uniform vec4 uShade2; // halo gain (soft bloom around folds), stipple rows along u, along v, -
  varying vec3 vPos;
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec2 vUv;
  void main() {
    float facing = abs(dot(normalize(vNormal), vView));
    float fres = pow(1.0 - facing, uShade.y);
    float edge = exp(-pow(min(vUv.y, 1.0 - vUv.y) / 0.012, 2.0));     // cloth meets the shell
    vec2 g = fract(vec2(vUv.x * uShade2.y, vUv.y * uShade2.z)) - 0.5;   // stipple rows
    float dots = smoothstep(0.26, 0.06, length(g)) * (0.35 + 0.65 * (1.0 - facing));
    float depth = 0.5 + 0.5 * smoothstep(-1.0, 0.7, vPos.z);
    float halo = pow(1.0 - facing, uShade.y * 0.35);                    // wide, soft part of the fold glow
    float a = (fres * uShade.x + halo * uShade2.x + edge * uShade.z + dots * uShade.w + 0.006) * uGlow * depth;
    vec3 col = mix(uColor, uEdge, clamp(fres * 1.5 + edge, 0.0, 1.0));
    gl_FragColor = vec4(col * a, a);
  }
`;

// Shading fitted with fit_shade.cjs: fresnel gain, fresnel power, edge gain, stipple gain.
// All emissive gains were then scaled by 0.6 so the orb's mean brightness in the live HUD
// matches the reference (the correlation metric used for fitting is brightness-invariant).
export const DEFAULT_SHADE: [number, number, number, number] = [0.4434, 1.448, 0.669, 0.2142];
// Halo gain, stipple density along u and along v.
export const DEFAULT_SHADE2: [number, number, number] = [0.0054, 342.299, 62.17];
// Glass shell: rim gain, body gain, rim power, inner glow gain (fitted with the shading).
export const FITTED_SHELL: [number, number, number, number] = [0.4758, 0.0288, 2.011, 0.039];
// Surface point cloud gain.
export const FITTED_POINTS = 0.7698;

/** Complete material state of the orb (12 numbers), fitted by fit_shade.cjs. */
export type Look = number[];
export const lookOf = (): Look => [...DEFAULT_SHADE, ...DEFAULT_SHADE2, ...FITTED_SHELL, FITTED_POINTS];

function eulerMatrix(e: [number, number, number]): Matrix3 {
  return new Matrix3().setFromMatrix4(new Matrix4().makeRotationFromEuler(new Euler(e[0], e[1], e[2])));
}

export interface Silk {
  group: Group;
  setParams(params: SilkParams): void;
  setShade(shade: number[]): void;
  dispose(): void;
}

export function createSilk(
  shared: Record<string, IUniform>,
  params: SilkParams,
  segments: { u: number; v: number },
): Silk {
  const group = new Group();
  const geo = new PlaneGeometry(1, 1, segments.u, segments.v);
  const shade = { value: [...DEFAULT_SHADE] as number[] };
  const shade2 = { value: [...DEFAULT_SHADE2, 0] as number[] };
  const mats: ShaderMaterial[] = [];
  const build = (p: SilkParams) => {
    while (mats.length < p.length) {
      const mat = new ShaderMaterial({
        vertexShader: SILK_VERT,
        fragmentShader: SILK_FRAG,
        uniforms: {
          ...shared,
          uShade: shade,
          uShade2: shade2,
          uA: { value: new Matrix3() },
          uB: { value: new Matrix3() },
          uAP: { value: [0, 0, 2, 0] },
          uBP: { value: [0, 0, 0, 0] },
          uBulge: { value: [0, 0, 0, 0] },
        },
        transparent: true,
        depthWrite: false,
        side: DoubleSide,
        blending: AdditiveBlending,
      });
      mats.push(mat);
      group.add(new Mesh(geo, mat));
    }
    group.children.forEach((child, i) => {
      child.visible = i < p.length;
    });
    p.forEach((s, i) => {
      const u = mats[i]!.uniforms;
      u.uA!.value = eulerMatrix(s.a);
      u.uB!.value = eulerMatrix(s.b);
      u.uAP!.value = [s.aAmp, s.aPhase, Math.max(1, Math.round(s.k)), 0];
      u.uBP!.value = [s.bAmp, s.bPhase, s.twist, 0];
      u.uBulge!.value = [s.bulge0, s.bulge1, s.bulgePhase, 0];
    });
  };
  build(params);
  return {
    group,
    setParams: build,
    setShade(s) {
      shade.value = s.slice(0, 4);
      if (s.length >= 7) shade2.value = [...s.slice(4, 7), 0];
    },
    dispose() {
      geo.dispose();
      for (const m of mats) m.dispose();
    },
  };
}
