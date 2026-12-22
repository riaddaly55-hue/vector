import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { drawConcept, WATERMARK, type RenderSpec } from "./conceptRender";
import { startConceptScene } from "./conceptScene";
import "../missions/missions.css";

/** Fiction-to-feasibility analyzer (Directive #6 M9): 13 steps, five classes, labelled evidence. */

type Evidence = "computed" | "reference" | "assumed" | "input";
interface Value { name: string; value: number; unit: string; evidence: Evidence; ref: string | null; note: string }
interface Step { n: number; title: string; values: Value[]; notes: string[] }
interface Requirement { name: string; need: number | null; available: number; unit: string; ratio: number | null; class: string; basis: string; reason: string | null }
interface Option { name: string; class: string; label: string; summary: string }
interface Reference { key: string; citation: string; doi: string | null }
export interface Analysis {
  concept: string;
  category: string | null;
  category_label: string;
  caveats?: string[];
  /** values worth giving when nothing in the description supports a number */
  asks?: { key: string; label: string; unit: string }[];
  steps: Step[];
  requirements: Requirement[];
  classification: { class: string; label: string };
  best_path: { class: string; label: string; option: string | null };
  options: Option[];
  references: Reference[];
  evidence_counts: Record<string, number>;
  ignored_params: string[];
  render: RenderSpec;
  model?: { name: string; routing: string; matched: string[]; suggestions?: { category: string; label: string }[] };
  disclaimer: string;
}
interface Answer { execution: { status: string; error: unknown }; output: { data: Analysis; text: string } | null }

const CATS = ["power_source", "flight", "protective", "adhesive_fibre", "display"] as const;
/** Well-known concepts with their own short model. */
const LIBRARY = ["cloak", "teleport", "space_elevator", "force_field", "tractor_beam", "flying_car", "brain_interface", "nanobots", "time_machine", "artificial_gravity", "wireless_power", "weather", "assembler", "cryosleep", "hoverboard", "humanoid", "star_collector", "terraforming", "antimatter", "wormhole", "mind_upload", "tube_train"] as const;
const fmt = (n: number | null) => (n === null || !Number.isFinite(n) ? "—" : Math.abs(n) >= 1e5 || (Math.abs(n) < 1e-3 && n !== 0) ? n.toExponential(3) : String(Number(n.toPrecision(4))));
const paramKey = (v: Value) => (v.note.startsWith("parameter ") ? v.note.slice(10) : null);

/** The editable assumptions and inputs of an analysis, keyed by parameter name. */
export function assumptionsOf(a: Analysis): { key: string; label: string; value: number; unit: string; evidence: Evidence }[] {
  return a.steps.flatMap((s) => s.values).flatMap((v) => {
    const key = paramKey(v);
    return key ? [{ key, label: v.name, value: v.value, unit: v.unit, evidence: v.evidence }] : [];
  });
}

function Render({ a }: { a: Analysis }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const flat = useRef<HTMLCanvasElement>(null);
  const [webgl, setWebgl] = useState(true);
  useEffect(() => {
    const c = ref.current;
    const scene = c ? startConceptScene(c, a.render, a.concept) : null;
    if (scene) return () => scene.dispose();
    setWebgl(false);
    const f = flat.current, ctx = f?.getContext?.("2d");
    if (f && ctx) drawConcept(ctx, f.width, f.height, a.render, a.concept, `${a.category_label} · ${a.classification.label}`);
    return undefined;
  }, [a]);
  return (
    <div className="vx-fz-stage" data-testid="fz-render" role="img" aria-label={`${a.concept}: concept render, not an engineering model`}>
      {webgl
        ? <canvas key={a.concept + a.category} ref={ref} width={1280} height={720} className="vx-fz-render" />
        : <canvas ref={flat} width={1280} height={720} className="vx-fz-render" />}
      {webgl && <div className="vx-fz-watermark">{WATERMARK}</div>}
      {webgl && <div className="vx-fz-stage-label">{a.category_label} · {a.classification.label}</div>}
    </div>
  );
}

/** How far each requirement is from the state of the art, on a log scale: shown for concepts that
 * have no illustration of their own. */
export function gapRange(ratios: number[]): { lo: number; hi: number } {
  const e = ratios.map((x) => Math.log10(Math.max(x, 1e-12)));
  return { lo: Math.min(-1, Math.floor(Math.min(...e))), hi: Math.max(1, Math.ceil(Math.max(...e))) };
}

function Gaps({ a }: { a: Analysis }) {
  const { t } = useI18n();
  const rows = a.requirements.filter((q) => q.ratio !== null);
  if (rows.length === 0) return null;
  const { lo, hi } = gapRange(rows.map((q) => q.ratio!));
  const at = (x: number) => (100 * (Math.log10(Math.max(x, 1e-12)) - lo)) / (hi - lo);
  const step = Math.max(1, Math.ceil((hi - lo) / 6));
  const marks = Array.from({ length: hi - lo + 1 }, (_, i) => lo + i).filter((e) => e % step === 0);
  return (
    <figure className="vx-fz-gaps" data-testid="fz-gaps" dir="ltr">
      <figcaption>{t("fz.gaps")}</figcaption>
      {rows.map((q) => (
        <div key={q.name} className="vx-fz-gap" data-class={q.class} title={q.basis}>
          <span><bdi>{q.name}</bdi></span>
          <div><i style={{ left: `${Math.min(at(1), at(q.ratio!))}%`, width: `${Math.max(0.6, Math.abs(at(q.ratio!) - at(1)))}%` }} /><em style={{ left: `${at(1)}%` }} /></div>
          <b>{fmt(q.ratio)}×</b>
        </div>
      ))}
      <div className="vx-fz-gap vx-fz-gap-axis"><span /><div>{marks.map((e) => <small key={e} style={{ left: `${at(10 ** e)}%` }}>{e === 0 ? "1×" : `10${[...String(e)].map((c) => "⁻⁰¹²³⁴⁵⁶⁷⁸⁹"["-0123456789".indexOf(c)]).join("")}`}</small>)}</div><b /></div>
    </figure>
  );
}

export default function FeasibilityWorkspace({ onClose }: { onClose: () => void }) {
  const { t, lang } = useI18n();
  const [concept, setConcept] = useState("");
  const [cat, setCat] = useState<string>("");
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [a, setA] = useState<Analysis | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const run = async (withParams: boolean, category = cat) => {
    if (concept.trim().length < 2 || busy) return;
    setBusy(true);
    setError(null);
    try {
      const params: Record<string, number> = {};
      if (withParams && a) {
        for (const p of assumptionsOf(a)) {
          const v = Number(edits[p.key] ?? p.value);
          if (Number.isFinite(v) && (p.key in edits || p.evidence === "input")) params[p.key] = v;
        }
        for (const p of a.asks ?? []) {
          const v = Number(edits[p.key]);
          if (edits[p.key]?.trim() && Number.isFinite(v)) params[p.key] = v;
        }
      }
      const ans = await api.post<Answer>("/feasibility/analyze", { concept: concept.trim(), category: category || null, params });
      if (!ans.output) throw new Error(String(ans.execution.error ?? ans.execution.status));
      setA(ans.output.data);
      if (!withParams) setEdits({});
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const chip = (c: string, label: string) => <span className="vx-fz-class" data-class={c}>{label}</span>;
  return (
    <section className="vx-ms vx-fz" role="dialog" aria-label={t("fz.title")} data-testid="feasibility" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("fz.title")}</h2>
        <span className="vx-ms-note">{t("fz.tagline")}</span>
        <button type="button" className="vx-ms-x" aria-label={t("fz.close")} onClick={onClose}>×</button>
      </header>

      <aside className="vx-ms-side">
        <h3>{t("fz.concept")}</h3>
        <textarea value={concept} rows={3} maxLength={400} placeholder={t("fz.placeholder")} onChange={(e) => setConcept(e.target.value)} data-testid="fz-concept" />
        <label>
          {t("fz.category")}{" "}
          <select value={cat} onChange={(e) => setCat(e.target.value)} data-testid="fz-category">
            <option value="">{t("fz.auto")}</option>
            {([["fz.group.principles", CATS], ["fz.group.library", LIBRARY]] as const).map(([g, list]) => (
              <optgroup key={g} label={t(g)}>{list.map((c) => <option key={c} value={c}>{t(`fz.cat.${c}`)}</option>)}</optgroup>
            ))}
          </select>
        </label>
        <button type="button" className="vx-btn" disabled={busy || concept.trim().length < 2} onClick={() => void run(false)} data-testid="fz-analyze">
          {busy ? t("fz.analyzing") : t("fz.analyze")}
        </button>
        {error && <p className="vx-ms-error" role="alert">{t("fz.failed")}: {error}</p>}
        {a && (
          <>
            <h3>{t("fz.assumptions")}</h3>
            <table className="vx-fz-table" data-testid="fz-assumptions">
              <tbody>
                {assumptionsOf(a).map((p) => (
                  <tr key={p.key}>
                    <td>{p.label}</td>
                    <td>
                      <input inputMode="decimal" size={8} value={edits[p.key] ?? String(p.value)} aria-label={p.label} data-testid={`fz-param-${p.key}`} onChange={(e) => setEdits((s) => ({ ...s, [p.key]: e.target.value }))} />
                    </td>
                    <td>{p.unit}</td>
                    <td><span className="vx-fz-ev" data-ev={p.evidence}>{t(`fz.ev.${p.evidence}` as MessageKey)}</span></td>
                  </tr>
                ))}
                {(a.asks ?? []).filter((p) => !assumptionsOf(a).some((x) => x.key === p.key)).map((p) => (
                  <tr key={p.key}>
                    <td>{p.label}</td>
                    <td><input inputMode="decimal" size={8} value={edits[p.key] ?? ""} placeholder="?" aria-label={p.label} data-testid={`fz-ask-${p.key}`} onChange={(e) => setEdits((s) => ({ ...s, [p.key]: e.target.value }))} /></td>
                    <td>{p.unit}</td>
                    <td><span className="vx-fz-ev" data-ev="open">{t("fz.ev.open")}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button type="button" className="vx-btn" disabled={busy} onClick={() => void run(true)} data-testid="fz-rerun">{t("fz.rerun")}</button>
            {a.ignored_params.length > 0 && <p className="vx-ms-dim">{t("fz.ignored")}: {a.ignored_params.join(", ")}</p>}
          </>
        )}
      </aside>

      <main className="vx-ms-main vx-fz-main">
        {!a && <p className="vx-ms-dim" data-testid="fz-empty">{t("fz.empty")}</p>}
        {a && (
          <>
            <div className="vx-fz-verdict" data-testid="fz-verdict">
              <div><small>{t("fz.verdict")}</small> {chip(a.classification.class, a.classification.label)}</div>
              <div><small>{t("fz.best")}</small> {chip(a.best_path.class, a.best_path.label)} {a.best_path.option && <span>— {a.best_path.option}</span>}</div>
              {a.model && <div data-testid="fz-model"><small>{t("fz.model")}</small> <strong>{a.model.name}</strong>{a.model.matched.length > 0 && <small className="vx-ms-dim"> ({a.model.matched.join(", ")})</small>}</div>}
              {(a.caveats ?? []).map((c) => <p key={c} className="vx-fz-caveat" data-testid="fz-caveat">⚠ <bdi>{c}</bdi></p>)}
              {(a.model?.suggestions?.length ?? 0) > 0 && (
                <div className="vx-fz-suggest" data-testid="fz-suggest">
                  <span>{t("fz.suggest")}</span>
                  {a.model!.suggestions!.map((s) => (
                    <button key={s.category} type="button" className="vx-btn" disabled={busy} onClick={() => { setCat(s.category); void run(false, s.category); }}>
                      {t(`fz.cat.${s.category}` as MessageKey)}
                    </button>
                  ))}
                </div>
              )}
              <small className="vx-ms-dim">{a.category_label} · {Object.entries(a.evidence_counts).map(([k, v]) => `${v} ${t(`fz.ev.${k}` as MessageKey)}`).join(" · ")}</small>
            </div>
            {(CATS as readonly string[]).includes(a.category ?? "") ? (
              <figure className="vx-fz-figure">
                <Render a={a} />
                <figcaption className="vx-ms-dim">{t("fz.render")}: {t("fz.render_note")}</figcaption>
              </figure>
            ) : <Gaps a={a} />}
            <h3>{t("fz.requirements")}</h3>
            <table className="vx-fz-table" data-testid="fz-requirements">
              <thead><tr><th /><th>{t("fz.need")}</th><th>{t("fz.available")}</th><th>{t("fz.ratio")}</th><th>{t("fz.class")}</th></tr></thead>
              <tbody>
                {a.requirements.map((r) => (
                  <tr key={r.name} title={r.basis}>
                    <td>{r.name}<small className="vx-fz-basis"><bdi>{r.basis}</bdi></small></td>
                    <td>{fmt(r.need)} {r.unit}</td>
                    <td>{fmt(r.available)}</td>
                    <td>{r.ratio === null ? (r.reason ?? "—") : `${fmt(r.ratio)}×`}</td>
                    <td>{chip(r.class, r.class)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <h3>{t("fz.steps")}</h3>
            <ol className="vx-fz-steps" data-testid="fz-steps">
              {a.steps.map((s) => (
                <li key={s.n}>
                  <details open={s.n === 10}>
                    <summary>{s.title}</summary>
                    {s.notes.map((n, i) => <p key={i}>{n}</p>)}
                    {s.values.length > 0 && (
                      <table className="vx-fz-table">
                        <tbody>
                          {s.values.map((v, i) => (
                            <tr key={i} title={v.note}>
                              <td>{v.name}</td>
                              <td>{fmt(v.value)} {v.unit}</td>
                              <td><span className="vx-fz-ev" data-ev={v.evidence}>{t(`fz.ev.${v.evidence}` as MessageKey)}</span>{v.ref ? ` [${v.ref}]` : ""}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </details>
                </li>
              ))}
            </ol>
            <h3>{t("fz.options")}</h3>
            <ul data-testid="fz-options">
              {a.options.map((o) => <li key={o.name}>{chip(o.class, o.label)} <strong>{o.name}</strong>: {o.summary}</li>)}
            </ul>
            <h3>{t("fz.references")}</h3>
            <ol className="vx-fz-refs" data-testid="fz-references">
              {a.references.map((r) => (
                <li key={r.key}>
                  [{r.key}] {r.citation}
                  {r.doi && <> · <a href={`https://doi.org/${r.doi}`} target="_blank" rel="noopener noreferrer">doi:{r.doi}</a></>}
                </li>
              ))}
            </ol>
            <p className="vx-ms-dim">{a.disclaimer}</p>
          </>
        )}
      </main>
    </section>
  );
}
