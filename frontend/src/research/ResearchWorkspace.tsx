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
import {
  researchApi,
  type EvidenceRow,
  type Execution,
  type GuardianApproval,
  type ResearchBrief,
  type ResearchGraphView,
  type ResearchView,
  type RunView,
  type SourceDetail,
} from "./api";
import { Answer } from "./Answer";
import { ResearchGraph } from "./ResearchGraph";
import { EvidencePanel, fileBase64, SourcesPanel, SourceView, UploadForm } from "./ResearchPanels";
import "./research.css";

type Tab = "report" | "sources" | "evidence" | "graph";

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
  const [expiry, setExpiry] = useState<Record<string, GuardianApproval>>({});
  const [now, setNow] = useState(() => Date.now() / 1000);
  const [question, setQuestion] = useState("");
  const [tab, setTab] = useState<Tab>("report");
  const [detail, setDetail] = useState<SourceDetail | null>(null);
  const [highlight, setHighlight] = useState<EvidenceRow | null>(null);
  const [graph, setGraph] = useState<ResearchGraphView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refreshList = useCallback(async () => {
    try {
      const out = await researchApi.list();
      setItems(out.items);
      setSelected((now) => now ?? out.items[0]?.id ?? null); // the latest one, e.g. started from the chat
      setEnabled(out.enabled);
    } catch (e) {
      setError(explain(e));
    }
  }, []);

  const load = useCallback(async (rid: string) => {
    try {
      const v = await researchApi.get(rid);
      const last = v.runs[v.runs.length - 1];
      const rv = last ? await researchApi.run(last.id) : null;
      // the run is read after the research: if it finished in between, show its newer state everywhere
      setView(rv ? { ...v, runs: v.runs.map((r) => (r.id === rv.run.id ? rv.run : r)) } : v);
      setRun(rv);
      const execs = await Promise.all(
        v.pending_approvals.map((p) =>
          researchApi.execution(p.execution_id).catch(() => ({ id: p.execution_id, tool_id: "?", status: "?" }) as Execution),
        ),
      );
      setPending(execs);
      if (execs.length) {
        const g = await researchApi.approvals().catch(() => ({ items: [] as GuardianApproval[] }));
        setExpiry(Object.fromEntries(g.items.map((a) => [a.id, a])));
      }
    } catch (e) {
      setError(explain(e));
    }
  }, []);

  useEffect(() => {
    void refreshList();
  }, [refreshList]);

  useEffect(() => {
    setDetail(null);
    setHighlight(null);
    if (selected) void load(selected);
  }, [selected, load]);

  const running = run?.run.status === "running";
  // the graph is derived on the gateway after each run, upload and evidence decision: reload it then
  const graphStamp = `${run?.run.id ?? ""}:${run?.run.status ?? ""}:${view?.sources.length ?? 0}:${
    run?.evidence.map((e) => e.verification_status).join(",") ?? ""
  }`;
  useEffect(() => {
    if (tab !== "graph" || !selected) return;
    let live = true;
    researchApi
      .graph(selected)
      .then((g) => live && setGraph(g))
      .catch((e) => live && setError(explain(e)));
    return () => {
      live = false;
    };
  }, [tab, selected, graphStamp]);
  useEffect(() => {
    if (!pending.length) return;
    const h = window.setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => window.clearInterval(h);
  }, [pending.length]);
  useEffect(() => {
    if (!running || !selected) return;
    const h = window.setInterval(() => void load(selected), pollMs);
    return () => window.clearInterval(h);
  }, [running, selected, load, pollMs]);

  const showEvidence = (eid: string) => {
    const ev = run?.evidence.find((x) => x.id === eid);
    if (ev) openSource(ev.source_id, ev);
  };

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
      try {
        const out = await researchApi.decide(selected, approve, deny);
        const stale = out?.results?.filter((r) => r.status === "expired").length ?? 0;
        const failed = out?.results?.filter((r) => r.status === "failed") ?? [];
        if (stale) setError(t("rs.decision_expired"));
        else if (failed.length) setError(`${t("rs.decision_failed")} ${failed.map((f) => f.error ?? "").join(", ")}`);
        // the last open approval is decided and something was let through: work on with it
        const left = pending.filter((x) => !approve.includes(x.id) && !deny.includes(x.id));
        const done = out?.results?.some((r) => approve.includes(r.execution_id) && r.status === "completed");
        if (!left.length && done && !running) await researchApi.cont(selected);
      } finally {
        // reload even when refused (e.g. decided elsewhere, or expired): show the real state
        await load(selected);
      }
    });

  const openSource = (sid: string, ev: EvidenceRow | null = null) =>
    void act(async () => {
      setDetail(await researchApi.source(sid, ev?.body.location?.char_start ?? undefined));
      setHighlight(ev);
      setTab("sources");
    });

  const decideEvidence = (e: EvidenceRow, status: "user_verified" | "rejected") =>
    selected &&
    void act(async () => {
      await researchApi.setEvidence(e.id, status);
      await load(selected);
    });

  const upload = async (file: File) => {
    if (!selected) return;
    await act(async () => {
      await researchApi.upload(selected, file.name, await fileBase64(file));
      await load(selected);
    });
  };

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
        {selected && <UploadForm key={selected} disabled={!enabled || busy} onUpload={upload} />}
        <h3>{t("rs.recent")}</h3>
        {items.length === 0 ? (
          <p className="vx-ms-dim">{t("rs.none")}</p>
        ) : (
          <ul className="vx-ms-list">
            {items.map((r) => (
              <li key={r.id}>
                <button type="button" dir="auto" aria-current={r.id === selected} onClick={() => setSelected(r.id)}>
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
            <div className="vx-rs-tabs" role="tablist">
              {(["report", "sources", "evidence", "graph"] as const).map((k) => (
                <button
                  key={k}
                  type="button"
                  role="tab"
                  aria-selected={tab === k}
                  data-testid={`research-tab-${k}`}
                  onClick={() => {
                    setTab(k);
                    if (k !== "sources") setDetail(null);
                  }}
                >
                  {t(`rs.tab_${k}`)}
                  {k === "sources" ? ` (${view.sources.length})` : k === "evidence" ? ` (${run?.evidence.length ?? 0})` : ""}
                </button>
              ))}
            </div>
            {tab === "report" &&
              (run?.report?.markdown ? (
                <>
                  {run.report.body?.answer && <Answer answer={run.report.body.answer} onShow={showEvidence} />}
                  <div className="vx-ms-report">
                    <pre data-testid="research-report">{run.report.markdown}</pre>
                  </div>
                </>
              ) : (
                <p className="vx-ms-dim">{t("rs.no_report")}</p>
              ))}
            {tab === "sources" &&
              (detail ? (
                <SourceView
                  source={detail}
                  evidence={run?.evidence ?? []}
                  highlight={highlight}
                  onClose={() => {
                    setDetail(null);
                    setHighlight(null);
                  }}
                />
              ) : (
                <SourcesPanel sources={view.sources} evidence={run?.evidence ?? []} onOpen={(id) => openSource(id)} />
              ))}
            {tab === "graph" &&
              (graph && graph.research_id === selected ? (
                <ResearchGraph
                  key={selected}
                  graph={graph}
                  onOpenSource={(sid) => openSource(sid)}
                  onOpenEvidence={showEvidence}
                  onOpenResearch={(rid) => {
                    setSelected(rid);
                    setTab("graph");
                  }}
                />
              ) : (
                <p className="vx-ms-dim">{t("rs.graph_loading")}</p>
              ))}
            {tab === "evidence" && (
              <EvidencePanel
                evidence={run?.evidence ?? []}
                sources={view.sources}
                busy={busy}
                onShow={(e) => openSource(e.source_id, e)}
                onDecide={decideEvidence}
              />
            )}
            <details className="vx-rs-how">
              <summary>{t("rs.how")}</summary>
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
              </>
            )}
            </details>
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
                  {x.capabilities?.length ? (
                    <div data-testid="research-approval-target">
                      {t("rs.reaches")}{" "}
                      {x.capabilities.map((c) => (
                        <code key={`${c.name}:${c.scope}`}>
                          {c.name} → {c.scope}
                        </code>
                      ))}
                    </div>
                  ) : null}
                  {x.decision?.reason && (
                    <div className="vx-ms-dim">
                      {t("rs.risk")} {String(x.risk ?? "?")} · {x.decision.reason}
                    </div>
                  )}
                  {(() => {
                    const a = x.decision?.approval_id ? expiry[x.decision.approval_id] : undefined;
                    if (!a) return null;
                    const left = Math.round(a.expires_at - now);
                    return (
                      <div className="vx-ms-dim" data-testid="research-approval-expiry">
                        {left > 0 ? `${t("rs.expires_in")} ${left} s` : t("rs.expired")}
                      </div>
                    );
                  })()}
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
