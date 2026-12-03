/**
 * Canonical (frozen) animation phase for visual QA.
 *
 * `?still=<seconds>` in the page URL renders every animated element (Energy Core, waveform) as a
 * single frame at that fixed animation time, so screenshots are reproducible pixel-for-pixel.
 * It only affects rendering; data, polling and interactions are unchanged. Without the parameter
 * the HUD animates normally.
 */
function parseStill(): number | null {
  if (typeof window === "undefined") return null;
  const raw = new URLSearchParams(window.location.search).get("still");
  if (raw === null) return null;
  const t = Number(raw);
  return Number.isFinite(t) && t >= 0 && t < 1e6 ? t : null;
}

export const STILL_TIME: number | null = parseStill();
