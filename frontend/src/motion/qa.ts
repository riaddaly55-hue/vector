/**
 * Motion QA hooks (scripts/visual_qa/motion_capture.cjs, docs/verification/phase-c-day-2-motion.md).
 *
 * `window.__vxMotion` always offers read-only introspection: the controller's state, the Orb's last frame,
 * frame timing, and counts of running animations and loops (leak checks). With `?motionqa` in the URL the
 * page also becomes steppable: every animation is paused when it starts and driven from `performance.now()`,
 * which the capture harness controls with Playwright's fake clock, so a sequence can be captured frame by
 * frame and repeats from run to run (the one measured residual: the antialiased outermost column and 1-level
 * resampling of a layer while it scales). `emit` is offered only then; it cannot wake from the voice path, which
 * the controller refuses without a visible microphone.
 */
import { orbInfo } from "../orb/OrbLayer";
import { liveAnimations, setAnimationSink } from "./animate";
import { motion, type MotionEvent } from "./controller";
import { orbFrames, runningLoops } from "./frameStats";

declare global {
  interface Window {
    __vxMotion?: Record<string, unknown>;
  }
}

const search = typeof window === "undefined" ? "" : window.location.search;
export const MOTION_QA = new URLSearchParams(search).has("motionqa");

export function installMotionQA() {
  if (typeof window === "undefined") return;
  const tracked = new Map<Animation, number>();
  const api: Record<string, unknown> = {
    snapshot: () => motion.snapshot(),
    log: () => motion.log.map(({ t, e }) => ({ t, ...e })),
    orb: () => ({ ...orbInfo, uniforms: orbInfo.uniforms ? { ...orbInfo.uniforms } : null }),
    frames: () => orbFrames.summary(motion.frameInterval),
    resetFrames: () => orbFrames.reset(),
    animations: () => (typeof document.getAnimations === "function" ? document.getAnimations().length : 0),
    live: () => liveAnimations(),
    loops: () => runningLoops(),
    impulses: () => motion.activeImpulses.map((i) => ({ ...i })),
  };
  if (MOTION_QA) {
    api.emit = (e: MotionEvent) => motion.emit(e);
    api.tracked = () => tracked.size;
    setAnimationSink((a) => {
      a.pause();
      tracked.set(a, performance.now());
    });
    // Adopts the animations that started since the last frame (CSS animations too) and moves every one to
    // the page clock. The capture harness also calls it right before each screenshot, so an animation that
    // started after the last frame is shown at its start, not wherever real time has carried it.
    const sync = () => {
      const now = performance.now();
      if (typeof document.getAnimations === "function") {
        for (const a of document.getAnimations()) {
          if (!tracked.has(a) && a.playState === "running") {
            a.pause();
            tracked.set(a, now);
          }
        }
      }
      for (const [a, t0] of tracked) {
        if (a.playState === "idle" || a.playState === "finished") {
          tracked.delete(a);
          continue;
        }
        const end = Number(a.effect?.getComputedTiming().endTime ?? 0);
        const t = now - t0;
        if (Number.isFinite(end) && t >= end) {
          a.finish();
          tracked.delete(a);
        } else {
          a.currentTime = t;
        }
      }
    };
    api.sync = sync;
    const step = () => {
      sync();
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  window.__vxMotion = api;
}
