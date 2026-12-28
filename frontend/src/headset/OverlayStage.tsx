/** The wearer's view while the head moves: the real thing and the drawing that should lie on it. */
import { useEffect, useRef, useState } from "react";
import { usePlayback } from "../viewer/usePlayback";
import { useI18n } from "../i18n/I18n";
import { pick, type Data } from "../sensors/spec";

type P = [number, number];
const EDGES = [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]] as const, FACES = [[0, 1, 3, 2], [4, 5, 7, 6], [0, 1, 5, 4], [2, 3, 7, 6], [0, 2, 6, 4], [1, 3, 7, 5]];

export function OverlayStage({ d }: { d: Data }) {
  const { t } = useI18n(), canvas = useRef<HTMLCanvasElement>(null), [at, setAt] = useState(0), [playing, setPlaying] = useState(true);
  usePlayback(setPlaying);
  const real = pick(d, "view.real") as P[][], drawn = pick(d, "view.drawn") as P[][], [w, h] = d.size as P, count = real.length, frame = Math.min(count - 1, Math.floor(at * count));
  useEffect(() => {
    if (!playing) return;
    let raf = 0, last = performance.now();
    const step = (now: number) => { const dt = Math.min(0.1, Math.max(0, now - last) / 1000); last = now; setAt((v) => (v + dt / (count / 30)) % 1); raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, count]);
  useEffect(() => {
    const c = canvas.current, g = c?.getContext("2d");
    if (!c || !g) return;
    const W = 1280, H = Math.round((W * h) / w), k = W / w, a = real[frame]!, b = drawn[frame]!, xy = (p: P): P => [p[0] * k, p[1] * k];
    c.width = W; c.height = H;
    const path = (q: P[], close = false) => { g.beginPath(); q.forEach((p, i) => { const [x, y] = xy(p); if (i) g.lineTo(x, y); else g.moveTo(x, y); }); if (close) g.closePath(); };
    const sky = g.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, "#1a1109"); sky.addColorStop(1, "#070503");
    g.fillStyle = sky; g.fillRect(0, 0, W, H);
    g.strokeStyle = "rgba(196,150,86,.28)"; g.lineWidth = 1.5; // the wall behind: 13 by 9 points
    for (let r = 0; r < 9; r++) { path(a.slice(8 + r * 13, 21 + r * 13)); g.stroke(); }
    for (let q = 0; q < 13; q++) { path(Array.from({ length: 9 }, (_, r) => a[8 + r * 13 + q]!)); g.stroke(); }
    FACES.forEach((f, i) => { path(f.map((n) => a[n]!), true); g.fillStyle = `rgba(${120 + i * 9},${84 + i * 6},${46 + i * 3},.5)`; g.fill(); });
    g.strokeStyle = "#c79a5a"; g.lineWidth = 2.5;
    for (const [p, q] of EDGES) { path([a[p]!, a[q]!]); g.stroke(); }
    g.shadowColor = "#ff8a1f"; g.shadowBlur = 14; g.strokeStyle = "#ffb648"; g.lineWidth = 3;
    for (const [p, q] of EDGES) { path([b[p]!, b[q]!]); g.stroke(); }
    const mid = (v: P[]): P => [v.slice(0, 8).reduce((s, p) => s + p[0], 0) / 8, v.slice(0, 8).reduce((s, p) => s + p[1], 0) / 8], [mx, my] = mid(b), [rx, ry] = mid(a), top = Math.min(...b.slice(0, 8).map((p) => p[1])), [lx, ly] = xy([mx, top]);
    g.beginPath(); g.moveTo(lx, ly - 6); g.lineTo(lx + 46, ly - 44); g.lineTo(lx + 190, ly - 44); g.stroke();
    g.shadowBlur = 0; g.fillStyle = "#ffe2ab"; g.font = "600 22px sans-serif"; g.fillText(`${Math.hypot(mx - rx, my - ry).toFixed(1)} px`, lx + 52, ly - 52);
    g.strokeStyle = "rgba(255,182,72,.4)"; g.lineWidth = 2; g.strokeRect(2, 2, W - 4, H - 4);
  }, [frame, real, drawn, w, h]);
  return (
    <>
      <div className="vx-fl-stage vx-hs-over"><canvas ref={canvas} role="img" aria-label={t("hs.s.overlay")} data-testid="hs-overlay" style={{ aspectRatio: `${w} / ${h}` }} /></div>
      <div className="vx-fl-transport"><button type="button" className="vx-btn" data-testid="hs-play" onClick={() => setPlaying(!playing)}>{t(playing ? "rb.pause" : "rb.play")}</button><input type="range" min={0} max={0.999} step={0.001} value={at} aria-label={t("rb.time")} data-testid="hs-time" onChange={(e) => { setPlaying(false); setAt(Number(e.target.value)); }} /><output><bdi>{((frame / 30) || 0).toFixed(1)} s</bdi></output></div>
      <p className="vx-sn-key"><span><i style={{ background: "#c79a5a" }} />{t("hs.k.real")}</span><span><i style={{ background: "#ffb648" }} />{t("hs.k.drawn")}</span></p>
    </>
  );
}
