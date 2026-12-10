import { useEffect, useMemo, useState } from "react";
import { captureTokenFromLocation } from "./api/client";
import { ChatStore } from "./chat/store";
import { Home } from "./components/home/Home";
import { Shell } from "./components/shell/Shell";
import { Wordmark } from "./components/ui/Wordmark";
import { useStageFit } from "./components/shell/stage";
import { I18nProvider, useI18n } from "./i18n/I18n";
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
 * Hidden by default, available on demand: the app opens on the home screen (Orb, clock, date). Ctrl/⌘+K or
 * a click on the Orb opens the workspaces, which today is the existing dashboard with every screen it
 * reaches; Esc returns home. The one Orb stays mounted across views and only moves and scales. The
 * conversation lives here, not in the workspaces, so an answer that is still streaming survives a return home.
 */
function Main() {
  const fit = useStageFit();
  const [view, setView] = useState<View>("home");
  const chat = useMemo(() => new ChatStore(), []);
  useEffect(() => () => chat.dispose(), [chat]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setView("workspaces");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="vx-viewport" data-view={view}>
      <OrbLayer placement={view === "home" ? HOME_PLACEMENT : DASHBOARD_PLACEMENT} fit={fit} />
      {view === "home" ? (
        <Home fit={fit} onOpen={() => setView("workspaces")} />
      ) : (
        <Shell fit={fit} chat={chat} onHome={() => setView("home")} />
      )}
    </div>
  );
}

export function App() {
  const [token] = useState(() => captureTokenFromLocation());
  return <I18nProvider>{token ? <Main /> : <Connect />}</I18nProvider>;
}
