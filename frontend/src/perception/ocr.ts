/**
 * OCR in English and Arabic with tesseract.js (Apache-2.0) in a same-origin Web Worker. The worker, the
 * WASM core and the language data (tessdata 4.0.0 "best_int") are served from this origin; nothing is
 * fetched elsewhere and the image never leaves the page. Recognised text is returned as written (original
 * text preserved), with tesseract's confidence per line.
 */
import type { TextBlock } from "./types";

const PATHS = {
  workerPath: "/perception/tesseract/worker.min.js",
  corePath: "/perception/tesseract/tesseract-core-simd-lstm.wasm.js",
  langPath: "/perception/tessdata",
};

type TWorker = Awaited<ReturnType<typeof import("tesseract.js")["createWorker"]>>;

let worker: Promise<TWorker> | null = null;

async function getWorker(): Promise<TWorker> {
  if (!worker) {
    worker = (async () => {
      const T = await import("tesseract.js");
      return T.createWorker(["eng", "ara"], T.OEM.LSTM_ONLY, {
        ...PATHS,
        workerBlobURL: false,
        gzip: true,
        cacheMethod: "none",
        logger: () => undefined,
      });
    })();
    worker.catch(() => {
      worker = null;
    });
  }
  return worker;
}

const ARABIC = /[؀-ۿ]/;
const LATIN = /[A-Za-z]/;

export function languageOf(text: string): TextBlock["language"] {
  const ar = ARABIC.test(text), en = LATIN.test(text);
  return ar && en ? "mixed" : ar ? "ar" : en ? "en" : "unknown";
}

export interface OcrResult { blocks: TextBlock[]; ms: number; text: string }

/** Recognise text in a canvas (a still copy of the current frame, or a crop of it). */
export async function recognise(canvas: HTMLCanvasElement, minConfidence = 0.35): Promise<OcrResult> {
  const t0 = performance.now();
  const w = await getWorker();
  const { data } = await w.recognize(canvas, {}, { blocks: true, text: true });
  const W = canvas.width, H = canvas.height;
  const blocks: TextBlock[] = [];
  for (const b of data.blocks ?? []) {
    for (const p of b.paragraphs ?? []) {
      for (const line of p.lines ?? []) {
        const text = line.text.replace(/\s+/g, " ").trim();
        const conf = line.confidence / 100;
        if (!text || conf < minConfidence || !/[\p{L}\p{N}]/u.test(text)) continue;
        const bb = line.bbox;
        const box = W && H ? { x: bb.x0 / W, y: bb.y0 / H, w: Math.max(1e-3, (bb.x1 - bb.x0) / W), h: Math.max(1e-3, (bb.y1 - bb.y0) / H) } : null;
        blocks.push({ text: text.slice(0, 2000), language: languageOf(text), confidence: Math.round(conf * 1000) / 1000, box });
      }
    }
  }
  return { blocks: blocks.slice(0, 60), ms: performance.now() - t0, text: data.text ?? "" };
}

export async function closeOcr(): Promise<void> {
  const w = worker;
  worker = null;
  if (w) await (await w).terminate().catch(() => undefined);
}
