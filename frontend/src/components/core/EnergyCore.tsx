import { useI18n } from "../../i18n/I18n";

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

/**
 * Static-tier Energy Core (CSS only, ~0 GPU cost). The WebGL renderer with quality
 * tiers replaces the visual on Day 10; the state contract stays the same.
 */
export function EnergyCore({ state }: { state: CoreState }) {
  const { t } = useI18n();
  return (
    <div className="vx-core-wrap">
      <div className="vx-core" data-state={state} role="img" aria-label={`${t("core.state")}: ${state}`}>
        <div className="vx-core-ring" />
        <div className="vx-core-ring r2" />
        <div className="vx-core-orb" />
      </div>
      <div className="vx-core-caption">
        {t("core.state")}: {state}
      </div>
    </div>
  );
}
