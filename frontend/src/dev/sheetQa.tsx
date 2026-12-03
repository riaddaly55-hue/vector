/*
 * QA harness for the design-sheet screens: every screen component (the production code) at scale 1
 * at its window rectangle on docs/design/reference/hud-design-sheet-1536x1024.jpg, so the capture
 * can be compared tile by tile. The data comes from window.__VX_QA__, injected by
 * scripts/visual_qa/sheet.cjs from a QA fixture; nothing here ships in the production build.
 */
import { createRoot } from "react-dom/client";
import "@fontsource/inter/300.css";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "@fontsource/inter/700.css";
import "../theme/tokens.css";
import "../theme/global.css";
import "../theme/screens.css";
import type { ApprovalItem, CapabilitiesResponse, SystemStatus } from "../api/types";
import type { CoreState } from "../components/core/EnergyCore";
import { ScreenView } from "../components/screens/ScreenHost";
import { SCREEN_IDS, SHEET_FRAMES, type ScreenActions, type ScreenData, type ScreenId } from "../components/screens/types";
import { I18nProvider } from "../i18n/I18n";
import { DEFAULT_ACCENT } from "../theme/accent";

declare global {
  interface Window {
    __VX_QA__?: { status: SystemStatus; caps: CapabilitiesResponse; approvals: ApprovalItem[]; coreState?: CoreState };
  }
}

const params = new URLSearchParams(window.location.search);
const lang = params.get("lang") === "ar" ? "ar" : "en";
const only = params.get("screen") as ScreenId | null;
const qa = window.__VX_QA__;
const root = document.getElementById("root");
if (!root) throw new Error("#root missing");
if (!qa) {
  root.textContent = "No QA data: open this page through scripts/visual_qa/sheet.cjs.";
} else {
  const data: ScreenData = { status: qa.status, caps: qa.caps, approvals: qa.approvals, coreState: qa.coreState ?? "idle", canResolve: true, level: "ok" };
  const noop = () => {};
  const actions: ScreenActions = { open: noop, close: noop, openGuardian: noop, accent: DEFAULT_ACCENT, setAccent: noop, coreTier: "auto", setCoreTier: noop };
  const ids = only ? SCREEN_IDS.filter((id) => id === only) : SCREEN_IDS;
  createRoot(root).render(
    <I18nProvider initial={lang}>
      <div style={{ position: "relative", width: 1536, height: 1024, overflow: "hidden", background: "#02080b" }}>
        {ids.map((id) => {
          const f = SHEET_FRAMES[id];
          return (
            <div key={id} data-tile={id} style={{ position: "absolute", left: f.x, top: f.y, width: f.w, height: f.h }}>
              <ScreenView id={id} data={data} actions={actions} scale={1} />
            </div>
          );
        })}
      </div>
    </I18nProvider>,
  );
}
