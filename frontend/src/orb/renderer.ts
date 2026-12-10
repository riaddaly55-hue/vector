/**
 * Raw WebGL renderer of the official Orb art (no library; WebGL2, or WebGL1 with the same GLSL ES 1.00
 * shaders). It draws the art unmodified, translated and uniformly scaled, into a full-viewport canvas.
 *
 * Quality: the art is resampled to the exact device-pixel grid with a separable triangle (tent) filter whose
 * support widens with the minification, the standard antialiased "bilinear" downscale of image editors. It
 * was chosen by measurement: against the official home-screen reference it scored NCC 0.950 / SSIM 0.847,
 * ahead of area, bicubic and Lanczos-3 resampling, and it adds no ringing. Filtering happens in the art's
 * own sRGB encoding, as in the reference. Resampling runs only when the size or placement changes: pass 1
 * filters rows into texture T1, pass 2 filters columns into T2, and pass 3 copies T2 1:1 to the canvas.
 * Day 2's motion samples T2.
 *
 * Output is premultiplied with alpha = max(R, G, B): over the black page the result equals the art
 * exactly, and the art's black surround never covers anything drawn behind the canvas.
 */
import { ORB_ART } from "./art";
import type { DeviceFrame } from "./placement";

export type OrbBackend = "webgl2" | "webgl";

export interface OrbDrawResult {
  /** Device-px rectangle the art was drawn into (x, y from the canvas top-left), or null when off-screen. */
  region: { x: number; y: number; w: number; h: number } | null;
}

export interface OrbRenderer {
  readonly backend: OrbBackend;
  /** Redraw the whole canvas (its backing store must already be sized). Null if the context is lost. */
  draw(frame: DeviceFrame): OrbDrawResult | null;
  dispose(): void;
}

/** Most taps per filter pass: enough for scales down to 1/31 (an Orb ≈ 43 px wide). */
const MAX_TAPS = 64;
const MIN_SCALE = 2 / (MAX_TAPS - 2);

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

function program(gl: GL, fragment: string) {
  const p = gl.createProgram();
  if (!p) throw new Error("createProgram failed");
  gl.attachShader(p, compile(gl, gl.VERTEX_SHADER, VERTEX));
  gl.attachShader(p, compile(gl, gl.FRAGMENT_SHADER, fragment));
  gl.bindAttribLocation(p, 0, "aPos");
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

function texture(gl: GL): WebGLTexture {
  const t = gl.createTexture();
  if (!t) throw new Error("createTexture failed");
  gl.bindTexture(gl.TEXTURE_2D, t);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return t;
}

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

  let filter: ReturnType<typeof program>;
  let composite: ReturnType<typeof program>;
  let art: WebGLTexture;
  try {
    filter = program(g, FILTER);
    composite = program(g, COMPOSITE);
    art = texture(g);
    g.pixelStorei(g.UNPACK_FLIP_Y_WEBGL, false);
    g.pixelStorei(g.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    // The art's ICC profile is sRGB, so its raw values are already what the sRGB canvas expects.
    g.pixelStorei(g.UNPACK_COLORSPACE_CONVERSION_WEBGL, g.NONE);
    g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, image);
  } catch {
    return null;
  }
  const quad = g.createBuffer();
  g.bindBuffer(g.ARRAY_BUFFER, quad);
  g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), g.STATIC_DRAW);
  g.disable(g.BLEND);
  g.disable(g.DEPTH_TEST);

  const targets: Record<"rows" | "cols", Target | null> = { rows: null, cols: null };
  const target = (key: "rows" | "cols", w: number, h: number): Target | null => {
    const cur = targets[key];
    if (cur && cur.w === w && cur.h === h) return cur;
    if (cur) {
      g.deleteFramebuffer(cur.fbo);
      g.deleteTexture(cur.tex);
    }
    const tex = texture(g);
    g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, w, h, 0, g.RGBA, g.UNSIGNED_BYTE, null);
    const fbo = g.createFramebuffer();
    if (!fbo) return null;
    g.bindFramebuffer(g.FRAMEBUFFER, fbo);
    g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, tex, 0);
    if (g.checkFramebufferStatus(g.FRAMEBUFFER) !== g.FRAMEBUFFER_COMPLETE) return null;
    targets[key] = { tex, fbo, w, h };
    return targets[key];
  };

  const drawQuad = () => {
    g.bindBuffer(g.ARRAY_BUFFER, quad);
    g.enableVertexAttribArray(0);
    g.vertexAttribPointer(0, 2, g.FLOAT, false, 0, 0);
    g.drawArrays(g.TRIANGLE_STRIP, 0, 4);
  };

  const filterPass = (
    src: WebGLTexture, srcW: number, srcH: number, dst: Target,
    axis: 0 | 1, origin: number, scale: number, region: number, start: number, cross: number,
  ) => {
    g.bindFramebuffer(g.FRAMEBUFFER, dst.fbo);
    g.viewport(0, 0, dst.w, dst.h);
    g.useProgram(filter.p);
    g.activeTexture(g.TEXTURE0);
    g.bindTexture(g.TEXTURE_2D, src);
    g.uniform1i(filter.loc("uSrc"), 0);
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

  let disposed = false;
  return {
    backend,
    draw(frame) {
      if (disposed || g.isContextLost()) return null;
      const cw = g.drawingBufferWidth;
      const ch = g.drawingBufferHeight;
      g.bindFramebuffer(g.FRAMEBUFFER, null);
      g.viewport(0, 0, cw, ch);
      g.clearColor(0, 0, 0, 0);
      g.clear(g.COLOR_BUFFER_BIT);

      const { originX, originY, scaleX, scaleY } = frame;
      const c = ORB_ART.content;
      // device-px region covering the art's non-black content (plus the filter's reach), clipped to the canvas
      const x0 = Math.max(0, Math.floor(originX + c.x0 * scaleX) - 2);
      const x1 = Math.min(cw, Math.ceil(originX + c.x1 * scaleX) + 2);
      const y0 = Math.max(0, Math.floor(originY + c.y0 * scaleY) - 2);
      const y1 = Math.min(ch, Math.ceil(originY + c.y1 * scaleY) + 2);
      const w = x1 - x0;
      const h = y1 - y0;
      if (w <= 0 || h <= 0 || scaleX <= 0 || scaleY <= 0) return { region: null };
      // art rows that pass 2 can reach; rows outside the content box are black and need not be stored
      const ry = Math.max(1, 1 / Math.max(scaleY, MIN_SCALE));
      const rowA = Math.max(c.y0, Math.floor((y0 + 0.5 - originY) / scaleY - 0.5 - ry));
      const rowB = Math.min(c.y1 - 1, Math.ceil((y1 - 0.5 - originY) / scaleY - 0.5 + ry));
      if (rowB < rowA || w > maxTex || h > maxTex) return { region: null };

      const rows = target("rows", w, rowB - rowA + 1);
      const cols = target("cols", w, h);
      if (!rows || !cols) return null;
      // pass 1: T1 row r holds art row rowA + r, filtered along x onto the device columns x0..x1
      filterPass(art, ORB_ART.width, ORB_ART.height, rows, 0, originX, scaleX, x0, 0, rowA);
      // pass 2: filter T1 along y onto the device rows y0..y1 (T1 row 0 is art row rowA)
      filterPass(rows.tex, rows.w, rows.h, cols, 1, originY, scaleY, y0, rowA, 0);

      g.bindFramebuffer(g.FRAMEBUFFER, null);
      g.viewport(x0, ch - y1, w, h);
      g.useProgram(composite.p);
      g.activeTexture(g.TEXTURE0);
      g.bindTexture(g.TEXTURE_2D, cols.tex);
      g.uniform1i(composite.loc("uSrc"), 0);
      g.uniform2f(composite.loc("uSrcSize"), w, h);
      g.uniform2f(composite.loc("uRegion"), x0, y0);
      g.uniform1f(composite.loc("uCanvasH"), ch);
      drawQuad();
      return { region: { x: x0, y: y0, w, h } };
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
      g.deleteProgram(filter.p);
      g.deleteProgram(composite.p);
      g.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}
