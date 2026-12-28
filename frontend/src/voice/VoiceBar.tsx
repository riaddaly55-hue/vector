import { useState, useSyncExternalStore } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import type { VoiceView } from "./client";
import type { Voice } from "./useVoice";
import "./voice.css";

const PROBLEMS = new Set(["mic_denied", "mic_no_device", "mic_unsupported", "mic_failed", "socket_closed", "unavailable_tts", "unavailable_stt", "unavailable_vad"]);

/** The message for a voice problem, or null when there is none. */
export function voiceProblem(v: VoiceView): MessageKey | null {
  if (!v.problem) return null;
  return (PROBLEMS.has(v.problem.code) ? `voice.problem.${v.problem.code}` : "voice.problem.other") as MessageKey;
}

/**
 * Over every screen: the microphone's light (exactly while it is on, with a button that switches it off), a
 * problem in one line, and Guardian's question with its one-time word. Never the words of the conversation.
 */
export function VoiceBar({ voice }: { voice: Voice }) {
  const { t } = useI18n();
  const { view, client, desk, live } = voice;
  const ask = useSyncExternalStore(desk.subscribe, () => desk.ask);
  const [busy, setBusy] = useState(false), [error, setError] = useState<string | null>(null);
  const problem = voiceProblem(view);
  const decide = async (approve: boolean) => {
    if (!ask) return;
    setBusy(true);
    setError(null);
    try {
      await api.post(`/guardian/approvals/${encodeURIComponent(ask.approvalId)}`, { approve });
      desk.decided(approve);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {(live || problem) && (
        <div className="vx-voice-bar" data-testid="voice-bar" data-stage={live ? view.stage : "off"}>
          {live && <span className="vx-voice-dot" data-muted={view.muted} aria-hidden />}
          <span role="status">{problem ? t(problem) : view.muted ? t("voice.muted") : t(`voice.stage.${view.stage}` as MessageKey)}</span>
          {live && <button type="button" onClick={() => client.stop()} aria-label={t("voice.stop")} title={t("voice.stop")}>{t("voice.off")}</button>}
        </div>
      )}
      {ask && (
        <section className="vx-voice-ask" role="alertdialog" aria-label={t("voice.ask.title")} data-testid="voice-ask">
          <h2>{t("voice.ask.title")} <small>{ask.risk}</small></h2>
          <p dir="auto">{ask.summary || ask.tool}</p>
          {ask.byVoice && ask.word ? <p>{t("voice.ask.say")} <strong className="vx-voice-word">{ask.word}</strong></p> : <p>{t("voice.ask.card")}</p>}
          <div>
            <button type="button" disabled={busy} onClick={() => void decide(true)}>{t("guardian.approve")}</button>
            <button type="button" disabled={busy} onClick={() => void decide(false)}>{t("guardian.deny")}</button>
          </div>
          {error && <p className="vx-error" role="alert">{error}</p>}
        </section>
      )}
    </>
  );
}
