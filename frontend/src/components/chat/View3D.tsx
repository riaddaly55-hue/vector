import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useI18n } from "../../i18n/I18n";
import { DRAWING_TOOLS, ELECTRONICS_TOOLS, FEA_TOOLS, FORGE_TOOLS, jobOf, MACHINE_TOOLS, MB_TOOLS, OPT_TOOLS, PART_TOOLS, PATH_TOOLS, STUDIO_TOOLS } from "../../viewer/results";
import { STUDIO_EVENT } from "./studioEvent";

export { DRAWING_TOOLS, ELECTRONICS_TOOLS, FEA_TOOLS, FORGE_TOOLS, MACHINE_TOOLS, MB_TOOLS, OPT_TOOLS, PART_TOOLS, PATH_TOOLS, STUDIO_TOOLS };

// three.js loads only when the owner opens a view (a separate chunk; the chat never downloads it otherwise)
const PartView = lazy(() => import("../../reality/PartView"));

/** "View in 3D" for one CAD execution: opens the engine's own solid inline (rotate, zoom). */
export function View3D({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-3d" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? t("part.hide") : t("part.show")}
      </button>
      {open && (
        <Suspense fallback={<p className="vx-chat-meta">{t("part.loading")}</p>}>
          <PartView executionId={executionId} />
        </Suspense>
      )}
    </div>
  );
}

const AssemblyView = lazy(() => import("../../forge/AssemblyView"));
const FeaView = lazy(() => import("../../forge/FeaView"));

/** "View assembly in 3D" for one forge execution: parts, joints with sliders, checks, STEP download. */
export function ViewForge({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-forge" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? t("forge.hide") : t("forge.show")}
      </button>
      {open && (
        <Suspense fallback={<p className="vx-chat-meta">{t("forge.loading")}</p>}>
          <AssemblyView executionId={executionId} />
        </Suspense>
      )}
    </div>
  );
}

const ArmView = lazy(() => import("../../machine/ArmView"));

/** The whole window for the design: the view at the start side, the checks beside it. Escape closes it. */
function LargeMachine({ executionId, close }: { executionId: string; close: () => void }) {
  const { t, lang } = useI18n();
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    window.addEventListener("keydown", key, true);
    window.addEventListener(STUDIO_EVENT, close); // the studio opens underneath: make way for it
    return () => { window.removeEventListener("keydown", key, true); window.removeEventListener(STUDIO_EVENT, close); };
  }, [close]);
  return createPortal(
    <section className="vx-mc-large" role="dialog" aria-modal="true" aria-label={t("mc.title")} dir={lang === "ar" ? "rtl" : "ltr"} data-testid="mc-large-view">
      <button type="button" className="vx-ms-x" autoFocus aria-label={t("mc.small")} onClick={close}>×</button>
      <Suspense fallback={<p className="vx-chat-meta">{t("mc.loading")}</p>}><ArmView executionId={executionId} /></Suspense>
    </section>, document.body);
}

export function ViewMachine({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(true), [large, setLarge] = useState(false);
  const closeLarge = useCallback(() => setLarge(false), []);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-machine" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? t("mc.hide") : t("mc.show")}
      </button>
      <button type="button" className="vx-btn" data-testid="mc-large" onClick={() => setLarge(true)}>{t("mc.large")}</button>
      {large && <LargeMachine executionId={executionId} close={closeLarge} />}
      {open && !large && (
        <Suspense fallback={<p className="vx-chat-meta">{t("mc.loading")}</p>}>
          <ArmView executionId={executionId} />
        </Suspense>
      )}
    </div>
  );
}

/** "View FEA result in 3D" for one forge FEA execution: stress colours, deformation, checks. */
export function ViewFea({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-fea" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? t("fea.hide") : t("fea.show")}
      </button>
      {open && (
        <Suspense fallback={<p className="vx-chat-meta">{t("forge.loading")}</p>}>
          <FeaView executionId={executionId} />
        </Suspense>
      )}
    </div>
  );
}

const DrawingView = lazy(() => import("../../forge/DrawingView"));

/** "View drawing" for one forge drawing. */
export function ViewDrawing({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-drawing" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? t("drawing.hide") : t("drawing.show")}
      </button>
      {open && (
        <Suspense fallback={<p className="vx-chat-meta">{t("forge.loading")}</p>}>
          <DrawingView executionId={executionId} />
        </Suspense>
      )}
    </div>
  );
}

const PathsView = lazy(() => import("../../forge/PathsView"));

/** "View tool paths" for one sliced or milled part. */
export function ViewPaths({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-paths" aria-expanded={open} onClick={() => setOpen((o) => !o)}>{t(open ? "paths.hide" : "paths.show")}</button>
      {open && <Suspense fallback={<p className="vx-chat-meta">{t("forge.loading")}</p>}><PathsView executionId={executionId} /></Suspense>}
    </div>
  );
}

const ElectronicsView = lazy(() => import("../../electronics/ElectronicsView"));

export function ViewElectronics({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-electronics" aria-expanded={open} onClick={() => setOpen((o) => !o)}>{t(open ? "el.hide" : "el.show")}</button>
      {open && <Suspense fallback={<p className="vx-chat-meta">{t("forge.loading")}</p>}><ElectronicsView executionId={executionId} notes /></Suspense>}
    </div>
  );
}

const OptView = lazy(() => import("../../forge/OptView"));

/** "View optimization result" for one forge optimization: density map or truss, history, checks. */
export function ViewOpt({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-opt" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? t("opt.hide") : t("opt.show")}
      </button>
      {open && (
        <Suspense fallback={<p className="vx-chat-meta">{t("forge.loading")}</p>}>
          <OptView executionId={executionId} />
        </Suspense>
      )}
    </div>
  );
}

export { STUDIO_EVENT };

/** "Open in studio" for one forge.design execution: the studio loads the same job and edits it. */
export function OpenStudio({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [problem, setProblem] = useState<string | null>(null);
  const open = async () => {
    try {
      const job = await jobOf(executionId);
      window.dispatchEvent(new CustomEvent(STUDIO_EVENT, { detail: { job } }));
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    }
  };
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="open-studio" onClick={() => void open()}>
        {t("studio.title")} ↗
      </button>
      {problem && <p className="vx-chat-meta" role="alert">{problem}</p>}
    </div>
  );
}

const MultibodyView = lazy(() => import("../../forge/MultibodyView"));

/** "View motion" for one forge multibody execution: the animated trajectory, series, checks, reference. */
export function ViewMultibody({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-mb" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? t("mb.hide") : t("mb.show")}
      </button>
      {open && (
        <Suspense fallback={<p className="vx-chat-meta">{t("forge.loading")}</p>}>
          <MultibodyView executionId={executionId} />
        </Suspense>
      )}
    </div>
  );
}
