import { useState } from "react";
import { api } from "../../api/client";
import { resumeByExecution } from "../../chat/planActions";
import type { ApprovalItem } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import { IconCheck, IconShieldCheck } from "../icons";
import { MoreButton, Panel } from "./Panel";

const BOX = { left: 1152, top: 272, width: 405, height: 178 };

interface Props {
  /** Open Guardian requests: pending, plus approved ones that have not run yet. */
  approvals: ApprovalItem[];
  canResolve: boolean;
  /** Real Guardian audit state from /status, shown in the empty state (undefined = unknown). */
  audit?: { ok: boolean; records: number };
  onMore: () => void;
}

/**
 * Tasks waiting on the user. Until the task engine exists (Alpha, Day 9) the only real
 * tasks are Guardian approval requests, so those are what this panel lists.
 */
export function TasksPanel({ approvals, canResolve, audit, onMore }: Props) {
  const { t } = useI18n();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<Record<string, boolean>>({});
  // outcome of running an approved tool execution: the tool's own status
  const [ran, setRan] = useState<Record<string, string>>({});
  // the last approved call that ran: kept after the request leaves the list (a used grant is no
  // longer an open request), so the owner still sees what happened
  const [lastRun, setLastRun] = useState<{ what: string; status: string } | null>(null);
  // the row that just changed answers with light (approved) or a shake (failed); cleared when it has played
  const [feedback, setFeedback] = useState<{ id: string; kind: "success" | "error" } | null>(null);

  const resolve = async (id: string, approve: boolean, what: string) => {
    setBusy(id);
    setError(null);
    try {
      await api.post(`/guardian/approvals/${encodeURIComponent(id)}`, { approve });
      setDone((d) => ({ ...d, [id]: approve }));
      setFeedback({ id, kind: "success" });
      if (!approve) {
        // a denied plan step ends its plan as refused (the Core records it; no-op otherwise)
        const held = await api.get<{ items: { id: string; approval_id?: string | null }[] }>(
          "/tools/executions?status=awaiting_approval&limit=200",
        );
        const ex = held.items.find((e) => e.approval_id === id);
        if (ex) void resumeByExecution(ex.id);
      }
      if (approve) {
        // A tool call held for approval does not run by itself: run the execution this approval
        // belongs to (Guardian checks the grant again; it is single-use and bound to the arguments).
        const held = await api.get<{ items: { id: string; approval_id?: string | null }[] }>(
          "/tools/executions?status=awaiting_approval&limit=200",
        );
        const ex = held.items.find((e) => e.approval_id === id);
        if (ex) {
          const out = await api.post<{ status: string }>(`/tools/executions/${encodeURIComponent(ex.id)}/execute`, {});
          setRan((r) => ({ ...r, [id]: out.status }));
          setLastRun({ what, status: out.status });
          // the call may be a paused plan step: the plan continues from it (no-op otherwise)
          if (out.status === "completed") void resumeByExecution(ex.id);
        }
      }
    } catch (err) {
      setError((err as Error).message);
      setFeedback({ id, kind: "error" });
    } finally {
      setBusy(null);
    }
  };

  return (
    <Panel title={t("panel.tasks")} box={BOX} testId="tasks-panel" from="end" order={3} action={<MoreButton label={t("panel.guardian")} onClick={onMore} />}>
      {approvals.length === 0 && (
        <div className="vx-tasks-empty" data-testid="tasks-empty" data-motion="item" data-motion-from="end">
          <span className="vx-tasks-empty-icon"><IconShieldCheck size={22} /></span>
          <div className="vx-tasks-empty-text">
            <strong>{t("tasks.clear")}</strong>
            <span>{t("guardian.none")}</span>
          </div>
          {audit && (
            <p className="vx-tasks-empty-meta" data-ok={audit.ok}>
              <span className="vx-dot" data-level={audit.ok ? "ok" : "danger"} />
              {t("guardian.audit")}: {audit.ok ? t("guardian.intact") : t("guardian.broken")}
              <span className="vx-tasks-empty-sep">·</span>
              {audit.records} {t("guardian.records")}
            </p>
          )}
        </div>
      )}
      <ul className="vx-tasks">
        {approvals.slice(0, 4).map((a) => {
          // approved = approved by the user, waiting to run (from the API, or just now in this panel)
          const approved = a.status === "approved" || done[a.id] === true;
          const denied = done[a.id] === false;
          return (
            <li
              key={a.id}
              className="vx-task"
              data-motion="item"
              data-motion-from="end"
              data-done={approved}
              data-denied={denied}
              data-feedback={feedback?.id === a.id ? feedback.kind : undefined}
              onAnimationEnd={(e) => e.target === e.currentTarget && feedback?.id === a.id && setFeedback(null)}
              title={`${a.actor} — ${a.tool} (${a.risk})${a.reason ? `: ${a.reason}` : ""}`}
            >
              <span className="vx-check" data-on={approved}>{approved && <IconCheck size={14} />}</span>
              <span className="vx-task-name">
                {a.summary || a.tool}
                {ran[a.id] && (
                  <em className="vx-task-ran" data-status={ran[a.id]}>
                    {" — "}{ran[a.id] === "completed" ? t("guardian.ran") : `${t("guardian.run_failed")} (${ran[a.id]})`}
                  </em>
                )}
              </span>
              {/* Risk and the decision buttons appear on hover / keyboard focus, as the reference row shows only the task. */}
              {canResolve && a.status === "pending" && done[a.id] === undefined && (
                <span className="vx-task-actions">
                  <span className="vx-task-risk">{a.risk}</span>
                  <button disabled={busy === a.id} aria-busy={busy === a.id || undefined} onClick={() => void resolve(a.id, true, a.summary || a.tool)}>{t("guardian.approve")}</button>
                  <button disabled={busy === a.id} aria-busy={busy === a.id || undefined} onClick={() => void resolve(a.id, false, a.summary || a.tool)}>{t("guardian.deny")}</button>
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {lastRun && (
        <p className="vx-note vx-task-outcome" data-testid="tasks-last-run" data-status={lastRun.status} role="status">
          {lastRun.what}: {lastRun.status === "completed" ? t("guardian.ran") : `${t("guardian.run_failed")} (${lastRun.status})`}
        </p>
      )}
      {!canResolve && approvals.some((a) => a.status === "pending") && <p className="vx-note">{t("guardian.readonly")}</p>}
      {error && <p className="vx-error">{error}</p>}
    </Panel>
  );
}
