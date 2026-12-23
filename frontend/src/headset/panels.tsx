/** Radio levels over distance, people a headset fits, the display list and the surroundings. */
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { list, pick, type Data } from "../sensors/spec";

const short = (v: number) => String(Number(v.toPrecision(3)));

export function RadioStage({ d }: { d: Data }) {
  const { t } = useI18n(), x = list(d, "curve.d_m"), y = list(d, "curve.dbm"), rates = d.rates as Record<string, number | string | boolean>[], here = Number(d.distance_m);
  const W = 900, H = 420, L = 58, B = 30, lo = Math.min(...rates.map((r) => Number(r.sensitivity_dbm)), y.at(-1)!) - 5, hi = y[0]! + 5, x0 = Math.log10(x[0]!), x1 = Math.log10(x.at(-1)!);
  const px = (v: number) => L + ((Math.log10(v) - x0) / (x1 - x0)) * (W - L - 90), py = (v: number) => 12 + ((hi - v) / (hi - lo)) * (H - B - 12);
  // labels of nearly equal levels move apart
  const tags = [...rates].sort((a, b) => Number(b.sensitivity_dbm) - Number(a.sensitivity_dbm)).reduce<{ r: Data; y: number }[]>((all, r) => [...all, { r, y: Math.max(py(Number(r.sensitivity_dbm)), (all.at(-1)?.y ?? -99) + 13) }], []);
  const steps: number[] = [];
  for (let e = Math.ceil(x0); e <= x1; e++) steps.push(10 ** e);
  return (
    <div className="vx-sn-plots">
      <figure className="vx-fl-chart vx-hs-radio"><figcaption><strong>{t("hs.s.radio")}</strong></figcaption>
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("hs.s.radio")} data-testid="hs-radio">
          {steps.map((v) => <g key={v}><line className="grid" x1={px(v)} x2={px(v)} y1={12} y2={H - B} /><text x={px(v)} y={H - 10} textAnchor="middle">{v >= 1000 ? `${v / 1000} km` : `${v} m`}</text></g>)}
          {[0, -40, -80, -120].filter((v) => v < hi && v > lo).map((v) => <g key={v}><line className="grid" x1={L} x2={W - 90} y1={py(v)} y2={py(v)} /><text x={L - 6} y={py(v) + 4} textAnchor="end">{v} dBm</text></g>)}
          {tags.map(({ r, y: ty }) => <g key={String(r.name)} opacity={r.works ? 1 : 0.45}><line x1={L} x2={W - 90} y1={py(Number(r.sensitivity_dbm))} y2={py(Number(r.sensitivity_dbm))} stroke="#ef792f" strokeWidth={1} strokeDasharray="5 4" /><text x={W - 84} y={ty + 4}>{String(r.name).toUpperCase().replace("_", " ")}</text></g>)}
          <polyline points={x.map((v, i) => `${px(v)},${py(y[i]!)}`).join(" ")} strokeWidth={2.5} />
          <line className="mark" x1={px(here)} x2={px(here)} y1={12} y2={H - B} /><circle cx={px(here)} cy={py(Number(d.received_dbm))} r={6} fill="#ffd27a" /><text className="mark" x={px(here) + 8} y={24}>{here} m</text>
        </svg>
        <p className="vx-ms-dim">{t("hs.s.radio2")}</p>
      </figure>
      <table className="vx-fz-table"><thead><tr><th>{t("hs.r.setting")}</th><th>{t("hs.r.rate")}</th><th>{t("hs.r.margin")}</th><th>{t("hs.r.reach")}</th>{d.link === "lora" && <th>{t("hs.r.air")}</th>}</tr></thead><tbody>{rates.map((r) => <tr key={String(r.name)} data-off={!r.works || undefined}><td>{String(r.name).toUpperCase().replace("_", " ")}</td><td dir="ltr">{Number(r.kbps) >= 1000 ? `${short(Number(r.kbps) / 1000)} Mbit/s` : `${short(Number(r.kbps))} kbit/s`}</td><td dir="ltr">{Number(r.margin_db).toFixed(1)} dB</td><td dir="ltr">{r.beyond ? "> " : ""}{Number(r.range_m).toFixed(0)} m</td>{d.link === "lora" && <td dir="ltr">{Number(r.airtime_ms).toFixed(0)} ms · {(Number(r.duty) * 100).toFixed(2)} %</td>}</tr>)}</tbody></table>
    </div>
  );
}

export const bell = (x: number, m: number, s: number) => Math.exp(-((x - m) ** 2) / (2 * s * s)) / s;

export function FitStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), served = d.ipd_served_mm as [number, number], band = body.circumference_mm as [number, number];
  const load = Number(d.torque_nm), own = Number(d.head_torque_nm), ahead = Number(body.forward_mm);
  const curve = (kind: "ipd" | "circumference", range: [number, number], from: number, to: number) => {
    const W = 560, H = 190, xs = Array.from({ length: 81 }, (_, i) => from + ((to - from) * i) / 80), all = (["men", "women"] as const).map((who) => [who, pick(d, `bodies.${who}.${kind}`) as [number, number]] as const), top = Math.max(...all.map(([, [m, s]]) => bell(m, m, s))), px = (v: number) => ((Math.min(to, Math.max(from, v)) - from) / (to - from)) * W, py = (v: number) => H - 22 - (v / top) * (H - 34);
    return (
      <figure key={kind} className="vx-fl-chart"><figcaption><strong>{t(kind === "ipd" ? "hs.s.ipd" : "hs.s.band")}</strong></figcaption><svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t(kind === "ipd" ? "hs.s.ipd" : "hs.s.band")}>
        <rect x={px(range[0])} width={Math.max(0, px(range[1]) - px(range[0]))} y={0} height={H - 22} fill="rgba(220,164,60,.16)" />
        {all.map(([who, [m, s]], i) => <polyline key={who} data-dashed={i ? "" : undefined} points={xs.map((x) => `${px(x)},${py(bell(x, m, s))}`).join(" ")} />)}
        {Array.from({ length: 6 }, (_, i) => from + ((to - from) * (i + 0.5)) / 6).map((v) => <text key={v} x={px(v)} y={H - 6} textAnchor="middle">{v.toFixed(0)}</text>)}
      </svg></figure>
    );
  };
  return (
    <div className="vx-hs-fit" data-testid="hs-fit">
      <figure><figcaption>{t("hs.s.neck")}</figcaption>
        <svg viewBox="-120 -110 260 230" role="img" aria-label={t("hs.s.neck")}>
          <path d="M -34 100 C -34 62 -40 50 -58 30 C -92 -12 -76 -88 -6 -92 C 58 -94 76 -52 74 -22 L 88 8 L 74 14 L 72 34 C 68 50 48 48 30 48 L 26 100" fill="rgba(140,100,50,.18)" stroke="#a87b3c" strokeWidth={2} />
          <circle cx={0} cy={0} r={4} fill="#fff0cc" /><text x={-8} y={18} textAnchor="end">{t("hs.k.joint")}</text>
          <circle cx={20} cy={-24} r={6} fill="#a87b3c" /><path d="M 20 -18 v 34 m -5 -8 l 5 9 l 5 -9" stroke="#a87b3c" strokeWidth={2} fill="none" />
          <rect x={ahead - 13} y={-34} width={26} height={20} rx={4} fill="rgba(255,122,26,.4)" stroke="#ff9a3c" strokeWidth={2} />
          <path d={`M ${ahead} -14 v ${8 + 60 * Math.min(1.4, load / own)} m -5 -8 l 5 9 l 5 -9`} stroke="#ff9a3c" strokeWidth={3} fill="none" />
        </svg>
        <p className="vx-sn-key"><span><i style={{ background: "#a87b3c" }} />{t("hs.k.head")} {own.toFixed(2)} N·m</span><span><i style={{ background: "#ff9a3c" }} />{t("hs.k.device")} {load.toFixed(2)} N·m</span></p>
      </figure>
      <div>{curve("ipd", served, 50, 78)}{curve("circumference", band, 500, 640)}<p className="vx-sn-key"><span><i style={{ background: "#dca43c" }} />{t("hs.k.men")}</span><span><i style={{ background: "#ef792f" }} />{t("hs.k.women")}</span><span><i style={{ background: "rgba(220,164,60,.3)" }} />{t("hs.k.served")}</span></p></div>
    </div>
  );
}

export function DisplayList({ d }: { d: Data }) {
  const { t } = useI18n(), rows = d.displays as Record<string, unknown>[], no = (v: unknown) => (v ? undefined : "");
  return (
    <div className="vx-sn-lib" data-testid="hs-displays"><p role="note">{t("hs.s.displays")}</p>
      <table><thead><tr><th>{t("hs.d.display")}</th><th>{t("hs.d.pixels")}</th><th>{t("hs.d.lens")}</th><th>{t("hs.d.sharp")}</th><th>{t("hs.d.bright")}</th><th>{t("hs.d.power")}</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={String(r.key)} data-fits={r.fits ? "" : undefined}><td>{r.fits ? "✓ " : ""}<bdi>{String(r.name)}</bdi><br /><small><bdi>{String(r.maker)}</bdi> · {t(`hs.o.${String(r.kind)}` as MessageKey)}{r.note ? <> · <bdi>{String(r.note)}</bdi></> : null}</small></td>
          <td dir="ltr">{(r.pixels as number[]).join(" × ")}<br /><small>{(r.size_mm as number[]).map((v) => v.toFixed(1)).join(" × ")} mm</small></td><td dir="ltr" data-bad={no(r.lens_ok)}>{Number(r.focal_mm).toFixed(0)} mm</td><td dir="ltr" data-bad={no(r.sharp_enough)}>{Number(r.pixels_per_degree).toFixed(0)} px/°</td><td dir="ltr" data-bad={no(r.bright_enough)}>{short(Number(r.nits_at_eye))} cd/m²</td><td dir="ltr">{Number(r.power_mw)} mW</td></tr>)}</tbody></table>
    </div>
  );
}

export function Surroundings({ d }: { d: Data }) {
  const { t } = useI18n(), rows = pick(d, "readings") as { key: string; value: number; unit: string; caution: number; alarm: number; state: string; source: string }[];
  return (
    <ul className="vx-hs-levels" data-testid="hs-levels">{rows.map((r) => {
      // low oxygen is the only reading where less is worse
      const low = r.alarm < r.caution, top = low ? 23 : Math.max(r.alarm * 1.25, r.value * 1.05), from = low ? 16 : 0, at = (v: number) => `${Math.min(100, Math.max(0, ((v - from) / (top - from)) * 100))}%`;
      return <li key={r.key} data-state={r.state}><strong>{t(`hs.f.${r.key}` as MessageKey)}</strong><b><bdi>{short(r.value)} {r.unit}</bdi></b><span className="state">{t(`hs.k.${r.state}` as MessageKey)}</span>
        <div dir="ltr"><i style={{ width: at(r.value) }} />{[r.caution, r.alarm].map((v) => <em key={v} style={{ left: at(v) }}><span>{v}</span></em>)}</div><small dir="ltr">{r.source}</small></li>;
    })}</ul>
  );
}
