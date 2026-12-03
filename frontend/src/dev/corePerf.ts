import { createCoreRenderer, type QualityTier } from "../components/core/coreRenderer";

// ?tier=low|balanced|ultra|static&seconds=6 → window.perf = { tier, frames, fps, msAvg, msP95 }
const q = new URLSearchParams(location.search);
const tier = (q.get("tier") ?? "balanced") as QualityTier;
const seconds = Number(q.get("seconds") ?? 6);
const canvas = document.getElementById("c") as HTMLCanvasElement;
const samples: number[] = [];
const r = createCoreRenderer(canvas, { tier, reducedMotion: false, onFrame: (ms) => samples.push(ms) });
r.setState("idle");
r.resize(1600, 900, window.devicePixelRatio || 1);
const start = performance.now();
setTimeout(() => {
  const elapsed = (performance.now() - start) / 1000;
  const s = samples.slice(5).sort((a, b) => a - b);
  const avg = s.reduce((a, b) => a + b, 0) / Math.max(1, s.length);
  (window as unknown as { perf: unknown }).perf = {
    tier,
    frames: samples.length,
    fps: Number((samples.length / elapsed).toFixed(1)),
    msAvg: Number(avg.toFixed(2)),
    msP95: Number((s[Math.floor(s.length * 0.95)] ?? 0).toFixed(2)),
  };
  r.dispose();
  document.title = "perf-done";
}, seconds * 1000);
