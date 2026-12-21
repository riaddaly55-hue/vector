import { lazy, Suspense, useEffect, useState } from "react";
import { api } from "../../api/client";
import { useI18n } from "../../i18n/I18n";

const SimulationVisual = lazy(() => import("../../sim/SimulationVisual"));

/** Tools whose runs are stored simulations the HUD can draw. */
export const SIM_TOOLS: ReadonlySet<string> = new Set(["science.simulate_structural", "science.simulate_thermal"]);

/** The simulation id a tool execution stored (its output's computation_id). */
async function simulationOf(executionId: string): Promise<string> {
  const view = await api.get<{ result?: { output?: { computation_id?: string } } }>(`/tools/executions/${encodeURIComponent(executionId)}`);
  const id = view.result?.output?.computation_id;
  if (!id) throw new Error("no_simulation");
  return id;
}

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
