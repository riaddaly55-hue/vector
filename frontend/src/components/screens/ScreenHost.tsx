import { useEffect, useLayoutEffect, useRef, type ComponentType } from "react";
import { useI18n } from "../../i18n/I18n";
import { motion } from "../../motion/controller";
import { Presence } from "../../motion/Presence";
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
export function ScreenView({ id, ...props }: ScreenProps & { id: ScreenId }) {
  if (id === "core") return <CoreStatesScreen {...props} />;
  const Screen = SCREENS[id];
  return <Screen {...props} />;
}

/** Marks a window's contents for its entrance: the header first, the nav from the reading start, then the rest. */
function markContents(win: Element | null) {
  if (!win) return;
  win.setAttribute("data-motion", "window");
  for (const el of win.children) {
    if (el.hasAttribute("data-motion") || el.matches(".vx-frame")) continue;
    if (el.matches(".vx-win-head")) {
      el.setAttribute("data-motion", "item");
      el.setAttribute("data-motion-from", "top");
    } else if (el.matches(".vx-win-nav")) {
      el.setAttribute("data-motion", "item");
      el.setAttribute("data-motion-from", "start");
    } else el.setAttribute("data-motion", "item");
  }
}

/** One open window with its scrim, focus handling and Esc. */
function ScreenLayer({ id, ...props }: ScreenProps & { id: ScreenId }) {
  const { t } = useI18n();
  const layer = useRef<HTMLDivElement>(null);
  const close = useRef(props.actions.close);
  close.current = props.actions.close;

  // before the host's entrance runs (child effects first), so the window's contents arrive in sequence
  useLayoutEffect(() => markContents(layer.current?.querySelector(".vx-win") ?? null), []);

  useEffect(() => {
    const win = layer.current?.querySelector<HTMLElement>(".vx-win");
    (win?.querySelector<HTMLElement>(".vx-win-close") ?? win)?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const f = SHEET_FRAMES[id];
  const s = screenScale(id);
  const cy = id === "core" ? 64 + (f.h * s) / 2 : 450;
  const top = cy - (f.h * s) / 2;
  return (
    <div className="vx-screen-layer" ref={layer} onMouseDown={(e) => e.target === e.currentTarget && close.current()} data-testid="screen-layer">
      <div className="vx-screen-pos" style={{ top: cy, width: f.w, height: f.h, transform: `translate(-50%, -50%) scale(${s})` }}>
        <ScreenView id={id} {...props} />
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

/**
 * Modal host for the design-sheet screens on the HUD stage. Esc, the backdrop or the close button dismiss
 * it; focus moves into the window and returns to the opener as soon as it closes. A window opens with the
 * workspace sequence (docs/design/vector-motion-system.md §6): the Orb answers, the scrim and the frame
 * appear, the frame's light draws in, the contents follow in a stagger; closing plays it in reverse.
 */
export function ScreenHost({ id, ...props }: ScreenProps & { id: ScreenId | null }) {
  const prev = useRef<ScreenId | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    const was = prev.current;
    prev.current = id;
    if (was === id) return;
    if (was) motion.emit({ type: "workspace.close", id: was });
    if (id) {
      if (!was) opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      motion.emit({ type: "workspace.open", id });
    } else {
      // the window may still be folding away, but focus goes back at once
      if (opener.current?.isConnected) opener.current.focus();
      opener.current = null;
    }
  }, [id]);
  return (
    <Presence show={id !== null} contentKey={id ?? undefined}>
      {id && <ScreenLayer key={id} id={id} {...props} />}
    </Presence>
  );
}
