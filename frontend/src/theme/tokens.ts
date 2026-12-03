/**
 * Icon tokens: rendered size (px) and stroke width (24-unit grid) for each place an icon is
 * used, measured on the reference HUD with scripts/visual_qa/fit_icons.cjs (joint fit per role,
 * reference softness sigma 0.62 px). Centres are stage pixels from the same fit.
 */
export const ICON = {
  rail: { size: 32.1, stroke: 1.8 },
  top: { size: 28.8, stroke: 2.1 },
  dock: { size: 29.4, stroke: 1.2 },
  module: { size: 23.9, stroke: 1.2 },
  mic: { size: 36.6, stroke: 1.35 },
  send: { size: 30.4, stroke: 1.65 },
  expand: { size: 16.75, stroke: 2.1 },
} as const;
