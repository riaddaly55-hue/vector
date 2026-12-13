/**
 * The on-device detectors: MediaPipe Tasks Vision (Apache-2.0) running as WebAssembly in this page.
 * EfficientDet-Lite0 finds the 80 COCO object classes; the Hand Landmarker finds up to two hands with 21
 * landmarks each. Model files come from the gateway (pinned SHA-256, verified there); the WASM runtime is
 * served from this origin. No frame leaves the page.
 */
import type { HandLandmarker, ObjectDetector } from "@mediapipe/tasks-vision";
import { fetchModel } from "./api";
import type { RawDetection, RawHand } from "./observe";
import type { ModelRef } from "./types";

export const FILESET = {
  wasmLoaderPath: "/perception/mediapipe/vision_wasm_internal.js",
  wasmBinaryPath: "/perception/mediapipe/vision_wasm_internal.wasm",
};

export const OBJECT_MODEL = "efficientdet_lite0_fp16.tflite";
export const HAND_MODEL = "hand_landmarker_fp16.task";
const SHA: Record<string, string> = {
  [OBJECT_MODEL]: "4b59100025bea1235a84c1038879a6cccc9f6c49f5e41144e91e74d99e780993",
  "efficientdet_lite2_fp16.tflite": "5d4ebec1029bc9907aeadb9e7b4ac9cb1da6a19d01ad375210a9ae18ba173302",
  [HAND_MODEL]: "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1",
};

export interface EngineOptions {
  objectModel?: string;
  threshold?: number;
  maxObjects?: number;
}

export interface LoadReport { ms: number; objects: boolean; hands: boolean; errors: string[] }

export class PerceptionEngine {
  private constructor(
    private objects: ObjectDetector | null,
    private hands: HandLandmarker | null,
    readonly models: ModelRef[],
    readonly threshold: number,
    readonly load: LoadReport,
  ) {}

  private lastTs = 0;
  private ts(now: number): number {
    // detectForVideo needs strictly increasing timestamps
    this.lastTs = Math.max(now, this.lastTs + 1);
    return this.lastTs;
  }

  static async create(opts: EngineOptions = {}): Promise<PerceptionEngine> {
    const t0 = performance.now();
    const mp = await import("@mediapipe/tasks-vision");
    const objectModel = opts.objectModel ?? OBJECT_MODEL;
    const threshold = opts.threshold ?? 0.4;
    const errors: string[] = [];
    const [objBytes, handBytes] = await Promise.all([
      fetchModel(objectModel).catch((e: unknown) => (errors.push(`${objectModel}: ${String(e instanceof Error ? e.message : e)}`), null)),
      fetchModel(HAND_MODEL).catch((e: unknown) => (errors.push(`${HAND_MODEL}: ${String(e instanceof Error ? e.message : e)}`), null)),
    ]);
    let objects: ObjectDetector | null = null;
    let hands: HandLandmarker | null = null;
    if (objBytes) {
      objects = await mp.ObjectDetector.createFromOptions(FILESET, {
        baseOptions: { modelAssetBuffer: objBytes, delegate: "CPU" },
        runningMode: "VIDEO",
        scoreThreshold: threshold,
        maxResults: opts.maxObjects ?? 20,
      });
    }
    if (handBytes) {
      hands = await mp.HandLandmarker.createFromOptions(FILESET, {
        baseOptions: { modelAssetBuffer: handBytes, delegate: "CPU" },
        runningMode: "VIDEO",
        numHands: 2,
        minHandDetectionConfidence: 0.5,
        minHandPresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
      });
    }
    const models: ModelRef[] = [];
    if (objects) models.push({ task: "objects", name: objectModel.replace(/\.tflite$/, ""), version: "mediapipe-1", sha256: SHA[objectModel] ?? null, licence: "Apache-2.0", delegate: "cpu" });
    if (hands) models.push({ task: "hands", name: "hand_landmarker_fp16", version: "mediapipe-1", sha256: SHA[HAND_MODEL], licence: "Apache-2.0", delegate: "cpu" });
    return new PerceptionEngine(objects, hands, models, threshold, { ms: performance.now() - t0, objects: !!objects, hands: !!hands, errors });
  }

  get hasObjects(): boolean {
    return this.objects !== null;
  }
  get hasHands(): boolean {
    return this.hands !== null;
  }

  detectObjects(video: HTMLVideoElement, now: number): { detections: RawDetection[]; ms: number } {
    if (!this.objects) return { detections: [], ms: 0 };
    const t = performance.now();
    const r = this.objects.detectForVideo(video, this.ts(now));
    const detections: RawDetection[] = [];
    for (const d of r.detections) {
      const c = d.categories[0];
      const b = d.boundingBox;
      if (!c || !b) continue;
      detections.push({ label: c.categoryName || "unknown", score: c.score, x: b.originX, y: b.originY, w: b.width, h: b.height });
    }
    return { detections, ms: performance.now() - t };
  }

  detectHands(video: HTMLVideoElement, now: number): { hands: RawHand[]; ms: number } {
    if (!this.hands) return { hands: [], ms: 0 };
    const t = performance.now();
    const r = this.hands.detectForVideo(video, this.ts(now));
    const hands: RawHand[] = r.landmarks.map((lm, i) => ({
      landmarks: lm.map((p) => ({ x: p.x, y: p.y, z: p.z })),
      world: r.worldLandmarks[i]?.map((p) => ({ x: p.x, y: p.y, z: p.z })) ?? null,
      label: r.handedness[i]?.[0]?.categoryName ?? "unknown",
      score: r.handedness[i]?.[0]?.score ?? 0,
    }));
    return { hands, ms: performance.now() - t };
  }

  close(): void {
    this.objects?.close();
    this.hands?.close();
    this.objects = null;
    this.hands = null;
  }
}
