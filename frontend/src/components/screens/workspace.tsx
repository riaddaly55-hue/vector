/*
 * Workspace screens of the design sheet: models, agents, memory, planner, perception, device and
 * research. Geometry is in window px measured on the sheet; content is live backend data
 * (capability registry, Guardian items, hardware profile). Nothing here is a fixture.
 */
import { useMemo } from "react";
import type { Capability } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { IconBox, IconCheck, IconCube, IconDatabase, IconEye, IconFolder, IconGear } from "../icons";
import { maturityKey } from "../panels/ModulesPanel";
import { FrameBrackets, GanttCard, Laptop, LayerCube, MemoryStack } from "./illustrations";
import { at, mid, ScreenWindow, type HeaderSpec, type NavItem, type NavSpec, type SIcon } from "./ScreenWindow";
import {
  IconApps, IconAtom, IconBolt, IconBook, IconCalendar, IconChat, IconCheckCircle, IconChecklist, IconChip,
  IconCode, IconCommand, IconDevices, IconEyeCircle, IconFile, IconFlow, IconFrame, IconGlobe,
  IconHistory, IconLink, IconMic2, IconMonitor, IconPlug, IconRoute, IconScan, IconSliders, IconStar,
  IconTarget, IconText, IconUser, IconAlarm,
} from "./screenIcons";
import { capById, isBuilt, type ScreenId, type ScreenProps } from "./types";

/** Maturity label of a capability ("Planned" / "In progress" / "Built"). */
export function useMaturity() {
  const { t } = useI18n();
  // a capability missing from the registry is shown as unknown, never as planned or built
  return (c: Capability | undefined) => (c ? t(maturityKey(c.maturity)) : "—");
}

const capTitle = (c: Capability | undefined) => (c ? `${c.name} · ${c.maturity}` : undefined);

/** Nav items: the first is the screen itself; `to` opens another screen; the rest are planned. */
function navItems(items: { key: MessageKey; Icon: SIcon; to?: ScreenId }[], open: (id: ScreenId) => void): NavItem[] {
  return items.map((it, i) => ({ key: it.key, Icon: it.Icon, active: i === 0, onSelect: it.to ? () => open(it.to as ScreenId) : undefined }));
}

/* ------------------------------------------------------------------ models */

const MODEL_ROWS: { id: string; name: MessageKey; sub: MessageKey; Icon: SIcon }[] = [
  { id: "router.registry", name: "scr.models.registry", sub: "scr.models.registry.sub", Icon: IconChip },
  { id: "router.routing", name: "scr.models.router", sub: "scr.models.router.sub", Icon: IconRoute },
  { id: "router.providers", name: "scr.models.adapters", sub: "scr.models.adapters.sub", Icon: IconPlug },
  { id: "runtime.hybrid", name: "scr.models.hybrid", sub: "scr.models.hybrid.sub", Icon: IconBolt },
];

export function ModelsScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const mat = useMaturity();
  const header: HeaderSpec = { y: 12.7, brand: 20, sep: 107, title: 117, search: 362, close: 383, brandSize: 11.2 };
  const nav: NavSpec = {
    box: [14, 28, 88, 112], ys: [40.7, 62.3, 82.3, 102.7, 123], h: 20, icon: 28, label: 43,
    items: navItems([
      { key: "scr.models.models", Icon: IconCube },
      { key: "scr.models.routing", Icon: IconRoute },
      { key: "scr.models.providers", Icon: IconPlug },
      { key: "scr.models.local", Icon: IconChip },
      { key: "scr.models.settings", Icon: IconGear, to: "settings" },
    ], actions.open),
  };
  const feasible = data.status?.hardware.local_llm_feasible;
  return (
    <ScreenWindow id="models" title="scr.models.title" header={header} nav={nav} onClose={actions.close}>
      <ul className="vx-win-box vx-rows" style={at(117, 33, 198, 84)}>
        {MODEL_ROWS.map((r, i) => {
          const cap = capById(data.caps, r.id);
          const extra = r.id === "runtime.hybrid" && feasible !== undefined ? ` · ${t("scr.models.localfeasible")}: ${t(feasible ? "scr.models.yes" : "scr.models.no")}` : "";
          return (
            <li key={r.id} className="vx-mrow" style={mid(0, 11 + i * 20.9, 198, 20.9)} title={(capTitle(cap) ?? "") + extra}>
              <span className="vx-mrow-icon" style={mid(5, 10.45, 12, 12)}><r.Icon size={11} strokeWidth={2.2} /></span>
              <span className="vx-mrow-name" style={mid(28, 10.45, 64, 14)}>{t(r.name)}</span>
              <span className="vx-mrow-sub" style={mid(88, 10.45, 72, 12)}>{t(r.sub)}</span>
              <span className="vx-pill" data-built={isBuilt(cap)} style={mid(160, 10.45, 33, 14)}>{mat(cap)}</span>
            </li>
          );
        })}
      </ul>
      <span className="vx-win-text vx-auto-label" style={mid(123, 129.3, 170, 14)}>{t("scr.models.auto")}</span>
      <button type="button" role="switch" aria-checked="false" className="vx-toggle" disabled style={mid(308, 130, 25, 10)} aria-label={`${t("scr.models.auto")} — ${t("planned")}`} title={`${t("scr.models.auto")} — ${t("planned")}`}>
        <span />
      </button>
      <span className="vx-win-ill" style={at(325, 30, 66, 86)}><LayerCube /></span>
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ agents */

const AGENT_TILES: { id: string; name: MessageKey; sub: MessageKey; Icon: SIcon; to?: ScreenId }[] = [
  { id: "research.engine", name: "scr.agents.research", sub: "scr.agents.research.sub", Icon: IconUser, to: "research" },
  { id: "programming.intelligence", name: "scr.agents.coding", sub: "scr.agents.coding.sub", Icon: IconCode },
  { id: "tools.system", name: "scr.agents.computer", sub: "scr.agents.computer.sub", Icon: IconMonitor, to: "device" },
  { id: "tools.web", name: "scr.agents.browser", sub: "scr.agents.browser.sub", Icon: IconGlobe },
  { id: "tools.files", name: "scr.agents.file", sub: "scr.agents.file.sub", Icon: IconFile },
  { id: "tools.vision", name: "scr.agents.vision", sub: "scr.agents.vision.sub", Icon: IconEye, to: "perception" },
  { id: "integrations.adapters", name: "scr.agents.comms", sub: "scr.agents.comms.sub", Icon: IconChat },
  { id: "autopilot.project", name: "scr.agents.auto", sub: "scr.agents.auto.sub", Icon: IconCommand },
];

export function AgentsScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const mat = useMaturity();
  const header: HeaderSpec = { y: 12.3, brand: 21, sep: 112, title: 124, search: 387, close: 411, brandSize: 11.7 };
  const nav: NavSpec = {
    box: [14, 28, 83, 110], ys: [40, 64.3, 86.7, 109.3], h: 21, icon: 30, label: 44,
    items: navItems([
      { key: "scr.agents.agents", Icon: IconTarget },
      { key: "scr.agents.workflows", Icon: IconFlow },
      { key: "scr.agents.automation", Icon: IconSliders },
      { key: "scr.agents.schedules", Icon: IconCalendar, to: "planner" },
    ], actions.open),
  };
  return (
    <ScreenWindow id="agents" title="scr.agents.title" header={header} nav={nav} onClose={actions.close}>
      {AGENT_TILES.map((a, i) => {
        const cap = capById(data.caps, a.id);
        const style = at(106 + (i % 4) * 79, i < 4 ? 29 : 87, 74, 51);
        const body = (
          <>
            <span className="vx-tile-icon"><a.Icon size={12.5} strokeWidth={2} /></span>
            <span className="vx-tile-name">{t(a.name)}</span>
            <span className="vx-tile-sub">{t(a.sub)}</span>
            <span className="vx-sr">{mat(cap)}</span>
          </>
        );
        const title = [capTitle(cap), mat(cap)].filter(Boolean).join(" — ");
        return a.to ? (
          <button key={a.id} type="button" className="vx-tile" data-cap={a.id} style={style} title={title} onClick={() => actions.open(a.to as ScreenId)}>{body}</button>
        ) : (
          <div key={a.id} className="vx-tile" data-cap={a.id} style={style} title={title}>{body}</div>
        );
      })}
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ memory */

const MEMORY_ROWS: { id: string; name: MessageKey; Icon: SIcon }[] = [
  { id: "memory.short_long", name: "scr.memory.short", Icon: IconTarget },
  { id: "memory.short_long", name: "scr.memory.long", Icon: IconDatabase },
  { id: "memory.retrieval", name: "scr.memory.episodic", Icon: IconCalendar },
  { id: "memory.knowledge_graph", name: "scr.memory.semantic", Icon: IconAtom },
  { id: "memory.short_long", name: "scr.memory.project", Icon: IconFolder },
];

export function MemoryScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const mat = useMaturity();
  const header: HeaderSpec = { y: 12.7, brand: 23, sep: 112, title: 124, search: 362, close: 383, brandSize: 10.8 };
  const nav: NavSpec = {
    box: [18, 27, 85, 98], ys: [36.7, 55.7, 74.7, 93.7, 112], h: 17, icon: 33, label: 50,
    items: navItems([
      { key: "scr.memory.memory", Icon: IconFrame },
      { key: "scr.memory.knowledge", Icon: IconTarget, to: "research" },
      { key: "scr.memory.projects", Icon: IconFolder },
      { key: "scr.memory.history", Icon: IconHistory },
      { key: "scr.memory.favorites", Icon: IconStar },
    ], actions.open),
  };
  const ys = [9.3, 26.3, 43.7, 62, 80.3];
  return (
    <ScreenWindow id="memory" title="scr.memory.title" header={header} nav={nav} onClose={actions.close}>
      <ul className="vx-win-box vx-rows" style={at(122, 31, 191, 91)}>
        {MEMORY_ROWS.map((r, i) => {
          const cap = capById(data.caps, r.id);
          return (
            <li key={r.name} className="vx-mrow vx-memrow" style={mid(0, ys[i] ?? 0, 191, 17.6)} title={capTitle(cap)}>
              <span className="vx-mrow-icon" style={mid(7.5, 8.8, 11, 11)}><r.Icon size={10} strokeWidth={2.3} /></span>
              <span className="vx-mrow-name" style={mid(29, 8.8, 110, 13)}>{t(r.name)}</span>
              <span className="vx-mrow-value" data-built={isBuilt(cap)} style={mid(120, 8.8, 63, 13)}>{mat(cap)}</span>
            </li>
          );
        })}
      </ul>
      <span className="vx-win-ill" style={at(327, 29, 62, 84)}><MemoryStack /></span>
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ planner */

/** Built share of each of the first roadmap phases (for the Plan card). */
function phaseFractions(items: Capability[], n: number): { phase: number; built: number; total: number }[] {
  const by = new Map<number, { built: number; total: number }>();
  for (const c of items) {
    const e = by.get(c.phase) ?? { built: 0, total: 0 };
    e.total += 1;
    if (isBuilt(c)) e.built += 1;
    by.set(c.phase, e);
  }
  return [...by.entries()].sort((a, b) => a[0] - b[0]).slice(0, n).map(([phase, e]) => ({ phase, ...e }));
}

export function PlannerScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const header: HeaderSpec = { y: 11.3, brand: 19, sep: 112, title: 126, search: 391, close: 413, brandSize: 11.5 };
  const nav: NavSpec = {
    box: [14, 28, 88, 96], ys: [35, 54, 74, 92.7, 111], h: 16, icon: 34, label: 50,
    items: navItems([
      { key: "scr.planner.tasks", Icon: IconChecklist },
      { key: "scr.planner.planner", Icon: IconFrame },
      { key: "scr.planner.calendar", Icon: IconCalendar },
      { key: "scr.planner.reminders", Icon: IconAlarm },
      { key: "scr.planner.goals", Icon: IconTarget },
    ], actions.open),
  };
  const phases = useMemo(() => phaseFractions(data.caps?.items ?? [], 6), [data.caps]);
  const rows = data.approvals.slice(0, 5);
  const ys = [10.7, 27.3, 45.3, 62.7, 80.3];
  const planTitle = `${t("scr.planner.phases")}: ${phases.map((p) => `${t("phase")} ${p.phase} ${p.built}/${p.total}`).join(", ")}`;
  return (
    <ScreenWindow id="planner" title="scr.planner.title" header={header} nav={nav} onClose={actions.close}>
      <ul className="vx-win-box vx-rows vx-plan-list" style={at(117, 30, 205, 92)}>
        {rows.map((a, i) => {
          const done = a.status === "approved";
          return (
            <li key={a.id} className="vx-prow" data-done={done} style={mid(0, ys[i] ?? 0, 205, 17.5)} title={`${a.tool} · ${a.actor} · ${a.risk}`}>
              <span className="vx-pcheck" role="img" aria-label={done ? t("scr.planner.done") : t("scr.planner.open")} style={mid(11, 8.75, 10, 10)}>
                {done && <IconCheck size={8} strokeWidth={3.2} />}
              </span>
              <span className="vx-prow-text" style={mid(32, 8.75, 168, 13)}>{a.summary || a.tool}</span>
            </li>
          );
        })}
        {rows.length === 0 && <li className="vx-prow vx-empty" style={mid(0, 45, 205, 17.5)}><span style={mid(32, 8.75, 168, 13)}>{t("scr.planner.none")}</span></li>}
      </ul>
      <div className="vx-plan-card" style={at(330, 30, 84, 92)} title={planTitle}>
        <span className="vx-plan-label" style={mid(0, 7.7, 84, 12)}>{t("scr.planner.plan")}</span>
        <span className="vx-win-ill" style={at(0, 18, 84, 70)}><GanttCard bars={phases.map((p) => (p.total ? p.built / p.total : 0))} /></span>
        <span className="vx-sr">{planTitle}</span>
      </div>
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ perception */

const ABILITIES: { id: string; name: MessageKey }[] = [
  { id: "tools.vision", name: "scr.perception.image" },
  { id: "perception.vision_advanced", name: "scr.perception.objects" },
  { id: "tools.vision", name: "scr.perception.extract" },
  { id: "perception.vision_advanced", name: "scr.perception.scene" },
  { id: "perception.vision_advanced", name: "scr.perception.reasoning" },
];

export function PerceptionScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const mat = useMaturity();
  const header: HeaderSpec = { y: 13.3, brand: 29, sep: 123, title: 133, search: 373, close: 394, logo: { x: 22, r: 1.3, kind: "dot" }, brandSize: 12.6 };
  const nav: NavSpec = {
    box: [13, 31, 86, 112], ys: [41.7, 63.3, 87.3, 110, 131.7], h: 21, icon: 26, label: 46,
    items: navItems([
      { key: "scr.perception.vision", Icon: IconEyeCircle },
      { key: "scr.perception.voice", Icon: IconMic2 },
      { key: "scr.perception.text", Icon: IconText },
      { key: "scr.perception.ocr", Icon: IconScan },
      { key: "scr.perception.environment", Icon: IconFrame },
    ], actions.open),
  };
  const ys = [12, 33, 54.3, 75.3, 96];
  return (
    <ScreenWindow id="perception" title="scr.perception.title" header={header} nav={nav} onClose={actions.close}>
      <div className="vx-win-box vx-image-frame" style={at(121, 36, 156, 102)}>
        <FrameBrackets />
        <span className="vx-win-empty">{t("scr.perception.empty")}</span>
      </div>
      <ul className="vx-win-box vx-rows" style={at(288, 33, 114, 108)}>
        {ABILITIES.map((a, i) => {
          const cap = capById(data.caps, a.id);
          const built = isBuilt(cap);
          return (
            <li key={a.name} className="vx-mrow vx-ability" data-built={built} style={mid(0, ys[i] ?? 0, 114, 21)} title={[capTitle(cap), mat(cap)].filter(Boolean).join(" — ")}>
              <span className="vx-mrow-icon" style={mid(9, 10.5, 14, 14)}><IconCheckCircle size={12.5} strokeWidth={2} /></span>
              <span className="vx-mrow-name" style={mid(28, 10.5, 84, 13)}>{t(a.name)}</span>
              <span className="vx-sr">{mat(cap)}</span>
            </li>
          );
        })}
      </ul>
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ device */

const DEVICE_ACTIONS: { key: MessageKey; Icon: SIcon }[] = [
  { key: "scr.device.open", Icon: IconBox },
  { key: "scr.device.screenshot", Icon: IconFrame },
  { key: "scr.device.window", Icon: IconMonitor },
  { key: "scr.device.automate", Icon: IconScan },
];

export function DeviceScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const mat = useMaturity();
  const header: HeaderSpec = { y: 13, brand: 44, sep: 129, title: 138, search: 397, close: 422, logo: { x: 27.7, r: 6.7, kind: "ring" }, brandSize: 11.8 };
  const nav: NavSpec = {
    box: [12, 31, 93, 112], ys: [42, 65, 87.7, 110, 132], h: 21, icon: 28, label: 48,
    items: navItems([
      { key: "scr.device.computer", Icon: IconMonitor },
      { key: "scr.device.apps", Icon: IconApps },
      { key: "scr.device.browser", Icon: IconGlobe },
      { key: "scr.device.files", Icon: IconFolder },
      { key: "scr.device.devices", Icon: IconDevices, to: "platforms" },
    ], actions.open),
  };
  const hw = data.status?.hardware;
  const caption = hw ? `${hw.os} · ${hw.arch}`.toUpperCase() : "";
  const sys = capById(data.caps, "tools.system");
  const ys = [48.5, 75.5, 102, 127.5];
  return (
    <ScreenWindow id="device" title="scr.device.title" header={header} nav={nav} onClose={actions.close}>
      <div className="vx-win-box vx-laptop" style={at(127, 35, 171, 104)} title={hw ? `${t("scr.platforms.host")}: ${hw.os} ${hw.arch} · ${hw.cpu_model ?? ""}` : undefined}>
        <Laptop caption={caption} />
      </div>
      {DEVICE_ACTIONS.map((a, i) => (
        <button key={a.key} type="button" className="vx-action" disabled style={mid(312, ys[i] ?? 0, 117, 22)} title={`${t(a.key)} — ${t("planned")}${sys ? ` (${sys.name}: ${mat(sys)})` : ""}`}>
          <span className="vx-action-icon" style={mid(14, 11, 12, 12)}><a.Icon size={11} strokeWidth={2.1} /></span>
          <span className="vx-action-label" style={mid(36, 11, 80, 13)}>{t(a.key)}</span>
        </button>
      ))}
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ research */

const GROUP_KEYS: Record<string, MessageKey> = {
  kernel: "scr.group.kernel", guardian: "scr.group.guardian", hud: "scr.group.hud", core: "scr.group.core",
  tools: "scr.group.tools", router: "scr.group.router", memory: "scr.group.memory", agents: "scr.group.agents",
  research: "scr.group.research", voice: "scr.group.voice", simulation: "scr.group.simulation", identity: "scr.group.identity",
};
/** Pill slots measured on the sheet (window px) and the hub. */
const SLOTS: [number, number][] = [[231.5, 37.5], [329.5, 46.5], [156.5, 77.5], [363.5, 96.5], [153.5, 135], [321.5, 144]];
const HUB: [number, number] = [248, 95];

export function researchGraph(items: Capability[]) {
  const groups = new Map<string, Capability[]>();
  for (const c of [...items].sort((a, b) => a.id.localeCompare(b.id))) {
    const g = c.id.split(".")[0] ?? c.id;
    groups.set(g, [...(groups.get(g) ?? []), c]);
  }
  const top = [...groups.entries()].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0])).slice(0, SLOTS.length);
  return top.map(([group, caps], i) => {
    const [px, py] = SLOTS[i] ?? HUB;
    // capability nodes scattered between the pill and the hub (a web, as on the sheet), kept inside the area
    const dx = HUB[0] - px;
    const dy = HUB[1] - py;
    const len = Math.hypot(dx, dy) || 1;
    const nodes = caps.map((c, k) => {
      const f = 0.22 + (0.56 * (k + 0.5)) / caps.length;
      const lat = (k % 2 === 0 ? 1 : -1) * (6 + ((k * 7) % 15));
      const x = Math.min(398, Math.max(120, px + dx * f - (dy / len) * lat));
      const y = Math.min(162, Math.max(30, py + dy * f + (dx / len) * lat));
      return { cap: c, x, y };
    });
    return { group, x: px, y: py, nodes };
  });
}

export function ResearchScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const header: HeaderSpec = { y: 12.3, brand: 43, sep: 124, title: 135, search: 373, close: 395, logo: { x: 23, r: 7, kind: "hex" }, brandSize: 11.1 };
  const nav: NavSpec = {
    box: [13, 33, 93, 102], ys: [43.3, 68.3, 94.3, 120], h: 21, icon: 27, label: 46,
    items: navItems([
      { key: "scr.research.research", Icon: IconBook },
      { key: "scr.research.knowledge", Icon: IconAtom },
      { key: "scr.research.sources", Icon: IconLink },
      { key: "scr.research.web", Icon: IconGlobe },
    ], actions.open),
  };
  const graph = useMemo(() => researchGraph(data.caps?.items ?? []), [data.caps]);
  const label = (g: string) => (GROUP_KEYS[g] ? t(GROUP_KEYS[g] as MessageKey) : g.charAt(0).toUpperCase() + g.slice(1).replace(/_/g, " "));
  return (
    <ScreenWindow id="research" title="scr.research.title" header={header} nav={nav} onClose={actions.close}>
      {/* The radial graph is not mirrored in RTL: the wrapper is LTR so pills stay on their nodes. */}
      <div className="vx-rgraph-wrap" dir="ltr" style={at(115, 25, 288, 142)}>
      <svg className="vx-rgraph" width="288" height="142" viewBox="115 25 288 142" role="img" aria-label={t("scr.research.hint")}>
        <defs>
          <radialGradient id="vx-rg-hub">
            <stop offset="0" stopColor="#ffffff" />
            <stop offset="0.25" stopColor="var(--vx-accent-bright)" />
            <stop offset="1" stopColor="var(--vx-accent)" stopOpacity="0" />
          </radialGradient>
        </defs>
        <circle cx={HUB[0]} cy={HUB[1]} r="21" fill="none" stroke="var(--vx-accent)" strokeOpacity="0.35" strokeWidth="1" />
        <circle cx={HUB[0]} cy={HUB[1]} r="15" fill="url(#vx-rg-hub)" />
        {graph.map((g) => (
          <g key={g.group}>
            <line x1={HUB[0]} y1={HUB[1]} x2={g.x} y2={g.y} className="vx-rg-link" />
            {g.nodes.map((n) => (
              <g key={n.cap.id}>
                <line x1={g.x} y1={g.y} x2={n.x} y2={n.y} className="vx-rg-link" data-faint />
                <circle cx={n.x} cy={n.y} r={isBuilt(n.cap) ? 2.6 : 1.7} className="vx-rg-node" data-built={isBuilt(n.cap)}>
                  <title>{`${n.cap.name} · ${n.cap.maturity}`}</title>
                </circle>
              </g>
            ))}
          </g>
        ))}
      </svg>
      {graph.map((g) => (
        <span key={g.group} className="vx-rg-pill" dir="auto" style={{ left: g.x - 115, top: g.y - 25 - 9, height: 18 }} title={`${label(g.group)}: ${g.nodes.length}`}>
          {label(g.group)}
        </span>
      ))}
      </div>
    </ScreenWindow>
  );
}

