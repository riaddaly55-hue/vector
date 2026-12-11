/**
 * Frame timing of the motion loops: the interval between frames the Orb actually drew, and between frames
 * the browser presented during an interface sequence. The QA harness and the reference-device probe read
 * the summary (dropped frames, percentiles); nothing here affects rendering.
 */
export interface FrameSummary {
  frames: number;
  mean: number;
  p50: number;
  p95: number;
  p99: number;
  max: number;
  /** intervals over 1.5 × the target interval */
  dropped: number;
  /** intervals over 50 ms (visible stutter at any target) */
  long: number;
  target: number;
}

const pct = (sorted: number[], p: number) => (sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(p * (sorted.length - 1) + 0.5))]! : 0);

export class FrameStats {
  private intervals: number[] = [];
  private last: number | null = null;

  constructor(private readonly capacity = 1200) {}

  /** Records a frame at `now` (ms); returns the interval since the previous one (0 for the first). */
  record(now: number): number {
    const dt = this.last === null ? 0 : now - this.last;
    this.last = now;
    if (dt > 0) {
      this.intervals.push(dt);
      if (this.intervals.length > this.capacity) this.intervals.splice(0, this.intervals.length - this.capacity);
    }
    return dt;
  }

  /** Forget the previous frame (after a pause), so the gap is not counted as a dropped frame. */
  gap() {
    this.last = null;
  }

  reset() {
    this.intervals = [];
    this.last = null;
  }

  summary(targetMs: number): FrameSummary {
    const s = [...this.intervals].sort((a, b) => a - b);
    const mean = s.length ? s.reduce((a, b) => a + b, 0) / s.length : 0;
    return {
      frames: s.length,
      mean,
      p50: pct(s, 0.5),
      p95: pct(s, 0.95),
      p99: pct(s, 0.99),
      max: s.length ? s[s.length - 1]! : 0,
      dropped: targetMs > 0 ? s.filter((v) => v > targetMs * 1.5).length : 0,
      long: s.filter((v) => v > 50).length,
      target: targetMs,
    };
  }
}

/** Frames drawn by the Orb's loop. */
export const orbFrames = new FrameStats();

/**
 * rAF loops running now: the Orb's, and the Intelligence panel's waveform while the workspaces are shown.
 * A leak check: at most 1 on the home screen, at most 2 in the workspaces, 0 in a hidden tab.
 */
let loops = 0;
export const loopStarted = () => {
  loops += 1;
};
export const loopStopped = () => {
  loops = Math.max(0, loops - 1);
};
export const runningLoops = () => loops;
