/// <reference lib="webworker" />
/**
 * Hand tracking on its own thread, so drawing never slows it down. Frames arrive as ImageBitmaps from the
 * page, are read here and closed at once; only 21 points a hand go back. Nothing is stored or sent.
 */
import type { HandLandmarker } from "@mediapipe/tasks-vision";
import type { RawHand } from "../perception/observe";

export type ToWorker = { type: "init"; model: Uint8Array } | { type: "frame"; image: ImageBitmap; at: number };
export type FromWorker =
  | { type: "ready"; delegate: "GPU" | "CPU"; ms: number }
  | { type: "failed"; reason: string }
  | { type: "hands"; hands: RawHand[]; at: number; ms: number };

const FILES = {
  wasmLoaderPath: "/perception/mediapipe/vision_wasm_module_internal.js",
  wasmBinaryPath: "/perception/mediapipe/vision_wasm_module_internal.wasm",
};
const post = (m: FromWorker) => (self as unknown as DedicatedWorkerGlobalScope).postMessage(m);
/** `two` looks for a second hand in every picture while it has only one, which doubles the work. Without a
 * graphics card `one` follows a single hand, and `two` looks for another in every sixth picture. */
let two: HandLandmarker | null = null;
let one: HandLandmarker | null = null;
let single = false;
let count = 0;
let missing = 0;
let stamp = 0;

/** A graphics card, not a processor pretending to be one: that would be slower than the plain CPU path. */
function graphicsCard(): boolean {
  try {
    const gl = new OffscreenCanvas(1, 1).getContext("webgl2");
    const info = gl?.getExtension("WEBGL_debug_renderer_info");
    const name = gl && info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)) : "";
    return !!gl && !/swiftshader|llvmpipe|software|basic render/i.test(name);
  } catch {
    return false;
  }
}

async function init(model: Uint8Array): Promise<void> {
  const t0 = performance.now();
  const { HandLandmarker } = await import("@mediapipe/tasks-vision");
  const loader = (await import(/* @vite-ignore */ FILES.wasmLoaderPath)) as { default: unknown };
  const make = (delegate: "GPU" | "CPU", numHands: number) => {
    // the library takes the loader from here and removes it: a second tracker would not find it
    (self as unknown as { ModuleFactory: unknown }).ModuleFactory = loader.default;
    return HandLandmarker.createFromOptions(FILES, {
      baseOptions: { modelAssetBuffer: model.slice(), delegate },
      runningMode: "VIDEO",
      numHands,
      minHandDetectionConfidence: 0.5,
      minHandPresenceConfidence: 0.5,
      minTrackingConfidence: 0.5,
    });
  };
  let delegate: "GPU" | "CPU" = graphicsCard() ? "GPU" : "CPU";
  try {
    two = await make(delegate, 2);
  } catch (e) {
    if (delegate === "CPU") throw e;
    two = await make((delegate = "CPU"), 2);
  }
  if (delegate === "CPU") one = await make("CPU", 1);
  single = one !== null;
  post({ type: "ready", delegate, ms: performance.now() - t0 });
}

self.onmessage = (e: MessageEvent<ToWorker>) => {
  const m = e.data;
  if (m.type === "init") {
    init(m.model).catch((err: unknown) => post({ type: "failed", reason: err instanceof Error ? err.message : String(err) }));
    return;
  }
  const t0 = performance.now();
  let found: RawHand[] = [];
  try {
    stamp = Math.max(stamp + 1, m.at); // must rise with every frame
    const both = !single || ++count % 6 === 0;
    const r = (both ? two : one)?.detectForVideo(m.image, stamp);
    if (one && both) {
      missing = r?.landmarks.length === 2 ? 0 : missing + 1;
      single = missing > 4 || (single && missing > 0);
    }
    found = (r?.landmarks ?? []).map((lm, i) => ({
      landmarks: lm.map((p) => ({ x: p.x, y: p.y, z: p.z })),
      world: r!.worldLandmarks[i]?.map((p) => ({ x: p.x, y: p.y, z: p.z })) ?? null,
      label: r!.handedness[i]?.[0]?.categoryName ?? "unknown",
      score: r!.handedness[i]?.[0]?.score ?? 0,
    }));
  } catch (err) {
    post({ type: "failed", reason: err instanceof Error ? err.message : String(err) });
  } finally {
    m.image.close();
  }
  post({ type: "hands", hands: found, at: m.at, ms: performance.now() - t0 });
};
