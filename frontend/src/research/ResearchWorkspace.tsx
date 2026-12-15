/**
 * The research workspace (temporary functional UI).
 *
 * Start a research question or continue one; runs work in the background on the gateway (durable jobs,
 * ADR-0031) and this view polls while a run is `running`. Searches and retrievals that need the network wait
 * for Guardian approval: each is shown with its tool and arguments before you approve or deny it. Nothing here
 * runs a tool by itself. The report is shown as the backend generated it.
 */
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useI18n } from "../i18n/I18n";
import { explain } from "../missions/MissionWorkspace";
import "../missions/missions.css";
import { researchApi, type Execution, type ResearchBrief, type ResearchView, type RunView } from "./api";

export interface ResearchWorkspaceProps {
  researchId?: string | null;
  onClose: () => void;
  /** poll interval while a run is running (ms) */
  pollMs?: number;
}

const argsText = (a: Record<string, unknown> | undefined): string => {
  if (!a) return "";
  const s = Object.entries(a)
    .map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`)
    .join(" · ");
  return s.length > 240 ? `${s.slice(0, 240)}…` : s;
};

export default function ResearchWorkspace({ researchId = null, onClose, pollMs = 1500 }: ResearchWorkspaceProps) {
  const { t, lang } = useI18n();
  const [items, setItems] = useState<ResearchBrief[]>([]);
  const [enabled, setEnabled] = useState(true);
  const [selected, setSelected] = useState<string | null>(researchId);
  const [view, setView] = useState<ResearchView | null>(null);
  const [run, setRun] = useState<RunView | null>(null);
  const [pending, setPending] = useState<Execution[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refreshList = useCallback(async () => {
    try {
      const out = await researchApi.list();
      setItems(out.items);
      setEnabled(out.enabled);
    } catch (e) {
      setError(explain(e));
    }
  }, []);

  const load = useCallback(async (rid: string) => {
    try {
      const v = await researchApi.get(rid);
      setView(v);
      const last = v.runs[v.runs.length - 1];
      setRun(last ? await researchApi.run(last.id) : null);
      const execs = await Promise.all(
        v.pending_approvals.map((p) =>
          researchApi.execution(p.execution_id).catch(() => ({ id: p.execution_id, tool_id: "?", status: "?" }) as Execution),
        ),
      );
      setPending(execs);
    } catch (e) {
      setError(explain(e));
    }
  }, []);

  useEffect(() => {
    void refreshList();
  }, [refreshList]);

  useEffect(() => {
    if (selected) void load(selected);
  }, [selected, load]);

  const running = run?.run.status === "running";
  useEffect(() => {
    if (!running || !selected) return;
    const h = window.setInterval(() => void load(selected), pollMs);
    return () => window.clearInterval(h);
  }, [running, selected, load, pollMs]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  };

  const start = (e: FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q) return;
    void act(async () => {
      const out = await researchApi.create(q);
      setQuestion("");
      setSelected(out.run.research_id);
      await refreshList();
      await load(out.run.research_id);
    });
  };

  const decide = (approve: string[], deny: string[]) =>
    selected &&
    void act(async () => {
      await researchApi.decide(selected, approve, deny);
      await load(selected);
    });

  const cont = () =>
    selected &&
    void act(async () => {
      await researchApi.cont(selected);
      await load(selected);
    });

  return (
    <section className="vx-ms" role="dialog" aria-label={t("rs.title")} data-testid="research" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("rs.title")}</h2>
        {view && <span className="vx-ms-name">{view.research.question}</span>}
        {run && (
          <span className="vx-ms-status" data-status={run.run.status} data-testid="run-status">
            {run.run.status}
          </span>
        )}
        <button type="button" className="vx-ms-x" aria-label={t("rs.close")} onClick={onClose}>
          ×
        </button>
      </header>

      <aside className="vx-ms-side">
        <form className="vx-ms-form" onSubmit={start}>
          <label htmlFor="rs-q">{t("rs.question")}</label>
          <textarea
            id="rs-q"
            data-testid="research-question"
            rows={4}
            maxLength={4000}
            value={question}
            placeholder={t("rs.placeholder")}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={!enabled || busy}
          />
          <button type="submit" className="vx-ms-primary" data-testid="research-start" disabled={!enabled || busy || !question.trim()}>
            {t("rs.start")}
          </button>
        </form>
        {!enabled && <p className="vx-ms-dim">{t("rs.disabled")}</p>}
        <h3>{t("rs.recent")}</h3>
        {items.length === 0 ? (
          <p className="vx-ms-dim">{t("rs.none")}</p>
        ) : (
          <ul className="vx-ms-list">
            {items.map((r) => (
              <li key={r.id}>
                <button type="button" aria-current={r.id === selected} onClick={() => setSelected(r.id)}>
                  {r.question}
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <main className="vx-ms-main">
        {error && (
          <p className="vx-ms-error" role="alert">
            {error}
          </p>
        )}
        {!view ? (
          <p className="vx-ms-dim">{t("rs.select")}</p>
        ) : (
          <>
            {running && <p className="vx-ms-dim" data-testid="research-running">{t("rs.running")}</p>}
            {run?.run.status === "interrupted" && <p className="vx-ms-dim">{t("rs.interrupted")}</p>}
            <h3>{t("rs.runs")}</h3>
            <ol>
              {view.runs.map((r) => (
                <li key={r.id}>
                  #{r.seq} · {r.mode} · {r.status}
                  {r.error?.message ? ` · ${r.error.message}` : ""}
                </li>
              ))}
            </ol>
            {run && (
              <>
                <h3>{t("rs.stages")}</h3>
                <p>{run.stages.map((s) => `${s.stage}: ${s.status}`).join(" · ")}</p>
                <h3>{t("rs.report")}</h3>
                {run.report?.markdown ? (
                  <div className="vx-ms-report">
                    <pre data-testid="research-report">{run.report.markdown}</pre>
                  </div>
                ) : (
                  <p className="vx-ms-dim">{t("rs.no_report")}</p>
                )}
              </>
            )}
            <button type="button" data-testid="research-continue" disabled={busy || running || !enabled} onClick={cont}>
              {t("rs.continue")}
            </button>
          </>
        )}
      </main>

      <aside className="vx-ms-side">
        <h3>{t("rs.approvals")}</h3>
        <p className="vx-ms-dim">{t("rs.approvals_note")}</p>
        {pending.length === 0 ? (
          <p className="vx-ms-dim">{t("rs.no_approvals")}</p>
        ) : (
          <>
            <ul className="vx-ms-list" data-testid="research-approvals">
              {pending.map((x) => (
                <li key={x.id} data-testid="research-approval">
                  <code>{x.tool_id}</code> <span className="vx-ms-dim">{argsText(x.arguments)}</span>
                  <div>
                    <button type="button" className="vx-ms-primary" disabled={busy} onClick={() => decide([x.id], [])}>
                      {t("rs.approve")}
                    </button>{" "}
                    <button type="button" disabled={busy} onClick={() => decide([], [x.id])}>
                      {t("rs.deny")}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
            <button type="button" data-testid="research-approve-all" disabled={busy} onClick={() => decide(pending.map((x) => x.id), [])}>
              {t("rs.approve_all")}
            </button>
          </>
        )}
      </aside>
    </section>
  );
}
