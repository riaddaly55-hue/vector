/** Materials test lab (Directive #6 M7): test data from CSV, polymer flow, fibre spinning, joints,
 * ageing, experiment plans. Every run goes through Guardian (``testlab.*``). */
import { LabWorkspace, type Lab } from "../lab/LabWorkspace";
import { bodyOf, HEADS, MODES, plain, plots, SHARE, SPEC, START, type Mode } from "./spec";
import { AgeingStage, CompareStage, DrySpinStage, EffectsStage, LapStage, MeltSpinStage, PeelStage, PlanStage, ProcessStage, RelaxStage, RheologyStage, TensileStage } from "./stages";
import "../lighting/lighting.css";
import "./testlab.css";

const STAGES = { tensile: TensileStage, rheology: RheologyStage, process: ProcessStage, melt_spin: MeltSpinStage, dry_spin: DrySpinStage, peel: PeelStage, lap: LapStage, ageing: AgeingStage, relax: RelaxStage, plan: PlanStage, compare: CompareStage, effects: EffectsStage };
const lab: Lab<Mode> = {
  id: "tl", route: "testlab", name: "testlab", modes: MODES, spec: SPEC, heads: HEADS, fill: bodyOf, plain, share: SHARE, start: START, plots, big: () => 0,
  stage: (m, { data, body }) => { const Stage = STAGES[m]; return <Stage key={m} d={data} body={body} />; },
};

export default function TestlabWorkspace({ onClose }: { onClose: () => void }) {
  return <LabWorkspace lab={lab} onClose={onClose} />;
}
