import { useEffect, useState } from "react";
import type { Lang } from "../../i18n/messages";
import { FIXTURE, FIXTURE_TIME } from "../../render/canonical";

// Latin digits in both languages, as in the official reference (owner decision, 2026-12-09).
const TIME = new Intl.DateTimeFormat("en-US", { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
const DATE: Record<Lang, Intl.DateTimeFormat> = {
  en: new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", year: "numeric" }),
  ar: new Intl.DateTimeFormat("ar-u-nu-latn", { weekday: "short", month: "short", day: "numeric", year: "numeric" }),
};

/** 24-hour `HH:mm:ss`, e.g. `21:47:36`. */
export const formatClockTime = (d: Date): string => TIME.format(d);

/** `Thu, Dec 10, 2026` in English; the Arabic equivalent with Latin digits. */
export const formatClockDate = (d: Date, lang: Lang): string => DATE[lang].format(d);

/**
 * The current time, re-rendered on every second boundary (so the seconds change in step with the system
 * clock). With the `hud-idle` fixture it is frozen at the reference time.
 */
export function useClock(): Date {
  const [now, setNow] = useState(() => (FIXTURE ? FIXTURE_TIME : new Date()));
  useEffect(() => {
    if (FIXTURE) return;
    let id = 0;
    const tick = () => {
      const d = new Date();
      setNow(d);
      id = window.setTimeout(tick, 1000 - (d.getTime() % 1000) + 2);
    };
    id = window.setTimeout(tick, 1000 - (Date.now() % 1000) + 2);
    return () => window.clearTimeout(id);
  }, []);
  return now;
}
