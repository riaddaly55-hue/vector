/**
 * Procedural concept renders for the fiction-to-feasibility analyzer (Directive #6 M9).
 * One illustration per principle category, drawn from the analysis numbers (deterministic: a
 * seeded generator). Every render carries a watermark: it is an illustration, never a
 * validated engineering model. Brand palette only (gold, orange, ember on black).
 */

export type RenderCategory = "power_source" | "flight" | "protective" | "adhesive_fibre" | "display" | null;

export interface RenderSpec {
  category: RenderCategory;
  class: string;
  intensity?: number;
  [k: string]: unknown;
}

export const WATERMARK = "CONCEPT RENDER · NOT A VALIDATED ENGINEERING MODEL";
const GOLD = "220,164,60";
const ORANGE = "239,121,47";
const LIGHT = "255,210,122";
const EMBER = "175,85,0";

/** Mulberry32: a small deterministic generator, so a render is the same every time. */
export function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function seedOf(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
  return h >>> 0;
}

function glow(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, rgb: string, a: number) {
  const g = ctx.createRadialGradient(x, y, 0, x, y, r);
  g.addColorStop(0, `rgba(${rgb},${a})`);
  g.addColorStop(1, `rgba(${rgb},0)`);
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.fill();
}

function stars(ctx: CanvasRenderingContext2D, w: number, h: number, r: () => number) {
  for (let i = 0; i < 160; i++) {
    ctx.fillStyle = `rgba(${GOLD},${0.05 + r() * 0.2})`;
    ctx.fillRect(r() * w, r() * h, 1.2, 1.2);
  }
}

function floor(ctx: CanvasRenderingContext2D, w: number, h: number) {
  ctx.strokeStyle = `rgba(${GOLD},0.12)`;
  ctx.lineWidth = 1;
  const hz = h * 0.78;
  for (let i = -12; i <= 12; i++) {
    ctx.beginPath();
    ctx.moveTo(w / 2 + i * 18, hz);
    ctx.lineTo(w / 2 + i * 90, h);
    ctx.stroke();
  }
  for (let k = 0; k < 6; k++) {
    const y = hz + (h - hz) * (k / 6) ** 1.6;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(w, y);
    ctx.stroke();
  }
}

function power(ctx: CanvasRenderingContext2D, w: number, h: number, s: RenderSpec, r: () => number) {
  const cx = w / 2, cy = h * 0.46, k = 0.6 + 0.4 * (s.intensity ?? 0.5);
  glow(ctx, cx, cy, 230, ORANGE, 0.25 * k);
  for (let i = 0; i < 9; i++) {  // field coils
    ctx.strokeStyle = `rgba(${GOLD},${0.25 + 0.06 * i})`;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.ellipse(cx, cy, 120, 120 * Math.abs(Math.cos((i / 9) * Math.PI)) + 6, (i / 9) * Math.PI, 0, Math.PI * 2);
    ctx.stroke();
  }
  for (let i = 0; i < 40; i++) {  // plasma filaments
    const a0 = r() * Math.PI * 2, rr = 30 + r() * 50;
    ctx.strokeStyle = `rgba(${LIGHT},${0.15 + r() * 0.35})`;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.arc(cx, cy, rr, a0, a0 + 0.6 + r() * 1.4);
    ctx.stroke();
  }
  glow(ctx, cx, cy, 70, LIGHT, 0.9 * k);
  ctx.strokeStyle = `rgba(${GOLD},0.5)`;  // palm-scale bar
  ctx.beginPath();
  ctx.moveTo(cx - 60, h * 0.83);
  ctx.lineTo(cx + 60, h * 0.83);
  ctx.stroke();
}

function flight(ctx: CanvasRenderingContext2D, w: number, h: number, s: RenderSpec, r: () => number) {
  floor(ctx, w, h);
  const cx = w / 2, cy = h * 0.36, k = 0.5 + 0.5 * (s.intensity ?? 0.5);
  for (const dx of [-70, 70]) {  // thrust plumes
    const g = ctx.createLinearGradient(0, cy + 40, 0, h * 0.8);
    g.addColorStop(0, `rgba(${LIGHT},${0.85 * k})`);
    g.addColorStop(0.4, `rgba(${ORANGE},${0.4 * k})`);
    g.addColorStop(1, `rgba(${EMBER},0)`);
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(cx + dx - 22, cy + 40);
    ctx.lineTo(cx + dx + 22, cy + 40);
    ctx.lineTo(cx + dx + 60, h * 0.8);
    ctx.lineTo(cx + dx - 60, h * 0.8);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = `rgba(${GOLD},0.9)`;
    ctx.lineWidth = 3;
    ctx.strokeRect(cx + dx - 26, cy - 50, 52, 92);
  }
  ctx.fillStyle = `rgba(${GOLD},0.18)`;
  ctx.fillRect(cx - 40, cy - 70, 80, 120);
  ctx.strokeStyle = `rgba(${GOLD},0.8)`;
  ctx.strokeRect(cx - 40, cy - 70, 80, 120);
  for (let i = 0; i < 120; i++) glow(ctx, cx + (r() - 0.5) * 300, h * 0.8 - r() * 30, 3 + r() * 6, ORANGE, 0.25);
}

function protective(ctx: CanvasRenderingContext2D, w: number, h: number, _s: RenderSpec, r: () => number) {
  const size = 26, x0 = w * 0.2, y0 = h * 0.15;
  const crack: [number, number][] = [];
  for (let i = 0; i <= 12; i++) crack.push([x0 + 40 + i * 42, y0 + 120 + (r() - 0.5) * 80 + i * 8]);
  for (let row = 0; row < 12; row++) {
    for (let col = 0; col < 20; col++) {
      const x = x0 + col * size * 1.5, y = y0 + row * size * 1.73 + (col % 2) * size * 0.87;
      ctx.strokeStyle = `rgba(${GOLD},${0.18 + 0.2 * r()})`;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      for (let k = 0; k <= 6; k++) {
        const a = (k / 6) * Math.PI * 2;
        const px = x + size * 0.95 * Math.cos(a), py = y + size * 0.95 * Math.sin(a);
        if (k) ctx.lineTo(px, py);
        else ctx.moveTo(px, py);
      }
      ctx.stroke();
    }
  }
  ctx.lineWidth = 6;  // the crack, filled by a glowing healing agent
  ctx.strokeStyle = `rgba(${ORANGE},0.5)`;
  ctx.beginPath();
  crack.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
  ctx.stroke();
  ctx.lineWidth = 2;
  ctx.strokeStyle = `rgba(${LIGHT},0.95)`;
  ctx.stroke();
  for (const [x, y] of crack) glow(ctx, x, y, 26, ORANGE, 0.35);
}

function adhesive(ctx: CanvasRenderingContext2D, w: number, h: number, _s: RenderSpec, r: () => number) {
  const ax = w * 0.18, ay = h * 0.72, bx = w * 0.8, by = h * 0.3;
  for (let i = 0; i < 26; i++) {  // braided fibre bundle
    const off = (r() - 0.5) * 14;
    ctx.strokeStyle = `rgba(${i % 3 ? GOLD : LIGHT},${0.25 + r() * 0.5})`;
    ctx.lineWidth = 1 + r();
    ctx.beginPath();
    ctx.moveTo(ax, ay + off);
    ctx.bezierCurveTo(w * 0.4, h * 0.25 + off, w * 0.6, h * 0.65 - off, bx, by + off);
    ctx.stroke();
  }
  ctx.fillStyle = `rgba(${GOLD},0.2)`;  // contact pad with setae-like micro-hairs
  ctx.fillRect(bx - 10, by - 70, 24, 140);
  for (let i = 0; i < 70; i++) {
    const y = by - 68 + i * 2;
    ctx.strokeStyle = `rgba(${LIGHT},0.6)`;
    ctx.lineWidth = 0.8;
    ctx.beginPath();
    ctx.moveTo(bx + 14, y);
    ctx.lineTo(bx + 26 + r() * 6, y - 3);
    ctx.stroke();
  }
  glow(ctx, bx + 20, by, 90, ORANGE, 0.3);
  ctx.strokeStyle = `rgba(${GOLD},0.8)`;  // spool
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.arc(ax, ay, 34, 0, Math.PI * 2);
  ctx.stroke();
}

function display(ctx: CanvasRenderingContext2D, w: number, h: number, _s: RenderSpec, r: () => number) {
  floor(ctx, w, h);
  const cx = w / 2, cy = h * 0.42;
  const g = ctx.createLinearGradient(0, h * 0.78, 0, cy - 120);
  g.addColorStop(0, `rgba(${ORANGE},0.35)`);
  g.addColorStop(1, `rgba(${ORANGE},0)`);
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.moveTo(cx - 30, h * 0.78);
  ctx.lineTo(cx + 30, h * 0.78);
  ctx.lineTo(cx + 170, cy - 120);
  ctx.lineTo(cx - 170, cy - 120);
  ctx.closePath();
  ctx.fill();
  for (let i = 0; i < 700; i++) {  // a point-cloud sphere (one trapped scatterer per point)
    const u = r() * 2 - 1, t = r() * Math.PI * 2, rad = 110;
    const x = cx + rad * Math.sqrt(1 - u * u) * Math.cos(t), y = cy + rad * u * 0.95;
    ctx.fillStyle = `rgba(${LIGHT},${0.25 + 0.6 * r()})`;
    ctx.fillRect(x, y, 1.6, 1.6);
  }
  ctx.strokeStyle = `rgba(${GOLD},0.7)`;  // a hand gesture outline
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(cx + 190, cy + 90);
  for (let f = 0; f < 4; f++) {
    ctx.lineTo(cx + 175 + f * 10, cy + 20 - f * 4);
    ctx.lineTo(cx + 182 + f * 10, cy + 85);
  }
  ctx.stroke();
}

const DRAW = { power_source: power, flight, protective, adhesive_fibre: adhesive, display };

/** Draw the concept render for an analysis onto ``ctx`` (w×h), watermark included. */
export function drawConcept(ctx: CanvasRenderingContext2D, w: number, h: number, spec: RenderSpec, seedText: string, classLabel: string): void {
  const r = rng(seedOf(seedText));
  ctx.fillStyle = "#000000";
  ctx.fillRect(0, 0, w, h);
  stars(ctx, w, h, r);
  if (spec.category && spec.category in DRAW) DRAW[spec.category](ctx, w, h, spec, r);
  else {
    ctx.fillStyle = `rgba(${GOLD},0.6)`;
    ctx.font = "16px sans-serif";
    ctx.fillText("?", w / 2, h / 2);
  }
  ctx.fillStyle = "rgba(0,0,0,0.65)";
  ctx.fillRect(0, 0, w, 30);
  ctx.fillRect(0, h - 30, w, 30);
  ctx.fillStyle = `rgba(${LIGHT},0.95)`;
  ctx.font = "bold 13px sans-serif";
  ctx.fillText(WATERMARK, 12, 20);
  ctx.font = "13px sans-serif";
  ctx.fillStyle = `rgba(${ORANGE},0.95)`;
  ctx.fillText(classLabel, 12, h - 10);
}
