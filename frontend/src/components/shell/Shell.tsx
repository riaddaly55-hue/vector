import { useCallback, useEffect, useLayoutEffect, useMemo, useState, type ComponentType } from "react";
import { useLatestEvent, usePolling } from "../../api/hooks";
import type { ApprovalItem, CapabilitiesResponse, SystemStatus } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { EnergyCore, toCoreState } from "../core/EnergyCore";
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
import { Backdrop } from "./Backdrop";

export const STAGE = { width: 1600, height: 900 };

type Icon = ComponentType<{ size?: number; strokeWidth?: number }>;

const RAIL: { key: MessageKey; Icon: Icon; y: number; x: number }[] = [
  // icon centres measured on the reference (fit_icons.cjs); the active item is drawn 1 px left
  { key: "dock.dash", Icon: IconHome, x: 100, y: 157.5 },
  { key: "dock.research", Icon: IconLayers, x: 87, y: 229.5 },
  { key: "dock.agents", Icon: IconNodes, x: 77.5, y: 300 },
  { key: "dock.tools", Icon: IconTerminal, x: 76, y: 369 },
  { key: "dock.projects", Icon: IconFolder, x: 76.5, y: 438 },
  { key: "dock.memory", Icon: IconDatabase, x: 84, y: 509.5 },
  { key: "rail.brain", Icon: IconBrain, x: 98, y: 579 },
];

// x = icon centre measured on the reference (fit_icons.cjs)
const DOCK: { key: MessageKey; Icon: Icon; x: number }[] = [
  { key: "dock.dash", Icon: IconGrid, x: 275.7 },
  { key: "dock.research", Icon: IconLayers, x: 464.2 },
  { key: "dock.projects", Icon: IconFolder, x: 674.7 },
  { key: "dock.agents", Icon: IconAgents, x: 882.2 },
  { key: "dock.tools", Icon: IconTerminal, x: 1079.2 },
  { key: "dock.memory", Icon: IconDatabase, x: 1264.2 },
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

/** Scale the 1600×900 design stage to fit the window, preserving proportions. */
function useStageScale(): number {
  const [scale, setScale] = useState(1);
  useLayoutEffect(() => {
    const fit = () => setScale(Math.min(window.innerWidth / STAGE.width, window.innerHeight / STAGE.height) || 1);
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);
  return scale;
}

type DrawerKind = "system" | "modules" | "guardian" | "graph" | null;

export function Shell() {
  const { t, lang, setLang } = useI18n();
  const status = usePolling<SystemStatus>("/system/status", 2000);
  const caps = usePolling<CapabilitiesResponse>("/capabilities", 60000);
  // pending requests plus approved ones that have not run yet (shown checked in Tasks)
  const approvals = usePolling<{ items: ApprovalItem[] }>("/guardian/approvals?include=approved", 3000);
  const coreEvent = useLatestEvent("core.state");
  const now = useNow();
  const scale = useStageScale();
  const [drawer, setDrawer] = useState<DrawerKind>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const s = status.data;

  const level = status.error ? "danger" : !s ? "warn" : s.guardian.audit_ok ? "ok" : "danger";
  const label = status.error ? t("status.offline") : s?.guardian.audit_ok === false ? t("status.degraded") : t("status.operational");
  const coreState = status.error ? "error" : s && !s.guardian.audit_ok ? "alert" : toCoreState(coreEvent?.payload.state);
  const openItems = approvals.data?.items ?? [];
  const pending = openItems.filter((a) => a.status === "pending");
  const canResolve = s?.admin_actions_enabled ?? false;
  const locale = lang === "ar" ? "ar" : "en-US";
  const date = now.toLocaleDateString(locale, { weekday: "short", month: "short", day: "numeric", year: "numeric" }).toUpperCase();
  const time = now.toLocaleTimeString(locale, { hour12: false });
  const close = useCallback(() => setDrawer(null), []);
  const bigGraph = useMemo(() => (drawer === "graph" && caps.data ? layoutCapabilityGraph(caps.data.items, 320, 1.8) : null), [drawer, caps.data]);

  return (
    <div className="vx-viewport">
      <div
        className="vx-stage"
        style={{ width: STAGE.width, height: STAGE.height, transform: `translate(-50%, -50%) scale(${scale})` }}
      >
        <Backdrop />

        <header className="vx-top">
          <div className="vx-logo-box"><span className="vx-logo">V.E.C.T.O.R.</span></div>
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
            <button className="vx-icon-btn" disabled title={`${t("dock.agents")} — ${t("planned")}`} aria-label={t("dock.agents")}><IconHierarchy size={ICON.top.size} strokeWidth={ICON.top.stroke} /></button>
            <button className="vx-icon-btn" disabled title={`${t("top.explain3d")} — ${t("planned")}`} aria-label={t("top.explain3d")}><IconCube size={ICON.top.size} strokeWidth={ICON.top.stroke} /></button>
            {/* The reference bell carries no badge: the pending count is in the label, the Tasks panel and the Guardian drawer. */}
            <button className="vx-icon-btn" onClick={() => setDrawer("guardian")} title={`${t("panel.guardian")}: ${pending.length} ${t("guardian.pending").toLowerCase()}`} aria-label={`${t("top.notifications")} (${pending.length})`} data-pending={pending.length}>
              <IconBell size={ICON.top.size} strokeWidth={ICON.top.stroke} />
            </button>
            <button className="vx-icon-btn" onClick={() => setSettingsOpen((o) => !o)} aria-expanded={settingsOpen} aria-label={t("top.settings")} title={t("top.settings")}>
              <IconGear size={ICON.top.size} strokeWidth={ICON.top.stroke} />
            </button>
            {settingsOpen && (
              <div className="vx-popover" role="menu">
                <button role="menuitem" onClick={() => { setLang(lang === "en" ? "ar" : "en"); setSettingsOpen(false); }}>
                  {t("lang.switch")}
                </button>
              </div>
            )}
          </div>
          <span className="vx-top-sep r" />
          <span className="vx-date">{date}</span>
          <span className="vx-clock">{time}</span>
        </header>

        <nav className="vx-rail" aria-label="primary">
          {RAIL.map(({ key, Icon, x, y }, i) => (
            <button
              key={key}
              className="vx-rail-item"
              style={{ left: x - 26, top: y - 26 }}
              aria-current={i === 0 ? "page" : undefined}
              aria-label={t(key)}
              title={i === 0 ? t(key) : `${t(key)} — ${t("planned")}`}
              disabled={i !== 0}
            >
              <Icon size={ICON.rail.size} strokeWidth={ICON.rail.stroke} />
            </button>
          ))}
        </nav>

        <SystemPanel status={s} onMore={() => setDrawer("system")} />
        <ActivityPanel samples={s?.cpu_history ?? []} />
        <ModulesPanel data={caps.data} onMore={() => setDrawer("modules")} />

        <EnergyCore state={coreState} tier={s?.hardware.recommended_hud_tier} />

        <IntelligencePanel state={coreState} />
        <TasksPanel
          approvals={openItems}
          canResolve={canResolve}
          audit={s ? { ok: s.guardian.audit_ok, records: s.guardian.audit_records } : undefined}
          onMore={() => setDrawer("guardian")}
        />
        <KnowledgeGraphPanel data={caps.data} onExpand={() => setDrawer("graph")} />

        <form className="vx-command" onSubmit={(e) => e.preventDefault()} title={t("command.unavailable")}>
          <button type="button" className="vx-mic" disabled aria-label={`${t("command.voice")} — ${t("planned")}`}><IconMic size={ICON.mic.size} strokeWidth={ICON.mic.stroke} /></button>
          <input placeholder={t("command.placeholder")} aria-label={t("command.placeholder")} aria-describedby="vx-cmd-note" disabled />
          <span id="vx-cmd-note" className="vx-sr">{t("command.unavailable")}</span>
          <button type="submit" className="vx-send" disabled aria-label={`${t("command.send")} — ${t("planned")}`}><IconSend size={ICON.send.size} strokeWidth={ICON.send.stroke} /></button>
        </form>

        <nav className="vx-dock" aria-label="sections">
          {DOCK.map(({ key, Icon, x }, i) => (
            <button
              key={key}
              style={{ left: x - ICON.dock.size / 2 }}
              aria-current={i === 0 ? "page" : undefined}
              disabled={i !== 0}
              title={i === 0 ? undefined : `${t(key)} — ${t("planned")}`}
            >
              <Icon size={ICON.dock.size} strokeWidth={ICON.dock.stroke} />
              <span>{t(key)}</span>
            </button>
          ))}
          {DOCK_DIVIDERS.map((x) => <span key={x} className="vx-dock-sep" style={{ left: x }} />)}
          <span className="vx-link-dot" data-level={status.error ? "danger" : "ok"} title={status.error ? t("status.offline") : t("link.live")} />
        </nav>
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
      {drawer === "graph" && bigGraph && (
        <Drawer title={t("graph.title")} onClose={close} wide>
          <p className="vx-note">{t("graph.hint")}</p>
          <GraphSvg nodes={bigGraph.nodes} edges={bigGraph.edges} width={1000} height={560} pad={30} labels />
        </Drawer>
      )}
    </div>
  );
}
