import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { StageFit } from "../components/shell/stage";
import { isCovered } from "../motion/covered";
import { motion } from "../motion/controller";
import { easingFn } from "../motion/easing";
import { loopStarted, loopStopped, orbFrames } from "../motion/frameStats";
import { DURATION, EASE } from "../motion/tokens";
import { STILL_TIME } from "../render/canonical";
import { ORB_ART, ORB_LAYER_MAP } from "./art";
import { markFirstOrbFrame } from "./firstFrame";
import { stillUniforms, TIERS, type OrbUniforms } from "./motion";
import { backingSize, cssArtBox, deviceFrame, type DeviceFrame, type OrbPlacement } from "./placement";
import { createOrbRenderer, type OrbBackend, type OrbRenderer } from "./renderer";

export type OrbMode = "pending" | OrbBackend | "img";

const hasWebGL = () =>
  typeof window !== "undefined" &&
  (typeof window.WebGL2RenderingContext !== "undefined" || typeof window.WebGLRenderingContext !== "undefined");

function loadImage(src: string): Promise<HTMLImageElement> {
  const img = new Image();
  img.decoding = "async";
  img.src = src;
  if (typeof img.decode === "function") return img.decode().then(() => img);
  return new Promise((resolve, reject) => {
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`${src} failed to load`));
  });
}

/**
 * The art, and its layer map (82 kB, loaded alongside it). Without the map the Orb still moves, blending its
 * two motion fields by radius alone.
 */
function loadArt(): Promise<[HTMLImageElement, HTMLImageElement | null]> {
  return Promise.all([loadImage(ORB_ART.url), loadImage(ORB_LAYER_MAP.url).catch(() => null)]);
}

interface Props {
  placement: OrbPlacement;
  fit: StageFit;
}

/** How long the Orb takes to move between views, ms; its curve starts and stops on screen. */
export const ORB_MOVE_MS = DURATION.deliberate + 200;
const moveEase = easingFn(EASE.move);

export interface OrbMove {
  from: OrbPlacement;
  to: OrbPlacement;
  t0: number;
}

const lerp = (a: number, b: number, k: number) => a + (b - a) * k;

/** The placement during a move at `now` (ms): translation and one uniform scale only (spec I-2). */
export function placementAt(m: OrbMove | null, target: OrbPlacement, now: number): OrbPlacement {
  if (!m) return target;
  const k = moveEase(Math.max(0, Math.min(1, (now - m.t0) / ORB_MOVE_MS)));
  if (k >= 1) return target;
  return { x: lerp(m.from.x, m.to.x, k), y: lerp(m.from.y, m.to.y, k), scale: Math.exp(lerp(Math.log(m.from.scale), Math.log(m.to.scale), k)) };
}

/** The last drawn frame, for the QA harness (window.__vxMotion.orb()). */
export interface OrbFrameInfo {
  frame: DeviceFrame | null;
  placement: OrbPlacement | null;
  uniforms: OrbUniforms | null;
  exact: boolean;
  drawn: number;
}
export const orbInfo: OrbFrameInfo = { frame: null, placement: null, uniforms: null, exact: true, drawn: 0 };

/**
 * The one Orb. A full-viewport layer under the HUD that draws the official art at `placement` with the
 * WebGL renderer (WebGL2, else WebGL1) on an exact device-pixel grid. Without WebGL, or if the context is
 * lost, it shows the same art as an `<img>`: every path shows the same picture (spec I-1). There is nothing
 * else in the layer: no pedestal, floor, reflection or tint (I-2, I-3).
 *
 * Motion (docs/design/vector-motion-system.md §3): while the tier in force animates, one requestAnimationFrame
 * loop draws the Orb's life at the tier's frame rate; it pauses while the page is hidden and is cancelled on
 * unmount. A new placement moves the Orb there with translation and uniform scale. Reduced motion, the
 * static tier and `?still=0` draw the exact art and run no loop.
 */
export function OrbLayer({ placement, fit }: Props) {
  const layerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rendererRef = useRef<OrbRenderer | null>(null);
  const [mode, setMode] = useState<OrbMode>(() => (hasWebGL() ? "pending" : "img"));
  const [ready, setReady] = useState(false);
  const [animated, setAnimated] = useState(() => STILL_TIME === null && TIERS[motion.tier].fps > 0);
  const latest = useRef({ placement, fit });
  latest.current = { placement, fit };
  const move = useRef<OrbMove | null>(null);
  const shown = useRef<OrbPlacement>(placement);
  const loopOn = useRef(false);

  /** Draws one frame at `now` (ms) with motion parameters `u` (null: the exact art). */
  const drawFrame = (now: number, u: OrbUniforms | null) => {
    const canvas = canvasRef.current;
    const r = rendererRef.current;
    if (!canvas || !r || !canvas.clientWidth || !canvas.clientHeight) return false;
    const target = latest.current.placement;
    const p = placementAt(move.current, target, now);
    if (move.current && p === target) move.current = null;
    shown.current = p;
    const f = deviceFrame(p, latest.current.fit, canvas.width / canvas.clientWidth, canvas.height / canvas.clientHeight);
    const res = r.draw(f, u ? { u, tier: TIERS[motion.tier] } : undefined);
    if (res === null) {
      setMode("img");
      return false;
    }
    // full precision: QA emulates the renderer from this frame, and 4 decimals of scale shift edges by 0.05 px
    const attr = [f.originX, f.originY, f.scaleX, f.scaleY].join(",");
    if (layerRef.current && layerRef.current.getAttribute("data-orb-frame") !== attr) layerRef.current.setAttribute("data-orb-frame", attr);
    orbInfo.frame = f;
    orbInfo.placement = p;
    orbInfo.uniforms = u;
    orbInfo.exact = res.exact;
    orbInfo.drawn += 1;
    setReady(true);
    return true;
  };

  /** A redraw outside the loop: the exact art, or the QA still at `?still=t`. */
  const redraw = () => {
    if (loopOn.current) return; // the loop draws the next frame anyway
    const t = STILL_TIME ?? 0;
    const tier = motion.tier;
    drawFrame(performance.now(), t > 0 && TIERS[tier].fps > 0 ? stillUniforms(t, tier) : null);
  };

  // Create the renderer once the art is decoded.
  useEffect(() => {
    if (mode !== "pending") return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    let cancelled = false;
    const onLost = (e: Event) => {
      e.preventDefault();
      rendererRef.current = null;
      setReady(false);
      setMode("img");
    };
    canvas.addEventListener("webglcontextlost", onLost);
    loadArt()
      .then(([img, map]) => {
        if (cancelled) return;
        const r = createOrbRenderer(canvas, img, map);
        if (!r) {
          setMode("img");
          return;
        }
        rendererRef.current = r;
        setMode(r.backend);
      })
      .catch(() => {
        if (!cancelled) setMode("img");
      });
    return () => {
      cancelled = true;
      canvas.removeEventListener("webglcontextlost", onLost);
      rendererRef.current?.dispose();
      rendererRef.current = null;
    };
    // Runs once per mount; a lost context switches to the <img> path for the rest of the session.
  }, []);

  // Keep the backing store on the exact device-pixel grid of the viewport.
  useLayoutEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || mode === "img") return;
    const size = (w: number, h: number) => {
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      redraw();
    };
    const fallback = () => size(...backingSize([canvas.clientWidth, canvas.clientHeight], window.devicePixelRatio));
    fallback();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", fallback);
      return () => window.removeEventListener("resize", fallback);
    }
    const ro = new ResizeObserver((entries) => {
      const e = entries[0];
      const box = e?.devicePixelContentBoxSize?.[0];
      const css = e?.contentBoxSize?.[0];
      if (!css) return fallback();
      // the exact device-pixel box when it is trustworthy (see backingSize)
      size(...backingSize([css.inlineSize, css.blockSize], window.devicePixelRatio, box ? [box.inlineSize, box.blockSize] : null));
    });
    try {
      ro.observe(canvas, { box: "device-pixel-content-box" });
    } catch {
      ro.observe(canvas);
    }
    return () => ro.disconnect();
  }, [mode]);

  // Reduced motion, the owner's tier and "auto" decide whether the loop runs.
  useEffect(() => {
    if (STILL_TIME !== null) return;
    return motion.subscribe(() => setAnimated(TIERS[motion.tier].fps > 0));
  }, []);

  // The motion loop: one requestAnimationFrame chain, paced to the tier, paused while the page is hidden.
  useEffect(() => {
    if (!animated || (mode !== "webgl2" && mode !== "webgl") || !rendererRef.current) return;
    let raf = 0;
    let last = -1;
    let stopped = false;
    let covered = false;
    loopOn.current = true;
    loopStarted();
    orbFrames.gap();
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      motion.start(now);
      const interval = motion.frameInterval;
      if (interval === 0) return; // static now: the subscription stops this loop
      if (last >= 0 && now - last < interval * 0.9) return;
      if (isCovered()) {
        if (!covered) motion.pause(now);
        covered = true;
        return;
      }
      if (covered) {
        motion.resume(now);
        orbFrames.gap();
        covered = false;
        last = -1;
      }
      const dt = last < 0 ? 0 : now - last;
      last = now;
      if (drawFrame(now, motion.sample(now))) {
        orbFrames.record(now);
        if (dt > 0) motion.frame(dt, now);
      }
    };
    const onVisibility = () => {
      if (stopped) return;
      cancelAnimationFrame(raf);
      if (document.visibilityState === "hidden") {
        motion.pause(performance.now());
        return;
      }
      motion.resume(performance.now());
      orbFrames.gap();
      last = -1;
      raf = requestAnimationFrame(tick);
    };
    document.addEventListener("visibilitychange", onVisibility);
    raf = requestAnimationFrame(tick);
    return () => {
      stopped = true;
      cancelAnimationFrame(raf);
      document.removeEventListener("visibilitychange", onVisibility);
      loopOn.current = false;
      loopStopped();
      move.current = null;
      redraw(); // leave the exact art on screen
    };
  }, [animated, mode]);

  // The first frame on screen, for the reference-device probe (P-1); recorded once per page load.
  useEffect(() => {
    if (ready && mode !== "pending") markFirstOrbFrame(mode);
  }, [ready, mode]);

  // A new placement: move there while the loop runs (translation and uniform scale), otherwise jump.
  useEffect(() => {
    const to = placement;
    const from = shown.current;
    if (loopOn.current && !motion.reduced && (from.x !== to.x || from.y !== to.y || from.scale !== to.scale)) {
      move.current = { from, to, t0: performance.now() };
    } else {
      move.current = null;
      shown.current = to;
    }
    redraw();
  }, [placement.x, placement.y, placement.scale]);

  // Redraw whenever the stage fit or the renderer changes.
  useEffect(() => {
    redraw();
  }, [fit.scale, fit.left, fit.top, mode]);

  const img = mode === "img" ? cssArtBox(placement, fit) : null;
  return (
    <div
      ref={layerRef}
      className="vx-orb-layer"
      aria-hidden
      data-orb-renderer={mode}
      data-orb-ready={ready ? "true" : "false"}
      data-orb-motion={animated && mode !== "img" ? "live" : "still"}
    >
      {mode !== "img" && <canvas ref={canvasRef} className="vx-orb-canvas" />}
      {img && (
        <img
          className="vx-orb-img"
          src={ORB_ART.url}
          alt=""
          draggable={false}
          onLoad={() => setReady(true)}
          style={{ left: img.left, top: img.top, width: img.width, height: img.height }}
        />
      )}
    </div>
  );
}
