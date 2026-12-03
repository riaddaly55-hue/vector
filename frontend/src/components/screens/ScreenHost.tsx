import { useEffect, useRef, type ComponentType } from "react";
import { useI18n } from "../../i18n/I18n";
import { IconClose } from "../icons";
import { CoreStatesScreen } from "./CoreStates";
import { Explain3dScreen, PerformanceScreen, PlatformsScreen, ProactiveScreen, SettingsScreen } from "./system";
import { SHEET_FRAMES, type ScreenId, type ScreenProps } from "./types";
import { AgentsScreen, DeviceScreen, MemoryScreen, ModelsScreen, PerceptionScreen, PlannerScreen, ResearchScreen } from "./workspace";

const SCREENS: Record<Exclude<ScreenId, "core">, ComponentType<ScreenProps>> = {
  models: ModelsScreen,
  agents: AgentsScreen,
  memory: MemoryScreen,
  planner: PlannerScreen,
  explain3d: Explain3dScreen,
  perception: PerceptionScreen,
  device: DeviceScreen,
  research: ResearchScreen,
  settings: SettingsScreen,
  platforms: PlatformsScreen,
  proactive: ProactiveScreen,
  performance: PerformanceScreen,
};

/** Windows that show their own close button in the header (as on the sheet). */
const OWN_CLOSE = new Set<ScreenId>(["models", "agents", "memory", "planner", "perception", "device", "research", "settings"]);

/** Scale of a window on the 1600×900 stage: up to twice its sheet size, inside a margin. */
export const screenScale = (id: ScreenId) => {
  const f = SHEET_FRAMES[id];
  return Math.min(2, 1530 / f.w, 790 / f.h);
};

/** One screen at scale 1 in window px (used by the host and by the QA sheet harness). */
export function ScreenView({ id, scale = 1, ...props }: ScreenProps & { id: ScreenId; scale?: number }) {
  if (id === "core") return <CoreStatesScreen {...props} scale={scale} />;
  const Screen = SCREENS[id];
  return <Screen {...props} />;
}

/**
 * Modal host for the design-sheet screens on the HUD stage. Esc, the backdrop or the close
 * button dismiss it; focus moves into the window and returns to the opener afterwards.
 */
export function ScreenHost({ id, stageScale, ...props }: ScreenProps & { id: ScreenId | null; stageScale: number }) {
  const { t } = useI18n();
  const layer = useRef<HTMLDivElement>(null);
  const close = useRef(props.actions.close);
  close.current = props.actions.close;

  useEffect(() => {
    if (!id) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const win = layer.current?.querySelector<HTMLElement>(".vx-win");
    (win?.querySelector<HTMLElement>(".vx-win-close") ?? win)?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (opener?.isConnected) opener.focus();
    };
  }, [id]);

  if (!id) return null;
  const f = SHEET_FRAMES[id];
  const s = screenScale(id);
  const cy = id === "core" ? 64 + (f.h * s) / 2 : 450;
  const top = cy - (f.h * s) / 2;
  return (
    <div className="vx-screen-layer" ref={layer} onMouseDown={(e) => e.target === e.currentTarget && close.current()} data-testid="screen-layer">
      <div className="vx-screen-pos" style={{ top: cy, width: f.w, height: f.h, transform: `translate(-50%, -50%) scale(${s})` }}>
        <ScreenView id={id} scale={s * stageScale} {...props} />
      </div>
      {!OWN_CLOSE.has(id) && (
        <button
          type="button"
          className="vx-screen-x vx-win-close"
          onClick={() => close.current()}
          aria-label={t("close")}
          title={t("close")}
          style={{ top: Math.max(4, top - 34), insetInlineEnd: Math.max(4, 800 - (f.w * s) / 2 - 34) }}
        >
          <IconClose size={14} strokeWidth={2} />
        </button>
      )}
    </div>
  );
}
