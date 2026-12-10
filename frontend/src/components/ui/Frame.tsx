import { useId, useLayoutEffect, useRef, useState } from "react";

/**
 * The V.E.C.T.O.R. frame (docs/design/vector-design-system.md): a hairline outline with chamfered corners
 * and the official accent line, the gold stroke of the home clock bracket that runs down a diagonal into a
 * horizontal and fades out. It is drawn in SVG so that the chamfer edges are stroked as precisely as the
 * straight ones; the host element supplies the glass fill (class `vx-framed`, clipped to the same shape).
 *
 * Pass `w` and `h` when the size is fixed (dashboard panels, sheet windows): the frame is then drawn on
 * the first render. Without them it measures its parent (dialogs that size to their content).
 * In right-to-left layouts the stylesheet mirrors the frame, so the accent stays at the title's start.
 */
export type FrameTone = "panel" | "lit" | "window" | "dialog" | "command";
export type FrameShape = "chamfer" | "hex";

interface FrameProps {
  w?: number;
  h?: number;
  /** chamfer size (chamfer) or depth of the pointed ends (hex), px */
  cut?: number;
  /** length of the accent line after the chamfer (chamfer) or of the top highlight (hex), px */
  accent?: number;
  shape?: FrameShape;
  tone?: FrameTone;
  /** stroke width, px: windows laid out at sheet scale use a thinner stroke because the host scales them up */
  stroke?: number;
}

const f = (v: number) => Math.round(v * 100) / 100;

export function chamferPaths(w: number, h: number, c: number, accent: number, s: number) {
  const o = s / 2;
  const L = Math.max(0, Math.min(accent, w - 2 * c));
  const tail = Math.min(30, w / 6);
  const tick = 7;
  return {
    outline: `M${f(c + o)} ${f(o)}H${f(w - o)}V${f(h - c - o)}L${f(w - c - o)} ${f(h - o)}H${f(o)}V${f(c + o)}Z`,
    accent: `M${f(o)} ${f(c + o + 12)}V${f(c + o)}L${f(c + o)} ${f(o)}H${f(c + o + L)}`,
    tail: `M${f(w - c - o - tail)} ${f(h - o)}H${f(w - c - o)}L${f(w - o)} ${f(h - c - o)}`,
    ticks: `M${f(w - o - tick)} ${f(o)}H${f(w - o)}V${f(o + tick)}M${f(o)} ${f(h - o - tick)}V${f(h - o)}H${f(o + tick)}`,
    gradientEnd: c + o + L,
  };
}

export function hexPaths(w: number, h: number, a: number, accent: number, s: number) {
  const o = s / 2;
  const L = Math.min(accent, w - 2 * a);
  return {
    outline: `M${f(a)} ${f(o)}H${f(w - a)}L${f(w - o)} ${f(h / 2)}L${f(w - a)} ${f(h - o)}H${f(a)}L${f(o)} ${f(h / 2)}Z`,
    top: `M${f(w / 2 - L / 2)} ${f(o)}H${f(w / 2 + L / 2)}`,
    bottom: `M${f(w / 2 - L / 3)} ${f(h - o)}H${f(w / 2 + L / 3)}`,
  };
}

export function Frame({ w, h, cut = 10, accent = 150, shape = "chamfer", tone = "panel", stroke = 1 }: FrameProps) {
  const id = useId().replace(/:/g, "");
  const ref = useRef<SVGSVGElement>(null);
  const [measured, setMeasured] = useState<[number, number] | null>(null);
  const fixed = w !== undefined && h !== undefined;

  useLayoutEffect(() => {
    if (fixed) return;
    const host = ref.current?.parentElement;
    if (!host || typeof ResizeObserver === "undefined") return;
    const read = () => setMeasured([host.offsetWidth, host.offsetHeight]);
    read();
    const ro = new ResizeObserver(read);
    ro.observe(host);
    return () => ro.disconnect();
  }, [fixed]);

  const size: [number, number] | null = fixed ? [w, h] : measured;
  const [W, H] = size ?? [0, 0];
  const ready = W > 2 * cut && H > 2 * cut;

  return (
    <svg ref={ref} className="vx-frame" data-tone={tone} data-shape={shape} width={W || undefined} height={H || undefined} viewBox={ready ? `0 0 ${W} ${H}` : undefined} aria-hidden focusable="false">
      {ready && shape === "chamfer" && <ChamferFrame id={id} p={chamferPaths(W, H, cut, accent, stroke)} stroke={stroke} />}
      {ready && shape === "hex" && <HexFrame id={id} p={hexPaths(W, H, cut, accent, stroke)} w={W} stroke={stroke} />}
    </svg>
  );
}

function ChamferFrame({ id, p, stroke }: { id: string; p: ReturnType<typeof chamferPaths>; stroke: number }) {
  return (
    <>
      <defs>
        <linearGradient id={`${id}a`} gradientUnits="userSpaceOnUse" x1="0" y1="0" x2={p.gradientEnd} y2="0">
          <stop offset="0" className="vx-stop-bright" />
          <stop offset="0.5" className="vx-stop-accent" />
          <stop offset="1" className="vx-stop-clear" />
        </linearGradient>
        <filter id={`${id}g`} x="-10%" y="-50%" width="120%" height="200%">
          <feGaussianBlur stdDeviation={1.6 * stroke} />
        </filter>
      </defs>
      <path className="vx-frame-line" d={p.outline} strokeWidth={stroke} />
      <path className="vx-frame-tick" d={p.ticks} strokeWidth={stroke} />
      <path className="vx-frame-tail" d={p.tail} strokeWidth={stroke} />
      <path className="vx-frame-glow" d={p.accent} stroke={`url(#${id}a)`} strokeWidth={stroke * 3} filter={`url(#${id}g)`} />
      <path className="vx-frame-accent" d={p.accent} stroke={`url(#${id}a)`} strokeWidth={stroke} />
    </>
  );
}

function HexFrame({ id, p, w, stroke }: { id: string; p: ReturnType<typeof hexPaths>; w: number; stroke: number }) {
  return (
    <>
      <defs>
        <linearGradient id={`${id}h`} gradientUnits="userSpaceOnUse" x1="0" y1="0" x2={w} y2="0">
          <stop offset="0.22" className="vx-stop-clear" />
          <stop offset="0.5" className="vx-stop-hot" />
          <stop offset="0.78" className="vx-stop-clear" />
        </linearGradient>
        <filter id={`${id}g`} x="-5%" y="-60%" width="110%" height="220%">
          <feGaussianBlur stdDeviation={3 * stroke} />
        </filter>
      </defs>
      <path className="vx-frame-glow" d={p.outline} strokeWidth={stroke * 2} filter={`url(#${id}g)`} />
      <path className="vx-frame-line" d={p.outline} strokeWidth={stroke} />
      <path className="vx-frame-accent" d={p.top} stroke={`url(#${id}h)`} strokeWidth={stroke * 1.5} />
      <path className="vx-frame-accent vx-frame-accent-low" d={p.bottom} stroke={`url(#${id}h)`} strokeWidth={stroke} />
    </>
  );
}
