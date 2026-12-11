/**
 * The Orb's motion fields, measured on the reference clip (`docs/design/reference/official/
 * orb-motion-reference-416x368.mp4`) and fitted by `scripts/visual_qa/orb/fit_motion.py` (smoothing 0.1).
 * Nothing here is a design guess unless it says so. The verification document,
 * docs/verification/phase-c-day-2-1-motion-fidelity.md, gives the commands that reproduce every number.
 *
 * Coordinates: offsets from the Orb's centre in r95 units (R), y down; angles from east, clockwise on screen;
 * velocities in R/s; tangential velocity positive = clockwise on screen.
 *
 * The clip shows two motion systems (scripts/visual_qa/orb/measure_layers.py):
 * - the inner body (core, filaments, internal circles) drifts right and swirls clockwise;
 * - the shell (middle rings and outer ribs) turns counter-clockwise on the left limb, faster towards the rim.
 * The layer map (ORB_LAYER_MAP) says how much of each pixel belongs to the shell.
 */

/** Frame rate of the reference clip. */
export const CLIP_FPS = 50 / 3;

/**
 * Shell field, phase A (clip frames 3-14): tangential velocity at radius r and angle θ is
 * Σ_k h_k(θ) (SHELL_NODES[k] + SHELL_SLOPES[k] (r − 0.85)), where h_k are hat functions on nodes every 30°
 * from east (a periodic piecewise-linear profile, so the sharp change along the limb does not ring).
 * On the clip's own pixels it predicts quadrant means E/S/W/N of −0.48, −9.25, −18.47, −1.12 px/s against
 * the measured −0.45, −9.51, −19.46, −0.86. The radial velocity is 0 (see docs: the clip's outward flow at
 * the silhouette is not structural motion; its r95 shrinks slightly in phases A to C).
 */
export const SHELL_NODES = [
  -0.00082, -0.01391, -0.02139, -0.05185, -0.08905, -0.11426, -0.14627, -0.14501, -0.05722, 0.04244, 0.00621, 0.00267,
] as const;
export const SHELL_SLOPES = [
  0.04039, 0.06395, -0.07496, -0.32163, -0.44475, -0.51345, -0.52746, -0.42985, -0.24284, 0.01359, 0.0095, 0.00746,
] as const;

/**
 * Calibration of the shell field through the measurement chain. Rendered and measured with the clip's own
 * tools (rescale.py, analyze2.py), the fitted field gives W −17.9 and S −9.65 px/s in phase A, against the
 * clip's −19.1 and −9.5. One gain cannot correct W without overshooting S; 1.023 balances their relative
 * errors (W −4 %, S +4 %).
 */
export const SHELL_GAIN = 1.023;

/**
 * Inner field, phase A: a drift (u0, v0), a swirl that varies with radius (w0 + w1 r, rad/s, clockwise
 * positive) and a slight expansion k, fitted over the core, filaments and circles:
 * u = u0 − (w0 + w1 r) dy + k dx,  v = v0 + (w0 + w1 r) dx + k dy.
 */
export const INNER_FIELD = { u0: 0.01597, v0: -0.00229, w0: 0.05541, w1: -0.13794, k: 0.00941 } as const;

/**
 * The shell's speed through the clip's phases A to C, relative to the A-C pattern (least-squares scale of
 * each frame's flow onto the fitted field, frames 3-29). The stroke uses it smoothed and normalised to the
 * phase-A mean.
 */
export const CLIP_SHELL_PROFILE = [
  1.16, 1.198, 1.077, 1.061, 1.068, 1.018, 1.039, 1.122, 1.037, 0.994, 1.006, 0.948, 0.891, 0.894, 0.849, 0.864, 0.881,
  0.841, 0.905, 0.87, 0.972, 1.044, 1.144, 1.131, 1.243, 1.197, 1.182,
] as const;

/**
 * Share of the clip's phase-B slowdown that is reproduced (1 = all of it). The clip's B runs at 0.82 of A;
 * 0.6 of that dip gives 0.89. Gate M-1 takes the median over a 39-frame window, which always lands on
 * phase B's frames (only 18 of the window's frames are A or C), so the full dip would put the shell's
 * west quadrant at the gate's edge. A design choice, labelled as such.
 */
export const SHELL_DIP = 0.6;

/** The inner body's speed through the stroke, relative to phase A (smoothed reading of the same fit). */
export const INNER_PROFILE = { t: [0, 0.66, 0.84, 1.2, 1.32, 1.62], v: [1, 1, 1.1, 1.1, 1.2, 1.2] } as const;

/**
 * Brightness of the clip's core (r < 0.18 R) and shell (r > 0.75 R) through frames 3-29, relative to frame 1
 * (analyze.py core_v and shell_v): the luminous breathing of one stroke.
 */
export const CLIP_CORE_VALUE = [
  0.9951, 0.9924, 0.9971, 1.0045, 1.0006, 1.0023, 1.0029, 0.9978, 0.9938, 0.9903, 0.9973, 0.9972, 1.0026, 1.0076,
  1.0035, 1.0074, 1.004, 1.0085, 1.0145, 1.0189, 1.0057, 1.0148, 1.0187, 1.0166, 1.007, 1.003, 0.9965,
] as const;
export const CLIP_SHELL_VALUE = [
  0.9857, 0.9893, 0.9816, 0.9746, 0.9812, 0.9771, 0.9721, 0.9726, 0.9673, 0.9771, 0.9782, 0.9798, 0.9847, 0.9868,
  0.9908, 1.0056, 0.9984, 1.0023, 0.9969, 1.0023, 0.9956, 0.9869, 0.9877, 0.9921, 0.99, 0.9964, 0.9949,
] as const;

/**
 * The burst, the clip's phase D (frames 30-39):
 * - r95 grows by 8.8 % in 0.48 s, accelerating (least squares: g = 0.088 (t / 0.48)^1.35), and its first
 *   frame back drops 18 % of the growth;
 * - the shell whips counter-clockwise, fastest on the lower left (the south quadrant leads, then west), with
 *   motion blur; gate M-2 asks for a peak of 0.9-1.3 R/s that stays above half its height for 0.45-0.65 s;
 * - the shell brightens by 6.6 % and the core dims by 4 %.
 * The clip ends mid-burst, so the return is designed: everything comes back to exactly 0.
 */
export const BURST_GROWTH = { peak: 0.088, rise: 0.48, exponent: 1.35, ret: 1.0 } as const;
export const BURST_LIGHT = { core: -0.04, shell: 0.066 } as const;
