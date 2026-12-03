/**
 * WebGL Energy Core: a translucent sphere filled with folded "silk" sheets, stippled
 * with points, floating above a holographic pedestal. Loaded lazily (separate chunk) so
 * the HUD shell stays light on the 4 GB reference Chromebook.
 *
 * Geometry is sized in sphere radii; the camera is placed so that at the 1600×900
 * reference layout one radius is ~220 CSS px and the pedestal sits 1.27 radii below.
 */
import {
  AdditiveBlending,
  BufferAttribute,
  BufferGeometry,
  Color,
  CurvePath,
  DoubleSide,
  EdgesGeometry,
  Group,
  IcosahedronGeometry,
  LineBasicMaterial,
  LineCurve3,
  LineSegments,
  Matrix3,
  Mesh,
  PerspectiveCamera,
  PlaneGeometry,
  Points,
  RingGeometry,
  Scene,
  ShaderMaterial,
  SphereGeometry,
  TorusGeometry,
  TubeGeometry,
  Vector3,
  Vector4,
  WebGLRenderer,
} from "three";
import type { CoreState } from "./EnergyCore";

export type QualityTier = "static" | "low" | "balanced" | "ultra";

interface StyleTarget {
  color: Color;
  edge: Color;
  energy: number; // fold amplitude multiplier
  speed: number; // animation speed multiplier
  spin: number; // rad/s around Y
  pulse: number; // brightness pulse amount
  glow: number; // overall brightness
  motif: Partial<Record<Motif, number>>; // state-specific overlays (design sheet)
}

type Motif = "wave" | "smooth" | "geo" | "ring" | "tri";
const MOTIFS: Motif[] = ["wave", "smooth", "geo", "ring", "tri"];

const CYAN = new Color("#9fe9ff");
const WHITE = new Color("#f2fbff");
const RED = new Color("#ff3b4a");
const RED_EDGE = new Color("#ffb0b0");

const STYLES: Record<CoreState, StyleTarget> = {
  startup: { color: CYAN, edge: WHITE, energy: 0.6, speed: 0.6, spin: 0.05, pulse: 0.3, glow: 0.6, motif: {} },
  idle: { color: CYAN, edge: WHITE, energy: 1.0, speed: 1.0, spin: 0.06, pulse: 0.05, glow: 1.0, motif: {} },
  listening: { color: CYAN, edge: WHITE, energy: 0.8, speed: 1.6, spin: 0.08, pulse: 0.1, glow: 0.8, motif: { wave: 1 } },
  thinking: { color: CYAN, edge: WHITE, energy: 0.9, speed: 2.4, spin: 0.18, pulse: 0.1, glow: 0.65, motif: { geo: 1 } },
  processing: { color: CYAN, edge: WHITE, energy: 0.9, speed: 2.4, spin: 0.18, pulse: 0.1, glow: 0.65, motif: { geo: 1 } },
  executing: { color: CYAN, edge: WHITE, energy: 0.6, speed: 1.8, spin: 0.6, pulse: 0.05, glow: 0.35, motif: { ring: 1 } },
  responding: { color: CYAN, edge: WHITE, energy: 0.9, speed: 1.8, spin: 0.1, pulse: 0.2, glow: 0.75, motif: { smooth: 1 } },
  alert: { color: RED, edge: RED_EDGE, energy: 0.7, speed: 2.0, spin: 0.12, pulse: 0.5, glow: 0.7, motif: { tri: 1 } },
  error: { color: RED, edge: RED_EDGE, energy: 0.5, speed: 0.4, spin: 0.02, pulse: 0.1, glow: 0.6, motif: {} },
};

const SHEET_VERT = /* glsl */ `
  uniform float uTime;
  uniform float uEnergy;
  uniform vec4 uWave;   // k1, k2, phase, amplitude
  uniform mat3 uRot;
  varying vec3 vPos;
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec2 vUv;
  void main() {
    vec2 p = position.xy;                       // [-1.05, 1.05]^2
    float t = uTime;
    float a = uWave.w * uEnergy;
    float h = a * sin(uWave.x * p.x + uWave.z + t * 0.9)
            + 0.55 * a * sin(uWave.y * p.y - uWave.z * 1.7 + t * 0.6)
            + 0.35 * a * sin((p.x + p.y) * 2.3 + t * 1.3 + uWave.z);
    // Analytic partial derivatives for the normal.
    float dx = a * uWave.x * cos(uWave.x * p.x + uWave.z + t * 0.9)
             + 0.35 * a * 2.3 * cos((p.x + p.y) * 2.3 + t * 1.3 + uWave.z);
    float dy = 0.55 * a * uWave.y * cos(uWave.y * p.y - uWave.z * 1.7 + t * 0.6)
             + 0.35 * a * 2.3 * cos((p.x + p.y) * 2.3 + t * 1.3 + uWave.z);
    vec3 local = vec3(p, h);
    vec3 n = normalize(vec3(-dx, -dy, 1.0));
    vec3 world = (modelMatrix * vec4(uRot * local, 1.0)).xyz;
    vPos = uRot * local;
    vNormal = normalize(mat3(modelMatrix) * (uRot * n));
    vView = normalize(cameraPosition - world);
    vUv = p;
    gl_Position = projectionMatrix * viewMatrix * vec4(world, 1.0);
  }
`;

const SHEET_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform vec3 uEdge;
  uniform float uGlow;
  uniform float uDots;
  varying vec3 vPos;
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec2 vUv;
  void main() {
    float r = length(vPos);
    if (r > 1.0) discard;
    float facing = abs(dot(normalize(vNormal), vView));
    float fres = pow(1.0 - facing, 3.0);                 // bright where the silk folds away
    float rim = smoothstep(0.955, 1.0, r);               // where the sheet meets the shell
    vec2 g = fract(vUv * uDots) - 0.5;                   // stipple
    float dots = smoothstep(0.22, 0.04, length(g)) * 0.6 * (0.45 + 0.55 * (1.0 - facing));
    float depthFade = 0.55 + 0.45 * smoothstep(-1.0, 0.6, vPos.z);
    float a = (fres * 0.8 + rim * 0.55 + dots * 0.95 + 0.01) * uGlow * depthFade;
    vec3 col = mix(uColor, uEdge, clamp(fres * 1.4 + rim, 0.0, 1.0));
    gl_FragColor = vec4(col * a, a);
  }
`;

const SHELL_VERT = /* glsl */ `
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
  varying vec3 vNormal;
  varying vec3 vView;
  varying vec3 vPos;
  void main() {
    float f = 1.0 - abs(dot(normalize(vNormal), vView));
    float rim = pow(f, 4.0);
    float lower = smoothstep(0.2, -0.9, vPos.y) * 0.6 + 0.6;   // brighter lower-left rim
    float a = (rim * 1.3 + pow(f, 1.6) * 0.08) * uGlow * lower;
    vec3 col = mix(uColor, uEdge, rim);
    gl_FragColor = vec4(col * a, a);
  }
`;

const POINT_VERT = /* glsl */ `
  uniform float uTime;
  uniform float uSize;
  uniform float uPixelRatio;
  attribute float aSeed;
  varying float vAlpha;
  void main() {
    vec3 p = position;
    float wob = sin(uTime * 0.7 + aSeed * 6.2831) * 0.01;
    p *= 1.0 + wob;
    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    vec3 n = normalize(mat3(modelViewMatrix) * normalize(position));
    float facing = abs(n.z);
    vAlpha = (0.15 + 0.85 * (1.0 - facing)) * (0.4 + 0.6 * fract(aSeed * 13.7));
    gl_PointSize = uSize * uPixelRatio;
    gl_Position = projectionMatrix * mv;
  }
`;

const POINT_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform float uGlow;
  varying float vAlpha;
  void main() {
    vec2 c = gl_PointCoord - 0.5;
    float d = length(c);
    if (d > 0.5) discard;
    float a = smoothstep(0.5, 0.0, d) * vAlpha * 0.75 * uGlow;
    gl_FragColor = vec4(uColor * a, a);
  }
`;

const RING_VERT = /* glsl */ `
  varying vec2 vXY;
  void main() {
    vXY = position.xy;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

// A flat ring whose brightness is a sum of thin gaussian bands (radius, width, gain).
const RING_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform float uGlow;
  uniform float uTime;
  uniform vec4 uBands[5];
  uniform float uArc;        // a brighter travelling arc (cyan highlight)
  varying vec2 vXY;
  void main() {
    float r = length(vXY);
    float ang = atan(vXY.y, vXY.x);
    float a = 0.0;
    for (int i = 0; i < 5; i++) {
      vec4 b = uBands[i];
      float d = (r - b.x) / b.y;
      a += exp(-d * d) * b.z;
    }
    // front of the pedestal (towards camera, +y in ring space) is brighter
    float front = 0.55 + 0.45 * smoothstep(-0.2, 1.0, sin(ang));
    float arc = uArc * exp(-pow((ang - 0.35 - 0.15 * sin(uTime * 0.3)) / 0.22, 2.0))
              * exp(-pow((r - 1.30) / 0.03, 2.0));
    a = a * front * uGlow + arc;
    vec3 col = mix(uColor, vec3(1.0), clamp(a - 0.6, 0.0, 1.0));
    gl_FragColor = vec4(col * a, a);
  }
`;

const DISC_FRAG = /* glsl */ `
  uniform float uGlow;
  varying vec2 vXY;
  void main() {
    float r = length(vXY);
    // dark brushed-metal top with a soft cyan sheen in the middle
    float sheen = exp(-pow(r / 0.9, 2.0)) * 0.22;
    float edge = smoothstep(1.36, 1.30, r);
    vec3 col = vec3(0.035, 0.05, 0.06) + vec3(0.25, 0.55, 0.65) * sheen * uGlow;
    gl_FragColor = vec4(col, edge * 0.92);
  }
`;

// Horizontal waveform strip crossing the orb: "listening" (spiky, audio-like) and
// "responding" (smooth ribbon). x in [-1.7, 1.7], y across the strip in [-0.5, 0.5].
const WAVE_VERT = /* glsl */ `
  uniform float uTime;
  uniform float uSpiky;
  uniform float uPhase;
  varying float vAcross;
  varying float vEnv;
  void main() {
    float x = position.x;
    float env = exp(-pow(x / 0.85, 2.0));
    float smoothW = 0.28 * sin(x * 4.2 - uTime * 2.2 + uPhase) * env;
    float spiky = 0.0;
    for (int i = 1; i <= 5; i++) {
      float fi = float(i);
      spiky += sin(x * (7.0 + fi * 5.3) - uTime * (3.0 + fi) + uPhase * fi) / fi;
    }
    spiky *= 0.17 * env * (0.6 + 0.4 * sin(uTime * 3.1 + uPhase));
    float y = mix(smoothW, spiky, uSpiky);
    vAcross = position.y;
    vEnv = 0.25 + 0.75 * exp(-pow(x / 1.3, 2.0));
    gl_Position = projectionMatrix * modelViewMatrix * vec4(x, y + position.y * 0.04, 0.0, 1.0);
  }
`;

const WAVE_FRAG = /* glsl */ `
  uniform vec3 uColor;
  uniform float uOpacity;
  varying float vAcross;
  varying float vEnv;
  void main() {
    float core = exp(-pow(vAcross / 0.22, 2.0));
    float a = core * vEnv * uOpacity;
    gl_FragColor = vec4(mix(uColor, vec3(1.0), core * 0.6) * a, a);
  }
`;

const SHEETS: { rot: [number, number, number]; wave: [number, number, number, number] }[] = [
  { rot: [0.35, 0.2, -0.45], wave: [2.2, 1.6, 0.0, 0.32] },
  { rot: [-0.9, 0.6, 0.3], wave: [1.8, 2.4, 1.7, 0.36] },
  { rot: [1.2, -0.4, 0.9], wave: [2.6, 1.3, 3.1, 0.28] },
  { rot: [0.1, 1.3, 1.6], wave: [1.5, 2.0, 4.4, 0.34] },
  { rot: [-0.4, -1.1, -1.2], wave: [2.0, 2.8, 5.6, 0.26] },
];

function rotMatrix([x, y, z]: [number, number, number]): number[] {
  const [cx, sx, cy, sy, cz, sz] = [Math.cos(x), Math.sin(x), Math.cos(y), Math.sin(y), Math.cos(z), Math.sin(z)];
  // R = Rz * Ry * Rx, column-major for mat3
  return [
    cz * cy, sz * cy, -sy,
    cz * sy * sx - sz * cx, sz * sy * sx + cz * cx, cy * sx,
    cz * sy * cx + sz * sx, sz * sy * cx - cz * sx, cy * cx,
  ];
}

function fibonacciSphere(n: number, radius: number): { pos: Float32Array; seed: Float32Array } {
  const pos = new Float32Array(n * 3);
  const seed = new Float32Array(n);
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < n; i++) {
    const y = 1 - (i / (n - 1)) * 2;
    const r = Math.sqrt(1 - y * y);
    const th = golden * i;
    pos.set([Math.cos(th) * r * radius, y * radius, Math.sin(th) * r * radius], i * 3);
    seed[i] = (Math.sin(i * 12.9898) * 43758.5453) % 1;
  }
  return { pos, seed };
}

export interface CoreRenderer {
  setState(state: CoreState): void;
  resize(width: number, height: number): void;
  dispose(): void;
}

export function createCoreRenderer(
  canvas: HTMLCanvasElement,
  opts: { tier: QualityTier; reducedMotion: boolean },
): CoreRenderer {
  const { tier } = opts;
  const animate = tier !== "static";
  const renderer = new WebGLRenderer({
    canvas,
    alpha: true,
    antialias: tier !== "low",
    premultipliedAlpha: true,
    powerPreference: tier === "ultra" ? "high-performance" : "low-power",
  });
  const maxRatio = tier === "ultra" ? 2 : tier === "balanced" ? 1.5 : 1;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, maxRatio));
  renderer.setClearColor(0x000000, 0);

  const scene = new Scene();
  const camera = new PerspectiveCamera(30, 1, 0.1, 50);
  // Camera sits slightly below the orb centre looking up, so the pedestal reads as a thin ellipse.
  const elev = (-8 * Math.PI) / 180;
  const dist = 5.77;
  camera.position.set(0, Math.sin(elev) * dist, Math.cos(elev) * dist);
  camera.lookAt(0, 0, 0);

  const style = STYLES.idle;
  const color = style.color.clone();
  const edge = style.edge.clone();
  const shared = {
    uTime: { value: 0 },
    uEnergy: { value: style.energy },
    uGlow: { value: style.glow },
    uColor: { value: color },
    uEdge: { value: edge },
  };

  const orb = new Group();
  const tilt = new Group();
  tilt.rotation.z = 0.62; // dominant fold rises to the right, as in the reference
  tilt.add(orb);
  scene.add(tilt);

  const seg = tier === "low" || tier === "static" ? 90 : 150;
  const sheetGeo = new PlaneGeometry(2.1, 2.1, seg, seg);
  const disposables: { dispose(): void }[] = [sheetGeo];
  for (const s of SHEETS.slice(0, tier === "low" ? 3 : SHEETS.length)) {
    const mat = new ShaderMaterial({
      vertexShader: SHEET_VERT,
      fragmentShader: SHEET_FRAG,
      uniforms: {
        ...shared,
        uWave: { value: s.wave },
        uRot: { value: new Matrix3().fromArray(rotMatrix(s.rot)) },
        uDots: { value: tier === "low" ? 70 : 110 },
      },
      transparent: true,
      depthWrite: false,
      side: DoubleSide,
      blending: AdditiveBlending,
    });
    disposables.push(mat);
    orb.add(new Mesh(sheetGeo, mat));
  }

  const shellGeo = new SphereGeometry(1.0, 96, 64);
  const shellMat = new ShaderMaterial({
    vertexShader: SHELL_VERT,
    fragmentShader: SHELL_FRAG,
    uniforms: shared,
    transparent: true,
    depthWrite: false,
    blending: AdditiveBlending,
  });
  disposables.push(shellGeo, shellMat);
  scene.add(new Mesh(shellGeo, shellMat));

  const { pos, seed } = fibonacciSphere(tier === "low" ? 3000 : 9000, 0.985);
  const pointGeo = new BufferGeometry();
  pointGeo.setAttribute("position", new BufferAttribute(pos, 3));
  pointGeo.setAttribute("aSeed", new BufferAttribute(seed, 1));
  const pointMat = new ShaderMaterial({
    vertexShader: POINT_VERT,
    fragmentShader: POINT_FRAG,
    uniforms: { ...shared, uSize: { value: 1.5 }, uPixelRatio: { value: renderer.getPixelRatio() } },
    transparent: true,
    depthWrite: false,
    blending: AdditiveBlending,
  });
  disposables.push(pointGeo, pointMat);
  orb.add(new Points(pointGeo, pointMat));

  // Pedestal: dark disc + glowing rings, lying in the XZ plane.
  const pedestal = new Group();
  pedestal.position.y = -1.08;
  pedestal.rotation.x = -Math.PI / 2;
  scene.add(pedestal);
  const discGeo = new RingGeometry(0.0, 1.38, 128, 1);
  const discMat = new ShaderMaterial({
    vertexShader: RING_VERT,
    fragmentShader: DISC_FRAG,
    uniforms: shared,
    transparent: true,
    depthWrite: false,
  });
  pedestal.add(new Mesh(discGeo, discMat));
  const ringGeo = new RingGeometry(0.6, 1.42, 192, 1);
  const ringMat = new ShaderMaterial({
    vertexShader: RING_VERT,
    fragmentShader: RING_FRAG,
    uniforms: {
      ...shared,
      uBands: {
        value: [
          [0.95, 0.03, 1.6, 0],
          [0.95, 0.12, 0.35, 0],
          [0.7, 0.025, 0.35, 0],
          [1.28, 0.025, 0.55, 0],
          [1.37, 0.02, 0.45, 0],
        ].map(([x, y, z, w]) => new Vector4(x, y, z, w)),
      },
      uArc: { value: 1.2 },
    },
    transparent: true,
    depthWrite: false,
    side: DoubleSide,
    blending: AdditiveBlending,
  });
  disposables.push(discGeo, discMat, ringGeo, ringMat);
  const rings = new Mesh(ringGeo, ringMat);
  rings.position.z = 0.002;
  pedestal.add(rings);
  // Lower rim of the pedestal body.
  const base = new Mesh(ringGeo, ringMat);
  base.position.z = -0.14;
  base.scale.setScalar(1.04);
  pedestal.add(base);

  // ---- state motifs (design sheet: listening / thinking / speaking / executing / alert) ----
  const motifOpacity: Record<Motif, { value: number }> = {
    wave: { value: 0 }, smooth: { value: 0 }, geo: { value: 0 }, ring: { value: 0 }, tri: { value: 0 },
  };
  const motifs = new Group();
  scene.add(motifs);
  const waveGeo = new PlaneGeometry(3.4, 1, 360, 1);
  disposables.push(waveGeo);
  for (const [kind, spiky] of [["wave", 1], ["smooth", 0]] as const) {
    for (let i = 0; i < 3; i++) {
      const mat = new ShaderMaterial({
        vertexShader: WAVE_VERT,
        fragmentShader: WAVE_FRAG,
        uniforms: { uTime: shared.uTime, uColor: shared.uEdge, uOpacity: motifOpacity[kind], uSpiky: { value: spiky }, uPhase: { value: i * 2.1 } },
        transparent: true,
        depthWrite: false,
        depthTest: false,
        side: DoubleSide,
        blending: AdditiveBlending,
      });
      disposables.push(mat);
      const mesh = new Mesh(waveGeo, mat);
      mesh.scale.set(1, i === 0 ? 1 : 0.7, 1);
      mesh.position.z = 1.05;
      motifs.add(mesh);
    }
  }
  // Geodesic network (thinking).
  const geoBase = new IcosahedronGeometry(0.9, 2);
  const geoEdges = new EdgesGeometry(geoBase);
  const geoMat = new LineBasicMaterial({ color: CYAN, transparent: true, opacity: 0, blending: AdditiveBlending, depthWrite: false });
  const geoNodes = new ShaderMaterial({
    vertexShader: POINT_VERT,
    fragmentShader: POINT_FRAG,
    uniforms: { uTime: shared.uTime, uColor: shared.uEdge, uGlow: { value: 0 }, uSize: { value: 4.5 }, uPixelRatio: { value: renderer.getPixelRatio() } },
    transparent: true,
    depthWrite: false,
    blending: AdditiveBlending,
  });
  const nodeGeo = new BufferGeometry();
  const nodePos = geoBase.getAttribute("position");
  nodeGeo.setAttribute("position", nodePos);
  nodeGeo.setAttribute("aSeed", new BufferAttribute(new Float32Array(nodePos.count).fill(0.9), 1));
  const geodesic = new Group();
  geodesic.add(new LineSegments(geoEdges, geoMat), new Points(nodeGeo, geoNodes));
  motifs.add(geodesic);
  disposables.push(geoBase, geoEdges, geoMat, geoNodes, nodeGeo);
  // Execution ring.
  const ringMotifGeo = new TorusGeometry(1.08, 0.022, 10, 240);
  const ringMotifMat = new ShaderMaterial({
    vertexShader: SHELL_VERT,
    fragmentShader: `uniform vec3 uEdge; uniform float uOpacity; uniform float uTime; varying vec3 vPos;
      void main() { float a = (0.55 + 0.45 * sin(atan(vPos.y, vPos.x) * 1.0 - uTime * 4.0)) * uOpacity;
      gl_FragColor = vec4(uEdge * a, a); }`,
    uniforms: { uEdge: shared.uEdge, uOpacity: motifOpacity.ring, uTime: shared.uTime },
    transparent: true,
    depthWrite: false,
    blending: AdditiveBlending,
  });
  const execRing = new Mesh(ringMotifGeo, ringMotifMat);
  const execRing2 = new Mesh(ringMotifGeo, ringMotifMat);
  execRing2.scale.setScalar(0.86);
  motifs.add(execRing, execRing2);
  disposables.push(ringMotifGeo, ringMotifMat);
  // Alert triangle with exclamation mark.
  const path = new CurvePath<Vector3>();
  const tv = [new Vector3(0, 0.52, 0), new Vector3(0.52, -0.38, 0), new Vector3(-0.52, -0.38, 0)];
  for (let i = 0; i < 3; i++) path.add(new LineCurve3(tv[i]!, tv[(i + 1) % 3]!));
  const triGeo = new TubeGeometry(path, 96, 0.03, 8, true);
  const bangGeo = new TubeGeometry(new LineCurve3(new Vector3(0, 0.25, 0), new Vector3(0, -0.08, 0)), 4, 0.032, 8, false);
  const dotGeo = new SphereGeometry(0.045, 16, 12);
  const triMat = new ShaderMaterial({
    vertexShader: SHELL_VERT,
    fragmentShader: `uniform vec3 uEdge; uniform float uOpacity; void main() { gl_FragColor = vec4(uEdge * uOpacity, uOpacity); }`,
    uniforms: { uEdge: shared.uEdge, uOpacity: motifOpacity.tri },
    transparent: true,
    depthWrite: false,
    depthTest: false,
    blending: AdditiveBlending,
  });
  const dot = new Mesh(dotGeo, triMat);
  dot.position.y = -0.2;
  const triangle = new Group();
  triangle.add(new Mesh(triGeo, triMat), new Mesh(bangGeo, triMat), dot);
  triangle.position.z = 0.4;
  motifs.add(triangle);
  disposables.push(triGeo, bangGeo, dotGeo, triMat);
  const motifTarget = (m: Motif) => target.motif[m] ?? 0;

  let target: StyleTarget = style;
  let current = { ...style, color: color, edge: edge };
  let raf = 0;
  let last = performance.now();
  let t = 0;
  let disposed = false;
  const speedScale = opts.reducedMotion ? 0.15 : 1;

  const frame = (now: number) => {
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    const k = 1 - Math.exp(-dt * 4); // ~0.6 s transitions
    current = {
      ...current,
      energy: current.energy + (target.energy - current.energy) * k,
      speed: current.speed + (target.speed - current.speed) * k,
      spin: current.spin + (target.spin - current.spin) * k,
      pulse: current.pulse + (target.pulse - current.pulse) * k,
      glow: current.glow + (target.glow - current.glow) * k,
    };
    color.lerp(target.color, k);
    edge.lerp(target.edge, k);
    t += dt * current.speed * speedScale;
    shared.uTime.value = t;
    shared.uEnergy.value = current.energy;
    shared.uGlow.value = current.glow * (1 + current.pulse * Math.sin(t * 5.0) * 0.5);
    for (const m of MOTIFS) motifOpacity[m].value += (motifTarget(m) - motifOpacity[m].value) * k;
    geoMat.opacity = motifOpacity.geo.value * 0.55;
    geoNodes.uniforms.uGlow!.value = motifOpacity.geo.value * 2.2;
    geodesic.rotation.y += dt * 0.35 * speedScale;
    geodesic.rotation.x = 0.3;
    execRing.rotation.set(1.25, t * 0.4, 0);
    execRing2.rotation.set(1.05, -t * 0.6, 0.3);
    motifs.visible = MOTIFS.some((m) => motifOpacity[m].value > 0.002);
    orb.rotation.y += dt * current.spin * speedScale;
    orb.rotation.x = Math.sin(t * 0.15) * 0.08;
    renderer.render(scene, camera);
    if (animate && !disposed) raf = requestAnimationFrame(frame);
  };

  const renderOnce = () => {
    if (!animate) {
      color.copy(target.color);
      edge.copy(target.edge);
      current = { ...target, color, edge };
      shared.uEnergy.value = target.energy;
      shared.uGlow.value = target.glow;
      shared.uTime.value = 1.7;
      for (const m of MOTIFS) motifOpacity[m].value = motifTarget(m);
      geoMat.opacity = motifOpacity.geo.value * 0.55;
      geoNodes.uniforms.uGlow!.value = motifOpacity.geo.value * 2.2;
      motifs.visible = MOTIFS.some((m) => motifOpacity[m].value > 0.002);
      renderer.render(scene, camera);
    }
  };

  const onVisibility = () => {
    if (!animate || disposed) return;
    cancelAnimationFrame(raf);
    if (document.visibilityState === "visible") {
      last = performance.now();
      raf = requestAnimationFrame(frame);
    }
  };
  document.addEventListener("visibilitychange", onVisibility);

  return {
    setState(state) {
      target = STYLES[state];
      renderOnce();
    },
    resize(width, height) {
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      // keep the sphere's on-screen radius fixed to the canvas height
      camera.updateProjectionMatrix();
      if (animate) {
        cancelAnimationFrame(raf);
        last = performance.now();
        raf = requestAnimationFrame(frame);
      } else {
        renderOnce();
      }
    },
    dispose() {
      disposed = true;
      cancelAnimationFrame(raf);
      document.removeEventListener("visibilitychange", onVisibility);
      for (const d of disposables) d.dispose();
      renderer.dispose();
    },
  };
}
