import { lazy, Suspense, useEffect, useState } from "react";
import { SIM_TOOLS, simulationOf } from "../../viewer/results";
import { useI18n } from "../../i18n/I18n";

export { SIM_TOOLS };

const SimulationVisual = lazy(() => import("../../sim/SimulationVisual"));

/** "Show the simulation" for a completed structural or thermal step. */
export function ViewSimulation({ executionId }: { executionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [sid, setSid] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (!open || sid) return;
    let live = true;
    simulationOf(executionId).then((id) => live && setSid(id), (e: Error) => live && setProblem(e.message));
    return () => {
      live = false;
    };
  }, [open, sid, executionId]);
  return (
    <div className="vx-view3d">
      <button type="button" className="vx-btn" data-testid="view-sim" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {open ? t("sim.hide") : t("sim.show")}
      </button>
      {open && problem && <p className="vx-chat-meta">{t("sim.unavailable")} ({problem})</p>}
      {open && sid && (
        <Suspense fallback={<p className="vx-chat-meta">{t("sim.loading")}</p>}>
          <SimulationVisual simulationId={sid} />
        </Suspense>
      )}
    </div>
  );
}
