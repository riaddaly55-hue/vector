/**
 * The missions workspace (Mission Engine v0).
 *
 * It shows a mission as the backend records it: the steps in dependency columns with their owning agent,
 * tool, Guardian decision and status; the acceptance checks and the cross-checks between engines; and the
 * generated report. Starting, approving, denying and cancelling are REST calls; Guardian decides every tool
 * call on the backend, so nothing here can run a step by itself. While a mission is active the view polls.
 */
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { motion } from "../motion/controller";
import { ACTIVE, depths, missionsApi } from "./api";
import type { CheckResult, Mission, MissionBrief, MissionStep } from "./types";
import "./missions.css";

export interface MissionWorkspaceProps {
  missionId: string | null;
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

export default function MissionWorkspace({ missionId, onClose, onOpenModeling, pollMs = 600 }: MissionWorkspaceProps) {
  const { t, lang } = useI18n();
  const [id, setId] = useState<string | null>(missionId);
  const [mission, setMission] = useState<Mission | null>(null);
  const [recent, setRecent] = useState<MissionBrief[]>([]);
  const [objective, setObjective] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const st = (s: string) => t(`ms.st.${s}` as MessageKey);

  useEffect(() => setId(missionId), [missionId]);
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
  const submit = (start: boolean) => (e?: FormEvent) => {
    e?.preventDefault();
    const text = objective.trim();
    if (!text) return;
    void act(() => missionsApi.create(text, start));
  };

  const columns = useMemo(() => {
    if (!mission) return [] as MissionStep[][];
    const d = depths(mission.steps);
    const cols: MissionStep[][] = [];
    for (const s of mission.steps) (cols[d[s.id] ?? 0] ??= []).push(s);
    return cols.filter(Boolean);
  }, [mission]);
  const waiting = mission?.steps.filter((s) => s.status === "awaiting_approval") ?? [];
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
          <div className="vx-ms-row">
            <button type="button" disabled={busy || !objective.trim()} onClick={() => submit(false)()}>{t("ms.compile")}</button>
            <button type="submit" className="vx-ms-primary" data-testid="mission-start" disabled={busy || !objective.trim()}>
              {t("ms.start")}
            </button>
          </div>
        </form>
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
      </aside>

      <main className="vx-ms-main">
        {mission ? (
          <>
            <p className="vx-ms-objective">“{mission.objective}”</p>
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
                      <footer>
                        {s.depends_on.length > 0 && <span>← {s.depends_on.join(", ")}</span>}
                        {s.duration_ms !== null && s.duration_ms !== undefined && <span>{s.duration_ms} ms</span>}
                      </footer>
                    </article>
                  ))}
                </div>
              ))}
            </div>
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
            <Checks label={t("ms.cross")} items={mission.cross_check_results} />
            <Checks label={t("ms.checks")} items={mission.steps.flatMap((s) => s.check_results.map((c) => ({ ...c, id: `${s.id}.${c.id}` })))} />
            {sceneId && onOpenModeling && (
              <button type="button" className="vx-ms-primary" data-testid="mission-open-scene" onClick={() => onOpenModeling(sceneId)}>
                {t("ms.open_scene")}
              </button>
            )}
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
