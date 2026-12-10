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

/**
 * Brand colours for canvas drawing and SVG gradient stops, where a CSS custom property cannot be read.
 * The same values as the palette in tokens.css (src/test/brand.test.ts checks that they agree).
 */
export const BRAND = {
  gold50: "#fff6e0",
  gold100: "#ffe7b0",
  gold200: "#ffd27a",
  gold300: "#f2bd5c",
  gold400: "#dca43c",
  gold500: "#c48a2c",
  gold600: "#9c6a20",
  gold700: "#6b4716",
  gold800: "#3a260c",
  gold900: "#1a1106",
  orange: "#ef792f",
  ember: "#af5500",
} as const;
