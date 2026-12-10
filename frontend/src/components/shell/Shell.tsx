import { useCallback, useEffect, useMemo, useState, useSyncExternalStore, type ComponentType, type FormEvent } from "react";
import { useLatestEvent, usePolling } from "../../api/hooks";
import type { ApprovalItem, CapabilitiesResponse, SystemStatus } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { chatCoreState } from "../../chat/energy";
import type { ChatStore } from "../../chat/store";
import { ChatContext } from "../../chat/useChat";
import { ConversationDrawer } from "../chat/ConversationDrawer";
import {
  IconAgents, IconBell, IconBrain, IconCube, IconHierarchy, IconDatabase, IconFolder, IconGear, IconGrid,
  IconHome, IconLayers, IconMic, IconNodes, IconSend, IconTerminal,
} from "../icons";
import { ActivityPanel } from "../panels/ActivityPanel";
import { Drawer, KV } from "../panels/Drawer";
import { IntelligencePanel } from "../panels/IntelligencePanel";
import { GraphSvg, KnowledgeGraphPanel } from "../panels/KnowledgeGraphPanel";
import { layoutCapabilityGraph } from "../panels/graphLayout";
import { maturityKey, ModulesPanel } from "../panels/ModulesPanel";
import { SystemPanel } from "../panels/SystemPanel";
import { ICON } from "../../theme/tokens";
import { TasksPanel } from "../panels/TasksPanel";
import { ScreenHost } from "../screens/ScreenHost";
import type { ScreenActions, ScreenData, ScreenId } from "../screens/types";
import { applyAccent, isOfferedAccent, saveCoreTier, storedAccent, storedCoreTier, type CoreTierSetting } from "../../theme/accent";
import { toCoreState } from "../../orb/states";
import { Frame } from "../ui/Frame";
import { Wordmark } from "../ui/Wordmark";
import { Backdrop } from "./Backdrop";
import { CoreSlot } from "./CoreSlot";
import { stageStyle, type StageFit } from "./stage";

type Icon = ComponentType<{ size?: number; strokeWidth?: number }>;

// `to`: the design-sheet screen the item opens (null = the dashboard itself)
const RAIL: { key: MessageKey; Icon: Icon; y: number; x: number; to: ScreenId | null }[] = [
  // icon centres measured on the reference (fit_icons.cjs); the active item is drawn 1 px left
  { key: "dock.dash", Icon: IconHome, x: 100, y: 157.5, to: null },
  { key: "dock.research", Icon: IconLayers, x: 87, y: 229.5, to: "research" },
  { key: "dock.agents", Icon: IconNodes, x: 77.5, y: 300, to: "agents" },
  { key: "dock.tools", Icon: IconTerminal, x: 76, y: 369, to: "device" },
  { key: "dock.projects", Icon: IconFolder, x: 76.5, y: 438, to: "planner" },
  { key: "dock.memory", Icon: IconDatabase, x: 84, y: 509.5, to: "memory" },
  { key: "rail.brain", Icon: IconBrain, x: 98, y: 579, to: "models" },
];

// x = icon centre measured on the reference (fit_icons.cjs)
const DOCK: { key: MessageKey; Icon: Icon; x: number; to: ScreenId | null }[] = [
  { key: "dock.dash", Icon: IconGrid, x: 275.7, to: null },
  { key: "dock.research", Icon: IconLayers, x: 464.2, to: "research" },
  { key: "dock.projects", Icon: IconFolder, x: 674.7, to: "planner" },
  { key: "dock.agents", Icon: IconAgents, x: 882.2, to: "agents" },
  { key: "dock.tools", Icon: IconTerminal, x: 1079.2, to: "device" },
  { key: "dock.memory", Icon: IconDatabase, x: 1264.2, to: "memory" },
];
const DOCK_DIVIDERS = [397, 609, 817, 1012, 1200];

const fmtMb = (mb: number | null) => (mb === null ? "—" : mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`);

function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return now;
}

type DrawerKind = "system" | "modules" | "guardian" | "graph" | "chat" | null;

interface ShellProps {
  fit: StageFit;
  /** The conversation, owned by the app so that it survives a return to the home screen. */
  chat: ChatStore;
  /** Return to the home screen (Esc when no drawer or screen is open). */
  onHome: () => void;
}

/**
 * The workspaces view: today the full dashboard and every screen it opens. It is never shown by default;
 * the owner opens it from the home screen (Orb or Ctrl/⌘+K). The Orb in its centre is the app-level
 * `OrbLayer` at `DASHBOARD_PLACEMENT`; this view draws no orb, pedestal or floor of its own.
 */
export function Shell({ fit, chat, onHome }: ShellProps) {
  const { t, lang } = useI18n();
  const status = usePolling<SystemStatus>("/system/status", 2000);
  const caps = usePolling<CapabilitiesResponse>("/capabilities", 60000);
  // pending requests plus approved ones that have not run yet (shown checked in Tasks)
  const approvals = usePolling<{ items: ApprovalItem[] }>("/guardian/approvals?include=approved", 3000);
  const coreEvent = useLatestEvent("core.state");
  const now = useNow();
  const [drawer, setDrawer] = useState<DrawerKind>(null);
  const [screenId, setScreenId] = useState<ScreenId | null>(null);
  const [accent, setAccentState] = useState(storedAccent);
  const [coreTier, setCoreTierState] = useState<CoreTierSetting>(storedCoreTier);
  const [command, setCommand] = useState("");
  const chatState = useSyncExternalStore(chat.subscribe, () => chatCoreState(chat.getState()));
  const chatConnection = useSyncExternalStore(chat.subscribe, () => chat.getState().connection);

  // Accent chosen in Settings > Appearance (stored per browser); the default leaves tokens.css alone.
  useEffect(() => applyAccent(accent, false), [accent]);

  const s = status.data;
  // Conversation is offered only when the backend says so (it is off in the preview profile).
  useEffect(() => chat.setEnabled(s?.chat_enabled), [chat, s?.chat_enabled]);
  const chatUsable = s?.chat_enabled === true && chatConnection !== "auth_failed" && chatConnection !== "disabled";

  const level = status.error ? "danger" : !s ? "warn" : s.guardian.audit_ok ? "ok" : "danger";
  const label = status.error ? t("status.offline") : s?.guardian.audit_ok === false ? t("status.degraded") : t("status.operational");
  const coreState = status.error ? "error" : s && !s.guardian.audit_ok ? "alert" : (chatState ?? toCoreState(coreEvent?.payload.state));
  const openItems = approvals.data?.items ?? [];
  const pending = openItems.filter((a) => a.status === "pending");
  const canResolve = s?.admin_actions_enabled ?? false;
  const locale = lang === "ar" ? "ar" : "en-US";
  const date = now.toLocaleDateString(locale, { weekday: "short", month: "short", day: "numeric", year: "numeric" }).toUpperCase();
  const time = now.toLocaleTimeString(locale, { hour12: false });
  // Esc returns home only when nothing is open: drawers and screens close themselves on Esc first.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && drawer === null && screenId === null) onHome();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer, screenId, onHome]);
  const close = useCallback(() => {
    setDrawer(null);
    chat.dismissAlert(); // the outcome has been seen in the conversation
  }, [chat]);
  const submitCommand = (e: FormEvent) => {
    e.preventDefault();
    if (!chatUsable) return;
    if (command.trim() && chat.send(command).ok) setCommand("");
    setDrawer("chat");
  };
  const screenActions: ScreenActions = {
    open: setScreenId,
    close: () => setScreenId(null),
    openGuardian: () => {
      setScreenId(null);
      setDrawer("guardian");
    },
    accent,
    setAccent: (hex) => {
      if (!isOfferedAccent(hex)) return; // only the warm accents of the design system
      applyAccent(hex);
      setAccentState(hex.toLowerCase());
    },
    coreTier,
    setCoreTier: (v) => {
      saveCoreTier(v);
      setCoreTierState(v);
    },
  };
  const screenData: ScreenData = { status: s, caps: caps.data, approvals: openItems, coreState, canResolve, level };
  const go = (to: ScreenId | null) => setScreenId(to);
  const bigGraph = useMemo(() => (drawer === "graph" && caps.data ? layoutCapabilityGraph(caps.data.items, 320, 1.8) : null), [drawer, caps.data]);

  return (
    <ChatContext.Provider value={chat}>
      <div className="vx-stage vx-workspaces" style={stageStyle(fit)} data-view="workspaces">
        <Backdrop />

        <header className="vx-top">
          <div className="vx-logo-box"><span className="vx-logo"><Wordmark /></span></div>
          <span className="vx-top-sep" />
          <div className="vx-top-meta">
          <span className="vx-profile" title={t("top.profile")}>{(s?.profile ?? "—").toUpperCase()}</span>
          <span className="vx-slash">/</span>
          <span className="vx-status" data-testid="status" title={s ? `${t("guardian.audit")}: ${s.guardian.audit_ok ? t("guardian.intact") : t("guardian.broken")}` : undefined}>
            <span className="vx-dot" data-level={level} />
            {label}
          </span>
          </div>
          <div className="vx-top-icons">
            <button className="vx-icon-btn" onClick={() => go("agents")} title={t("scr.agents.title")} aria-label={t("scr.agents.title")}><IconHierarchy size={ICON.top.size} strokeWidth={ICON.top.stroke} /></button>
            <button className="vx-icon-btn" onClick={() => go("explain3d")} title={t("top.explain3d")} aria-label={t("top.explain3d")}><IconCube size={ICON.top.size} strokeWidth={ICON.top.stroke} /></button>
            {/* The reference bell carries no badge: the pending count is in the label, Proactive, Tasks and the Guardian drawer. */}
            <button className="vx-icon-btn" onClick={() => go("proactive")} title={`${t("scr.proactive.title")}: ${pending.length} ${t("guardian.pending").toLowerCase()}`} aria-label={`${t("top.notifications")} (${pending.length})`} data-pending={pending.length}>
              <IconBell size={ICON.top.size} strokeWidth={ICON.top.stroke} />
            </button>
            <button className="vx-icon-btn" onClick={() => go("settings")} aria-label={t("top.settings")} title={t("top.settings")}>
              <IconGear size={ICON.top.size} strokeWidth={ICON.top.stroke} />
            </button>
          </div>
          <span className="vx-top-sep r" />
          <span className="vx-date">{date}</span>
          <span className="vx-clock">{time}</span>
        </header>

        <nav className="vx-rail" aria-label="primary">
          {RAIL.map(({ key, Icon, x, y, to }) => (
            <button
              key={key}
              className="vx-rail-item"
              style={{ insetInlineStart: x - 26, top: y - 26 }}
              aria-current={screenId === to ? "page" : undefined}
              aria-label={t(key)}
              title={t(key)}
              onClick={() => go(to)}
            >
              <Icon size={ICON.rail.size} strokeWidth={ICON.rail.stroke} />
            </button>
          ))}
        </nav>

        <SystemPanel status={s} onMore={() => setDrawer("system")} />
        <ActivityPanel samples={s?.cpu_history ?? []} onMore={() => go("performance")} />
        <ModulesPanel data={caps.data} onMore={() => setDrawer("modules")} />

        <CoreSlot state={coreState} onOpen={() => go("core")} />

        <IntelligencePanel state={coreState} accent={accent} onMore={() => go("models")} />
        <TasksPanel
          approvals={openItems}
          canResolve={canResolve}
          audit={s ? { ok: s.guardian.audit_ok, records: s.guardian.audit_records } : undefined}
          onMore={() => setDrawer("guardian")}
        />
        <KnowledgeGraphPanel data={caps.data} onExpand={() => setDrawer("graph")} />

        <form className="vx-command vx-framed" data-shape="hex" onSubmit={submitCommand} title={chatUsable ? t("command.hint") : t("command.unavailable")}>
          <Frame w={877} h={74} shape="hex" cut={22} accent={440} tone="command" />
          <button type="button" className="vx-mic" disabled aria-label={`${t("command.voice")} — ${t("planned")}`}><IconMic size={ICON.mic.size} strokeWidth={ICON.mic.stroke} /></button>
          <input
            // typed text follows its own script; the empty bar keeps the page direction (frozen design)
            dir={command ? "auto" : undefined}
            value={command}
            onChange={(e) => setCommand(e.target.value)}
            placeholder={t("command.placeholder")}
            aria-label={t("command.placeholder")}
            aria-describedby="vx-cmd-note"
            disabled={!chatUsable}
          />
          <span id="vx-cmd-note" className="vx-sr">{chatUsable ? t("command.hint") : t("command.unavailable")}</span>
          <button type="submit" className="vx-send" disabled={!chatUsable} aria-label={chatUsable ? t("command.send") : `${t("command.send")} — ${t("command.unavailable")}`}><IconSend size={ICON.send.size} strokeWidth={ICON.send.stroke} /></button>
        </form>

        <nav className="vx-dock" aria-label="sections">
          {DOCK.map(({ key, Icon, x, to }) => (
            <button
              key={key}
              style={{ insetInlineStart: x - ICON.dock.size / 2 }}
              aria-current={screenId === to ? "page" : undefined}
              onClick={() => go(to)}
            >
              <Icon size={ICON.dock.size} strokeWidth={ICON.dock.stroke} />
              <span>{t(key)}</span>
            </button>
          ))}
          {DOCK_DIVIDERS.map((x) => <span key={x} className="vx-dock-sep" style={{ insetInlineStart: x }} />)}
          <span className="vx-link-dot" data-level={status.error ? "danger" : "ok"} title={status.error ? t("status.offline") : t("link.live")} />
        </nav>

        <ScreenHost id={screenId} data={screenData} actions={screenActions} />
      </div>

      {drawer === "system" && s && (
        <Drawer title={t("system.details")} onClose={close}>
          <KV label={t("system.profile")} value={`${s.profile} · v${s.version}`} />
          <KV label={t("system.environment")} value={s.environment} />
          <KV label={t("system.cpu_model")} value={`${s.hardware.cpu_count}× ${s.hardware.cpu_model ?? s.hardware.arch}`} />
          <KV label={t("system.memory")} value={`${fmtMb(s.hardware.mem_available_mb)} / ${fmtMb(s.hardware.mem_total_mb)}`} />
          <KV label={t("system.disk")} value={fmtMb(s.hardware.disk_free_mb)} />
          <KV label={t("system.process")} value={s.hardware.process_rss_mb === null ? "—" : `${s.hardware.process_rss_mb} MB`} />
          <KV label={t("system.tier")} value={s.hardware.recommended_hud_tier} />
          <KV label={t("system.uptime")} value={`${Math.round(s.uptime_s)} s`} />
        </Drawer>
      )}
      {drawer === "modules" && caps.data && (
        <Drawer title={t("modules.all")} onClose={close} wide>
          <ul className="vx-cap-list">
            {caps.data.items.map((c) => (
              <li key={c.id} title={[`${t("phase")} ${c.phase}`, c.priority, caps.data?.labels[c.maturity], c.notes].filter(Boolean).join(" · ")}>
                <span>{c.name}</span>
                <span className="vx-tag" data-built={maturityKey(c.maturity) === "modules.built"}>
                  {c.maturity} · {t(maturityKey(c.maturity))}
                </span>
              </li>
            ))}
          </ul>
        </Drawer>
      )}
      {drawer === "guardian" && (
        <Drawer title={t("panel.guardian")} onClose={close}>
          {s && (
            <KV
              label={t("guardian.audit")}
              value={
                <span data-ok={s.guardian.audit_ok} className="vx-audit">
                  {s.guardian.audit_ok ? t("guardian.intact") : t("guardian.broken")} · {s.guardian.audit_records} {t("guardian.records")}
                </span>
              }
            />
          )}
          <KV label={t("guardian.pending")} value={pending.length} />
          {pending.map((a) => (
            <KV key={a.id} label={`${a.tool} (${a.risk})`} value={`${a.actor} — ${a.summary || a.reason}`} />
          ))}
          {s && !canResolve && <p className="vx-note">{t("guardian.readonly")}</p>}
        </Drawer>
      )}
      {drawer === "chat" && <ConversationDrawer onClose={close} />}
      {drawer === "graph" && bigGraph && (
        <Drawer title={t("graph.title")} onClose={close} wide>
          <p className="vx-note">{t("graph.hint")}</p>
          <GraphSvg nodes={bigGraph.nodes} edges={bigGraph.edges} width={1000} height={560} pad={30} labels />
        </Drawer>
      )}
    </ChatContext.Provider>
  );
}
