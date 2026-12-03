/**
 * Physical surroundings of the Energy Core, rendered in the same WebGL scene:
 * overhead light beams with drifting haze (screen-space), a glossy reflective floor and a
 * layered metallic pedestal with glowing rims. Dimensions are in orb radii (1 = ~220 px at
 * the orb's depth) and were matched to the reference with the visual QA overlay.
 */
import {
  AdditiveBlending,
  CustomBlending,
  CylinderGeometry,
  DoubleSide,
  Group,
  Mesh,
  NormalBlending,
  OneFactor,
  PlaneGeometry,
  RingGeometry,
  ShaderMaterial,
  TorusGeometry,
  ZeroFactor,
} from "three";
import type { IUniform } from "three";

export const PEDESTAL_TOP = -1.218;

// ---------------------------------------------------------------- atmosphere (beams)
const ATMO_VERT = /* glsl */ `
  uniform vec4 uWindow;  // visible stage rectangle (x, y, w, h) in stage px
  varying vec2 vStage;
  void main() {
    vStage = uWindow.xy + vec2(uv.x, 1.0 - uv.y) * uWindow.zw;
    gl_Position = vec4(position.xy, 0.999, 1.0);
  }
`;

const ATMO_FRAG = /* glsl */ `
  uniform float uTime;
  uniform float uGlow;
  varying vec2 vStage;
  float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
  }
  // A soft shaft from 'o' along direction angle 'a' (radians from straight down).
  float beam(vec2 p, vec2 o, float a, float w0, float spread, float len) {
    vec2 d = vec2(sin(a), cos(a));
    vec2 q = p - o;
    float t = dot(q, d);
    if (t < 0.0) return 0.0;
    float perp = abs(q.x * d.y - q.y * d.x);
    float w = w0 + spread * t;
    return exp(-pow(perp / w, 2.0)) * exp(-t / len);
  }
  void main() {
    vec2 p = vStage;
    float haze = 0.75 + 0.5 * noise(p * 0.006 + vec2(uTime * 0.02, -uTime * 0.035));
    float b = 0.0;
    b += beam(p, vec2(812.0, -30.0), 0.0, 90.0, 0.3, 560.0) * 0.22;     // main overhead shaft
    b += beam(p, vec2(812.0, -30.0), 0.0, 14.0, 0.05, 200.0) * 0.1;     // brighter core of it
    b += beam(p, vec2(790.0, -30.0), 0.42, 26.0, 0.14, 380.0) * 0.2;    // fanned rays
    b += beam(p, vec2(835.0, -30.0), -0.45, 26.0, 0.14, 380.0) * 0.2;
    b += beam(p, vec2(1060.0, -60.0), -0.36, 22.0, 0.05, 300.0) * 0.08; // top-right streaks
    b += beam(p, vec2(1200.0, -60.0), -0.40, 18.0, 0.05, 260.0) * 0.05;
    float top = exp(-pow((p.x - 812.0) / 110.0, 2.0) - pow(p.y / 70.0, 2.0)) * 0.35;   // source glow
    float orbHaze = exp(-pow(length(p - vec2(816.0, 400.0)) / 430.0, 2.0)) * 0.07;  // lit air around the core
    float underGlow = exp(-pow((p.x - 812.0) / 120.0, 2.0) - pow((p.y - 630.0) / 40.0, 2.0)) * 0.14; // light between orb and pedestal
    float floorGlow = exp(-pow((p.x - 808.0) / 520.0, 2.0) - pow((p.y - 760.0) / 120.0, 2.0)) * 0.10;
    float a = (b * haze + top + floorGlow + underGlow + orbHaze * haze) * uGlow;
    vec3 col = mix(vec3(0.62, 0.72, 0.78), vec3(0.85, 0.93, 0.97), clamp(b * 2.0, 0.0, 1.0));
    gl_FragColor = vec4(col * a, a);
  }
`;

// Light hanging in the air over the pedestal, drawn over the floor and the pedestal: it rises
// from the lit top surface and fades upwards towards the orb, strongest under the orb's centre.
// Shape measured on the reference (light added over y 600-670 relative to the bare backdrop):
// ~86 at (816, 632), e-folding 25 px upwards, half width ~120 px with a wide tail.
const HAZE_FRAG = /* glsl */ `
  uniform float uGlow;
  uniform vec3 uColor;
  varying vec2 vStage;
  void main() {
    vec2 p = vStage;
    float dx = p.x - 816.0;
    float across = 0.75 * exp(-pow(dx / 120.0, 2.0)) + 0.25 * exp(-pow(dx / 300.0, 2.0));
    float rise = p.y < 640.0 ? exp(-(640.0 - p.y) / 25.0) : 0.55;   // over the top surface: dimmer
    float end = 1.0 - smoothstep(660.0, 672.0, p.y);                 // nothing below the top tier
    float a = 0.49 * across * rise * end * uGlow;
    gl_FragColor = vec4(mix(uColor, vec3(1.0), 0.6) * a, 0.0);
  }
`;

// ---------------------------------------------------------------- floor
const FLOOR_VERT = /* glsl */ `
  varying vec3 vWorld;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
  }
`;

const FLOOR_FRAG = /* glsl */ `
  uniform float uTime;
  uniform float uGlow;
  uniform vec3 uColor;
  varying vec3 vWorld;
  void main() {
    vec2 xz = vWorld.xz;
    float r = length(xz);
    vec3 V = normalize(cameraPosition - vWorld);
    float grazing = pow(1.0 - V.y, 4.0);                         // glossy sheen at shallow angles
    float pool = exp(-pow(r / 2.0, 2.0));                          // light pool around the pedestal
    float front = smoothstep(1.3, 1.6, xz.y);
    // reflection of the pedestal glow / overhead beam: a vertical streak towards the viewer
    float streak = exp(-pow(xz.x / (0.07 + 0.05 * max(xz.y - 1.3, 0.0)), 2.0)) * front * exp(-max(xz.y - 1.4, 0.0) * 1.2);
    float sideRefl = exp(-pow((abs(xz.x) - 3.2) / 0.25, 2.0)) * smoothstep(0.0, 2.0, xz.y) * 0.25;
    float stageEdge = exp(-pow((r - 2.15) / 0.012, 2.0)) * smoothstep(0.4, -0.6, xz.y);  // back half only: the front lies under the command bar
    float seam = exp(-pow(xz.x / 0.006, 2.0)) * front * 0.5;
    vec3 base = vec3(0.028, 0.037, 0.043);
    float light = pool * 0.26 + grazing * 0.08 + streak * 0.45 + sideRefl + stageEdge * 0.5 + seam * 0.4;
    vec3 col = base * (0.55 + 0.9 * pool) + mix(uColor, vec3(1.0), 0.6) * light * uGlow * 0.55;
    float fade = 1.0 - smoothstep(6.0, 11.0, r);
    gl_FragColor = vec4(col, fade * 0.96);
  }
`;

// ---------------------------------------------------------------- pedestal
const METAL_VERT = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vWorld;
  varying vec3 vLocal;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    vLocal = position;
    vNormal = normalize(mat3(modelMatrix) * normal);
    gl_Position = projectionMatrix * viewMatrix * w;
  }
`;

// Dark brushed metal lit by the overhead beam: specular streak, front glare, rim light.
const METAL_FRAG = /* glsl */ `
  uniform float uGlow;
  uniform vec3 uColor;
  uniform float uTop;          // 1 for horizontal top faces
  varying vec3 vNormal;
  varying vec3 vWorld;
  varying vec3 vLocal;
  void main() {
    vec3 N = normalize(vNormal);
    vec3 V = normalize(cameraPosition - vWorld);
    vec3 L = normalize(vec3(0.0, 1.0, 0.15));
    vec3 H = normalize(L + V);
    float spec = pow(max(dot(N, H), 0.0), 60.0);
    float fres = pow(1.0 - max(dot(N, V), 0.0), 3.0);
    float ang = atan(vWorld.x, vWorld.z);                       // 0 = facing the camera
    float glare = exp(-pow(ang / 0.065, 2.0)) * 1.4;
    float r = length(vWorld.xz);
    // top faces: concentric brushing and the reflected beam as a horizontal streak
    float brush = 0.5 + 0.5 * sin(r * 160.0);
    float topStreak = uTop * exp(-pow(vWorld.x / 0.32, 2.0)) * exp(-pow((vWorld.z - 0.05) / 0.12, 2.0));
    float topSheen = uTop * ((0.025 + 0.02 * brush) * smoothstep(1.2, 0.3, r) + 0.07 * smoothstep(0.9, 1.15, r));
    vec3 base = vec3(0.035, 0.045, 0.052);
    vec3 lightCol = mix(uColor, vec3(1.0), 0.7);
    vec3 col = base + lightCol * (spec * 0.35 + fres * 0.10 + glare * (1.0 - uTop) * 0.55 + topStreak * 0.8 + topSheen) * uGlow;
    gl_FragColor = vec4(col, 1.0);
  }
`;

// Thin emissive rim: brightest at the sides, where it is seen along its length, and dim at the
// front (measured on the reference: ~250 at the sides, ~95 at the front); a travelling cyan
// highlight on 'uArc'.
const RIM_FRAG = /* glsl */ `
  uniform float uGlow;
  uniform vec3 uColor;
  uniform float uGain;
  uniform float uArc;
  uniform float uTime;
  varying vec3 vWorld;
  varying vec3 vNormal;
  varying vec3 vLocal;
  void main() {
    float ang = atan(vWorld.x, vWorld.z);
    float front = 0.35 + 0.65 * pow(abs(sin(ang)), 2.0);
    float glare = exp(-pow(ang / 0.02, 2.0)) * 0.8;
    float arc = uArc * exp(-pow((ang - 0.62 - 0.08 * sin(uTime * 0.25)) / 0.16, 2.0));
    vec3 cyan = vec3(0.35, 0.92, 1.0);
    vec3 col = mix(uColor, vec3(1.0), 0.65) * (front + glare) * uGain * uGlow + cyan * arc * 1.6;
    float a = clamp(max(col.r, max(col.g, col.b)), 0.0, 1.0);
    gl_FragColor = vec4(col, a);
  }
`;

// Glowing ring band on the pedestal top (the bright ellipse under the orb).
const BAND_VERT = /* glsl */ `
  varying vec3 vWorld;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
  }
`;
const BAND_FRAG = /* glsl */ `
  uniform float uGlow;
  uniform vec3 uColor;
  uniform vec4 uBand;      // radius, core width, halo width, gain
  varying vec3 vWorld;
  void main() {
    float r = length(vWorld.xz);
    float ang = atan(vWorld.x, vWorld.z);
    float front = 0.5 + 0.5 * pow(abs(sin(ang)), 1.5) + 0.35 * exp(-pow((ang + 1.35) / 0.45, 2.0));
    // Seen almost edge-on the band is thinner than a pixel vertically; widen it to at least
    // ~1.3 px in screen space (and dim it to keep the energy) so it does not break into dashes.
    float px = fwidth(r) * 1.3;
    float w = max(uBand.y, px);
    float core = exp(-pow((r - uBand.x) / w, 2.0)) * (uBand.y / w * 0.6 + 0.4);
    float halo = exp(-pow((r - uBand.x) / max(uBand.z, px * 3.0), 2.0)) * 0.25;
    float a = (core + halo) * uBand.w * front * uGlow;
    vec3 col = mix(uColor, vec3(1.0), 0.55 + 0.4 * clamp(core, 0.0, 1.0));
    gl_FragColor = vec4(col * a, a);
  }
`;

export interface Environment {
  atmosphere: Mesh;
  floor: Mesh;
  pedestal: Group;
  dispose(): void;
}

export function buildEnvironment(
  shared: Record<string, IUniform>,
  window: { x: number; y: number; w: number; h: number } = { x: 0, y: 0, w: 1600, h: 900 },
): Environment {
  const disposables: { dispose(): void }[] = [];
  const track = <T extends { dispose(): void }>(x: T) => (disposables.push(x), x);

  const atmosphere = new Mesh(
    track(new PlaneGeometry(2, 2)),
    track(new ShaderMaterial({
      vertexShader: ATMO_VERT,
      fragmentShader: ATMO_FRAG,
      uniforms: { ...shared, uWindow: { value: [window.x, window.y, window.w, window.h] } },
      transparent: true,
      depthWrite: false,
      depthTest: false,
      blending: AdditiveBlending,
    })),
  );
  atmosphere.frustumCulled = false;
  atmosphere.renderOrder = -10;

  const floorY = PEDESTAL_TOP - 0.215;
  const floor = new Mesh(
    track(new PlaneGeometry(24, 24, 1, 1)),
    track(new ShaderMaterial({
      vertexShader: FLOOR_VERT,
      fragmentShader: FLOOR_FRAG,
      uniforms: shared,
      transparent: true,
      depthWrite: true,
      blending: NormalBlending,
    })),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.y = floorY;
  floor.renderOrder = -5;

  // Pedestal tiers: [radius, top y, height]
  const pedestal = new Group();
  const metal = (top: number) =>
    track(new ShaderMaterial({
      vertexShader: METAL_VERT,
      fragmentShader: METAL_FRAG,
      uniforms: { ...shared, uTop: { value: top } },
    }));
  const sideMat = metal(0);
  const topMat = metal(1);
  const tiers: [number, number, number][] = [
    [1.17, PEDESTAL_TOP, 0.05],
    [1.25, PEDESTAL_TOP - 0.055, 0.07],
    [1.3, PEDESTAL_TOP - 0.125, 0.085],
  ];
  const rimMat = (gain: number, arc = 0) =>
    track(new ShaderMaterial({
      vertexShader: METAL_VERT,
      fragmentShader: RIM_FRAG,
      uniforms: { ...shared, uGain: { value: gain }, uArc: { value: arc } },
      transparent: true,
      depthWrite: false,
      blending: AdditiveBlending,
    }));
  tiers.forEach(([r, y, h], i) => {
    const side = new Mesh(track(new CylinderGeometry(r, r * 1.005, h, 160, 1, true)), sideMat);
    side.position.y = y - h / 2;
    const cap = new Mesh(track(new RingGeometry(i === 0 ? 0 : tiers[i - 1]![0], r, 160, 1)), topMat);
    cap.rotation.x = -Math.PI / 2;
    cap.position.y = y;
    const rim = new Mesh(track(new TorusGeometry(r, i === 1 ? 0.009 : 0.0065, 6, 220)), rimMat([0.9, 0.2, 0.3][i]!, i === 1 ? 1.4 : 0));
    rim.rotation.x = Math.PI / 2;
    rim.position.y = y;
    pedestal.add(side, cap, rim);
  });
  // bright inner ring band and its faint companion
  const bandGeo = track(new RingGeometry(0.55, 1.12, 200, 1));
  const band = (radius: number, core: number, halo: number, gain: number, lift: number) => {
    const m = new Mesh(bandGeo, track(new ShaderMaterial({
      vertexShader: BAND_VERT,
      fragmentShader: BAND_FRAG,
      uniforms: { ...shared, uBand: { value: [radius, core, halo, gain] } },
      transparent: true,
      depthWrite: false,
      depthTest: false, // drawn over the pedestal top; depth testing made it z-fight into dashes
      side: DoubleSide,
      blending: AdditiveBlending,
    })));
    m.renderOrder = 2;
    m.rotation.x = -Math.PI / 2;
    m.position.y = PEDESTAL_TOP + lift;
    return m;
  };
  pedestal.add(band(0.865, 0.007, 0.05, 1.7, 0.004), band(1.0, 0.005, 0.025, 0.22, 0.002), band(0.62, 0.005, 0.03, 0.12, 0.002));

  const haze = new Mesh(
    track(new PlaneGeometry(2, 2)),
    track(new ShaderMaterial({
      vertexShader: ATMO_VERT,
      fragmentShader: HAZE_FRAG,
      uniforms: { ...shared, uWindow: { value: [window.x, window.y, window.w, window.h] } },
      transparent: true,
      depthWrite: false,
      depthTest: false,
      blending: CustomBlending,
      blendSrc: OneFactor,
      blendDst: OneFactor,
      blendSrcAlpha: ZeroFactor,
      blendDstAlpha: OneFactor,
    })),
  );
  haze.frustumCulled = false;
  haze.renderOrder = 1; // over the floor and the pedestal, under the glowing bands
  pedestal.add(haze);

  return {
    atmosphere,
    floor,
    pedestal,
    dispose() {
      for (const d of disposables) d.dispose();
    },
  };
}
