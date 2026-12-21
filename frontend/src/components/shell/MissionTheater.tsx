import { useEffect, useState, useSyncExternalStore } from "react";
import { planHeadline, type PlanView } from "../../chat/plan";
import { APPROVAL_HOLD_MS } from "../../chat/energy";
import type { ChatState, ChatStore, LiveRequest, RecentRequest } from "../../chat/store";
import type { Phase } from "../../chat/types";
import { useI18n } from "../../i18n/I18n";
import { messages as table, type MessageKey } from "../../i18n/messages";

const has = (key: string): key is MessageKey => key in table.en;

/** How long a finished mission stays on stage under the Orb, ms. */
export const THEATER_HOLD_MS = 20_000;

/** What the theater shows: one mission, running or just finished. Everything comes from chat events. */
export interface TheaterView {
  requestId: string;
  content: string;
  running: boolean;
  phases: Phase[];
  engine?: string;
  plan?: PlanView;
  /** finished requests: true / false = checks passed / failed, null = nothing checked */
  verified?: boolean | null;
  outcome?: string;
  cause?: string;
}

const isMission = (l: { plan?: PlanView; engine?: string; phase?: Phase }) =>
  Boolean((l.plan && l.plan.status !== "skipped") || l.engine || l.phase === "planning");

/**
 * The mission on stage at `now`: the newest running request that is a mission (a model plan, an engine
 * fast path, or one in its planning phase), else the last finished mission for THEATER_HOLD_MS (longer
 * while its plan waits for the owner's approval). A plain chat answer is not shown.
 */
export function theaterView(s: ChatState, now: number): TheaterView | null {
  const running = s.live.filter((l: LiveRequest) => !l.outcome && isMission(l));
  const top = running[running.length - 1];
  if (top) {
    return { requestId: top.requestId, content: top.content, running: true, phases: top.phases, engine: top.engine, plan: top.plan };
  }
  const r: RecentRequest | null | undefined = s.recent;
  if (!r || !isMission(r)) return null;
  const hold = r.plan?.status === "awaiting_approval" ? APPROVAL_HOLD_MS : THEATER_HOLD_MS;
  if (now - r.at >= hold || now < r.at) return null;
  return {
    requestId: r.requestId, content: r.content, running: false, phases: r.phases, engine: r.engine, plan: r.plan,
    verified: r.verified, outcome: r.outcome, cause: r.cause,
  };
}

const BOX = { left: 520, top: 604, width: 592, height: 96 };

/**
 * The live mission theater under the Orb (Directive #3 step 1): the objective, each plan step with its
 * tool, agent and live state as `plan.step` events arrive (or, for an engine fast path, the Core's real
 * lifecycle), and the verdict once checks report. It shows only what the backend reported; a click opens
 * the conversation with the full plan card.
 */
export function MissionTheater({ chat, onOpen }: { chat: ChatStore; onOpen: () => void }) {
  const { t } = useI18n();
  const k = (key: string, fallback: MessageKey) => t(has(key) ? key : fallback);
  const [now, setNow] = useState(() => Date.now());
  const state = useSyncExternalStore(chat.subscribe, chat.getState);
  const view = theaterView(state, now);
  // re-evaluate when a finished mission's hold ends
  useEffect(() => {
    const r = state.recent;
    if (!r) return;
    const hold = r.plan?.status === "awaiting_approval" ? APPROVAL_HOLD_MS : THEATER_HOLD_MS;
    const left = r.at + hold - Date.now();
    setNow(Date.now());
    if (left <= 0) return;
    const id = setTimeout(() => setNow(Date.now()), left + 20);
    return () => clearTimeout(id);
  }, [state.recent, state.live]);
  if (!view) return null;
  const plan = view.plan;
  const status = plan
    ? plan.status
    : view.running
      ? "running"
      : view.outcome === "completed"
        ? "done"
        : view.cause === "awaiting_approval"
          ? "awaiting_approval"
          : "failed";
  const headline = plan
    ? k(planHeadline(plan), "plan.running")
    : view.running
      ? t("theater.engine_running")
      : view.verified === true
        ? t("theater.engine_verified")
        : view.verified === false
          ? t("theater.engine_failed")
          : view.cause
            ? k(`theater.cause.${view.cause}`, "theater.cause.other")
            : t("theater.engine_done");
  const passed = plan ? plan.checks.filter((c) => c.passed).length : 0;
  return (
    <section
      className="vx-theater"
      data-testid="mission-theater"
      data-status={status}
      data-running={view.running ? "true" : undefined}
      data-verified={view.verified === undefined || view.verified === null ? undefined : String(view.verified)}
      aria-label={t("theater.title")}
      aria-live="polite"
      style={BOX}
    >
      <button type="button" className="vx-theater-open" onClick={onOpen} title={t("theater.open")} aria-label={t("theater.open")} />
      <header className="vx-theater-head">
        <span className="vx-theater-goal" dir="auto">{view.content.slice(0, 90)}</span>
        <span className="vx-theater-status" data-testid="theater-status">{headline}</span>
      </header>
      <ol className="vx-theater-steps">
        {plan && plan.steps.length > 0
          ? plan.steps.map((s, i) => (
              <li key={s.id} data-testid="theater-step" data-state={s.state} data-tool={s.toolId} title={s.purpose}>
                <span className="vx-theater-dot" aria-hidden="true" />
                <span className="vx-theater-n">{i + 1}</span>
                <code>{s.toolId}</code>
                {s.agent && <span className="vx-theater-agent">{k(`plan.agent.${s.agent}`, "plan.agent.other")}</span>}
                <span className="vx-theater-state">{k(`plan.step.${s.state}`, "plan.step.pending")}</span>
              </li>
            ))
          : view.phases.map((p, i) => (
              <li
                key={`${p}-${i}`}
                data-testid="theater-phase"
                data-state={i === view.phases.length - 1 && view.running ? "run" : p === "failed" || p === "blocked" ? "failed" : "completed"}
              >
                <span className="vx-theater-dot" aria-hidden="true" />
                <span>{k(`phase.${p}`, "phase.executing")}</span>
              </li>
            ))}
      </ol>
      <footer className="vx-theater-foot">
        {view.engine && <span>{t("theater.engine")}: <code>{view.engine}</code></span>}
        {plan?.plannedBy && (
          <span>
            {t("plan.planned_by")} <code>{plan.plannedBy}</code>
            {plan.plannedByFallback && <> · {t("plan.fallback")}</>}
          </span>
        )}
        {plan && plan.checks.length > 0 && (
          <span data-testid="theater-checks">{t("plan.checks")}: {passed}/{plan.checks.length}</span>
        )}
      </footer>
    </section>
  );
}
