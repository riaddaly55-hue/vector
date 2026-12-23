/** Protection lab (Directive #6 M5): cushions, impact, crush tubes, laminates, insulation, spacing of
 * live parts, seals and enclosures. Every run goes through Guardian (``protect.*``). */
import { LabWorkspace, type Lab } from "../lab/LabWorkspace";
import { bodyOf, HEADS, MODES, plain, plots, SHARE, SPEC, START, type Mode } from "./spec";
import { BlanketStage, CrushStage, CushionStage, EnclosureStage, GasketStage, LaminateStage, SealStage, SpacingStage, StrikeStage, WallStage } from "./stages";
import "../lighting/lighting.css";
import "./protection.css";

const STAGES = { cushion: CushionStage, strike: StrikeStage, crush: CrushStage, laminate: LaminateStage, wall: WallStage, blanket: BlanketStage, spacing: SpacingStage, seal: SealStage, enclosure: EnclosureStage, gasket: GasketStage };
const lab: Lab<Mode> = {
  id: "pr", route: "protection", name: "protection", modes: MODES, spec: SPEC, heads: HEADS, fill: bodyOf, plain, share: SHARE, start: START, plots, big: () => 0,
  stage: (m, { data, body }) => { const Stage = STAGES[m]; return <Stage key={m} d={data} body={body} />; },
};

export default function ProtectWorkspace({ onClose }: { onClose: () => void }) {
  return <LabWorkspace lab={lab} onClose={onClose} />;
}
