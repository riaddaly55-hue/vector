import { useI18n } from "../../i18n/I18n";
import { HOME_PLACEMENT, stageHitCircle } from "../../orb/placement";
import { stageStyle, type StageFit } from "../shell/stage";
import { useClock } from "./clock";
import { ClockWidget } from "./ClockWidget";

/**
 * The idle home screen: the Orb, the clock and the date on pure black, and nothing else
 * ("HIDDEN BY DEFAULT — AVAILABLE ON DEMAND"). The Orb itself is drawn by the app-level `OrbLayer` at
 * `HOME_PLACEMENT`; this view adds the clock and an invisible hit target over the Orb that opens the
 * workspaces (as do Ctrl/⌘+K).
 */
export function Home({ fit, onOpen }: { fit: StageFit; onOpen: () => void }) {
  const { t } = useI18n();
  const now = useClock();
  const hit = stageHitCircle(HOME_PLACEMENT);
  return (
    <main className="vx-stage vx-home" style={stageStyle(fit)} aria-label={t("home.label")} data-view="home">
      <ClockWidget now={now} />
      <button
        type="button"
        className="vx-orb-hit"
        aria-label={t("home.open")}
        aria-describedby="vx-home-hint"
        onClick={onOpen}
        style={{ left: hit.cx - hit.r, top: hit.cy - hit.r, width: 2 * hit.r, height: 2 * hit.r }}
      />
      <span id="vx-home-hint" className="vx-sr">
        {t("home.open_hint")}
      </span>
    </main>
  );
}
