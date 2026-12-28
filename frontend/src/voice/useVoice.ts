import { useEffect, useMemo, useSyncExternalStore } from "react";
import { usePolling } from "../api/hooks";
import type { ChatStore } from "../chat/store";
import { motion } from "../motion/controller";
import type { CoreState } from "../orb/states";
import type { Workspaces } from "../workspaces/store";
import { VoiceClient, type VoiceView } from "./client";
import { VoiceDesk } from "./desk";

export interface VoiceAvailability {
  enabled: boolean;
  ready: boolean;
}

export interface Voice { view: VoiceView; availability: VoiceAvailability | null; client: VoiceClient; desk: VoiceDesk; usable: boolean; live: boolean }

/** What the Orb shows while the microphone is on; null when it is off. */
export function voiceCoreState(v: VoiceView): CoreState | null {
  if (v.status === "starting") return "startup";
  if (v.status !== "live") return null;
  return v.stage === "thinking" || v.stage === "transcribing" ? "thinking" : v.stage === "speaking" ? "responding" : v.stage === "listening" ? "listening" : "idle";
}

/**
 * The HUD's one voice client. The microphone is switched on only by a click on the Orb or on the mic button;
 * the motion controller's mic indicator follows the live capture exactly. Voice turns are Core turns: when one
 * finishes, the conversation list and the conversation are reloaded so the drawer shows the stored messages.
 */
export function useVoice(chat: ChatStore, ws: Workspaces): Voice {
  const status = usePolling<{ enabled: boolean; ready: boolean }>("/voice/status", 30000);
  const { client, desk } = useMemo(
    () => {
      const desk: VoiceDesk = new VoiceDesk(chat, ws, () => client);
      const client: VoiceClient = new VoiceClient(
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
          onEvent: (ev) => desk.onEvent(ev),
          onClosed: () => desk.onClosed(),
          onTurnDone: (conversationId) => {
            if (conversationId && chat.getState().activeId !== conversationId) chat.select(conversationId);
          },
        },
      );
      return { client, desk };
    },
    [chat, ws],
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
  const live = view.status === "live" || view.status === "starting";
  return { view, availability, client, desk, usable: availability?.enabled === true && availability.ready, live };
}
