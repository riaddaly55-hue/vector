/** A machine designed in one go: its model, strength, motion and drawings, the checks with their
 * limits, the steps with every tool that ran, the parts list and the report. */
import { lazy, Suspense, useEffect, useState } from "react";
import { api } from "../api/client";
import { download } from "../forge/AssemblyView";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import type { Run } from "./StudioRun";
import { usePlayback } from "../viewer/usePlayback";
import { viewers } from "../viewer/control";
import "./machine.css";

const AssemblyView = lazy(() => import("../forge/AssemblyView"));
const FeaView = lazy(() => import("../forge/FeaView"));
const MultibodyView = lazy(() => import("../forge/MultibodyView"));
const StudioRun = lazy(() => import("./StudioRun"));
const DrawingView = lazy(() => import("../forge/DrawingView"));

export interface Call { tool: string; status: string; job?: string; text?: string; why?: string }
export interface Stage { key: string; title: string; status: string; text: string; calls: Call[]; file?: string; drawings?: { part: string; job: string }[] }
export interface Check { key: string; what: string; ok: boolean; value: number | null; limit: number | null; unit: string; how: string }
export interface Arm {
  kind?: string; job: string; ok: boolean; mass_kg: number; cost_usd?: number; stages: Stage[]; checks: Check[]; open: string[];
  bom: { item: string; qty: number; what: string; kg: number; usd?: number; how: string }[];
}
export const TABS = ["model", "strength", "motion", "drawings", "steps", "parts"] as const;
export type Tab = (typeof TABS)[number];
/** Units that are words, in Arabic (% and ° are the same). */
const WORDS: Record<string, string> = { overlaps: "تداخل", "mm over the edge": "مم خارج الحافة", rpm: "دورة/دقيقة" };
const word = (unit: string, lang: string) => (lang === "ar" ? WORDS[unit] ?? unit.replace(/^of (\d+)$/, "من $1") : unit);
const say = (v: number | null, unit: string, lang: string) => (v === null ? "—" : `${Number(v.toPrecision(3))}${unit ? ` ${word(unit, lang)}` : ""}`);

/** The last job a tool left in a step. */
export const jobOf = (a: Arm, stage: string, tool: string) => a.stages.find((s) => s.key === stage)?.calls.filter((c) => c.tool === tool && c.job).at(-1)?.job;

export function Checks({ arm }: { arm: Arm }) {
  const { t, lang } = useI18n();
  return (
    <table className="vx-fz-table vx-mc-checks" data-testid="mc-checks">
      <thead><tr><th>{t("mc.t.check")}</th><th>{t("mc.t.value")}</th><th>{t("mc.t.limit")}</th><th /></tr></thead>
      <tbody>{arm.checks.map((c) => <tr key={c.key} data-bad={!c.ok || undefined} title={c.how}>
        <td>{lang === "ar" ? t(`mc.c.${c.key.startsWith("part_") ? "part" : c.key}` as MessageKey) : c.what}</td><td><bdi>{say(c.value, c.unit, lang)}</bdi></td><td><bdi>{say(c.limit, c.unit, lang)}</bdi></td>
        <td>{t(c.ok ? "mc.met" : c.value === null ? "mc.not_checked" : "mc.missed")}</td></tr>)}</tbody>
    </table>
  );
}

export function Steps({ arm }: { arm: Arm }) {
  const { t } = useI18n();
  return (
    <ol className="vx-mc-steps" data-testid="mc-steps">{arm.stages.map((s) => <li key={s.key} data-status={s.status}>
      <h4>{t(`mc.s.${s.key}` as MessageKey)}<small>{t(`mc.st.${s.status}` as MessageKey)}</small></h4><p dir="ltr">{s.text}</p>
      <p className="calls" dir="ltr">{s.calls.map((c, i) => <code key={i} data-bad={c.status !== "completed" || undefined} title={c.text ?? c.why}>{c.tool}</code>)}</p></li>)}</ol>
  );
}

/** The parts list, with prices where the run has them. */
export function Parts({ arm }: { arm: Arm }) {
  const { t } = useI18n();
  const cost = arm.cost_usd !== undefined;
  return (
    <table className="vx-fz-table" data-testid="mc-parts" dir="ltr">
      <thead><tr>{["item", "qty", "what", "kg", ...(cost ? ["usd", "basis"] : ["mass_from"])].map((k) => <th key={k}>{t(`mc.t.${k}` as MessageKey)}</th>)}</tr></thead>
      <tbody>{arm.bom.map((b, i) => <tr key={i}><td>{b.item}</td><td>{b.qty}</td><td>{b.what}</td><td>{!cost && b.qty * b.kg < 0.0005 ? "< 0.001" : (b.qty * b.kg).toFixed(cost ? 2 : 3)}</td>{cost && <td>{Math.round(b.qty * (b.usd ?? 0))}</td>}<td>{b.how}</td></tr>)}
        <tr className="total"><td>{t("mc.t.total")}</td><td /><td /><td>{arm.mass_kg.toFixed(2)}</td>{cost && <td>{Math.round(arm.cost_usd ?? 0)}</td>}<td /></tr></tbody>
    </table>
  );
}

export function ArmView({ data, executionId, checks = true }: { data?: Arm; executionId?: string; checks?: boolean }) {
  const { t } = useI18n();
  const [arm, setArm] = useState<Arm | null>(data ?? null), [tab, setTab] = useState<Tab>("model"), [sheet, setSheet] = useState(0), [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { if (data) setArm(data); }, [data]);
  useEffect(() => {
    if (data || !executionId) return;
    let live = true;
    api.get<{ result: { output: { data: Arm } } | null }>(`/tools/executions/${executionId}`)
      .then((r) => { if (live) { if (r.result) setArm(r.result.output.data); else setProblem(t("mc.gone")); } })
      .catch((e: Error) => live && setProblem(e.message));
    return () => { live = false; };
  }, [data, executionId, t]);
  const [apart, setApart] = useState(0);
  // "play" and "take it apart" work from any tab: the view that does it opens first
  usePlayback((on) => { if (on) setTab("motion"); }, !!arm && arm.kind !== "studio" && !!jobOf(arm, "motion", "forge.multibody"));
  useEffect(() => viewers.register({ explode: (amount) => { setApart(amount); setTab("model"); } }), []);
  if (problem) return <p className="vx-chat-meta" role="alert">{problem}</p>;
  if (!arm) return <p className="vx-chat-meta">{t("mc.loading")}</p>;
  if (arm.kind === "studio") return <Suspense fallback={<p className="vx-chat-meta">{t("mc.loading")}</p>}><StudioRun run={arm as unknown as Run} checks={checks} /></Suspense>;
  const fea = jobOf(arm, "sizing", "forge.fea"), motion = jobOf(arm, "motion", "forge.multibody"), sheets = arm.stages.find((s) => s.key === "workshop")?.drawings ?? [];
  const save = (name: string) => void download(arm.job, name).catch((e: Error) => setProblem(e.message));
  return (
    <div className="vx-mcv" data-testid="mc-arm">
      <div className="vx-mc-tabs" role="tablist">
        {TABS.map((k) => <button key={k} type="button" role="tab" className="vx-btn" aria-selected={tab === k} data-testid={`mc-tab-${k}`} onClick={() => setTab(k)}>{t(`mc.tab.${k}` as MessageKey)}</button>)}
        <span />
        <button type="button" className="vx-btn" data-testid="mc-report" onClick={() => save("report.md")}>{t("mc.report")}</button>
        <button type="button" className="vx-btn" onClick={() => save("parts.csv")}>{t("mc.csv")}</button>
      </div>
      <div className="vx-mc-view" role="tabpanel">
        <Suspense fallback={<p className="vx-chat-meta">{t("mc.loading")}</p>}>
          {tab === "model" && <AssemblyView job={arm.job} apart={apart} />}
          {tab === "strength" && (fea ? <FeaView key={fea} job={fea} lying /> : <p>{t("mc.none")}</p>)}
          {tab === "motion" && (motion ? <MultibodyView key={motion} job={motion} start="xz" /> : <p>{t("mc.none")}</p>)}
          {tab === "drawings" && (sheets[sheet] ? <>
            <div className="vx-mc-tabs">{sheets.map((s, i) => <button key={s.part} type="button" className="vx-btn" aria-pressed={i === sheet} onClick={() => setSheet(i)}>{s.part.replace("_", " ")}</button>)}</div>
            <DrawingView key={sheets[sheet]!.job} job={sheets[sheet]!.job} /></> : <p>{t("mc.none")}</p>)}
        </Suspense>
        {tab === "steps" && <Steps arm={arm} />}
        {tab === "parts" && <Parts arm={arm} />}
      </div>
      {checks && <Checks arm={arm} />}
    </div>
  );
}

const MACHINES: ReadonlySet<string> = new Set(["machine.arm", "machine.studio"]);

/** What is being worked on: the newest tool run, asked for every other second. */
export function Progress() {
  const { t } = useI18n();
  const [seen, setSeen] = useState<string[]>([]), [since] = useState(() => Date.now()), [now, setNow] = useState(since);
  useEffect(() => {
    let live = true;
    const look = async () => {
      try {
        const got = await api.get<{ items: { tool_id: string; status: string; created_at: string }[] }>("/tools/executions?limit=40");
        const start = got.items.findIndex((x) => MACHINES.has(x.tool_id));
        if (live && start >= 0) setSeen(got.items.slice(0, start).reverse().map((x) => `${x.tool_id}${x.status === "completed" ? "" : " …"}`));
      } catch { /* the design goes on without this view */ }
      if (live) setNow(Date.now());
    };
    const timer = window.setInterval(() => void look(), 2000);
    return () => { live = false; window.clearInterval(timer); };
  }, []);
  return (
    <div className="vx-mc-progress" role="status" data-testid="mc-progress">
      <p>{t("mc.working")} <bdi>{Math.round((now - since) / 1000)} s</bdi></p>
      <ol dir="ltr">{seen.map((x, i) => <li key={i} data-on={x.endsWith("…") || undefined}>{x}</li>)}</ol>
    </div>
  );
}

export default ArmView;
