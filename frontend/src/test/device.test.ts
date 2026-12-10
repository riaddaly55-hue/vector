import { byteTotals, frameStats, quantile, resourceKind, summarise } from "../device/stats";
import { afterFirstOrbFrame, FIRST_FRAME, markFirstOrbFrame } from "../orb/firstFrame";

describe("device probe statistics", () => {
  it("interpolates quantiles", () => {
    const s = [10, 20, 30, 40, 50];
    expect(quantile(s, 0)).toBe(10);
    expect(quantile(s, 0.5)).toBe(30);
    expect(quantile(s, 0.95)).toBeCloseTo(48, 10);
    expect(quantile(s, 1)).toBe(50);
    expect(Number.isNaN(quantile([], 0.5))).toBe(true);
  });

  it("summarises unsorted samples", () => {
    expect(summarise([3, 1, 2])).toEqual({ n: 3, mean: 2, p50: 2, p95: 2.9, p99: 2.98, max: 3 });
    expect(summarise([])).toBeNull();
  });

  it("turns animation-frame intervals into fps, frame-time percentiles and late frames", () => {
    const intervals = [...Array<number>(58).fill(1000 / 60), 50, 50];
    const f = frameStats(intervals);
    expect(f.frames).toBe(60);
    expect(f.seconds).toBeCloseTo(58 / 60 + 0.1, 3);
    expect(f.fps).toBeCloseTo(60 / (58 / 60 + 0.1), 1);
    expect(f.interval_ms?.p50).toBeCloseTo(16.667, 3);
    expect(f.long_frames).toBe(2);
    expect(frameStats([]).fps).toBe(0);
  });

  it("classifies resources and counts only what loaded before the probe", () => {
    expect(resourceKind("http://localhost:8765/assets/index-abc.js")).toBe("js");
    expect(resourceKind("/assets/roboto-latin-300-normal.woff2?v=1")).toBe("font");
    expect(resourceKind("/assets/orb-identity-1330x1183.webp")).toBe("image");
    expect(resourceKind("/assets/index.css")).toBe("css");
    expect(resourceKind("/api/system/status")).toBe("other");
    const t = byteTotals(
      [
        { name: "/assets/index.js", startTime: 10, transferSize: 90, encodedBodySize: 80, decodedBodySize: 300 },
        { name: "/assets/probe.js", startTime: 900, transferSize: 5, encodedBodySize: 5, decodedBodySize: 9 },
        { name: "/assets/a.webp", startTime: 20, transferSize: 0, encodedBodySize: 270, decodedBodySize: 270 },
      ],
      500,
    );
    expect(t.js).toEqual({ count: 1, transfer: 90, encoded: 80, decoded: 300 });
    expect(t.image).toEqual({ count: 1, transfer: 0, encoded: 270, decoded: 270 });
    expect(t.css.count).toBe(0);
  });
});

describe("first Orb frame marks", () => {
  it("records the first frame once per page load", () => {
    performance.clearMarks();
    markFirstOrbFrame("webgl2");
    markFirstOrbFrame("img");
    const marks = performance.getEntriesByName(FIRST_FRAME, "mark") as PerformanceMark[];
    expect(marks).toHaveLength(1);
    expect(marks[0]?.detail).toEqual({ renderer: "webgl2" });
  });

  it("still runs a waiting diagnostic when the frame never comes", () => {
    performance.clearMarks();
    vi.useFakeTimers();
    try {
      const run = vi.fn();
      afterFirstOrbFrame(run, 5000);
      vi.advanceTimersByTime(4999);
      expect(run).not.toHaveBeenCalled();
      vi.advanceTimersByTime(1);
      expect(run).toHaveBeenCalledTimes(1);
      expect(run).toHaveBeenCalledWith(true);
      vi.advanceTimersByTime(60000);
      expect(run).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
});
