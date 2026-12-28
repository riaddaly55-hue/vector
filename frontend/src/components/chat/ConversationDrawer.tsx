import { lazy, memo, Suspense, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Prose } from "./Prose";
import { messages as table } from "../../i18n/messages";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import type { LiveRequest } from "../../chat/store";
import { useChat, useChatStore } from "../../chat/useChat";
import { projectLocalOnly, type Phase, type StoredMessage, type TaskError, type TaskRecord, type VerificationResult } from "../../chat/types";
import { IconSend } from "../icons";
import { Drawer } from "../panels/Drawer";
import { planFromStored } from "../../chat/plan";
import { PlanCard } from "./PlanCard";
import { DRAWING_TOOLS, ELECTRONICS_TOOLS, FEA_TOOLS, FORGE_TOOLS, MACHINE_TOOLS, MB_TOOLS, OPT_TOOLS, OpenStudio, PART_TOOLS, PATH_TOOLS, STUDIO_TOOLS, View3D, ViewDrawing, ViewElectronics, ViewFea, ViewForge, ViewMachine, ViewMultibody, ViewOpt, ViewPaths } from "./View3D";

// a run of minutes shows its steps while it works
const Progress = lazy(() => import("../../machine/ArmView").then((m) => ({ default: m.Progress })));

const has = (key: string): key is MessageKey => key in table.en;

function useKey() {
  const { t } = useI18n();
  return (key: string, fallback: MessageKey) => t(has(key) ? key : fallback);
}

function causeOf(error: TaskError | Record<string, never> | null | undefined): string | null {
  if (!error) return null;
  const e = error as TaskError;
  return (e.cause ?? e.code ?? null) as string | null;
}

function Cause({ error, outcome }: { error: TaskError | Record<string, never> | null | undefined; outcome?: string }) {
  const k = useKey();
  const cause = causeOf(error) ?? (outcome === "incomplete" ? "stream_incomplete" : null);
  if (!cause) return null;
  return (
    <p className="vx-chat-cause" data-cause={cause} role="status">
      {k(`cause.${cause}`, "cause.unknown")}
    </p>
  );
}

function Verification({ v }: { v: Partial<VerificationResult> | undefined }) {
  const { t } = useI18n();
  const k = useKey();
  if (!v || !v.status) return null;
  return (
    <details className="vx-chat-verify" data-status={v.status}>
      <summary>
        {k(`verify.${v.status}`, "verify.failed")} · <span className="vx-muted">{t("verify.note")}</span>
      </summary>
      <ul>
        {(v.checks ?? []).map((c) => (
          <li key={c.name} data-status={c.status}>
            <code>{c.name}</code> {c.status} — {c.detail}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** The lifecycle exactly as received from the backend, oldest first; the last one is current. */
function Stages({ phases, final }: { phases: Phase[]; final: boolean }) {
  const k = useKey();
  return (
    <ol className="vx-chat-stages" aria-label="lifecycle">
      {phases.map((p, i) => (
        <li key={`${p}-${i}`} data-phase={p} data-current={i === phases.length - 1 && !final ? "true" : undefined}>
          {k(`phase.${p}`, "phase.executing")}
        </li>
      ))}
    </ol>
  );
}

const Stored = memo(function Stored({ m, task }: { m: StoredMessage; task?: TaskRecord }) {
  const { t } = useI18n();
  const store = useChatStore();
  // after Approve & continue / Deny, the resumed result is stored in this conversation
  const reload = () => void store.loadConversation(m.conversation_id);
  const k = useKey();
  const meta = m.metadata;
  const plan = planFromStored(meta);
  if (m.role === "user") {
    const unanswered = task && !task.result_message_id && task.state !== "completed";
    return (
      <li className="vx-chat-msg" data-role="user">
        <span className="vx-chat-who">{t("chat.you")}</span>
        <p dir="auto">{m.content}</p>
        {unanswered && (
          <>
            <p className="vx-chat-meta">{k(`phase.${task.state}`, "phase.failed")}</p>
            <Cause error={task.error} />
          </>
        )}
      </li>
    );
  }
  if (m.role === "system") {
    return (
      <li className="vx-chat-msg" data-role="notice">
        <span className="vx-chat-who">{t("chat.notice")}</span>
        <p dir="auto">{m.content}</p>
        {plan && <PlanCard plan={plan} onChanged={reload} />}
        {task && <Cause error={task.error} />}
      </li>
    );
  }
  const status = typeof meta.status === "string" ? meta.status : "completed";
  return (
    <li className="vx-chat-msg" data-role="assistant" data-status={status}>
      <span className="vx-chat-who">
        {t(
          meta.kind === "analysis"
            ? "chat.analysis"
            : meta.kind === "plan"
              ? "chat.plan"
              : meta.kind === "engine.result" || meta.kind === "reality.scene" // both built by rules, no model
                ? "chat.engine"
                : "chat.model",
        )}
        {meta.provider ? ` · ${String(meta.provider)}/${String(meta.model)}` : ""}
        <Egress provider={meta.provider as string | undefined} leaves={meta.leaves_device} cost={meta.cost_status} />
        {status !== "completed" && <span className="vx-tag" data-status={status}>{k(`status.${status}`, "status.incomplete")}</span>}
      </span>
      <Prose text={m.content} />
      {meta.kind === "engine.result" && PART_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <View3D executionId={meta.execution_id} />
      )}
      {meta.kind === "engine.result" && status === "completed" && FORGE_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <ViewForge executionId={meta.execution_id} />
      )}
      {meta.kind === "engine.result" && status === "completed" && STUDIO_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <OpenStudio executionId={meta.execution_id} />
      )}
      {meta.kind === "engine.result" && status === "completed" && FEA_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <ViewFea executionId={meta.execution_id} />
      )}
      {meta.kind === "engine.result" && status === "completed" && DRAWING_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <ViewDrawing executionId={meta.execution_id} />
      )}
      {meta.kind === "engine.result" && status === "completed" && PATH_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <ViewPaths executionId={meta.execution_id} />
      )}
      {meta.kind === "engine.result" && status === "completed" && ELECTRONICS_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <ViewElectronics executionId={meta.execution_id} />
      )}
      {meta.kind === "engine.result" && status === "completed" && MACHINE_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <ViewMachine executionId={meta.execution_id} />
      )}
      {meta.kind === "engine.result" && status === "completed" && OPT_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <ViewOpt executionId={meta.execution_id} />
      )}
      {meta.kind === "engine.result" && status === "completed" && MB_TOOLS.has(String(meta.tool_id)) && typeof meta.execution_id === "string" && (
        <ViewMultibody executionId={meta.execution_id} />
      )}
      {plan && <PlanCard plan={plan} onChanged={reload} />}
      {status !== "completed" && task && <Cause error={task.error} />}
      {task && <Verification v={task.verification as Partial<VerificationResult>} />}
    </li>
  );
});

/** Where the reply was produced: a hosted model (the conversation left this device) or this device. */
export function Egress({ provider, leaves, cost }: { provider?: string | null; leaves?: unknown; cost?: unknown }) {
  const { t } = useI18n();
  if (typeof leaves !== "boolean" || !provider) return null;
  const name = provider.charAt(0).toUpperCase() + provider.slice(1);
  const text = !leaves
    ? t("chat.egress.local")
    : cost === "owner_free_tier"
      ? t("chat.egress.free_tier").replace("{provider}", name)
      : t("chat.egress.remote").replace("{provider}", name);
  return (
    <span className="vx-tag vx-egress" data-egress={leaves ? "leaves" : "local"} data-testid="egress">
      {text}
    </span>
  );
}

function Live({ l }: { l: LiveRequest }) {
  const { t } = useI18n();
  const plan = l.plan && l.plan.status !== "skipped" ? l.plan : undefined;
  return (
    <>
      <li className="vx-chat-msg" data-role="user" data-live="true">
        <span className="vx-chat-who">
          {t("chat.you")}
          {l.localOnly && <span className="vx-tag vx-egress" data-egress="local" data-testid="local-only-tag">{t("chat.local_only_tag")}</span>}
        </span>
        <p dir="auto">{l.content}</p>
        <Stages phases={l.phases} final={!!l.outcome} />
        {!l.outcome && l.phase === "executing" && l.tool && MACHINE_TOOLS.has(l.tool) && <Suspense fallback={null}><Progress /></Suspense>}
        {l.reattached && !l.outcome && <p className="vx-chat-meta">{t("chat.reattached")}</p>}
        {l.interrupted && !l.outcome && <p className="vx-chat-cause" role="status">{t("conn.reconnecting")}</p>}
      </li>
      {(l.text || plan) && (
        <li className="vx-chat-msg" data-role="assistant" data-live="true" data-testid="live-answer" aria-busy={!l.outcome}>
          <span className="vx-chat-who">
            {t(l.engine ? "chat.engine" : "chat.model")}
            {l.engine ? ` · ${l.engine}` : ""}
            {l.provider ? ` · ${l.provider}/${l.model}` : ""}
            {l.fallback ? ` · ${t("chat.fallback")}` : ""}
            <Egress provider={l.provider} leaves={l.leavesDevice} cost={l.costStatus} />
          </span>
          {l.text && <Prose text={l.text} />}
          {plan && <PlanCard plan={plan} />}
          {l.outcome === "completed" && <Verification v={l.verification} />}
        </li>
      )}
      {l.outcome && l.outcome !== "completed" && (
        <li className="vx-chat-msg" data-role="notice" data-live="true">
          <span className="vx-chat-who">{t("chat.notice")}</span>
          {l.notice && <p dir="auto">{l.notice}</p>}
          <Cause error={l.error} outcome={l.outcome} />
        </li>
      )}
    </>
  );
}

/** Five or more lines with separated numbers: measurements, most likely. */
export const isTable = (s: string) => s.length > 20 && s.split("\n").filter((x) => /\d *[,;\t]|[,;\t] *[-\d]/.test(x.slice(0, 200))).length >= 4;

function Composer({ autoFocus, draft = "" }: { autoFocus: boolean; draft?: string }) {
  const { t } = useI18n();
  const store = useChatStore();
  const connection = useChat((s) => s.connection);
  const activeId = useChat((s) => s.activeId);
  // The running request of this conversation, if any (its id is a stable string).
  const running = useChat((s) => s.live.find((l) => !l.outcome && l.conversationId === s.activeId)?.requestId ?? null);
  const busy = running !== null;
  const [text, setText] = useState(draft);
  // "private / local only": stays on until switched off, so a private thought is never sent by accident
  const [localOnly, setLocalOnly] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus, activeId]);
  const usable = connection !== "disabled" && connection !== "auth_failed" && connection !== "off";
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    if (store.send(text, { localOnly }).ok) setText("");
  };
  return (
    <form className="vx-chat-composer" onSubmit={submit} data-local-only={localOnly || undefined}>
      <label className="vx-chat-local" title={t("chat.local_only_hint")}>
        <input type="checkbox" checked={localOnly} onChange={(e) => setLocalOnly(e.target.checked)} data-testid="local-only" />
        <span>{t("chat.local_only")}</span>
      </label>
      <textarea
        ref={input}
        dir="auto"
        rows={2}
        value={text}
        placeholder={t("chat.placeholder")}
        aria-label={t("chat.placeholder")}
        disabled={!usable}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
        }}
      />
      {!localOnly && isTable(text) && <p className="vx-chat-local" role="note" data-testid="table-note">{t("chat.table_note")}</p>}
      {running && (
        <button type="button" className="vx-btn" onClick={() => store.cancel(running)}>
          {t("chat.cancel")}
        </button>
      )}
      <button type="submit" className="vx-send" disabled={!usable || busy || !text.trim()} aria-label={t("chat.send")} title={busy ? t("chat.busy") : t("chat.send")}>
        <IconSend size={20} strokeWidth={1.6} />
      </button>
    </form>
  );
}

function ProjectLocalOnly({ projectId }: { projectId: string | null }) {
  const { t } = useI18n();
  const store = useChatStore();
  const project = useChat((s) => s.projects.find((p) => p.id === projectId));
  const [error, setError] = useState<string | null>(null);
  if (!project) return null;
  const on = projectLocalOnly(project);
  return (
    <label className="vx-chat-local" title={t("chat.project_local_only_hint")}>
      <input
        type="checkbox"
        checked={on}
        data-testid="project-local-only"
        onChange={(e) => {
          setError(null);
          const next = e.target.checked;
          // lifting the mark lets this project's earlier conversation reach the hosted model
          if (!next && !window.confirm(t("chat.project_local_only_off").replace("{name}", project.name))) return;
          store.setProjectLocalOnly(project.id, next).catch((err: unknown) => setError(String(err)));
        }}
      />
      <span>{t("chat.project_local_only").replace("{name}", project.name)}</span>
      {error && <small className="vx-chat-cause">{error}</small>}
    </label>
  );
}

function Sidebar() {
  const { t } = useI18n();
  const store = useChatStore();
  const conversations = useChat((s) => s.conversations);
  const projects = useChat((s) => s.projects);
  const activeId = useChat((s) => s.activeId);
  const draftProjectId = useChat((s) => s.draftProjectId);
  const loadError = useChat((s) => s.loadError);
  const projectName = (id: string | null) => projects.find((p) => p.id === id)?.name;
  return (
    <aside className="vx-chat-side" aria-label={t("chat.history")}>
      <button type="button" className="vx-btn" aria-pressed={activeId === null} onClick={() => store.newConversation(draftProjectId)}>
        {t("chat.new")}
      </button>
      {activeId === null && projects.length > 0 && (
        <label className="vx-chat-project">
          <span>{t("chat.project")}</span>
          <select value={draftProjectId ?? ""} onChange={(e) => store.setDraftProject(e.target.value || null)}>
            <option value="">{t("chat.no_project")}</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        </label>
      )}
      <ProjectLocalOnly projectId={activeId === null ? draftProjectId : (conversations.find((c) => c.id === activeId)?.project_id ?? null)} />
      <h3>{t("chat.history")}</h3>
      {loadError && <p className="vx-chat-cause">{t("chat.load_error")}: {loadError}</p>}
      {conversations.length === 0 && !loadError && <p className="vx-note">{t("chat.history_empty")}</p>}
      <ul>
        {conversations.map((c) => (
          <li key={c.id}>
            <button type="button" aria-current={c.id === activeId ? "true" : undefined} onClick={() => store.select(c.id)}>
              <span dir="auto">{c.title || "—"}</span>
              <small>
                {c.message_count} {t("chat.messages")}
                {c.project_id ? ` · ${projectName(c.project_id) ?? t("chat.project")}` : ""}
                {c.project_id && projectLocalOnly(projects.find((p) => p.id === c.project_id)) ? ` · ${t("chat.local_only_tag")}` : ""}
              </small>
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}

const EMPTY_MESSAGES: StoredMessage[] = [];
const EMPTY_TASKS: TaskRecord[] = [];

function Log() {
  const { t } = useI18n();
  const activeId = useChat((s) => s.activeId);
  const stored = useChat((s) => (s.activeId ? s.messages[s.activeId] : undefined) ?? EMPTY_MESSAGES);
  const tasks = useChat((s) => (s.activeId ? s.tasks[s.activeId] : undefined) ?? EMPTY_TASKS);
  const allLive = useChat((s) => s.live);
  const live = useMemo(() => allLive.filter((l) => l.conversationId === activeId), [allLive, activeId]);
  const byRequest = useMemo(() => new Map(tasks.map((x) => [x.request_id, x])), [tasks]);
  const liveIds = useMemo(() => new Set(live.map((l) => l.requestId)), [live]);
  const shown = stored.filter((m) => !liveIds.has(String(m.metadata.request_id ?? "")));
  const end = useRef<HTMLLIElement>(null);
  const lastText = live[live.length - 1]?.text.length ?? 0;
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [shown.length, live.length, lastText]);
  if (!shown.length && !live.length) return <p className="vx-note vx-chat-empty">{t("chat.empty")}</p>;
  return (
    <ol className="vx-chat-log" aria-live="polite" data-testid="chat-log">
      {shown.map((m) => (
        <Stored key={m.id} m={m} task={byRequest.get(String(m.metadata.request_id ?? ""))} />
      ))}
      {live.map((l) => (
        <Live key={l.requestId} l={l} />
      ))}
      <li ref={end} aria-hidden className="vx-chat-end" />
    </ol>
  );
}

function ConnectionLine() {
  const k = useKey();
  const connection = useChat((s) => s.connection);
  return (
    <p className="vx-chat-conn" data-connection={connection} data-testid="chat-connection">
      {k(`conn.${connection}`, "conn.off")}
    </p>
  );
}

/** ``draft`` is put into the text field, not sent. */
export function ConversationDrawer({ onClose, draft }: { onClose: () => void; draft?: string }) {
  const { t } = useI18n();
  return (
    <Drawer title={t("chat.title")} onClose={onClose} wide>
      <div className="vx-chat">
        <Sidebar />
        <section className="vx-chat-main">
          <ConnectionLine />
          <Log />
          <Composer autoFocus draft={draft} />
        </section>
      </div>
    </Drawer>
  );
}
