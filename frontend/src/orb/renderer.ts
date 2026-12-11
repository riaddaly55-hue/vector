/**
 * Raw WebGL renderer of the official Orb art (no library; WebGL2, or WebGL1 with the same GLSL ES 1.00
 * shaders). It draws the art translated and uniformly scaled into a full-viewport canvas, and brings it to
 * life without changing what it is (docs/design/vector-motion-system.md §3).
 *
 * Quality: the art is resampled to the exact device-pixel grid with a separable triangle (tent) filter whose
 * support widens with the minification, the standard antialiased "bilinear" downscale of image editors. It
 * was chosen by measurement: against the official home-screen reference it scored NCC 0.950 / SSIM 0.847,
 * ahead of area, bicubic and Lanczos-3 resampling, and it adds no ringing. Filtering happens in the art's
 * own sRGB encoding, as in the reference. Resampling runs only when the size or placement changes: pass 1
 * filters rows into texture T1, pass 2 filters columns into T2.
 *
 * At motion phase 0 (and in the static tier) pass 3 copies T2 1:1 to the canvas: the official art, pixel for
 * pixel. In motion, pass 3 is the motion shader, which samples T2 and changes only light and the bounded
 * rotation of the art's own bands (src/orb/motion.ts); two small blurred copies of T2 give the glow, and a
 * point pass adds sparks that only show where the art already carries light.
 *
 * Output is premultiplied with alpha = max(R, G, B): over the black page the result equals the art
 * exactly, and the art's black surround never covers anything drawn behind the canvas.
 */
import { ORB_ART } from "./art";
import { IDENTITY_UNIFORMS, type OrbUniforms, type TierSpec } from "./motion";
import type { DeviceFrame } from "./placement";

export type OrbBackend = "webgl2" | "webgl";

export interface OrbDrawResult {
  /** Device-px rectangle the art was drawn into (x, y from the canvas top-left), or null when off-screen. */
  region: { x: number; y: number; w: number; h: number } | null;
  /** True when the frame was the exact art (phase 0 or static). */
  exact: boolean;
}

export interface OrbRenderer {
  readonly backend: OrbBackend;
  /**
   * Redraw the whole canvas (its backing store must already be sized). Without `motion`, or at phase 0, the
   * exact art. Null if the context is lost.
   */
  draw(frame: DeviceFrame, motion?: { u: OrbUniforms; tier: TierSpec }): OrbDrawResult | null;
  dispose(): void;
}

/** Most taps per filter pass: enough for scales down to 1/31 (an Orb ≈ 43 px wide). */
const MAX_TAPS = 64;
const MIN_SCALE = 2 / (MAX_TAPS - 2);
/** Spark particles the renderer can draw (the tiers use up to 72). */
export const MAX_SPARKS = 96;
/** Margin around the art's content box for the glow in motion, in Orb radii. */
const GLOW_MARGIN = 0.16;

const VERTEX = `
attribute vec2 aPos;
void main() { gl_Position = vec4(aPos, 0.0, 1.0); }`;

// One tent-filter pass. Pass 1 (rows): uAxis = 0, output column -> art x. Pass 2 (columns): uAxis = 1,
// output row (top-down) -> art y. Outside the stored source range the art is black, so a missing tap adds
// weight but no colour.
const FILTER = `
precision highp float;
uniform sampler2D uSrc;
uniform vec2 uSrcSize;
uniform float uAxis;
uniform float uOrigin;   // device coordinate of art coordinate 0 on this axis
uniform float uScale;    // device px per art px on this axis
uniform float uRegion;   // device coordinate of output index 0 on this axis
uniform float uStart;    // art index stored at source index 0 on this axis
uniform float uCross;    // source index of output index 0 on the other axis
uniform float uRadius;   // filter support, art px
void main() {
  vec2 o = floor(gl_FragCoord.xy);
  float i = uAxis < 0.5 ? o.x : o.y;
  float u = (uRegion + i + 0.5 - uOrigin) / uScale - 0.5;
  float j0 = ceil(u - uRadius);
  vec4 acc = vec4(0.0);
  float wsum = 0.0;
  for (int k = 0; k < ${MAX_TAPS}; k++) {
    float j = j0 + float(k);
    float w = 1.0 - abs(j - u) / uRadius;
    if (w <= 0.0) {
      if (j > u) break;
      continue;
    }
    float s = j - uStart;
    float lim = uAxis < 0.5 ? uSrcSize.x : uSrcSize.y;
    if (s >= 0.0 && s < lim) {
      vec2 tc = uAxis < 0.5 ? vec2(s + 0.5, o.y + uCross + 0.5) : vec2(o.x + uCross + 0.5, s + 0.5);
      acc += w * texture2D(uSrc, tc / uSrcSize);
    }
    wsum += w;
  }
  gl_FragColor = wsum > 0.0 ? acc / wsum : vec4(0.0);
}`;

const COMPOSITE = `
precision highp float;
uniform sampler2D uSrc;
uniform vec2 uSrcSize;
uniform vec2 uRegion;    // device px (top-down) of T2's first texel
uniform float uCanvasH;
void main() {
  vec2 p = vec2(floor(gl_FragCoord.x), uCanvasH - 1.0 - floor(gl_FragCoord.y)) - uRegion;
  vec4 c = texture2D(uSrc, (p + 0.5) / uSrcSize);
  gl_FragColor = vec4(c.rgb, max(c.r, max(c.g, c.b)));
}`;

// 4×4 (or 2×2) box average with bilinear taps at block corners: the base of the glow.
const DOWN = `
precision highp float;
uniform sampler2D uSrc;
uniform vec2 uSrcSize;
uniform float uFactor;   // 4 or 2
void main() {
  vec2 o = floor(gl_FragCoord.xy) * uFactor;
  vec4 acc;
  if (uFactor > 3.0) {
    acc = texture2D(uSrc, (o + vec2(1.0, 1.0)) / uSrcSize) + texture2D(uSrc, (o + vec2(3.0, 1.0)) / uSrcSize)
        + texture2D(uSrc, (o + vec2(1.0, 3.0)) / uSrcSize) + texture2D(uSrc, (o + vec2(3.0, 3.0)) / uSrcSize);
    acc *= 0.25;
  } else {
    acc = texture2D(uSrc, (o + vec2(1.0, 1.0)) / uSrcSize);
  }
  gl_FragColor = acc;
}`;

// Separable Gaussian, up to 12 taps each side.
const BLUR = `
precision highp float;
uniform sampler2D uSrc;
uniform vec2 uSrcSize;
uniform vec2 uDir;
uniform float uSigma;
void main() {
  vec2 c = floor(gl_FragCoord.xy) + 0.5;
  float k = min(12.0, ceil(uSigma * 2.6));
  vec4 acc = vec4(0.0);
  float ws = 0.0;
  for (int i = -12; i <= 12; i++) {
    float f = float(i);
    if (abs(f) > k) continue;
    float w = exp(-f * f / (2.0 * uSigma * uSigma));
    acc += w * texture2D(uSrc, (c + uDir * f) / uSrcSize);
    ws += w;
  }
  gl_FragColor = acc / ws;
}`;

// The motion shader: light through the fixed circuitry, bounded band rotations, pulses, shimmer, trails, glow.
const MOTION = `
precision highp float;
uniform sampler2D uSrc;
uniform sampler2D uGlowS;
uniform sampler2D uGlowL;
uniform vec2 uSrcSize;
uniform vec2 uRegion;
uniform float uCanvasH;
uniform vec2 uGlowSUV;   // region px -> small glow uv
uniform vec2 uGlowLUV;   // region px -> large glow uv
uniform vec2 uCenter;    // Orb centre, region px (top-down)
uniform float uR;        // r95, device px
uniform vec4 uRot;       // core, middle, shell rotation, centre swirl (rad)
uniform vec2 uField;     // light field amplitude: low, high octave
uniform float uF0;       // position in the light field's 4 s cycle (0..1); the other phase is half a cycle on
uniform vec4 uOffLow;    // per-cycle offsets of the low octave (phase 0 xy, phase 1 zw)
uniform vec4 uOffHigh;   // the same for the high octave
uniform float uSpin;     // rotation of the shimmer pattern (rad)
uniform vec2 uTwinkle;   // shimmer step (integer) and the blend inside it
uniform vec2 uGain;      // core, shell brightness
uniform vec2 uGlow;      // inner, outer glow
uniform float uShimmer;
uniform float uTrail;
uniform vec3 uPulse0;
uniform vec3 uPulse1;
uniform vec3 uPulse2;
uniform float uSharp;    // 1: Catmull-Rom resampling (keeps the fine circuitry crisp), 0: one bilinear tap
uniform vec3 uStream;    // energy-stream phases: core angle (rad), middle drift (R), shell angle (rad), all wrapped
uniform float uStreamAmp;

float hash(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}
vec2 hash2(float n) { return vec2(hash(vec2(n, 1.7)), hash(vec2(n, 9.2))); }
float vnoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  float a = hash(i), b = hash(i + vec2(1.0, 0.0)), c = hash(i + vec2(0.0, 1.0)), d = hash(i + vec2(1.0, 1.0));
  return mix(mix(a, b, u.x), mix(c, d, u.x), u.y) * 2.0 - 1.0;
}
float pulse(float r, vec3 P) {
  if (P.z <= 0.0) return 0.0;
  float x = (r - P.x) / P.y;
  return P.z * exp(-x * x) * (1.0 - smoothstep(1.05, 1.3, r));
}
// the reference flow (spec §5.2): counter-clockwise shell with a down-right drift, slower clockwise core
vec2 flowAt(vec2 d, float r) {
  vec2 shell = -0.0667 * vec2(-d.y, d.x) + vec2(0.036, 0.076);
  vec2 core = 0.035 * vec2(-d.y, d.x);
  return mix(core, shell, smoothstep(0.2, 0.7, r));
}
// a light field advected along the flow; two phases half a cycle apart keep it from ever smearing. The
// cycle position and the per-cycle offsets come from the CPU in double precision, so the field never
// degrades however long the Orb has been running.
float field(vec2 d, vec2 vel, float freq, vec4 off) {
  float T = 4.0;
  float f0 = uF0;
  float f1 = fract(uF0 + 0.5);
  vec2 q0 = (d - vel * f0 * T) * freq + off.xy;
  vec2 q1 = (d - vel * f1 * T) * freq + off.zw;
  float w0 = 1.0 - abs(2.0 * f0 - 1.0);
  float w1 = 1.0 - w0;
  return (w0 * vnoise(q0) + w1 * vnoise(q1)) / sqrt(w0 * w0 + w1 * w1);
}
float lum(vec3 c) { return max(c.r, max(c.g, c.b)); }
// Value noise periodic in x (n cells), so a shift by any wrapped phase is seamless and never needs a reset.
float pnoise(float x, float y, float n) {
  vec2 i = floor(vec2(x, y));
  vec2 f = vec2(x, y) - i;
  vec2 u = f * f * (3.0 - 2.0 * f);
  float i0 = mod(i.x, n);
  float i1 = mod(i.x + 1.0, n);
  float a = hash(vec2(i0, i.y)), b = hash(vec2(i1, i.y));
  float c = hash(vec2(i0, i.y + 1.0)), e = hash(vec2(i1, i.y + 1.0));
  return mix(mix(a, b, u.x), mix(c, e, u.x), u.y) * 2.0 - 1.0;
}
// Sparse highlights in thin lanes: mostly 0, bright where the noise peaks (about 12 % of the area). Its mean,
// 0.125, is taken off the base light by the caller, so the Orb's average brightness does not change.
float streak(float n) { return smoothstep(0.25, 0.85, n); }
// Light running around a ring band: n cells around, lanes per R across, rotated by a wrapped phase.
float ringStreams(float th, float r, float phase, float n, float lanes, float seed) {
  return streak(pnoise(mod(th - phase, 6.2831853) / 6.2831853 * n, r * lanes + seed, n));
}
// Catmull-Rom resampling of T2 at a texel-space position, in nine bilinear taps (the two middle taps of each
// axis merge into one). A bilinear tap at a sub-pixel offset averages neighbouring texels and loses 10-17 %
// of the circuitry's fine detail; this keeps it within a few per cent. At a whole-texel position (no rotation)
// the weights are exactly 0, 1, 0, 0, so the texel comes back unchanged.
vec4 sharp(vec2 pos) {
  vec2 tc = pos - 0.5;
  vec2 b = floor(tc);
  vec2 f = tc - b;
  vec2 w0 = f * (-0.5 + f * (1.0 - 0.5 * f));
  vec2 w1 = 1.0 + f * f * (-2.5 + 1.5 * f);
  vec2 w2 = f * (0.5 + f * (2.0 - 1.5 * f));
  vec2 w3 = f * f * (-0.5 + 0.5 * f);
  vec2 w12 = w1 + w2;
  vec2 t0 = (b - 0.5) / uSrcSize;
  vec2 t3 = (b + 2.5) / uSrcSize;
  vec2 t12 = (b + 0.5 + w2 / w12) / uSrcSize;
  vec4 c = (texture2D(uSrc, vec2(t0.x, t0.y)) * w0.x + texture2D(uSrc, vec2(t12.x, t0.y)) * w12.x
    + texture2D(uSrc, vec2(t3.x, t0.y)) * w3.x) * w0.y;
  c += (texture2D(uSrc, vec2(t0.x, t12.y)) * w0.x + texture2D(uSrc, vec2(t12.x, t12.y)) * w12.x
    + texture2D(uSrc, vec2(t3.x, t12.y)) * w3.x) * w12.y;
  c += (texture2D(uSrc, vec2(t0.x, t3.y)) * w0.x + texture2D(uSrc, vec2(t12.x, t3.y)) * w12.x
    + texture2D(uSrc, vec2(t3.x, t3.y)) * w3.x) * w3.y;
  return clamp(c, 0.0, 1.0);
}

void main() {
  vec2 p = vec2(floor(gl_FragCoord.x), uCanvasH - 1.0 - floor(gl_FragCoord.y)) - uRegion;
  vec2 pc = p + 0.5;
  vec2 dd = pc - uCenter;
  vec2 d = dd / uR;
  float r = length(d);

  // bounded rotation of the art's own bands (no scaling, no warping): exactly pc when every angle is 0
  float a = mix(mix(uRot.x, uRot.y, smoothstep(0.2, 0.3, r)), uRot.z, smoothstep(0.62, 0.74, r));
  a += uRot.w * (1.0 - smoothstep(0.0, 0.25, r));
  float ca = cos(a);
  float sa = sin(a);
  vec2 rd = vec2(ca * dd.x + sa * dd.y, -sa * dd.x + ca * dd.y);
  vec2 src = pc + (rd - dd);
  vec4 art = uSharp > 0.5 ? sharp(src) : texture2D(uSrc, src / uSrcSize);
  float L = lum(art.rgb);
  // the moving light lives on lit circuitry: the art's faint fringe (outside the rim, below the Orb
  // included) and the dark gaps between circuits keep their own light, so the light field, the streams,
  // the pulse fronts and the trails never lift them (identity rule I-3: nothing under the Orb above 19/255)
  float lit = smoothstep(0.03, 0.15, L);

  vec2 vel = flowAt(d, r);
  float m = uField.x * field(d, vel, 4.0, uOffLow);
  if (uField.y > 0.0) m += uField.y * field(d, vel, 9.5, uOffHigh);
  float lanes = 0.0;
  float laneMean = 0.0;
  if (uStreamAmp > 0.0 && r > 0.03) {
    // energy streams, at the reference clip's speeds: sparse light runs counter-clockwise around the shell
    // in thin lanes, drifts right across the middle body (the clip's yaw) and swirls clockwise in the core.
    // Only the light moves; the circuitry under it stays exactly where it is.
    float th = atan(d.y, d.x);
    float wc = (1.0 - smoothstep(0.2, 0.3, r)) * 0.7;
    float ws = smoothstep(0.62, 0.74, r);
    float wm = (smoothstep(0.2, 0.3, r) - ws) * 0.8;
    float st = 0.0;
    if (wc > 0.0) st += wc * ringStreams(th, r, uStream.x, 16.0, 22.0, 0.0);
    if (wm > 0.0) st += wm * streak(pnoise((d.x - uStream.y) / 0.06, d.y / 0.022 + 31.7, 64.0));
    if (ws > 0.0) st += ws * ringStreams(th, r, uStream.z, 96.0, 48.0, 13.1);
    float fade = uStreamAmp * smoothstep(0.03, 0.1, r);
    lanes = fade * st;
    laneMean = fade * (wc + wm + ws) * 0.125;
  }
  lanes *= lit;
  float g = mix(uGain.x, uGain.y, smoothstep(0.25, 0.7, r)) * (1.0 + m * lit) * (1.0 - laneMean * lit);
  float ps = pulse(r, uPulse0) + pulse(r, uPulse1) + pulse(r, uPulse2);
  g += ps * lit;

  vec3 gs = texture2D(uGlowS, pc * uGlowSUV).rgb;
  if (uShimmer > 0.0) {
    // sparse glints travel along the fine filaments (pixels brighter than their own surroundings)
    float fil = clamp((lum(art.rgb) - 1.1 * lum(gs)) * 2.5, 0.0, 1.0);
    vec2 q = vec2(cos(uSpin) * d.x - sin(uSpin) * d.y, sin(uSpin) * d.x + cos(uSpin) * d.y) * 27.0;
    float s = mix(vnoise(q + hash2(uTwinkle.x) * 19.0), vnoise(q + hash2(uTwinkle.x + 1.0) * 19.0), uTwinkle.y);
    g += uShimmer * fil * smoothstep(0.35, 0.9, s);
  }
  g = max(g, 0.0);

  // brighter or dimmer, never another hue: the pixel's own colour is scaled. Above 1 the gain rolls off
  // towards full brightness, so near-white circuitry keeps its gradations instead of clipping flat.
  float Lg = g <= 1.0 ? L * g : L * g / (1.0 + (g - 1.0) * L);
  vec3 col = L > 0.0 ? art.rgb * (Lg / L) : vec3(0.0);
  // the streams are light added in the art's own colour, so they exist only where there is circuitry; a
  // passing highlight may reach full brightness (the hue is kept), then moves on
  col *= 1.0 + lanes;
  float mx = lum(col);
  if (mx > 1.0) col /= mx;

  if (uTrail > 0.0) {
    // light trails: highlights upstream along the flow, fading
    // fine: three short steps (at most about 2 % of R in all), on lit circuitry only (the lit weight), so a
    // trail never draws light the Orb does not have. (lit is a weight rather than a branch: the texture
    // reads stay in uniform control flow on every GPU.)
    vec2 dir = normalize(vel + vec2(1e-6)) * uR * (0.004 + 0.016 * uTrail);
    vec3 tr = vec3(0.0);
    for (int k = 1; k <= 3; k++) {
      vec4 s = texture2D(uSrc, (src - dir * float(k)) / uSrcSize);
      tr += s.rgb * max(0.0, lum(s.rgb) - 0.55) * (0.6 / float(k));
    }
    col += tr * uTrail * lit;
  }

  // bloom follows the energy: a faint rest level, the travelling pulse fronts, and the impulses (uGlow.x
  // rises with them on the CPU). It never washes over the whole Orb, so the gaps between circuits stay dark.
  col += gs * (uGlow.x + 0.15 * ps);
  // the wide halo stays at the rim, outside the circuitry
  if (uGlow.y > 0.0) col += texture2D(uGlowL, pc * uGlowLUV).rgb * uGlow.y * smoothstep(0.72, 1.0, r);
  col = min(col, vec3(1.0));
  gl_FragColor = vec4(col, lum(col));
}`;

// Sparks: points that travel with the light flow and show only where the art already glows.
const SPARK_VERTEX = `
attribute vec4 aSeed;
uniform vec2 uCenter;    // canvas px, top-down
uniform vec2 uCanvas;
uniform float uR;
uniform float uTime;
uniform float uFlow;
uniform float uPx;       // spark size scale: the Orb's size relative to the home screen at DPR 1
varying float vAlpha;
float h(float n) { return fract(sin(n) * 43758.5453); }
void main() {
  float life = 2.6 + 2.4 * aSeed.w;
  float age = uTime / life + aSeed.z;
  float cycle = mod(floor(age), 997.0);
  float f = fract(age);
  // inside the circuitry: no spark ever drifts past the Orb's own edge
  float r0 = 0.16 + 0.74 * sqrt(h(aSeed.x * 91.7 + cycle * 7.13));
  float th0 = 6.2831853 * h(aSeed.y * 57.3 + cycle * 3.71);
  float om = mix(0.05, -0.08, smoothstep(0.25, 0.7, r0));
  float th = th0 + om * uFlow * 1.4;
  float rr = r0 + 0.012 * sin(uTime * (0.8 + aSeed.w) + aSeed.x * 6.28);
  vec2 pos = uCenter + vec2(cos(th), sin(th)) * rr * uR;
  gl_Position = vec4(pos.x / uCanvas.x * 2.0 - 1.0, 1.0 - pos.y / uCanvas.y * 2.0, 0.0, 1.0);
  gl_PointSize = (1.4 + 1.8 * aSeed.y) * uPx * 2.0;
  float s = sin(3.14159265 * f);
  vAlpha = s * s;
}`;

const SPARK_FRAGMENT = `
precision highp float;
uniform sampler2D uGlowS;
uniform vec2 uGlowSUV;
uniform vec2 uRegion;
uniform float uCanvasH;
uniform float uSparks;
varying float vAlpha;
void main() {
  vec2 pc = vec2(gl_FragCoord.x, uCanvasH - gl_FragCoord.y) - uRegion;
  vec3 g = texture2D(uGlowS, pc * uGlowSUV).rgb;
  float l = max(g.r, max(g.g, g.b));
  float gate = smoothstep(0.12, 0.35, l);
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  float disc = exp(-4.0 * dot(q, q)) * step(dot(q, q), 1.0);
  vec3 hot = mix(g / max(l, 0.001), vec3(1.0, 0.93, 0.78), 0.45);
  vec3 c = hot * vAlpha * gate * disc * uSparks * 0.85;
  gl_FragColor = vec4(c, max(c.r, max(c.g, c.b)));
}`;

type GL = WebGLRenderingContext | WebGL2RenderingContext;

interface Target {
  tex: WebGLTexture;
  fbo: WebGLFramebuffer;
  w: number;
  h: number;
}

function compile(gl: GL, type: number, src: string): WebGLShader {
  const s = gl.createShader(type);
  if (!s) throw new Error("createShader failed");
  gl.shaderSource(s, src);
  gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) {
    throw new Error(`shader: ${gl.getShaderInfoLog(s) ?? "compile failed"}`);
  }
  return s;
}

function program(gl: GL, fragment: string, vertex = VERTEX, attrib = "aPos") {
  const p = gl.createProgram();
  if (!p) throw new Error("createProgram failed");
  gl.attachShader(p, compile(gl, gl.VERTEX_SHADER, vertex));
  gl.attachShader(p, compile(gl, gl.FRAGMENT_SHADER, fragment));
  gl.bindAttribLocation(p, 0, attrib);
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) {
    throw new Error(`program: ${gl.getProgramInfoLog(p) ?? "link failed"}`);
  }
  const uniforms = new Map<string, WebGLUniformLocation | null>();
  const loc = (name: string) => {
    if (!uniforms.has(name)) uniforms.set(name, gl.getUniformLocation(p, name));
    return uniforms.get(name) ?? null;
  };
  return { p, loc };
}

type Program = ReturnType<typeof program>;

function texture(gl: GL, filter: number): WebGLTexture {
  const t = gl.createTexture();
  if (!t) throw new Error("createTexture failed");
  gl.bindTexture(gl.TEXTURE_2D, t);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return t;
}

/** Deterministic spark seeds (the same sparks on every run). */
function sparkSeeds(n: number): Float32Array {
  const out = new Float32Array(n * 4);
  let s = 0x9e3779b9;
  for (let i = 0; i < out.length; i++) {
    s = (Math.imul(s ^ (s >>> 16), 0x45d9f3b) + 0x6d2b79f5) >>> 0;
    out[i] = (s >>> 8) / 0x1000000;
  }
  return out;
}

/** Offset of the light field in one 4 s cycle (deterministic, in [0, 37) on both axes). */
function cycleOffset(cycle: number, octave: number): [number, number] {
  let s = (Math.imul((cycle | 0) ^ 0x2545f491, 0x9e3779b1) + octave * 0x632be5ab) >>> 0;
  s = Math.imul(s ^ (s >>> 15), 0x2c1b3c6d) >>> 0;
  const a = (s >>> 8) / 0x1000000;
  s = Math.imul(s ^ (s >>> 13), 0x297a2d39) >>> 0;
  const b = (s >>> 8) / 0x1000000;
  return [a * 37, b * 37];
}

type TargetKey = "rows" | "cols" | "down4" | "blurA" | "glowS" | "down8" | "blurB" | "glowL";

/** Creates a renderer for `image` (the decoded official art) or returns null when WebGL cannot be used. */
export function createOrbRenderer(canvas: HTMLCanvasElement, image: TexImageSource): OrbRenderer | null {
  const attrs: WebGLContextAttributes = {
    alpha: true,
    premultipliedAlpha: true,
    antialias: false,
    depth: false,
    stencil: false,
    preserveDrawingBuffer: false,
    powerPreference: "low-power",
  };
  let backend: OrbBackend = "webgl2";
  let gl: GL | null = canvas.getContext("webgl2", attrs);
  if (!gl) {
    backend = "webgl";
    gl = canvas.getContext("webgl", attrs) as WebGLRenderingContext | null;
  }
  if (!gl) return null;
  const g = gl;
  // Coordinates up to a few thousand px need highp in the fragment shader; without it, fall back to <img>.
  const hp = g.getShaderPrecisionFormat(g.FRAGMENT_SHADER, g.HIGH_FLOAT);
  const maxTex = g.getParameter(g.MAX_TEXTURE_SIZE) as number;
  if (!hp || hp.precision < 23 || maxTex < Math.max(ORB_ART.width, ORB_ART.height)) return null;

  let filter: Program;
  let composite: Program;
  let art: WebGLTexture;
  try {
    filter = program(g, FILTER);
    composite = program(g, COMPOSITE);
    art = texture(g, g.NEAREST);
    g.pixelStorei(g.UNPACK_FLIP_Y_WEBGL, false);
    g.pixelStorei(g.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    // The art's ICC profile is sRGB, so its raw values are already what the sRGB canvas expects.
    g.pixelStorei(g.UNPACK_COLORSPACE_CONVERSION_WEBGL, g.NONE);
    g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, image);
  } catch {
    return null;
  }
  // The motion programs compile on first use: a GPU that cannot build them keeps the exact still art.
  let motionProgs: { down: Program; blur: Program; motion: Program; spark: Program } | null | undefined;
  const motionPrograms = () => {
    if (motionProgs !== undefined) return motionProgs;
    try {
      motionProgs = {
        down: program(g, DOWN),
        blur: program(g, BLUR),
        motion: program(g, MOTION),
        spark: program(g, SPARK_FRAGMENT, SPARK_VERTEX, "aSeed"),
      };
    } catch {
      motionProgs = null;
    }
    return motionProgs;
  };

  const quad = g.createBuffer();
  g.bindBuffer(g.ARRAY_BUFFER, quad);
  g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), g.STATIC_DRAW);
  const sparks = g.createBuffer();
  g.bindBuffer(g.ARRAY_BUFFER, sparks);
  g.bufferData(g.ARRAY_BUFFER, sparkSeeds(MAX_SPARKS), g.STATIC_DRAW);
  g.disable(g.BLEND);
  g.disable(g.DEPTH_TEST);

  const targets: Partial<Record<TargetKey, Target>> = {};
  const target = (key: TargetKey, w: number, h: number, linear = false): Target | null => {
    const cur = targets[key];
    if (cur && cur.w === w && cur.h === h) return cur;
    if (cur) {
      g.deleteFramebuffer(cur.fbo);
      g.deleteTexture(cur.tex);
      delete targets[key];
    }
    const tex = texture(g, linear ? g.LINEAR : g.NEAREST);
    g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, w, h, 0, g.RGBA, g.UNSIGNED_BYTE, null);
    const fbo = g.createFramebuffer();
    if (!fbo) return null;
    g.bindFramebuffer(g.FRAMEBUFFER, fbo);
    g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, tex, 0);
    if (g.checkFramebufferStatus(g.FRAMEBUFFER) !== g.FRAMEBUFFER_COMPLETE) return null;
    targets[key] = { tex, fbo, w, h };
    return targets[key]!;
  };

  const setFilter = (tex: WebGLTexture, f: number) => {
    g.bindTexture(g.TEXTURE_2D, tex);
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, f);
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MAG_FILTER, f);
  };

  const drawQuad = () => {
    g.bindBuffer(g.ARRAY_BUFFER, quad);
    g.enableVertexAttribArray(0);
    g.vertexAttribPointer(0, 2, g.FLOAT, false, 0, 0);
    g.drawArrays(g.TRIANGLE_STRIP, 0, 4);
  };

  const bindOutput = (t: Target) => {
    g.bindFramebuffer(g.FRAMEBUFFER, t.fbo);
    g.viewport(0, 0, t.w, t.h);
  };

  const useSource = (prog: Program, name: string, unit: number, tex: WebGLTexture) => {
    g.activeTexture(g.TEXTURE0 + unit);
    g.bindTexture(g.TEXTURE_2D, tex);
    g.uniform1i(prog.loc(name), unit);
  };

  const filterPass = (
    src: WebGLTexture, srcW: number, srcH: number, dst: Target,
    axis: 0 | 1, origin: number, scale: number, region: number, start: number, cross: number,
  ) => {
    bindOutput(dst);
    g.useProgram(filter.p);
    useSource(filter, "uSrc", 0, src);
    g.uniform2f(filter.loc("uSrcSize"), srcW, srcH);
    g.uniform1f(filter.loc("uAxis"), axis);
    g.uniform1f(filter.loc("uOrigin"), origin);
    g.uniform1f(filter.loc("uScale"), scale);
    g.uniform1f(filter.loc("uRegion"), region);
    g.uniform1f(filter.loc("uStart"), start);
    g.uniform1f(filter.loc("uCross"), cross);
    g.uniform1f(filter.loc("uRadius"), Math.max(1, 1 / Math.max(scale, MIN_SCALE)));
    drawQuad();
  };

  const downPass = (prog: Program, src: Target, dst: Target, factor: 2 | 4) => {
    setFilter(src.tex, g.LINEAR);
    bindOutput(dst);
    g.useProgram(prog.p);
    useSource(prog, "uSrc", 0, src.tex);
    g.uniform2f(prog.loc("uSrcSize"), src.w, src.h);
    g.uniform1f(prog.loc("uFactor"), factor);
    drawQuad();
  };

  const blurPass = (prog: Program, src: Target, dst: Target, dx: number, dy: number, sigma: number) => {
    bindOutput(dst);
    g.useProgram(prog.p);
    useSource(prog, "uSrc", 0, src.tex);
    g.uniform2f(prog.loc("uSrcSize"), src.w, src.h);
    g.uniform2f(prog.loc("uDir"), dx, dy);
    g.uniform1f(prog.loc("uSigma"), sigma);
    drawQuad();
  };

  /** Resampled art (and its glow) for the current frame and region; recomputed only when they change. */
  let cacheKey = "";
  let glowReady = false;

  let disposed = false;
  return {
    backend,
    draw(frame, motion) {
      if (disposed || g.isContextLost()) return null;
      const cw = g.drawingBufferWidth;
      const ch = g.drawingBufferHeight;
      g.bindFramebuffer(g.FRAMEBUFFER, null);
      g.viewport(0, 0, cw, ch);
      g.clearColor(0, 0, 0, 0);
      g.clear(g.COLOR_BUFFER_BIT);

      const { originX, originY, scaleX, scaleY } = frame;
      const c = ORB_ART.content;
      const animated = !!motion && motion.tier.fps > 0;
      const progs = animated ? motionPrograms() : null;
      const live = !!progs;
      // device-px region covering the art's non-black content (plus the filter's reach, and in motion the
      // glow's margin), clipped to the canvas
      const R = ORB_ART.radius * scaleX;
      const m = live ? Math.ceil(GLOW_MARGIN * R) + 2 : 2;
      const x0 = Math.max(0, Math.floor(originX + c.x0 * scaleX) - m);
      const x1 = Math.min(cw, Math.ceil(originX + c.x1 * scaleX) + m);
      const y0 = Math.max(0, Math.floor(originY + c.y0 * scaleY) - m);
      const y1 = Math.min(ch, Math.ceil(originY + c.y1 * scaleY) + m);
      const w = x1 - x0;
      const h = y1 - y0;
      if (w <= 0 || h <= 0 || scaleX <= 0 || scaleY <= 0) return { region: null, exact: true };
      // art rows that pass 2 can reach; rows outside the content box are black and need not be stored
      const ry = Math.max(1, 1 / Math.max(scaleY, MIN_SCALE));
      const rowA = Math.max(c.y0, Math.floor((y0 + 0.5 - originY) / scaleY - 0.5 - ry));
      const rowB = Math.min(c.y1 - 1, Math.ceil((y1 - 0.5 - originY) / scaleY - 0.5 + ry));
      if (rowB < rowA || w > maxTex || h > maxTex) return { region: null, exact: true };

      const key = [cw, ch, originX, originY, scaleX, scaleY, x0, y0, w, h].join(",");
      const rows = target("rows", w, rowB - rowA + 1);
      const cols = target("cols", w, h);
      if (!rows || !cols) return null;
      if (key !== cacheKey) {
        // pass 1: T1 row r holds art row rowA + r, filtered along x onto the device columns x0..x1
        filterPass(art, ORB_ART.width, ORB_ART.height, rows, 0, originX, scaleX, x0, 0, rowA);
        // pass 2: filter T1 along y onto the device rows y0..y1 (T1 row 0 is art row rowA)
        setFilter(cols.tex, g.NEAREST);
        filterPass(rows.tex, rows.w, rows.h, cols, 1, originY, scaleY, y0, rowA, 0);
        cacheKey = key;
        glowReady = false;
      }

      const u = motion?.u ?? IDENTITY_UNIFORMS;
      const exact = !live || u.env === 0;
      if (exact) {
        setFilter(cols.tex, g.NEAREST);
        g.bindFramebuffer(g.FRAMEBUFFER, null);
        g.viewport(x0, ch - y1, w, h);
        g.useProgram(composite.p);
        useSource(composite, "uSrc", 0, cols.tex);
        g.uniform2f(composite.loc("uSrcSize"), w, h);
        g.uniform2f(composite.loc("uRegion"), x0, y0);
        g.uniform1f(composite.loc("uCanvasH"), ch);
        drawQuad();
        return { region: { x: x0, y: y0, w, h }, exact: true };
      }

      // glow: a 4× and an 8× reduced, blurred copy of T2 (only when T2 changed)
      const sw = Math.ceil(w / 4);
      const sh = Math.ceil(h / 4);
      const lw = Math.ceil(sw / 2);
      const lh = Math.ceil(sh / 2);
      const down4 = target("down4", sw, sh, true);
      const blurA = target("blurA", sw, sh, true);
      const glowS = target("glowS", sw, sh, true);
      const down8 = target("down8", lw, lh, true);
      const blurB = target("blurB", lw, lh, true);
      const glowL = target("glowL", lw, lh, true);
      if (!down4 || !blurA || !glowS || !down8 || !blurB || !glowL) return null;
      if (!glowReady) {
        downPass(progs.down, cols, down4, 4);
        blurPass(progs.blur, down4, blurA, 1, 0, 1.6);
        blurPass(progs.blur, blurA, glowS, 0, 1, 1.6);
        downPass(progs.down, glowS, down8, 2);
        blurPass(progs.blur, down8, blurB, 1, 0, 3.2);
        blurPass(progs.blur, blurB, glowL, 0, 1, 3.2);
        glowReady = true;
      }

      // the Orb's centre and radius in region px
      const cx = originX + ORB_ART.anchor.x * scaleX - x0;
      const cy = originY + ORB_ART.anchor.y * scaleY - y0;
      setFilter(cols.tex, g.LINEAR);
      g.bindFramebuffer(g.FRAMEBUFFER, null);
      g.viewport(x0, ch - y1, w, h);
      const mp = progs.motion;
      g.useProgram(mp.p);
      useSource(mp, "uSrc", 0, cols.tex);
      useSource(mp, "uGlowS", 1, glowS.tex);
      useSource(mp, "uGlowL", 2, glowL.tex);
      g.uniform2f(mp.loc("uSrcSize"), w, h);
      g.uniform2f(mp.loc("uRegion"), x0, y0);
      g.uniform1f(mp.loc("uCanvasH"), ch);
      g.uniform2f(mp.loc("uGlowSUV"), 1 / (4 * sw), 1 / (4 * sh));
      g.uniform2f(mp.loc("uGlowLUV"), 1 / (8 * lw), 1 / (8 * lh));
      g.uniform2f(mp.loc("uCenter"), cx, cy);
      g.uniform1f(mp.loc("uR"), R);
      g.uniform4f(mp.loc("uRot"), u.rot[0], u.rot[1], u.rot[2], u.rot[3]);
      g.uniform2f(mp.loc("uField"), u.field[0], u.field[1]);
      const ph = u.flowPhase / 4;
      const c0 = Math.floor(ph);
      const c1 = Math.floor(ph + 0.5);
      g.uniform1f(mp.loc("uF0"), ph - c0);
      g.uniform4f(mp.loc("uOffLow"), ...cycleOffset(c0, 0), ...cycleOffset(c1, 1));
      g.uniform4f(mp.loc("uOffHigh"), ...cycleOffset(c0, 2), ...cycleOffset(c1, 3));
      g.uniform1f(mp.loc("uSpin"), (u.corePhase * 0.11) % (2 * Math.PI));
      const tk = Math.floor(u.time * 2);
      g.uniform2f(mp.loc("uTwinkle"), tk % 4096, u.time * 2 - tk);
      g.uniform2f(mp.loc("uGain"), u.gain[0], u.gain[1]);
      g.uniform2f(mp.loc("uGlow"), u.glow[0], u.glow[1]);
      g.uniform1f(mp.loc("uShimmer"), u.shimmer);
      g.uniform1f(mp.loc("uTrail"), u.trail);
      g.uniform1f(mp.loc("uSharp"), motion!.tier.detail ? 1 : 0);
      g.uniform3f(mp.loc("uStream"), u.streams[0], u.streams[1], u.streams[2]);
      g.uniform1f(mp.loc("uStreamAmp"), u.streamAmp);
      for (let i = 0; i < 3; i++) {
        const p = u.pulses[i] ?? [0, 1, 0];
        g.uniform3f(mp.loc(`uPulse${i}`), p[0], p[1], p[2]);
      }
      drawQuad();

      const count = Math.min(MAX_SPARKS, motion!.tier.particles);
      if (count > 0 && u.sparks > 0) {
        const sp = progs.spark;
        g.viewport(0, 0, cw, ch);
        g.enable(g.BLEND);
        g.blendFunc(g.ONE, g.ONE);
        g.useProgram(sp.p);
        useSource(sp, "uGlowS", 0, glowS.tex);
        g.uniform2f(sp.loc("uGlowSUV"), 1 / (4 * sw), 1 / (4 * sh));
        g.uniform2f(sp.loc("uRegion"), x0, y0);
        g.uniform1f(sp.loc("uCanvasH"), ch);
        g.uniform1f(sp.loc("uSparks"), u.sparks);
        g.uniform2f(sp.loc("uCenter"), cx + x0, cy + y0);
        g.uniform2f(sp.loc("uCanvas"), cw, ch);
        g.uniform1f(sp.loc("uR"), R);
        // wrapped so single precision on the GPU stays exact; the sparks reshuffle once an hour
        g.uniform1f(sp.loc("uTime"), u.time % 3600);
        g.uniform1f(sp.loc("uFlow"), u.flowPhase % 3600);
        g.uniform1f(sp.loc("uPx"), Math.max(0.5, scaleX / 0.669));
        g.bindBuffer(g.ARRAY_BUFFER, sparks);
        g.enableVertexAttribArray(0);
        g.vertexAttribPointer(0, 4, g.FLOAT, false, 0, 0);
        g.drawArrays(g.POINTS, 0, count);
        g.disable(g.BLEND);
      }
      return { region: { x: x0, y: y0, w, h }, exact: false };
    },
    dispose() {
      disposed = true;
      for (const t of Object.values(targets)) {
        if (!t) continue;
        g.deleteFramebuffer(t.fbo);
        g.deleteTexture(t.tex);
      }
      g.deleteTexture(art);
      g.deleteBuffer(quad);
      g.deleteBuffer(sparks);
      g.deleteProgram(filter.p);
      g.deleteProgram(composite.p);
      if (motionProgs) for (const p of Object.values(motionProgs)) g.deleteProgram(p.p);
      g.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}
