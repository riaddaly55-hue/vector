import { useI18n } from "../../i18n/I18n";
import { DASHBOARD_PLACEMENT, stageHitCircle } from "../../orb/placement";
import type { CoreState } from "../../orb/states";

/**
 * The dashboard's centre slot. The Orb itself is drawn by the app-level `OrbLayer` (same art, moved and
 * scaled uniformly); this element only states the core state for assistive technology and opens the
 * Core States screen. It draws nothing: no instruments, pedestal, floor or tint.
 */
export function CoreSlot({ state, onOpen }: { state: CoreState; onOpen: () => void }) {
  const { t } = useI18n();
  const { cx, cy, r } = stageHitCircle(DASHBOARD_PLACEMENT);
  const box = { left: cx - r, top: cy - r, width: 2 * r, height: 2 * r };
  return (
    <>
      <div className="vx-core-box" data-state={state} role="img" aria-label={`${t("core.state")}: ${state}`} style={box} />
      <button type="button" className="vx-core-open" onClick={onOpen} aria-label={t("scr.core.title")} title={t("scr.core.title")} style={box} />
    </>
  );
}
