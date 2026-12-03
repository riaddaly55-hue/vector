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
  const r = createCoreRenderer(canvas, { tier: "balanced", reducedMotion: false });
  r.setState(state);
  r.resize(canvas.clientWidth, canvas.clientHeight);
}
