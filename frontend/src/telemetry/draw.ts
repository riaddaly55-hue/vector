/** Drawings of the live view on canvas: a gauge with its strip for each reading, and the picture of a worn display. */
import { WINDOW_S, type Course, type Row } from "./feed";

const GOLD = "#e8a53a", BRIGHT = "#ffc766", HOT = "#ff7a2b", DIM = "rgba(214,176,112,.55)", FAINT = "rgba(220,164,60,.13)", TEXT = "#f3e4c6";
export function number(v: number, span: number): string {
  const digits = span >= 400 ? 0 : span >= 40 ? 1 : 2;
  return (Math.abs(v) < 0.5 * 10 ** -digits ? 0 : v).toFixed(digits);
}
/** Value k of a row, null where the device had none. */
const value = (row: Row | null | undefined, k: number): number | null => { const v = row?.[5 + k]; return typeof v === "number" ? v : null; };
/** A canvas in the sharpness of the screen, in CSS pixels. */
export function sheet(c: HTMLCanvasElement): [CanvasRenderingContext2D, number, number] | null {
  const g = c.getContext("2d"), w = c.clientWidth, h = c.clientHeight, k = Math.min(2, window.devicePixelRatio || 1);
  if (!g || !w || !h) return null;
  if (c.width !== Math.round(w * k) || c.height !== Math.round(h * k)) { c.width = Math.round(w * k); c.height = Math.round(h * k); }
  g.setTransform(k, 0, 0, k, 0, 0);
  g.clearRect(0, 0, w, h);
  return [g, w, h];
}
/** Lowest and highest value shown: what was seen, but never less than a fiftieth of the range or
 * a twentieth of the value: noise stays small. */
export function bounds(seen: number[], low: number, high: number): [number, number] {
  let a = Infinity, b = -Infinity;
  for (const v of seen) { if (v < a) a = v; if (v > b) b = v; }
  if (a > b) return [low, high];
  const least = Math.min((high - low) / 50, Math.max(Math.abs(a), Math.abs(b)) / 20 || Infinity), room = Math.max(least, (b - a) * 1.2), mid = (a + b) / 2;
  return [mid - room / 2, mid + room / 2];
}

export function strip(c: HTMLCanvasElement, r: Course, k: number, clock: number): void {
  const s = sheet(c), ch = r.channels[k];
  if (!s || !ch) return;
  const [g, w, h] = s, end = r.edge(clock), t0 = end - WINDOW_S, from = Math.max(0, r.from(t0) - 1), rows = r.rows, dead = r.stale;
  const R = Math.min(h * 0.4, 46), cx = R + 6, cy = h * 0.56, x0 = 2 * R + 22, x1 = w - 40, y0 = 8, y1 = h - 8;
  const last = value(r.last, k), line = dead ? DIM : GOLD;
  const seen: number[] = [];
  for (let i = from; i < rows.length; i++) { const v = value(rows[i], k); if (v !== null) seen.push(v); }
  const [lo, hi] = bounds(seen, ch.low, ch.high);
  // gauge over the whole range, or over what was seen when the device names no real one
  const open = ch.high - ch.low > 1e5, low = open ? lo : ch.low, high = open ? hi : ch.high, a0 = Math.PI * 0.8, a1 = Math.PI * 2.2, share = last === null ? 0 : Math.min(1, Math.max(0, (last - low) / (high - low || 1)));
  g.lineCap = "round"; g.lineWidth = 5;
  g.strokeStyle = FAINT; g.beginPath(); g.arc(cx, cy, R, a0, a1); g.stroke();
  if (last !== null) {
    g.strokeStyle = line; g.shadowColor = HOT; g.shadowBlur = dead ? 0 : 9;
    const zero = low < 0 && high > 0 ? -low / (high - low) : 0, p = a0 + (a1 - a0) * Math.min(zero, share), q = a0 + (a1 - a0) * Math.max(zero, share);
    g.beginPath(); g.arc(cx, cy, R, p, Math.max(q, p + 0.02)); g.stroke(); g.shadowBlur = 0;
  }
  g.textAlign = "center"; g.fillStyle = dead ? DIM : TEXT; // at the end of its range a sensor only says "at least"
  const size = Math.max(12, Math.min(19, R * 0.46)), limit = last === null ? "" : last >= ch.high ? "≥" : last <= ch.low && ch.low !== 0 ? "≤" : "";
  g.font = `600 ${size}px system-ui, sans-serif`;
  g.fillText(last === null ? "–" : limit + number(last, high - low), cx, cy + size * 0.28);
  g.font = `${Math.max(9, size * 0.58)}px system-ui, sans-serif`; g.fillStyle = DIM; g.fillText(ch.unit, cx, cy + size * 1.12);
  if (x1 - x0 < 60) return;
  // strip of the last seconds
  const px = (t: number) => x0 + ((t - t0) / WINDOW_S) * (x1 - x0), py = (v: number) => y1 - ((v - lo) / (hi - lo)) * (y1 - y0);
  g.lineWidth = 1; g.strokeStyle = FAINT; g.beginPath();
  for (let i = 0; i <= 2; i++) { const y = y0 + ((y1 - y0) * i) / 2; g.moveTo(x0, y); g.lineTo(x1, y); }
  for (let t = Math.ceil(t0 / 5) * 5; t < end; t += 5) { g.moveTo(px(t), y0); g.lineTo(px(t), y1); }
  g.stroke();
  g.textAlign = "left"; g.fillStyle = DIM; g.font = "10px system-ui, sans-serif";
  g.fillText(number(hi, hi - lo), x1 + 5, y0 + 6); g.fillText(number(lo, hi - lo), x1 + 5, y1);
  if (rows.length - from < 2) return;
  // where frames are missing the line is broken, not drawn through
  const gap = Math.max(0.03, 2.5 * ((rows[rows.length - 1]![0] - rows[from]![0]) / Math.max(1, rows.length - from)));
  g.save(); g.beginPath(); g.rect(x0, 0, x1 - x0, h); g.clip();
  g.strokeStyle = line; g.lineWidth = 1.7; g.lineJoin = "round"; g.beginPath();
  let pen = false, before = 0;
  for (let i = from; i < rows.length; i++) {
    const t = rows[i]![0], v = rows[i]![5 + k];
    if (typeof v !== "number") { pen = false; continue; }
    if (pen && t - before <= gap) g.lineTo(px(t), py(v));
    else { g.moveTo(px(t), py(v)); g.lineTo(px(t) + 0.6, py(v)); }
    pen = true; before = t;
  }
  g.stroke(); g.restore();
  const t = rows[rows.length - 1]![0], v = rows[rows.length - 1]![5 + k];
  if (!dead && typeof v === "number") { g.fillStyle = BRIGHT; g.shadowColor = HOT; g.shadowBlur = 8; g.beginPath(); g.arc(Math.min(x1, px(t)), py(v), 2.8, 0, 7); g.fill(); g.shadowBlur = 0; }
}

const mix = (a: [number, number], b: [number, number], u: number): [number, number] => [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u];
/** What the wearer sees: the motor stand where it is, and the tag where the data say it is. */
export function worn(c: HTMLCanvasElement, r: Course, way: "plain" | "ahead", clock: number, words: { speed: string; winding: string; lost: string; off: string }, fov = 46): void {
  const s = sheet(c);
  if (!s) return;
  const [g, w, h] = s, k = w / fov, l = r.looks;
  const sky = g.createLinearGradient(0, 0, 0, h);
  sky.addColorStop(0, "#1a1109"); sky.addColorStop(1, "#070503"); g.fillStyle = sky; g.fillRect(0, 0, w, h);
  if (l.length < 2) return;
  // one message behind, so that the head turns smoothly between two of them
  const t = r.edge(clock) - 0.06;
  let i = l.length - 1;
  while (i > 1 && l[i - 1]!.now > t) i--;
  const a = l[i - 1]!, b = l[i]!, u = Math.min(1, Math.max(0, (t - a.now) / (b.now - a.now || 1))), real = mix(a.real, b.real, u), known = mix(a[way], b[way], u);
  const at = (yaw: number, pitch: number, head: [number, number]): [number, number] => [w / 2 + (yaw - head[0]) * k, h / 2 - (pitch - head[1]) * k];
  // the room: wall with a line every 5°, floor
  g.strokeStyle = "rgba(196,150,86,.2)"; g.lineWidth = 1; g.beginPath();
  for (let q = -60; q <= 60; q += 5) { const [x] = at(q, 0, real); g.moveTo(x, 0); g.lineTo(x, at(0, -9, real)[1]); }
  for (let q = -9; q <= 40; q += 5) { const [, y] = at(0, q, real); g.moveTo(0, y); g.lineTo(w, y); }
  g.stroke();
  const [ox, oy] = at(0, 0, real), floor = at(0, -9, real)[1];
  const ground = g.createLinearGradient(0, floor, 0, h); ground.addColorStop(0, "#2a1b0d"); ground.addColorStop(1, "#0b0704");
  g.fillStyle = ground; g.fillRect(0, floor, w, Math.max(0, h - floor));
  motor(g, ox, oy, k, r, clock);
  // the tag
  const [tx, ty] = at(0, 0, known), dead = r.stale, tone = dead ? HOT : BRIGHT;
  g.strokeStyle = tone; g.shadowColor = HOT; g.shadowBlur = 10; g.lineWidth = 2;
  const q = 4.4 * k, e = 0.9 * k;
  g.beginPath();
  for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]] as const) { const x = tx + sx * q, y = ty + sy * q * 0.72; g.moveTo(x - sx * e, y); g.lineTo(x, y); g.lineTo(x, y - sy * e); }
  // the words stand on the side with room
  const side = tx + q + 200 > w ? -1 : 1, lx = tx + side * q, ly = ty - q * 0.72, wx = lx + side * 32;
  g.moveTo(lx + side * 4, ly - 4); g.lineTo(lx + side * 26, ly - 24); g.lineTo(lx + side * 190, ly - 24); g.stroke(); g.shadowBlur = 0;
  g.textAlign = side > 0 ? "left" : "right"; g.fillStyle = dead ? HOT : TEXT; g.font = "600 15px system-ui, sans-serif";
  const n = r.last, rpm = value(n, 4), hot = value(n, 5);
  if (dead) g.fillText(words.lost, wx, ly - 32);
  else {
    g.fillText(`${words.speed} \u2066${typeof rpm === "number" ? rpm.toFixed(0) : "–"} rpm\u2069`, wx, ly - 32);
    g.fillText(`${words.winding} \u2066${typeof hot === "number" ? hot.toFixed(0) : "–"} °C\u2069`, wx, ly - 6);
  }
  const off = Math.hypot(known[0] - real[0], known[1] - real[1]);
  g.strokeStyle = HOT; g.lineWidth = 1.5; g.beginPath(); g.moveTo(ox, oy); g.lineTo(tx, ty); g.stroke();
  g.textAlign = "left"; g.fillStyle = DIM; g.font = "12px system-ui, sans-serif"; g.fillText(`${words.off} \u2066${off.toFixed(2)}°\u2069`, 14, h - 14);
}

/** A motor on a test stand, side view, 1 unit = 1°. */
function motor(g: CanvasRenderingContext2D, x: number, y: number, k: number, r: Course, clock: number): void {
  const box = (a: number, b: number, w: number, h: number, top: string, low: string) => { const f = g.createLinearGradient(0, y + b * k, 0, y + (b + h) * k); f.addColorStop(0, low); f.addColorStop(0.3, top); f.addColorStop(1, low); g.fillStyle = f; g.fillRect(x + a * k, y + b * k, w * k, h * k); };
  box(-6.5, 5, 13, 1.1, "#5b4630", "#2a1f14"); box(-5.6, 6.1, 1, 3, "#46362a", "#201710"); box(4.6, 6.1, 1, 3, "#46362a", "#201710");
  box(-3.2, 2.6, 0.9, 2.5, "#7a6148", "#33271b"); box(1.2, 2.6, 0.9, 2.5, "#7a6148", "#33271b");
  box(-3.8, -2.7, 6.4, 5.4, "#a88557", "#3a2a18");
  g.strokeStyle = "rgba(20,12,6,.55)"; g.lineWidth = Math.max(1, 0.12 * k); g.beginPath();
  for (let i = 0; i < 7; i++) { g.moveTo(x + (-3.2 + i * 0.75) * k, y - 2.7 * k); g.lineTo(x + (-3.2 + i * 0.75) * k, y + 2.7 * k); }
  g.stroke();
  box(2.6, -0.35, 1.7, 0.7, "#d9bd8e", "#6a5233"); box(4.2, -2.2, 0.8, 4.4, "#c9a066", "#4a3520");
  // the hub turns as fast as the data say, slowed down so that the eye can follow
  const rpm = value(r.last, 4), turn = ((typeof rpm === "number" ? rpm : 0) / 60 / 25) * (clock / 1000) * 2 * Math.PI;
  g.strokeStyle = "rgba(255,214,150,.75)"; g.lineWidth = Math.max(1, 0.14 * k); g.beginPath();
  for (let i = 0; i < 4; i++) { const p = Math.sin(turn + (i * Math.PI) / 2), v = Math.cos(turn + (i * Math.PI) / 2); if (v > 0) { g.moveTo(x + 4.2 * k, y + p * 2 * k); g.lineTo(x + 5 * k, y + p * 2 * k); } }
  g.stroke();
}
