import { useState } from "react";
import { api } from "../../api/client";
import type { ApprovalItem } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import { IconCheck } from "../icons";
import { MoreButton, Panel } from "./Panel";

const BOX = { left: 1152, top: 272, width: 405, height: 178 };

interface Props {
  approvals: ApprovalItem[];
  canResolve: boolean;
  onMore: () => void;
}

/**
 * Tasks waiting on the user. Until the task engine exists (Alpha, Day 9) the only real
 * tasks are Guardian approval requests, so those are what this panel lists.
 */
export function TasksPanel({ approvals, canResolve, onMore }: Props) {
  const { t } = useI18n();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<Record<string, boolean>>({});

  const resolve = async (id: string, approve: boolean) => {
    setBusy(id);
    setError(null);
    try {
      await api.post(`/guardian/approvals/${encodeURIComponent(id)}`, { approve });
      setDone((d) => ({ ...d, [id]: approve }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <Panel title={t("panel.tasks")} box={BOX} testId="tasks-panel" action={<MoreButton label={t("panel.guardian")} onClick={onMore} />}>
      <ul className="vx-tasks">
        {approvals.length === 0 && (
          <li className="vx-task">
            <span className="vx-check" data-on="true"><IconCheck size={14} /></span>
            <span className="vx-task-name">{t("guardian.none")}</span>
          </li>
        )}
        {approvals.slice(0, 4).map((a) => (
          <li key={a.id} className="vx-task" title={`${a.actor} — ${a.summary || a.reason} (${a.risk})`}>
            <span className="vx-check" data-on={done[a.id] === true}>{done[a.id] === true && <IconCheck size={14} />}</span>
            <span className="vx-task-name">{a.tool}</span>
            <span className="vx-task-risk">{a.risk}</span>
            {canResolve && done[a.id] === undefined && (
              <span className="vx-task-actions">
                <button disabled={busy === a.id} onClick={() => void resolve(a.id, true)}>{t("guardian.approve")}</button>
                <button disabled={busy === a.id} onClick={() => void resolve(a.id, false)}>{t("guardian.deny")}</button>
              </span>
            )}
          </li>
        ))}
      </ul>
      {!canResolve && approvals.length > 0 && <p className="vx-note">{t("guardian.readonly")}</p>}
      {error && <p className="vx-error">{error}</p>}
    </Panel>
  );
}
