import { useState, type ComponentType } from "react";
import type { CapabilitiesResponse, Maturity } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { ICON } from "../../theme/tokens";
import { IconBox, IconEye, IconLayers, IconTools } from "../icons";
import { MoreButton, Panel } from "./Panel";

const BOX = { left: 167, top: 459, width: 335, height: 188 };

const MODULES: { id: string; key: MessageKey; Icon: ComponentType<{ size?: number; strokeWidth?: number }> }[] = [
  { id: "core.reasoning", key: "module.reasoning", Icon: IconBox },
  { id: "tools.vision", key: "module.vision", Icon: IconEye },
  { id: "tools.registry", key: "module.tools", Icon: IconTools },
  { id: "memory.short_long", key: "module.memory", Icon: IconLayers },
];

export function maturityKey(m: Maturity | undefined): MessageKey {
  if (!m) return "loading";
  if (m === "M3" || m === "M4" || m === "M5") return "modules.built";
  return m === "M2" ? "modules.progress" : "modules.planned";
}

/** The four core modules and their real maturity from the backend registry. */
export function ModulesPanel({ data, onMore }: { data: CapabilitiesResponse | null; onMore: () => void }) {
  const { t } = useI18n();
  const [selected, setSelected] = useState(MODULES[0]!.id);
  const byId = new Map(data?.items.map((c) => [c.id, c]));
  return (
    <Panel title={t("panel.modules")} box={BOX} testId="modules-panel" from="start" order={4} action={<MoreButton label={t("modules.all")} onClick={onMore} />}>
      <ul className="vx-modules">
        {MODULES.map(({ id, key, Icon }) => {
          const cap = byId.get(id);
          return (
            <li key={id} data-motion="item" data-motion-from="start">
              <button
                className="vx-module"
                aria-pressed={selected === id}
                onClick={() => setSelected(id)}
                title={cap ? `${cap.name} · ${cap.maturity} · ${t("phase")} ${cap.phase}` : undefined}
              >
                <Icon size={ICON.module.size} strokeWidth={ICON.module.stroke} />
                <span className="vx-module-name">{t(key)}</span>
                <span
                  className={cap ? "vx-module-state" : "vx-module-state vx-loading"}
                  data-built={cap ? maturityKey(cap.maturity) === "modules.built" : false}
                >
                  {t(maturityKey(cap?.maturity))}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}
