/** Distance over time: every reading of every sensor, the real distance and the fused estimate. */
import { useMemo } from "react";
import { ticks } from "../flight/playback";
import { useI18n } from "../i18n/I18n";

interface Track { t: number[]; truth: number[]; fused: number[]; sd: number[]; sensors: { name: string; readings: [number, number][] }[] }
const W = 900, H = 400, L = 44, R = 12, T = 10, B = 26, DOTS = ["#ffd27a", "#ef792f", "#8a6a3a", "#e8a05a", "#c9b48a", "#af5500"];

export function TrackChart({ t: time, truth, fused, sd, sensors }: Track) {
  const { t } = useI18n();
  const plot = useMemo(() => {
    const all = [...truth, ...sensors.flatMap((s) => s.readings.map((r) => r[1]))], y1 = all.reduce((a, b) => Math.max(a, b), 0) * 1.05, x1 = time.at(-1) || 1;
    const px = (x: number) => L + (x / x1) * (W - L - R), py = (y: number) => T + (1 - y / y1) * (H - T - B), pt = (x: number, y: number) => `${px(x).toFixed(1)},${py(y).toFixed(1)}`;
    const kept = time.map((_, i) => i).filter((i) => Number.isFinite(fused[i]!)); // no estimate before the track starts
    return <>
      {ticks(0, y1, 5).map((v) => <g key={`y${v}`}><line className="grid" x1={L} x2={W - R} y1={py(v)} y2={py(v)} /><text x={L - 6} y={py(v) + 4} textAnchor="end">{v}</text></g>)}
      {ticks(0, x1, 8).filter((v) => px(v) < W - R - 20).map((v) => <text key={`x${v}`} x={px(v)} y={H - 8} textAnchor="middle">{v}</text>)}
      <text x={W - R} y={H - 8} textAnchor="end">s</text>
      {sensors.map((s, k) => <g key={s.name} fill={DOTS[k % DOTS.length]} opacity={0.75}>{s.readings.map(([x, y], i) => <circle key={i} cx={px(x)} cy={py(Math.max(0, y))} r={2} />)}</g>)}
      <polygon points={[...kept.map((i) => pt(time[i]!, Math.min(y1, fused[i]! + 2 * sd[i]!))), ...kept.map((i) => pt(time[i]!, Math.max(0, fused[i]! - 2 * sd[i]!))).reverse()].join(" ")} fill="rgba(220,164,60,.25)" />
      <polyline points={kept.map((i) => pt(time[i]!, fused[i]!)).join(" ")} />
      <polyline data-dashed="" points={time.map((x, i) => pt(x, truth[i]!)).join(" ")} />
    </>;
  }, [time, truth, fused, sd, sensors]);
  return (
    <figure className="vx-fl-chart vx-sn-track" data-testid="sn-track">
      <figcaption><strong>{t("sn.c.track")} (m)</strong><span><i />{t("sn.c.fused")} ± 2σ</span><span data-dashed=""><i />{t("sn.c.truth")}</span>{sensors.map((s, k) => <span key={s.name}><i className="dot" style={{ background: DOTS[k % DOTS.length] }} /><bdi>{s.name}</bdi></span>)}</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("sn.c.track")}>{plot}</svg>
    </figure>
  );
}
