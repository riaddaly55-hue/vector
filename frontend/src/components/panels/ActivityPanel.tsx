import { useI18n } from "../../i18n/I18n";
import { MoreButton, Panel } from "./Panel";

const BOX = { left: 167, top: 307, width: 335, height: 131 };
// The reference shows 29 bars (x 204-477, 9.75 px pitch, bottom at y 405, 35 px tall at the peak).
export const ACTIVITY_SAMPLES = 29;

/** CPU utilisation history (one bar per status sample, newest on the right). */
export function ActivityPanel({ samples, onMore }: { samples: (number | null)[]; onMore?: () => void }) {
  const { t } = useI18n();
  // Auto-scaled to the busiest sample (min 10 %) so quiet systems still show variation;
  // absolute values are in the tooltip of each bar.
  const peak = Math.max(10, ...samples.map((v) => v ?? 0));
  const padded = [...Array(Math.max(0, ACTIVITY_SAMPLES - samples.length)).fill(null), ...samples].slice(-ACTIVITY_SAMPLES);
  return (
    <Panel title={t("panel.activity")} box={BOX} testId="activity-panel" from="start" order={3} action={onMore ? <MoreButton label={t("scr.performance.title")} onClick={onMore} muted /> : <MoreButton label={t("planned")} disabled />}>
      <div className="vx-activity" title={t("activity.hint")}>
        {padded.map((v, i) => (
          <span
            key={i}
            className="vx-activity-bar"
            data-motion="bar"
            data-empty={v === null}
            title={v === null ? undefined : `CPU ${Math.round(v)}%`}
            style={{ height: `${v === null ? 6 : Math.max(8, Math.min(100, (v / peak) * 100))}%` }}
          />
        ))}
      </div>
    </Panel>
  );
}
