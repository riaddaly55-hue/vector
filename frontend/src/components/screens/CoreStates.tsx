import { useEffect, useState } from "react";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { STILL_TIME } from "../../render/canonical";
import { webglAvailable, type CoreState } from "../core/EnergyCore";
import { at, mid } from "./ScreenWindow";
import { SHEET_FRAMES, type ScreenProps } from "./types";

type Shown = "idle" | "listening" | "thinking" | "speaking" | "executing" | "alert";

/** The six states of the sheet strip, the renderer state that draws each, and its cell centre (window px). */
const SHOWN: { id: Shown; state: CoreState; x: number }[] = [
  { id: "idle", state: "idle", x: 300 },
  { id: "listening", state: "listening", x: 532 },
  { id: "thinking", state: "thinking", x: 757 },
  { id: "speaking", state: "responding", x: 982 },
  { id: "executing", state: "executing", x: 1192 },
  { id: "alert", state: "alert", x: 1410 },
];
const CELLS: [number, number][] = [[262, 412], [412, 645], [645, 873], [873, 1098], [1098, 1312], [1312, 1520]];

export const shownState = (s: CoreState): Shown =>
  s === "listening" ? "listening"
  : s === "thinking" || s === "processing" ? "thinking"
  : s === "responding" ? "speaking"
  : s === "executing" ? "executing"
  : s === "alert" || s === "error" ? "alert"
  : "idle";

/** Thumbnail = the stage around the orb (centre 816,378, radius 222), 2:1 so side motifs fit. */
const WIN = { x: 816 - 440, y: 378 - 220, w: 880, h: 440 };
const THUMB = { w: 132, h: 66 };

/**
 * Renders each state once with the production core renderer (one short-lived WebGL context,
 * frozen time) and keeps the frames as images. Without WebGL a CSS orb stands in.
 */
function useStateFrames(accent: string | null, scale: number): string[] | null {
  const [frames, setFrames] = useState<string[] | null>(null);
  useEffect(() => {
    if (!webglAvailable()) {
      setFrames([]);
      return;
    }
    let cancelled = false;
    import("../core/coreRenderer")
      .then(({ createCoreRenderer }) => {
        if (cancelled) return;
        const canvas = document.createElement("canvas");
        const r = createCoreRenderer(canvas, { tier: "balanced", reducedMotion: true, still: STILL_TIME ?? 0, window: WIN });
        r.setAccent(accent);
        r.resize(WIN.w, WIN.h, (THUMB.w * scale * (window.devicePixelRatio || 1)) / WIN.w);
        const out = SHOWN.map(({ state }) => {
          r.setState(state); // still mode: renders synchronously, so the frame can be read back now
          return canvas.toDataURL("image/png");
        });
        r.dispose();
        setFrames(out);
      })
      .catch(() => {
        if (!cancelled) setFrames([]);
      });
    return () => {
      cancelled = true;
    };
  }, [accent, scale]);
  return frames;
}

export function CoreStatesScreen({ data, actions, scale = 1 }: ScreenProps & { scale?: number }) {
  const { t } = useI18n();
  const f = SHEET_FRAMES.core;
  const frames = useStateFrames(actions.accent.toLowerCase() === "#63e8f3" ? null : actions.accent, scale);
  const current = shownState(data.coreState);
  return (
    <section className="vx-win vx-strip" data-screen="core" role="dialog" aria-modal="true" aria-label={t("scr.core.title")} tabIndex={-1} style={{ width: f.w, height: f.h }}>
      <svg className="vx-strip-tag" width="260" height="110" viewBox="0 0 260 110" aria-hidden>
        <path d="M252 21H37L17 55L37 89H252" />
      </svg>
      <h2 className="vx-strip-title" style={mid(42, 88.3 - 46 - 5.75, 200, 18)}>{t("scr.core.title")}</h2>
      <span className="vx-strip-sub" style={mid(42, 109.8 - 46 - 4.2, 210, 14)}>{t("scr.core.subtitle")}</span>
      <ul className="vx-strip-cells">
        {SHOWN.map((s, i) => {
          const [x0, x1] = CELLS[i] ?? [0, 0];
          const frame = frames?.[i];
          return (
            <li key={s.id} className="vx-state-cell" data-state={s.id} aria-current={current === s.id ? "true" : undefined} style={at(x0, 0, x1 - x0, f.h)}>
              <svg className="vx-brackets" width={x1 - x0} height={f.h} aria-hidden>
                <path d={`M${12} ${23}v-6h6M${x1 - x0 - 16} 17h6v6M${x1 - x0 - 10} ${93}v6h-6M18 99h-6v-6`} />
              </svg>
              <span className="vx-state-orb" style={at(s.x - x0 - THUMB.w / 2, 43.5 - THUMB.h / 2, THUMB.w, THUMB.h)}>
                {frame ? <img src={frame} alt="" width={THUMB.w} height={THUMB.h} /> : frames && <span className="vx-state-fallback" data-state={s.id} />}
              </span>
              <span className="vx-state-name" style={mid(s.x - x0 - 80, 82, 160, 16)}>{t(`scr.core.${s.id}` as MessageKey)}</span>
              <span className="vx-state-sub" style={mid(s.x - x0 - 80, 96, 160, 13)}>{t(`scr.core.${s.id}.sub` as MessageKey)}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
