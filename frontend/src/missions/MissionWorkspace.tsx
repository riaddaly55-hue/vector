/**
 * The missions workspace (Mission Engine v0).
 *
 * It shows a mission as the backend records it: the steps in dependency columns with their owning agent,
 * tool, Guardian decision and status; the acceptance checks and the cross-checks between engines; and the
 * generated report. Starting, approving, denying and cancelling are REST calls; Guardian decides every tool
 * call on the backend, so nothing here can run a step by itself. While a mission is active the view polls.
 *
 * Dynamic planning (Wave 1): "Plan with the model" asks the Planning agent — a language model reached through
 * the Model Router — to propose a plan, which the backend validates before storing. The planning job is shown
 * live: each model call (stage, model, latency, tokens), plans rejected for repair, and Guardian's request
 * for approval before an agent calls a model.
 */
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { ApiError, api } from "../api/client";
import { planFromReport } from "../chat/plan";
import { forgetMemory } from "../chat/planActions";
import { PlanCard } from "../components/chat/PlanCard";
import { useI18n } from "../i18n/I18n";
import { messages as table, type MessageKey } from "../i18n/messages";
import { motion } from "../motion/controller";
import { ACTIVE, PLANNING, depths, missionsApi } from "./api";
import type { CheckResult, Handoff, Mission, MissionBrief, MissionStep, ModelApproval, PlanJob, PlanTrace } from "./types";

/** the gear-train investigation run as a team of specialists with verification gates */
const TEAM_TEMPLATE = "gear_train_team";
import "./missions.css";

/** A durable plan run as listed by GET /core/plans (backend core/planruns.py). */
interface PlanRunBrief {
  id: string;
  objective: string;
  status: string;
  progress: { done: number; total: number };
  report: Record<string, unknown>;
}

export interface MissionWorkspaceProps {
  missionId: string | null;
  /** a planning job to follow (a mission requested in the conversation while a model is configured) */
  planId?: string | null;
  onClose: () => void;
  onOpenModeling?: (sceneId: string) => void;
  /** poll interval while a mission is active (ms) */
  pollMs?: number;
}

/** An error as the user should read it: a mission that needs a value asks for it, naming what is missing. */
export const explain = (e: unknown): string => {
  if (e instanceof ApiError && e.detail && typeof e.detail.question === "string") {
    const missing = Array.isArray(e.detail.missing) ? ` (${(e.detail.missing as unknown[]).join(", ")})` : "";
    return `${e.detail.question}${missing}`;
  }
  return e instanceof Error ? e.message : String(e);
};

const fmt = (v: unknown): string => {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toPrecision(6).replace(/\.?0+$/, "");
  if (typeof v === "string") return v;
  return JSON.stringify(v);
};

function Calls({ trace, label }: { trace: PlanTrace; label: string }) {
  // a templated mission carries an empty planning record ({}): no model calls to show
  if (!trace?.calls?.length) return null;
  return (
    <div className="vx-ms-calls" data-testid="model-calls">
      <h4>{label}</h4>
      <ol>
        {trace.calls.map((c, i) => (
          <li key={i} data-parsed={String(c.parsed)}>
            <b>{c.stage}</b> · {c.actor} · <code>{c.provider}/{c.model}</code> · {(c.latency_ms / 1000).toFixed(1)} s ·{" "}
            {c.input_tokens ?? "?"}→{c.output_tokens ?? "?"} tok{c.cost_usd === 0 ? " · $0 (local)" : ""}
          </li>
        ))}
      </ol>
      <p className="vx-ms-dim">
        {(trace.model_latency_ms / 1000).toFixed(1)} s · {trace.input_tokens}→{trace.output_tokens} tok
      </p>
    </div>
  );
}

function ModelAsk({ ask, busy, onDecide, label }: {
  ask: ModelApproval; busy: boolean; onDecide: (ok: boolean) => void; label: string;
}) {
  const { t } = useI18n();
  return (
    <div className="vx-ms-approval" role="alert" data-testid="model-approval">
      <strong>{label}</strong>
      <div className="vx-ms-ask">
        <span>
          {ask.actor} · <code>{ask.what}</code>
        </span>
        <button type="button" className="vx-ms-primary" data-testid="approve-model" disabled={busy} onClick={() => onDecide(true)}>
          {t("ms.approve")}
        </button>
        <button type="button" data-testid="deny-model" disabled={busy} onClick={() => onDecide(false)}>
          {t("ms.deny")}
        </button>
      </div>
    </div>
  );
}

function Checks({ items, label }: { items: CheckResult[]; label: string }) {
  if (!items.length) return null;
  return (
    <div className="vx-ms-checks">
      <h4>{label}</h4>
      <ul>
        {items.map((c) => (
          <li key={c.id} data-status={c.status} data-testid={`check-${c.id}`}>
            <span className="vx-ms-mark" aria-hidden>{c.status === "passed" ? "✓" : c.status === "failed" ? "✗" : "?"}</span>
            <span className="vx-ms-cdesc">{c.description}</span>
            <span className="vx-ms-cval">
              {fmt(c.observed)} <span className="vx-ms-vs">vs</span> {fmt(c.expected)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function MissionWorkspace({ missionId, planId = null, onClose, onOpenModeling, pollMs = 600 }: MissionWorkspaceProps) {
  const { t, lang } = useI18n();
  const [id, setId] = useState<string | null>(missionId);
  const [mission, setMission] = useState<Mission | null>(null);
  const [recent, setRecent] = useState<MissionBrief[]>([]);
  const [objective, setObjective] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<PlanJob | null>(null);
  const [jobId, setJobId] = useState<string | null>(planId);
  const [modelReady, setModelReady] = useState(false);
  const [team, setTeam] = useState(false);
  const st = (s: string) => {
    const key = `ms.st.${s}`;
    return key in table.en ? t(key as MessageKey) : s.replace(/_/g, " ");
  };

  useEffect(() => setId(missionId), [missionId]);
  useEffect(() => setJobId(planId), [planId]);
  useEffect(() => {
    void missionsApi.planner().then((r) => setModelReady(r.model_available), () => setModelReady(false));
  }, []);
  // follow a planning job until it settles; a validated plan opens as its mission
  useEffect(() => {
    if (!jobId) return;
    let stop = false;
    const tick = async () => {
      try {
        const j = await missionsApi.planJob(jobId);
        if (stop) return;
        setJob(j);
        if (j.mission_id) setId(j.mission_id);
        if (!PLANNING.has(j.status)) {
          stop = true;
          refreshList();
        }
      } catch (e) {
        setError(explain(e));
        stop = true;
      }
    };
    void tick();
    const h = setInterval(() => !stop && void tick(), pollMs);
    return () => {
      stop = true;
      clearInterval(h);
    };
  }, [jobId, pollMs]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    motion.emit({ type: "workspace.open", id: "missions" });
    return () => {
      motion.emit({ type: "workspace.close", id: "missions" });
    };
  }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      e.preventDefault();
      onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const refreshList = useCallback(() => {
    void missionsApi.list().then((r) => setRecent(r.items), () => undefined);
  }, []);
  useEffect(refreshList, [refreshList]);

  // model-planned engine missions started from chat (durable plan runs, GET /core/plans)
  const [planRuns, setPlanRuns] = useState<PlanRunBrief[]>([]);
  const [openRun, setOpenRun] = useState<string | null>(null);
  const refreshRuns = useCallback(() => {
    void api.get<{ items: PlanRunBrief[] }>("/core/plans?limit=20").then((r) => setPlanRuns(r.items), () => undefined);
  }, []);
  // verified plan results kept in project memory (context for later plans, never evidence)
  const [remembered, setRemembered] = useState<{ id: string; content: string; updated_at?: string }[]>([]);
  const refreshMemory = useCallback(() => {
    void api
      .get<{ items: { id: string; content: string; updated_at?: string }[] }>("/memory?rule=plan_result&all_projects=true&status=active&limit=20")
      .then((r) => setRemembered(r.items), () => undefined);
  }, []);
  useEffect(() => {
    refreshRuns();
    refreshMemory();
    const timer = window.setInterval(() => {
      refreshRuns();
      refreshMemory();
    }, 4000);
    return () => window.clearInterval(timer);
  }, [refreshRuns, refreshMemory]);
  const forget = async (id: string) => {
    try {
      await forgetMemory(id);
    } finally {
      refreshMemory();
    }
  };

  const load = useCallback(async (mid: string) => {
    try {
      setMission(await missionsApi.get(mid));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);
  useEffect(() => {
    if (id) void load(id);
    else setMission(null);
  }, [id, load]);

  // poll while the mission is active; stop as soon as it settles
  const active = !!mission && (mission.running || ACTIVE.has(mission.status));
  useEffect(() => {
    if (!active || !id) return;
    const h = setInterval(() => void load(id), pollMs);
    return () => clearInterval(h);
  }, [active, id, load, pollMs]);
  // keep the recent list's status in step with the open mission
  useEffect(() => {
    if (mission) refreshList();
  }, [mission?.status, refreshList]); // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (fn: () => Promise<Mission>) => {
    setBusy(true);
    try {
      const m = await fn();
      setMission(m);
      setId(m.id);
      setError(null);
      refreshList();
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  };
  const planWithModel = async () => {
    const text = objective.trim();
    if (!text) return;
    setBusy(true);
    try {
      const j = await missionsApi.plan(text, false);
      setJob(j);
      setJobId(j.id);
      setId(null);
      setError(null);
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  };
  const decideModel = async (approvalId: string, ok: boolean) => {
    setBusy(true);
    try {
      await missionsApi.decideModel(approvalId, ok);
      setError(null);
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  };
  const submit = (start: boolean) => (e?: FormEvent) => {
    e?.preventDefault();
    const text = objective.trim();
    if (!text) return;
    void act(() => (team ? missionsApi.create(text, start, TEAM_TEMPLATE) : missionsApi.create(text, start)));
  };

  const columns = useMemo(() => {
    if (!mission) return [] as MissionStep[][];
    const d = depths(mission.steps);
    const cols: MissionStep[][] = [];
    for (const s of mission.steps) (cols[d[s.id] ?? 0] ??= []).push(s);
    return cols.filter(Boolean);
  }, [mission]);
  const waiting = mission?.steps.filter((s) => s.status === "awaiting_approval") ?? [];
  const agents = mission?.outcome?.agents ?? [];
  const handIn = useMemo(() => {
    const out: Record<string, Handoff[]> = {};
    for (const h of mission?.handoffs ?? []) (out[h.to_step] ??= []).push(h);
    return out;
  }, [mission]);
  const sceneId = mission?.steps.map((s) => s.artifacts?.scene_id).find(Boolean);
  const v = mission?.verification ?? {};

  return (
    <section className="vx-ms" role="dialog" aria-label={t("ms.title")} data-testid="missions" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("ms.title")}</h2>
        {mission && (
          <>
            <span className="vx-ms-name">{mission.title}</span>
            <span className="vx-ms-status" data-status={mission.status} data-testid="mission-status">
              {st(mission.status)}
            </span>
            <span className="vx-ms-digest" title={t("ms.digest")}>{mission.digest.slice(0, 12)}</span>
          </>
        )}
        <span className="vx-ms-note">{t("ms.note")}</span>
        <button type="button" className="vx-ms-x" onClick={onClose} aria-label={t("ms.close")}>×</button>
      </header>

      <aside className="vx-ms-side">
        <form className="vx-ms-form" onSubmit={submit(true)}>
          <label htmlFor="vx-ms-objective">{t("ms.objective")}</label>
          <textarea
            id="vx-ms-objective"
            data-testid="mission-objective"
            rows={4}
            value={objective}
            placeholder={t("ms.placeholder")}
            onChange={(e) => setObjective(e.target.value)}
          />
          <label className="vx-ms-check">
            <input type="checkbox" data-testid="mission-team" checked={team} onChange={(e) => setTeam(e.target.checked)} />
            {t("ms.team")}
          </label>
          <div className="vx-ms-row">
            <button type="button" disabled={busy || !objective.trim()} onClick={() => submit(false)()}>{t("ms.compile")}</button>
            {modelReady && (
              <button type="button" className="vx-ms-primary" data-testid="mission-plan" disabled={busy || !objective.trim()}
                onClick={() => void planWithModel()}>
                {t("ms.plan")}
              </button>
            )}
            <button type="submit" className="vx-ms-primary" data-testid="mission-start" disabled={busy || !objective.trim()}>
              {t("ms.start")}
            </button>
          </div>
        </form>
        {!modelReady && <p className="vx-ms-dim">{t("ms.no_model")}</p>}
        {error && <p className="vx-ms-error" role="alert">{error}</p>}
        <h3>{t("ms.recent")}</h3>
        {recent.length === 0 ? (
          <p className="vx-ms-dim">{t("ms.none")}</p>
        ) : (
          <ul className="vx-ms-recent">
            {recent.map((r) => (
              <li key={r.id}>
                <button type="button" aria-current={r.id === id} onClick={() => setId(r.id)}>
                  <span>{r.title}</span>
                  <span className="vx-ms-pill" data-status={r.status}>{st(r.status)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        <h3>{t("ms.plans")}</h3>
        {planRuns.length === 0 ? (
          <p className="vx-ms-dim">{t("ms.plans_none")}</p>
        ) : (
          <ul className="vx-ms-recent" data-testid="plan-runs">
            {planRuns.map((r) => (
              <li key={r.id} data-testid="plan-run" data-status={r.status}>
                <button type="button" aria-expanded={openRun === r.id} onClick={() => setOpenRun(openRun === r.id ? null : r.id)}>
                  <span dir="auto">{r.objective.slice(0, 90)}</span>
                  <span className="vx-ms-pill" data-status={r.status}>
                    {st(r.status)} · {r.progress.done}/{r.progress.total}
                  </span>
                </button>
                {openRun === r.id && <PlanCard plan={planFromReport(r.report, r.id, r.status)} onChanged={refreshRuns} />}
              </li>
            ))}
          </ul>
        )}
        <h3>{t("ms.remembered")}</h3>
        <p className="vx-ms-dim">{t("ms.remembered_note")}</p>
        {remembered.length === 0 ? (
          <p className="vx-ms-dim">{t("ms.remembered_none")}</p>
        ) : (
          <ul className="vx-ms-recent" data-testid="remembered">
            {remembered.map((m) => (
              <li key={m.id} data-testid="remembered-item" data-memory={m.id}>
                <span dir="auto">{m.content.slice(0, 200)}</span>{" "}
                <button type="button" className="vx-btn" data-testid="remembered-forget" onClick={() => void forget(m.id)}>
                  {t("plan.forget")}
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <main className="vx-ms-main">
        {job && (!mission || PLANNING.has(job.status) || job.mission_id !== mission.id) && (
          <div className="vx-ms-planning" data-testid="mission-planning" data-status={job.status}>
            <h3>
              {t("ms.planning")} <span className="vx-ms-pill" data-status={job.status}>{t(`ms.plan.${job.status}` as MessageKey)}</span>
            </h3>
            <p className="vx-ms-objective">“{job.objective}”</p>
            <p className="vx-ms-dim">{t("ms.planning_note")}</p>
            {job.approval && (
              <ModelAsk ask={job.approval} busy={busy} label={t("ms.model_ask")}
                onDecide={(ok) => void decideModel(job.approval!.approval_id, ok)} />
            )}
            {job.error && (
              <p className="vx-ms-err" role="alert" data-testid="planning-error">
                {job.error.question || job.error.message}
                {job.error.missing?.length ? ` (${job.error.missing.join(", ")})` : ""}
              </p>
            )}
            {job.error?.errors?.length ? (
              <ul className="vx-ms-list">{job.error.errors.map((e) => <li key={e}>{e}</li>)}</ul>
            ) : null}
            <Calls trace={job.trace} label={t("ms.model_calls")} />
            {job.trace.rejected_attempts.length > 0 && (
              <details className="vx-ms-rejected">
                <summary>{t("ms.rejected")} ({job.trace.rejected_attempts.length})</summary>
                <ol>
                  {job.trace.rejected_attempts.map((errs, i) => (
                    <li key={i}><ul className="vx-ms-list">{errs.map((e) => <li key={e}>{e}</li>)}</ul></li>
                  ))}
                </ol>
              </details>
            )}
          </div>
        )}
        {mission ? (
          <>
            <p className="vx-ms-objective">
              “{mission.objective}”{mission.origin === "dynamic" && <span className="vx-ms-pill" data-status="dynamic"> {t("ms.dynamic")}</span>}
            </p>
            <p className="vx-ms-dim" data-testid="mission-origin">
              {t(mission.origin === "dynamic" ? "ms.origin.dynamic" : "ms.origin.template")}
            </p>
            {mission.outcome?.pending_approval && (
              <ModelAsk ask={mission.outcome.pending_approval} busy={busy} label={t("ms.model_ask")}
                onDecide={(ok) => void decideModel(mission.outcome!.pending_approval!.approval_id, ok)} />
            )}
            {waiting.length > 0 && (
              <div className="vx-ms-approval" role="alert" data-testid="mission-approval">
                <strong>{t("ms.approval")}</strong>
                {waiting.map((s) => (
                  <div key={s.id} className="vx-ms-ask">
                    <span>
                      {s.id} · {s.title} — <code>{s.tool_id}</code> ({s.owner}) · {s.decision.rule || s.decision.verdict}
                      {s.decision.reason ? `: ${s.decision.reason}` : ""}
                    </span>
                    <button type="button" className="vx-ms-primary" data-testid={`approve-${s.id}`} disabled={busy}
                      onClick={() => void act(() => missionsApi.decide(mission.id, [s.id], []))}>{t("ms.approve")}</button>
                    <button type="button" data-testid={`deny-${s.id}`} disabled={busy}
                      onClick={() => void act(() => missionsApi.decide(mission.id, [], [s.id]))}>{t("ms.deny")}</button>
                  </div>
                ))}
              </div>
            )}
            <h3>{t("ms.steps")}</h3>
            <div className="vx-ms-graph" data-testid="mission-graph">
              {columns.map((col, i) => (
                <div className="vx-ms-col" key={i}>
                  {col.map((s) => (
                    <article key={s.id} className="vx-ms-step" data-status={s.status} data-testid={`step-${s.id}`}>
                      <header>
                        <b>{s.id}</b> <span>{s.title}</span>
                        <span className="vx-ms-pill" data-status={s.status}>{st(s.status)}</span>
                      </header>
                      <dl>
                        <dt>{t("ms.agent")}</dt>
                        <dd>{s.owner === "user" ? t("ms.user") : s.owner}</dd>
                        <dt>{t("ms.tool")}</dt>
                        <dd><code>{s.tool_id}</code></dd>
                        <dt>{t("ms.guardian")}</dt>
                        <dd>{s.decision.verdict ? `${s.decision.verdict}${s.decision.rule ? ` · ${s.decision.rule}` : ""}` : "—"}</dd>
                      </dl>
                      {s.summary && <p className="vx-ms-sum">{s.summary}</p>}
                      {s.error?.message && <p className="vx-ms-err">{s.error.message}</p>}
                      {s.error?.root_cause && (
                        <p className="vx-ms-err" data-testid={`cause-${s.id}`}>
                          {t("ms.cause")}: {s.error.root_cause.gate ?? s.error.root_cause.step} ({s.error.root_cause.agent} · {s.error.root_cause.status})
                        </p>
                      )}
                      {(handIn[s.id] ?? []).map((h) => (
                        <p key={h.ref} className="vx-ms-hand" data-status={h.status}>
                          ⇠ {h.from_step} · {h.from_agent}: <code>{h.ref.split(".").slice(1).join(".")}</code> {h.preview}
                        </p>
                      ))}
                      <footer>
                        {s.depends_on.length > 0 && <span>← {s.depends_on.join(", ")}</span>}
                        {s.gates && s.gates.length > 0 && <span className="vx-ms-gate">⛉ {s.gates.join(", ")}</span>}
                        {s.duration_ms !== null && s.duration_ms !== undefined && <span>{s.duration_ms} ms</span>}
                      </footer>
                    </article>
                  ))}
                </div>
              ))}
            </div>
            {agents.length > 0 && (
              <>
                <h3>{t("ms.agents")}</h3>
                <table className="vx-ms-table" data-testid="mission-agents">
                  <thead>
                    <tr>
                      <th>{t("ms.col.agent")}</th><th>{t("ms.col.steps")}</th><th>{t("ms.col.in")}</th>
                      <th>{t("ms.col.out")}</th><th>{t("ms.col.gates")}</th><th>{t("ms.col.cross")}</th><th>{t("ms.col.ms")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {agents.map((a) => (
                      <tr key={a.agent} data-testid={`agent-${a.agent}`}>
                        <td>{a.agent === "user" ? t("ms.user") : a.agent}</td>
                        <td>{a.steps_completed}/{a.steps_assigned}{a.steps_failed + a.steps_refused ? ` (✕${a.steps_failed + a.steps_refused})` : ""}</td>
                        <td>{a.handoffs_received ?? 0}{a.handoffs_invalid ? ` (✕${a.handoffs_invalid})` : ""}</td>
                        <td>{a.handoffs_sent ?? 0}</td>
                        <td>{(a.gates_passed ?? 0) + (a.gates_failed ?? 0) ? `${a.gates_passed ?? 0}✓ ${a.gates_failed ?? 0}✕` : "—"}</td>
                        <td>{a.cross_checks_passed}✓ {a.cross_checks_failed}✕</td>
                        <td>{a.duration_ms ? `${Math.round(a.duration_ms)} ms` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
            {(mission.handoffs?.length ?? 0) > 0 && (
              <>
                <h3>{t("ms.handoffs")}</h3>
                <ol className="vx-ms-list" data-testid="mission-handoffs">
                  {mission.handoffs!.map((h, i) => (
                    <li key={i} data-status={h.status}>
                      {h.from_step} ({h.from_agent}) → {h.to_step} ({h.to_agent}) · <code>{h.ref}</code> · {h.kind}
                      {h.size ? ` ×${h.size}` : ""} · {h.preview} · <b>{h.status}</b>{h.detail ? ` — ${h.detail}` : ""}
                    </li>
                  ))}
                </ol>
              </>
            )}
            {mission.report && (
              <details className="vx-ms-report" data-testid="mission-report">
                <summary>{t("ms.report")}</summary>
                <pre>{mission.report}</pre>
              </details>
            )}
          </>
        ) : (
          <p className="vx-ms-dim">{t("ms.placeholder")}</p>
        )}
      </main>

      <aside className="vx-ms-verify" data-testid="mission-verification">
        <h3>{t("ms.verification")}</h3>
        {mission && (
          <>
            {v.statement && (
              <p className="vx-ms-statement" data-achieved={String(!!v.objective_achieved)}>{v.statement}</p>
            )}
            {mission.outcome?.text && (
              <div className="vx-ms-outcome" data-testid="mission-outcome" data-grounded={String(!!mission.outcome.grounded)}>
                <h4>{t("ms.outcome")}</h4>
                <p>{mission.outcome.text}</p>
                <p className="vx-ms-dim">
                  {mission.outcome.by} · <code>{mission.outcome.provider}/{mission.outcome.model}</code> ·{" "}
                  {mission.outcome.grounded
                    ? t("ms.grounded")
                    : `${t("ms.ungrounded")} ${(mission.outcome.ungrounded_numbers ?? []).join(", ")}`}
                </p>
                {mission.outcome.memory?.length ? (
                  <p className="vx-ms-dim">{t("ms.kept")}: {mission.outcome.memory.join(", ")}</p>
                ) : null}
              </div>
            )}
            {(mission.gate_results?.length ?? 0) > 0 && (
              <div className="vx-ms-checks" data-testid="mission-gates">
                <h4>{t("ms.gates")}</h4>
                <ul>
                  {mission.gate_results!.map((g) => (
                    <li key={g.id} data-status={g.status}>
                      <span className="vx-ms-mark" aria-hidden>{g.status === "passed" ? "✓" : "✗"}</span>
                      <span className="vx-ms-cdesc">
                        <code className="vx-ms-cid">{g.id}</code> · {g.owner} · {st(g.status === "passed" ? "completed" : "failed")} · {t("ms.blocks")} {g.blocks.join(", ")}
                      </span>
                      <span className="vx-ms-cval">{fmt(g.observed)} <span className="vx-ms-vs">vs</span> {fmt(g.expected)}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {!mission.outcome?.text && mission.outcome?.error && (
              <p className="vx-ms-dim" data-testid="mission-outcome-none">
                {t("ms.outcome_none")} ({mission.outcome.error.code})
              </p>
            )}
            <Checks label={t("ms.cross")} items={mission.cross_check_results} />
            <Checks label={t("ms.checks")} items={mission.steps.flatMap((s) => s.check_results.map((c) => ({ ...c, id: `${s.id}.${c.id}` })))} />
            {sceneId && onOpenModeling && (
              <button type="button" className="vx-ms-primary" data-testid="mission-open-scene" onClick={() => onOpenModeling(sceneId)}>
                {t("ms.open_scene")}
              </button>
            )}
            {mission.values && mission.values.length > 0 && (
              <>
                <h4>{t("ms.values")}</h4>
                <ul className="vx-ms-list" data-testid="mission-values">
                  {mission.values.map((x) => (
                    <li key={x.name}>
                      {x.name} = {fmt(x.value)} {x.unit} <span className="vx-ms-vs">({x.source})</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {mission.memory_used && mission.memory_used.length > 0 && (
              <>
                <h4>{t(mission.origin === "dynamic" ? "ms.memory" : "ms.memory_prior")}</h4>
                <ul className="vx-ms-list" data-testid="mission-memory">
                  {mission.memory_used.map((x) => <li key={x.id}>{x.text}</li>)}
                </ul>
              </>
            )}
            {mission.planning && <Calls trace={mission.planning} label={t("ms.model_calls")} />}
            {mission.assumptions.length > 0 && (
              <>
                <h4>{t("ms.assumptions")}</h4>
                <ul className="vx-ms-list">{mission.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
              </>
            )}
            {mission.limitations.length > 0 && (
              <>
                <h4>{t("ms.limitations")}</h4>
                <ul className="vx-ms-list">{mission.limitations.map((a) => <li key={a}>{a}</li>)}</ul>
              </>
            )}
            {ACTIVE.has(mission.status) && (
              <button type="button" disabled={busy} onClick={() => void act(() => missionsApi.cancel(mission.id))}>{t("ms.cancel")}</button>
            )}
            {mission.status === "interrupted" && (
              <>
                <p className="vx-ms-dim" role="status">{t("ms.interrupted_note")}</p>
                <button type="button" className="vx-ms-primary" data-testid="mission-resume" disabled={busy} onClick={() => void act(() => missionsApi.resume(mission.id))}>
                  {t("ms.resume")}
                </button>
              </>
            )}
            {mission.status === "draft" && (
              <button type="button" className="vx-ms-primary" disabled={busy} onClick={() => void act(() => missionsApi.start(mission.id))}>
                {t("ms.start")}
              </button>
            )}
          </>
        )}
      </aside>
    </section>
  );
}
