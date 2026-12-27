/**
 * The answer of a run: the values the sources state for the property asked about, drawn on one scale, and the
 * main statements. Every value and statement leads to its page in the paper and to its place in the stored text.
 * The confidence says how well the sources read agree; it comes from the gateway with its reason.
 */
import { useI18n } from "../i18n/I18n";
import type { AnswerView, Figure } from "./api";

const http = (url: string) => (/^https?:\/\//i.test(url) ? url : undefined);
const num = (x: number) => (Math.abs(x) >= 1e5 || (x !== 0 && Math.abs(x) < 1e-3) ? x.toExponential(1) : Number(x.toPrecision(4)).toLocaleString("en"));

/** Round values across the range; decades when the values span more than a factor of 30. */
export function scale(low: number, high: number): { at: (v: number) => number; ticks: number[] } {
  if (low > 0 && high / low > 30) {
    const a = Math.floor(Math.log10(low));
    const b = Math.ceil(Math.log10(high));
    return { at: (v) => (Math.log10(v) - a) / (b - a), ticks: Array.from({ length: b - a + 1 }, (_, i) => 10 ** (a + i)) };
  }
  const span = high - low || Math.abs(high) || 1;
  const raw = span / 4;
  const ten = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((k) => k * ten).find((k) => k >= raw) ?? raw;
  const a = Math.floor((low - 0.05 * span) / step) * step;
  const b = Math.ceil((high + 0.05 * span) / step) * step;
  return { at: (v) => (v - a) / (b - a), ticks: Array.from({ length: Math.round((b - a) / step) + 1 }, (_, i) => a + i * step) };
}

function Values({ figure, onShow }: { figure: Figure; onShow: (evidenceId: string) => void }) {
  const { t } = useI18n();
  const rows = figure.rows.slice(0, 24);
  const s = scale(Math.min(...rows.map((r) => r.low)), Math.max(...rows.map((r) => r.high)));
  const at = (v: number) => 100 * s.at(v);
  return (
    <div className="vx-ra-values" data-testid="answer-values">
      <div className="vx-ra-legend">
        <span><i className="vx-ra-dot" /> {t("rs.a_reported")}</span>
        <span><i className="vx-ra-dot" data-computed /> {t("rs.a_computed")}</span>
        <span><i className="vx-ra-dot" data-out /> {t("rs.a_out")}</span>
        <span><i className="vx-ra-mid" /> {t("rs.a_middle")}</span>
      </div>
      <ul>
        {rows.map((r, i) => {
          const href = http(r.url);
          const where = r.page ? `${r.label}, p. ${r.page}` : r.label;
          // as understood, in the unit of the axis; how the paper writes it is in the tip
          const value = r.low === r.high ? num(r.low) : `${num(r.low)} – ${num(r.high)}`;
          return (
            <li key={`${r.evidence_id}-${i}`} data-out={r.counted ? undefined : ""}>
              <button type="button" className="vx-rs-link" dir="ltr" onClick={() => onShow(r.evidence_id)} title={`${r.written}\n${r.title}\n${r.sentence}`}>
                {value}
              </button>
              <div className="vx-ra-track" dir="ltr" role="img" aria-label={`${where}: ${r.written}`} title={r.sentence}>
                {s.ticks.map((v) => <i key={v} className="vx-ra-grid" style={{ left: `${at(v)}%` }} />)}
                {<i className="vx-ra-mid" style={{ left: `${at(figure.middle)}%` }} />}
                {r.high > r.low && <i className="vx-ra-bar" style={{ left: `${at(r.low)}%`, width: `${at(r.high) - at(r.low)}%` }} />}
                {(r.high > r.low ? [r.low, r.high] : [r.low]).map((v) => (
                  <i key={v} className="vx-ra-dot" data-computed={r.computed ? "" : undefined} data-out={r.counted ? undefined : ""} style={{ left: `${at(v)}%` }} />
                ))}
              </div>
              <span className="vx-ms-dim">{r.conditions.join(", ")}</span>
              {href ? (
                <a href={href} target="_blank" rel="noreferrer noopener" dir="ltr" title={r.title}>{where}</a>
              ) : (
                <span dir="ltr" title={r.title}>{where}</span>
              )}
            </li>
          );
        })}
        <li className="vx-ra-axis" aria-hidden>
          <span />
          <div className="vx-ra-track" dir="ltr">
            {s.ticks.map((v) => <span key={v} style={{ left: `${at(v)}%` }}>{num(v)}</span>)}
          </div>
          <span dir="ltr">{figure.unit}</span>
          <span />
        </li>
      </ul>
      {figure.rows.length > rows.length && <p className="vx-ms-dim">{figure.rows.length - rows.length} {t("rs.a_more")}</p>}
      {figure.apart.map((a) => (
        <p key={a.label} className="vx-ms-dim"><bdi>{a.label}</bdi> {t(a.possible_unit_slip ? "rs.a_slip" : "rs.a_apart")}</p>
      ))}
      <p className="vx-ms-dim">{t("rs.a_note")}</p>
    </div>
  );
}

export function Answer({ answer, onShow }: { answer: AnswerView; onShow: (evidenceId: string) => void }) {
  const { t } = useI18n();
  const f = answer.figure;
  if (!f && !answer.points.length) return <p className="vx-ms-dim" data-testid="research-answer">{t("rs.a_none")}</p>;
  const range = f && (f.low === f.high ? num(f.low) : `${num(f.low)} – ${num(f.high)}`);
  return (
    <section className="vx-ra" data-testid="research-answer">
      {answer.searched_as && <p className="vx-ms-dim">{t("rs.a_searched")} <bdi>{answer.searched_as}</bdi></p>}
      {f && (
        <>
          <p className="vx-ra-head">
            <span dir="ltr">{f.title}</span>
            <strong dir="ltr">{range} {f.unit}</strong>
            <span className="vx-ra-sure" data-level={f.confidence}>{t("rs.a_confidence")}: {t(`rs.a_${f.confidence}`)}</span>
          </p>
          <p className="vx-ms-dim">
            {t("rs.a_middle")} <bdi>{num(f.middle)} {f.unit}</bdi> · {f.sources} {t("rs.a_sources")}{f.calculated ? ` · ${t("rs.a_all_computed")}` : ""} · <bdi>{f.why}</bdi>
          </p>
          <Values figure={f} onShow={onShow} />
        </>
      )}
      {answer.points.length > 0 && (
        <ul className="vx-ra-points">
          {answer.points.map((p) => (
            <li key={p.claim_id}>
              <blockquote dir="auto">{p.statement}</blockquote>
              <span className="vx-ra-sure" data-level={p.confidence} title={p.why}>{t(`rs.a_${p.confidence}`)}</span>{" "}
              <span className="vx-ms-dim"><bdi>{p.why}</bdi></span>{" "}
              {p.citations.map((c) => {
                const where = c.page ? `${c.label}, p. ${c.page}` : c.label;
                const href = http(c.url);
                return (
                  <span key={c.evidence_id} className="vx-ra-cite">
                    {href ? <a href={href} target="_blank" rel="noreferrer noopener" dir="ltr">{where}</a> : <bdi>{where}</bdi>}{" "}
                    <button type="button" className="vx-rs-link" onClick={() => onShow(c.evidence_id)}>{t("rs.show_in_source")}</button>
                  </span>
                );
              })}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
