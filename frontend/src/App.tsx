import { useCallback, useEffect, useMemo, useLayoutEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { captureTokenFromLocation, connectWith, TOKEN_LOST, type AccessResult } from "./api/client";
import { ChatStore } from "./chat/store";
import { Home } from "./components/home/Home";
import { Shell } from "./components/shell/Shell";
import { Wordmark } from "./components/ui/Wordmark";
import { useStageFit } from "./components/shell/stage";
import { I18nProvider, useI18n } from "./i18n/I18n";
import { motion } from "./motion/controller";
import type { Choreography } from "./motion/choreo";
import { Presence } from "./motion/Presence";
import { OrbLayer } from "./orb/OrbLayer";
import { DASHBOARD_PLACEMENT, HOME_PLACEMENT } from "./orb/placement";
import { readAsk, STUDIO_EVENT } from "./components/chat/studioEvent";
import { useVoice, voiceCoreState } from "./voice/useVoice";
import { VoiceBar } from "./voice/VoiceBar";
import { followResults } from "./workspaces/results";
import { Workspaces } from "./workspaces/store";

/** Shown without a valid token: paste the link (GitHub's sign-in drops what follows its #) or the token. */
function Connect({ lost, onToken }: { lost: boolean; onToken: () => void }) {
  const { t, lang, setLang } = useI18n();
  const [text, setText] = useState("");
  const [state, setState] = useState<AccessResult | "idle" | "checking">("idle");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (state === "checking") return;
    setState("checking");
    const res = await connectWith(text);
    setState(res);
    if (res === "ok") onToken();
  };
  const problem = state === "malformed" || state === "refused" || state === "unreachable" ? t(`connect.${state}`) : "";
  return (
    <div className="vx-connect">
      <div>
        <h1 className="vx-logo"><Wordmark /></h1>
        <h2>{t("connect.title")}</h2>
        <p className="vx-muted">{t(lost ? "connect.lost" : "connect.body")}</p>
        <p><code dir="ltr">./scripts/hud-link.sh</code></p>
        <form className="vx-connect-form" onSubmit={(e) => void submit(e)}>
          {/* a password field: the token is not shown, not suggested and not kept by the browser's history */}
          <input
            type="password"
            dir="ltr"
            autoFocus
            autoComplete="off"
            spellCheck={false}
            value={text}
            aria-label={t("connect.field")}
            placeholder={t("connect.field")}
            aria-invalid={problem ? true : undefined}
            aria-describedby="vx-connect-note"
            onChange={(e) => {
              setText(e.target.value);
              if (state !== "checking") setState("idle");
            }}
          />
          <button type="submit" disabled={!text.trim() || state === "checking"}>{t(state === "checking" ? "connect.checking" : "connect.go")}</button>
        </form>
        <p id="vx-connect-note" className="vx-muted" role="status">{problem || t("connect.keep")}</p>
        <button type="button" className="vx-connect-lang" lang={lang === "ar" ? "en" : "ar"} onClick={() => setLang(lang === "ar" ? "en" : "ar")}>{lang === "ar" ? "English" : "العربية"}</button>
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
 * Voice first: the app opens on the home screen (Orb, clock, date). A click on the Orb switches the
 * microphone on; results open by themselves. Ctrl/⌘+K wakes the workspaces and the text, and so does the
 * Orb where VECTOR's voice is not installed; Esc returns home. The one Orb stays mounted across views and only moves and scales; the views
 * enter and leave with motion (`Presence`), never in a single frame. The conversation lives here, not in the
 * workspaces, so an answer that is still streaming survives a return home.
 */
function Main() {
  const fit = useStageFit();
  const chat = useMemo(() => new ChatStore(), []);
  useEffect(() => () => chat.dispose(), [chat]);
  const ws = useMemo(() => new Workspaces(), []);
  useEffect(() => followResults(chat, ws), [chat, ws]);
  const shown = useSyncExternalStore(ws.subscribe, () => ws.state.shown);
  const view: View = shown ? "workspaces" : "home";
  const voice = useVoice(chat, ws);

  // the Orb answers every wake and every return, whoever asked for it
  const was = useRef<View>("home");
  useLayoutEffect(() => {
    if (was.current === view) return;
    was.current = view;
    motion.setView(view);
    motion.emit(view === "workspaces" ? { type: "wake", source: ws.state.by } : { type: "home" });
  }, [view, ws]);
  // on the home screen nothing else tells the Orb what is going on
  const heard = voiceCoreState(voice.view);
  useEffect(() => {
    if (view === "home") motion.emit({ type: "activity", state: heard ?? "idle" });
  }, [view, heard]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (ws.state.shown) motion.emit({ type: "acknowledge" }); // no request goes without an answer
        else ws.wake("keyboard");
        if (voice.usable) ws.setChat(true, "keyboard"); // where VECTOR talks, Ctrl+K is for the text
      }
      if (e.key === "Escape" && !e.defaultPrevented && !ws.state.shown && voice.live) voice.client.stop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [ws, voice.live, voice.usable, voice.client]);
  useEffect(() => {
    const onStudio = (e: Event) => ws.open("studio", { ...readAsk((e as CustomEvent<unknown>).detail) }, "pointer", { fresh: true });
    window.addEventListener(STUDIO_EVENT, onStudio);
    return () => window.removeEventListener(STUDIO_EVENT, onStudio);
  }, [ws]);

  const onWorkspacesEnter = useCallback((c: Choreography) => motion.sequence(c.groupsAt, c.membersAt, c.duration), []);
  const onWorkspacesReady = useCallback(() => motion.emit({ type: "ready" }), []);
  const onOrb = () => {
    if (voice.live) voice.client.stop();
    else if (voice.usable) void voice.client.start();
    else ws.wake("pointer");
  };

  return (
    <div className="vx-viewport" data-view={view}>
      <OrbLayer placement={view === "home" ? HOME_PLACEMENT : DASHBOARD_PLACEMENT} fit={fit} />
      <Presence show={view === "home"} enter={{ delay: HOME_REVEAL_DELAY }}>
        <Home fit={fit} onOpen={onOrb} voice={voice.live ? "live" : voice.usable ? "ready" : null} />
      </Presence>
      <Presence show={view === "workspaces"} enter={{ delay: WAKE_REVEAL_DELAY }} onEnter={onWorkspacesEnter} onEntered={onWorkspacesReady}>
        <Shell fit={fit} chat={chat} ws={ws} voice={voice} />
      </Presence>
      <VoiceBar voice={voice} />
    </div>
  );
}

export function App() {
  const [access, setAccess] = useState<"in" | "out" | "lost">(() => (captureTokenFromLocation() ? "in" : "out"));
  useEffect(() => {
    const lost = () => setAccess("lost");
    window.addEventListener(TOKEN_LOST, lost);
    return () => window.removeEventListener(TOKEN_LOST, lost);
  }, []);
  return <I18nProvider>{access === "in" ? <Main /> : <Connect lost={access === "lost"} onToken={() => setAccess("in")} />}</I18nProvider>;
}
