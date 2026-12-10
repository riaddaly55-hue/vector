import { useLayoutEffect, useState } from "react";

/** The fixed design stage. Every view is laid out in these units and scaled uniformly to the window. */
export const STAGE = { width: 1600, height: 900 } as const;

/** How the stage sits in a viewport of `vw`×`vh` CSS px: uniform scale, centred (letterboxed). */
export interface StageFit {
  scale: number;
  /** CSS px of the stage's top-left corner in the viewport. */
  left: number;
  top: number;
}

export function stageFit(vw: number, vh: number): StageFit {
  const scale = Math.min(vw / STAGE.width, vh / STAGE.height) || 1;
  return { scale, left: vw / 2 - (STAGE.width / 2) * scale, top: vh / 2 - (STAGE.height / 2) * scale };
}

/** Stage point → viewport CSS px. Matches the `.vx-stage` CSS (centred, `translate(-50%,-50%) scale(s)`). */
export function stageToViewport(fit: StageFit, x: number, y: number): [number, number] {
  return [fit.left + x * fit.scale, fit.top + y * fit.scale];
}

const viewportFit = () =>
  typeof window === "undefined" ? stageFit(STAGE.width, STAGE.height) : stageFit(window.innerWidth, window.innerHeight);

/** The current stage fit, updated on window resize. */
export function useStageFit(): StageFit {
  const [fit, setFit] = useState(viewportFit);
  useLayoutEffect(() => {
    const update = () => setFit(viewportFit());
    update();
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);
  return fit;
}

/** CSS for an element that is the 1600×900 stage, scaled to the window. */
export const stageStyle = (fit: StageFit) => ({
  width: STAGE.width,
  height: STAGE.height,
  transform: `translate(-50%, -50%) scale(${fit.scale})`,
});
