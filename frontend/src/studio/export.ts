/**
 * Motion-study video export (Directive #5 item E): MP4 through WebCodecs + mp4-muxer and GIF
 * through gifenc. Frames are rendered one by one at a fixed rate (the caller poses the model and
 * draws each frame), so the file has every frame whatever the screen's frame rate.
 */
import { applyPalette, GIFEncoder, quantize } from "gifenc";
import { ArrayBufferTarget, Muxer } from "mp4-muxer";

/** Even output size that fits ``maxW`` wide, keeping the aspect ratio (encoders need even sizes). */
export function fitSize(srcW: number, srcH: number, maxW: number): { width: number; height: number } {
  const s = Math.min(1, maxW / srcW);
  const even = (x: number) => Math.max(2, 2 * Math.round((x * s) / 2));
  return { width: even(srcW), height: even(srcH) };
}

/** Frame times (s) for a study of ``duration`` seconds at ``fps``, both ends included. */
export function frameTimes(duration: number, fps: number): number[] {
  const n = Math.max(1, Math.round(duration * fps));
  return Array.from({ length: n + 1 }, (_, i) => Math.min(duration, i / fps));
}

/** Encode RGBA frames as an animated GIF (one 256-colour palette per frame). */
export function encodeGif(frames: Iterable<Uint8ClampedArray>, width: number, height: number, fps: number): Uint8Array {
  const gif = GIFEncoder();
  const delay = Math.round(1000 / fps);
  for (const rgba of frames) {
    const palette = quantize(rgba, 256);
    gif.writeFrame(applyPalette(rgba, palette), width, height, { palette, delay });
  }
  gif.finish();
  return gif.bytes();
}

export interface ExportResult {
  blob: Blob;
  ext: "mp4" | "gif";
  codec: string;
  frames: number;
  width: number;
  height: number;
}

type DrawFrame = (i: number, t: number) => HTMLCanvasElement | Promise<HTMLCanvasElement>;
export type Progress = (done: number, total: number) => void;

/** Give the page a turn (a macrotask) between frames so the HUD stays responsive. */
const breathe = () => new Promise<void>((r) => setTimeout(r, 0));

function scratch(width: number, height: number): CanvasRenderingContext2D {
  const c = document.createElement("canvas");
  c.width = width;
  c.height = height;
  const ctx = c.getContext("2d", { willReadFrequently: true });
  if (!ctx) throw new Error("no 2D canvas");
  return ctx;
}

export async function exportGif(times: number[], draw: DrawFrame, src: { width: number; height: number }, fps: number, maxW = 640, progress?: Progress): Promise<ExportResult> {
  const { width, height } = fitSize(src.width, src.height, maxW);
  const ctx = scratch(width, height);
  const frames: Uint8ClampedArray[] = [];
  for (let i = 0; i < times.length; i++) {
    await breathe();
    ctx.drawImage(await draw(i, times[i]!), 0, 0, width, height);
    progress?.(i + 1, times.length);
    frames.push(ctx.getImageData(0, 0, width, height).data);
  }
  const bytes = encodeGif(frames, width, height, fps);
  return { blob: new Blob([bytes as BlobPart], { type: "image/gif" }), ext: "gif", codec: "gif", frames: frames.length, width, height };
}

/** The first H.264 or VP9 configuration this browser can encode, or null (no WebCodecs). */
async function pickCodec(width: number, height: number, fps: number): Promise<{ config: VideoEncoderConfig; muxCodec: "avc" | "vp9" } | null> {
  if (typeof VideoEncoder === "undefined") return null;
  const tries: { codec: string; mux: "avc" | "vp9" }[] = [
    { codec: "avc1.640028", mux: "avc" },
    { codec: "avc1.42001f", mux: "avc" },
    { codec: "vp09.00.40.08", mux: "vp9" },
  ];
  for (const t of tries) {
    const config: VideoEncoderConfig = { codec: t.codec, width, height, bitrate: width > 1280 ? 12_000_000 : 6_000_000, framerate: fps };
    try {
      if ((await VideoEncoder.isConfigSupported(config)).supported) return { config, muxCodec: t.mux };
    } catch {
      /* try the next one */
    }
  }
  return null;
}

export async function exportMp4(times: number[], draw: DrawFrame, src: { width: number; height: number }, fps: number, maxW = 1280, progress?: Progress): Promise<ExportResult> {
  const { width, height } = fitSize(src.width, src.height, maxW);
  const picked = await pickCodec(width, height, fps);
  if (!picked) throw new Error("this browser has no WebCodecs video encoder; export a GIF instead");
  const muxer = new Muxer({ target: new ArrayBufferTarget(), video: { codec: picked.muxCodec, width, height, frameRate: fps }, fastStart: "in-memory" });
  let failure: unknown = null;
  const enc = new VideoEncoder({ output: (chunk, meta) => muxer.addVideoChunk(chunk, meta), error: (e) => (failure = e) });
  enc.configure(picked.config);
  const ctx = scratch(width, height);
  const us = 1e6 / fps;
  for (let i = 0; i < times.length; i++) {
    await breathe();
    ctx.drawImage(await draw(i, times[i]!), 0, 0, width, height);
    progress?.(i + 1, times.length);
    const frame = new VideoFrame(ctx.canvas, { timestamp: Math.round(i * us), duration: Math.round(us) });
    enc.encode(frame, { keyFrame: i % (fps * 2) === 0 });
    frame.close();
    while (enc.encodeQueueSize > 8) await new Promise((r) => setTimeout(r, 5));
    if (failure) throw failure;
  }
  await enc.flush();
  enc.close();
  if (failure) throw failure;
  muxer.finalize();
  const buf = muxer.target.buffer;
  return { blob: new Blob([buf], { type: "video/mp4" }), ext: "mp4", codec: picked.config.codec, frames: times.length, width, height };
}
