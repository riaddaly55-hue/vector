import { useI18n } from "../../i18n/I18n";
import type { SystemStatus } from "../../api/types";
import { Panel, Row } from "./Panel";

const fmt = (mb: number | null) => (mb === null ? "—" : mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`);

export function SystemPanel({ status, error }: { status: SystemStatus | null; error: string | null }) {
  const { t } = useI18n();
  if (!status) {
    return (
      <Panel title={t("panel.system")} testId="system-panel">
        {error ? <p className="vx-error">{error}</p> : <p className="vx-muted">{t("loading")}</p>}
      </Panel>
    );
  }
  const hw = status.hardware;
  const memUsed =
    hw.mem_total_mb && hw.mem_available_mb !== null
      ? ((hw.mem_total_mb - hw.mem_available_mb) / hw.mem_total_mb) * 100
      : undefined;
  return (
    <Panel title={t("panel.system")} testId="system-panel">
      <Row label={t("system.profile")} value={`${status.profile} · v${status.version}`} />
      <Row label={t("system.cpu")} value={`${hw.cpu_count}× ${hw.cpu_model ?? hw.arch}`} />
      <Row
        label={t("system.memory")}
        value={`${fmt(hw.mem_available_mb)} / ${fmt(hw.mem_total_mb)}`}
        percent={memUsed}
      />
      <Row label={t("system.disk")} value={fmt(hw.disk_free_mb)} />
      <Row label={t("system.process")} value={hw.process_rss_mb === null ? "—" : `${hw.process_rss_mb} MB`} />
      <Row label={t("system.tier")} value={hw.recommended_hud_tier} />
      {error && <p className="vx-error">{error}</p>}
    </Panel>
  );
}
