import { useContext, useState } from "react";
import { ChatContext } from "../../chat/useChat";
import { useI18n } from "../../i18n/I18n";
import { decidePlanStep, forgetMemory, resumePlan } from "../../chat/planActions";
import { messages as table, type MessageKey } from "../../i18n/messages";
import { planHeadline, type PlanView } from "../../chat/plan";
import { DRAWING_TOOLS, ELECTRONICS_TOOLS, FEA_TOOLS, FORGE_TOOLS, MACHINE_TOOLS, MB_TOOLS, OPT_TOOLS, OpenStudio, PART_TOOLS, PATH_TOOLS, STUDIO_TOOLS, View3D, ViewDrawing, ViewElectronics, ViewFea, ViewForge, ViewMachine, ViewMultibody, ViewPaths, ViewOpt } from "./View3D";
import { SIM_TOOLS, ViewSimulation } from "./ViewSimulation";

const has = (key: string): key is MessageKey => key in table.en;

/** A model-planned engine mission, shown in chat: who planned it, each step with its tool and
 * live status, Guardian approvals, and the checks with their verdict. Everything shown was
 * reported by the backend (chat/plan.ts); nothing is inferred here. */
export function PlanCard({ plan, onChanged }: { plan: PlanView; onChanged?: () => void }) {
  const { t } = useI18n();
  const chatStore = useContext(ChatContext);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [forgotten, setForgotten] = useState<string[]>([]);
  const forget = async (id: string) => {
    setBusy(true);
    try {
      await forgetMemory(id);
      setForgotten((f) => [...f, id]);
    } catch (err) {
      setNote((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const forgetButton = (id: string) =>
    forgotten.includes(id) ? (
      <span className="vx-muted" data-testid="plan-forgotten"> · {t("plan.forgotten")}</span>
    ) : (
      <button type="button" className="vx-btn" data-testid="plan-forget" data-memory={id} disabled={busy} onClick={() => void forget(id)}>
        {t("plan.forget")}
      </button>
    );
  const act = async (fn: () => Promise<{ resumed: boolean; reason?: string; run: { status: string } }>) => {
    setBusy(true);
    setNote(null);
    try {
      const r = await fn();
      if (r.resumed) chatStore?.noteResumed(plan.runId); // the Orb stops waiting once the plan continues
      setNote(r.resumed ? `${t("plan.resumed")}: ${r.run.status}` : `${t("plan.not_resumed")}: ${r.reason ?? r.run.status}`);
      onChanged?.();
    } catch (err) {
      setNote((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const k = (key: string, fallback: MessageKey) => t(has(key) ? key : fallback);
  const headline = planHeadline(plan);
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
            {plan.plannedByFallback && <> · {t("plan.fallback")}</>}
          </span>
        )}
      </header>
      {plan.summary && <p className="vx-plan-summary" dir="auto">{plan.summary}</p>}
      {plan.team && plan.team.length >= 2 && (
        <p className="vx-plan-team" data-testid="plan-team">
          {t("plan.team")}:{" "}
          {plan.team.map((a) => `${t(has(`plan.agent.${a}`) ? (`plan.agent.${a}` as MessageKey) : "plan.agent.other")} (${plan.steps.filter((s) => s.agent === a).map((s) => s.id).join(", ")})`).join(" · ")}
        </p>
      )}
      {plan.context && plan.context.length > 0 && (
        <div className="vx-plan-memory" data-testid="plan-context">
          <span className="vx-plan-title">{t("plan.context")}</span>
          <ul>
            {plan.context.map((c) => (
              <li key={c.id} data-testid="plan-context-item" data-memory={c.id}>
                <span dir="auto">{c.content.slice(0, 220)}</span> {forgetButton(c.id)}
              </li>
            ))}
          </ul>
        </div>
      )}
      {plan.steps.length > 0 && (
        <ol className="vx-plan-steps">
          {plan.steps.map((s) => (
            <li key={s.id} data-testid="plan-step" data-step={s.id} data-state={s.state} data-role={s.role}>
              <span className="vx-plan-dot" aria-hidden="true" />
              <code>{s.id}</code> <code className="vx-plan-tool">{s.toolId}</code>
              {s.role === "verify" && <span className="vx-tag">{t("plan.role.verify")}</span>}
              {s.agent && (
                <span className="vx-tag vx-plan-agent" data-testid="plan-step-agent" data-agent={s.agent}>
                  {k(`plan.agent.${s.agent}`, "plan.agent.other")}
                </span>
              )}
              <span className="vx-plan-state">{k(`plan.step.${s.state}`, "plan.step.pending")}</span>
              {typeof s.latencyS === "number" && s.state !== "run" && <span className="vx-muted"> · {s.latencyS.toFixed(2)} s</span>}
              {s.toolVerification && <span className="vx-muted"> · {s.toolVerification}</span>}
              {s.state === "completed" && s.executionId && PART_TOOLS.has(s.toolId) && <View3D executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && FORGE_TOOLS.has(s.toolId) && <ViewForge executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && STUDIO_TOOLS.has(s.toolId) && <OpenStudio executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && FEA_TOOLS.has(s.toolId) && <ViewFea executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && DRAWING_TOOLS.has(s.toolId) && <ViewDrawing executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && MACHINE_TOOLS.has(s.toolId) && <ViewMachine executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && PATH_TOOLS.has(s.toolId) && <ViewPaths executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && ELECTRONICS_TOOLS.has(s.toolId) && <ViewElectronics executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && OPT_TOOLS.has(s.toolId) && <ViewOpt executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && SIM_TOOLS.has(s.toolId) && <ViewSimulation executionId={s.executionId} />}
              {s.state === "completed" && s.executionId && MB_TOOLS.has(s.toolId) && <ViewMultibody executionId={s.executionId} />}
              {s.grant === "standing" && (
                <span className="vx-tag" data-testid="plan-step-grant">{t("plan.grant.standing")}</span>
              )}
              {plan.memoryInputs?.some((m) => m.step === s.id) && (
                <span className="vx-tag" data-testid="plan-memory-input">{t("plan.from_memory")}</span>
              )}
              {s.purpose && <p dir="auto">{s.purpose}</p>}
              {s.error && <p className="vx-plan-error" dir="auto">{s.error}</p>}
              {s.executionId && s.state === "awaiting_approval" && (
                <>
                  {s.args && (
                    <p className="vx-plan-args" data-testid="plan-step-args">
                      <code dir="ltr">{JSON.stringify(s.args).slice(0, 300)}</code>
                    </p>
                  )}
                  <p className="vx-muted">
                    <code>{s.executionId}</code>
                  </p>
                </>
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
      {waiting && plan.runId && waiting.executionId && plan.status === "awaiting_approval" && (
        <div className="vx-plan-actions">
          <button type="button" className="vx-btn" data-testid="plan-approve" disabled={busy} onClick={() => void act(() => decidePlanStep(plan.runId!, waiting.executionId!, true))}>
            {t("plan.approve_continue")}
          </button>
          <button type="button" className="vx-btn" data-testid="plan-deny" disabled={busy} onClick={() => void act(() => decidePlanStep(plan.runId!, waiting.executionId!, false))}>
            {t("plan.deny")}
          </button>
        </div>
      )}
      {plan.status === "interrupted" && plan.runId && (
        <div className="vx-plan-actions">
          <button type="button" className="vx-btn" data-testid="plan-resume" disabled={busy} onClick={() => void act(() => resumePlan(plan.runId!))}>
            {t("plan.resume")}
          </button>
        </div>
      )}
      {note && (
        <p className="vx-muted" role="status" data-testid="plan-action-note">
          {note}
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
      {plan.review && (
        <div className="vx-plan-review" data-testid="plan-review" data-verdict={plan.review.verdict}>
          <span className="vx-plan-title">{t("plan.review")}</span>{" "}
          <span>{k(`plan.review.${plan.review.verdict}`, "plan.review.needs_review")}</span>
          {plan.review.note && <span className="vx-muted" dir="auto"> — {plan.review.note}</span>}
          {plan.review.issues.length > 0 && (
            <ul>
              {plan.review.issues.map((i) => (
                <li key={i} className="vx-muted" dir="auto">{i}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {plan.remembered && plan.remembered.length > 0 && (
        <div className="vx-plan-memory" data-testid="plan-remembered">
          {plan.remembered.map((id) => (
            <p key={id} className="vx-muted">
              {t("plan.remembered")} <code>{id.slice(0, 8)}</code> {forgetButton(id)}
            </p>
          ))}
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
