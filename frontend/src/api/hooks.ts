import { useEffect, useRef, useState } from "react";
import { api, openEventStream } from "./client";
import type { VectorEvent } from "./types";

export interface Polled<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

export function usePolling<T>(path: string, intervalMs = 5000): Polled<T> {
  const [state, setState] = useState<Polled<T>>({ data: null, error: null, loading: true });
  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const data = await api.get<T>(path);
        if (active) setState({ data, error: null, loading: false });
      } catch (err) {
        if (active) setState((s) => ({ ...s, error: (err as Error).message, loading: false }));
      }
    };
    void load();
    const id = setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, intervalMs);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [path, intervalMs]);
  return state;
}

/** Latest payload of events matching `topic`, delivered over the authenticated WebSocket. */
export function useLatestEvent(topic: string): VectorEvent | null {
  const [event, setEvent] = useState<VectorEvent | null>(null);
  const topicRef = useRef(topic);
  useEffect(() => {
    return openEventStream((raw) => {
      try {
        const parsed = JSON.parse(raw) as VectorEvent;
        if (parsed.topic === topicRef.current || parsed.topic.startsWith(`${topicRef.current}.`)) {
          setEvent(parsed);
        }
      } catch {
        /* ignore malformed frames */
      }
    }, topic);
  }, [topic]);
  return event;
}
