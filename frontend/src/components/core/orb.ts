/** The orb: glass shell, stippled surface points and the silk sheets. */
import { AdditiveBlending, BufferAttribute, BufferGeometry, Group, Mesh, Points, ShaderMaterial, SphereGeometry } from "three";
import type { IUniform } from "three";
import { createSilk, FITTED_POINTS, FITTED_SHELL, FITTED_SILK, type Look, type Silk } from "./silk";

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
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec3 vPos;
  void main() {
    float f = 1.0 - abs(dot(normalize(vNormal), vView));
    float rim = pow(f, uShell.z);
    float lower = 0.65 + 0.55 * smoothstep(0.3, -0.9, vPos.y - vPos.x * 0.4);  // lower-left is brightest
    float inner = pow(1.0 - f, 2.0);                                    // light held inside the glass
    float a = (rim * uShell.x + pow(f, 1.5) * uShell.y + inner * uShell.w) * uGlow * lower;
    vec3 col = mix(uColor, uEdge, rim);
    gl_FragColor = vec4(col * a, a);
  }
`;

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
  silk: Silk;
  /** Apply a complete material state (see `Look`). */
  setLook(look: Look): void;
  dispose(): void;
}

export function buildOrb(shared: Record<string, IUniform>, opts: { low: boolean; pixelRatio: number }): Orb {
  const group = new Group();
  const silk = createSilk(shared, FITTED_SILK, opts.low ? { u: 220, v: 32 } : { u: 420, v: 56 });
  group.add(silk.group);

  const shell = { value: [...FITTED_SHELL] as number[] };
  const pointGain = { value: FITTED_POINTS };
  const shellGeo = new SphereGeometry(1.0, 96, 64);
  const shellMat = new ShaderMaterial({
    vertexShader: SHELL_VERT,
    fragmentShader: SHELL_FRAG,
    uniforms: { ...shared, uShell: shell },
    transparent: true,
    depthWrite: false,
    blending: AdditiveBlending,
  });
  group.add(new Mesh(shellGeo, shellMat));

  const { pos, seed } = fibonacciSphere(opts.low ? 3000 : 8000, 0.99);
  const pointGeo = new BufferGeometry();
  pointGeo.setAttribute("position", new BufferAttribute(pos, 3));
  pointGeo.setAttribute("aSeed", new BufferAttribute(seed, 1));
  const pointMat = new ShaderMaterial({
    vertexShader: POINT_VERT,
    fragmentShader: POINT_FRAG.replace("uniform float uGlow;", "uniform float uGlow;\n  uniform float uPointGain;").replace("* uGlow;", "* uGlow * uPointGain;"),
    uniforms: { ...shared, uSize: { value: 1.4 }, uPixelRatio: { value: opts.pixelRatio }, uPointGain: pointGain },
    transparent: true,
    depthWrite: false,
    blending: AdditiveBlending,
  });
  group.add(new Points(pointGeo, pointMat));

  return {
    group,
    silk,
    setLook(look) {
      silk.setShade(look.slice(0, 7));
      shell.value = look.slice(7, 11);
      pointGain.value = look[11] ?? FITTED_POINTS;
    },
    dispose() {
      silk.dispose();
      for (const d of [shellGeo, shellMat, pointGeo, pointMat]) d.dispose();
    },
  };
}
