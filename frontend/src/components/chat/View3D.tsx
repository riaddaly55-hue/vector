import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../../api/client";
import { useI18n } from "../../i18n/I18n";
import { STUDIO_EVENT } from "./studioEvent";

// three.js loads only when the owner opens a view (a separate chunk; the chat never downloads it otherwise)
const PartView = lazy(() => import("../../reality/PartView"));

/** CAD tools whose runs carry a solid the HUD can show in 3D. */
export const PART_TOOLS: ReadonlySet<string> = new Set(["geometry.cad_plate"]);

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

/** Forge CAD tools whose runs keep a full result (meshes, joints) in the artifact store. */
export const FORGE_TOOLS: ReadonlySet<string> = new Set(["forge.cad_assembly", "forge.cad_part"]);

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

/** Runs that design a whole machine: model, strength, motion, drawings, checks, parts and report. */
export const MACHINE_TOOLS: ReadonlySet<string> = new Set(["machine.arm", "machine.studio"]);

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

/** Forge FEA runs: the solved mesh, stresses and mode shapes are kept in the artifact store. */
export const FEA_TOOLS: ReadonlySet<string> = new Set(["forge.fea"]);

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

/** Workshop drawings of one part, kept as SVG and DXF in the artifact store. */
export const DRAWING_TOOLS: ReadonlySet<string> = new Set(["forge.drawing"]);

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

/** Print layers and milling paths, kept with the machine code in the artifact store. */
export const PATH_TOOLS: ReadonlySet<string> = new Set(["forge.slice", "forge.mill"]);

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

/** Circuits, boards and firmware: diagram, 3D board or program with its trial. */
export const ELECTRONICS_TOOLS: ReadonlySet<string> = new Set(["forge.circuit", "forge.board", "forge.firmware"]);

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

/** Forge structural optimization runs: the optimal design and its checks are kept in the artifact store. */
export const OPT_TOOLS: ReadonlySet<string> = new Set(["forge.optimize"]);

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

/** Forge design runs (the detailed engineering designs): opened in the engineering studio. */
export const STUDIO_TOOLS: ReadonlySet<string> = new Set(["forge.design"]);

export { STUDIO_EVENT };

/** "Open in studio" for one forge.design execution: the studio loads the same job and edits it. */
export function OpenStudio({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [problem, setProblem] = useState<string | null>(null);
  const open = async () => {
    try {
      const view = await api.get<{ result?: { output?: { data?: { job?: unknown } } } }>(`/tools/executions/${encodeURIComponent(executionId)}`);
      const job = String(view.result?.output?.data?.job ?? "");
      if (!/^fj_[0-9a-f]{16}$/.test(job)) throw new Error("no_job");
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

/** Forge multibody runs: the trajectory, series and checks are kept in the artifact store. */
export const MB_TOOLS: ReadonlySet<string> = new Set(["forge.multibody"]);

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
