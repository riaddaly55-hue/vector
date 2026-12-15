/**
 * Integrated Preview strings live in `i18n/previewMessages.ts` (merged into the shared tables);
 * the hub reads them through `usePreviewText`, typed to its own keys.
 */
import { useCallback } from "react";
import { useI18n } from "../i18n/I18n";
import { previewAr, previewEn, type PreviewKey } from "../i18n/previewMessages";

export { previewAr, previewEn };
export type { PreviewKey };

/** For the integrator: spread into `messages.en` / `messages.ar`. */
export const previewMessages = { en: previewEn, ar: previewAr } as const;

/** The preview's own translator: works with or without the shared tables merged. */
export function usePreviewText() {
  const { lang } = useI18n();
  const t = useCallback((key: PreviewKey): string => (lang === "ar" ? previewAr[key] : previewEn[key]) ?? previewEn[key], [lang]);
  return { t, lang, dir: (lang === "ar" ? "rtl" : "ltr") as "rtl" | "ltr" };
}
