import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";

/** The owner's personality and behaviour settings (Directive #7): stored on the server and
 * applied to every model prompt (Core chat, planner, agents, Missions). They change tone, depth
 * and initiative, never the safety boundary. */
export const OWNER_FIELDS = [
  "tone",
  "detail",
  "language",
  "explanation_depth",
  "explain_before_acting",
  "initiative",
  "interaction_style",
  "humour",
  "talk",
] as const;
type Field = (typeof OWNER_FIELDS)[number];
type Settings = Record<Field, string>;
interface Payload {
  settings: Settings;
  options: Record<Field, string[]>;
  updated_at: string | null;
}

export function OwnerSettingsForm({ style }: { style?: React.CSSProperties }) {
  const { t } = useI18n();
  const [data, setData] = useState<Payload | null>(null);
  const [state, setState] = useState<"idle" | "saved" | "error">("idle");
  useEffect(() => {
    let live = true;
    api
      .get<Payload>("/owner/settings")
      .then((d) => live && setData(d))
      .catch(() => live && setState("error"));
    return () => {
      live = false;
    };
  }, []);
  if (!data) return state === "error" ? <p className="vx-owner-note" style={style}>{t("scr.owner.error")}</p> : null;
  const change = (field: Field, value: string) => {
    const next = { ...data.settings, [field]: value };
    setData({ ...data, settings: next });
    api
      .put<{ settings: Settings }>("/owner/settings", next)
      .then((r) => {
        setData((d) => (d ? { ...d, settings: r.settings } : d));
        setState("saved");
      })
      .catch(() => setState("error"));
  };
  return (
    <fieldset className="vx-owner" style={style} data-testid="owner-settings">
      <legend className="vx-set-label">{t("scr.owner.title")}</legend>
      {OWNER_FIELDS.map((f) => (
        <label key={f} className="vx-owner-row">
          <span>{t(`scr.owner.${f}` as MessageKey)}</span>
          <select value={data.settings[f]} onChange={(e) => change(f, e.target.value)} data-field={f}>
            {data.options[f].map((o) => (
              <option key={o} value={o}>
                {t(`scr.owner.${f}.${o}` as MessageKey)}
              </option>
            ))}
          </select>
        </label>
      ))}
      <span className="vx-owner-note" role="status" aria-live="polite">
        {state === "saved" ? t("scr.owner.saved") : state === "error" ? t("scr.owner.error") : ""}
      </span>
    </fieldset>
  );
}
