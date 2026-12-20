import { useI18n } from "../../i18n/I18n";
import { messages as table, type MessageKey } from "../../i18n/messages";
import type { PlanView } from "../../chat/plan";

const has = (key: string): key is MessageKey => key in table.en;

/** A model-planned engine mission, shown in chat: who planned it, each step with its tool and
 * live status, Guardian approvals, and the checks with their verdict. Everything shown was
 * reported by the backend (chat/plan.ts); nothing is inferred here. */
export function PlanCard({ plan }: { plan: PlanView }) {
  const { t } = useI18n();
  const k = (key: string, fallback: MessageKey) => t(has(key) ? key : fallback);
  const headline =
    plan.status === "drafting"
      ? "plan.drafting"
      : plan.status === "skipped"
        ? "plan.skipped"
        : plan.status === "awaiting_approval"
          ? "plan.awaiting_approval"
          : plan.status === "done" || plan.status === "failed"
            ? plan.verified
              ? "plan.done_verified"
              : plan.status === "failed" && !plan.checks.length
                ? "plan.failed"
                : "plan.done_unverified"
            : "plan.running";
  const waiting = plan.steps.find((s) => s.state === "awaiting_approval");
  return (
    <section
      className="vx-plan"
      data-testid="plan-card"
      data-status={plan.status}
      data-verified={plan.verified ? "true" : plan.status === "done" || plan.status === "failed" ? "false" : undefined}
      aria-label={t("plan.title")}
    >
      <header className="vx-plan-head">
        <span className="vx-plan-title">{t("plan.title")}</span>
        <span className="vx-plan-status" data-testid="plan-status">
          {k(headline, "plan.running")}
        </span>
        {plan.plannedBy && (
          <span className="vx-plan-by" data-testid="plan-by">
            {t("plan.planned_by")} {plan.plannedBy}
          </span>
        )}
      </header>
      {plan.summary && <p className="vx-plan-summary" dir="auto">{plan.summary}</p>}
      {plan.steps.length > 0 && (
        <ol className="vx-plan-steps">
          {plan.steps.map((s) => (
            <li key={s.id} data-testid="plan-step" data-step={s.id} data-state={s.state} data-role={s.role}>
              <span className="vx-plan-dot" aria-hidden="true" />
              <code>{s.id}</code> <code className="vx-plan-tool">{s.toolId}</code>
              {s.role === "verify" && <span className="vx-tag">{t("plan.role.verify")}</span>}
              <span className="vx-plan-state">{k(`plan.step.${s.state}`, "plan.step.pending")}</span>
              {typeof s.latencyS === "number" && s.state !== "run" && <span className="vx-muted"> · {s.latencyS.toFixed(2)} s</span>}
              {s.toolVerification && <span className="vx-muted"> · {s.toolVerification}</span>}
              {s.purpose && <p dir="auto">{s.purpose}</p>}
              {s.error && <p className="vx-plan-error" dir="auto">{s.error}</p>}
              {s.executionId && s.state === "awaiting_approval" && (
                <p className="vx-muted">
                  <code>{s.executionId}</code>
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
      {waiting && (
        <p className="vx-chat-cause" role="status" data-testid="plan-approval">
          {t("plan.approval_hint")}
        </p>
      )}
      {plan.retried ? (
        <p className="vx-muted">
          {plan.retried} {t("plan.retried")}
        </p>
      ) : null}
      {plan.pathFixes?.map((f) => (
        <p key={f} className="vx-muted" data-testid="plan-path-fix">
          ↪ {t("plan.path_fixed")}: <code>{f}</code>
        </p>
      ))}
      {(plan.status === "done" || plan.status === "failed") && (
        <div className="vx-plan-checks" data-testid="plan-checks">
          <span className="vx-plan-title">{t("plan.checks")}</span>
          {plan.checks.length === 0 ? (
            <p className="vx-muted">{t("plan.no_checks")}</p>
          ) : (
            <ul>
              {plan.checks.map((c, i) => (
                <li key={`${c.step}-${c.path}-${i}`} data-passed={c.passed ? "true" : "false"}>
                  <span aria-hidden="true">{c.passed ? "✓" : "✗"}</span> <code>{c.step}.{c.path}</code> {c.op}
                  {c.detail && <span className="vx-muted"> — {c.detail}</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {plan.status === "skipped" && plan.errors && plan.errors.length > 0 && (
        <ul className="vx-plan-errors">
          {plan.errors.map((e, i) => (
            <li key={i} className="vx-muted">{e}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
