/** Summary statistics for the reference-device probe (pure functions; unit-tested). */

export interface Summary {
  n: number;
  mean: number;
  p50: number;
  p95: number;
  p99: number;
  max: number;
}

const round = (v: number, digits = 3) => {
  const k = 10 ** digits;
  return Math.round(v * k) / k;
};

/** Quantile `q` (0..1) of ascending `sorted`, with linear interpolation between neighbours. */
export function quantile(sorted: readonly number[], q: number): number {
  if (sorted.length === 0) return Number.NaN;
  const pos = Math.min(1, Math.max(0, q)) * (sorted.length - 1);
  const lo = Math.floor(pos);
  const hi = Math.min(sorted.length - 1, lo + 1);
  const a = sorted[lo] ?? Number.NaN;
  const b = sorted[hi] ?? Number.NaN;
  return a + (b - a) * (pos - lo);
}

/** n, mean, p50, p95, p99 and max of `values` (rounded to 0.001); null when empty. */
export function summarise(values: readonly number[]): Summary | null {
  if (values.length === 0) return null;
  const s = [...values].sort((x, y) => x - y);
  const mean = s.reduce((acc, v) => acc + v, 0) / s.length;
  return {
    n: s.length,
    mean: round(mean),
    p50: round(quantile(s, 0.5)),
    p95: round(quantile(s, 0.95)),
    p99: round(quantile(s, 0.99)),
    max: round(s[s.length - 1] ?? Number.NaN),
  };
}

export interface FrameStats {
  frames: number;
  seconds: number;
  /** Frames presented per second over the run. */
  fps: number;
  /** requestAnimationFrame intervals in ms: the frame time the viewer sees. */
  interval_ms: Summary | null;
  /** Intervals longer than 1.5 times the median (dropped or late frames). */
  long_frames: number;
}

/** Frame statistics from successive requestAnimationFrame intervals (ms). */
export function frameStats(intervals: readonly number[]): FrameStats {
  const total = intervals.reduce((acc, v) => acc + v, 0);
  const sum = summarise(intervals);
  const limit = sum ? 1.5 * sum.p50 : Number.POSITIVE_INFINITY;
  return {
    frames: intervals.length,
    seconds: round(total / 1000),
    fps: total > 0 ? round((intervals.length * 1000) / total, 2) : 0,
    interval_ms: sum,
    long_frames: intervals.filter((v) => v > limit).length,
  };
}

export interface ByteTotals {
  count: number;
  /** Bytes over the network (0 when served from the HTTP cache). */
  transfer: number;
  /** Compressed body bytes. */
  encoded: number;
  /** Uncompressed body bytes: what the browser parses. */
  decoded: number;
}

export type ResourceKind = "js" | "css" | "font" | "image" | "other";

/** The kind of a loaded resource, from its URL. */
export function resourceKind(url: string): ResourceKind {
  let path = url;
  try {
    path = new URL(url, "http://local").pathname;
  } catch {
    // keep the raw string
  }
  const ext = path.slice(path.lastIndexOf(".") + 1).toLowerCase();
  if (ext === "js" || ext === "mjs") return "js";
  if (ext === "css") return "css";
  if (ext === "woff2" || ext === "woff" || ext === "ttf" || ext === "otf") return "font";
  if (["webp", "png", "jpg", "jpeg", "svg", "gif", "avif"].includes(ext)) return "image";
  return "other";
}

export interface ResourceLike {
  name: string;
  startTime: number;
  transferSize: number;
  encodedBodySize: number;
  decodedBodySize: number;
}

/** Byte totals per resource kind, for resources that started loading before `before` (ms). */
export function byteTotals(entries: readonly ResourceLike[], before: number): Record<ResourceKind, ByteTotals> {
  const out = {} as Record<ResourceKind, ByteTotals>;
  for (const kind of ["js", "css", "font", "image", "other"] as const) out[kind] = { count: 0, transfer: 0, encoded: 0, decoded: 0 };
  for (const e of entries) {
    if (e.startTime >= before) continue;
    const t = out[resourceKind(e.name)];
    t.count += 1;
    t.transfer += e.transferSize;
    t.encoded += e.encodedBodySize;
    t.decoded += e.decodedBodySize;
  }
  return out;
}
