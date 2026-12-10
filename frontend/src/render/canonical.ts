/**
 * Canonical (frozen) rendering for visual QA.
 *
 * `?still=<seconds>` in the page URL renders every animated element as a single frame at that fixed
 * animation time, so screenshots are reproducible pixel-for-pixel. It only affects rendering; data, polling
 * and interactions are unchanged. Without the parameter the HUD animates normally.
 *
 * `?fixture=hud-idle` (development builds only) shows the home screen exactly as in the official reference
 * `docs/design/reference/official/hud-idle-1671x941.webp`: the clock is frozen at Thu 2026-12-10 21:47:36
 * local time and the Orb at motion phase 0 (the unmodified art). Production builds ignore it, so a shipped
 * HUD never shows a fake time; QA captures of the production build freeze the browser clock instead
 * (`scripts/visual_qa/canonical.cjs --view home`).
 */
const params = typeof window === "undefined" ? new URLSearchParams() : new URLSearchParams(window.location.search);

function parseStill(): number | null {
  const raw = params.get("still");
  if (raw === null) return null;
  const t = Number(raw);
  return Number.isFinite(t) && t >= 0 && t < 1e6 ? t : null;
}

export type Fixture = "hud-idle";

/** The active fixture, or null. Always null in production builds. */
export const FIXTURE: Fixture | null = import.meta.env.DEV && params.get("fixture") === "hud-idle" ? "hud-idle" : null;

/** The reference screenshot's clock: Thu 10 Dec 2026, 21:47:36, in the browser's local time zone. */
export const FIXTURE_TIME = new Date(2026, 11, 10, 21, 47, 36);

export const STILL_TIME: number | null = FIXTURE ? 0 : parseStill();
