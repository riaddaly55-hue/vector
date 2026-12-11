import type { CSSProperties } from "react";
import { useI18n } from "../../i18n/I18n";
import { BRACKET } from "./bracketModel";
import { formatClockDate, formatClockTime } from "./clock";

/**
 * Text of the reference clock, fitted in the browser against `hud-idle-1671x941.webp` (stage px; the
 * reference is the stage at ×1.044375). Roboto matched the glyph shapes better than Inter (correlation 0.859
 * and 0.891 against 0.702 and 0.795). Weight, size, tracking, fill and position were then chosen by the
 * absolute error of the rendered text against the reference (Gaussian σ 0.5 px, so sub-pixel phase does not
 * dominate): Light for the time, Regular for the date, whose strokes are visibly heavier in the reference.
 * `x` is the pen origin and `baseline` the alphabetic baseline. Chromium snaps the baseline to whole device
 * pixels, so each baseline sits mid-way inside the pixel step that matched the reference best.
 * Evidence and the commands: docs/verification/phase-c-day-1.md.
 */
export const CLOCK_TYPE = {
  time: { x: 100.7, baseline: 34.44, size: 28.6, weight: 300, tracking: 0.06, fill: "rgb(244, 244, 244)" },
  date: { x: 100.2, baseline: 56.46, size: 14.4, weight: 400, tracking: 0.04, fill: "rgb(243, 243, 243)" },
} as const;

/** Filter region in stage px: the bracket plus four blur radii on every side. */
const REGION = { x: -40, y: -40, width: 420, height: 160 };

type Pt = readonly [number, number];
type TextSpec = { readonly x: number; readonly baseline: number; readonly size: number; readonly weight: number; readonly fill: string };
type Stops = readonly (readonly [number, string])[];

const segment = (from: Pt, to: Pt, id: string, stops: Stops) => (
  <linearGradient key={id} id={id} gradientUnits="userSpaceOnUse" x1={from[0]} y1={from[1]} x2={to[0]} y2={to[1]}>
    {stops.map(([offset, color]) => (
      <stop key={offset} offset={offset} stopColor={color} />
    ))}
  </linearGradient>
);

/** The accent bracket: three additive layers (glow, soft, core) along a diagonal and a horizontal. */
function Bracket() {
  const d = BRACKET.diagonal;
  const h = BRACKET.horizontal;
  const add: CSSProperties = { mixBlendMode: "plus-lighter" };
  return (
    <g className="vx-bracket">
      <defs>
        {BRACKET.layers.flatMap((l) => [
          segment(d.from, d.to, `vx-br-${l.id}-d`, l.diagonal),
          segment(h.from, h.to, `vx-br-${l.id}-h`, l.horizontal),
        ])}
        {BRACKET.layers
          .filter((l) => l.blur > 0)
          .map((l) => (
            // blur in sRGB values, as the bracket was fitted (SVG filters default to linearRGB)
            <filter key={l.id} id={`vx-br-blur-${l.id}`} filterUnits="userSpaceOnUse" colorInterpolationFilters="sRGB" {...REGION}>
              <feGaussianBlur stdDeviation={l.blur} />
            </filter>
          ))}
      </defs>
      {BRACKET.layers.map((l) => (
        <g key={l.id} data-layer={l.id} style={add} filter={l.blur > 0 ? `url(#vx-br-blur-${l.id})` : undefined}>
          <line
            x1={d.from[0]} y1={d.from[1]} x2={d.to[0]} y2={d.to[1]}
            transform={`translate(${l.offsetDiagonal[0]} ${l.offsetDiagonal[1]})`}
            stroke={`url(#vx-br-${l.id}-d)`} strokeWidth={l.width} strokeLinecap="round"
          />
          <line
            x1={h.from[0]} y1={h.from[1]} x2={h.to[0]} y2={h.to[1]}
            transform={`translate(${l.offsetHorizontal[0]} ${l.offsetHorizontal[1]})`}
            stroke={`url(#vx-br-${l.id}-h)`} strokeWidth={l.width} strokeLinecap="round"
          />
        </g>
      ))}
    </g>
  );
}

/**
 * The home screen's clock widget, as in the official reference: time, date and the orange accent bracket
 * at the top-left. In Arabic the whole widget mirrors to the top-right; digits stay Latin (owner decision).
 */
export function ClockWidget({ now }: { now: Date }) {
  const { lang, dir } = useI18n();
  const rtl = dir === "rtl";
  const time = formatClockTime(now);
  const date = formatClockDate(now, lang);
  const x = (v: number) => (rtl ? 1600 - v : v);
  const text = (t: TextSpec, tracking: number): CSSProperties => ({
    fontSize: t.size,
    fontWeight: t.weight,
    letterSpacing: `${tracking}em`,
    fill: t.fill,
  });
  return (
    <div className="vx-clock-widget" data-testid="home-clock">
      <svg width={1600} height={120} viewBox="0 0 1600 120" aria-hidden>
        <g transform={rtl ? "matrix(-1 0 0 1 1600 0)" : undefined}>
          <g data-motion="text" data-motion-from="top" data-motion-order="0">
            <Bracket />
          </g>
        </g>
        <text
          className="vx-home-time"
          data-motion="text"
          data-motion-from="start"
          data-motion-order="1"
          x={x(CLOCK_TYPE.time.x)}
          y={CLOCK_TYPE.time.baseline}
          textAnchor={rtl ? "end" : "start"}
          direction="ltr"
          style={text(CLOCK_TYPE.time, CLOCK_TYPE.time.tracking)}
        >
          {time}
        </text>
        <text
          className="vx-home-date"
          data-motion="text"
          data-motion-from="start"
          data-motion-order="2"
          x={x(CLOCK_TYPE.date.x)}
          y={CLOCK_TYPE.date.baseline}
          textAnchor="start"
          direction={rtl ? "rtl" : "ltr"}
          // Arabic is cursive: letter-spacing would break the joins
          style={text(CLOCK_TYPE.date, rtl ? 0 : CLOCK_TYPE.date.tracking)}
        >
          {date}
        </text>
      </svg>
      <time className="vx-sr" dateTime={now.toISOString()}>
        {date} {time}
      </time>
    </div>
  );
}
