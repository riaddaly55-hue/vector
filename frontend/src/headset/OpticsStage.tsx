/** The traced optics from the side, and the picture the eye gets through them: every pixel of the
 * view is looked up where its ray landed, with the traced blur, colour error and light loss. */
import { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n/I18n";
import { list, pick, type Data } from "../sensors/spec";
import { between, type Grid } from "./spec";

type P = [number, number];
const num = (d: Data, path: string) => Number(pick(d, path) ?? 0);

function Section({ d }: { d: Data }) {
  const { t } = useI18n();
  const fans = d.fans as { part: number; rays: P[][] }[], parts = d.surfaces as P[][], at = num(d, "eye_clearance_mm");
  const box = useMemo(() => {
    const o = pick(d, "screen.origin") as number[], up = pick(d, "screen.up") as number[], h = num(d, "screen.h_mm") / 2;
    const screen: P[] = [-1, 1].map((k) => [o[2]! + k * h * up[2]!, o[1]! + k * h * up[1]!]);
    const all = [...parts.flat(), ...screen, [-26, 13] as P, [-26, -13] as P], z = all.map((p) => p[0]), y = all.map((p) => p[1]);
    const z0 = Math.min(...z) - 4, z1 = Math.max(...z) + 6, y0 = Math.min(...y) - 5, y1 = Math.max(...y) + 5;
    return { screen, z0, y1, w: z1 - z0, h: y1 - y0 };
  }, [d, parts]);
  const pt = ([z, y]: P) => `${(z - box.z0).toFixed(3)},${(box.y1 - y).toFixed(3)}`, u = Math.max(box.w / 560, box.h / 460);
  const lens = d.kind === "singlet" || d.kind === "aspheric" || d.kind === "eyepiece", cy = box.y1, cz = -box.z0, r = 12;
  // glass bodies lie between pairs of surfaces: the lens, or the five elements of the eyepiece
  const pairs = d.kind === "eyepiece" ? [[0, 1], [2, 3], [3, 4], [5, 6], [6, 7]] : lens ? [[0, 1]] : [];
  return (
    <svg className="vx-hs-section" viewBox={`0 0 ${box.w} ${box.h}`} role="img" aria-label={t("hs.s.section")} data-testid="hs-section">
      <defs>
        <linearGradient id="hs-glass" x1="0" x2="1"><stop offset="0" stopColor="#ffd27a" stopOpacity="0.3" /><stop offset="0.5" stopColor="#ffd27a" stopOpacity="0.09" /><stop offset="1" stopColor="#ffd27a" stopOpacity="0.26" /></linearGradient>
        <radialGradient id="hs-eye" cx="0.38" cy="0.36"><stop offset="0" stopColor="#4d3a26" /><stop offset="1" stopColor="#140d07" /></radialGradient>
      </defs>
      <line x1={0} x2={box.w} y1={cy} y2={cy} stroke="rgba(220,164,60,.22)" strokeWidth={u} strokeDasharray={`${8 * u} ${5 * u}`} />
      {pairs.map(([a, b]) => <polygon key={a} points={[...parts[a!]!, ...[...parts[b!]!].reverse()].map(pt).join(" ")} fill="url(#hs-glass)" />)}
      {fans.map((f, i) => <g key={f.part} fill="none" stroke={["#ffe9b8", "#ffc75a", "#ffa033", "#ef792f", "#c4521a"][i]} strokeWidth={1.1 * u} opacity={0.8}>{f.rays.map((l, k) => <polyline key={k} points={l.map(pt).join(" ")} />)}</g>)}
      {parts.map((p, i) => <polyline key={i} points={p.map(pt).join(" ")} fill="none" stroke={lens ? "#ffd27a" : "#fff0cc"} strokeWidth={(lens ? 1.6 : 3) * u} opacity={!lens && i === 1 ? 0.6 : 0.95} />)}
      <polyline points={box.screen.map(pt).join(" ")} stroke="#ff7a1a" strokeWidth={6 * u} />
      <circle cx={cz - r} cy={cy} r={r} fill="url(#hs-eye)" stroke="#a87b3c" strokeWidth={1.2 * u} />
      <path d={`M ${cz - 3.4} ${cy - 6} Q ${cz + 2.6} ${cy} ${cz - 3.4} ${cy + 6}`} fill="rgba(255,210,122,.16)" stroke="#a87b3c" strokeWidth={u} />
      {([[box.screen.map((p) => p[0]).reduce((a, b) => a + b) / 2, box.screen.reduce((m, p) => Math.max(m, p[1]), -1e9) + 1.5, "hs.s.display"], [-12, 14, "hs.s.eye"]] as const).map(([z, y, k]) => <text key={k} x={z - box.z0} y={box.y1 - y} fontSize={13 * u} textAnchor="middle">{t(k)}</text>)}
      <g stroke="#dca43c" strokeWidth={u}><line x1={cz} x2={cz + at} y1={box.h - 3 * u * 4} y2={box.h - 12 * u} /><line x1={cz} x2={cz} y1={box.h - 16 * u} y2={box.h - 8 * u} /><line x1={cz + at} x2={cz + at} y1={box.h - 16 * u} y2={box.h - 8 * u} /></g>
      <text x={cz + at / 2} y={box.h - 18 * u} fontSize={12 * u} textAnchor="middle">{at.toFixed(1)} mm</text>
    </svg>
  );
}

/** What the display shows: a generic instrument picture. */
function source(w: number, h: number): ImageData {
  const c = document.createElement("canvas"), g = c.getContext("2d")!, m = Math.min(w, h);
  c.width = w; c.height = h;
  g.fillStyle = "#000"; g.fillRect(0, 0, w, h);
  g.strokeStyle = "rgba(255,170,60,.42)"; g.lineWidth = 2;
  for (let i = 0; i <= 12; i++) { g.beginPath(); g.moveTo((i / 12) * w, 0); g.lineTo((i / 12) * w, h); g.moveTo(0, (i / 12) * h); g.lineTo(w, (i / 12) * h); g.stroke(); }
  g.strokeStyle = "#ffd890"; g.lineWidth = 4;
  g.beginPath(); g.arc(w / 2, h / 2, m * 0.2, 0, 7); g.moveTo(w / 2 - m * 0.26, h / 2); g.lineTo(w / 2 - m * 0.07, h / 2); g.moveTo(w / 2 + m * 0.07, h / 2); g.lineTo(w / 2 + m * 0.26, h / 2); g.stroke();
  g.strokeRect(5, 5, w - 10, h - 10);
  g.fillStyle = "#fff1cf"; g.textAlign = "center"; g.font = `600 ${m * 0.05}px sans-serif`;
  g.fillText("HDG 270", w / 2, m * 0.1); g.fillText("ALT 124 m", w * 0.2, h * 0.3); g.fillText("SPD 3.2 m/s", w * 0.8, h * 0.3); g.fillText("21.5 °C", w * 0.2, h * 0.78); g.fillText("BAT 78 %", w * 0.8, h * 0.78);
  g.font = `600 ${m * 0.03}px sans-serif`; g.fillText("Aa 0123456789", w / 2, h * 0.92); g.fillText("Aa 0123456789", w * 0.14, h * 0.96);
  return g.getImageData(0, 0, w, h);
}

function Eyeview({ d, body, fixed }: { d: Data; body: Data; fixed: boolean }) {
  const { t } = useI18n(), ref = useRef<HTMLCanvasElement>(null);
  const tall = num(d, "screen.h_mm") / num(d, "screen.w_mm"), th = Math.tan((num(d, "fov_deg.horizontal") * Math.PI) / 360), tv = Math.tan((num(d, "fov_deg.vertical") * Math.PI) / 360), aspect = Math.min(3, Math.max(0.33, tv / th || 1));
  useEffect(() => {
    const c = ref.current, g = c?.getContext("2d");
    if (!c || !g) return;
    const W = aspect > 1 ? Math.round(700 / aspect) : 700, H = Math.round(W * aspect), sw = 1200, sh = Math.max(8, Math.round(1200 * tall)), src = source(sw, sh).data;
    c.width = W; c.height = H;
    const land = pick(d, "distortion.grid_mm") as Grid, ideal = pick(d, "distortion.ideal_mm") as Grid, n = land.length - 1, sx = Math.sign(ideal[0]![n]![0]) || 1, sy = Math.sign(ideal[n]![0]![1]) || 1;
    const dw = num(d, "screen.w_mm"), dh = num(d, "screen.h_mm"), angle = list(d, "field.angle_deg"), blur = list(d, "field.blur_arcmin"), colour = list(d, "field.colour_px"), through = list(d, "field.through"), far = angle.at(-1) || 1;
    const curve = (v: number[], a: number) => { const x = Math.min(v.length - 1.001, (a / far) * (v.length - 1)), i = Math.floor(x); return v[i]! + (v[i + 1]! - v[i]!) * (x - i); };
    // corrected, one degree is as large across as it is upwards, and the whole source fits in
    const same = Math.max(dw / 2 / th, dh / 2 / tv);
    const arc = (num(d, "pixels_per_degree") * sw) / Number(body.pixels_w) / 60; // source pixels per arc minute
    const shown = num(d, "light.to_eye_nits"), behind = num(d, "light.outside_share") * Number(body.ambient_nits ?? 0), top = Math.max(shown + behind, 1e-9), img = g.createImageData(W, H);
    const taps = [[0, 0], ...Array.from({ length: 8 }, (_, i) => [0.75 * Math.cos((i * Math.PI) / 4), 0.75 * Math.sin((i * Math.PI) / 4)])] as P[];
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      const gx = ((x + 0.5) / W) * 2 - 1, gy = 1 - ((y + 0.5) / H) * 2, a = (Math.atan(Math.hypot(gx * th, gy * tv)) * 180) / Math.PI;
      let [u, v] = between(land, ((gx + 1) / 2) * n, ((gy + 1) / 2) * n);
      // corrected in software: the display shows each thing where the lens will put it right
      if (fixed) { u = gx * th * sx * same; v = gy * tv * sy * same; }
      const px = ((u * sx) / dw + 0.5) * sw, py = (0.5 - (v * sy) / dh) * sh, r = curve(blur, a) * arc * 0.7, s = fixed ? 0 : (curve(colour, a) * sw) / Number(body.pixels_w) / 2, norm = Math.hypot(gx, gy) || 1, pass = curve(through, a), k = (y * W + x) * 4;
      const wall = behind > 0 ? 0.35 + 0.4 * Math.max(0, 1 - Math.abs(gy - 0.15) * 1.2) * (0.75 + 0.25 * Math.sign(Math.sin(gx * 9))) : 0;
      for (let q = 0; q < 3; q++) {
        const off = (q - 1) * s, bx = px + (off * gx) / norm, by = py - (off * gy) / norm;
        let sum = 0;
        for (const [ax, ay] of taps) { const ix = Math.round(bx + ax * r), iy = Math.round(by + ay * r); if (ix >= 0 && iy >= 0 && ix < sw && iy < sh) sum += src[(iy * sw + ix) * 4 + q]!; }
        img.data[k + q] = 255 * Math.min(1, (((sum / taps.length / 255) * shown * pass + wall * behind * [1, 0.86, 0.66][q]!) / top) ** 0.75 * 1.05);
      }
      img.data[k + 3] = 255;
    }
    g.putImageData(img, 0, 0);
  }, [d, body, fixed, tall, th, tv, aspect]);
  return <canvas ref={ref} className="vx-hs-eyeview" role="img" aria-label={t("hs.s.view")} data-testid="hs-eyeview" style={{ aspectRatio: `${1 / aspect}` }} />;
}

export function OpticsStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), [fixed, setFixed] = useState(false);
  return (
    <div className="vx-hs-optics">
      <figure><figcaption>{t("hs.s.section")}</figcaption><Section d={d} /></figure>
      <figure><figcaption>{t("hs.s.view")}<label><input type="checkbox" checked={fixed} data-testid="hs-fixed" onChange={(e) => setFixed(e.target.checked)} /> {t("hs.s.fixed")}</label></figcaption><Eyeview d={d} body={body} fixed={fixed} /></figure>
      <p className="vx-ms-dim">{t("hs.s.optics")}</p>
    </div>
  );
}
