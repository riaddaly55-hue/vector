import { useEffect, useMemo, useSyncExternalStore } from "react";
import { usePolling } from "../api/hooks";
import type { ChatStore } from "../chat/store";
import { motion } from "../motion/controller";
import { VoiceClient, type VoiceView } from "./client";

export interface VoiceAvailability {
  enabled: boolean;
  ready: boolean;
}

/**
 * The HUD's one voice client. The microphone is switched on only by `toggle()` from the mic button's click;
 * the motion controller's mic indicator follows the live capture exactly. Voice turns are Core turns: when one
 * finishes, the conversation list and the conversation are reloaded so the drawer shows the stored messages.
 */
export function useVoice(chat: ChatStore): { view: VoiceView; availability: VoiceAvailability | null; client: VoiceClient } {
  const status = usePolling<{ enabled: boolean; ready: boolean }>("/voice/status", 30000);
  const client = useMemo(
    () =>
      new VoiceClient(
        {},
        {
          onMic: (on) => {
            motion.setMicIndicator(on);
            if (!on) motion.emit({ type: "voice.input", active: false });
          },
          onInputLevel: (level) => {
            if (level > 0) motion.emit({ type: "voice.input", active: true, level });
          },
          onSpeech: (active, level) => motion.emit({ type: "speech.output", active, level }),
          onTurnDone: (conversationId) => {
            void chat.loadConversations();
            if (conversationId) chat.select(conversationId);
          },
        },
      ),
    [chat],
  );
  useEffect(() => () => client.dispose(), [client]);
  // leaving the page always switches the microphone off
  useEffect(() => {
    const off = () => client.stop();
    window.addEventListener("pagehide", off);
    return () => window.removeEventListener("pagehide", off);
  }, [client]);
  const view = useSyncExternalStore(
    (fn) => client.subscribe(fn),
    () => client.state,
  );
  const availability = status.data ? { enabled: status.data.enabled, ready: status.data.ready } : null;
  return { view, availability, client };
}
