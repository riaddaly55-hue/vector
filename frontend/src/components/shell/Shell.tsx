import { useEffect, useState } from "react";
import { useLatestEvent, usePolling } from "../../api/hooks";
import type { ApprovalItem, CapabilitiesResponse, SystemStatus } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { EnergyCore, toCoreState } from "../core/EnergyCore";
import { CapabilitiesPanel } from "../panels/CapabilitiesPanel";
import { GuardianPanel } from "../panels/GuardianPanel";
import { SystemPanel } from "../panels/SystemPanel";

const DOCK: { key: MessageKey; enabled: boolean }[] = [
  { key: "dock.dash", enabled: true },
  { key: "dock.research", enabled: false },
  { key: "dock.projects", enabled: false },
  { key: "dock.agents", enabled: false },
  { key: "dock.tools", enabled: false },
  { key: "dock.memory", enabled: false },
];

const RAIL = ["⌂", "◈", "✣", "›_", "▢", "≋", "◎"];

function useClock(): string {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return now.toLocaleTimeString([], { hour12: false });
}

export function Shell() {
  const { t, lang, setLang } = useI18n();
  const status = usePolling<SystemStatus>("/system/status", 5000);
  const caps = usePolling<CapabilitiesResponse>("/capabilities", 60000);
  const approvals = usePolling<{ items: ApprovalItem[] }>("/guardian/approvals", 3000);
  const coreEvent = useLatestEvent("core.state");
  const clock = useClock();

  const s = status.data;
  const level = status.error ? "danger" : !s ? "warn" : s.guardian.audit_ok ? "ok" : "danger";
  const label = status.error ? t("status.offline") : s?.guardian.audit_ok === false ? t("status.degraded") : t("status.operational");
  const coreState = status.error ? "error" : s && !s.guardian.audit_ok ? "alert" : toCoreState(coreEvent?.payload.state);

  return (
    <div className="vx-app">
      <header className="vx-top">
        <span className="vx-logo">V.E.C.T.O.R.</span>
        <span className="vx-subtitle">{t("app.subtitle")}</span>
        <span className="vx-top-spacer" />
        <span className="vx-status" data-testid="status">
          <span className="vx-dot" data-level={level} />
          {label}
        </span>
        <button className="vx-btn-ghost" onClick={() => setLang(lang === "en" ? "ar" : "en")}>
          {t("lang.switch")}
        </button>
        <span className="vx-clock">{clock}</span>
      </header>

      <nav className="vx-rail" aria-label="primary">
        {RAIL.map((glyph, i) => (
          <button key={glyph} className="vx-rail-item" aria-current={i === 0 ? "page" : undefined} disabled={i !== 0}>
            {glyph}
          </button>
        ))}
      </nav>

      <main className="vx-main">
        <div className="vx-col">
          <SystemPanel status={s} error={status.error} />
          <CapabilitiesPanel data={caps.data} error={caps.error} />
        </div>
        <div className="vx-col">
          <EnergyCore state={coreState} />
        </div>
        <div className="vx-col">
          <GuardianPanel status={s} approvals={approvals.data?.items ?? []} />
        </div>
      </main>

      <div className="vx-command">
        <form onSubmit={(e) => e.preventDefault()} title={t("command.unavailable")}>
          <span aria-hidden>🎙</span>
          <input placeholder={t("command.placeholder")} aria-label={t("command.placeholder")} disabled />
          <span className="vx-tag">{t("dock.planned")}</span>
        </form>
      </div>

      <nav className="vx-dock" aria-label="sections">
        {DOCK.map((d, i) => (
          <button key={d.key} aria-current={i === 0 ? "page" : undefined} disabled={!d.enabled} title={d.enabled ? undefined : t("dock.planned")}>
            {t(d.key)}
          </button>
        ))}
      </nav>
    </div>
  );
}
