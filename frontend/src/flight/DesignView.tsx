/** Result of a conceptual multirotor design (``flight.design``): mass, margins, motor-out
 * coverage, failure modes and the staged test plan. */
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";

export interface DesignData {
  mass: { closed: boolean; reason?: string; takeoff_kg: number; payload_kg: number; systems_kg: number; battery_kg: number; motors_kg: number; structure_kg: number; hover_electrical_w: number };
  control?: { phase_margin_deg: number; delay_margin_ms: number; bending_to_crossover: number; structure_separated: boolean; note: string };
  energy?: { specific_hover_power_w_kg: number; battery_wh: number };
  thrust?: { max_thrust_per_rotor_n: number; thrust_to_weight: number; disk_loading_n_m2: number; downwash_ms: number; hover_tip_speed_ms: number };
  geometry?: { span_m: number };
  structure?: { material: string; outer_diameter_mm: number; wall_mm: number; limit_stress_mpa: number; tip_deflection_mm: number; first_bending_hz: number };
  redundancy?: { cases: { motors_out: number; combinations: number; hover_with_heading: number; hover_heading_free: number; lost: number[][] }[]; loss_of_hover_per_flight: number; note: string };
  fmea?: { failure: string; effect: string; severity: number; occurrence: number; detection: number; rpn: number; action: string }[];
  test_plan?: { step: number; stage: string; person_on_board: boolean; content: string; limits: string; gate: string }[];
}
const n = (v: number, d = 3) => String(Number(v.toPrecision(d)));

export function DesignView({ d }: { d: DesignData }) {
  const { t } = useI18n();
  const { mass: m, control: c, energy: e, thrust: h, geometry: g, structure: s, redundancy: r } = d;
  if (!m.closed || !c || !e || !h || !g || !s || !r) return <p role="alert" data-testid="fl-open"><bdi>{m.reason}</bdi></p>;
  const parts: [MessageKey, number][] = [["fl.m.payload", m.payload_kg], ["fl.m.structure", m.structure_kg], ["fl.m.battery", m.battery_kg], ["fl.m.motors", m.motors_kg], ["fl.m.systems", m.systems_kg]];
  const top = Math.max(...parts.map((p) => p[1]));
  const tiles: [MessageKey, string][] = [
    ["fl.d.takeoff", `${n(m.takeoff_kg)} kg`], ["fl.d.hover", m.hover_electrical_w >= 1000 ? `${n(m.hover_electrical_w / 1000)} kW` : `${n(m.hover_electrical_w)} W`], ["fl.d.battery", e.battery_wh >= 1000 ? `${n(e.battery_wh / 1000)} kWh` : `${n(e.battery_wh)} Wh`], ["fl.d.span", `${n(g.span_m)} m`],
    ["fl.d.tw", n(h.thrust_to_weight)], ["fl.d.peak", `${n(h.max_thrust_per_rotor_n)} N`], ["fl.d.downwash", `${n(h.downwash_ms)} m/s`], ["fl.d.tip", `${n(h.hover_tip_speed_ms)} m/s`],
    ["fl.d.pm", `${n(c.phase_margin_deg)}°`], ["fl.d.delay", `${n(c.delay_margin_ms)} ms`], ["fl.d.bending", `${n(s.first_bending_hz)} Hz · ×${n(c.bending_to_crossover)}`], ["fl.d.arm", `${n(s.outer_diameter_mm)} × ${n(s.wall_mm)} mm`], ["fl.d.deflection", `${n(s.tip_deflection_mm)} mm`],
  ];
  return (
    <div className="vx-fl-design" data-testid="fl-design">
      <dl className="vx-fl-tiles">{tiles.map(([k, v]) => <div key={k}><dt>{t(k)}</dt><dd><bdi>{v}</bdi></dd></div>)}</dl>
      {!c.structure_separated && <p className="vx-ms-error">{t("fl.d.coupled")}</p>}
      <div className="vx-fl-cols">
        <section>
          <h3>{t("fl.d.mass")}</h3>
          <ul className="vx-fl-bars">{parts.map(([k, v]) => <li key={k}><span>{t(k)}</span><i style={{ inlineSize: `${(100 * v) / top}%` }} /><b>{n(v)} kg</b></li>)}</ul>
        </section>
        <section>
          <h3>{t("fl.d.redundancy")}</h3>
          <table className="vx-fz-table" data-testid="fl-redundancy">
            <thead><tr><th>{t("fl.r.out")}</th><th>{t("fl.r.heading")}</th><th>{t("fl.r.free")}</th><th>{t("fl.r.lost")}</th></tr></thead>
            <tbody>{r.cases.map((x) => <tr key={x.motors_out}><td>{x.motors_out}</td><td>{x.hover_with_heading} / {x.combinations}</td><td>{x.hover_heading_free} / {x.combinations}</td><td>{x.lost.length === 0 ? t("fl.r.none") : <bdi>{x.lost.slice(0, 6).map((l) => l.join("+")).join(", ")}{x.lost.length > 6 && ` … (${x.lost.length})`}</bdi>}</td></tr>)}</tbody>
          </table>
          <p className="vx-ms-dim">{t("fl.r.chance")}: <bdi>{r.loss_of_hover_per_flight.toExponential(1)}</bdi>. <bdi>{r.note}</bdi></p>
        </section>
      </div>
      <h3>{t("fl.d.fmea")}</h3>
      <table className="vx-fz-table" data-testid="fl-fmea">
        <thead><tr><th>{t("fl.f.failure")}</th><th>{t("fl.f.effect")}</th><th title={t("fl.f.sod")}>S·O·D</th><th>RPN</th><th>{t("fl.f.action")}</th></tr></thead>
        <tbody>{d.fmea?.map((f) => <tr key={f.failure}><td>{f.failure}</td><td>{f.effect}</td><td>{f.severity}·{f.occurrence}·{f.detection}</td><td>{f.rpn}</td><td>{f.action}</td></tr>)}</tbody>
      </table>
      <h3>{t("fl.d.plan")}</h3>
      <table className="vx-fz-table" data-testid="fl-plan">
        <thead><tr><th>#</th><th>{t("fl.p.stage")}</th><th>{t("fl.p.person")}</th><th>{t("fl.p.content")}</th><th>{t("fl.p.limits")}</th><th>{t("fl.p.gate")}</th></tr></thead>
        <tbody>{d.test_plan?.map((p) => <tr key={p.step}><td>{p.step}</td><td>{p.stage}</td><td>{t(p.person_on_board ? "fl.yes" : "fl.no")}</td><td>{p.content}</td><td>{p.limits}</td><td>{p.gate}</td></tr>)}</tbody>
      </table>
    </div>
  );
}
