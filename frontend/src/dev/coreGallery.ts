import { createCoreRenderer } from "../components/core/coreRenderer";
import type { CoreState } from "../components/core/EnergyCore";

const STATES: CoreState[] = ["idle", "listening", "thinking", "responding", "executing", "alert"];
const grid = document.getElementById("grid")!;
for (const state of STATES) {
  const fig = document.createElement("figure");
  const canvas = document.createElement("canvas");
  const cap = document.createElement("figcaption");
  cap.textContent = state;
  fig.append(canvas, cap);
  grid.append(fig);
  // Same stage projection as the HUD, cropped to the core and pedestal.
  const window = { x: 506, y: 40, w: 620, h: 680 };
  const r = createCoreRenderer(canvas, { tier: "balanced", reducedMotion: false, window });
  r.setState(state);
  r.resize(window.w, window.h, canvas.clientWidth / window.w);
}
