/**
 * Motion tokens: the one set of durations, easings, staggers, distances and scales that every animation in
 * the interface uses (docs/design/vector-motion-system.md). The same values are CSS custom properties in
 * `src/theme/motion.css`; `src/test/motion.test.tsx` checks that the two agree.
 *
 * Hierarchy: the Orb and genuinely dynamic data move continuously; panels and controls move only in answer
 * to an event (wake, open, close, press, select) and then rest.
 */

/** Durations, ms. Feedback is fastest; the cinematic tier is reserved for the wake sequence and the Orb. */
export const DURATION = {
  /** press feedback, colour changes */
  instant: 80,
  /** hover, focus, small state changes */
  fast: 140,
  /** element entrances and exits, selection */
  base: 220,
  /** panels, windows, navigation indicators */
  slow: 360,
  /** workspace frames, the Orb's move between views */
  deliberate: 560,
  /** the whole wake sequence settles inside this */
  cinematic: 900,
} as const;

/**
 * A soft spring (damping ratio 0.72, 3.8 % overshoot) sampled for CSS `linear()`: controls settling after a
 * press and indicators arriving at a new selection.
 */
export const SPRING =
  "linear(0, 0.077, 0.247, 0.443, 0.625, 0.775, 0.886, 0.961, 1.006, 1.03, 1.038, 1.037, 1.031, 1.024, 1.017, 1.01, 1.006, 1.002, 1, 0.999, 0.999, 0.999, 0.999, 0.999, 1)";

/** Easings. `standard` is the existing `--vx-ease` of the interface. */
export const EASE = {
  /** state changes in place */
  standard: "cubic-bezier(0.2, 0.7, 0.2, 1)",
  /** entrances: arrive quickly, settle gently */
  enter: "cubic-bezier(0.05, 0.7, 0.1, 1)",
  /** exits: leave without lingering */
  exit: "cubic-bezier(0.3, 0, 0.8, 0.15)",
  /** large moves that both start and stop on screen (the Orb between views) */
  move: "cubic-bezier(0.45, 0, 0.15, 1)",
  spring: SPRING,
  /** the spring where `linear()` is not supported */
  springFallback: "cubic-bezier(0.34, 1.3, 0.64, 1)",
} as const;

/** Delay between siblings in a group, ms. */
export const STAGGER = { tight: 24, base: 36, loose: 60 } as const;

/** Travel of entrances and exits, stage px. */
export const DISTANCE = { near: 8, base: 16, far: 24 } as const;

/** Scales: entrances start slightly small; a pressed control compresses. */
export const SCALE = { enter: 0.965, press: 0.96, exit: 0.98 } as const;

/** Most children of one group that get their own stagger step; the rest arrive with the last step. */
export const STAGGER_CAP = 14;
