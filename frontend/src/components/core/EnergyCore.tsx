import { useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n/I18n";
import { STILL_TIME } from "../../render/canonical";
import type { CoreRenderer, QualityTier } from "./coreRenderer";

export type CoreState =
  | "startup"
  | "idle"
  | "listening"
  | "thinking"
  | "processing"
  | "executing"
  | "responding"
  | "alert"
  | "error";

const STATES: ReadonlySet<string> = new Set([
  "startup", "idle", "listening", "thinking", "processing", "executing", "responding", "alert", "error",
]);

export function toCoreState(value: unknown): CoreState {
  return typeof value === "string" && STATES.has(value) ? (value as CoreState) : "idle";
}

export function webglAvailable(): boolean {
  if (typeof window === "undefined" || typeof WebGLRenderingContext === "undefined") return false;
  try {
    const c = document.createElement("canvas");
    return Boolean(c.getContext("webgl2") ?? c.getContext("webgl"));
  } catch {
    return false;
  }
}

// Box in stage coordinates (1600×900 reference). The orb centre is at (816, 378).
const STAGE_SIZE = { width: 1600, height: 900 };
export const CORE_BOX = { left: 506, top: 40, width: 620, height: 680 };
const C = { x: 310, y: 338 };

function arc(r: number, a0: number, a1: number): string {
  const p = (a: number) => {
    const t = (a * Math.PI) / 180;
    return `${(C.x + r * Math.cos(t)).toFixed(1)} ${(C.y + r * Math.sin(t)).toFixed(1)}`;
  };
  return `M ${p(a0)} A ${r} ${r} 0 ${Math.abs(a1 - a0) > 180 ? 1 : 0} 1 ${p(a1)}`;
}

/** Flat HUD instrumentation drawn around the 3D orb (arcs, ticks, brackets). */
function CoreInstruments() {
  const bracket = (x: number, y: number, sx: number, sy: number) =>
    `M ${x} ${y + 18 * sy} V ${y} H ${x + 18 * sx}`;
  return (
    <svg className="vx-core-hud" viewBox={`0 0 ${CORE_BOX.width} ${CORE_BOX.height}`} aria-hidden>
      <defs>
        <radialGradient id="vxFlare">
          <stop offset="0" stopColor="#fff" stopOpacity="1" />
          <stop offset="0.25" stopColor="#dff6ff" stopOpacity=".5" />
          <stop offset="1" stopColor="#dff6ff" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="vxOuter" x1="0" x2="1">
          <stop offset="0" stopColor="#c9d6dc" stopOpacity="0" />
          <stop offset=".5" stopColor="#c9d6dc" stopOpacity=".55" />
          <stop offset="1" stopColor="#c9d6dc" stopOpacity="0" />
        </linearGradient>
      </defs>
      {/* outermost faint arc and its top flare */}
      <path d={arc(313, -160, -20)} stroke="url(#vxOuter)" strokeWidth="1.4" fill="none" />
      <ellipse cx={C.x - 8} cy={C.y - 313} rx="28" ry="5" fill="url(#vxFlare)" opacity=".8" />
      <circle cx={C.x - 8} cy={C.y - 313} r="2.2" fill="#fff" />
      {/* main instrument ring */}
      <circle cx={C.x} cy={C.y} r="270" stroke="#9fb4bd" strokeOpacity=".16" strokeWidth="1" fill="none" />
      <circle cx={C.x} cy={C.y} r="262" stroke="#b8c9d0" strokeOpacity=".22" strokeWidth="1.2" fill="none" strokeDasharray="1 9" />
      <g stroke="#bfe3f0" strokeWidth="4" fill="none" strokeLinecap="butt" className="vx-core-arcs">
        <path d={arc(270, -154, -129)} strokeOpacity=".85" />
        <path d={arc(271, -58, -35)} strokeOpacity=".85" />
        <path d={arc(274, -17, -4)} strokeOpacity=".75" />
        <path d={arc(268, 161, 169)} strokeOpacity=".55" />
      </g>
      {/* crosshair ticks */}
      <g stroke="#cfdde3" strokeOpacity=".55" strokeWidth="1.2">
        <path d={`M ${C.x - 278} ${C.y} h 16`} />
        <path d={`M ${C.x + 262} ${C.y} h 16`} />
        <path d={`M ${C.x - 8} ${C.y - 273} v 14`} />
        <path d={`M ${C.x - 8} ${C.y - 252} v 6`} />
      </g>
      {/* corner brackets */}
      <g stroke="#cfdde3" strokeOpacity=".45" strokeWidth="1.2" fill="none">
        <path d={bracket(39, 128, 1, 1)} />
        <path d={bracket(604, 128, -1, 1)} />
        <path d={bracket(39, 535, 1, -1)} />
        <path d={bracket(604, 535, -1, -1)} />
      </g>
    </svg>
  );
}

interface Props {
  state: CoreState;
  tier?: QualityTier;
  /** Accent from Settings (null/undefined = default cyan). */
  accent?: string | null;
  /** Opens the Core States screen when the orb is activated. */
  onOpen?: () => void;
}

/**
 * Energy Core. Renders the WebGL orb when WebGL is available (lazy-loaded chunk) and a
 * CSS fallback otherwise. The state contract is shared with the backend `core.state` event.
 */
export function EnergyCore({ state, tier = "balanced", accent = null, onOpen }: Props) {
  const { t } = useI18n();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rendererRef = useRef<CoreRenderer | null>(null);
  const stateRef = useRef(state);
  const accentRef = useRef(accent);
  const [mode, setMode] = useState<"pending" | "webgl" | "fallback">(() =>
    webglAvailable() ? "pending" : "fallback",
  );

  useEffect(() => {
    if (mode === "fallback") return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    let cancelled = false;
    let observer: ResizeObserver | null = null;
    let removeResize = () => {};
    import("./coreRenderer")
      .then(({ createCoreRenderer }) => {
        if (cancelled) return;
        const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
        const r = createCoreRenderer(canvas, { tier, reducedMotion, still: STILL_TIME ?? undefined });
        rendererRef.current = r;
        r.setAccent(accentRef.current);
        r.setState(stateRef.current);
        // The canvas covers the whole 1600×900 stage; the stage itself is CSS-scaled, so the
        // device pixels per stage pixel are the on-screen width ratio times devicePixelRatio.
        const fit = () => {
          const rect = canvas.getBoundingClientRect();
          const scale = ((rect.width || STAGE_SIZE.width) / STAGE_SIZE.width) * (window.devicePixelRatio || 1);
          r.resize(STAGE_SIZE.width, STAGE_SIZE.height, scale);
        };
        fit();
        observer = new ResizeObserver(fit);
        observer.observe(canvas);
        window.addEventListener("resize", fit);
        removeResize = () => window.removeEventListener("resize", fit);
        setMode("webgl");
      })
      .catch(() => {
        if (!cancelled) setMode("fallback");
      });
    return () => {
      cancelled = true;
      observer?.disconnect();
      removeResize();
      rendererRef.current?.dispose();
      rendererRef.current = null;
    };
    // The renderer is rebuilt only when the quality tier changes.
  }, [tier, mode === "fallback"]);

  useEffect(() => {
    stateRef.current = state;
    rendererRef.current?.setState(state);
  }, [state]);

  useEffect(() => {
    accentRef.current = accent;
    rendererRef.current?.setAccent(accent);
  }, [accent]);

  return (
    <>
      {mode !== "fallback" && (
        <canvas
          ref={canvasRef}
          className="vx-scene-canvas"
          aria-hidden
          style={{ left: 0, top: 0, width: STAGE_SIZE.width, height: STAGE_SIZE.height }}
        />
      )}
      <div
        className="vx-core-box"
        data-state={state}
        data-renderer={mode}
        role="img"
        aria-label={`${t("core.state")}: ${state}`}
        style={{ left: CORE_BOX.left, top: CORE_BOX.top, width: CORE_BOX.width, height: CORE_BOX.height }}
      >
        <CoreInstruments />
        {mode === "fallback" && (
          <>
            <div className="vx-core-glow" />
            <div className="vx-core" data-state={state}>
              <div className="vx-core-ring" />
              <div className="vx-core-ring r2" />
              <div className="vx-core-orb" />
            </div>
          </>
        )}
      </div>
      {onOpen && (
        <button
          type="button"
          className="vx-core-open"
          onClick={onOpen}
          aria-label={t("scr.core.title")}
          title={t("scr.core.title")}
          style={{ left: 816 - 200, top: 378 - 200, width: 400, height: 400 }}
        />
      )}
    </>
  );
}
