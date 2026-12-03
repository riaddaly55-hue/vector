import { useI18n } from "../../i18n/I18n";
import type { CapabilitiesResponse } from "../../api/types";
import { Panel } from "./Panel";

const BUILT = new Set(["M3", "M4", "M5"]);

/** Shows the honest maturity of every capability, straight from the backend registry. */
export function CapabilitiesPanel({ data, error }: { data: CapabilitiesResponse | null; error: string | null }) {
  const { t } = useI18n();
  return (
    <Panel title={t("panel.modules")} testId="capabilities-panel">
      {error && <p className="vx-error">{error}</p>}
      {!data && !error && <p className="vx-muted">{t("loading")}</p>}
      {data && (
        <ul className="vx-list">
          {data.items.map((cap) => (
            <li
              key={cap.id}
              title={[`Phase ${cap.phase}`, cap.priority, data.labels[cap.maturity], cap.notes]
                .filter(Boolean)
                .join(" · ")}
            >
              <span>{cap.name}</span>
              <span className="vx-tag" data-built={BUILT.has(cap.maturity)}>
                {cap.maturity} ·{" "}
                {BUILT.has(cap.maturity)
                  ? t("modules.built")
                  : cap.maturity === "M2"
                    ? t("modules.progress")
                    : t("modules.planned")}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
