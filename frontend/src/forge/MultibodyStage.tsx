import { useMemo } from "react";
import { fitter, seriesPath, shapes, type Box2, type GeomInfo, type Plane } from "./multibodyMath";

/** One posed frame of a multibody model, drawn on a plane (gold links, orange joints/bobs, on black). */
export function MultibodyStage({
  geoms,
  frame,
  plane,
  bounds,
  label,
  width = 480,
  height = 300,
}: {
  geoms: GeomInfo[];
  frame: number[];
  plane: Plane;
  bounds: Box2;
  label: string;
  width?: number;
  height?: number;
}) {
  const fit = useMemo(() => fitter(bounds, width, height), [bounds, width, height]);
  const drawn = shapes(geoms, frame, plane);
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="vx-mb-stage" data-testid="mb-stage" role="img" aria-label={label}>
      <line x1={fit.sx(0)} y1={0} x2={fit.sx(0)} y2={height} className="vx-mb-axis" />
      <line x1={0} y1={fit.sy(0)} x2={width} y2={fit.sy(0)} className="vx-mb-axis" />
      {drawn.map((s) =>
        s.kind === "seg" ? (
          <line
            key={s.geom}
            x1={fit.sx(s.pts[0]![0])}
            y1={fit.sy(s.pts[0]![1])}
            x2={fit.sx(s.pts[1]![0])}
            y2={fit.sy(s.pts[1]![1])}
            strokeWidth={Math.max(2, 2 * s.r * fit.scale)}
            className="vx-mb-link"
            data-testid="mb-shape"
          />
        ) : s.kind === "circle" ? (
          <circle key={s.geom} cx={fit.sx(s.pts[0]![0])} cy={fit.sy(s.pts[0]![1])} r={Math.max(3, s.r * fit.scale)} className="vx-mb-bob" data-testid="mb-shape" />
        ) : (
          <polygon key={s.geom} points={s.pts.map(([x, y]) => `${fit.sx(x).toFixed(1)},${fit.sy(y).toFixed(1)}`).join(" ")} className="vx-mb-box" data-testid="mb-shape" />
        ),
      )}
    </svg>
  );
}

/** A small line chart of one series (time on x). */
export function MultibodyChart({ t, y, label, cursor, width = 300, height = 80 }: { t: number[]; y: number[]; label: string; cursor?: number; width?: number; height?: number }) {
  const p = seriesPath(t, y, width, height);
  if (!p.points) return null;
  const t0 = t[0] ?? 0, t1 = t[t.length - 1] ?? 1;
  const cx = cursor !== undefined && t1 > t0 ? ((cursor - t0) / (t1 - t0)) * width : null;
  return (
    <figure className="vx-mb-chart">
      <svg viewBox={`-2 -2 ${width + 4} ${height + 4}`} data-testid="mb-chart" role="img" aria-label={label}>
        <polyline points={p.points} fill="none" className="vx-mb-trace" />
        {cx !== null && <line x1={cx} x2={cx} y1={0} y2={height} className="vx-mb-cursor" />}
      </svg>
      <figcaption className="vx-chat-meta">
        {label}: {Number(p.min.toPrecision(4))} … {Number(p.max.toPrecision(4))}
      </figcaption>
    </figure>
  );
}

