import { lazy, Suspense, useEffect, useState } from "react";
import { useI18n } from "../i18n/I18n";
import { simulationOf, viewerOf } from "./results";
import "../missions/missions.css";
import "../machine/machine.css";

const VIEW = {
  machine: lazy(() => import("../machine/ArmView")), fea: lazy(() => import("../forge/FeaView")), motion: lazy(() => import("../forge/MultibodyView")),
  optimum: lazy(() => import("../forge/OptView")), paths: lazy(() => import("../forge/PathsView")), assembly: lazy(() => import("../forge/AssemblyView")),
  part: lazy(() => import("../reality/PartView")), drawing: lazy(() => import("../forge/DrawingView")),
};
const ElectronicsView = lazy(() => import("../electronics/ElectronicsView"));
const SimulationVisual = lazy(() => import("../sim/SimulationVisual"));

function Simulation({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [id, setId] = useState<string | null>(null), [problem, setProblem] = useState(false);
  useEffect(() => {
    let live = true;
    simulationOf(executionId).then((x) => live && setId(x), () => live && setProblem(true));
    return () => { live = false; };
  }, [executionId]);
  if (problem) return <p className="vx-chat-meta">{t("sim.unavailable")}</p>;
  return id ? <SimulationVisual simulationId={id} /> : null;
}

/** One result over the whole window, in the viewer of its kind; opened by a spoken request, closed by Escape. */
export default function ResultWorkspace({ toolId, executionId, onClose }: { toolId: string; executionId: string; onClose: () => void }) {
  const { t, lang } = useI18n();
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      e.preventDefault();
      onClose();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  const kind = viewerOf(toolId);
  if (!kind || kind === "studio") return null;
  const View = kind === "electronics" || kind === "simulation" ? null : VIEW[kind];
  return (
    <section className="vx-mc-large" role="dialog" aria-label={t("result.title")} dir={lang === "ar" ? "rtl" : "ltr"} data-testid="result-view" data-kind={kind}>
      <button type="button" className="vx-ms-x" aria-label={t("model.close")} onClick={onClose}>×</button>
      <Suspense fallback={<p className="vx-chat-meta">{t("forge.loading")}</p>}>
        {View ? <View key={executionId} executionId={executionId} />
          : kind === "electronics" ? <ElectronicsView executionId={executionId} notes />
          : <Simulation executionId={executionId} />}
      </Suspense>
    </section>
  );
}
