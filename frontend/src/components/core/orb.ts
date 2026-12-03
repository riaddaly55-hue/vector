/** The orb: glass shell, stippled surface points and the silk sheets. */
import { BufferAttribute, BufferGeometry, CustomBlending, FrontSide, Group, Mesh, NormalBlending, OneFactor, Points, ShaderMaterial, SphereGeometry, ZeroFactor } from "three";
import type { IUniform } from "three";
import type { FoldLook, FoldSilk } from "./folds";
import { createSilk, FITTED_POINTS, FITTED_SHELL, FITTED_SILK, type Look, type Silk } from "./silk";
import { createStageCamera, SHELL_RADIUS, SHELL_X, SHELL_Y, stageToWorld } from "./stageCamera";

export const SHELL_VERT = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec3 vPos;
  void main() {
    vec4 world = modelMatrix * vec4(position, 1.0);
    vNormal = normalize(mat3(modelMatrix) * normal);
    vView = normalize(cameraPosition - world.xyz);
    vPos = position;
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`;

const SHELL_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform vec3 uEdge;
  uniform float uGlow;
  uniform vec4 uShell;   // rim gain, body gain, rim power, inner glow
  uniform float uBodyPow; // falloff of the body glow from the rim inwards
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec3 vPos;
  void main() {
    float f = 1.0 - abs(dot(normalize(vNormal), vView));
    float rim = pow(f, uShell.z);                                       // thin bright rim of the glass
    float lower = 0.65 + 0.55 * smoothstep(0.3, -0.9, vPos.y - vPos.x * 0.4);  // lower-left is brightest
    float inner = pow(1.0 - f, 2.0);                                    // light held inside the glass
    float a = (rim * uShell.x + pow(f, uBodyPow) * uShell.y + inner * uShell.w) * uGlow * lower;
    vec3 col = mix(uColor, uEdge, rim);
    gl_FragColor = vec4(col * a, 0.0);
  }
`;

// The glass body absorbs the light behind it: the reference orb is darker inside than the
// backdrop around it, which additive light alone cannot produce. Front faces only, so the
// absorption is applied once; it fades towards the rim, where the glass is seen edge-on.
const ABSORB_FRAG = /* glsl */ `
  uniform float uAbsorb;
  varying vec3 vNormal;
  varying vec3 vView;
  void main() {
    float facing = abs(dot(normalize(vNormal), vView));
    gl_FragColor = vec4(0.0, 0.0, 0.0, uAbsorb * smoothstep(0.0, 0.5, facing));
  }
`;
/** Pure emitted light: adds to the colour, leaves coverage (alpha) to the glass body. */
const EMITTED = { blending: CustomBlending, blendSrc: OneFactor, blendDst: OneFactor, blendSrcAlpha: ZeroFactor, blendDstAlpha: OneFactor } as const;

/** Opacity of the glass body at its centre. */
export const GLASS_ABSORB = 0.62;

export const POINT_VERT = /* glsl */ `
  uniform float uTime;
  uniform float uSize;
  uniform float uPixelRatio;
  attribute float aSeed;
  varying float vAlpha;
  void main() {
    vec3 p = position * (1.0 + sin(uTime * 0.7 + aSeed * 6.2831) * 0.006);
    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    vec3 n = normalize(mat3(modelViewMatrix) * normalize(position));
    vAlpha = (0.12 + 0.88 * (1.0 - abs(n.z))) * (0.4 + 0.6 * fract(aSeed * 13.7));
    gl_PointSize = uSize * uPixelRatio;
    gl_Position = projectionMatrix * mv;
  }
`;

export const POINT_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform float uGlow;
  varying float vAlpha;
  void main() {
    float d = length(gl_PointCoord - 0.5);
    if (d > 0.5) discard;
    float a = smoothstep(0.5, 0.0, d) * vAlpha * 0.6 * uGlow;
    gl_FragColor = vec4(uColor * a, a);
  }
`;

function fibonacciSphere(n: number, radius: number): { pos: Float32Array; seed: Float32Array } {
  const pos = new Float32Array(n * 3);
  const seed = new Float32Array(n);
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < n; i++) {
    const y = 1 - (i / (n - 1)) * 2;
    const r = Math.sqrt(1 - y * y);
    const th = golden * i;
    pos.set([Math.cos(th) * r * radius, y * radius, Math.sin(th) * r * radius], i * 3);
    seed[i] = Math.abs((Math.sin(i * 12.9898) * 43758.5453) % 1);
  }
  return { pos, seed };
}

export interface Orb {
  group: Group;
  /** The fitted parametric silk (production). */
  silk: Silk | null;
  /** The fold sheets traced from the reference (fitting lab only, see scripts/visual_qa/core_design). */
  folds: FoldSilk | null;
  /** Apply a complete material state (see `Look`; with folds the first four numbers are the fold shade). */
  setLook(look: Look): void;
  /** Opacity of the glass body (design loop). */
  setAbsorb(v: number): void;
  dispose(): void;
}

export function buildOrb(
  shared: Record<string, IUniform>,
  /** `folds`: a traced fold silk built by the fitting lab (scripts/visual_qa/core_design) in place of the fitted silk. */
  opts: { low: boolean; pixelRatio: number; folds?: { silk: FoldSilk; look: FoldLook }; glass?: "measured" | "unit" },
): Orb {
  const group = new Group();
  const fl = opts.folds?.look;
  const folds = opts.folds?.silk ?? null;
  const silk = folds ? null : createSilk(shared, FITTED_SILK, opts.low ? { u: 220, v: 32 } : { u: 420, v: 56 });
  group.add((silk ?? folds)!.group);
  if (fl) folds?.setShade([...fl.shade, fl.glowPx]);

  // The glass: shell, absorbing body and surface points, on the sphere measured on the reference
  // (centre and silhouette of its rim ring). `glass: "unit"` keeps the unit sphere the parametric
  // silk's material was first fitted with (fitting scripts only).
  const glass = new Group();
  if (opts.glass !== "unit") {
    const camera = createStageCamera();
    camera.updateMatrixWorld();
    stageToWorld(camera, SHELL_X, SHELL_Y, 0, glass.position);
    glass.scale.setScalar(SHELL_RADIUS);
  }
  group.add(glass);

  const absorb = { value: fl?.absorb ?? GLASS_ABSORB };
  const absorbMat = new ShaderMaterial({
    vertexShader: SHELL_VERT,
    fragmentShader: ABSORB_FRAG,
    uniforms: { uAbsorb: absorb },
    transparent: true,
    depthWrite: false,
    side: FrontSide,
    blending: NormalBlending,
  });

  const shell = { value: [...(fl?.shell ?? FITTED_SHELL)] as number[] };
  // the fitted silk's material was fitted with a fixed body falloff; the fold fits tie it to the rim power
  const bodyPow = { value: fl ? fl.shell[2]! * 0.35 : 1.5 };
  const pointGain = { value: fl?.points ?? FITTED_POINTS };
  const shellGeo = new SphereGeometry(1.0, 96, 64);
  const shellMat = new ShaderMaterial({
    vertexShader: SHELL_VERT,
    fragmentShader: SHELL_FRAG,
    uniforms: { ...shared, uShell: shell, uBodyPow: bodyPow },
    transparent: true,
    depthWrite: false,
    ...EMITTED,
  });
  glass.add(new Mesh(shellGeo, shellMat));
  const body = new Mesh(shellGeo, absorbMat);
  body.renderOrder = -1; // after the atmosphere and floor, before the orb's light
  glass.add(body);

  const { pos, seed } = fibonacciSphere(opts.low ? 3000 : 8000, 0.99);
  const pointGeo = new BufferGeometry();
  pointGeo.setAttribute("position", new BufferAttribute(pos, 3));
  pointGeo.setAttribute("aSeed", new BufferAttribute(seed, 1));
  const pointMat = new ShaderMaterial({
    vertexShader: POINT_VERT,
    fragmentShader: POINT_FRAG.replace("uniform float uGlow;", "uniform float uGlow;\n  uniform float uPointGain;").replace("* uGlow;", "* uGlow * uPointGain;").replace("vec4(uColor * a, a)", "vec4(uColor * a, 0.0)"),
    uniforms: { ...shared, uSize: { value: 1.4 }, uPixelRatio: { value: opts.pixelRatio }, uPointGain: pointGain },
    transparent: true,
    depthWrite: false,
    ...EMITTED,
  });
  glass.add(new Points(pointGeo, pointMat));

  return {
    group,
    silk,
    folds,
    setLook(look) {
      silk?.setShade(look.slice(0, 7));
      folds?.setShade(look.slice(0, 4));
      shell.value = look.slice(7, 11);
      if (folds) bodyPow.value = (look[9] ?? 6) * 0.35;
      pointGain.value = look[11] ?? fl?.points ?? FITTED_POINTS;
    },
    setAbsorb(v) {
      absorb.value = v;
    },
    dispose() {
      silk?.dispose();
      folds?.dispose();
      for (const d of [shellGeo, shellMat, absorbMat, pointGeo, pointMat]) d.dispose();
    },
  };
}
