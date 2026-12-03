import { useState } from "react";
import { api } from "../../api/client";
import type { ApprovalItem, SystemStatus } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import { Panel, Row } from "./Panel";

interface Props {
  status: SystemStatus | null;
  approvals: ApprovalItem[];
  onResolved?: () => void;
}

export function GuardianPanel({ status, approvals, onResolved }: Props) {
  const { t } = useI18n();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const resolve = async (id: string, approve: boolean) => {
    setBusy(id);
    setError(null);
    try {
      await api.post(`/guardian/approvals/${encodeURIComponent(id)}`, { approve });
      onResolved?.();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const g = status?.guardian;
  const canResolve = status?.admin_actions_enabled ?? false;
  return (
    <Panel title={t("panel.guardian")} testId="guardian-panel">
      {g && (
        <Row
          label={t("guardian.audit")}
          value={
            <span style={{ color: g.audit_ok ? "var(--vx-ok)" : "var(--vx-danger)" }}>
              {g.audit_ok ? t("guardian.intact") : t("guardian.broken")} · {g.audit_records} {t("guardian.records")}
            </span>
          }
        />
      )}
      <Row label={t("guardian.pending")} value={approvals.length} />
      {approvals.length === 0 ? (
        <p className="vx-muted">{t("guardian.none")}</p>
      ) : (
        <ul className="vx-list">
          {approvals.map((a) => (
            <li key={a.id} style={{ flexDirection: "column", alignItems: "stretch" }}>
              <div className="vx-row">
                <strong>{a.tool}</strong>
                <span className="vx-tag">{a.risk}</span>
              </div>
              <span className="vx-muted">
                {a.actor} — {a.summary || a.reason}
              </span>
              {canResolve && <div className="vx-actions">
                <button className="vx-btn-ghost" disabled={busy === a.id} onClick={() => void resolve(a.id, true)}>
                  {t("guardian.approve")}
                </button>
                <button className="vx-btn-ghost" disabled={busy === a.id} onClick={() => void resolve(a.id, false)}>
                  {t("guardian.deny")}
                </button>
              </div>}
            </li>
          ))}
        </ul>
      )}
      {status && !canResolve && <p className="vx-muted">{t("guardian.readonly")}</p>}
      {error && <p className="vx-error">{error}</p>}
    </Panel>
  );
}
