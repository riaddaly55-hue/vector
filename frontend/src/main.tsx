import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { afterFirstOrbFrame } from "./orb/firstFrame";
import { motion } from "./motion/controller";
import { installMotionQA } from "./motion/qa";
import { storedCoreTier } from "./theme/accent";
import { power } from "./render3d/power";
import "@fontsource/inter/300.css";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "@fontsource/inter/700.css";
// Home clock (Light) and date (Regular), fitted to the reference; OFL-1.1, Latin subset only.
import "@fontsource/roboto/latin-300.css";
import "@fontsource/roboto/latin-400.css";
import "./theme/tokens.css";
import "./theme/components.css";
import "./theme/global.css";
import "./theme/screens.css";
import "./theme/motion.css";

// The Orb's quality follows Settings > Appearance > Core style (stored per browser; "auto" adapts).
motion.setTierSetting(storedCoreTier());
installMotionQA();
power.mark();

const root = document.getElementById("root");
if (!root) throw new Error("#root element missing");
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// Reference-device probe (gates P-1/P-2, scripts/device/README.md). With `?bench=p1` or `?bench=p2` it is
// loaded once the first Orb frame is on screen, so it never changes what it measures; otherwise nothing loads.
const bench = new URLSearchParams(window.location.search).get("bench");
if (bench === "p1" || bench === "p2") {
  afterFirstOrbFrame((timedOut) => {
    const at = performance.now();
    void import("./device/probe").then((m) => m.startProbe(bench, at, timedOut));
  });
}
