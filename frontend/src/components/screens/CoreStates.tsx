import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { ORB_ART } from "../../orb/art";
import type { CoreState } from "../../orb/states";
import { Frame } from "../ui/Frame";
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
  : s === "thinking" || s === "processing" || s === "planning" || s === "verifying" ? "thinking"
  : s === "responding" ? "speaking"
  : s === "executing" ? "executing"
  : s === "alert" || s === "error" || s === "failure" || s === "awaiting_approval" ? "alert"
  : "idle";

const THUMB = { w: 132, h: 66 };
/**
 * Every state shows the same official Orb: states change only the motion's intensity and timing, never the
 * picture (docs/orb-identity-and-motion-spec.md, I-7), so a still thumbnail is identical for all six. The
 * art is scaled uniformly so its r95 is 30 px, anchored at the cell centre; `screen` blending makes its
 * black surround transparent.
 */
const ART_SCALE = 30 / ORB_ART.radius;
const ART_BOX = {
  left: THUMB.w / 2 - ORB_ART.anchor.x * ART_SCALE,
  top: THUMB.h / 2 - ORB_ART.anchor.y * ART_SCALE,
  width: ORB_ART.width * ART_SCALE,
  height: ORB_ART.height * ART_SCALE,
};

export function CoreStatesScreen({ data }: ScreenProps) {
  const { t } = useI18n();
  const f = SHEET_FRAMES.core;
  const current = shownState(data.coreState);
  return (
    <section className="vx-win vx-strip vx-framed" data-screen="core" role="dialog" aria-modal="true" aria-label={t("scr.core.title")} tabIndex={-1} style={{ width: f.w, height: f.h }}>
      {/* the strip is shown at about its sheet size, so it keeps the dashboard's 1 px frame (cut = .vx-strip --vx-cut) */}
      <Frame w={f.w} h={f.h} cut={12} tone="window" accent={420} />
      <svg className="vx-strip-tag" width="260" height="110" viewBox="0 0 260 110" aria-hidden>
        <path d="M252 21H37L17 55L37 89H252" />
      </svg>
      <h2 className="vx-strip-title" style={mid(42, 88.3 - 46 - 5.75, 200, 18)}>{t("scr.core.title")}</h2>
      <span className="vx-strip-sub" style={mid(42, 109.8 - 46 - 4.2, 210, 14)}>{t("scr.core.subtitle")}</span>
      <ul className="vx-strip-cells">
        {SHOWN.map((s, i) => {
          const [x0, x1] = CELLS[i] ?? [0, 0];
          return (
            <li key={s.id} className="vx-state-cell" data-state={s.id} aria-current={current === s.id ? "true" : undefined} style={at(x0, 0, x1 - x0, f.h)}>
              <svg className="vx-brackets" width={x1 - x0} height={f.h} aria-hidden>
                <path d={`M${12} ${23}v-6h6M${x1 - x0 - 16} 17h6v6M${x1 - x0 - 10} ${93}v6h-6M18 99h-6v-6`} />
              </svg>
              <span className="vx-state-orb" style={at(s.x - x0 - THUMB.w / 2, 43.5 - THUMB.h / 2, THUMB.w, THUMB.h)}>
                <img src={ORB_ART.url} alt="" draggable={false} style={ART_BOX} />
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
