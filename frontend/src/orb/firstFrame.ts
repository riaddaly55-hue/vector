/**
 * User Timing marks for the Orb's first frame, read by the reference-device probe (gate P-1,
 * `scripts/device/README.md`) and visible in the DevTools Performance panel.
 *
 * - `vx:orb-first-frame`: the first frame was drawn (WebGL draw issued, or the `<img>` fallback loaded).
 * - `vx:orb-first-frame-presented`: two animation frames later, by which time that frame is on screen.
 */
export const FIRST_FRAME = "vx:orb-first-frame";
export const FIRST_FRAME_PRESENTED = "vx:orb-first-frame-presented";

let marked = false;

/** Records the marks once per page load; later calls do nothing. */
export function markFirstOrbFrame(renderer: string): void {
  if (marked || typeof performance === "undefined" || typeof performance.mark !== "function") return;
  marked = true;
  try {
    performance.mark(FIRST_FRAME, { detail: { renderer } });
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => requestAnimationFrame(() => performance.mark(FIRST_FRAME_PRESENTED, { detail: { renderer } })));
    }
  } catch {
    // Timing marks are diagnostics only; never let them break rendering.
  }
}

/**
 * Calls `run` once the first frame has been presented, or after `timeoutMs` if it never is, so that
 * diagnostics loaded through it cannot delay or change what P-1 measures.
 */
export function afterFirstOrbFrame(run: (timedOut: boolean) => void, timeoutMs = 20000): void {
  let done = false;
  const finish = (timedOut: boolean) => {
    if (done) return;
    done = true;
    run(timedOut);
  };
  const timer = setTimeout(() => finish(true), timeoutMs);
  if (typeof PerformanceObserver === "undefined") return;
  try {
    const po = new PerformanceObserver((list) => {
      if (list.getEntriesByName(FIRST_FRAME_PRESENTED).length > 0) {
        po.disconnect();
        clearTimeout(timer);
        finish(false);
      }
    });
    po.observe({ type: "mark", buffered: true });
  } catch {
    // No mark observer in this browser: the timeout still runs `run`.
  }
}
