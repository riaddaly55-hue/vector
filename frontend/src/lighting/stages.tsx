/** Drawings of the light lab: every brightness, ray and temperature comes from the calculation. */
import { useEffect, useRef, type ReactNode } from "react";
import { LineChart } from "../flight/LineChart";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import type { Lamp } from "../render3d/lamps";
import { list, pick, type Data } from "../sensors/spec";
import { plots, sample } from "./spec";

const n3 = (v: number) => String(Number(v.toPrecision(3)));
const WARM = [255, 238, 206] as const;
/** Heat colours from black over orange to white, input 0 to 1. */
export function heat(v: number): [number, number, number] {
  const x = Math.min(1, Math.max(0, v)), c = (a: number, b: number) => Math.round(255 * Math.min(1, Math.max(0, (x - a) / (b - a))));
  return [c(0, 0.45), c(0.2, 0.85), c(0.6, 1.1)];
}

function Picture({ w, h, at, test, label, over }: { w: number; h: number; at: (u: number, v: number) => readonly [number, number, number]; test: string; label: string; over?: (g: CanvasRenderingContext2D) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const g = ref.current?.getContext("2d");
    if (!g) return;
    const im = g.createImageData(w, h);
    for (let j = 0, o = 0; j < h; j++) for (let i = 0; i < w; i++, o += 4) { const [r, gr, b] = at((i + 0.5) / w, (j + 0.5) / h); im.data[o] = r; im.data[o + 1] = gr; im.data[o + 2] = b; im.data[o + 3] = 255; }
    g.putImageData(im, 0, 0);
    g.direction = "ltr"; // numbers and units read the same in Arabic
    over?.(g);
  });
  return <canvas ref={ref} width={w} height={h} role="img" aria-label={label} data-testid={test} />;
}
/** Linear brightness to a screen colour of warm white. */
const shine = (v: number): [number, number, number] => { const s = Math.min(1, Math.max(0, v)) ** (1 / 2.2); return [WARM[0] * s, WARM[1] * s, WARM[2] * s]; };
const figure = (title: string, body: ReactNode, cls = "") => <figure className={cls}><figcaption>{title}</figcaption>{body}</figure>;

export function DiffuserStage({ d }: { d: Data }) {
  const { t } = useI18n(), map = d.map as number[][], bare = d.bare as number[][], cells = 4;
  const view = (g: number[][]) => { const top = Math.max(...g.flat()); return (u: number, v: number) => shine(sample(g, (u * cells) % 1, (v * cells) % 1) / top); };
  return (
    <div className="vx-li-pair" data-testid="li-diffuser">
      {figure(t("li.s.back"), <Picture w={420} h={420} at={view(bare)} test="li-bare" label={t("li.s.back")} />)}
      {figure(t("li.s.front"), <Picture w={420} h={420} at={view(map)} test="li-map" label={t("li.s.front")} />)}
      <p className="vx-ms-dim">{t("li.s.diffuser")}</p>
    </div>
  );
}

export function PlateStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), map = d.map as number[][], top = Math.max(...map.flat()), dots = list(d, "dots"), L = Number(body.length_mm), W = Number(body.width_mm), H = Math.max(120, Math.min(520, (900 * W) / L));
  // printed dots on a square raster: the area of each follows the calculated share
  const step = 16, over = (g: CanvasRenderingContext2D) => {
    g.fillStyle = "#14100b"; g.fillRect(0, 0, 900, H); g.fillStyle = "#fff0cc";
    for (let x = step / 2; x < 900; x += step) for (let y = step / 2; y < H; y += step) { const s = dots[Math.min(dots.length - 1, Math.floor((x / 900) * dots.length))]!; g.beginPath(); g.arc(x, y, Math.min(step * 0.7, step * Math.sqrt(s / Math.PI)), 0, 7); g.fill(); }
  };
  return (
    <div className="vx-li-stack" data-testid="li-plate">
      {figure(t("li.s.plate"), <div className="vx-li-edge" data-both={body.both_sides ? "" : undefined}><Picture w={450} h={Math.round(H / 2)} at={(u, v) => shine(sample(map, u, v) / top)} test="li-map" label={t("li.s.plate")} /></div>)}
      {figure(t("li.s.dots"), <Picture w={900} h={Math.round(H)} at={() => [20, 16, 11]} over={over} test="li-print" label={t("li.s.dots")} />)}
      <p className="vx-ms-dim">{t("li.s.plate2")}</p>
    </div>
  );
}

export function PipeStage({ d }: { d: Data }) {
  const { t } = useI18n(), [cx, cy] = d.centre as [number, number], ro = Number(d.outer_mm), ri = Number(d.radius_mm), a = (Number(d.angle_deg) * Math.PI) / 180, before = Number(d.before_mm), after = Number(d.after_mm), w = Number(d.width_mm);
  const on = (r: number, ang: number): [number, number] => [cx + r * Math.sin(ang), cy - r * Math.cos(ang)], along = ([x, y]: [number, number], s: number): [number, number] => [x + s * Math.cos(a), y + s * Math.sin(a)];
  const o1 = on(ro, a), i1 = on(ri, a), o2 = along(o1, after), i2 = along(i1, after), big = a > Math.PI ? 1 : 0;
  const paths = d.paths as [number, number][][], all = [[0, 0], [0, w], o1, i1, o2, i2, ...paths.flat(), ...(a > Math.PI / 2 ? [on(ro, Math.PI / 2)] : [])] as [number, number][];
  const x0 = Math.min(...all.map((p) => p[0])), x1 = Math.max(...all.map((p) => p[0])), y0 = Math.min(...all.map((p) => p[1])), y1 = Math.max(...all.map((p) => p[1])), m = 0.06 * Math.max(x1 - x0, y1 - y0), px = (x1 - x0 + 2 * m) / 800;
  return (
    <div className="vx-li-stack" data-testid="li-pipe">
      {figure(t("li.s.pipe"), <svg viewBox={`${x0 - m} ${-y1 - m} ${x1 - x0 + 2 * m} ${y1 - y0 + 2 * m}`} role="img" aria-label={t("li.s.pipe")}>
        <g transform="scale(1 -1)">
          <path d={`M 0 0 L ${before} 0 A ${ro} ${ro} 0 ${big} 1 ${o1.join(" ")} L ${o2.join(" ")} L ${i2.join(" ")} L ${i1.join(" ")} A ${ri} ${ri} 0 ${big} 0 ${before} ${w} L 0 ${w} Z`} fill="rgba(220,164,60,.13)" stroke="#dca43c" strokeWidth={1.5 * px} />
          {paths.map((p, i) => <polyline key={i} points={p.map((q) => q.join(",")).join(" ")} fill="none" stroke={["#ff8a3c", "#ffb04a", "#ffd27a"][i % 3]} strokeWidth={1.4 * px} strokeOpacity={0.85} />)}
        </g>
      </svg>)}
      <p className="vx-ms-dim">{t("li.s.pipe2")}</p>
    </div>
  );
}

export function RoomStage({ d }: { d: Data }) {
  const { t } = useI18n(), lux = d.lux as number[][], [L, B] = d.size_m as [number, number], top = Math.max(...lux.flat()), lamps = d.lamps as [number, number, number][], strip = Number(d.strip_m), need = Number(d.needed_lux);
  const W = 900, H = (W * B) / L, over = (g: CanvasRenderingContext2D) => {
    const nx = Math.min(9, Math.max(3, Math.round(L / 0.75))), ny = Math.min(7, Math.max(2, Math.round(B / 0.75)));
    g.strokeStyle = "rgba(255,255,255,.45)"; g.setLineDash([8, 6]); g.strokeRect((strip / L) * W, (strip / B) * H, W * (1 - (2 * strip) / L), H * (1 - (2 * strip) / B)); g.setLineDash([]);
    for (const [x, y] of lamps) { g.beginPath(); g.arc((x / L) * W, (y / B) * H, 9, 0, 7); g.fillStyle = "#fff"; g.fill(); g.lineWidth = 2; g.strokeStyle = "#1a120a"; g.stroke(); }
    g.font = "15px sans-serif"; g.textAlign = "center";
    for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) { const u = (i + 0.5) / nx, v = (j + 0.5) / ny, e = sample(lux, u, v); g.fillStyle = e / top > 0.62 ? "#1a120a" : "#fff0cc"; g.fillText(e.toFixed(0), u * W, v * H + 22); }
  };
  return (
    <div className="vx-li-stack" data-testid="li-room">
      {figure(t("li.s.room"), <Picture w={W} h={Math.round(H)} at={(u, v) => heat(sample(lux, u, v) / top)} over={over} test="li-map" label={t("li.s.room")} />)}
      <div className="vx-li-scale" dir="ltr"><span>0</span><i style={{ background: `linear-gradient(90deg, ${[0, 0.2, 0.4, 0.6, 0.8, 1].map((v) => `rgb(${heat(v).join(",")})`).join(",")})` }}>{need < top && <em style={{ left: `${(100 * need) / top}%` }}><b>{need} lx</b></em>}</i><span>{top.toFixed(0)} lx</span></div>
      <p className="vx-ms-dim">{t("li.s.room2")}</p>
    </div>
  );
}

function Bars({ rows, unit }: { rows: [MessageKey, number][]; unit: string }) {
  const { t } = useI18n(), top = Math.max(...rows.map((r) => r[1]), 1e-9);
  return <ul className="vx-li-bars">{rows.map(([k, v]) => <li key={k}><span>{t(k)}</span><i style={{ width: `${(100 * Math.max(0, v)) / top}%` }} /><b dir="ltr">{n3(v)} {unit}</b></li>)}</ul>;
}

export function CoolingStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), W = Number(body.width_mm), base = Number(body.base_mm), fin = Number(body.fins) > 1 ? Number(body.fin_mm) : 0, thick = Number(body.fin_thick_mm), count = fin ? Number(body.fins) : 0;
  const T = { junction: Number(d.junction_c), solder: Number(d.solder_c), board: Number(d.board_c), sink: Number(d.sink_c), ambient: Number(d.ambient_c) }, hot = Number(d.max_c), leds = Math.min(24, Number(body.count));
  const shade = (c: number) => `rgb(${heat(0.22 + (0.6 * (c - T.ambient)) / Math.max(20, hot - T.ambient)).join(",")})`, k = 620 / W, h = Math.max(3, base * k), y = 70;
  return (
    <div className="vx-li-stack" data-testid="li-cooling">
      {figure(t("li.s.sink"), <svg viewBox={`-90 0 860 ${Math.min(420, y + h + fin * k + 26)}`} role="img" aria-label={t("li.s.sink")}>
        {Array.from({ length: leds }, (_, i) => <rect key={i} x={((i + 0.5) / leds) * 620 - 7} y={y - 22} width={14} height={9} rx={2} fill={shade(T.junction)} />)}
        <rect x={0} y={y - 13} width={620} height={6} fill={shade(T.solder)} /><rect x={0} y={y - 6} width={620} height={4} fill="#5c564f" />
        <rect x={0} y={y} width={620} height={h} fill={shade(T.sink)} />
        {Array.from({ length: count }, (_, i) => <rect key={i} x={(i * (W - thick) * k) / Math.max(1, count - 1)} y={y + h} width={thick * k} height={fin * k} fill={shade(T.sink)} />)}
        <text x={634} y={y - 14}>{T.junction.toFixed(0)} °C</text><text x={634} y={y + h}>{T.sink.toFixed(0)} °C</text><text x={-10} y={y - 14} textAnchor="end">{t("li.k.leds")}</text><text x={-10} y={y + h} textAnchor="end">{t("li.k.sink")}</text>
      </svg>)}
      {figure(t("li.s.chain"), <Bars unit="°C" rows={[["li.k.junction", T.junction], ["li.k.solder", T.solder], ["li.k.board", T.board], ["li.k.sink", T.sink], ["li.k.air", T.ambient], ["li.k.limit", hot]]} />)}
      <p className="vx-ms-dim">{t("li.s.sink2")}</p>
    </div>
  );
}

export function DriverStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), loss = d.losses_w as Record<string, number> | undefined, power = Number(d.string_v) * Number(d.amp), charts = plots("driver", d, t), kind = String(d.kind), n = Number(body.series), many = Math.min(n, 12);
  return (
    <div className="vx-li-stack" data-testid="li-driver">
      {figure(t("li.s.driver"), <svg viewBox="0 0 900 150" role="img" aria-label={t("li.s.driver")} className="vx-li-circuit">
        <path d="M 60 40 H 250 M 410 40 H 480 M 850 40 V 120 H 60 V 95 M 60 65 V 40 M 480 40 H 850" fill="none" stroke="#dca43c" strokeWidth={2} />
        <path d="M 40 66 H 80 M 50 76 H 70 M 40 85 H 80 M 50 95 H 70" stroke="#ffd27a" strokeWidth={3} /><text x={92} y={84}>{n3(Number(body.supply_v))} V</text>
        {kind === "resistor" ? <path d="M 250 40 h 20 l 10 -14 l 20 28 l 20 -28 l 20 28 l 20 -28 l 10 14 h 40" fill="none" stroke="#ff9a3c" strokeWidth={2.5} /> : <rect x={250} y={12} width={160} height={56} rx={6} fill="rgba(255,122,26,.14)" stroke="#ff9a3c" strokeWidth={2} />}
        <text x={330} y={kind === "resistor" ? 84 : 46} textAnchor="middle">{kind === "resistor" ? `${n3(Number(d.ohm))} Ω` : t(`li.o.${kind}` as MessageKey)}</text>
        {Array.from({ length: many }, (_, i) => { const x = 500 + (i * 330) / many; return <g key={i} transform={`translate(${x} 40)`}><path d="M 0 -10 L 17 0 L 0 10 Z M 17 -10 V 10" fill="#ffd27a" stroke="#ffd27a" strokeWidth={2} /><path d="M 8 -15 l 7 -9 m 0 0 l -5 1 m 5 -1 l -1 5" stroke="#ff9a3c" fill="none" strokeWidth={1.5} /></g>; })}
        <text x={665} y={84} textAnchor="middle">{n} × {Number(body.parallel)} · {n3(Number(d.string_v))} V · {n3(1000 * Number(d.amp))} mA</text>
      </svg>)}
      {charts.map((c) => <LineChart key={c.id} title={`${t(c.title)} (${c.unit})`} xLabel={c.x} series={c.series} testId={`li-chart-${c.id}`} />)}
      {figure(t("li.s.power"), <Bars unit="W" rows={[["li.k.toleds", power], ...(loss ? (Object.entries(loss).map(([k, v]) => [`li.k.${k}`, v]) as [MessageKey, number][]) : [["li.k.loss", Number(d.loss_w)] as [MessageKey, number]])]} />)}
    </div>
  );
}

export function LedStage({ d }: { d: Data }) {
  const { t } = useI18n(), rows = d.leds as Record<string, number | string | boolean | string[] | null>[];
  return (
    <div className="vx-sn-lib" data-testid="li-leds"><p>{t("li.s.memory")}</p>
      <table className="vx-fz-table"><thead><tr>{(["led", "colour", "count", "current", "light", "eff", "power", "junction"] as const).map((k) => <th key={k}>{t(`li.t.${k}`)}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={String(r.key)} data-fits={r.fits || undefined}>
          <td>{r.fits ? "✓ " : ""}{String(r.name)}<br /><small>{String(r.maker)}{(r.missing as string[]).length ? ` · ${(r.missing as string[]).map((m) => t(`li.no.${m.replace(" ", "_")}` as MessageKey)).join(", ")}` : ""}</small></td>
          <td dir="ltr">{r.colour ? <i className="vx-li-dot" style={{ background: String(r.colour) }} /> : null}{r.cct ? `${String(r.cct)} K · ${String(r.cri)}` : "—"}</td>
          <td dir="ltr">{String(r.count)} ×</td><td dir="ltr">{n3(Number(r.ma))} mA</td><td dir="ltr">{n3(Number(r.lumen_each))} lm</td><td dir="ltr">{Number(r.lm_per_w).toFixed(0)} lm/W</td><td dir="ltr">{n3(Number(r.watt))} W</td><td dir="ltr">{Number(r.junction_c).toFixed(0)} °C</td>
        </tr>)}</tbody></table></div>
  );
}

function save(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain" })), a = document.createElement("a");
  a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** The calculated lamp as a lamp of the 3D studio. */
export const studioLamp = (d: Data): Partial<Lamp> => ({ kind: "spot", lumen: Math.round(Number(d.lumen)), cct: Number(d.cct) || 4000, beam: Number(d.beam_deg), ...(Number(d.cct) ? {} : { hex: String(d.colour) }) });

export function LampStage({ d, onStudio }: { d: Data; onStudio?: (l: Partial<Lamp>) => void }) {
  const { t } = useI18n(), hex = typeof d.colour === "string" ? d.colour : "#ffd27a", rgb = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as [number, number, number], half = ((Number(d.beam_deg) / 2) * Math.PI) / 180, m = -Math.log(2) / Math.log(Math.cos(half)), far = Number(d.distance_m), flow = d.flow_w as Record<string, number>;
  // a cut through the beam: candela over distance squared, on a logarithmic scale of four decades
  const beam = (u: number, v: number): [number, number, number] => {
    const x = Math.max(0.004, u - 0.05), y = (v - 0.5) * 0.62;
    if (u < 0.05) return [10, 8, 6];
    const c = x / Math.hypot(x, y), e = c ** m / (x * x + y * y), s = u > 0.955 ? Math.min(1, (c ** (m + 3)) ** 0.45) : 0.72 * Math.max(0, Math.min(1, (Math.log10(e) + 1.1) / 3.4)) ** 1.5;
    return [10 + rgb[0] * s * 0.96, 8 + rgb[1] * s * 0.96, 6 + rgb[2] * s * 0.96];
  };
  return (
    <div className="vx-li-stack" data-testid="li-lamp">
      {figure(t("li.s.beam"), <Picture w={900} h={400} at={beam} test="li-map" label={t("li.s.beam")} over={(g) => { g.fillStyle = "#3a332b"; g.beginPath(); g.roundRect(8, 172, 38, 56, 6); g.fill(); g.fillStyle = "#fff0cc"; g.font = "16px sans-serif"; g.textAlign = "right"; g.fillText(`${n3(Number(d.lux))} lx · ${n3(far)} m`, 845, 28); g.fillText(`Ø ${n3(Number(d.spot_m))} m`, 845, 50); }} />)}
      {figure(t("li.s.flow"), <Bars unit="W" rows={[["li.k.light", flow.light!], ["li.k.led_heat", flow.led_heat!], ["li.k.optics", flow.optics!], ["li.k.driver", flow.driver!]]} />)}
      <div className="vx-li-actions">
        {onStudio && <button type="button" className="vx-btn vx-btn--primary" data-testid="li-studio" onClick={() => onStudio(studioLamp(d))}>{t("li.studio")}</button>}
        <button type="button" className="vx-btn" data-testid="li-ies" onClick={() => save("lamp.ies", String(pick(d, "ies")))}>{t("li.ies")}</button>
      </div>
      <p className="vx-ms-dim">{t("li.s.beam2")}</p>
    </div>
  );
}
