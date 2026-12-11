/**
 * The one way the interface starts an animation: the browser's Web Animations API (no library), through
 * `play`. It applies the motion tokens, honours reduced motion (movement becomes a short fade; nothing is
 * skipped that carries meaning), tracks every running animation so a view can cancel its own on unmount, and
 * lets the QA harness step all of them frame by frame (`?motionqa`, src/motion/qa.ts).
 *
 * Opacity, transform and clip-path animations run on the compositor, so they stay smooth while React mounts a
 * workspace on the main thread.
 */
import { motion } from "./controller";
import { DURATION, EASE } from "./tokens";

export interface PlayOptions {
  duration?: number;
  delay?: number;
  easing?: string;
  /** keep the last keyframe after the end (exits that are followed by an unmount) */
  hold?: boolean;
  /** under reduced motion: "fade" keeps opacity only (default), "skip" jumps to the end */
  reduced?: "fade" | "skip";
}

let linearSupported: boolean | null = null;

/** CSS `linear()` easing support (the spring); browsers without it get the cubic fallback. */
export function supportsLinearEasing(): boolean {
  if (linearSupported === null) {
    linearSupported = typeof CSS !== "undefined" && typeof CSS.supports === "function" && CSS.supports("transition-timing-function", "linear(0, 1)");
  }
  return linearSupported;
}

export const easing = (e: string) => (e.startsWith("linear(") && !supportsLinearEasing() ? EASE.springFallback : e);

/** True when this browser can run the animations (jsdom cannot: everything then completes at once). */
export const canAnimate = (el?: Element | null) =>
  typeof Element !== "undefined" && typeof (el ?? Element.prototype).animate === "function";

const MOVING = new Set(["transform", "translate", "scale", "rotate", "clipPath", "strokeDashoffset", "strokeDasharray", "filter"]);

/** Under reduced motion: the same change as a fade, without travel, scaling or drawing. */
function reduceFrames(frames: Keyframe[]): Keyframe[] {
  const out = frames.map((f) => {
    const k: Keyframe = {};
    for (const [name, v] of Object.entries(f)) if (!MOVING.has(name)) k[name] = v;
    return k;
  });
  return out.some((k) => Object.keys(k).some((n) => n !== "offset" && n !== "easing" && n !== "composite")) ? out : [];
}

/** Hooks of the QA harness: every animation passes through here when it is installed. */
export interface AnimationSink {
  (a: Animation): void;
}
let sink: AnimationSink | null = null;
export const setAnimationSink = (s: AnimationSink | null) => {
  sink = s;
};

const live = new Set<Animation>();

/** Animations started through `play` that have not finished or been cancelled. */
export const liveAnimations = () => live.size;

/** The delay and duration `play` really uses: reduced motion makes every change a short, prompt fade. */
export function effectiveTiming(duration: number, delay: number): { duration: number; delay: number } {
  return motion.reduced ? { duration: Math.min(duration, DURATION.fast), delay: Math.min(delay, DURATION.instant) } : { duration, delay };
}

/**
 * Plays keyframes on an element. Returns the Animation, or null when nothing needs to run (no Web
 * Animations support, or reduced motion removed every animated property).
 */
export function play(el: Element | null | undefined, frames: Keyframe[], o: PlayOptions = {}): Animation | null {
  if (!el || !canAnimate(el)) return null;
  let kf = frames;
  if (motion.reduced) {
    if (o.reduced === "skip") return null;
    kf = reduceFrames(frames);
    if (!kf.length) return null;
  }
  const { duration, delay } = effectiveTiming(o.duration ?? DURATION.base, o.delay ?? 0);
  const a = el.animate(kf, {
    duration,
    delay,
    easing: easing(o.easing ?? EASE.standard),
    fill: o.hold ? "both" : "backwards",
  });
  live.add(a);
  const done = () => live.delete(a);
  a.addEventListener?.("finish", done);
  a.addEventListener?.("cancel", done);
  sink?.(a);
  return a;
}

/** Resolves when every animation has finished or was cancelled (never rejects). */
export function settled(anims: (Animation | null | undefined)[]): Promise<void> {
  const list = anims.filter((a): a is Animation => !!a);
  if (!list.length) return Promise.resolve();
  return Promise.all(list.map((a) => a.finished.then(() => undefined, () => undefined))).then(() => undefined);
}

/** Cancels animations (on unmount): nothing keeps running for a hidden element. */
export function cancelAll(anims: Iterable<Animation | null | undefined>) {
  for (const a of anims) {
    if (!a) continue;
    try {
      a.cancel();
    } catch {
      /* already gone with its element */
    }
  }
}
