/**
 * Raw WebGL renderer of the official Orb art (no library; WebGL2, or WebGL1 with the same GLSL ES 1.00
 * shaders). It draws the art translated and uniformly scaled into a full-viewport canvas, and brings it to
 * life by moving the art's own structures the way the reference clip does (docs/design/vector-motion-system.md
 * §3; the motion itself is in src/orb/motion.ts and src/orb/fields.ts).
 *
 * Quality: the art is resampled to the exact device-pixel grid with a separable triangle (tent) filter whose
 * support widens with the minification, the standard antialiased "bilinear" downscale of image editors. It
 * was chosen by measurement: against the official home-screen reference it scored NCC 0.950 / SSIM 0.847,
 * ahead of area, bicubic and Lanczos-3 resampling, and it adds no ringing. Filtering happens in the art's
 * own sRGB encoding, as in the reference. Resampling runs only when the size or placement changes: pass 1
 * filters rows into texture T1, pass 2 filters columns into T2.
 *
 * Whenever the motion parameters are at rest (the dwell of every idle cycle, the static tier, reduced motion)
 * pass 3 copies T2 1:1 to the canvas: the official art, pixel for pixel. In motion, pass 3 is the motion
 * shader. For every output pixel it finds where in the art that pixel comes from, by inverting the forward
 * motion: first the burst (uniform growth and the spin of the shell band), then the idle warp, one continuous
 * displacement field that blends the inner body's field and the shell's field by the layer map's motion weight
 * (ORB_LAYER_MAP). It samples T2 there (Catmull-Rom, or along the burst's motion blur), scales that colour's
 * brightness, and adds a faint glow sampled at the same place. Nothing is drawn that the art does not hold:
 * no particle, stream or shape is generated, and the art's own particles only twinkle.
 *
 * Output is premultiplied with alpha = max(R, G, B): over the black page the result equals the art
 * exactly, and the art's black surround never covers anything drawn behind the canvas.
 */
import { ORB_ART, ORB_LAYER_MAP } from "./art";
import { INNER_FIELD, SHELL_GAIN, SHELL_NODES, SHELL_SLOPES } from "./fields";
import { BURST, IDENTITY_UNIFORMS, newtonSteps, type OrbUniforms, type TierSpec } from "./motion";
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
/**
 * Margin around the art's content box in motion, in Orb radii: the glow, and the burst's growth (8.8 % of the
 * content box's farthest corner, 1.48 R from the centre, is 0.13 R).
 */
const GLOW_MARGIN = 0.16;

/** The shell's field with its calibration gain (./fields.ts), for the FIELD pass. */
const SHELL_VT = new Float32Array(SHELL_NODES.map((v) => v * SHELL_GAIN));
const SHELL_SL = new Float32Array(SHELL_SLOPES.map((v) => v * SHELL_GAIN));
/**
 * Range of the shell's turn per unit of stroke, F = vt / r over 0.3-1.3 R, for its 16-bit code. F is linear in
 * the angle between nodes and monotonic in the radius, so its extremes lie at the nodes and the two radii.
 */
const TURN = (() => {
  let lo = 0;
  let hi = 0;
  for (let k = 0; k < 12; k++) {
    for (const r of [0.3, 1.3]) {
      const f = (SHELL_VT[k]! + SHELL_SL[k]! * (r - 0.85)) / r;
      lo = Math.min(lo, f);
      hi = Math.max(hi, f);
    }
  }
  return { min: lo, step: (hi - lo) / 255 };
})();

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

// The shell's motion field, baked once per placement at T2's resolution (its shape never changes; only the
// cycle's stroke scales it). R and G: the shell's turn per unit of stroke, F = vt / r, in 16 bits (V = 255 R
// + G, linear in R and G, so bilinear filtering stays exact); B: how much the art there belongs to the shell.
const FIELD = `
precision highp float;
uniform sampler2D uMap;
uniform float uHasMap;
uniform vec2 uMapA;          // map uv of the Orb's centre
uniform vec2 uMapB;          // map uv per R
uniform vec2 uCenter;        // Orb centre, region px (top-down; T2's rows are top-down)
uniform float uR;
uniform float uVt[12];       // shell field at the 12 nodes (every 30 deg from east), R/s
uniform float uSl[12];       // its radial slopes
uniform vec2 uTurn;          // F of code 0, and F per code unit
void main() {
  vec2 d = (floor(gl_FragCoord.xy) + 0.5 - uCenter) / uR;
  float r = length(d);
  // piecewise linear in the angle between the nodes, linear in the radius (a loop, because a fragment shader
  // may index a uniform array only with a loop index)
  float x = r > 1e-4 ? atan(d.y, d.x) * 1.9098593 : 0.0; // node units: 12 per turn
  if (x < 0.0) x += 12.0;
  float vt = 0.0;
  for (int k = 0; k < 12; k++) {
    float dx = x - float(k);
    dx -= 12.0 * floor(dx / 12.0 + 0.5);
    vt += max(0.0, 1.0 - abs(dx)) * (uVt[k] + uSl[k] * (r - 0.85));
  }
  // inside 0.3 R nothing belongs to the shell, so the turn there only needs to stay finite
  float v = clamp((vt / max(r, 0.3) - uTurn.x) / uTurn.y, 0.0, 255.0);
  float b = uHasMap > 0.5 ? texture2D(uMap, uMapA + d * uMapB).r : smoothstep(0.5, 0.58, r);
  gl_FragColor = vec4(floor(v) / 255.0, fract(v), b, 1.0);
}`;

// The motion shader. Positions are in Orb radii (R) from the Orb's centre, y down; angles clockwise on screen.
const MOTION = `
precision highp float;
uniform sampler2D uSrc;
uniform sampler2D uGlowS;
uniform sampler2D uGlowL;
uniform sampler2D uMap;      // the layer map: R shell weight, G particles, B particle identity
uniform vec2 uSrcSize;
uniform vec2 uRegion;
uniform float uCanvasH;
uniform vec2 uGlowSUV;       // region px -> small glow uv
uniform vec2 uGlowLUV;       // region px -> large glow uv
uniform vec2 uCenter;        // Orb centre, region px (top-down)
uniform float uR;            // r95, device px
uniform float uHasMap;
uniform vec2 uMapA;          // map uv of the Orb's centre
uniform vec2 uMapB;          // map uv per R
uniform vec2 uMapSize;       // map texels
uniform sampler2D uField;    // the shell's turn per unit of stroke and its weight (FIELD), at T2's resolution
uniform vec2 uTurn;          // decoding of the turn: F of code 0, F per code unit
uniform float uWarp;         // 1: the idle warp is not zero
uniform float uIters;        // reads of the field that invert it
uniform float uShell;        // how far the shell's stroke has gone (s of phase-A motion)
uniform vec4 uIn;            // inner field times its stroke: drift (x, y, R) and swirl (w0, w1, rad)
uniform float uInK;          // inner expansion times the stroke
uniform float uSpin;         // burst: angle of the outer rib band at the pattern's peak (rad, counter-clockwise)
uniform float uBlurLen;      // burst: the band's turn during the shutter at the pattern's peak (rad)
uniform float uTaps;         // taps of the motion blur
uniform float uGrowth;       // burst: uniform growth (0.088 = 8.8 %)
uniform float uPeak;         // burst pattern: angle of its peak (rad, y down)
uniform float uNewton;       // burst: Newton steps its inverse takes (2 to 6, by the spin; newtonSteps)
uniform vec2 uBand;          // burst band: radius where the spin starts and where it is full (R)
uniform vec2 uGain;          // core, shell brightness
uniform vec2 uGlow;          // inner, outer glow
uniform vec2 uTwinkle;       // particles' twinkle: amplitude, clock (s)
uniform vec3 uPulse0;
uniform vec3 uPulse1;
uniform vec3 uPulse2;
uniform float uSharp;        // 1: Catmull-Rom resampling (keeps the fine circuitry crisp), 0: one bilinear tap

float hash(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}
float pulse(float r, vec3 P) {
  if (P.z <= 0.0) return 0.0;
  float x = (r - P.x) / P.y;
  return P.z * exp(-x * x) * (1.0 - smoothstep(1.05, 1.3, r));
}
float lum(vec3 c) { return max(c.r, max(c.g, c.b)); }
vec2 rot(vec2 v, float a) {
  float c = cos(a);
  float s = sin(a);
  return vec2(c * v.x - s * v.y, s * v.x + c * v.y);
}
// The same for the warp's small angles (under 0.5 rad), by Taylor polynomials: off by less than 2e-5 R (0.01 px
// at the home screen's size), and much cheaper than sin and cos on a software GPU.
vec2 rotSmall(vec2 v, float a) {
  float a2 = a * a;
  float c = 1.0 + a2 * (-0.5 + a2 * (0.041666667 - a2 * 0.0013888889));
  float s = a * (1.0 + a2 * (-0.16666667 + a2 * 0.0083333333));
  return vec2(c * v.x - s * v.y, s * v.x + c * v.y);
}
// Catmull-Rom resampling of T2 at a texel-space position, in five bilinear taps: the two middle taps of each
// axis merge into one, and the four corner taps, whose weights stay under 0.4 % each, are left out (and the
// rest renormalised). A bilinear tap at a sub-pixel offset averages neighbouring texels and loses 10-17 % of
// the circuitry's fine detail; this keeps it within a few per cent. At a whole-texel position the weights are
// exactly 0, 1, 0, 0, so the texel comes back unchanged.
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
  float a = w12.x * w0.y;
  float l = w0.x * w12.y;
  float m = w12.x * w12.y;
  float rr = w3.x * w12.y;
  float d = w12.x * w3.y;
  vec4 c = texture2D(uSrc, vec2(t12.x, t0.y)) * a + texture2D(uSrc, vec2(t0.x, t12.y)) * l
    + texture2D(uSrc, t12) * m + texture2D(uSrc, vec2(t3.x, t12.y)) * rr + texture2D(uSrc, vec2(t12.x, t3.y)) * d;
  return clamp(c / (a + l + m + rr + d), 0.0, 1.0);
}
// The idle warp at s: x = its turn about the centre (rad, clockwise positive), y = its scale - 1, zw = its
// drift (R). The shell turns (by the baked field times the stroke); the inner body swirls, grows slightly and
// drifts; the shell weight b blends the two. Both are turns about the same centre, so blending their angles
// (and the inner body's scale and drift) gives one continuous map: no structure can tear from its neighbours.
vec4 warpAt(vec2 s) {
  vec3 f = texture2D(uField, (uCenter + s * uR) / uSrcSize).rgb;
  float turn = uShell * (uTurn.x + (f.r * 255.0 + f.g) * uTurn.y);
  return vec4(mix(uIn.z + uIn.w * length(s), turn, f.b), (1.0 - f.b) * uInK, (1.0 - f.b) * uIn.xy);
}

void main() {
  vec2 p = vec2(floor(gl_FragCoord.x), uCanvasH - 1.0 - floor(gl_FragCoord.y)) - uRegion;
  vec2 pc = p + 0.5;
  vec2 d = (pc - uCenter) / uR;
  float r = length(d);

  // 1. undo the burst: the growth, then the turn of the outer rib band, theta = theta' - spin w(r') pat(theta'),
  // pat = c^2 with c = (1 + cos(theta' - peak)) / 2 (two fixed-point steps, then up to six Newton steps, as
  // many as the spin needs: within 0.0002 degrees up to the spin's clamp, BURST.max, where the slope
  // 1 + spin w c sin(theta' - peak) stays above 0.11)
  float rq = r / (1.0 + uGrowth);
  vec2 q = d / (1.0 + uGrowth);
  if (rq > 1.2) {
    // beyond 1.2 R the art holds nothing above 2/255 and the shell's turn keeps every radius: one tap
    vec4 c = texture2D(uSrc, (pc + (q - d) * uR) / uSrcSize);
    gl_FragColor = vec4(c.rgb, lum(c.rgb));
    return;
  }
  float wb = 0.0;
  if (uSpin != 0.0 || uBlurLen != 0.0) {
    wb = smoothstep(uBand.x, uBand.y, rq);
    if (wb > 0.0) {
      float th = atan(d.y, d.x);
      float sw = uSpin * wb;
      float c = 0.5 + 0.5 * cos(th - uPeak);
      float tp = th + sw * c * c;
      c = 0.5 + 0.5 * cos(tp - uPeak);
      tp = th + sw * c * c;
      for (int i = 0; i < 6; i++) {
        if (float(i) >= uNewton) break;
        float e = tp - uPeak;
        c = 0.5 + 0.5 * cos(e);
        tp -= (tp - th - sw * c * c) / (1.0 + sw * c * sin(e));
      }
      c = 0.5 + 0.5 * cos(tp - uPeak);
      wb *= c * c;
      q = rq * vec2(cos(tp), sin(tp));
    }
  }

  // 2. undo the idle warp, q = (1 + k) Rot(A) s + t with A, k, t taken at s: solve for the turn a = A(s), with
  // s(a) = Rot(-a) (q - t) / (1 + k). A secant step on g(a) = A(s(a)) - a, its slope estimate clamped to
  // +-0.5 (the field's shear stays within that), converges to 0.15 px at the end of the stroke in four reads
  // (a plain fixed-point iteration on s is still 12 px off there, because of the shell's radial shear).
  vec2 s = q;
  if (uWarp > 0.5) {
    vec4 w = warpAt(q);
    float a0 = 0.0;
    float A0 = w.x;
    float a = A0;
    for (int i = 1; i < 4; i++) {
      if (float(i) >= uIters) break;
      w = warpAt(rotSmall((q - w.zw) / (1.0 + w.y), -a));
      float da = a - a0;
      float slope = abs(da) > 1e-7 ? clamp((w.x - A0) / da, -0.5, 0.5) : 0.0;
      a0 = a;
      A0 = w.x;
      a += (w.x - a) / (1.0 - slope);
    }
    s = rotSmall((q - w.zw) / (1.0 + w.y), -a);
  }
  float rs = length(s);
  vec2 src = pc + (s - d) * uR;   // T2 texel space; exactly pc when nothing moves

  // 3. the art there; during a burst, averaged along the band's turn over the shutter (the clip's smear). The
  // taps are read only where the smear has weight: the band moves, the rest of the Orb (wb = 0) does not.
  vec4 art = uSharp > 0.5 ? sharp(src) : texture2D(uSrc, src / uSrcSize);
  float blur = uBlurLen * wb;
  float smear = uTaps > 1.5 ? smoothstep(0.25, 1.0, abs(blur) * rs * uR) : 0.0;
  if (smear > 0.0) {
    vec4 acc = vec4(0.0);
    for (int i = 0; i < 5; i++) {
      if (float(i) >= uTaps) break;
      vec2 t = rot(s, blur * (float(i) / (uTaps - 1.0) - 0.5));
      acc += texture2D(uSrc, (pc + (t - d) * uR) / uSrcSize);
    }
    art = mix(art, acc / uTaps, smear);
  }

  // 4. light, on the art's own colours. The light belongs to the structure, so it is placed by the source
  // radius. Pulses and the particles' twinkle live on lit circuitry only: the art's faint fringe (outside the
  // rim, below the Orb included) and the dark gaps between circuits keep their own light (identity rule I-3).
  float L = lum(art.rgb);
  float lit = smoothstep(0.03, 0.15, L);
  float g = mix(uGain.x, uGain.y, smoothstep(0.25, 0.7, rs));
  float ps = pulse(rs, uPulse0) + pulse(rs, uPulse1) + pulse(rs, uPulse2);
  g += ps * lit;
  if (uTwinkle.x > 0.0 && uHasMap > 0.5 && lit > 0.0) {
    vec2 muv = uMapA + s * uMapB;
    float part = texture2D(uMap, muv).g;
    if (part > 0.0) {
      float id = floor(texture2D(uMap, (floor(muv * uMapSize) + 0.5) / uMapSize).b * 31.875 + 0.5);
      float tw = 0.5 + 0.5 * sin(6.2831853 * ((0.35 + 0.55 * hash(vec2(id, 3.1))) * uTwinkle.y + hash(vec2(id, 7.7))));
      tw *= tw;
      g += uTwinkle.x * part * tw * tw * lit;
    }
  }
  g = max(g, 0.0);

  // brighter or dimmer, never another hue: the pixel's own colour is scaled. Above 1 the gain rolls off
  // towards full brightness, so near-white circuitry keeps its gradations instead of clipping flat.
  float Lg = g <= 1.0 ? L * g : L * g / (1.0 + (g - 1.0) * L);
  vec3 col = L > 0.0 ? art.rgb * (Lg / L) : vec3(0.0);

  // bloom stays faint and moves with the structure: a rest level that breathes with the cycle, the pulse
  // fronts and the impulses (uGlow.x rises with them on the CPU). It never washes over the whole Orb, so the
  // gaps between circuits stay dark; the wide halo stays at the rim, outside the circuitry.
  col += texture2D(uGlowS, src * uGlowSUV).rgb * (uGlow.x + 0.15 * ps);
  if (uGlow.y > 0.0) col += texture2D(uGlowL, src * uGlowLUV).rgb * uGlow.y * smoothstep(0.72, 1.0, rs);
  col = min(col, vec3(1.0));
  gl_FragColor = vec4(col, lum(col));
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

type TargetKey = "rows" | "cols" | "down4" | "blurA" | "glowS" | "down8" | "blurB" | "glowL" | "field";

/**
 * Creates a renderer for `image` (the decoded official art) or returns null when WebGL cannot be used. `map` is
 * the decoded layer map (ORB_LAYER_MAP); without it the motion blends the two fields by radius alone and the
 * particles do not twinkle.
 */
export function createOrbRenderer(canvas: HTMLCanvasElement, image: TexImageSource, map: TexImageSource | null = null): OrbRenderer | null {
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
  // the layer map: values, not colours (lossless, no profile), read with bilinear filtering
  let layerMap: WebGLTexture | null = null;
  if (map) {
    try {
      layerMap = texture(g, g.LINEAR);
      g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, map);
    } catch {
      if (layerMap) g.deleteTexture(layerMap);
      layerMap = null;
    }
  }
  // The motion programs compile on first use: a GPU that cannot build them keeps the exact still art.
  let motionProgs: { down: Program; blur: Program; field: Program; motion: Program } | null | undefined;
  const motionPrograms = () => {
    if (motionProgs !== undefined) return motionProgs;
    try {
      motionProgs = {
        down: program(g, DOWN),
        blur: program(g, BLUR),
        field: program(g, FIELD),
        motion: program(g, MOTION),
      };
    } catch {
      motionProgs = null;
    }
    return motionProgs;
  };

  const quad = g.createBuffer();
  g.bindBuffer(g.ARRAY_BUFFER, quad);
  g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), g.STATIC_DRAW);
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

  /** Resampled art (its glow, the shell's field) for the current frame and region; recomputed only when they change. */
  let cacheKey = "";
  let glowReady = false;
  let fieldReady = false;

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
        fieldReady = false;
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
      const field = target("field", w, h, true);
      if (!down4 || !blurA || !glowS || !down8 || !blurB || !glowL || !field) return null;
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
      // the layer map covers the whole art: map uv = art px / art size
      const mapA = [ORB_ART.anchor.x / ORB_ART.width, ORB_ART.anchor.y / ORB_ART.height] as const;
      const mapB = [ORB_ART.radius / ORB_ART.width, ORB_ART.radius / ORB_ART.height] as const;
      if (!fieldReady) {
        // the shell's field at T2's resolution (only when T2 changed)
        bindOutput(field);
        const fp = progs.field;
        g.useProgram(fp.p);
        if (layerMap) useSource(fp, "uMap", 0, layerMap);
        g.uniform1f(fp.loc("uHasMap"), layerMap ? 1 : 0);
        g.uniform2f(fp.loc("uMapA"), mapA[0], mapA[1]);
        g.uniform2f(fp.loc("uMapB"), mapB[0], mapB[1]);
        g.uniform2f(fp.loc("uCenter"), cx, cy);
        g.uniform1f(fp.loc("uR"), R);
        g.uniform1fv(fp.loc("uVt"), SHELL_VT);
        g.uniform1fv(fp.loc("uSl"), SHELL_SL);
        g.uniform2f(fp.loc("uTurn"), TURN.min, TURN.step);
        drawQuad();
        fieldReady = true;
      }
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
      const tier = motion!.tier;
      // the idle warp: the fitted fields times how far the cycle's strokes have gone
      useSource(mp, "uField", 4, field.tex);
      g.uniform2f(mp.loc("uTurn"), TURN.min, TURN.step);
      g.uniform1f(mp.loc("uShell"), u.shell);
      const si = u.inner;
      g.uniform4f(mp.loc("uIn"), si * INNER_FIELD.u0, si * INNER_FIELD.v0, si * INNER_FIELD.w0, si * INNER_FIELD.w1);
      g.uniform1f(mp.loc("uInK"), si * INNER_FIELD.k);
      g.uniform1f(mp.loc("uWarp"), u.shell !== 0 || u.inner !== 0 ? 1 : 0);
      g.uniform1f(mp.loc("uIters"), tier.iterations);
      // the burst
      g.uniform1f(mp.loc("uSpin"), u.spin);
      g.uniform1f(mp.loc("uBlurLen"), tier.blur > 1 ? u.spinRate * BURST.shutter : 0);
      g.uniform1f(mp.loc("uTaps"), Math.min(5, tier.blur));
      g.uniform1f(mp.loc("uGrowth"), u.growth);
      g.uniform1f(mp.loc("uPeak"), BURST.peak);
      g.uniform1f(mp.loc("uNewton"), newtonSteps(u.spin));
      g.uniform2f(mp.loc("uBand"), BURST.band[0], BURST.band[1]);
      // the layer map, for the particles' twinkle
      g.uniform1f(mp.loc("uHasMap"), layerMap ? 1 : 0);
      if (layerMap) useSource(mp, "uMap", 3, layerMap);
      g.uniform2f(mp.loc("uMapA"), mapA[0], mapA[1]);
      g.uniform2f(mp.loc("uMapB"), mapB[0], mapB[1]);
      g.uniform2f(mp.loc("uMapSize"), ORB_LAYER_MAP.width, ORB_LAYER_MAP.height);
      // light
      g.uniform2f(mp.loc("uGain"), u.gain[0], u.gain[1]);
      g.uniform2f(mp.loc("uGlow"), u.glow[0], u.glow[1]);
      g.uniform2f(mp.loc("uTwinkle"), u.twinkle, u.twinkleTime);
      g.uniform1f(mp.loc("uSharp"), tier.sharp ? 1 : 0);
      for (let i = 0; i < 3; i++) {
        const p = u.pulses[i] ?? [0, 1, 0];
        g.uniform3f(mp.loc(`uPulse${i}`), p[0], p[1], p[2]);
      }
      drawQuad();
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
      if (layerMap) g.deleteTexture(layerMap);
      g.deleteProgram(filter.p);
      g.deleteProgram(composite.p);
      if (motionProgs) for (const p of Object.values(motionProgs)) g.deleteProgram(p.p);
      g.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}
