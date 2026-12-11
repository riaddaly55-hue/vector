import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { captureTokenFromLocation } from "./api/client";
import { ChatStore } from "./chat/store";
import { Home } from "./components/home/Home";
import { Shell } from "./components/shell/Shell";
import { Wordmark } from "./components/ui/Wordmark";
import { useStageFit } from "./components/shell/stage";
import { I18nProvider, useI18n } from "./i18n/I18n";
import { motion, type WakeSource } from "./motion/controller";
import type { Choreography } from "./motion/choreo";
import { Presence } from "./motion/Presence";
import { OrbLayer } from "./orb/OrbLayer";
import { DASHBOARD_PLACEMENT, HOME_PLACEMENT } from "./orb/placement";

function Connect() {
  const { t } = useI18n();
  return (
    <div className="vx-connect">
      <div>
        <h1 className="vx-logo"><Wordmark /></h1>
        <h2>{t("connect.title")}</h2>
        <p className="vx-muted">{t("connect.body")}</p>
        <p>
          <code>vector serve</code>
        </p>
      </div>
    </div>
  );
}

export type View = "home" | "workspaces";

/**
 * Wake sequence (docs/design/vector-motion-system.md §5): the Orb answers at once (stage 1) and sends its pulse
 * through the circuitry (stage 2) while it glides to its dashboard place; the panels emerge this long after
 * the wake (stage 3), their contents follow in a stagger (stage 4), and the controller hears `ready` once
 * everything has settled (stage 5).
 */
export const WAKE_REVEAL_DELAY = 160;
/** On the way home the workspace folds away first; the clock returns this long after. */
export const HOME_REVEAL_DELAY = 140;

/**
 * Hidden by default, available on demand: the app opens on the home screen (Orb, clock, date). Ctrl/⌘+K or
 * a click on the Orb wakes the workspaces, which today is the existing dashboard with every screen it
 * reaches; Esc returns home. The one Orb stays mounted across views and only moves and scales; the views
 * enter and leave with motion (`Presence`), never in a single frame. The conversation lives here, not in the
 * workspaces, so an answer that is still streaming survives a return home.
 */
function Main() {
  const fit = useStageFit();
  const [view, setView] = useState<View>("home");
  const current = useRef<View>("home");
  const chat = useMemo(() => new ChatStore(), []);
  useEffect(() => () => chat.dispose(), [chat]);

  const go = useCallback((to: View, source: WakeSource = "keyboard") => {
    if (current.current === to) {
      // already there: the Orb still answers, so no request goes without feedback
      if (to === "workspaces") motion.emit({ type: "acknowledge" });
      return;
    }
    current.current = to;
    motion.setView(to);
    motion.emit(to === "workspaces" ? { type: "wake", source } : { type: "home" });
    setView(to);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        go("workspaces", "keyboard");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go]);

  const onWorkspacesEnter = useCallback((c: Choreography) => motion.sequence(c.groupsAt, c.membersAt, c.duration), []);
  const onWorkspacesReady = useCallback(() => motion.emit({ type: "ready" }), []);
  const goHome = useCallback(() => go("home"), [go]);
  const wake = useCallback(() => go("workspaces", "pointer"), [go]);

  return (
    <div className="vx-viewport" data-view={view}>
      <OrbLayer placement={view === "home" ? HOME_PLACEMENT : DASHBOARD_PLACEMENT} fit={fit} />
      <Presence show={view === "home"} enter={{ delay: HOME_REVEAL_DELAY }}>
        <Home fit={fit} onOpen={wake} />
      </Presence>
      <Presence show={view === "workspaces"} enter={{ delay: WAKE_REVEAL_DELAY }} onEnter={onWorkspacesEnter} onEntered={onWorkspacesReady}>
        <Shell fit={fit} chat={chat} onHome={goHome} />
      </Presence>
    </div>
  );
}

export function App() {
  const [token] = useState(() => captureTokenFromLocation());
  return <I18nProvider>{token ? <Main /> : <Connect />}</I18nProvider>;
}
