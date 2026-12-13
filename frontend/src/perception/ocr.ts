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
      const w = await T.createWorker(["eng", "ara"], T.OEM.LSTM_ONLY, {
        ...PATHS,
        workerBlobURL: false,
        gzip: true,
        cacheMethod: "none",
        logger: () => undefined,
      });
      return w; // automatic page segmentation: on whole camera frames it beat sparse-text mode (see recognise)
    })();
    worker.catch(() => {
      worker = null;
    });
  }
  return worker;
}

const ARABIC = /[؀-ۿ]/;
const BIDI_MARKS = /[\u200e\u200f\u202a-\u202e\u2066-\u2069]/g;
const LATIN = /[A-Za-z]/;

export function languageOf(text: string): TextBlock["language"] {
  const ar = ARABIC.test(text), en = LATIN.test(text);
  return ar && en ? "mixed" : ar ? "ar" : en ? "en" : "unknown";
}

export interface OcrResult { blocks: TextBlock[]; ms: number; text: string }

/**
 * Recognise text in a canvas (a still copy of the current frame, or a crop of it).
 *
 * Camera frames are small for OCR: a sign held up in a 640×480 frame has letters ~10 px high. Measured on
 * such frames, 2× upscaling read both the English and the Arabic line exactly where the frame at its own
 * size gave fragments; on tight, blurred crops of single Arabic lines the opposite held. So a source under
 * 1280 px wide is read at both scales and the pass with more confident text is kept (the sum over kept
 * lines of confidence × letters). Boxes are normalised, so the scale cancels out.
 */
export async function recognise(source: HTMLCanvasElement, minConfidence = 0.35): Promise<OcrResult> {
  const t0 = performance.now();
  const w = await getWorker();
  let best = await pass(w, source, minConfidence);
  if (source.width < 1280) {
    const big = upscale(source, 2);
    const other = await pass(w, big, minConfidence);
    big.width = big.height = 0;
    if (other.weight > best.weight) best = other;
  }
  return { blocks: best.blocks.slice(0, 60), ms: performance.now() - t0, text: best.text };
}

async function pass(w: TWorker, canvas: HTMLCanvasElement, minConfidence: number): Promise<{ blocks: TextBlock[]; text: string; weight: number }> {
  const W = canvas.width, H = canvas.height;
  const { data } = await w.recognize(canvas, {}, { blocks: true, text: true });
  const blocks: TextBlock[] = [];
  let weight = 0;
  for (const b of data.blocks ?? []) {
    for (const p of b.paragraphs ?? []) {
      for (const line of p.lines ?? []) {
        // tesseract inserts bidi marks (LRM/RLM, embeddings) that are not in the original text
        const text = line.text.replace(BIDI_MARKS, "").replace(/\s+/g, " ").trim();
        const conf = line.confidence / 100;
        if (!text || conf < minConfidence || !/[\p{L}\p{N}]/u.test(text)) continue;
        const bb = line.bbox;
        const box = W && H ? { x: bb.x0 / W, y: bb.y0 / H, w: Math.max(1e-3, (bb.x1 - bb.x0) / W), h: Math.max(1e-3, (bb.y1 - bb.y0) / H) } : null;
        blocks.push({ text: text.slice(0, 2000), language: languageOf(text), confidence: Math.round(conf * 1000) / 1000, box });
        weight += conf * (text.match(/[\p{L}\p{N}]/gu)?.length ?? 0);
      }
    }
  }
  return { blocks, text: data.text ?? "", weight };
}

function upscale(src: HTMLCanvasElement, k: number): HTMLCanvasElement {
  const c = document.createElement("canvas");
  c.width = src.width * k;
  c.height = src.height * k;
  const g = c.getContext("2d");
  if (g) {
    g.imageSmoothingQuality = "high";
    g.drawImage(src, 0, 0, c.width, c.height);
  }
  return c;
}

export async function closeOcr(): Promise<void> {
  const w = worker;
  worker = null;
  if (w) await (await w).terminate().catch(() => undefined);
}
