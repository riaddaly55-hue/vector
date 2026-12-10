/**
 * Reference-device probe for gates P-1 and P-2 (`docs/capability-quality-gates.md`; how to run it:
 * `scripts/device/README.md`).
 *
 * It is loaded only with `?bench=p1` or `?bench=p2`, and only after the home screen's first Orb frame is on
 * screen, so it cannot delay or change what P-1 measures. It reads the browser's own timing, draws nothing
 * on the home screen except its result panel (and, during a P-2 run, the same Orb on a canvas above the
 * real one), and never sends anything anywhere: the owner downloads or copies the JSON.
 *
 * It measures; it does not judge. `scripts/device/summarise.py` applies the gate thresholds, and only to
 * results from ChromeOS.
 */
import { stageFit } from "../components/shell/stage";
import { ORB_ART } from "../orb/art";
import { FIRST_FRAME, FIRST_FRAME_PRESENTED } from "../orb/firstFrame";
import { deviceFrame, HOME_PLACEMENT } from "../orb/placement";
import { createOrbRenderer } from "../orb/renderer";
import { byteTotals, frameStats, summarise, type ResourceLike } from "./stats";

export type ProbeGate = "p1" | "p2";

interface HeapInfo {
  usedJSHeapSize: number;
  totalJSHeapSize: number;
  jsHeapSizeLimit: number;
}

interface UADataLike {
  platform?: string;
  mobile?: boolean;
  brands?: { brand: string; version: string }[];
  getHighEntropyValues?: (hints: string[]) => Promise<Record<string, unknown>>;
}

interface TimerQueryExt {
  TIME_ELAPSED_EXT: number;
  GPU_DISJOINT_EXT: number;
}

const MB = 1024 * 1024;

function heap(): { used_mb: number; total_mb: number; limit_mb: number } | null {
  const m = (performance as Performance & { memory?: HeapInfo }).memory;
  if (!m) return null;
  const r = (v: number) => Math.round((v / MB) * 10) / 10;
  return { used_mb: r(m.usedJSHeapSize), total_mb: r(m.totalJSHeapSize), limit_mb: r(m.jsHeapSizeLimit) };
}

async function device() {
  const nav = navigator as Navigator & { userAgentData?: UADataLike; deviceMemory?: number };
  const ua = nav.userAgentData;
  let high: Record<string, unknown> | null = null;
  try {
    high = ua?.getHighEntropyValues
      ? await ua.getHighEntropyValues(["platformVersion", "architecture", "bitness", "model", "uaFullVersion"])
      : null;
  } catch {
    high = null;
  }
  return {
    user_agent: navigator.userAgent,
    platform: ua?.platform ?? null,
    brands: ua?.brands ?? null,
    high_entropy: high,
    hardware_concurrency: navigator.hardwareConcurrency ?? null,
    device_memory_gb: nav.deviceMemory ?? null,
    screen: { width: screen.width, height: screen.height, avail_width: screen.availWidth, avail_height: screen.availHeight },
    viewport: { width: window.innerWidth, height: window.innerHeight },
    device_pixel_ratio: window.devicePixelRatio,
    reduced_motion: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? null,
  };
}

function webgl(kind: "webgl2" | "webgl") {
  const canvas = document.createElement("canvas");
  const gl = canvas.getContext(kind) as WebGLRenderingContext | WebGL2RenderingContext | null;
  if (!gl) return { available: false };
  const info = gl.getExtension("WEBGL_debug_renderer_info");
  const hp = gl.getShaderPrecisionFormat(gl.FRAGMENT_SHADER, gl.HIGH_FLOAT);
  const out = {
    available: true,
    vendor: info ? String(gl.getParameter(info.UNMASKED_VENDOR_WEBGL)) : String(gl.getParameter(gl.VENDOR)),
    renderer: info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)) : String(gl.getParameter(gl.RENDERER)),
    version: String(gl.getParameter(gl.VERSION)),
    max_texture_size: gl.getParameter(gl.MAX_TEXTURE_SIZE) as number,
    fragment_highp_bits: hp?.precision ?? 0,
    timer_query: !!gl.getExtension(kind === "webgl2" ? "EXT_disjoint_timer_query_webgl2" : "EXT_disjoint_timer_query"),
  };
  gl.getExtension("WEBGL_lose_context")?.loseContext();
  return out;
}

async function webgpu() {
  const gpu = (navigator as Navigator & { gpu?: { requestAdapter: () => Promise<unknown> } }).gpu;
  if (!gpu) return { available: false, reason: "navigator.gpu is absent" };
  try {
    const adapter = (await Promise.race([
      gpu.requestAdapter(),
      new Promise((resolve) => setTimeout(() => resolve("timeout"), 5000)),
    ])) as { info?: Record<string, unknown> } | null | "timeout";
    if (adapter === "timeout") return { available: false, reason: "requestAdapter() timed out after 5 s" };
    if (!adapter) return { available: false, reason: "requestAdapter() returned null" };
    const i = adapter.info ?? {};
    return {
      available: true,
      info: { vendor: i.vendor ?? null, architecture: i.architecture ?? null, device: i.device ?? null, description: i.description ?? null },
    };
  } catch (e) {
    return { available: false, reason: String(e) };
  }
}

function markTime(name: string) {
  const m = performance.getEntriesByName(name, "mark")[0] as PerformanceMark | undefined;
  return m ? { ms: Math.round(m.startTime * 10) / 10, renderer: (m.detail as { renderer?: string } | null)?.renderer ?? null } : null;
}

/** P-1: the home screen's cold start, from the browser's own timing (ms since navigation start). */
function startup(loadStartedAt: number) {
  const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
  const paint = Object.fromEntries(performance.getEntriesByType("paint").map((p) => [p.name, Math.round(p.startTime * 10) / 10]));
  const resources = performance.getEntriesByType("resource") as PerformanceResourceTiming[];
  const bytes = byteTotals(resources as unknown as ResourceLike[], loadStartedAt);
  const js = resources.filter((r) => r.startTime < loadStartedAt && /\.m?js(\?|$)/.test(new URL(r.name).pathname));
  const fromCache = js.length > 0 && js.every((r) => r.transferSize === 0 && r.decodedBodySize > 0);
  return {
    navigation: nav
      ? {
          type: nav.type,
          transfer_bytes: nav.transferSize,
          response_end_ms: Math.round(nav.responseEnd),
          dom_content_loaded_ms: Math.round(nav.domContentLoadedEventEnd),
          load_event_ms: Math.round(nav.loadEventEnd),
        }
      : null,
    paint_ms: paint,
    orb_first_frame: markTime(FIRST_FRAME),
    orb_first_frame_presented: markTime(FIRST_FRAME_PRESENTED),
    // Every byte the home screen loaded before the probe itself, by kind; `decoded` is what is parsed.
    bytes,
    scripts: js.map((r) => ({ path: new URL(r.name).pathname, transfer: r.transferSize, decoded: r.decodedBodySize })),
    js_from_http_cache: fromCache,
    heap: heap(),
  };
}

async function loadArt(): Promise<HTMLImageElement> {
  const img = new Image();
  img.src = ORB_ART.url;
  await img.decode();
  return img;
}

/**
 * P-2 workload "static-redraw": every animation frame re-runs the whole Orb pipeline (two filter passes and
 * the composite) at the display's native resolution, on a canvas above the real Orb. Day 1's Orb is still
 * (motion phase 0), so this is the per-frame cost of the renderer itself; Day 2 adds the motion tiers.
 */
async function frameRun(seconds: number) {
  const canvas = document.createElement("canvas");
  canvas.style.cssText = "position:fixed;inset:0;width:100vw;height:100vh;z-index:2147483000;pointer-events:none";
  document.body.appendChild(canvas);
  try {
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(canvas.clientWidth * dpr);
    canvas.height = Math.round(canvas.clientHeight * dpr);
    const r = createOrbRenderer(canvas, await loadArt());
    if (!r) return { workload: "static-redraw", error: "WebGL is unavailable: the Orb uses its <img> fallback, which has no per-frame cost" };
    const frame = deviceFrame(HOME_PLACEMENT, stageFit(window.innerWidth, window.innerHeight), canvas.width / canvas.clientWidth, canvas.height / canvas.clientHeight);
    const gl2 = r.backend === "webgl2" ? (canvas.getContext("webgl2") as WebGL2RenderingContext | null) : null;
    const ext = gl2 ? (gl2.getExtension("EXT_disjoint_timer_query_webgl2") as TimerQueryExt | null) : null;
    const pending: WebGLQuery[] = [];
    const gpu: number[] = [];
    let disjoint = 0;
    const poll = () => {
      if (!gl2 || !ext) return;
      while (pending.length > 0) {
        const q = pending[0] as WebGLQuery;
        if (!gl2.getQueryParameter(q, gl2.QUERY_RESULT_AVAILABLE)) break;
        if (gl2.getParameter(ext.GPU_DISJOINT_EXT)) disjoint += 1;
        else gpu.push((gl2.getQueryParameter(q, gl2.QUERY_RESULT) as number) / 1e6);
        gl2.deleteQuery(q);
        pending.shift();
      }
    };
    const intervals: number[] = [];
    const cpu: number[] = [];
    const heapBefore = heap();
    await new Promise<void>((resolve) => {
      let last = -1;
      let end = -1;
      const tick = (t: number) => {
        if (end < 0) end = t + seconds * 1000;
        if (last >= 0) intervals.push(t - last);
        last = t;
        const q = gl2 && ext ? gl2.createQuery() : null;
        if (gl2 && ext && q) gl2.beginQuery(ext.TIME_ELAPSED_EXT, q);
        const a = performance.now();
        r.draw(frame);
        cpu.push(performance.now() - a);
        if (gl2 && ext && q) {
          gl2.endQuery(ext.TIME_ELAPSED_EXT);
          pending.push(q);
        }
        poll();
        if (t < end) requestAnimationFrame(tick);
        else resolve();
      };
      requestAnimationFrame(tick);
    });
    poll();
    r.dispose();
    return {
      workload: "static-redraw",
      backend: r.backend,
      backing_store: { width: canvas.width, height: canvas.height },
      frames: frameStats(intervals),
      draw_cpu_ms: summarise(cpu),
      gpu_ms: ext ? summarise(gpu) : null,
      gpu_timer: ext ? { samples: gpu.length, disjoint } : "EXT_disjoint_timer_query_webgl2 unavailable",
      heap_before: heapBefore,
      heap_after: heap(),
    };
  } finally {
    canvas.remove();
  }
}

function panel() {
  const root = document.createElement("section");
  root.id = "vx-device-probe";
  root.dataset.state = "measuring";
  root.setAttribute("aria-label", "Device probe");
  root.style.cssText =
    "position:fixed;left:12px;bottom:12px;z-index:2147483600;max-width:min(560px,calc(100vw - 24px));max-height:45vh;" +
    "overflow:auto;padding:10px 12px;background:rgba(12,12,12,.92);color:#ddd;border:1px solid #444;" +
    "font:12px/1.45 ui-monospace,Menlo,Consolas,monospace;direction:ltr;text-align:left";
  const title = document.createElement("div");
  title.textContent = "V.E.C.T.O.R. device probe";
  title.style.cssText = "font-weight:600;color:#fff;margin-bottom:4px";
  const status = document.createElement("div");
  const buttons = document.createElement("div");
  buttons.style.cssText = "display:flex;gap:6px;margin:6px 0";
  const pre = document.createElement("pre");
  pre.dataset.probeJson = "";
  pre.style.cssText = "margin:0;white-space:pre-wrap;word-break:break-all";
  root.append(title, status, buttons, pre);
  document.body.appendChild(root);
  const button = (label: string, onClick: () => void) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.style.cssText = "font:inherit;padding:3px 8px;background:#222;color:#eee;border:1px solid #666;cursor:pointer";
    b.addEventListener("click", onClick);
    buttons.appendChild(b);
    return b;
  };
  return { root, status, buttons, pre, button };
}

function offer(ui: ReturnType<typeof panel>, result: object, gate: ProbeGate) {
  const text = JSON.stringify(result, null, 2);
  ui.pre.textContent = text;
  ui.root.dataset.state = "done";
  const name = `vector-device-${gate}-${new Date().toISOString().replace(/[:.]/g, "-")}.json`;
  ui.button("Download JSON", () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
  ui.button("Copy JSON", () => {
    void navigator.clipboard?.writeText(text).then(
      () => (ui.status.textContent = "Copied."),
      () => (ui.status.textContent = "Copy failed: use Download JSON."),
    );
  });
}

/**
 * Entry point, called from main.tsx after the first Orb frame (or after its timeout).
 * `loadStartedAt` is when the probe's own chunk began loading: resources from then on are not counted.
 */
export async function startProbe(gate: ProbeGate, loadStartedAt: number, timedOut: boolean): Promise<void> {
  const ui = panel();
  ui.status.textContent = "Measuring…";
  // Let late home-screen resources (fonts, the art) finish and be recorded.
  await new Promise((r) => setTimeout(r, 1000));
  const params = new URLSearchParams(window.location.search);
  const base = {
    schema: "vector-device-probe/1",
    gate: gate === "p1" ? "P-1" : "P-2",
    measured_at: new Date().toISOString(),
    build: Array.from(document.querySelectorAll<HTMLScriptElement>("script[type=module][src]")).map((s) => new URL(s.src).pathname),
    first_frame_timed_out: timedOut,
    orb_renderer_on_page: document.querySelector<HTMLElement>(".vx-orb-layer")?.dataset.orbRenderer ?? null,
    device: await device(),
    graphics: { webgl2: webgl("webgl2"), webgl1: webgl("webgl"), webgpu: await webgpu() },
    startup: startup(loadStartedAt),
  };
  if (gate === "p1") {
    ui.status.textContent = "P-1 done. Save the JSON (scripts/device/README.md).";
    offer(ui, base, gate);
    return;
  }
  const seconds = Math.min(600, Math.max(3, Number(params.get("seconds") ?? "60") || 60));
  ui.status.textContent = `P-2: press Start. The page goes full screen and redraws the Orb for ${seconds} s; do not touch anything.`;
  ui.root.dataset.state = "ready";
  const start = ui.button(`Start (${seconds} s)`, () => {
    start.disabled = true;
    void (async () => {
      let fullscreen = false;
      try {
        await document.documentElement.requestFullscreen();
        fullscreen = true;
        await new Promise((r) => setTimeout(r, 1500)); // let the resize settle
      } catch {
        fullscreen = false;
      }
      ui.root.style.visibility = "hidden";
      ui.root.dataset.state = "running";
      const run = await frameRun(seconds);
      const viewport = { width: window.innerWidth, height: window.innerHeight, device_pixel_ratio: window.devicePixelRatio };
      if (document.fullscreenElement) await document.exitFullscreen().catch(() => undefined);
      ui.root.style.visibility = "visible";
      start.remove();
      ui.status.textContent = "P-2 done. Save the JSON (scripts/device/README.md).";
      offer(ui, { ...base, p2: { seconds, fullscreen, viewport_during_run: viewport, ...run } }, gate);
    })();
  });
}
