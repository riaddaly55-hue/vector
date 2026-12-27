/**
 * The studio's line to VECTOR: a request typed here goes through the same conversation as anywhere else,
 * together with the model that is open, so its words change that model. Shows the last answer.
 */
import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import type { ChatStore, StudioModel } from "../chat/store";
import { useI18n } from "../i18n/I18n";

/** "undo", "undo the last change", "تراجع": the studio does this itself, no request is sent. */
export const isUndo = (text: string) => /^(?:please\s+)?undo(?:\s+(?:it|that|this|the\s+last\s+(?:change|step)))?[.!]?$|^(?:تراجع|تراجع عن (?:آخر|اخر) تغيير)[.!]?$/i.test(text.trim());

interface StudioAskProps {
  chat: ChatStore;
  model: () => StudioModel | null;
  undo: () => void;
  /** changes with every undo, redo or restore: the last answer no longer describes the model */
  turned: number;
}

export function StudioAsk({ chat, model, undo, turned }: StudioAskProps) {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [asked, setAsked] = useState<string | null>(null);
  const [refused, setRefused] = useState(false);
  const now = useRef(model);
  now.current = model;
  // while the studio is open every request carries the open model, also a spoken one or one from the drawer
  useEffect(() => {
    chat.studio = () => now.current();
    return () => { chat.studio = null; };
  }, [chat]);
  useEffect(() => setAsked(null), [turned]);
  const live = useSyncExternalStore(chat.subscribe, () => chat.getState().live.find((l) => l.requestId === asked) ?? null);
  const recent = useSyncExternalStore(chat.subscribe, () => chat.getState().recent ?? null);
  const done = recent && recent.requestId === asked ? recent : null;
  const busy = !!asked && !done && !!live && !live.outcome;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim() || busy) return;
    if (isUndo(text)) {
      setText("");
      undo();
      return;
    }
    const sent = chat.send(text);
    setRefused(!sent.ok);
    if (!sent.ok) return;
    setAsked(sent.requestId ?? null);
    setText("");
  };
  const answer = done?.reply?.trim() || live?.notice || live?.text || "";
  return (
    <form className="vx-studio-ask" onSubmit={submit} data-testid="studio-ask">
      <input type="text" dir="auto" maxLength={400} value={text} aria-label={t("studio.ask")} placeholder={`${t("studio.ask")}: ${t(model()?.design === "enclosure" ? "studio.ask_hint.enclosure" : model()?.design === "walker" ? "studio.ask_hint.walker" : "studio.ask_hint")}`} data-testid="studio-ask-input" onChange={(e) => setText(e.target.value)} />
      <button type="submit" disabled={busy || !text.trim()}>{t("studio.ask_send")}</button>
      {(busy || answer || refused) && (
        <p role="status" dir="auto" data-testid="studio-answer" data-outcome={refused ? "failed" : done?.outcome ?? ""}>
          {refused ? t("command.unknown") : busy ? t("studio.ask_busy") : answer.split("\n\n")[0]!.replace(/ \((?:engine|المحرك): .*\)$/, "")}
        </p>
      )}
    </form>
  );
}
