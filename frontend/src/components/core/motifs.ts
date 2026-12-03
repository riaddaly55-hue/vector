/**
 * State motifs from the design sheet, drawn over the orb: listening (audio waveform),
 * thinking (geodesic network), speaking (smooth wave ribbon), executing (orbiting rings),
 * alert (warning triangle).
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
  Mesh,
  PlaneGeometry,
  Points,
  ShaderMaterial,
  SphereGeometry,
  TorusGeometry,
  TubeGeometry,
  Vector3,
} from "three";
import type { IUniform } from "three";
import { POINT_FRAG, POINT_VERT, SHELL_VERT } from "./orb";

export type Motif = "wave" | "smooth" | "geo" | "ring" | "tri";
export const MOTIFS: Motif[] = ["wave", "smooth", "geo", "ring", "tri"];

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

export interface Motifs {
  group: Group;
  update(dt: number, t: number, targets: Partial<Record<Motif, number>>, k: number): void;
  dispose(): void;
}

export function buildMotifs(shared: Record<string, IUniform>, pixelRatio: number, cyan: Color): Motifs {
  const disposables: { dispose(): void }[] = [];
  const track = <T extends { dispose(): void }>(x: T) => (disposables.push(x), x);
  const opacity: Record<Motif, { value: number }> = {
    wave: { value: 0 }, smooth: { value: 0 }, geo: { value: 0 }, ring: { value: 0 }, tri: { value: 0 },
  };
  const group = new Group();

  const waveGeo = track(new PlaneGeometry(3.4, 1, 360, 1));
  for (const [kind, spiky] of [["wave", 1], ["smooth", 0]] as const) {
    for (let i = 0; i < 3; i++) {
      const mesh = new Mesh(waveGeo, track(new ShaderMaterial({
        vertexShader: WAVE_VERT,
        fragmentShader: WAVE_FRAG,
        uniforms: { uTime: shared.uTime!, uColor: shared.uEdge!, uOpacity: opacity[kind], uSpiky: { value: spiky }, uPhase: { value: i * 2.1 } },
        transparent: true,
        depthWrite: false,
        depthTest: false,
        side: DoubleSide,
        blending: AdditiveBlending,
      })));
      mesh.scale.set(1, i === 0 ? 1 : 0.7, 1);
      mesh.position.z = 1.05;
      group.add(mesh);
    }
  }

  const geoBase = track(new IcosahedronGeometry(0.9, 2));
  const geoMat = track(new LineBasicMaterial({ color: cyan, transparent: true, opacity: 0, blending: AdditiveBlending, depthWrite: false }));
  const geoNodes = track(new ShaderMaterial({
    vertexShader: POINT_VERT,
    fragmentShader: POINT_FRAG,
    uniforms: { uTime: shared.uTime!, uColor: shared.uEdge!, uGlow: { value: 0 }, uSize: { value: 4.5 }, uPixelRatio: { value: pixelRatio } },
    transparent: true,
    depthWrite: false,
    blending: AdditiveBlending,
  }));
  const nodeGeo = track(new BufferGeometry());
  const nodePos = geoBase.getAttribute("position");
  nodeGeo.setAttribute("position", nodePos);
  nodeGeo.setAttribute("aSeed", new BufferAttribute(new Float32Array(nodePos.count).fill(0.9), 1));
  const geodesic = new Group();
  geodesic.add(new LineSegments(track(new EdgesGeometry(geoBase)), geoMat), new Points(nodeGeo, geoNodes));
  group.add(geodesic);

  const ringGeo = track(new TorusGeometry(1.08, 0.022, 10, 240));
  const ringMat = track(new ShaderMaterial({
    vertexShader: SHELL_VERT,
    fragmentShader: `uniform vec3 uEdge; uniform float uOpacity; uniform float uTime; varying vec3 vPos;
      void main() { float a = (0.55 + 0.45 * sin(atan(vPos.y, vPos.x) - uTime * 4.0)) * uOpacity;
      gl_FragColor = vec4(uEdge * a, a); }`,
    uniforms: { uEdge: shared.uEdge!, uOpacity: opacity.ring, uTime: shared.uTime! },
    transparent: true,
    depthWrite: false,
    blending: AdditiveBlending,
  }));
  const ring1 = new Mesh(ringGeo, ringMat);
  const ring2 = new Mesh(ringGeo, ringMat);
  ring2.scale.setScalar(0.86);
  group.add(ring1, ring2);

  const path = new CurvePath<Vector3>();
  const tv = [new Vector3(0, 0.52, 0), new Vector3(0.52, -0.38, 0), new Vector3(-0.52, -0.38, 0)];
  for (let i = 0; i < 3; i++) path.add(new LineCurve3(tv[i]!, tv[(i + 1) % 3]!));
  const triMat = track(new ShaderMaterial({
    vertexShader: SHELL_VERT,
    fragmentShader: `uniform vec3 uEdge; uniform float uOpacity; void main() { gl_FragColor = vec4(uEdge * uOpacity, uOpacity); }`,
    uniforms: { uEdge: shared.uEdge!, uOpacity: opacity.tri },
    transparent: true,
    depthWrite: false,
    depthTest: false,
    blending: AdditiveBlending,
  }));
  const dot = new Mesh(track(new SphereGeometry(0.045, 16, 12)), triMat);
  dot.position.y = -0.2;
  const triangle = new Group();
  triangle.add(
    new Mesh(track(new TubeGeometry(path, 96, 0.03, 8, true)), triMat),
    new Mesh(track(new TubeGeometry(new LineCurve3(new Vector3(0, 0.25, 0), new Vector3(0, -0.08, 0)), 4, 0.032, 8, false)), triMat),
    dot,
  );
  triangle.position.z = 0.4;
  group.add(triangle);

  const apply = () => {
    geoMat.opacity = opacity.geo.value * 0.55;
    geoNodes.uniforms.uGlow!.value = opacity.geo.value * 2.2;
    group.visible = MOTIFS.some((m) => opacity[m].value > 0.002);
  };
  return {
    group,
    update(dt, t, targets, k) {
      for (const m of MOTIFS) opacity[m].value += ((targets[m] ?? 0) - opacity[m].value) * k;
      geodesic.rotation.set(0.3, geodesic.rotation.y + dt * 0.35, 0);
      ring1.rotation.set(1.25, t * 0.4, 0);
      ring2.rotation.set(1.05, -t * 0.6, 0.3);
      apply();
    },
    dispose() {
      for (const d of disposables) d.dispose();
    },
  };
}
