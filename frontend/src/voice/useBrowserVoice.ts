import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import type { ChatStore } from "../chat/store";
import { motion } from "../motion/controller";
import { BrowserSpeech, browserSpeechSupport, type BrowserSpeechView, type SpeechLang } from "./browserSpeech";

/**
 * The HUD's browser voice (push-to-talk). `onTranscript` runs one press's words as a command and returns the
 * chat request id when it became a conversation request; that request's reply is then spoken. Replies to
 * typed requests are never spoken.
 */
export function useBrowserVoice(
  chat: ChatStore,
  onTranscript: (text: string, lang: SpeechLang) => string | null,
  doneText: (lang: SpeechLang) => string,
): { view: BrowserSpeechView; speech: BrowserSpeech; supported: boolean } {
  const run = useRef(onTranscript);
  run.current = onTranscript;
  const done = useRef(doneText);
  done.current = doneText;
  // request id -> language of the press that asked it
  const spoken = useRef(new Map<string, SpeechLang>());
  const speech = useMemo(
    () =>
      new BrowserSpeech({
        onMic: (on) => {
          motion.setMicIndicator(on);
          motion.emit({ type: "voice.input", active: on, level: on ? 0.5 : 0 });
        },
        onSpeech: (active) => motion.emit({ type: "speech.output", active, level: active ? 0.6 : 0 }),
        onFinal: (text, lang) => {
          const id = run.current(text, lang);
          if (id) spoken.current.set(id, lang);
        },
      }),
    [],
  );
  useEffect(() => () => speech.dispose(), [speech]);
  useEffect(() => {
    const off = () => speech.abort();
    // leaving the window or the tab drops a press without sending it (a lost keyup or pointerup must not
    // leave the microphone listening)
    const away = () => {
      if (speech.state.status === "listening") speech.abort();
    };
    const hidden = () => {
      if (document.visibilityState === "hidden") off();
    };
    window.addEventListener("pagehide", off);
    window.addEventListener("blur", away);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("pagehide", off);
      window.removeEventListener("blur", away);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, [speech]);
  // speak the reply of a request the owner spoke, once, when it finishes
  useEffect(
    () =>
      chat.subscribe(() => {
        const recent = chat.getState().recent;
        if (!recent) return;
        const lang = spoken.current.get(recent.requestId);
        if (!lang) return;
        spoken.current.delete(recent.requestId);
        speech.speak(recent.reply || done.current(lang), lang);
      }),
    [chat, speech],
  );
  const view = useSyncExternalStore(
    (fn) => speech.subscribe(fn),
    () => speech.state,
  );
  const supported = useMemo(() => browserSpeechSupport().stt, []);
  return { view, speech, supported };
}
