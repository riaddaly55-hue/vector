import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { StageFit } from "../components/shell/stage";
import { ORB_ART } from "./art";
import { markFirstOrbFrame } from "./firstFrame";
import { backingSize, cssArtBox, deviceFrame, type DeviceFrame, type OrbPlacement } from "./placement";
import { createOrbRenderer, type OrbBackend, type OrbRenderer } from "./renderer";

export type OrbMode = "pending" | OrbBackend | "img";

const hasWebGL = () =>
  typeof window !== "undefined" &&
  (typeof window.WebGL2RenderingContext !== "undefined" || typeof window.WebGLRenderingContext !== "undefined");

function loadArt(): Promise<HTMLImageElement> {
  const img = new Image();
  img.decoding = "async";
  img.src = ORB_ART.url;
  if (typeof img.decode === "function") return img.decode().then(() => img);
  return new Promise((resolve, reject) => {
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("orb art failed to load"));
  });
}

interface Props {
  placement: OrbPlacement;
  fit: StageFit;
}

/**
 * The one Orb. A full-viewport layer under the HUD that draws the official art at `placement` with the
 * WebGL renderer (WebGL2, else WebGL1) on an exact device-pixel grid. Without WebGL, or if the context is
 * lost, it shows the same art as an `<img>`: every path shows the same picture (spec I-1). There is nothing
 * else in the layer: no pedestal, floor, reflection or tint (I-2, I-3).
 *
 * Motion arrives on Day 2; today every frame is motion phase 0, the unmodified art.
 */
export function OrbLayer({ placement, fit }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rendererRef = useRef<OrbRenderer | null>(null);
  const [mode, setMode] = useState<OrbMode>(() => (hasWebGL() ? "pending" : "img"));
  const [frame, setFrame] = useState<DeviceFrame | null>(null);
  const [ready, setReady] = useState(false);
  const latest = useRef({ placement, fit });
  latest.current = { placement, fit };

  const redraw = () => {
    const canvas = canvasRef.current;
    const r = rendererRef.current;
    if (!canvas || !r || !canvas.clientWidth || !canvas.clientHeight) return;
    const f = deviceFrame(
      latest.current.placement,
      latest.current.fit,
      canvas.width / canvas.clientWidth,
      canvas.height / canvas.clientHeight,
    );
    if (r.draw(f) === null) {
      setMode("img");
      return;
    }
    setFrame(f);
    setReady(true);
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
      .then((img) => {
        if (cancelled) return;
        const r = createOrbRenderer(canvas, img);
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

  // The first frame on screen, for the reference-device probe (P-1); recorded once per page load.
  useEffect(() => {
    if (ready && mode !== "pending") markFirstOrbFrame(mode);
  }, [ready, mode]);

  // Redraw whenever the placement or the stage fit changes.
  useEffect(() => {
    redraw();
  }, [placement.x, placement.y, placement.scale, fit.scale, fit.left, fit.top, mode]);

  const img = mode === "img" ? cssArtBox(placement, fit) : null;
  return (
    <div
      className="vx-orb-layer"
      aria-hidden
      data-orb-renderer={mode}
      data-orb-ready={ready ? "true" : "false"}
      // full precision: QA emulates the renderer from this frame, and 4 decimals of scale shift edges by 0.05 px
      data-orb-frame={frame ? [frame.originX, frame.originY, frame.scaleX, frame.scaleY].join(",") : undefined}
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
